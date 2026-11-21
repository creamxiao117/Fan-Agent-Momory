"""D6 回归：freshness 判据必须按**内容**（body+tags），不能按文件 mtime。

背景（2026-11-21 中枢体检）：
`tools/semsearch.py::scan_stale` 原用「卡文件 mtime 新于向量库 synced_at」判定「内容已变」，
而**嵌入文本 = body + tags（不含 frontmatter）**
⇒ A2 复用累积（每次检索命中就改 `reuse_count`）⇒ mtime 必变 ⇒ 被误判「待重建」。

实测：逐卡比对库内 body+tags 与当前卡 body+tags ⇒ **728/728 逐字节一致 ⇒ 真 stale = 0**，
而 `stale_total` 却报 21 ⇒ **误报 100%**。

本文件的关键是 **反向测试**：改正文的卡**必须**仍被判 stale（防「把判据修松」）。
"""

from pathlib import Path

from scripts.bootstrap_hub import bootstrap
from tools.semsearch import build, db_path, scan_stale, set_embed_backend


def _fake_embed():
    """确定性假 embed（不加载真实模型/不联网）。"""
    import math

    def fake(text: str):
        h = sum(ord(c) for c in text)
        v = [math.sin((i + 1) * h) % 2 - 1 for i in range(8)]
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    set_embed_backend(fake)


def _seed(root: Path) -> Path:
    (root / "rules").mkdir(parents=True, exist_ok=True)
    card = root / "rules" / "dll-lock.md"
    card.write_text(
        "---\ntype: rule\ntags: [autocad, dll-lock]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\n"
        "DLL 修改后必须递增版本号避免被锁。\n",
        encoding="utf-8",
    )
    return card


def test_d6_frontmatter_only_change_is_not_stale(tmp_path):
    """D6-a：**只改 frontmatter**（reuse_count 自增）⇒ **不得**计入 stale。

    修复前：mtime 变了 ⇒ 被误判「待重建」⇒ 误报 100%。
    """
    root = bootstrap(tmp_path)
    card = _seed(root)
    _fake_embed()
    build(root)
    assert scan_stale(root)["total"] == 0, "刚 build 完全部同步"

    # 只改 frontmatter 的 reuse_count（正文/标签一字不动）——等价于 A2 复用累积
    text = card.read_text(encoding="utf-8")
    card.write_text(text.replace("reuse_count: 0", "reuse_count: 1", 1), encoding="utf-8")

    report = scan_stale(root)

    assert report["total"] == 0, (
        f"只改 frontmatter 被误判为待重建（total={report['total']}）——判据用了 mtime 代理内容，而嵌入文本只取 body+tags"
    )


def test_d6_body_change_is_still_stale(tmp_path):
    """D6-b（**反向测试 · 防修松**）：改正文 ⇒ **必须**仍被判 stale。"""
    root = bootstrap(tmp_path)
    card = _seed(root)
    _fake_embed()
    build(root)
    assert scan_stale(root)["total"] == 0

    card.write_text(
        card.read_text(encoding="utf-8").replace("必须递增版本号", "必须递增版本号并校验强"),
        encoding="utf-8",
    )

    report = scan_stale(root)

    assert report["total"] == 1, "改正文却没被检出 ⇒ 判据被修松了（不可接受）"
    assert "rule" in report["stale_by_dir"]
    assert any("dll-lock.md" in p for p in report["path_examples"])


def test_d6_tag_change_is_stale(tmp_path):
    """D6-b 补充：改标签 ⇒ 也必须被判 stale（标签参与嵌入文本）。"""
    root = bootstrap(tmp_path)
    card = _seed(root)
    _fake_embed()
    build(root)

    card.write_text(
        card.read_text(encoding="utf-8").replace("tags: [autocad, dll-lock]", "tags: [autocad, dll-lock, version]"),
        encoding="utf-8",
    )

    assert scan_stale(root)["total"] == 1, "改标签未被检出（标签参与嵌入文本，应当被检出）"


def test_d6_never_built_card_is_stale(tmp_path):
    """D6-c：从未 build 过的卡 ⇒ 仍是 stale（真 stale 不能被修没）。"""
    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()

    report = scan_stale(root)

    assert report["total"] == 1, "从未向量化的卡未被检出"


