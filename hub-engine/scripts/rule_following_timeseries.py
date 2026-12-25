# @version V1.1 / 2026-09-25 / pi / 规则遵循与返工的时间序列仪表（改造前 vs 后）

"""把 `retro/snapshot-*.json` 的每日指标抽成时间序列，用于回答
「优化后的规则/方法论/门禁，实际起到了什么作用」。

为什么不直接给"改造前后对比结论"
--------------------------------
瘦身改造发生在 **2026-09-23**（今天）。'后'窗口只有 1 天，任何"改造后效果更好"
的说法都缺乏统计基础。本脚本的定位是**建立仪表 + 给出改造前基线**，
让"后"窗口积累后可直接跑同一个脚本对比——而不是先编一个结论。

代理指标（来自每日快照，均可自动采集）
--------------------------------------
门禁维度（越接近 0 越好）：
  lint_invalid / lint_schema_drift / lint_orphans / lint_ghosts / lint_stale
使用维度（越高说明规则/经验真被取用）：
  searches / hits / misses / hit_rate / reuse_ops
健康维度：overall / card / skill / flywheel / llm

用法: python -m scripts.rule_following_timeseries [--csv]
"""

from __future__ import annotations

import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path

# 本文件位于 hub-engine/scripts/ → 上溯 3 层得仓库根
HUB = Path(__file__).resolve().parents[2] / "AgentMemoryHub"
RETRO = HUB / "retro"

GATE_KEYS = ("invalid", "schema_drift", "orphans", "ghosts", "stale")

# 改造日与「后窗口」（T1 重跑对照用；改这里等于换对照口径，须同步文档）
RULE_REFORM_DATE = "2026-09-23"
# 2026-11-02 修正：POST_WINDOW 原为**硬编码两天**（改造日 + 次日）——
#   那是因为当时改造后只有 1~2 天数据；后果是 T1 判据「**后窗口 ≥10 个有数据的天**」
#   在**结构上永远不可能满足**（窗口只有 2 天 ⇒ n 恒 ≤ 2）⇒ 指标不可证伪。
#   现改为「改造日之后的**全部有数据天**」（由数据决定，不硬编码），
#   并在输出里明示「是否达到 ≥10 天」的下限判定。
#   口径变更已同步 WORK.md（T1 判据段）。
POST_WINDOW_MIN_DAYS = 10
USE_KEYS = ("searches", "hits", "misses", "reuse_ops")
SCORE_KEYS = (
    "overall",
    "card_health",
    "skill_health",
    "flywheel_activity",
    "llm_health",
)


def _g(d, *path, default=""):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def load_lint_reports() -> list[dict]:
    """第二序列：`retro/lint-report-*.md`（08-17~09-15，覆盖改造前期）。

    ⚠️ 可比性缺口（必须声明）：报告有两种格式——
    - 旧格式（~08-27）：`孤儿页` / `无效卡片` / `幽灵登记`
    - 新格式（09-08 起）：`发现问题数`，且**新增了 long_desc / short_desc 等维度**
      （09-08 的 40 项里 34 项是 long_desc，旧格式根本不检）
    因此跨格式**不能直接比大小**；本函数同时保留可比的 `invalid`（两格式/快照同义）
    与各格式自己的“问题数”。
    """
    out: list[dict] = []
    for p in sorted(RETRO.glob("lint-report-*.md")):
        text = p.read_text(encoding="utf-8-sig", errors="ignore")
        date = p.stem.replace("lint-report-", "")
        rec = {
            "date": date,
            "fmt": "?",
            "invalid": "",
            "ghosts": "",
            "orphans": "",
            "problems": "",
            "checked": "",
        }
        m = re.search(r"^#\s*(Lint|L2)", text, re.MULTILINE)
        rec["fmt"] = "A" if (m and m.group(1) == "Lint") else "B"
        if mm := re.search(r"无效卡片[:：]\s*(\d+)", text):
            rec["invalid"] = int(mm.group(1))
        if mm := re.search(r"发现问题数[:：]\s*(\d+)", text):
            rec["problems"] = int(mm.group(1))
        if mm := re.search(r"共检查\s*(\d+)\s*张", text):
            rec["checked"] = int(mm.group(1))
        # 孤儿页 / 幽灵登记：列表项计数（“[]” 为 0）
        for key, label in (("orphans", "孤儿页"), ("ghosts", "幽灵登记")):
            if mm := re.search(rf"- {label}:\s*\[(.*?)\]", text):
                inner = mm.group(1).strip()
                rec[key] = 0 if not inner else inner.count("'") // 2
            elif mm := re.search(rf"- {label}:\n((?:\s+- .+\n)+)", text):
                rec[key] = len(re.findall(r"^\s+- ", mm.group(1), re.MULTILINE))
        out.append(rec)
    return out


