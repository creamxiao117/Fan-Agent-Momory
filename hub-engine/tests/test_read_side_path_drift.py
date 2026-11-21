"""读侧口径漂移（D1–D5）回归测试：按日切分日志必须被读侧消费。

背景（2026-11-21 中枢体检）：
query.log **写侧** 自 2026-09-07 起按日切分（`query.log-YYYY-MM-DD.jsonl`），
但 5 个读侧消费方仍硬编码旧单文件 `.sync/state/query.log.jsonl`（最后写入 2026-11-12）
⇒ 读到冻结 2 个多月的化石 ⇒ **静默返回空，而不是报错**。

本文件的夹具一律用**按日切分**日志（而非 legacy 文件），因此在修复前**必红**。
"""

import json
import time
from pathlib import Path

from commands.status import collect_today_metrics
from scripts.bootstrap_hub import bootstrap
from scripts.hub_daily_report import detect_knowledge_gaps
from scripts.missing_query import aggregate
from scripts.query_report import load_records as qr_load_records
from scripts.query_report import report as qr_report
from scripts.real_query_regression import candidates


def _write_daily_log(root: Path, records: list[dict], day: str = "2026-11-21") -> Path:
    """写一条**按日切分**的 query.log（真实写侧形态）。"""
    p = root / ".sync" / "state" / f"query.log-{day}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    return p


def _search(query: str, hit_count: int, ts: str | None = None) -> dict:
    return {
        "ts": ts or time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "action": "search",
        "platform": "test",
        "ok": True,
        "query": query,
        "channel": "semantic",
        "hit_count": hit_count,
    }


# ---------------------------------------------------------------------------
# D1：status.today_metrics —— 快照里的 searches/hit_rate 必须非零
# ---------------------------------------------------------------------------


def test_d1_collect_today_metrics_reads_daily_split_log(tmp_path):
    """D1：按日切分日志里的 search 必须被 today_metrics 统计到（修复前 searches=0）。"""
    root = bootstrap(tmp_path)
    _write_daily_log(
        root,
        [_search("卡住不动", 3), _search("锁文件", 0), _search("检索命中", 5)],
    )

    m = collect_today_metrics(root)

    assert m["searches"] == 3, f"读侧漏读按日切分日志（实际 {m['searches']}）"
    assert m["hits"] == 2, "hit_count>0 的应计入 hits"
    assert m["misses"] == 1, "hit_count==0 的应计入 misses"
    assert m["hit_rate"] == round(2 / 3, 4)


# ---------------------------------------------------------------------------
# D2：hub_daily_report 知识缺口 —— 不得恒空
# ---------------------------------------------------------------------------


def test_d2_detect_knowledge_gaps_reads_daily_split_log(tmp_path):
    """D2：按日切分日志里的零命中查询必须被检出（修复前 total=0）。"""
    root = bootstrap(tmp_path)
    _write_daily_log(
        root,
        [
            {"ts": time.time(), "action": "search", "hit_count": 0, "query": "缺卡查询"},
            {"ts": time.time(), "action": "search", "hit_count": 0, "query": "缺卡查询"},
            {"ts": time.time(), "action": "search", "hit_count": 4, "query": "命中查询"},
        ],
    )

    gap = detect_knowledge_gaps(root / ".sync" / "state")

    assert gap["total"] == 3, f"知识缺口恒空（实际 total={gap['total']}）"
    assert gap["miss"] == 2
    assert gap["top_misses"][0][0] == "缺卡查询"


# ---------------------------------------------------------------------------
# D3：missing_query 补卡候选 —— 不得恒空
# ---------------------------------------------------------------------------


def test_d3_missing_query_aggregate_reads_daily_split_log(tmp_path):
    """D3：按日切分日志里的高频零命中查询必须进候选（修复前候选为空）。"""
    root = bootstrap(tmp_path)
    _write_daily_log(
        root,
        [_search("缺失的知识", 0) for _ in range(3)],
    )

    cands = aggregate(root)

    assert cands, "补卡候选恒空（读侧漏读按日切分日志）"
    assert cands[0]["query"] == "缺失的知识"
    assert cands[0]["stage"].startswith("P0"), "3 次全零命中 ⇒ 应判 P0"


# ---------------------------------------------------------------------------
# D4：query_report —— 平台维度报表 + 坏行不得崩
# ---------------------------------------------------------------------------


def test_d4_query_report_reads_daily_split_log(tmp_path):
    """D4：平台维度报表必须统计到按日切分日志（修复前 platforms 为空）。"""
    root = bootstrap(tmp_path)
    _write_daily_log(
        root,
        [_search("q1", 1), _search("q2", 1), {"action": "get", "platform": "other"}],
    )

    rep = qr_report(root)

    assert rep["total"] == 3, f"平台维度报表恒空（实际 {rep['total']}）"
    assert rep["platforms"]["test"]["search"] == 2


