"""hub-health: 采集飞轮健康度数据，供 hub-health.html 使用。

用法:
  python hub_health.py --hub-root <中枢根> --skillhub-root <SkillHub根> [--output <JSON路径>]
  python hub_health.py --hub-root <中枢根> --skillhub-root <SkillHub根> --alert [--alert-days 2]

采集指标:
  1. 飞轮转速：每天沉淀/提炼/萃取次数（基于 .sync/state/ 下的日志文件时间戳）
  2. A/E 发动机命中率：hub-index-build、hub-note-search 的调用统计
  3. B/C/D 维护站清理量：dedup、consolidate、vectorize 的记录数
  4. 技能状态分布：active/reference/deprecated 各多少
  5. 中枢卡片分布：各 type 下的卡片数量
  6. 卡片健康度：状态为 candidate/deprecated 的卡片比例
  7. 自监控告警：连续无产物 / 命中率低 → 输出建议动作
"""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.llm_health import LLMHealthChecker

# 飞轮各阶段对应的脚本
FLYWHEEL_STAGES = {
    "ingest": ["hub-ingest.py"],
    "build-vectors": ["build-vectors.py"],
    "dedup": ["hub-dedup.py"],
    "consolidate": ["hub-consolidate.py"],
    "lint": ["hub-lint.py"],
}


def count_files_by_pattern(directory: Path, pattern: str, days: int = 7) -> dict:
    """统计目录下匹配 pattern 的文件数量，按天分组。"""
    result = {"total": 0, "by_day": {}}
    if not directory.is_dir():
        return result
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=days)
    for f in directory.glob(pattern):
        if not f.is_file():
            continue
        mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
        if mtime >= cutoff:
            date_key = mtime.strftime("%Y-%m-%d")
            result["total"] += 1
            result["by_day"][date_key] = result["by_day"].get(date_key, 0) + 1
    return result


def count_scripts_run(log_dir: Path, days: int = 7) -> dict:
    """统计飞轮脚本的运行次数。"""
    stats = {}
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=days)

    for stage, scripts in FLYWHEEL_STAGES.items():
        stage_count = 0
        for script in scripts:
            script_logs = count_files_by_pattern(log_dir, f"{script}*.log", days=days)
            stage_count += script_logs["total"]
            # 也检查 query.log 中的调用
            query_log = log_dir / "query.log"
            if query_log.is_file():
                try:
                    content = query_log.read_text(encoding="utf-8")
                    for line in content.split("\n"):
                        if script in line:
                            try:
                                ts_str = line.split("|")[0].strip()
                                ts = datetime.fromisoformat(ts_str)
                                if ts >= cutoff:
                                    stage_count += 1
                            except (ValueError, IndexError):
                                pass
                except (OSError, UnicodeDecodeError):
                    pass
        stats[stage] = stage_count
    return stats


def collect_card_stats(hub_root: Path) -> dict:
    """采集中枢卡片统计。"""
    card_dirs = [
        "experience",
        "methodology",
        "rules",
        "blueprints",
        "projects",
        "longterm",
    ]
    type_counts = Counter()
    status_counts = Counter()
    card_details = []

    for d in card_dirs:
        dir_path = hub_root / d
        if not dir_path.is_dir():
            continue
        for md_file in dir_path.glob("*.md"):
            # 读取 frontmatter
            content = md_file.read_text(encoding="utf-8")
            fm_match = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
            card_type = d
            card_status = "active"
            if fm_match:
                fm_text = fm_match.group(1)
                type_m = re.search(r"^type:\s*(\S+)", fm_text, re.MULTILINE)
                status_m = re.search(r"^status:\s*(\S+)", fm_text, re.MULTILINE)
                if type_m:
                    card_type = type_m.group(1)
                if status_m:
                    card_status = status_m.group(1)
            type_counts[card_type] += 1
            status_counts[card_status] += 1
            card_details.append(
                {
                    "path": str(md_file.relative_to(hub_root)),
                    "type": card_type,
                    "status": card_status,
                }
            )

    return {
        "total": len(card_details),
        "by_type": dict(type_counts),
        "by_status": dict(status_counts),
        "cards": card_details,
    }


def _resolve_skills_root(skillhub_root: Path) -> Path | None:
    """定位真正的技能目录（兼容两种布局 + 容忍调用方重复拼 /skills）。"""
    if skillhub_root is None:
        return None
    for cand in (skillhub_root, skillhub_root / "skills"):
        if not cand.is_dir():
            continue
        if next(cand.rglob("SKILL.md"), None) or next(cand.rglob("skill.yaml"), None):
            return cand
    return None


