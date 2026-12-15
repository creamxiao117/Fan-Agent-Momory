# @version V1.0 / 2026-09-09 / Hermes / 双仓 stale 检测
"""stale_detect.py —— 改进3 落地，标记长期未复用的卡片/技能。

V1.0 (2026-09-09): 扫描中枢卡 + SkillHub 技能，
根据 reuse_count + updated_at 判断是否 stale。
不删除任何文件，仅生成 stale 报告供人审核。
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import yaml

DEFAULT_DAYS_STALE = 90  # 90 天未更新 + 0 复用 = stale
# 衰减/退役候选的默认窗口（只报不删）：2026-12-15 用户裁定 60 天
# （180 天太宽松→0 候选；45 天太激进→把编码铁律等有价值卡也卷进去）。
ARCHIVE_CANDIDATE_DAYS = 60


def _parse_updated(value) -> dt.date | None:
    if not value:
        return None
    if isinstance(value, dt.date):
        return value
    s = str(value)[:10]
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def detect_stale_cards(hub_root: Path, *, days: int = DEFAULT_DAYS_STALE) -> list[dict]:
    """扫描中枢权威区，标记 stale 卡。"""
    out: list[dict] = []
    cutoff = dt.datetime.now(tz=dt.timezone.utc).date() - dt.timedelta(days=days)
    for sub in (
        "rules",
        "methodology",
        "blueprints",
        "experience",
        "longterm",
        "projects",
    ):
        d = hub_root / sub
        if not d.exists():
            continue
        for f in d.glob("*.md"):
            try:
                text = f.read_text(encoding="utf-8")
            except OSError:
                continue
            if not text.startswith("---\n"):
                continue
            try:
                end = text.index("\n---\n", 4)
                fm = yaml.safe_load(text[4:end]) or {}
            except (ValueError, yaml.YAMLError):
                continue
            rc = fm.get("reuse_count", 0) or 0
            upd = _parse_updated(fm.get("updated"))
            if rc == 0 and upd and upd < cutoff:
                out.append(
                    {
                        "kind": "card",
                        "path": str(f.relative_to(hub_root)),
                        "name": f.stem,
                        "type": fm.get("type", sub),
                        "updated": str(upd),
                        "age_days": (dt.datetime.now(tz=dt.timezone.utc).date() - upd).days,
                        "reuse_count": rc,
                    }
                )
    return out


def detect_stale_skills(skillhub_root: Path, *, days: int = DEFAULT_DAYS_STALE) -> list[dict]:
    """扫描 SkillHub，标记 stale 技能。"""
    out: list[dict] = []
    cutoff = dt.datetime.now(tz=dt.timezone.utc).date() - dt.timedelta(days=days)
    for slot in ("shared", "dedicated"):
        d = skillhub_root / "skills" / slot
        if not d.exists():
            continue
        for f in d.rglob("skill.yaml"):
            try:
                data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except (yaml.YAMLError, OSError):
                continue
            rc = data.get("reuse_count", 0) or 0
            upd = _parse_updated(data.get("updated"))
            if rc == 0 and upd and upd < cutoff:
                out.append(
                    {
                        "kind": "skill",
                        "path": str(f.relative_to(skillhub_root)),
                        "name": data.get("name", f.parent.name),
                        "updated": str(upd),
                        "age_days": (dt.datetime.now(tz=dt.timezone.utc).date() - upd).days,
                        "reuse_count": rc,
                    }
                )
    return out


def _authority_corpus(hub_root: Path, dirs: tuple[str, ...], exclude: Path | None = None) -> str:
    """把所有权威卡正文拼成一段（用于判「有无入站链接」）；`exclude` 排除自身。"""
    corpus = ""
    for sub in ("rules",) + dirs:
        d = hub_root / sub
        if not d.is_dir():
            continue
        for f in d.glob("*.md"):
            if exclude is not None and f == exclude:
                continue
            try:
                corpus += f.read_text(encoding="utf-8") + "\n"
            except OSError:
                continue
    return corpus


def _read_frontmatter(f: Path) -> dict | None:
    """读卡片 frontmatter（非 YAML 卡返 None）。"""
    try:
        text = f.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("---\n"):
        return None
    try:
        end = text.index("\n---\n", 4)
        return yaml.safe_load(text[4:end]) or {}
    except (ValueError, yaml.YAMLError):
        return None


def detect_archive_candidates(hub_root: Path, *, days: int = ARCHIVE_CANDIDATE_DAYS) -> list[dict]:
    """衰减/退役候选（2026-12-15）：长期未复用 + 无入站链接 ⇒ 建议退役（**只报不删**）。

    全部满足才入选：
      1. `updated` 早于 cutoff（默认 180 天）；
      2. frontmatter `reuse_count` == 0；
      3. 复用账本（.sync/state/reuse_daily.json）里无命中日 ⇒ 未被检索命中过；
      4. 无入站链接（其他权威卡正文里找不到该 slug）；
      5. 跳过 rules/（规则由人维护）与已被标记 archived 的卡。
    """
    import json

    hub_root = Path(hub_root)
    today = dt.date.today()
    cutoff = today - dt.timedelta(days=days)
    dirs = ("methodology", "blueprints", "experience", "longterm", "projects")
    corpus = _authority_corpus(hub_root, dirs)
    try:
        reuse_daily = json.loads((hub_root / ".sync" / "state" / "reuse_daily.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reuse_daily = {}

    out: list[dict] = []
    for sub in dirs:
        d = hub_root / sub
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            fm = _read_frontmatter(f)
            if not fm or str(fm.get("status", "")).lower() == "archived":
                continue
            if int(fm.get("reuse_count", 0) or 0) != 0:
                continue
            rel = f.relative_to(hub_root).as_posix()
            if reuse_daily.get(rel):
                continue
            upd = _parse_updated(fm.get("updated"))
            if not upd or upd >= cutoff:
                continue
            # 入站链接：其他卡正文里有没有提到这个 slug（扣除自身文本内的自提）
            try:
                own = f.read_text(encoding="utf-8")
            except OSError:
                own = ""
            if corpus.count(f.stem) - own.count(f.stem) > 0:
                continue
            out.append(
                {
                    "rel_path": rel,
                    "name": f.stem,
                    "type": fm.get("type", sub),
                    "updated": str(upd),
                    "age_days": (today - upd).days,
                }
            )
    return out


def main() -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="双仓 stale 检测")
    ap.add_argument("--hub-root", required=True)
    ap.add_argument("--skillhub-root", default=None)
    ap.add_argument("--days", type=int, default=None, help="窗口天数（缺省：stale 90 / 衰减候选 60）")
    ap.add_argument("--archive-candidates", action="store_true", help="列出衰减/退役候选（不含 rules）")
    ap.add_argument("--write-report", action="store_true", help="写入 .sync/state/archive_candidates.json")
    ap.add_argument("--apply-archive", action="store_true", help="把候选实际归档（调 tools.tidy.archive）")
    args = ap.parse_args()

    if args.archive_candidates or args.write_report or args.apply_archive:
        win = args.days if args.days is not None else ARCHIVE_CANDIDATE_DAYS
        cands = detect_archive_candidates(Path(args.hub_root), days=max(win, 1))
        print(f"衰减/退役候选：{len(cands)} 张（阈值 {win} 天未更新 + reuse_count=0 + 未被命中 + 无入站链接）")
        for c in cands[:10]:
            print(f"  - {c['rel_path']} (updated={c['updated']}, age={c['age_days']}d)")
        if len(cands) > 10:
            print(f"  ... 共 {len(cands)} 张")
        if args.write_report:
            rp = Path(args.hub_root) / ".sync" / "state" / "archive_candidates.json"
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(json.dumps(cands, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"已写报告：{rp}")
        if args.apply_archive:
            from tools.tidy import archive

            n = 0
            for c in cands:
                try:
                    archive(
                        Path(args.hub_root),
                        c["rel_path"],
                        reason=f"衰减候选：{c['age_days']}天未更新/未复用/无入站链接",
                    )
                    n += 1
                except (OSError, ValueError) as exc:  # pragma: no cover - 单卡失败不阻断
                    print(f"  ! 归档失败 {c['rel_path']}: {exc}")
            print(f"已归档 {n} 张（记得跑 render_index --write 并提交）")
        if not args.skillhub_root:
            return 0

    cards = detect_stale_cards(Path(args.hub_root), days=args.days if args.days is not None else DEFAULT_DAYS_STALE)
    skills = (
        detect_stale_skills(Path(args.skillhub_root), days=args.days if args.days is not None else DEFAULT_DAYS_STALE)
        if args.skillhub_root
        else []
    )

    print(f"Stale 卡片：{len(cards)} 张")
    for c in cards[:5]:
        print(f"  - {c['path']} (updated={c['updated']}, age={c['age_days']}d)")
    if len(cards) > 5:
        print(f"  ... 共 {len(cards)} 张")
    print(f"Stale 技能：{len(skills)} 个")
    for s in skills[:5]:
        print(f"  - {s['path']} (updated={s['updated']}, age={s['age_days']}d)")
    if len(skills) > 5:
        print(f"  ... 共 {len(skills)} 个")
    return 0


if __name__ == "__main__":
    sys.exit(main())
