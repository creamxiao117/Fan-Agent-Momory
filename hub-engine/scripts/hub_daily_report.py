"""飞轮日报生成脚本（微信文字版）

复用 hub_health.py 现场采集中枢快照，排版成微信友好的中文日报文本，
输出到 stdout（供 Hermes cron 定时捕获投递）。

用法：
  python hub_daily_report.py --hub-root <中枢根> --skillhub-root <SkillHub根>

依赖：同目录 hub_health.py（--output 生成 JSON 快照）。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

# hub-engine 根（common.proc 可 import）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.proc import run_utf8  # noqa: E402  (需先 sys.path.insert)

# 微信平台每行长度有限，日报控制行宽
CST = timezone(timedelta(hours=8))

# ---------------------------------------------------------------------------
# 知识缺口检测（改进三）
# ---------------------------------------------------------------------------


def _query_log_paths(target: Path) -> list[Path]:
    """把入参解析成「要读的 query.log 文件列表」。

    - **目录**入参 ⇒ 读该目录下的全部 `query.log*.jsonl`（按日切分 + 旧单文件）；
      若该目录是**中枢根**（含 `.sync/state`），则走 `tools.mcp_audit.query_log_files`。
    - **文件**入参 ⇒ 只读该文件（保持旧调用契约）。
    """
    if not target.is_dir():
        # 文件入参（可能不存在）⇒ 交由调用方判定 not found
        return [target]
    if (target / ".sync" / "state").is_dir():
        try:
            from tools.mcp_audit import query_log_files

            return list(query_log_files(target))
        except ImportError:  # pragma: no cover - 极端环境退化为手工 glob
            pass
    return sorted(target.glob("query.log*.jsonl"))


def detect_knowledge_gaps(query_log_path: Path, *, window_hours: int = 24) -> dict:
    """分析 query.log，统计窗口内未命中卡片的查询，识别知识缺口。

    ⚠️ 2026-11-21 修（**读侧口径漂移**，体检 D2）：原实现只读旧单文件
    `.sync/state/query.log.jsonl`，而写侧自 2026-09-07 起已按日切分
    ⇒ 该文件最后写入停在 2026-11-12 ⇒ 知识缺口**恒空**（真实近 7 天有 25 次检索）。

    修法：入参支持**目录**（中枢根或 state 目录）⇒ 读全部按日切分日志；
    仍支持单文件入参（旧调用契约不变）。判据阈值未放宽。
    """
    target = Path(query_log_path)
    logs = _query_log_paths(target)
    # 「日志不存在」判定（保持旧契约）：
    # - 入参是**文件**（含不存在的路径）⇒ 不存在就报 log not found；
    # - 入参是**目录**⇒ 该目录下没有任何日志文件才算 not found。
    no_logs = not any(Path(f).is_file() for f in logs) if target.is_dir() else not target.exists()
    if no_logs:
        return {
            "total": 0,
            "miss": 0,
            "miss_rate": 0.0,
            "top_misses": [],
            "error": "log not found",
        }

    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    total = 0
    miss = 0
    miss_queries: dict[str, int] = {}

    try:
        for log_file in logs:
            if not log_file.is_file():
                continue
            with open(log_file, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ts = entry.get("ts", 0)
                    if isinstance(ts, (int, float)):
                        entry_time = datetime.fromtimestamp(ts, tz=timezone.utc)
                    else:
                        continue
                    if entry_time < cutoff:
                        continue
                    action = entry.get("action", "")
                    if action not in ("search", "retrieve"):
                        continue
                    total += 1
                    hit_count = entry.get("hit_count", 0)
                    if hit_count == 0:
                        miss += 1
                        q = (entry.get("query") or "").strip()
                        if q:
                            miss_queries[q] = miss_queries.get(q, 0) + 1
    except Exception as exc:
        return {
            "total": total,
            "miss": miss,
            "miss_rate": 0.0,
            "top_misses": [],
            "error": str(exc),
        }

    miss_rate = miss / total if total > 0 else 0.0
    top_misses = sorted(miss_queries.items(), key=lambda x: -x[1])[:5]
    return {
        "total": total,
        "miss": miss,
        "miss_rate": round(miss_rate * 100, 1),
        "top_misses": top_misses,
    }


def _load_6panel(hub_root: Path) -> dict | None:
    """读取 hub_orchestrator.py 写的 6 面板 JSON 供飞轮日报消费。

    返回 None 表示今日还没跑（如 07:50 时 06:00 还没跑过，理论上不会发生）。
    """
    p = hub_root / "system" / "run" / "daily-6panel.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {"_error": str(exc)}


def _panel_lines_skill_health(results: dict) -> list[str]:
    sh = results.get("skill_health", {})
    return [f"  {sh.get('info', {}).get('stdout', '')}"] if sh.get("ok") else ["  ❌ skill_health 失败"]


def _panel_lines_llm_route(results: dict) -> list[str]:
    lr = results.get("llm_route", {})
    if not lr.get("ok"):
        return []
    stdout = lr.get("info", {}).get("stdout", "")
    if "hits: []" in stdout:
        return ["  🟡 LLM 路由：fallback 可用但 LLM 决策无命中（可能是离线或无可用模型）"]
    return [f"  ✅ LLM 路由：{stdout[:60]}"]


def _panel_lines_stale(results: dict) -> list[str]:
    sd = results.get("stale_detect", {})
    if not sd.get("ok"):
        return []
    stdout = sd.get("info", {}).get("stdout", "")
    return [f"  📦 {line.strip()}" for line in stdout.split("\n") if "Stale" in line]


def _panel_lines_gap(results: dict) -> list[str]:
    kg = results.get("knowledge_gap", {})
    if not kg.get("ok"):
        return []
    return [f"  {kg.get('info', {}).get('stdout', '')}"]


def _panel_lines_skill_candidate(results: dict) -> list[str]:
    sc = results.get("skill_candidate", {})
    if not sc.get("ok"):
        return []
    stdout = sc.get("info", {}).get("stdout", "")
    # 提取数字 "生成 N 张"
    return [f"  💡 {line.strip()}" for line in stdout.split("\n") if "生成" in line and "建议" in line]


def _panel_lines_freshness(results: dict) -> list[str]:
    fr = results.get("freshness", {})
    if not fr.get("ok"):
        return []
    stdout = fr.get("info", {}).get("stdout", "")
    return [f"  📅 90 天: {line.strip()}" for line in stdout.split("\n") if "Stale" in line and "60" not in line]


# 面板段落生成器（**顺序即输出顺序**）
_PANEL_FORMATTERS = (
    _panel_lines_skill_health,
    _panel_lines_llm_route,
    _panel_lines_stale,
    _panel_lines_gap,
    _panel_lines_skill_candidate,
    _panel_lines_freshness,
)


def _format_6panel_section(panel: dict | None) -> list[str]:
    """把 6 面板结果格式化为微信友好段落。

    2026-09-25（SPLIT2）：原函数把 6 个面板的内联 if/for 堆在一起（C901=17）⇒
    拆成 6 个 `_panel_lines_*` 生成器 + 此处纯编排（复杂度降到 3）。
    行为**逐字不变**（tests/test_reports_and_health.py 已按段断言）。
    """
    if not panel:
        return []
    if "_error" in panel:
        return [f"  ⚠️ 6 面板结果不可读: {panel['_error']}"]
    results = panel.get("results", {})
    if not results:
        return []

    lines: list[str] = []
    for formatter in _PANEL_FORMATTERS:
        lines.extend(formatter(results))
    return lines


def _format_gap_section(gap: dict) -> list[str]:
    """把知识缺口数据格式化为微信友好的文本段落。

    2026-09-25 COV 修正：原先 `gap["total"]` 直取 ⇒ 传空 dict（`format_report` 的
    `data.get("_gap", {})` 默认值）会 KeyError，**导致整个日报崩**。现全部 .get 兜底。
    """
    if not gap or "error" in gap:
        return []
    total = gap.get("total", 0)
    miss = gap.get("miss", 0)
    miss_rate = gap.get("miss_rate", 0.0)
    top = gap.get("top_misses") or []
    if total == 0:
        return []
    lines = []
    if miss_rate > 20:
        lines.append(f"  🔴 缺口率 {miss_rate}%（{miss}/{total} 条查询未命中）")
    elif miss_rate > 10:
        lines.append(f"  🟡 缺口率 {miss_rate}%（{miss}/{total} 条未命中）")
    else:
        lines.append(f"  🟢 缺口率 {miss_rate}%（{miss}/{total} 条未命中）")
    if top and miss_rate > 10:
        lines.append("  未命中高频主题：")
        for q, cnt in top[:3]:
            display = q[:40] + ("…" if len(q) > 40 else "")
            lines.append(f"    · {display}（{cnt}次）")
    return lines


# 飞轮五档中文名
FLYWHEEL_STAGES_ZH = {
    "ingest": "卡片摄取",
    "build-vectors": "向量构建",
    "dedup": "去重",
    "consolidate": "归纳整理",
    "lint": "纪律检查",
}

# 卡片类型中文名（聚合部分同义键）
CARD_TYPE_ZH = {
    "exp": "经验",
    "experience": "经验",
    "methodology": "方法论",
    "rule": "规则",
    "blueprint": "蓝图",
    "project": "项目",
    "projects": "项目",
    "longterm": "长期",
    "note": "笔记",
}

# 告警等级图标
ALERT_ICON = {"critical": "🚨", "warning": "⚠️", "info": "ℹ️"}


def _collect_snapshot(hub_root: Path, skillhub_root: Path) -> dict:
    """调 hub_health.py 现场生成快照 JSON。"""
    script = Path(__file__).parent / "hub_health.py"
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w", encoding="utf-8") as fh:
        out_path = fh.name
    try:
        # ⚑ run_utf8：解码端 + 产出端同时钉 UTF-8（子进程 hub_health.py 在中文 Windows
        # 默认吐 GBK 字节 ⇒ 之前会 stderr=None ⇒ 失败分支 result.stderr[-500:] 直接 TypeError）
        result = run_utf8(
            [
                sys.executable,
                str(script),
                "--hub-root",
                str(hub_root),
                "--skillhub-root",
                str(skillhub_root),
                "--alert",
                "--output",
                out_path,
            ],
            capture_output=True,
            timeout=180,
        )
        if result.returncode != 0:
            raise RuntimeError(f"hub_health.py 退出码 {result.returncode}: {result.stderr[-500:]}")
        report = Path(out_path)
        if not report.exists() or report.stat().st_size == 0:
            raise RuntimeError("hub_health.py 未产出快照文件")
        return json.loads(report.read_text(encoding="utf-8"))
    finally:
        with contextlib.suppress(OSError):
            Path(out_path).unlink(missing_ok=True)


def _local_now_iso(utc_iso: str) -> str:
    """UTC ISO -> 本地 +08:00 中文可读时间。"""
    try:
        dt = datetime.fromisoformat(utc_iso.replace("Z", "+00:00"))
        dt = dt.astimezone(CST)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        return utc_iso or "未知"


def _score_bar(score: float, width: int = 8) -> str:
    """0-100 分数转 emoji 进度条（实心/空心）。"""
    filled = round(score / 100 * width) if score > 0 else 0
    return "█" * filled + "░" * (width - filled)


def _verdict(score: float) -> str:
    """按分数给一句话评价。"""
    if score >= 85:
        return "优秀"
    if score >= 70:
        return "良好"
    if score >= 55:
        return "需关注"
    if score >= 35:
        return "偏弱"
    return "告急"


def format_report(data: dict) -> str:
    """把快照排版成微信友好的文字版日报。"""
    hs = data.get("health_scores", {})
    overall = hs.get("overall", 0.0)
    card_health = hs.get("card_health", 0.0)
    skill_health = hs.get("skill_health", 0.0)
    flywheel_activity = hs.get("flywheel_activity", 0.0)
    llm_health = hs.get("llm_health", 0.0)

    card_stats = data.get("card_stats", {})
    flywheel_stats = data.get("flywheel_stats", {})
    skill_stats = data.get("skill_stats", {})
    llm_status = data.get("llm_status", {})
    alerts = data.get("alerts", []) or []

    gen_at = _local_now_iso(data.get("generated_at", ""))
    period_days = data.get("period_days", 7)

    lines: list[str] = []
    lines.append("📊 记忆中枢飞轮日报")
    lines.append(f"生成时间 {gen_at} · 统计窗 {period_days} 天")
    lines.append("")

    # 总览
    lines.append(f"【综合评分】{overall:.0f} / 100（{_verdict(overall)}）")
    lines.append(f"  {_score_bar(overall)}")
    lines.append("")

    # 分项
    lines.append("【健康分项】")
    lines.append(f"  🗂 卡片健康  {card_health:.1f}  {_score_bar(card_health)}  {_verdict(card_health)}")
    lines.append(f"  🧩 技能健康  {skill_health:.1f}  {_score_bar(skill_health)}  {_verdict(skill_health)}")
    lines.append(
        f"  🔄 飞轮活跃  {flywheel_activity:.1f}  {_score_bar(flywheel_activity)}  {_verdict(flywheel_activity)}"
    )
    lines.append(f"  🦙 LLM 健康  {llm_health:.1f}  {_score_bar(llm_health)}  {_verdict(llm_health)}")
    lines.append("")

    # 卡片统计
    lines.append("【词条统计】")
    total = card_stats.get("total", 0)
    by_status = card_stats.get("by_status", {})
    by_type = card_stats.get("by_type", {})
    lines.append(
        f"  共 {total} 张 · 生效 {by_status.get('active', 0)} · 归档 {by_status.get('archived', 0)} · 候选 {by_status.get('candidate', 0)} · 参考 {by_status.get('reference', 0)}"
    )
    # 类型聚合（去掉 zero 项，按数量降序）
    type_agg: dict[str, int] = {}
    for key, val in by_type.items():
        zh = CARD_TYPE_ZH.get(key, key)
        type_agg[zh] = type_agg.get(zh, 0) + val
    top_types = sorted(
        ((k, v) for k, v in type_agg.items() if v > 0),
        key=lambda x: -x[1],
    )
    type_str = " · ".join(f"{k} {v}" for k, v in top_types[:6])
    if type_str:
        lines.append(f"  类型：{type_str}")
    lines.append("")

    # 技能统计
    lines.append("【技能统计】")
    s_total = skill_stats.get("total", 0)
    s_status = skill_stats.get("by_status", {})
    lines.append(f"  共 {s_total} 个 · 生效 {s_status.get('active', 0)} · 参考 {s_status.get('reference', 0)}")
    lines.append("")

    # 飞轮五档
    lines.append("【飞轮运转 · 近 7 天】")
    if not flywheel_stats or not any(flywheel_stats.values()):
        lines.append("  本轮窗口内无飞轮运行记录")
    else:
        for stage, count in flywheel_stats.items():
            zh = FLYWHEEL_STAGES_ZH.get(stage, stage)
            mark = "✅" if count > 0 else "⏸"
            lines.append(f"  {mark} {zh}：{count} 次")

    # 6 面板融合（06:00 orchestrator 结果）
    panel6 = data.get("_6panel")
    panel6_lines = _format_6panel_section(panel6)
    if panel6_lines:
        lines.append("【6 面板自检 · 06:00 巡检】")
        lines.extend(panel6_lines)
        lines.append("")

    # LLM 状态
    if llm_status:
        available = llm_status.get("available", False)
        model_count = llm_status.get("model_count", 0)
        resp = llm_status.get("response_time_ms", 0)
        resp_str = f"{resp:.0f}ms" if isinstance(resp, (int, float)) else str(resp)
        state_line = (
            f"  🟢 在线 · {model_count} 个模型 · 响应 {resp_str}" if available else "  🔴 离线（LLM 服务未就绪）"
        )
        # 响应过慢提示
        if available and isinstance(resp, (int, float)) and resp > 2000:
            state_line += " · 响应偏慢"
        lines.append(f"【LLM 服务】{state_line}")
        lines.append("")

    # 知识缺口
    gap = data.get("_gap", {})
    gap_lines = _format_gap_section(gap)
    if gap_lines:
        lines.append("【知识缺口】")
        lines.extend(gap_lines)
        lines.append("")

    # 告警
    if alerts:
        lines.append("【告警提醒】")
        for alert in alerts:
            icon = ALERT_ICON.get(alert.get("level", ""), "⚠️")
            rule = alert.get("rule", "")
            message = alert.get("message", "")
            sugg = alert.get("suggestion", "")
            lines.append(f"  {icon} [{rule}] {message}")
            if sugg:
                lines.append(f"     ↳ 建议：{sugg}")
        lines.append("")

    lines.append("—— 由飞轮日报自动生成 · 数据源 hub-health.json ——")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成飞轮日报文字版")
    parser.add_argument("--hub-root", required=True, help="记忆中枢根目录")
    parser.add_argument("--skillhub-root", required=True, help="SkillHub 根目录")
    parser.add_argument(
        "--json-lines",  # 供调试：顺带打印快照
        action="store_true",
        help="debug: 输出原始 JSON 快照到 stderr",
    )
    args = parser.parse_args()

    hub_root = Path(args.hub_root).resolve()
    skillhub_root = Path(args.skillhub_root).resolve()

    try:
        data = _collect_snapshot(hub_root, skillhub_root)
    except Exception as exc:
        print(f"❌ 飞轮日报生成失败：{exc}", file=sys.stderr)
        return 1

    # 6 面板融合（改进 1+2 落地）
    data["_6panel"] = _load_6panel(hub_root)

    # 知识缺口检测（改进三）
    gap = detect_knowledge_gaps(hub_root)  # 传中枢根 ⇒ 读全部按日切分日志（2026-11-21 修 D2）
    data["_gap"] = gap  # 注入到 data 供 format_report 使用

    if args.json_lines:
        print(json.dumps(data, ensure_ascii=False, indent=2), file=sys.stderr)

    print(format_report(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