def collect_skill_stats(skillhub_root: Path) -> dict:
    """采集技能统计（同时支持 SkillHub 的 skill.yaml 与 Hermes 的 SKILL.md）。"""
    skills_root = _resolve_skills_root(skillhub_root)
    status_counts = Counter()
    skills = []

    if skills_root is None:
        return {"total": 0, "by_status": {}, "skills": [], "source": "missing"}

    # 两种布局都认：SkillHub 的 skill.yaml + Hermes 的 SKILL.md（YAML frontmatter）
    files = sorted(skills_root.rglob("skill.yaml")) + sorted(skills_root.rglob("SKILL.md"))
    import yaml

    for yaml_file in files:
        try:
            text = yaml_file.read_text(encoding="utf-8")
            try:
                if yaml_file.name == "SKILL.md":
                    fm = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
                    data = (yaml.safe_load(fm.group(1)) if fm else None) or {}
                else:
                    data = yaml.safe_load(text) or {}
            except yaml.YAMLError:
                # frontmatter 损坏也仍登记该技能（按目录名 + active），避免静默少算
                data = {}
            name = data.get("name", yaml_file.parent.name)
            # SKILL.md 无 status 字段 ⇒ 目录内已安装即视为 active
            # （旧版默认 "unknown" ⇒ active 恒 0 ⇒ 技能分恒 0，属"读不到 0"冒充"真 0"）
            status = data.get("status") or "active"
            reuse = data.get("reuse_count", 0)
            status_counts[status] += 1
            rel_path = str(yaml_file.parent.relative_to(skills_root))
            skills.append(
                {
                    "name": name,
                    "status": status,
                    "reuse_count": reuse,
                    "path": rel_path,
                }
            )
        except (OSError, ValueError, yaml.YAMLError):
            continue

    return {
        "total": len(skills),
        "by_status": dict(status_counts),
        "skills": sorted(skills, key=lambda x: x["name"]),
        "source": str(skills_root),
    }


