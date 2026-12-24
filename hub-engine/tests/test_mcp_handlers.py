from pathlib import Path

from scripts.bootstrap_hub import bootstrap
from tools.mcp_audit import query_log_files
from tools.mcp_handlers import (
    REUSE_COUNTS,
    REUSE_STATE,
    _load_reuse_counts,
    apply_reuse_counts,
    hub_bootstrap,
    hub_get,
    hub_index,
    hub_ingest_candidate,
    hub_search,
    record_reuse,
)


def _seed(root: Path) -> None:
    (root / "rules" / "dll-lock.md").write_text(
        "---\ntype: rule\ntags: [autocad, dll-lock]\nupdated: 2026-08-18\nstatus: active\nreuse_count: 0\n---\nDLL 修改后必须递增版本号避免被锁。\n",
        encoding="utf-8",
    )
    (root / "experience" / "blunder.md").write_text(
        "---\ntype: exp\ntags: [autocad]\nupdated: 2026-08-18\nstatus: active\nreuse_count: 0\n---\n上次没重命名导致 AutoCAD 占用文件无法覆盖。\n",
        encoding="utf-8",
    )
    (root / "methodology" / "occam.md").write_text(
        "---\ntype: methodology\ntags: [thinking]\nupdated: 2026-08-18\nstatus: active\nreuse_count: 0\n---\n奥卡姆剃刀：最少文件/字段/步骤。\n",
        encoding="utf-8",
    )
    # project 卡用于 bootstrap 分组的 projects 类别（dll 任务映射 rules+projects）
    (root / "projects" / "omniroute.md").write_text(
        "---\ntype: project\ntags: [autocad, dll-project]\nupdated: 2026-08-18\nstatus: active\nreuse_count: 0\n---\nDLL 插件项目：改 DLL 后锁管理。\n",
        encoding="utf-8",
    )