def load_ingest_outcomes() -> list[dict]:
    """第三序列：`retro/log.md` 的 ingest 结果（08-17~，**定义始终未变**，最宜做趋势）。

    两种叙事标题（逐卡一条、带日期）：
      - `## [YYYY-MM-DD] ingest | 自动入区：<卡>`         → 晋升（新知识流入）
      - `## [YYYY-MM-DD] ingest | 重复内容进冲突区：<卡>` → 重复（内容/规则漂移信号）

    为何用叙事标题而非审计行 `ingest:promote`：实测两者卡名**零重叠**，
    但叙事标题是逐卡一致的流水账（各 118 条）；只看标题可避免双通道重复计数。

    conflict_rate = 重复 / (入区 + 重复)：越高说明**同一知识被反复提交**，即返工/漂移越多。

    ⚠️ 2026-11-02 修正（**口径 bug，量级很大**）：原实现只认「自动入区：」**一种字样**，
    而叙事标题实际有 **6 种入区形态**（自动入区 / LLM 判 create 高置信自动入区 /
    非权威区改挪保留 / 三仓升阶 / 人工终审放行 / …）⇒ **漏计 227 条真实入区**
    ⇒ 周产出率被算成 0~3% ⇒ T1 判据③被误命中（曾误判「未触及根因」）。
    现在按**全口径**统计，并把「丢弃 / 待确认」单列（它们既不是入区也不是重复）。
    """
    log_path = RETRO / "log.md"
    if not log_path.exists():
        return []
    per_day: dict[str, dict[str, int]] = {}
    # 入区：多种叙事字样（**必须全口径**，否则产出率失真）
    promoted_markers = (
        "自动入区",
        "改挪 experience/ 保留",
        "升阶",
        "人工终审放行",
    )
    pat = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] ingest \| (.+)$")
    for line in log_path.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
        m = pat.match(line)
        if not m:
            continue
        date, msg = m.group(1), m.group(2)
        rec = per_day.setdefault(date, {"promoted": 0, "conflict": 0, "discarded": 0, "pending": 0})
        if "重复内容进冲突区" in msg:
            rec["conflict"] += 1
        elif "LLM 判定重复，丢弃草稿" in msg:
            rec["discarded"] += 1
        elif "待确认" in msg:
            rec["pending"] += 1
        elif any(k in msg for k in promoted_markers):
            rec["promoted"] += 1
    out = []
    for date in sorted(per_day):
        rec = per_day[date]
        tot = rec["promoted"] + rec["conflict"]
        out.append(
            {
                "date": date,
                "promoted": rec["promoted"],
                "conflict": rec["conflict"],
                "discarded": rec["discarded"],
                "pending": rec["pending"],
                "total": tot,
                "conflict_rate": (rec["conflict"] / tot) if tot else 0.0,
            }
        )
    return out


def load_ingest_verdicts() -> list[dict]:
    """冲突条目的 **LLM 判决分布**（区分真重复 vs 判重误杀）。

    冲突条目形态：
      `## [日期] ingest | 重复内容进冲突区：<卡>（LLM 建议 <verdict>，待人工终审）`

    判决→含义（分析关键）：
      - `merge`  ← **真重复**（LLM 也认为应合并）
      - `create` ← **误杀**（LLM 认为该新建，却被去重通道拦下）
      - `review` / `skip` ← 不确定 / 放弃（既非真重复也非误杀）
      - 无括号注记 ← 早期无 LLM 判决，单列

    为何需要：单看“重复率”无法区分两种性质——
      真重复上升 = 知识被反复提交（漂移/返工成立）
      review/create 主导 = **去重门禁判不准**，性质完全不同。
    """
    log_path = RETRO / "log.md"
    if not log_path.exists():
        return []
    pat = re.compile(
        r"^## \[(\d{4}-\d{2}-\d{2})\] ingest \| 重复内容进冲突区："
        r"([^（(\n]+?)\s*(?:[（(]([^）)]*)[）)]?)?\s*$"
    )
    out: list[dict] = []
    for line in log_path.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
        m = pat.match(line)
        if not m:
            continue
        note = (m.group(3) or "").strip()
        if "merge" in note:
            kind = "真重复"
        elif "create" in note:
            kind = "误杀"
        elif note:
            kind = "不确定"
        else:
            kind = "无注记"
        out.append({"date": m.group(1), "card": m.group(2).strip(), "kind": kind})
    return out