def collect_flywheel_activity(hub_root: Path, days: int = 7) -> dict:
    """飞轮活跃度：读真实日志 .sync/state/flywheel-log.json 按「最近运行」打分。

    旧实现数 `.sync/logs/<script>*.log`，本机无该目录 ⇒ 恒 0（假告警，权重 0.2）。
    打分：100 - 8×距今天数（0 天=100，5 天=60，≥13 天=0）——与中枢既有卡实测口径一致。
    无日志/无日期 ⇒ available=False，**不冒充 0 分**。
    """
    out = {
        "available": False,
        "source": ".sync/state/flywheel-log.json",
        "runs_in_window": 0,
        "last_run_date": None,
        "days_since_last": None,
        "score": None,
    }
    log = hub_root / ".sync" / "state" / "flywheel-log.json"
    if not log.is_file():
        return out
    try:
        entries = json.loads(log.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(entries, list) or not entries:
        return out
    dates = sorted({e.get("date") for e in entries if isinstance(e, dict) and e.get("date")})
    if not dates:
        return out
    try:
        days_since = (datetime.now(tz=timezone.utc).date() - datetime.fromisoformat(dates[-1]).date()).days
    except ValueError:
        return out
    cutoff_day = (datetime.now(tz=timezone.utc) - timedelta(days=days)).date().isoformat()
    out.update(
        {
            "available": True,
            "runs_in_window": sum(1 for d in dates if d >= cutoff_day),
            "last_run_date": dates[-1],
            "days_since_last": days_since,
            "score": round(max(0.0, 100.0 - 8.0 * days_since), 1),
        }
    )
    return out


def _configured_llm_base() -> str:
    """本地 LLM 端点基址：从单源配置 `local_chat.url` 取（2026-12-15：原写死 127.0.0.1:1234，
    LM Studio 卸载换 Strata 8080 后探针会测错端口 ⇒ 不可用假红）。"""
    try:
        from common.config import load_engine_config

        url = str(((load_engine_config() or {}).get("local_chat") or {}).get("url") or "").strip()
        if "/v1/" in url:
            return url.rsplit("/v1/", 1)[0]
        if url:
            return url.rstrip("/")
    except Exception:
        pass
    return "http://127.0.0.1:1234"


def collect_llm_status() -> dict:
    """采集本地 LLM 服务状态（端点取配置，不写死端口）。"""
    try:
        checker = LLMHealthChecker.get_instance(_configured_llm_base())
        status = checker.get_status()
        return {
            "available": status.available,
            "url": status.url,
            "models": status.models,
            "model_count": len(status.models),
            "response_time_ms": round(status.response_time * 1000, 1),
            "last_check": datetime.fromtimestamp(status.last_check, tz=timezone.utc).isoformat()
            if status.last_check
            else None,
            "last_error": status.last_error,
        }
    except Exception as e:
        return {
            "available": False,
            "error": str(e),
        }


def compute_health_score(
    card_stats: dict,
    skill_stats: dict,
    flywheel_stats: dict,
    llm_status: dict | None = None,
    flywheel_activity: dict | None = None,
) -> dict:
    """计算飞轮健康度评分（0-100）。不可用分项记 None 并从权重中剔除。"""
    scores = {}

    # 1. 卡片健康度：active 占比（无可读卡片 ⇒ None，不冒充 0）
    # .get 兜底：调用方传入残缺统计（如 {} 或仅部分字段）时不应崩（2026-09-25 COV 实测崩过）
    total_cards = card_stats.get("total", 0)
    active_cards = (card_stats.get("by_status") or {}).get("active", 0)
    scores["card_health"] = round((active_cards / total_cards) * 100, 1) if total_cards else None

    # 2. 技能健康度：active 占比（同上）
    total_skills = skill_stats.get("total", 0)
    active_skills = (skill_stats.get("by_status") or {}).get("active", 0)
    scores["skill_health"] = round((active_skills / total_skills) * 100, 1) if total_skills else None

    # 3. 飞轮活跃度：优先用真实日志口径（collect_flywheel_activity）
    fa = flywheel_activity or {}
    if fa.get("available") and fa.get("score") is not None:
        scores["flywheel_activity"] = round(float(fa["score"]), 1)
    else:
        # 回退旧的"阶段数"口径：确实数到活动才给分，否则 None
        active_stages = sum(1 for v in flywheel_stats.values() if v > 0)
        scores["flywheel_activity"] = (
            round((active_stages / len(FLYWHEEL_STAGES)) * 100, 1) if active_stages and FLYWHEEL_STAGES else None
        )

    # 4. 本地 LLM 健康度
    # ⚠️ 2026-09-25 修正：原先默认 100.0（“未检查”当满分），与下方“读不到 ≠ 不健康”的
    # 权重归一口径**相矛盾**——会把未知一律算成满分，抬高 overall。现改为 None（从权重剔除）。
    llm_health: float | None = None
    if llm_status:
        if not llm_status.get("available", False):
            llm_health = 0.0  # 本地 LLM 不可用
        else:
            # 响应时间评分（<100ms = 100分, <500ms = 80分, 其他 = 60分）
            response_time = llm_status.get("response_time_ms", 1000)
            if response_time < 100:
                llm_health = 100.0
            elif response_time < 500:
                llm_health = 80.0
            else:
                llm_health = 60.0
    scores["llm_health"] = round(llm_health, 1) if llm_health is not None else None

    # 总分：跳过不可用分项并按可用权重归一化（"读不到" ≠ "不健康"）
    parts = [
        (scores.get("card_health"), 0.25),
        (scores.get("skill_health"), 0.35),
        (scores.get("flywheel_activity"), 0.2),
        (scores.get("llm_health"), 0.2),
    ]
    num = sum(v * w for v, w in parts if v is not None)
    den = sum(w for v, w in parts if v is not None)
    scores["overall"] = round(num / den, 1) if den else None
    scores["_weight_available"] = round(den, 2)

    return scores


def _alert_no_recent_productivity(hub_root: Path, alert_days: int) -> list[dict]:
    """规则 1：连续 N 天无飞轮产物 → 建议触发 auto_flywheel。

    读 `.sync/state/flywheel-log.json` 取最近 30 条记录的日期集合；窗口内为空才告警。
    文件缺失/损坏/日期非法一律静默跳过（健康检查不该因为日志坏了而假报）。
    """
    recent_log = hub_root / ".sync" / "state" / "flywheel-log.json"
    if not recent_log.is_file():
        return []
    try:
        logs = json.loads(recent_log.read_text(encoding="utf-8"))
        if not isinstance(logs, list) or not logs:
            return []
        recent_dates = {entry.get("date", "") for entry in logs[-30:] if entry.get("date")}
        from datetime import date
        from datetime import timedelta as td

        today = datetime.now(timezone.utc).date()
        days_with_logs = [d for d in recent_dates if (today - date.fromisoformat(d)) <= td(days=alert_days)]
    except (json.JSONDecodeError, ValueError, OSError):
        return []
    if days_with_logs:
        return []
    return [
        {
            "level": "warning",
            "rule": "no_recent_productivity",
            "message": f"最近 {alert_days} 天无飞轮产物，建议触发 auto_flywheel",
            "suggestion": f"python auto_flywheel.py --root {hub_root}",
        }
    ]


def _alert_low_hit_rate(hub_root: Path) -> list[dict]:
    """规则 2：命中率 < 30% → 建议触发 missing_query 补 tag。

    日志按日切分（`tools.mcp_audit.query_log_files`）与旧版单一文件都兼容；
    无 search 记录或读取失败时不告警（缺少证据 ≠ 命中率低）。
    """
    try:
        from tools.mcp_audit import query_log_files

        log_files = query_log_files(hub_root)
    except ImportError:
        log_files = [hub_root / ".sync" / "state" / "query.log.jsonl"]

    records: list[dict] = []
    try:
        for log_file in log_files or []:
            if not log_file.is_file():
                continue
            for line in log_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except (OSError, UnicodeDecodeError):
        return []

    searches = [r for r in records if r.get("action") == "search"]
    if not searches:
        return []
    total_searches = len(searches)
    zero_hits = sum(1 for r in searches if int(r.get("hit_count") or 0) == 0)
    hit_rate = 1 - (zero_hits / max(total_searches, 1))
    if hit_rate >= 0.3:
        return []
    return [
        {
            "level": "warning",
            "rule": "low_hit_rate",
            "message": f"最近命中率 {hit_rate:.0%}，低于 30% 阈值",
            "suggestion": f"python missing_query.py --root {hub_root} --auto-apply-p1",
        }
    ]


def _alert_active_zero_reuse(skill_stats: dict, hub_root: Path, skillhub_root: Path) -> list[dict]:
    """规则 3：active 技能里有零复用的 → 建议 run smoke-test 或标 deprecated。"""
    zero_reuse_active = [
        s["name"]
        for s in skill_stats.get("skills", [])
        if s.get("status") == "active" and int(s.get("reuse_count", 0) or 0) == 0
    ]
    if not zero_reuse_active:
        return []
    return [
        {
            "level": "info",
            "rule": "active_zero_reuse",
            "message": (f"{len(zero_reuse_active)} 个 active 技能零复用，建议 run smoke-test 或标记 deprecated"),
            "skills": zero_reuse_active[:10],
            "suggestion": (f"python flywheel.py smoke --hub-root {hub_root} --skillhub-root {skillhub_root} --promote"),
        }
    ]


def _alert_llm_unavailable() -> list[dict]:
    """规则 4：本地 LLM 不可用 → critical（唯一阻断级告警）。"""
    llm_status = collect_llm_status()
    if llm_status.get("available", True):
        return []
    return [
        {
            "level": "critical",
            "rule": "ollama_unavailable",
            "message": f"本地 LLM 服务不可用: {llm_status.get('last_error', '未知错误')}",
            "suggestion": "检查本地 LLM（Strata :8080）是否在运行；去重/周检会自动 ensure_local_llm 拉起",
        }
    ]


def check_alerts(
    hub_root: Path,
    skillhub_root: Path,
    card_stats: dict,
    skill_stats: dict,
    flywheel_stats: dict,
    alert_days: int = 2,
) -> list[dict]:
    """自监控告警检查。四条规则各自独立、任一失败不影响其它。

    规则:
      1. 连续 N 天无新产物 → 建议触发飞轮
      2. 命中率 < 30% → 建议触发 missing_query 补 tag
      3. active 技能中有零复用的 → 建议 run smoke-test
      4. 本地 LLM 不可用 → critical

    2026-09-25（SPLIT2）：由单函数 117 行（C901=22）拆成 4 个 `_alert_*` 规则函数 +
    此处纯编排（复杂度降到 1）。行为不变（tests/test_reports_and_health.py 已按规则断言）。
    """
    alerts: list[dict] = []
    alerts += _alert_no_recent_productivity(hub_root, alert_days)
    alerts += _alert_low_hit_rate(hub_root)
    alerts += _alert_active_zero_reuse(skill_stats, hub_root, skillhub_root)
    alerts += _alert_llm_unavailable()
    return alerts


def _dash_lint(hub_root: Path) -> dict:
    try:
        from tools.lint import lint as _lint

        rep = _lint(hub_root)
    except Exception:
        return {}
    return {
        "orphans": len(rep.get("orphans") or []),
        "ghosts": len(rep.get("ghosts") or []),
        "stale": len(rep.get("stale") or []),
        "invalid": int(rep.get("invalid") or 0),
        "schema_drift": len(rep.get("schema_drift") or []),
        "type_dir_mismatch": len(rep.get("type_dir_mismatch") or []),
        "platform_memory_residue": len(rep.get("platform_memory_residue") or []),
        "platform_memory_ratchet": len(rep.get("platform_memory_ratchet") or []),
    }


def _dash_platforms(hub_root: Path) -> list:
    try:
        from scripts.platform_healthcheck import run_healthcheck

        return run_healthcheck(hub_root)
    except Exception:
        return []


def _dash_queues(hub_root: Path) -> dict:
    try:
        state = hub_root / ".sync" / "state"
        drafts: dict[str, int] = {}
        ddir = hub_root / ".sync" / "drafts"
        if ddir.is_dir():
            for sub in sorted(ddir.iterdir()):
                if sub.is_dir():
                    drafts[sub.name.replace("_draft", "")] = len(list(sub.glob("*.md")))
        pend = hub_root / ".sync" / "pending"
        conf = hub_root / ".sync" / "conflicts"
        arch_n = None
        cand_files = sorted(state.glob("archive_candidates*.json"))
        if cand_files:
            try:
                arch_n = len(json.loads(cand_files[-1].read_text(encoding="utf-8")))
            except (OSError, ValueError):
                arch_n = None
        reuse_pending = 0
        rc = state / "reuse_counts.json"
        if rc.is_file():
            try:
                reuse_pending = len(json.loads(rc.read_text(encoding="utf-8")) or {})
            except (OSError, ValueError):
                reuse_pending = 0
        return {
            "drafts": drafts,
            "drafts_total": sum(drafts.values()),
            "pending": len(list(pend.glob("*.md"))) if pend.is_dir() else 0,
            "conflicts": len(list(conf.glob("*.md"))) if conf.is_dir() else 0,
            "archive_candidates": arch_n,
            "reuse_pending": reuse_pending,
        }
    except Exception:
        return {}


def _dash_llm(hub_root: Path, llm_status: dict) -> dict:
    out: dict = {}
    try:
        from common.config import load_engine_config

        cfg = load_engine_config() or {}
        emb = cfg.get("embed") or {}
        out["llm_routing"] = cfg.get("llm_routing") or {}
        out["embed_model"] = str(emb.get("model") or "")
        out["embed_dim"] = emb.get("dim")
        out["model_main"] = str(((cfg.get("local_chat") or {}).get("model")) or "")
        models: dict[str, str] = {}
        if llm_status.get("available"):
            for m in (llm_status.get("models") or [])[:6]:
                models[str(m)] = "served"
        vdb = hub_root / ".sync" / "vector.db"
        if vdb.is_file():
            import sqlite3

            con = sqlite3.connect(str(vdb))
            try:
                meta = dict(con.execute("select key, value from db_meta").fetchall())
                rows = con.execute("select count(*) from docs").fetchone()[0]
            finally:
                con.close()
            models["vector.db"] = f"{meta.get('embed_model', '?')} · dim={meta.get('embed_dim', '?')} · rows={rows}"
            out["vector"] = {"rows": rows, **meta}
        out["llm_models"] = models
    except Exception:
        pass
    return out


def _dash_trend_logs(hub_root: Path) -> dict:
    out: dict = {}
    try:
        mp = hub_root / ".sync" / "state" / "metrics.jsonl"
        if mp.is_file():
            lines = [ln for ln in mp.read_text(encoding="utf-8").splitlines() if ln.strip()][-14:]
            out["trend"] = [json.loads(ln) for ln in lines]
    except Exception:
        out["trend"] = []
    try:
        lg = hub_root / "retro" / "log.md"
        if lg.is_file():
            out["retro_tail"] = [ln for ln in lg.read_text(encoding="utf-8").splitlines() if ln.strip()][-20:]
        wr = hub_root / "system" / "run" / "weekly-health-review.md"
        if wr.is_file():
            out["weekly_review"] = wr.read_text(encoding="utf-8")[:6000]
    except Exception:
        pass
    return out


def collect_dashboard_data(hub_root: Path, skillhub_root: Path | None = None, days: int = 7) -> dict:
    """看板数据采集（2026-12-15 升级）：在原有飞轮健康度之上补全「能看出问题」的面。

    分区：health_scores / alerts / card_stats / skill_stats / flywheel / llm / lint /
    platforms（统一健康检查）/ queues（草稿·pending·conflicts）/ vector /
    trend（metrics.jsonl 尾部）/ retro_tail / weekly_review。
    每个分区独立 try：**单项采集失败不得拖垮整张看板**（宁缺不假）。
    """
    hub_root = Path(hub_root)
    data: dict = {
        "generated_at": datetime.now(tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S +0800"),
        "hub_root": str(hub_root),
        "period_days": days,
    }
    card_stats = collect_card_stats(hub_root)
    try:
        skill_stats = collect_skill_stats(Path(skillhub_root)) if skillhub_root else {}
    except Exception:
        skill_stats = {}
    flywheel_stats = count_scripts_run(hub_root / ".sync" / "logs", days=days)
    llm_status = collect_llm_status()
    flywheel_activity = collect_flywheel_activity(hub_root, days=days)
    scores = compute_health_score(card_stats, skill_stats, flywheel_stats, llm_status, flywheel_activity)
    try:
        alerts = (
            check_alerts(hub_root, Path(skillhub_root), card_stats, skill_stats, flywheel_stats)
            if skillhub_root
            else []
        )
    except Exception:
        alerts = []
    # 看板只嵌**瘦身版**统计（原始 card_stats/skill_stats 带全量条目列表 ⇒ 单份数据就 130KB+）
    card_slim = {k: card_stats.get(k) for k in ("total", "by_status", "by_type")}
    skill_slim: dict = {k: skill_stats.get(k) for k in ("total", "by_status")}
    if skill_stats.get("skills"):
        skill_slim["skills"] = [
            {"name": s.get("name"), "status": s.get("status"), "reuse_count": s.get("reuse_count", 0)}
            for s in skill_stats["skills"][:30]
        ]
    data.update(
        health_scores=scores,
        card_stats=card_slim,
        skill_stats=skill_slim,
        flywheel_stats=flywheel_stats,
        flywheel_activity=flywheel_activity,
        llm_status=llm_status,
        alerts=alerts,
        lint=_dash_lint(hub_root),
        platforms=_dash_platforms(hub_root),
        queues=_dash_queues(hub_root),
    )
    data.update(_dash_llm(hub_root, llm_status))
    data.update(_dash_trend_logs(hub_root))
    return data


def render_dashboard_html(data: dict) -> str:
    """把数据嵌入自包含 HTML 模板（无外网依赖，双击可开；`--serve` 时可点刷新）。"""
    tpl = Path(__file__).resolve().parents[1] / "templates" / "hub_dashboard.html"
    html = tpl.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return html.replace("/*__DATA__*/null", payload, 1)


def _weekly_prompt(data: dict) -> str:
    """周检提示词：只给实测数据，要求结论 + 行动项（中文，不编造）。"""
    compact = {
        "健康分": data.get("health_scores"),
        "告警": data.get("alerts"),
        "卡片": {k: (data.get("card_stats") or {}).get(k) for k in ("total", "by_status", "by_type")},
        "体检": data.get("lint"),
        "平台": [
            {"platform": p.get("platform"), "status": p.get("status"), "issues": p.get("issues")}
            for p in (data.get("platforms") or [])
        ],
        "队列": data.get("queues"),
        "本地LLM": {
            "available": (data.get("llm_status") or {}).get("available"),
            "model": data.get("model_main"),
            "routing": data.get("llm_routing"),
            "embed": [data.get("embed_model"), data.get("embed_dim")],
        },
        "向量库": data.get("vector"),
    }
    return (
        "你是统一记忆中枢（跨平台 AI 记忆库）的周检助手。根据下面的实测数据，用中文写一份简明周检报告。\n"
        "要求：\n"
        "1. 第一行给「总评」：健康 / 需关注 / 需修复（选一个），并用一句话说明理由。\n"
        "2. 列 3~5 条结论（只根据数据，数据不足就直说数据不足，不得编造）。\n"
        "3. 列 0~3 条优先行动项，每条带具体命令或文件名。\n"
        "4. 直接输出 Markdown，不要寒暄。\n\n"
        "## 实测数据\n"
        f"```json\n{json.dumps(compact, ensure_ascii=False, indent=1)}\n```\n"
    )


def run_weekly_review(
    hub_root: Path, skillhub_root: Path | None = None, *, difficulty: str = "hard", write: bool = True
) -> dict:
    """每周健康检查交给本地 qwen4（2026-12-15 用户裁定）：先 ensure 本地 LLM → 采数 → 让模型写周检报告。"""
    from tools.llm_health import ensure_local_llm

    ens = ensure_local_llm()
    data = collect_dashboard_data(hub_root, skillhub_root)
    prompt = _weekly_prompt(data)
    text = ""
    err = ""
    try:
        from engine import smart_chat

        text = smart_chat(prompt, hub_root, difficulty=difficulty)
    except Exception as exc:  # noqa: BLE001 - 周检失败要如实落盘，不静默
        err = f"{type(exc).__name__}: {exc}"
    head = (
        f"# 中枢周检报告（{datetime.now(tz=timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')}）\n\n"
        f"> 生成：本地 qwen4（`llm_routing.{difficulty}` 推理档）· ensure：{ens.get('message', '')}\n\n"
    )
    body = text.strip() if text.strip() else f"（本地 LLM 未产出；err={err}）"
    # 模型自带的顶层 H1 去掉（否则与上方标题双 H1 ⇒ markdownlint MD025）
    _lines = body.splitlines()
    if _lines and _lines[0].startswith("# "):
        body = "\n".join(_lines[1:]).lstrip() or body
    md = head + body + "\n"
    out = Path(hub_root) / "system" / "run" / "weekly-health-review.md"
    if write:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
    return {"path": str(out), "chars": len(body), "err": err, "ensure": ens["message"], "text": body}


def serve_dashboard(hub_root: Path, skillhub_root: Path | None, port: int = 8899) -> None:
    """本地看板服务：每次请求重新采数（所以页面上的刷新按钮拿得到最新值）。"""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server 约定
            data = collect_dashboard_data(hub_root, skillhub_root)
            if self.path.startswith("/api/data"):
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            else:
                body = render_dashboard_html(data).encode("utf-8")
                ctype = "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):  # 静默访问日志
            return

    print(f"看板已启动: http://127.0.0.1:{port}/   （Ctrl+C 退出；刷新按钮 = 重新采数）")
    ThreadingHTTPServer(("127.0.0.1", port), _H).serve_forever()


def main():
    parser = argparse.ArgumentParser(description="飞轮健康度数据采集 + 看板渲染 + 周检")
    parser.add_argument("--hub-root", required=True, help="记忆中枢根目录")
    parser.add_argument("--skillhub-root", default=None, help="SkillHub 根目录（可选，缺则跳过技能统计）")
    parser.add_argument("--output", help="输出 JSON 文件路径")
    parser.add_argument("--days", type=int, default=7, help="统计天数")
    parser.add_argument("--alert", action="store_true", help="运行自监控告警检查")
    parser.add_argument("--alert-days", type=int, default=2, help="告警检查的天数窗口")
    parser.add_argument(
        "--dashboard-format",
        action="store_true",
        help="输出 dashboard 专用格式（hub_health 顶层结构）",
    )
    parser.add_argument(
        "--html",
        nargs="?",
        const=str(Path("__DEFAULT__")),
        default=None,
        help="渲染交互看板 HTML（缺省写到 <hub>/../hub-health.html）",
    )
    parser.add_argument("--serve", type=int, default=None, help="启动本地看板服务（每次请求重新采数）")
    parser.add_argument("--weekly-review", action="store_true", help="让本地 qwen4 生成周检报告（先 ensure LLM）")
    args = parser.parse_args()

    hub_root = Path(args.hub_root).resolve()
    skillhub_root = Path(args.skillhub_root).resolve() if args.skillhub_root else None
    log_dir = hub_root / ".sync" / "logs"

    # ── 看板服务（阻塞，不先跑下面的 JSON 采集）──
    if args.serve is not None:
        serve_dashboard(hub_root, skillhub_root, port=args.serve)
        return 0

    # ── 周检（qwen4）：先 ensure 本地 LLM，再采数→出报告（同时刷新看板）──
    if args.weekly_review:
        res = run_weekly_review(hub_root, skillhub_root)
        print(f"周检已写: {res['path']}（{res['chars']} 字符，ensure: {res['ensure']}）")
        print(res["text"][:2000])

    # ── 交互看板 HTML ──
    if args.html is not None:
        data = collect_dashboard_data(hub_root, skillhub_root, days=args.days)
        out_html = hub_root.parent / "hub-health.html" if args.html == str(Path("__DEFAULT__")) else Path(args.html)
        out_html.write_text(render_dashboard_html(data), encoding="utf-8")
        print(f"看板已写: {out_html}")
        if not args.output and not args.alert and not args.weekly_review:
            return 0

    # 采集各项数据
    card_stats = collect_card_stats(hub_root)
    skill_stats = collect_skill_stats(skillhub_root) if skillhub_root else {}
    flywheel_stats = count_scripts_run(log_dir, days=args.days)
    llm_status = collect_llm_status()
    flywheel_activity = collect_flywheel_activity(hub_root, days=args.days)
    health_scores = compute_health_score(card_stats, skill_stats, flywheel_stats, llm_status, flywheel_activity)

    report = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "period_days": args.days,
        "llm_status": llm_status,
        "flywheel_stats": flywheel_stats,
        "card_stats": card_stats,
        "skill_stats": skill_stats,
        "health_scores": health_scores,
    }

    # 告警检查
    if args.alert:
        alerts = check_alerts(
            hub_root,
            skillhub_root,
            card_stats,
            skill_stats,
            flywheel_stats,
            alert_days=args.alert_days,
        )
        report["alerts"] = alerts
        if alerts:
            print("=== ⚠️ 飞轮自监控告警 ===")
            for alert in alerts:
                level_icon = {"warning": "⚠️", "info": "ℹ️", "critical": "🚨"}.get(alert["level"], "⚠️")
            # Ollama 告警使用特殊图标
            if alert.get("rule") == "ollama_unavailable":
                level_icon = "🦙"
                print(f"  {level_icon} [{alert['rule']}] {alert['message']}")
                if alert.get("suggestion"):
                    print(f"     建议: {alert['suggestion']}")
        else:
            print("=== ✅ 飞轮健康度良好，无告警 ===")

    # 输出格式
    if args.dashboard_format:
        # 构建 dashboard 专用顶层 hub_health 结构
        scores = report.get("health_scores", {})
        card_by_status = card_stats.get("by_status", {})
        skill_by_status = skill_stats.get("by_status", {})

        hub_health = {
            "overall_score": scores.get("overall"),
            "overall_verdict": (
                "✅ 健康"
                if (scores.get("overall") or 0) >= 80
                else "⚠️ 需关注"
                if (scores.get("overall") or 0) >= 60
                else "🚨 需修复"
                if scores.get("overall") is not None
                else "❓ 数据不足"
            ),
            "card_health": {
                "score": scores.get("card_health", 0),
                "active": card_by_status.get("active", 0),
                "candidate": card_by_status.get("candidate", 0),
                "reference": card_by_status.get("reference", 0),
                "archived": card_by_status.get("archived", 0),
                "total": card_stats.get("total", 0),
            },
            "skill_health": {
                "score": scores.get("skill_health", 0),
                "active": skill_by_status.get("active", 0),
                "candidate": skill_by_status.get("candidate", 0),
                "reference": skill_by_status.get("reference", 0),
                "deprecated": skill_by_status.get("deprecated", 0),
                "total": skill_stats.get("total", 0),
                "skills": [
                    {
                        "name": s["name"],
                        "status": s["status"],
                        "reuse_count": s.get("reuse_count", 0),
                    }
                    for s in skill_stats.get("skills", [])[:20]
                ],
            },
            "flywheel_activity": {
                "score": scores.get("flywheel_activity"),
                "available": flywheel_activity.get("available", False),
                "source": flywheel_activity.get("source"),
                "last_run_date": flywheel_activity.get("last_run_date"),
                "days_since_last": flywheel_activity.get("days_since_last"),
                "runs_in_window": flywheel_activity.get("runs_in_window", 0),
                "active_runs": sum(1 for v in flywheel_stats.values() if v > 0),
                "total": sum(flywheel_stats.values()),
                "by_stage": flywheel_stats,
            },
            "actions": [
                a.get("suggestion", "") or a.get("message", "")
                for a in report.get("alerts", [])
                if a.get("suggestion") or a.get("message")
            ],
        }
        output_obj = {"hub_health": hub_health, "generated_at": report["generated_at"]}
        output_text = json.dumps(output_obj, ensure_ascii=False, indent=2)
    else:
        output_text = json.dumps(report, ensure_ascii=False, indent=2)

    print(output_text)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
        print(f"\n已写入: {args.output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
