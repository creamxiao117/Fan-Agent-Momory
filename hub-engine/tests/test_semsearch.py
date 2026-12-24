"""semsearch（方案 A：bge-small-zh + SQLite 向量）单测。

策略：用 monkeypatch 替换 semsearch.embed 为确定性假实现，不加载真实模型/不联网。
覆盖：build 增量复用 / 新增 / 更新 / 孤儿清理 / vector_scores 余弦排序 / 空库退化。
"""

from pathlib import Path

from scripts.bootstrap_hub import bootstrap
from tools import semsearch
from tools.retrieve import (
    _index,
    _rrf_fuse,
    retrieve,
    semantic_vector_retrieve,
)
from tools.semsearch import _full_path, build, db_path, scan_stale, set_embed_backend, vector_scores


def _fake_embed(fn=None):
    """构造确定性假 embed：基于输入文本的字符正余弦对，长度 8 的 L2 归一化向量。"""
    import math

    def fake(text: str):
        h = sum(ord(c) for c in text)
        v = [math.sin((i + 1) * h) % 2 - 1 for i in range(8)]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    set_embed_backend(fake if fn is None else fn)


def _seed(root: Path) -> None:
    (root / "rules" / "dll-lock.md").write_text(
        "---\ntype: rule\ntags: [autocad, dll-lock]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\nDLL 修改后必须递增版本号避免被锁。\n",
        encoding="utf-8",
    )
    (root / "rules" / "blunder.md").write_text(
        "---\ntype: rule\ntags: [autocad]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\n上次没重命名导致 AutoCAD 占用文件无法覆盖。\n",
        encoding="utf-8",
    )


def _vector_rows(db: Path):
    """读库中 path→embedding 映射（用于断言增量）"""
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        return dict(conn.execute("SELECT path, embedding FROM docs").fetchall())
    finally:
        conn.close()


def test_build_inserts_and_embeds(tmp_path):
    """首次 build：插入所有卡并全部 embedding"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    st = build(root)
    assert st["inserted"] >= 2
    assert st["reused"] == 0
    assert st["embedded"] >= 2
    db = db_path(root)
    assert db.exists()
    rows = _vector_rows(db)
    assert any("dll-lock.md" in p for p in rows)
    # 所有行都有向量（假 embed 始终返回 → embedded=行数）
    assert all(v is not None for v in rows.values())


def test_build_incremental_reuses_unchanged(tmp_path):
    """第二次 build：未变更卡全部复用（不重新 embedding）"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    st1 = build(root)
    st2 = build(root)
    assert st2["inserted"] == 0
    assert st2["reused"] >= st1["inserted"]
    assert st2["embedded"] == 0  # mock 直查：build 里 embedded 因旧行复用而不触发


def test_build_updates_changed_card(tmp_path):
    """卡片内容变更（mtime/size 变化）：该卡更新并重新 embedding"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    # 修改 dll-lock 内容 → size/mtime 变化
    (root / "rules" / "dll-lock.md").write_text(
        "---\ntype: rule\ntags: [autocad, dll-lock]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\nDLL 修改后必须递增版本号避免被锁，同时备份。\n",
        encoding="utf-8",
    )
    st = build(root)
    assert st["updated"] >= 1
    # 其余卡保持 reused
    assert st["reused"] + st["updated"] >= 2


def test_build_removes_orphan(tmp_path):
    """源卡删除：孤儿行从库中清理"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    blunder = root / "rules" / "blunder.md"
    blunder.unlink()
    st = build(root)
    assert st["removed"] >= 1
    rows = _vector_rows(db_path(root))
    assert not any("blunder.md" in p for p in rows)