def load_rows() -> list[dict]:
    rows = []
    for p in sorted(RETRO.glob("snapshot-*.json")):
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            print(f"[WARN] 跳过不可读快照 {p.name}: {e}", file=sys.stderr)
            continue
        lint = j.get("lint") or {}
        tm = j.get("today_metrics") or {}
        hs = j.get("health_scores") or {}
        rows.append(
            {
                "date": p.stem.replace("snapshot-", ""),
                **{f"lint_{k}": lint.get(k, "") for k in GATE_KEYS},
                **{k: tm.get(k, "") for k in USE_KEYS},
                "hit_rate": tm.get("hit_rate", ""),
                "total_cards": tm.get("total_cards", ""),
                **{f"sc_{k}": hs.get(k, "") for k in SCORE_KEYS},
                "llm": hs.get("llm_health", ""),
                "alerts": len(j.get("alerts") or []),
            }
        )
    return rows


def _print_csv(rows: list[dict]) -> int:
    """--csv：把快照序列原样导出（机器可读出口）"""
    import csv

    w = csv.DictWriter(sys.stdout, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    return 0


def _print_section_a(rows: list[dict], reps: list[dict]) -> None:
    """A. 快照序列明细 + 基线统计（改造前口径）"""
    print("=" * 78)
    print(f"A. 快照序列（{len(rows)} 份，{rows[0]['date']} ~ {rows[-1]['date']}）")
    print("=" * 78)
    print()
    hdr = f"{'日期':12s} {'inv':>4s} {'drift':>6s} {'orph':>5s} {'ghst':>5s} {'stale':>6s} | {'search':>7s} {'hit':>5s} {'rate':>6s} {'reuse':>6s} | {'score':>6s} {'llm':>4s} {'alerts':>7s}"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        print(
            f"{r['date']:12s} {r['lint_invalid']!s:>4s} {r['lint_schema_drift']!s:>6s} "
            f"{r['lint_orphans']!s:>5s} {r['lint_ghosts']!s:>5s} {r['lint_stale']!s:>6s} | "
            f"{r['searches']!s:>7s} {r['hits']!s:>5s} {r['hit_rate']!s:>6s} "
            f"{r['reuse_ops']!s:>6s} | {r['sc_overall']!s:>6s} {r['llm']!s:>4s} {r['alerts']:>7d}"
        )

    print()
    print("=" * 70)
    print("基线统计（改造前 = 全部快照；改造日 2026-09-23 仅 1 个点，不足以对比）")
    print("=" * 70)
    for key in (f"lint_{k}" for k in GATE_KEYS):
        vals = [r[key] for r in rows if isinstance(r[key], (int, float))]
        if vals:
            print(
                f"  {key:20s} 均值={sum(vals) / len(vals):6.2f}  最大={max(vals):4}  非零天数={sum(1 for v in vals if v)}"
            )


def _print_section_b(reps: list[dict]) -> None:
    """B. lint 周期报告序列（覆盖改造前期，含新旧格式可比性缺口说明）"""
    print()
    print("=" * 78)
    print(f"B. lint 周期报告序列（{len(reps)} 份，{reps[0]['date']} ~ {reps[-1]['date']}）")
    print("=" * 78)
    print(f"{'日期':14s} {'格式':4s} {'无效卡片':>8s} {'孤儿':>5s} {'幽灵':>5s} {'问题数':>7s} {'检查卡数':>8s}")
    print("-" * 62)
    for r in reps:
        print(
            f"{r['date']:14s} {r['fmt']:4s} {r['invalid']!s:>8s} {r['orphans']!s:>5s} "
            f"{r['ghosts']!s:>5s} {r['problems']!s:>7s} {r['checked']!s:>8s}"
        )
    print()
    print("⚠️ 可比性缺口：旧格式（A）报 孤儿/无效/幽灵；新格式（B，09-08 起）报“发现问题数”")
    print("   且新增了 long_desc / short_desc 等维度（09-08 的 40 项里 34 项是 long_desc，旧格式不检）。")
    print("   ⇒ **跨格式不能直接比大小**；只有 `无效卡片/invalid` 在两格式与快照中同义可比。")


def post_window_rows(rows: list[dict]) -> list[dict]:
    """后窗口 = **改造日之后的全部有数据天**（2026-11-02 起；原为硬编码 2 天）。

    抽成独立函数是为了**可测**：口径是 T1 判据的地基（「后窗口 ≥10 天」能否满足）。
    """
    return [r for r in rows if r["date"] > RULE_REFORM_DATE]


def _print_section_c(rows: list[dict], reps: list[dict]) -> None:
    """C. 改造前后对照 + 可证伪判据（T1 重跑时对照用）"""

    def _num(v) -> int | None:
        return v if isinstance(v, (int, float)) else None

    print()
    print("=" * 78)
    print("C. 改造前后对照（改造日 = 2026-09-23）")
    print("=" * 78)

    pre_inv = [n for n in (_num(r["lint_invalid"]) for r in rows) if n is not None]
    pre_days = len(pre_inv)
    pre_bad = sum(1 for n in pre_inv if n > 0)

    post = post_window_rows(rows)
    post_clean = sum(1 for r in post if all((_num(r[f"lint_{k}"]) or 0) == 0 for k in GATE_KEYS))

    print(
        f"  改造前（快照）  : {pre_days} 个有数据的天，其中 **{pre_bad} 天** invalid>0；"
        f"最大 {max(pre_inv) if pre_inv else 0}"
    )
    print(
        f"  改造前（lint 报告）: {len(reps)} 份，invalid>0 的 "
        f"{sum(1 for r in reps if isinstance(r['invalid'], int) and r['invalid'] > 0)} 份"
        f"（可比口径）；B 格式“问题数”最大值 "
        f"{max((r['problems'] for r in reps if isinstance(r['problems'], int)), default=0)}"
    )
    print(f"  改造后（后窗口 = 改造日之后**全部有数据天**）: {len(post)} 天 → 全维度均 0 的 **{post_clean} 天**")
    enough = len(post) >= POST_WINDOW_MIN_DAYS
    print(f"  窗口是否达判据下限（≥{POST_WINDOW_MIN_DAYS} 天）: {'✅ 是' if enough else '❌ 否'}")
    print()
    if enough and post_clean == len(post):
        print(
            f"  结论：**判据①正面成立**（后窗口 {len(post)} 天 ≥ {POST_WINDOW_MIN_DAYS}，invalid/orphans/ghosts 全 0）"
        )
    elif post_clean == len(post):
        print(f"  结论（诚实）：**状态已确认干净**（后窗口 {post_clean}/{len(post)} 天全 0），")
        print(f"                但 **趋势尚未成立**——n={len(post)} 天不足以排除偶然。")
    else:
        print(f"  结论（诚实）：**后窗口出现非零维度**（{len(post) - post_clean} 天非全 0）⇒ 仍有未收敛的漂移源。")
    print()
    print("  可证伪的判据（供 ≥2026-10-07 重跑时对照）：")
    print(f"    ① 正面：后窗口 ≥{POST_WINDOW_MIN_DAYS} 个有数据的天且 invalid/orphans/ghosts 全 0")
    print("       → 则“改造正面”成立（前提：期间检查维度未变动）")
    print("    ② 反面：任一维度复现非零 → 说明仍有未收敛的漂移源，须定位根因")
    print("    ③ 无效对比：若期间 lint 检查维度变了（如新增 long_desc），须分段比较")


def _print_section_d(ing: list[dict]) -> None:
    """D. ingest 结果趋势（定义未变，最宜做趋势）"""
    print()
    print("=" * 78)
    span = f"{ing[0]['date']} ~ {ing[-1]['date']}" if ing else "-"
    print(f"D. ingest 结果趋势（{len(ing)} 个有记录的天，{span}）")
    print("=" * 78)
    if not ing:
        print("  （无数据）")
        return

    weeks: dict[str, dict[str, int]] = {}
    for r in ing:
        key = _iso_week(r["date"])
        w = weeks.setdefault(key, {"promoted": 0, "conflict": 0, "discarded": 0, "pending": 0})
        w["promoted"] += r["promoted"]
        w["conflict"] += r["conflict"]
        w["discarded"] += r.get("discarded", 0)
        w["pending"] += r.get("pending", 0)
    print(
        f"{'周':12s} {'入区':>5s} {'重复':>5s} {'丢弃':>5s} {'待确认':>6s} {'合计':>5s} {'重复率':>7s} {'产出率':>7s}  柱状"
    )
    print("-" * 84)
    for k in sorted(weeks):
        w = weeks[k]
        tot = w["promoted"] + w["conflict"]
        rate = (w["conflict"] / tot) if tot else 0.0
        out_rate = (w["promoted"] / tot) if tot else 0.0
        bar = "█" * round(rate * 30)
        print(
            f"{k:12s} {w['promoted']:>5d} {w['conflict']:>5d} {w['discarded']:>5d} {w['pending']:>6d} "
            f"{tot:>5d} {rate:>6.0%} {out_rate:>6.0%}  {bar}"
        )

    tot_p = sum(r["promoted"] for r in ing)
    tot_c = sum(r["conflict"] for r in ing)
    tot = tot_p + tot_c
    if tot:
        print()
        print(
            f"  总计：入区 {tot_p} / 重复 {tot_c} / 合计 {tot} → 总体重复率 {tot_c / tot:.0%}"
            f" · **产出率 {tot_p / tot:.0%}**"
        )
    n_post = sum(1 for r in ing if r["date"] >= RULE_REFORM_DATE)
    print()
    print("  读法：**产出率** = 入区/(入区+重复)（≥40% 为流入恢复）；**重复率**高 = 同一知识被反复提交。")
    print(f"  注：改造日（{RULE_REFORM_DATE}）之后 {n_post} 天。")


def _iso_week(date_str: str) -> str:
    """日期 → ISO 周标签（如 2026-W38）"""
    y, m, d = (int(x) for x in date_str.split("-"))
    iso = datetime.date(y, m, d).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _print_section_e(verd: list[dict]) -> None:
    """E. 冲突判决分解（回答：重复率上升是「真重复」还是「判重误杀」）"""
    if not verd:
        return
    print()
    print("=" * 78)
    print(f"E. 冲突判决分解（{len(verd)} 条冲突）")
    print("=" * 78)
    print("  为何要看：单看重复率无法区分性质——")
    print("    真重复↑ → 知识被反复提交（漂移/返工成立）；")
    print("    误杀(create) 非零 → **去重通道拦掉了本该新建的内容**（性质完全不同）。")
    print()
    vw: dict[str, dict[str, int]] = {}
    for r in verd:
        k = _iso_week(r["date"])
        vw.setdefault(k, {})
        vw[k][r["kind"]] = vw[k].get(r["kind"], 0) + 1
    kinds = ("真重复", "误杀", "不确定", "无注记")
    hdr = f"  {'周':11s} " + " ".join(f"{k:>6s}" for k in kinds) + f" {'合计':>5s} {'真重复占比':>10s}"
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))
    for k in sorted(vw):
        cw = vw[k]
        tot = sum(cw.values())
        cells = " ".join(f"{cw.get(x, 0):>6d}" for x in kinds)
        print(f"  {k:11s} {cells} {tot:>5d} {cw.get('真重复', 0) / tot:>9.0%}")

    overall = Counter(r["kind"] for r in verd)
    print()
    print(
        f"  总体：真重复 {overall.get('真重复', 0)} / 误杀 {overall.get('误杀', 0)} / "
        f"不确定 {overall.get('不确定', 0)} / 无注记 {overall.get('无注记', 0)}（共 {len(verd)}）"
    )
    rep = sorted(((n, c) for c, n in Counter(r["card"] for r in verd).items() if n > 1), reverse=True)
    if rep:
        print(f"  被反复提交的卡（≥2 次，共 {len(rep)} 个）：")
        for n, c in rep[:5]:
            print(f"    {n}×  {c}")
    print()
    print("  判据：某周真重复占比高 → 真漂移；误杀非零 → 去重拦掉了本该新建的内容。")


def main() -> int:
    """T1 时间序列报告入口（A/B/C/D/E 五段）。

    2026-09-25（SPLIT2）：原为单函数 177 行（C901=17），拆成 6 个 `_print_*` 段落函数 +
    此处纯编排（复杂度降到 3）。**输出逐字不变**（拆分前后 stdout 做过 diff 比对）。
    """
    rows = load_rows()
    if not rows:
        print("未找到快照")
        return 1
    if "--csv" in sys.argv:
        return _print_csv(rows)

    reps = load_lint_reports()
    _print_section_a(rows, reps)
    _print_section_b(reps)
    _print_section_c(rows, reps)
    _print_section_d(load_ingest_outcomes())
    _print_section_e(load_ingest_verdicts())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