def test_d4_query_report_tolerates_broken_line(tmp_path):
    """D4：坏行（两条 JSON 粘连）必须被**跳过**，**不得抛 JSONDecodeError**。

    真实现场：legacy query.log 第 9 行是两条 JSON 粘连（trae 时代写入时未换行）
    ⇒ 修复前 `python -m scripts.query_report` 直接 **exit 1 崩溃**。

    口径：与姊妹脚本 `missing_query` / `real_query_regression` 一致
    ⇒ **整行跳过**（粘连行内两条记录一并丢失；实测全库仅 1 条坏行，且写侧早已修复）。
    """
    root = bootstrap(tmp_path)
    p = root / ".sync" / "state" / "query.log-2026-11-21.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"action": "search", "platform": "good"}, ensure_ascii=False)
        + "\n"
        + json.dumps({"action": "search", "platform": "a"}, ensure_ascii=False)
        + json.dumps({"action": "search", "platform": "b"}, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )

    recs = qr_load_records(root)  # 修复前：此处抛 JSONDecodeError

    assert len(recs) == 1, f"坏行必须被跳过、且好行必须保留（实际读到 {len(recs)} 条）"
    assert recs[0]["platform"] == "good"


# ---------------------------------------------------------------------------
# D5：record_reuse 补写 query.log ⇒ reuse_ops 口径归一（用户选方案①）
# ---------------------------------------------------------------------------


def test_d5_record_reuse_writes_query_log(tmp_path):
    """D5 方案①：`record_reuse()` 计数成功时必须补写一条 action=reuse 的审计记录。

    修复前：复用事件只落 `reuse_daily.json`，**从不写 query.log**
    ⇒ `reuse_ops` 恒 0（全历史 469 条日志 action=="reuse" 计数 = 0）。
    """
    from tools.mcp_handlers import record_reuse

    root = bootstrap(tmp_path)
    card = root / "rules" / "dll-lock.md"
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(
        "---\ntype: rule\ntags: [autocad]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\n正文。\n",
        encoding="utf-8",
    )

    res = record_reuse(root, ["rules/dll-lock.md"])

    assert res["counted"] == 1, f"复用计数失败：{res}"
    recs = qr_load_records(root)
    reuse_recs = [r for r in recs if r.get("action") == "reuse"]
    assert len(reuse_recs) == 1, f"query.log 未记录复用事件（实际 {len(reuse_recs)} 条）"
    assert reuse_recs[0].get("hit_paths") == ["rules/dll-lock.md"]


def test_d5_reuse_ops_now_nonzero(tmp_path):
    """D5 端到端：发生复用后，`today_metrics.reuse_ops` 必须非零（修复前恒 0）。"""
    from tools.mcp_handlers import record_reuse

    root = bootstrap(tmp_path)
    card = root / "rules" / "dll-lock.md"
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(
        "---\ntype: rule\ntags: [autocad]\nupdated: 2026-08-17\nstatus: active\nreuse_count: 0\n---\n正文。\n",
        encoding="utf-8",
    )
    record_reuse(root, ["rules/dll-lock.md"])

    m = collect_today_metrics(root)

    assert m["reuse_ops"] >= 1, f"reuse_ops 仍恒 0（实际 {m['reuse_ops']}）"


# ---------------------------------------------------------------------------
# 回归：legacy 单一文件（老格式）必须仍被读到（不能改坏兼容口径）
# ---------------------------------------------------------------------------


def test_legacy_log_still_readable(tmp_path):
    """兼容：旧版单一文件 `query.log.jsonl` 仍须被消费（不可因修切分而丢弃历史）。"""
    root = bootstrap(tmp_path)
    p = root / ".sync" / "state" / "query.log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_search("老格式查询", 2), ensure_ascii=False) + "\n", encoding="utf-8")

    rep = qr_report(root)

    assert rep["total"] == 1, "旧格式日志被丢弃（向后兼容被破坏）"


def test_real_query_regression_candidates_read_daily_split_log(tmp_path):
    """`real_query_regression` 候选集也必须读得到按日切分日志（修复前恒空）。"""
    root = bootstrap(tmp_path)
    _write_daily_log(root, [_search("回归候选查询", 0) for _ in range(3)])

    cands = candidates(root, min_count=2)

    assert cands, "回归候选集恒空（读侧漏读按日切分日志）"
    assert cands[0]["query"] == "回归候选查询"