def test_vector_scores_ranks_by_similarity(tmp_path):
    """vector_scores：query 向量与其最相似卡得分最高且排最前"""
    root = bootstrap(tmp_path)
    _seed(root)
    # 假 embed 里 h=sum(ord)，让 query 与含相同首字母的文本更近——
    # 直接用 dll-lock 的 body 文本作 query，期望它自匹配最相似
    _fake_embed()
    build(root)
    q_vec = semsearch.embed("DLL 修改后必须递增版本号避免被锁")
    scored = vector_scores(root, q_vec)
    assert len(scored) >= 1
    assert scored[0][0].endswith("dll-lock.md")
    assert all(isinstance(s, float) for _, s in scored)
    scores = [s for _, s in scored]
    assert scores == sorted(scores, reverse=True)


def test_vector_scores_empty_db_returns_empty(tmp_path, monkeypatch):
    """空库/未 build → 返回 []（上游融合退化兜底）"""
    root = Path(tmp_path)
    assert vector_scores(root, [0.0, 1.0]) == []


def test_embed_backend_unavailable_returns_none(tmp_path, monkeypatch):
    """当 embed 后端抛错/不可用 → embed 返回 None 即退化（build 不写入向量但成功）"""
    root = bootstrap(tmp_path)
    _seed(root)

    def broken(text: str):
        raise RuntimeError("no backend")

    set_embed_backend(broken)
    st = build(root)
    # embedded=0，行数仍在（向量列为空/未写），不抛错
    assert st["embedded"] == 0
    rows = _vector_rows(db_path(root))
    assert all(v is None for v in rows.values())
    set_embed_backend(None)  # 复位默认


def test_db_path_is_under_sync(tmp_path):
    """向量库路径固定在中枢 .sync/vector.db"""
    root = bootstrap(tmp_path)
    assert str(db_path(root)).replace("\\", "/").endswith(".sync/vector.db")


def test_embedding_column_is_binary(tmp_path):
    """build 后向量列落二进制 bytes（float32 .tobytes），而非 JSON 文本"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    db = db_path(root)
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT path, embedding FROM docs WHERE embedding IS NOT NULL").fetchall()
    finally:
        conn.close()
    # 全部行向量应为 bytes（二进制），且长度=8*4=32（假 embed 维度 8 float32）
    assert rows, "应至少有一行向量"
    for _, emb in rows:
        assert isinstance(emb, bytes), f"向量应为 bytes，实际 {type(emb)}"
        assert len(emb) == 32  # 8 维 × float32(4B)


def test_decode_vec_compat_with_old_json(tmp_path):
    """读侧兼容旧 JSON 文本行：_decode_vec 对字符串 JSON 回退解析"""
    from tools.semsearch import _decode_vec

    old_json = "[0.1, -0.2, 0.3]"
    assert _decode_vec(old_json) == [0.1, -0.2, 0.3]
    # 非向量/损坏输入 → None
    assert _decode_vec(None) is None
    assert _decode_vec("not-json") is None
    # 二进制 → float32 还原
    import numpy as np

    arr = np.asarray([0.1, -0.2, 0.3], dtype=np.float32)
    got = _decode_vec(arr.tobytes())
    assert got is not None and abs(got[0] - 0.1) < 1e-6
    assert len(got) == 3


def test_rrf_fuse_surfaces_vector_only_card(tmp_path):
    """RRF 融合：两通道共现卡 rank 分更高；仅向量通道召回的卡也能上榜"""
    root = bootstrap(tmp_path)
    _seed(root)
    c0, c1 = _index(root).cards[:2]
    # 词袋通道：c0 第 1、c1 第 2；向量通道：仅 c1（语义独有召回）
    # score: c1 = 1/61+1/61，c0 = 1/61 → c1 排前
    fused = _rrf_fuse([(c0, 1.0), (c1, 0.8)], [(c1, 0.9)], top_k=2)
    assert [c.path.name for c, _ in fused] == [c1.path.name, c0.path.name]


def test_semantic_vector_retrieve_reads_built_db(tmp_path):
    """建库后向量通道能按 query 余弦召回卡，最相似卡排最前"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    hits = semantic_vector_retrieve(root, "DLL 修改后必须递增版本号避免被锁")
    assert hits and hits[0][0].path.name == "dll-lock.md"