def test_d6_build_does_not_reembed_on_frontmatter_change(tmp_path):
    """D6-d：**只改 frontmatter** ⇒ build 必须**复用**已有向量，不重新 embedding。

    修复前：签名 (mtime,size) 变了 ⇒ 白白重新 embedding（实测一次 build 白跑 21 次）。
    """
    root = bootstrap(tmp_path)
    card = _seed(root)
    _fake_embed()
    build(root)

    text = card.read_text(encoding="utf-8")
    card.write_text(text.replace("reuse_count: 0", "reuse_count: 1", 1), encoding="utf-8")

    stats = build(root)

    assert stats["reused"] == 1, f"只改 frontmatter 却重新 embedding（stats={stats}）"
    assert stats["updated"] == 0, f"只改 frontmatter 却判为内容更新（stats={stats}）"
    assert stats["embedded"] == 0, f"只改 frontmatter 却重新算向量（stats={stats}）"


def test_d6_build_reembeds_on_body_change(tmp_path):
    """D6-d 反向：改正文 ⇒ build 必须**重新 embedding**（不许偷懒复用旧向量）。"""
    root = bootstrap(tmp_path)
    card = _seed(root)
    _fake_embed()
    build(root)

    card.write_text(
        card.read_text(encoding="utf-8").replace("必须递增版本号", "必须递增版本号并校验强"),
        encoding="utf-8",
    )

    stats = build(root)

    assert stats["updated"] == 1, f"改正文却未判为内容更新（stats={stats}）"
    assert stats["embedded"] == 1, f"改正文却未重新 embedding（stats={stats}）"


def test_d6c_bump_reuse_preserves_lf_line_endings(tmp_path):
    """D6-c：`_bump_reuse` 必须**保留原行尾**（LF 卡不得被转成 CRLF）。

    中枢行尾纪律：`.md` = UTF-8 无 BOM + **LF**。
    修复前：`read_text` 通用换行翻译 + `write_text` 按 os.linesep 写回 ⇒ LF → CRLF。
    """
    from tools.mcp_handlers import _bump_reuse

    root = bootstrap(tmp_path)
    card = root / "rules" / "lf-card.md"
    card.parent.mkdir(parents=True, exist_ok=True)
    original = (
        "---\ntype: rule\ntags: [autocad]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\n"
        "第一行。\n第二行。\n第三行。\n"
    )
    card.write_bytes(original.encode("utf-8"))
    assert b"\r\n" not in card.read_bytes(), "夹具前提：初始必须是纯 LF"

    assert _bump_reuse(card) is True

    data = card.read_bytes()
    assert b"\r\n" not in data, "LF 卡被 `_bump_reuse` 转成了 CRLF（违反 .md=LF 纪律）"
    assert b"reuse_count: 1" in data, "reuse_count 未递增"
    # 其余字节必须逐字节不变（docstring 承诺的「最小 diff」）
    expected = original.replace("reuse_count: 0", "reuse_count: 1", 1).encode("utf-8")
    assert data == expected, "除 reuse_count 行外，其余字节被改动"


def test_d6c_bump_reuse_preserves_crlf_line_endings(tmp_path):
    """D6-c 反向：CRLF 卡也应保持 CRLF（不得反向漂移成 LF）。"""
    from tools.mcp_handlers import _bump_reuse

    root = bootstrap(tmp_path)
    card = root / "rules" / "crlf-card.md"
    card.parent.mkdir(parents=True, exist_ok=True)
    original = (
        "---\r\ntype: rule\r\ntags: [autocad]\r\nupdated: 2026-08-17\r\nstatus: active\r\nreuse_count: 0\r\n---\r\n"
        "第一行。\r\n第二行。\r\n"
    )
    card.write_bytes(original.encode("utf-8"))

    assert _bump_reuse(card) is True

    data = card.read_bytes()
    assert b"reuse_count: 1" in data
    assert data.count(b"\r\n") == original.count("\r\n"), "CRLF 卡被改动了行尾"
    assert b"\n" not in data.replace(b"\r\n", b""), "出现了混合行尾"


def test_d6_scan_stale_uses_db_body_not_mtime(tmp_path):
    """D6 判据落点：库里 body/tags 与当前卡一致 ⇒ 零 stale（即使 mtime 已变）。"""
    import sqlite3

    root = bootstrap(tmp_path)
    _seed(root)
    _fake_embed()
    build(root)

    # 手工把库里的 mtime 改旧（模拟「文件被写过但内容没变」的历史遗留）
    conn = sqlite3.connect(db_path(root))
    try:
        conn.execute("UPDATE docs SET mtime=1.0")
        conn.commit()
    finally:
        conn.close()

    assert scan_stale(root)["total"] == 0, "库内 body/tags 一致却被判 stale ⇒ 仍在用 mtime 判据"