def test_search_deterministic_hit(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_search(root, "dll-lock", platform="trae")
    assert res["ok"] and res["channel"] == "deterministic"
    assert res["hits"][0]["slug"] == "dll-lock"
    assert res["hits"][0]["rel_path"] == "rules/dll-lock.md"


def test_search_empty_query(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_search(root, "   ", platform="trae")
    assert res["ok"] and res["hits"] == [] and res["channel"] == "empty"


def test_search_types_filter(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_search(root, "占用", types=["rule"], top_k=5, platform="trae")
    assert all(h["type"] == "rule" for h in res["hits"])


def test_search_writes_audit(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    hub_search(root, "dll-lock", platform="trae")
    files = query_log_files(root)
    assert files, "应至少有一个 query.log 文件（按日切分或旧版单一文件）"
    content = "".join(f.read_text(encoding="utf-8") for f in files)
    assert "search" in content


def test_get_by_slug(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_get(root, id_="dll-lock", platform="trae")
    assert res["ok"]
    assert res["card"]["body"] == "DLL 修改后必须递增版本号避免被锁。"
    assert res["card"]["rel_path"] == "rules/dll-lock.md"


def test_get_not_found(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_get(root, id_="nope", platform="trae")
    assert res["ok"] is False and res["error"] == "not_found"


def test_get_path_escape(tmp_path):
    root = bootstrap(tmp_path)
    res = hub_get(root, rel_path="../secret.md", platform="trae")
    assert res["ok"] is False and res["error"] == "path_escape"


def test_index_categories(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_index(root, types=["rules", "experience"], platform="trae")
    assert res["ok"]
    assert {x["slug"] for x in res["categories"]["rules"]} == {"dll-lock"}
    assert {x["slug"] for x in res["categories"]["experience"]} == {"blunder"}


def test_bootstrap_groups_by_kind(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_bootstrap(root, "dll", context="改了 DLL 被 AutoCAD 锁住", platform="trae")
    assert res["ok"] and res["task_kind"] == "dll"
    kinds = {b["kind"] for b in res["blocks"]}
    assert kinds == {"rules", "projects"}
    assert "## 中枢命中" in res["markdown"]
    assert "rules/dll-lock.md" in res["markdown"]


def test_bootstrap_unknown_kind_falls_back(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_bootstrap(root, "whatever", context="奥卡姆剃刀", platform="trae")
    assert res["task_kind"] == "generic"
    assert "methodology" in {b["kind"] for b in res["blocks"]}


def test_ingest_candidate_writes_draft(tmp_path):
    root = bootstrap(tmp_path)
    (root / "hub.config.yaml").write_text("platforms:\n  trae: {memory_dir: x, target_file: y}\n", encoding="utf-8")
    res = hub_ingest_candidate(root, platform="trae", title="测试经验", body="某条经验。")
    assert res["ok"] and res["deduped"] is False
    p = root / ".sync" / "drafts" / "trae_draft" / "测试经验.md"
    assert p.exists() or (root / ".sync" / "drafts" / "trae_draft").exists()
    text = (root / ".sync" / "drafts" / "trae_draft" / f"{res['slug']}.md").read_text(encoding="utf-8")
    assert "type: exp" in text
    assert "status: candidate" in text


def test_ingest_candidate_dedup(tmp_path):
    root = bootstrap(tmp_path)
    (root / "hub.config.yaml").write_text("platforms:\n  trae: {memory_dir: x, target_file: y}\n", encoding="utf-8")
    hub_ingest_candidate(root, platform="trae", title="T", body="相同正文")
    res = hub_ingest_candidate(root, platform="trae", title="T", body="相同正文")
    assert res["deduped"] is True


def test_ingest_candidate_rule_forbidden(tmp_path):
    root = bootstrap(tmp_path)
    (root / "hub.config.yaml").write_text("platforms:\n  trae: {memory_dir: x, target_file: y}\n", encoding="utf-8")
    res = hub_ingest_candidate(root, platform="trae", title="R", body="b", type_="rule")
    assert res["ok"] is False and res["error"] == "type_forbidden"


def test_ingest_candidate_unknown_platform_forbidden(tmp_path):
    root = bootstrap(tmp_path)
    res = hub_ingest_candidate(root, platform="unknown", title="X", body="b")
    assert res["ok"] is False and res["error"] == "platform_forbidden"


def _dll(root):
    return (root / "rules" / "dll-lock.md").read_text(encoding="utf-8")


def test_search_tracks_reuse(tmp_path):
    """hub_search 命中 → 计数进账本（2026-12-15 起不再改卡 frontmatter）"""
    root = bootstrap(tmp_path)
    _seed(root)
    hub_search(root, "dll-lock", platform="trae")
    assert _load_reuse_counts(root).get("rules/dll-lock.md") == 1
    # 检索是只读动作 ⇒ 卡字节不变（不得弄脏权威区）
    assert "reuse_count: 0" in _dll(root)


def test_record_reuse_daily_throttle(tmp_path):
    """同卡同本地日多次计数只 +1（节流防抖）"""
    root = bootstrap(tmp_path)
    _seed(root)
    rp = "rules/dll-lock.md"
    assert record_reuse(root, [rp])["counted"] == 1
    r2 = record_reuse(root, [rp])
    assert r2["counted"] == 0 and r2["dup_skipped"] == 1
    assert _load_reuse_counts(root).get(rp) == 1
    assert "reuse_count: 0" in _dll(root)


def test_record_reuse_next_day_counts(tmp_path):
    """跨日（状态记昨天）→ 再次计数 +1；聚合后卡上累加"""
    import json

    root = bootstrap(tmp_path)
    _seed(root)
    rp = "rules/dll-lock.md"
    record_reuse(root, [rp])
    assert _load_reuse_counts(root).get(rp) == 1
    # 模拟次日：把节流状态日期改成更早
    st = json.loads((root / REUSE_STATE).read_text(encoding="utf-8"))
    st[rp] = "2026-01-01"
    (root / REUSE_STATE).write_text(json.dumps(st), encoding="utf-8")
    r = record_reuse(root, [rp])
    assert r["counted"] == 1
    assert _load_reuse_counts(root).get(rp) == 2
    # 卡仍未被动；聚合后才入 frontmatter
    assert "reuse_count: 0" in _dll(root)
    agg = apply_reuse_counts(root)
    assert agg["applied"] == 1 and agg["delta"] == 2
    assert "reuse_count: 2" in _dll(root)
    assert _load_reuse_counts(root) == {}


def test_record_reuse_skips_archived_and_missing_field(tmp_path):
    """归档卡与无 reuse_count 字段卡不计数"""
    root = bootstrap(tmp_path)
    (root / "rules" / "old.md").write_text(
        "---\ntype: rule\ntags: []\nupdated: 2026-08-01\nstatus: archived\nreuse_count: 0\n---\n旧。",
        encoding="utf-8",
    )
    (root / "rules" / "noreuse.md").write_text(
        "---\ntype: rule\ntags: []\nupdated: 2026-08-01\nstatus: active\n---\n无计数字段。",
        encoding="utf-8",
    )
    r = record_reuse(root, ["rules/old.md", "rules/noreuse.md"])
    assert r["counted"] == 0 and r["archived_skipped"] == 1
    assert "reuse_count" not in (root / "rules" / "noreuse.md").read_text(encoding="utf-8")


def test_reuse_bump_minimal_diff(tmp_path):
    """聚合时只改 reuse_count 行，其余字节保持不变（最小 diff）"""
    root = bootstrap(tmp_path)
    (root / "rules" / "only.md").write_text(
        "---\ntype: exp\ntags: [k, v]\nupdated: 2026-08-01\nstatus: active\nreuse_count: 3\n---\n正文 A。",
        encoding="utf-8",
    )
    p = root / "rules" / "only.md"
    before = p.read_text(encoding="utf-8")
    assert record_reuse(root, ["rules/only.md"])["counted"] == 1
    apply_reuse_counts(root)
    after = p.read_text(encoding="utf-8")
    assert "reuse_count: 4" in after
    # 除 reuse_count 行外完全一致
    assert before.replace("reuse_count: 3", "reuse_count: 4") == after


def test_apply_reuse_counts_drops_missing_card(tmp_path):
    """账本指向的卡已不存在 / 已归档 / 无字段 ⇒ 增量丢弃，不报错"""
    import json

    root = bootstrap(tmp_path)
    _seed(root)
    (root / REUSE_COUNTS).parent.mkdir(parents=True, exist_ok=True)
    (root / REUSE_COUNTS).write_text(
        json.dumps({"rules/gone.md": 3, "rules/dll-lock.md": 1}),
        encoding="utf-8",
    )
    agg = apply_reuse_counts(root)
    assert agg["applied"] == 1 and agg["delta"] == 1 and agg["dropped"] == 1
    assert _load_reuse_counts(root) == {}


# ── 口径统一（2026-10-02）：task_tier 规范参数 + light 短路 ────────────


def _audit_lines(root: Path) -> int:
    return sum(len(f.read_text(encoding="utf-8").splitlines()) for f in query_log_files(root) if f.exists())


def test_bootstrap_accepts_canonical_task_tier(tmp_path):
    """规范参数 task_tier 与旧 task_kind 走**同一解析入口**（tools/task_tier）。"""
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_bootstrap(root, task_tier="code", context="改代码并 commit", platform="pi")
    assert res["ok"] and res["task_tier"] == "code"
    assert res["task_kind"] == "code"
    assert set(res["blocks"] and [b["kind"] for b in res["blocks"]]) <= {
        "rules",
        "methodology",
        "projects",
    }


def test_bootstrap_light_is_skipped_and_writes_no_audit(tmp_path):
    """light = 不检索：短路返回 skipped，且**不写审计**（否则污染检索统计）。"""
    root = bootstrap(tmp_path)
    _seed(root)
    before = _audit_lines(root)
    res = hub_bootstrap(root, task_tier="light", context="今天天气不错", platform="pi")
    assert res["ok"] is True
    assert res["skipped"] is True
    assert res["task_tier"] == "light"
    assert res["blocks"] == [] and res["markdown"] == ""
    assert _audit_lines(root) == before, "light 型不得写审计"


def test_bootstrap_blueprints_require_research(tmp_path):
    (root := bootstrap(tmp_path))
    (root / "blueprints" / "b.md").write_text(
        "---\ntype: blueprint\ntags: [tech-path]\nupdated: 2026-10-02\nstatus: reference\n"
        "reuse_count: 0\n---\n立项技术路径：先把候选方案列全再选型。\n",
        encoding="utf-8",
    )
    res = hub_bootstrap(root, task_tier="project", context="立项技术路径选型", platform="pi")
    assert res["task_tier"] == "project"
    assert "blueprints" not in {b["kind"] for b in res["blocks"]}
    res = hub_bootstrap(root, task_kind="ideation", context="立项技术路径选型")
    assert "blueprints" in {b["kind"] for b in res["blocks"]}


def test_bootstrap_legacy_kind_still_works(tmp_path):
    """旧 task_kind 入参不被破坏（trae/mavis/deepseek 等既有调用方零回归）。"""
    root = bootstrap(tmp_path)
    _seed(root)
    res = hub_bootstrap(root, "dll", context="改了 DLL 被锁", platform="trae")
    assert res["ok"] and res["task_kind"] == "dll"
    assert res["task_tier"] == "code", "dll 是 code 型的领域特例"


# ── M1/Task 15：检索/注入按 grade 分层 ─────────────────────────────


def test_hits_carry_grade_and_grade_scaled_excerpt(tmp_path):
    """hit 必须带 grade；摘要长度随可信度分档（铁律要能给足上下文）。"""
    root = bootstrap(tmp_path)
    _seed(root)
    long_body = "这是一条铁律。" + "补充说明。" * 60
    (root / "rules" / "iron-x.md").write_text(
        "---\ntype: rule\ntags: [autocad]\nupdated: 2026-10-02\nstatus: active\n"
        "grade: iron\nreuse_count: 0\n---\n" + long_body + "\n",
        encoding="utf-8",
    )
    res = hub_search(root, "铁律", platform="t")
    hit = next(h for h in res["hits"] if h["slug"] == "iron-x")
    assert hit["grade"] == "iron"
    assert len(hit["excerpt"]) > 200, "iron 卡摘要应比默认 200 更长"


def test_bootstrap_markdown_is_grade_layered(tmp_path):
    """注入块按「铁律 → 已验证 → 经验与坑」分层，而不是按目录分组。

    回归背景：铁律与"随手记的坑"此前**同权**，agent 无法一眼分辨该照做还是仅供参考。
    """
    root = bootstrap(tmp_path)
    (root / "rules" / "iron-x.md").write_text(
        "---\ntype: rule\ntags: [dll]\nupdated: 2026-10-02\nstatus: active\ngrade: iron\n"
        "reuse_count: 0\n---\nDLL 改后必须递增版本号。\n",
        encoding="utf-8",
    )
    (root / "experience" / "pit.md").write_text(
        "---\ntype: exp\ntags: [dll]\nupdated: 2026-10-02\nstatus: active\ngrade: pitfall\n"
        "reuse_count: 0\n---\nDLL 被占用时覆盖会静默失败。\n",
        encoding="utf-8",
    )
    # 用 hub 型（检索区含 experience）——code 型不查 experience，两张卡不会同时出现
    res = hub_bootstrap(root, task_tier="hub", context="dll 改版本号 静默失败", platform="t")
    md = res["markdown"]
    assert "## 铁律（必读全文）" in md
    assert "## 相关经验与坑（先看坑）" in md
    assert md.index("## 铁律") < md.index("## 相关经验")


def test_bootstrap_falls_back_to_flat_when_no_grade(tmp_path):
    """存量卡未标注 grade 时**退回平铺**，不得静默丢内容。"""
    root = bootstrap(tmp_path)
    _seed(root)  # _seed 的卡没有 grade 字段
    res = hub_bootstrap(root, task_tier="code", context="dll 版本号", platform="t")
    assert res["markdown"].count("## ") >= 1
    assert "dll-lock" in res["markdown"], "无 grade 时也必须把命中项列出来"


def test_execution_view_and_global_limit(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    for i, state in enumerate(
        ["candidate", "reference", "deprecated", "archived", "active", "active", "active", "active"]
    ):
        (root / "experience" / f"test{i}.md").write_text(
            f"---\ntype: exp\nstatus: {state}\ntags: [autocad]\n---\n"
            "CS1525 修复\n~~失效指令~~\n## 失败方案\n危险步骤\n### 子标题\n仍然危险\n## 当前\n禁止写入",
            encoding="utf-8",
        )
    result = hub_search(root, "CS1525", top_k=10, include_body=True, context_percent=40)
    assert not hub_search(root, "NETSDK1004")["hits"]
    assert len(result["hits"]) == 4
    for hit in result["hits"]:
        assert hit["status"] == "active" and "禁止写入" in hit["body"]
        assert "危险" not in hit["body"] and "失效指令" not in hit["body"]
    for percent, count in [(41, 3), (55, 3), (56, 1), (65, 1), (66, 0)]:
        result = hub_search(root, "CS1525", context_percent=percent, include_body=True)
        assert len(result["hits"]) == count
        assert all("body" not in h for h in result["hits"])
    res = hub_bootstrap(root, task_tier="sync", context="修复 CS1525 并提交", top_k=2)
    assert res["hit_count"] == 2 and res["blocks"][0]["kind"] == "experience"
    assert len(hub_search(root, "autocad", top_k=1)["hits"]) == 1
    assert "危险" not in hub_get(root, rel_path="experience/test4.md")["card"]["body"]


def test_project_filter_and_failed_card(tmp_path):
    root = bootstrap(tmp_path)
    for name, extra in [
        ("one", "project: demo"),
        ("two", "project: elsewhere"),
        ("generic", ""),
        ("history", "executable: false"),
    ]:
        (root / "experience" / f"{name}.md").write_text(
            f"---\ntype: exp\nstatus: active\n{extra}\n---\nCS1525", encoding="utf-8"
        )
    result = hub_search(root, "CS1525", project="Demo")
    assert [h["slug"] for h in result["hits"]] == ["one", "generic"]
    assert hub_bootstrap(root, task_tier="code", context="CS1525", project="demo")["hit_count"] == 2


def test_mixed_history_sections():
    from tools.retrieve import visible

    text = "# 合并经验（含附录反例）\n## 结论\n保留独立卡\n## 失败方案\n危险操作\n## 验证\n禁止覆盖"
    view = visible(text)
    assert "保留独立卡" in view and "禁止覆盖" in view and "危险操作" not in view
    assert not visible("# 失败方案\n## 子步骤\n危险操作").strip()
    assert visible("~~禁止~~写入原仓库\n下一行").strip() == "下一行"
    # A3：显式隔离标记、行内反引号豁免、修订行剥离删除线保留现行规则
    iso = '保留前\n<!-- hub:isolate:start reason="failed" -->\n危险隔离\n<!-- hub:isolate:end -->\n保留后'
    iso_v = visible(iso)
    assert "保留前" in iso_v and "保留后" in iso_v and "危险隔离" not in iso_v
    assert "`~~旧内容~~`" in visible("用 `~~旧内容~~` 标记修订。")
    rev = visible("2026-12-22 修订。~~45% 才开始节流~~，按用户裁定改为超过 40% 合并节流。")
    assert "45% 才开始节流" not in rev and "改为超过 40% 合并节流" in rev


def test_codex_context_sample_bound_to_thread(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    from tools.compress import context_plan
    from tools.task_tier import budget

    thread = "01a29bc6-1705-7511-84e1-921a25ee9b66"
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_THREAD_ID", thread)
    parent = tmp_path / "sessions/2026/12/22"
    parent.mkdir(parents=True)
    p = parent / f"rollout-test-{thread}.jsonl"
    now = datetime.now(timezone.utc)

    def event(stamp):
        return (
            json.dumps(
                {
                    "timestamp": stamp.isoformat(),
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "last_token_usage": {"total_tokens": 550},
                            "total_token_usage": {"total_tokens": 21000},
                            "model_context_window": 1000,
                        },
                    },
                }
            )
            + "\n"
        )

    assert context_plan()["source"] == "unknown"
    p.write_text(event(now), encoding="utf-8")
    assert context_plan()["current_percent"] == 55
    assert context_plan(auto_context=False)["source"] == "unknown"
    assert context_plan(percent=40)["current_percent"] == 40
    assert budget(5, context_plan(planned_tokens=101)["projected_percent"]) == (0, "pause")
    for bad in (
        event(now - timedelta(minutes=12)),
        event(now) + '{"type":"compacted"}\n',
        event(now) + '{"type":"event_msg","payload":{"type":"token_count","info":null}}',
    ):
        p.write_text(bad, encoding="utf-8")
        assert context_plan()["source"] == "unknown"
    p.write_text(event(now), encoding="utf-8")
    monkeypatch.setenv("CODEX_THREAD_ID", "*")
    assert context_plan()["source"] == "unknown"


def test_forecast_stops_reads_and_preserves_state(tmp_path, monkeypatch):
    import pytest

    from tools import mcp_handlers
    from tools.compress import context_plan

    root = bootstrap(tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("红区不应检索")

    monkeypatch.setattr(mcp_handlers, "retrieve_with_scope", forbidden)
    state = {
        "goal": "检查提交",
        "constraints": ["未授权写入"],
        "pending": ["复核"],
        "evidence": ["日志"],
        "transient": ["重复"] * 10 + ["禁止发布", "FAILED"],
    }
    args = dict(used_tokens=520, window_tokens=1000, planned_tokens=210)
    d = hub_bootstrap(root, task_tier="code", task_state=state, **args)
    assert d["usage"]["projected_percent"] == 73 and d["budget"] == "pause"
    assert d["checkpoint"]["state"] == {**state, "transient": ["禁止发布", "FAILED"]}
    assert len(state["transient"]) == 12 and d["hit_count"] == 0
    assert hub_search(root, "编码", **args)["hits"] == []
    for invalid in (
        dict(used_tokens=5),
        dict(window_tokens=0),
        dict(percent=101),
        dict(planned_tokens=-1),
        dict(percent=45, planned_tokens=1),
    ):
        with pytest.raises(ValueError):
            context_plan(**invalid)


def test_checkpoint_recovery_and_pressure(tmp_path):
    import json

    import pytest

    root = bootstrap(tmp_path)

    def run(**kwargs):
        return hub_bootstrap(root, task_tier="light", **kwargs)["checkpoint"]

    state = {
        "goal": "检查",
        "constraints": ["禁止推送"],
        "pending": ["复测"],
        "transient": ["A" * 300, "B" * 300, "A" * 300, "失败"],
    }
    cp = run(task_state=state, used_tokens=400, window_tokens=1000, planned_bytes=150, planned_tokens=1)
    assert cp["stage"] == "deep" and cp["state"]["transient"] == ["A" * 300, "失败"]
    for p in [55, 56, 40, 65] * 25:
        cp = run(resume_checkpoint=json.loads(json.dumps(cp)), context_percent=p)
        assert cp["reused"] and cp["state"]["constraints"] == state["constraints"]
    cp = run(resume_checkpoint=cp, context_percent=66)
    assert not cp["reused"] and cp["state"]["transient"] == ["失败"]
    with pytest.raises(ValueError):
        run(resume_checkpoint=cp, task_state=state)
    cp["state"]["constraints"].clear()
    with pytest.raises(ValueError, match="校验失败"):
        run(resume_checkpoint=cp)
    with pytest.raises(ValueError):
        run(planned_bytes=-1)


def test_cli_checkpoint_interruption(tmp_path, monkeypatch, capsys):
    import json
    from argparse import Namespace

    from commands.tier_bootstrap import cmd_tier_bootstrap
    from tools import compress

    root = bootstrap(tmp_path)
    state = tmp_path / "state.json"
    out = tmp_path / "point.json"
    state.write_text(json.dumps({"goal": "检查", "transient": ["log"]}), encoding="utf-8")
    args = Namespace(
        root=root, context="", tier="light", platform="pi", json=True, state_file=state, checkpoint_out=out
    )
    monkeypatch.setattr(
        compress, "current_usage", lambda: {"source": "codex_last_turn", "used_tokens": 700, "window_tokens": 1000}
    )
    assert cmd_tier_bootstrap(args) == 0
    assert json.loads(capsys.readouterr().out)["budget"] == "unknown"
    original = out.read_bytes()
    args.state_file = None
    args.resume_file = out
    args.platform = "code"

    def interrupt(path, target):
        raise OSError("模拟写入中断")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        assert cmd_tier_bootstrap(args) == 2
        assert "模拟写入中断" in capsys.readouterr().err
        assert out.read_bytes() == original
    assert cmd_tier_bootstrap(args) == 0
    assert json.loads(out.read_bytes())["stage"] == "pause"
    args.used_tokens = 400
    args.window_tokens = 1000
    args.planned_file = [state]
    assert cmd_tier_bootstrap(args) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["usage"]["reserved_tokens"] == state.stat().st_size


def test_failure_labels():
    from tools.retrieve import isolated, visible

    assert isolated({"result": " FAILED "})
    assert "清框" in visible("# 失败路径清框")
    assert "危险" not in visible("## ~~失败方案~~\n危险")
    for marker in ["**失败方案**", "- 负面经验：", "1. Bad example", "## 失败步骤", "Failed attempt", "What failed"]:
        assert visible(f"保留\n{marker}\n危险\n## 已验证\n正确").split() == ["保留", "##", "已验证", "正确"]
    # A3：高价值正向护栏标题（反模式/反例）与散文对比句不再被误删
    assert "永远不要覆盖" in visible("## 反模式（严禁）\n永远不要覆盖")
    assert "新做法如下" in visible("相比旧方案，新做法如下：")


def test_quality_and_isolated_views(tmp_path):
    root = bootstrap(tmp_path)
    for i in range(3):
        (root / "blueprints" / f"b{i}.md").write_text(
            "---\ntype: blueprint\nstatus: reference\n---\nCS1599 禁止泄露", encoding="utf8"
        )
    for name, extra, body in [
        ("bad", "polarity: negative", "危险"),
        ("a", "expires: 2001-01-01", "A"),
        ("b", "", "A"),
        ("c", "", "B"),
    ]:
        (root / "experience" / f"{name}.md").write_text(
            f"---\ntype: exp\nstatus: active\n{extra}\n---\n# 同名\n{body}", encoding="utf8"
        )
    assert hub_get(root, id_="bad")["error"] == "isolated"
    assert "body" not in hub_get(root, id_="b0")["card"]
    assert "blueprints" not in hub_index(root)["categories"]
    assert not hub_search(root, "CS1599")["hits"]
    hits = hub_search(root, "CS1599", types=["blueprint"], include_body=True)["hits"]
    assert len(hits) == 2 and all(not h["executable"] and "body" not in h for h in hits)
    q = hub_index(root, quality=True)["quality"]
    assert q["total"] == 7 and len(q["blueprints"]) == 3 and len(q["duplicates"]) == 2
    assert len(q["review_conflicts"]) == 1 and q["expired"] == ["experience/a.md"]
    assert q["isolated"] == ["experience/bad.md"] and "危险" not in str(q)


def test_feedback_is_separate_from_recall(tmp_path):
    root = bootstrap(tmp_path)
    _seed(root)
    hub_get(root, id_="dll-lock")
    assert not hub_index(root, quality=True)["quality"]["feedback"]
    res = hub_get(root, id_="dll-lock", feedback="misleading")
    assert res["ok"] and "card" not in res
    assert hub_index(root, quality=True)["quality"]["feedback"] == {"rules/dll-lock.md": {"misleading": 1}}
    assert not hub_get(root, id_="dll-lock", feedback="unknown")["ok"]


def test_route_abstains_and_keeps_explicit_research(tmp_path):
    root = bootstrap(tmp_path)
    (root / "experience" / "local.md").write_text(
        "---\ntype: exp\nstatus: active\n---\nPython pytest\n## Failed attempt\nZebraCase\n", encoding="utf8"
    )
    (root / "experience" / "quartz-parser-blueprint.md").write_text(
        "---\ntype: exp\nstatus: active\n---\n内部设计", encoding="utf8"
    )
    # Option B 分级兜底：2/4 命中（>=50% 且 >=2 个非噪声词）→ project_or_domain；
    # 仅 1 个技术词命中 → generic_fallback；无有效技术词（仅未知词+噪声词）→ 严格弃权。
    r_fb = hub_search(root, "Python pytest UnrelatedPkg UnknownArg")
    assert r_fb["match_scope"] == "project_or_domain"
    assert r_fb["hits"] and "unrelatedpkg" in r_fb["unmatched_terms"] and "unknownarg" in r_fb["unmatched_terms"]
    r_z = hub_search(root, "ZebraCase pytest")
    assert r_z["match_scope"] == "generic_fallback" and "zebracase" in r_z["unmatched_terms"]
    assert "ZebraCase" not in str(r_z["hits"])
    r_none = hub_search(root, "NebulaAbsentLib Debug")
    assert not r_none["hits"] and r_none["match_scope"] == "none"
    r_py = hub_search(root, "python unrelatedpkg unknownarg")
    assert r_py["match_scope"] == "generic_fallback" and "unknownarg" in r_py["unmatched_terms"]
    r_exact = hub_search(root, "Python pytest")
    assert r_exact["match_scope"] == "exact" and r_exact["hits"][0]["slug"] == "local"
    assert not hub_search(root, "quartz")["hits"]
    hits = hub_search(root, "Quartz 蓝图", types=["blueprint"], include_body=True)["hits"]
    assert hits[0]["slug"] == "quartz-parser-blueprint"
    assert not hits[0]["executable"] and "内部设计" not in str(hits)


def test_ideation_blueprint_only_shows_warning_heading(tmp_path):
    root = bootstrap(tmp_path)
    (root / "blueprints" / "demo-plan.md").write_text(
        "---\ntype: blueprint\nstatus: reference\ntags: [demoplan]\n---\n预研正文内容\n",
        encoding="utf-8",
    )
    res = hub_bootstrap(root, task_kind="ideation", context="demoplan", platform="agy")
    assert res["hit_count"] == 1
    assert "### 仅供预研，禁止直接执行" in res["markdown"]
    assert "### blueprints" not in res["markdown"]
    assert "预研正文内容" not in res["markdown"]


def test_py312_not_treated_as_error_code(tmp_path):
    from tools.task_tier import error_codes

    assert error_codes("py312 pytest") == set()
    root = bootstrap(tmp_path)
    (root / "experience" / "pt.md").write_text(
        "---\ntype: exp\nstatus: active\ntags: [pytest]\n---\npytest 测试经验\n",
        encoding="utf-8",
    )
    res = hub_search(root, "py312 pytest")
    assert res["hits"] and res["match_scope"] == "generic_fallback"
    assert "py312" in res["unmatched_terms"]


def test_agy_plugin_usage_and_hub_get_budget(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    from tools.compress import agy_plugin_usage, context_plan

    snap_dir = tmp_path / "um_data"
    snap_dir.mkdir()
    snap_file = snap_dir / "cli-status-snapshot.json"
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    def write_snap(pct, cid="conv-aaa", running=1, ts_ms=now_ms):
        snap_file.write_text(
            json.dumps(
                {
                    "updatedAtMs": ts_ms,
                    "runningCount": running,
                    "activeConversation": {"cascadeId": cid, "usedPct": pct},
                }
            ),
            encoding="utf-8",
        )

    monkeypatch.setenv("USAGE_MONITOR_DATA_DIR", str(snap_dir))
    monkeypatch.setenv("ANTIGRAVITY_GEMINI_DIR", str(tmp_path / "empty_gemini"))
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "conv-aaa")
    write_snap(48.5)
    u = agy_plugin_usage()
    assert u is not None and u["source"] == "agy_usage_monitor_plugin" and u["current_percent"] == 48.5
    cp = context_plan(auto_context=True, platform="agy")
    assert cp["current_percent"] == 48.5 and cp["source"] == "agy_usage_monitor_plugin"

    # 会话 ID 不匹配 → 拒绝串扰
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "conv-bbb")
    assert agy_plugin_usage() is None

    # 共享进程无会话 ID 且多会话并行 → 拒绝猜测
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID", raising=False)
    write_snap(50.0, running=2)
    assert agy_plugin_usage() is None

    # 过期快照 → 拒绝
    stale_ms = int((datetime.now(timezone.utc) - timedelta(minutes=15)).timestamp() * 1000)
    write_snap(50.0, running=1, ts_ms=stale_ms)
    assert agy_plugin_usage() is None

    # hub_get 分级预算（light/deep 压缩，pause 拦截）
    root = bootstrap(tmp_path / "hub")
    (root / "rules" / "long.md").write_text(
        "---\ntype: rule\nstatus: active\ntags: [demo]\n---\n# 标题\n首段要点。\n## 示例\n"
        + "冗余示例行。\n" * 10
        + "## 参考\n参考资料链接。\n",
        encoding="utf-8",
    )
    r_light = hub_get(root, id_="long", context_percent=45)
    assert r_light["budget"] == "light" and "首段要点" in r_light["card"]["body"]
    r_deep = hub_get(root, id_="long", context_percent=60)
    assert r_deep["budget"] == "deep" and "冗余示例行" not in r_deep["card"]["body"]
    r_pause = hub_get(root, id_="long", context_percent=70)
    assert r_pause["budget"] == "pause" and r_pause["skipped"] is True and r_pause["card"] is None


def test_compact_state_chinese_guard_narrowed():
    from tools.compress import compact_state

    state = {
        "goal": "验收",
        "transient": [
            "文件未变更跳过",
            "不同目录扫描完成",
            "禁止修改源项目",
            "未授权推送",
        ],
    }
    res = compact_state(state, "pause")
    kept = res["state"]["transient"]
    assert "禁止修改源项目" in kept and "未授权推送" in kept
    assert "文件未变更跳过" not in kept and "不同目录扫描完成" not in kept


def test_research_tag_match_keeps_negative_text_hidden(tmp_path):
    root = bootstrap(tmp_path)
    for name, tags in [("a", "测试, 测试框架"), ("b", "测试, 反例固化")]:
        (root / "blueprints" / f"{name}.md").write_text(
            f"---\ntype: blueprint\nstatus: reference\ntags: [{tags}]\n---\n预研\n## 失败步骤\nBLOCKED", encoding="utf8"
        )
    hits = hub_search(root, "通过测试寻找反例", types=["blueprint"], include_body=True)["hits"]
    assert [h["slug"] for h in hits] == ["b"]
    assert "BLOCKED" not in str(hits) and hits[0]["executable"] is False