def test_semantic_vector_retrieve_empty_db_returns_empty(tmp_path):
    """未建库 → 向量通道返回 []（融合兜底词袋）"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    assert semantic_vector_retrieve(root, "DLL 修改后必须递增版本号避免被锁") == []


def test_retrieve_fuses_vector_channel(tmp_path):
    """始终并行接入 retrieve：建库后检索正常（>=1），无回归"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    hits = retrieve(root, "文件被占用打不开")
    assert len(hits) >= 1


def test_build_writes_dim_meta(tmp_path):
    """build 后 db_meta 记录实得维度与模型名（维度门禁依据）"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    import sqlite3

    conn = sqlite3.connect(db_path(root))
    try:
        meta = dict(conn.execute("SELECT key, value FROM db_meta").fetchall())
    finally:
        conn.close()
    assert meta.get("embed_dim") == "8"  # 假 embed 维度 8
    assert meta.get("embed_model") == semsearch.EMBED_MODEL


def test_vector_scores_degrades_on_dim_mismatch(tmp_path):
    """query 维度与库不符 → 返回 []（不静默错分，上游融合退化词袋）"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    scored = vector_scores(root, [0.0] * 4)  # 4 维 ≠ 库内 8 维
    assert scored == []


def test_build_rebuilds_on_model_change_dim_diff(tmp_path, monkeypatch):
    """换模型且新维度不同 → 清空 docs 全量重建，避免新旧维度混算"""
    import math

    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()  # 8 维
    build(root)
    assert len(_vector_rows(db_path(root))) >= 2

    # 换 embed：同样 token 但维度 4
    def fake4(text: str):
        h = sum(ord(c) for c in text)
        v = [math.sin((i + 1) * h) % 2 - 1 for i in range(4)]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    set_embed_backend(fake4)
    monkeypatch.setattr(semsearch, "EMBED_MODEL", "other-model")
    st = build(root)
    # 全量重建 → 全部反为 inserted
    assert st["reused"] == 0
    assert st["inserted"] >= 2
    # 库中向量均为 4 维（float32 → 维度 = 字节数 // 4）
    import sqlite3

    conn = sqlite3.connect(db_path(root))
    try:
        sizes = {
            len(v) // 4  # 字节 → 维度
            for (v,) in conn.execute("SELECT embedding FROM docs WHERE embedding IS NOT NULL").fetchall()
        }
    finally:
        conn.close()
    assert sizes == {4}
    set_embed_backend(None)  # 复位默认


def test_scan_stale_reports_modified_since_build(tmp_path):
    """freshness：卡在 build 之后**内容**改动 → 检为待重建；未改动卡不计。

    ⚠️ 2026-11-21（D6）判据变更：原实现用「mtime 变新」当「内容已变」的代理
    ⇒ A2 复用累积（每次检索命中就改 `reuse_count`，只动 frontmatter）
    也会被判「待重建」⇒ **误报 100%**（实测真 stale=0 却报 21）。
    ⇒ 新判据比对**被嵌入的文本**（body+tags，**不含 frontmatter**）。
    本测试随之改为「改正文 ⇒ stale」；「只改 frontmatter ⇒ 不 stale」
    的反向用例见 `tests/test_semsearch_freshness_content.py`。
    """
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    assert scan_stale(root)["total"] == 0  # 刚 build 完全部同步

    dll = root / "rules" / "dll-lock.md"
    # 真正改动**正文**（嵌入文本的一部分）⇒ 向量确实过期 ⇒ 应检为待重建
    dll.write_text(
        dll.read_text(encoding="utf-8").replace("必须递增版本号", "必须递增版本号并校验强"),
        encoding="utf-8",
    )
    report = scan_stale(root)
    assert report["total"] == 1
    assert "rule" in report["stale_by_dir"]  # type 字段为 rule（目录 rules）
    assert report["stale_by_dir"]["rule"] == 1
    assert any("dll-lock.md" in p for p in report["path_examples"])


def test_backend_ok_true_for_injected_mock(tmp_path):
    """注入 mock 后端即便模型不可用也被视为可用（避免测试/降级误伤门禁）"""
    _fake_embed()
    assert semsearch._backend_ok() is True


def test_build_degraded_keeps_old_vectors_when_backend_down(tmp_path, monkeypatch):
    """真实后端不可用但库内已有有效向量 → build 返回 degraded，保留旧向量，绝不落 NULL 污染"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)  # 先建立含有效向量的库
    n_valid = _vector_rows(db_path(root))
    assert n_valid and all(v is not None for v in n_valid.values())

    # 切回真实后端并模拟模型不可用
    set_embed_backend(None)
    monkeypatch.setattr(semsearch, "_http_cfg", lambda: None)  # 也禁用 HTTP 通道
    monkeypatch.setattr(semsearch, "_load_backend", lambda: (None, None))
    st = build(root)
    assert st.get("degraded") is True
    assert "保留" in st["note"]
    # 旧向量原样保留（未被 NULL 覆盖、未被重建清空）
    rows = _vector_rows(db_path(root))
    assert len(rows) == len(n_valid)
    assert all(v is not None for v in rows.values())
    # 未产生任何插入/更新副作用
    assert st["inserted"] == 0 and st["updated"] == 0
    set_embed_backend(None)


def test_semantic_vector_retrieve_normalizes_path_case(tmp_path, monkeypatch):
    """库侧路径与卡片路径大小写/形态不同（Windows）→ 归一化后仍能命中映射"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)
    # 构造：库返回一个「大小写被改」的路径（模拟 build 存绝对路径 vs 检索 Path 相对/大小写不一致）
    raw = semsearch.vector_scores(root, semsearch.embed("DLL 修改后必须递增版本号避免被锁"))
    upper_path = str(Path(raw[0][0]).resolve()).upper() if raw else ""
    assert upper_path

    # monkeypatch 强制库返回大写绝对路径，断言归一化后仍命中真实卡片
    def _mocked_scores(*a, **k):
        return [(upper_path, raw[0][1])]

    monkeypatch.setattr(semsearch, "vector_scores", _mocked_scores)
    hits = semantic_vector_retrieve(root, "DLL 修改后必须递增版本号避免被锁")
    assert hits and hits[0][0].path.name == "dll-lock.md"


def test_scan_stale_reports_all_when_db_missing(tmp_path):
    """无向量库（未 build）→ 全部卡待重建（freshness 如实暴露）"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    report = scan_stale(root)
    assert report["total"] >= 2  # dll-lock + blunder 都未同步


def test_full_path_normalizes_all_forms(tmp_path, monkeypatch):
    """_full_path 归一（2026-09-27 P1）：相对 --root 的各形态 card.path 均归到真实单层绝对路径。"""
    hub = tmp_path / "Hub"
    (hub / "rules").mkdir(parents=True)
    real = hub / "rules" / "x.md"
    real.write_text("body", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # 模拟 CLI 在父目录以 --root Hub 启动

    # 标准形态：p 相对 root
    assert _full_path(Path("Hub"), Path("rules/x.md")) == real.resolve()
    # 历史形态：p 含 root 名（_CorpusIndex 原样拼 root）→ 旧 build 在此双拼出 Hub/Hub/…
    assert _full_path(Path("Hub"), Path("Hub/rules/x.md")) == real.resolve()
    # 污染形态：绝对双前缀 → 剥一层
    assert _full_path(Path("Hub"), hub / "Hub" / "rules" / "x.md") == real.resolve()
    # MCP 形态：绝对 root + 绝对 p
    assert _full_path(hub, real) == real.resolve()
    # 全不存在 → 退回候选 1（旧行为可复现，不抛错）
    miss = _full_path(Path("Hub"), Path("Hub/rules/none.md"))
    # 缺省回退取单层 parent 形态（分隔符无关，路径对象直比）
    assert not miss.is_file() and miss == (tmp_path / "Hub" / "rules" / "none.md").resolve()


def test_build_relative_root_writes_single_layer_paths(tmp_path, monkeypatch):
    """回归（2026-09-27 P1）：--root 相对传参时库内 path 必须可直接开文件、scan_stale 零误报。"""
    import sqlite3

    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    monkeypatch.chdir(root.parent)
    rel = Path(root.name)

    stats = build(rel)
    assert stats["inserted"] >= 2 and stats["embedded"] >= 2

    conn = sqlite3.connect(db_path(rel))
    try:
        paths = [r[0] for r in conn.execute("SELECT path FROM docs")]
    finally:
        conn.close()
    assert paths, "库内应有行"
    assert all(Path(q).is_file() for q in paths), f"库内 path 无法开文件（双前缀回归）: {paths[:3]}"
    # 键一致的已同步库 → scan_stale 零误报（旧形态不一致会把全部卡误报 stale）
    assert scan_stale(rel)["total"] == 0


def test_vector_scores_excludes_blueprints_before_topk(tmp_path):
    """P0-1：高相似蓝图不得在 top_k 截断前挤出普通活跃卡。"""
    root = bootstrap(tmp_path)
    (root / "experience" / "real-exp.md").write_text(
        "---\ntype: exp\ntags: [pyside6]\nupdated: 2026-12-23\nstatus: active\nreuse_count: 0\n---\nPySide6 正确导入。\n",
        encoding="utf-8",
    )
    for i in range(6):
        (root / "blueprints" / f"bp-{i}.md").write_text(
            f"---\ntype: blueprint\ntags: [pyside6]\nupdated: 2026-12-23\nstatus: reference\n---\nPySide6 蓝图 {i}。\n",
            encoding="utf-8",
        )

    def fixed_embed(text: str):
        # 让蓝图向量刻意更贴近查询，验证 exclude_blueprints 在 top_k 前生效
        if "蓝图" in text:
            return [1.0, 0.0, 0.0, 0.0]
        if "PySide6" in text:
            return [0.7, 0.7141428, 0.0, 0.0]
        return [0.0, 0.0, 1.0, 0.0]

    set_embed_backend(fixed_embed)
    build(root)
    q = [1.0, 0.0, 0.0, 0.0]
    raw_top = vector_scores(root, q, top_k=2)
    assert all("blueprints" in p for p, _ in raw_top)
    filtered_top = vector_scores(root, q, top_k=2, exclude_blueprints=True)
    assert filtered_top and filtered_top[0][0].endswith("real-exp.md")
    assert all("blueprints" not in p for p, _ in filtered_top)


def test_build_embeds_visible_body_only(tmp_path):
    """P0-4：向量建库只嵌入 visible(card.body)，隔离段落不入 docs.body。"""
    import sqlite3

    root = bootstrap(tmp_path)
    (root / "experience" / "mix.md").write_text(
        "---\ntype: exp\ntags: [demo]\nupdated: 2026-12-23\nstatus: active\nreuse_count: 0\n---\n"
        "保留正文。\n## 失败方案\nSECRET_FAILED_BODY\n## 已验证\n安全结论。\n",
        encoding="utf-8",
    )
    _fake_embed()
    build(root)
    conn = sqlite3.connect(db_path(root))
    try:
        rows = conn.execute("SELECT path, body FROM docs").fetchall()
    finally:
        conn.close()
    mix_bodies = [b for p, b in rows if p.endswith("mix.md")]
    assert mix_bodies and "SECRET_FAILED_BODY" not in mix_bodies[0]
    assert "安全结论" in mix_bodies[0]
    assert scan_stale(root)["total"] == 0
