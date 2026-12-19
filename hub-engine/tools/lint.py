"""Lint：周期性库健康检查（孤儿页 / 陈旧页 / 无效卡片 / 摘要）"""

import re
from datetime import date
from pathlib import Path

from common.authority import AUTHORITY_DIRS, NON_AUTHORITY_DIRS
from common.frontmatter import today_date, try_read_card, validate_card
from common.index_files import all_index_text, index_files

# 权威区 / 非权威区目录：**单一事实源** common/authority.py（2026-10-05 修）。
# 此前本文件自持一份「仅 5 个权威区」的副本，与 hub.config.yaml 的 authority_dirs
# （experience 于 2026-09-10 升级进权威区）漂移 ⇒ 236 张 experience 卡不参与
# 孤儿/幽灵/type↔目录判定，且 engine.py status/audit 的计数一并漏掉该区。

STALE_DAYS = 180

# 需要**独立做 frontmatter schema 校验**的目录（仅非权威区）。
# experience 以前在这里（2026-09-11：11 张 `type: experience` 漂移卡静默存活），
# 但自 2026-09-10 experience 升级进权威区后，它已由 `lint()` 的 `_all_cards` 循环
# 直接 validate_card 并计入 `invalid` ⇒ 本集合收缩为 notes/retro，**护栏未丢只是换了路径**
# （tests/test_lint.py 有双向断言钉住）。
_SCHEMA_CHECK_DIRS = NON_AUTHORITY_DIRS

# 目录 → 该目录期望的 type（2026-09-18 加）。
# 依据：type 的唯一功能用途是 **sync/confirm 路由**（sync.py 的 TYPE_DIR、
# engine.py 的 confirm "按 card.type 路由入权威区"），而**目录**才是检索分区
# （_ACTIVE_DIRS / INDEX / hub_search 都按目录）。二者不一致 ⇒ 卡会被同步/确认
# 到错误的平台目录。该维度此前 lint 完全不查，只有 pre-commit hook 会报
# ⇒ **不提交就发现不了**（2026-09-18 实测已积压 60 张）。
DIR2TYPE = {
    "rules": "rule",
    "blueprints": "blueprint",
    "methodology": "methodology",
    "longterm": "longterm",
    "projects": "project",
    "experience": "exp",
    "notes": "note",
    "retro": "retro",
}


def find_type_dir_mismatch(root: Path) -> list[dict]:
    """type ↔ 目录不一致（目录为准）。

    返回 [{"dir","name","type","expected"}]。坏卡（解析失败）由 schema_drift 维度负责，
    本维度只比对**可解析卡**的 type。
    """
    out = []
    root = Path(root)
    for sub, want in DIR2TYPE.items():
        d = root / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            if _is_non_card(p):
                continue
            card = try_read_card(p)
            if card is None:
                continue
            if card.type != want:
                out.append({"dir": sub, "name": p.name, "type": card.type, "expected": want})
    return out


def _all_cards(root: Path) -> list:
    """返回 (dir, Path, Card) 列表；跳过时间线/报告等非卡片文件"""
    out = []
    for sub in AUTHORITY_DIRS:
        d = root / sub
        if not d.exists():
            continue
        for p in sorted(d.glob("*.md")):
            # 时间线/报告文件无 frontmatter，非卡片，不计入健康检查
            if p.name == "log.md" or p.name.startswith("lint-report-"):
                continue
            out.append((sub, p, try_read_card(p)))
    return out


# INDEX 合法登记目标：非权威区目录（experience/notes 保留可检索/可登记，
# 只是不参与去重/向量/检索主流程；指向它们的登记不是幽灵）。2026-09-02 口径定稿。
_NON_AUTH_INDEX_DIRS = ("experience", "notes")


def find_index_ghosts(root: Path) -> list[str]:
    """反向盲区：INDEX.md 已登记、但磁盘查无对应卡文件的『幽灵登记』。

    与 find_orphans 双向互补：
    - 孤儿 = 文件在、但 INDEX/他卡无引用（有人评）→ 现有逻辑覆盖；
    - 幽灵 = INDEX 登记了、但卡文件缺失/改名 → 本函数兜底。
    复现 ingest 不会自动更新 INDEX 而造成的『登记漂移』。

    注意：existing 集合 = 权威区 5 目录 + 非权威区(experience/notes)文件；
    否则 2026-09-02 权威区收缩后，73 张 experience 历史登记会被误判幽灵。
    """
    root = Path(root)
    index_files_found = index_files(root)
    if not index_files_found:
        return []
    index_text = all_index_text(root)
    ghosts = []
    existing = {p.stem for sub, p, card in _all_cards(root)}
    for sub in _NON_AUTH_INDEX_DIRS:
        d = root / sub
        if d.exists():
            existing |= {p.stem for p in d.glob("*.md")}
    for line in index_text.splitlines():
        line = line.strip()
        if not line.startswith(("- ", "* ")):
            continue
        # 登记行形如 `- 卡名 描述...`，取首列词作为登记名
        stem = line[2:].strip().split()[0].rstrip(":").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", stem) or "/" in stem:
            continue
        if stem not in existing:
            ghosts.append(stem)
    return ghosts


def find_orphans(root: Path) -> list[Path]:
    """无入链指向的页面（**全部** INDEX 分册不计入引用）

    2026-10-01：读方改为 `common.index_files.all_index_text`（索引文件集合单一来源）。
    此前只读根 INDEX.md——L0 定形后蓝图行搬到 INDEX-full.md 时，150 张蓝图会被误判为
    孤儿（patrol 直接变红）。同类事故曾在 09-23 拆分 experience 时发生过。
    """
    root = Path(root)
    index_text = all_index_text(root)
    orphans = []
    for _sub, p, card in _all_cards(root):
        if card is None or card.status in ("archived", "reference"):
            continue
        # 缺失 status 视为 active（待补全），不触发 orphan 告警
        if card.status is None:
            continue
        stem = p.stem
        referenced = stem in index_text
        if not referenced:
            # 粗略排除"自身目录内被其他文件引用"的情况
            for _sub2, p2, _card2 in _all_cards(root):
                if p2 != p and stem in p2.read_text(encoding="utf-8"):
                    referenced = True
                    break
        if not referenced:
            orphans.append(p)
    return orphans


# 非卡片文件（生成物/时间线）——它们**本就没有 frontmatter**，不是"schema 漂移"
NON_CARD_PREFIXES = ("lint-report-", "daily-", "snapshot-", "report-", "patrol-")
NON_CARD_NAMES = ("log.md", "README.md")


def _is_non_card(p: Path) -> bool:
    """是否是"生成物/时间线"这类**非卡片**文件（与 `_all_cards` 同口径）。

    2026-10-02 修：`retro/daily-*.md` 由巡检第 9 步（snapshot）生成，**设计上就没有
    frontmatter**；此前它被 `find_schema_drift` 当成"坏卡"报出来，导致巡检**永久**带
    一条假告警 —— 正是"狼来了"式的门禁（长期假红 ⇒ 训练人忽略告警）。
    """
    return p.name in NON_CARD_NAMES or p.name.startswith(NON_CARD_PREFIXES)


def _non_authority_cards(root: Path) -> list[tuple[str, Path, object]]:
    """非权威区卡片；**跳过生成物/时间线**（它们不是卡，不该做 frontmatter 校验）"""
    out = []
    for sub in _SCHEMA_CHECK_DIRS:
        d = root / sub
        if not d.exists():
            continue
        for p in sorted(d.glob("*.md")):
            if _is_non_card(p):
                continue
            out.append((sub, p, try_read_card(p)))
    return out


def find_schema_drift(root: Path) -> list[dict]:
    """非权威区 schema 漂移（独立维度，只做 frontmatter 校验）。

    返回 [{"dir", "name", "errors"}]：
      - errors == ["frontmatter 无法解析"] → 坏文件/非卡片（该卡不会被检索收录）
      - 其他 errors → type/status/updated 不合规

    与 find_orphans / find_index_ghosts 无关：非权威区不做入链判定。
    """
    drift = []
    for sub, p, card in _non_authority_cards(Path(root)):
        if card is None:
            drift.append({"dir": sub, "name": p.name, "errors": ["frontmatter 无法解析"]})
            continue
        errs = validate_card(card)
        if errs:
            drift.append({"dir": sub, "name": p.name, "errors": errs})
    return drift


def lint(root: Path) -> dict:
    """健康检查报告：orphans / stale / invalid / schema_drift / notes + 平台记忆体检"""
    root = Path(root)
    stale, invalid = [], 0  # invalid 是 int 计数（计划原文有 bug）
    for sub, p, card in _all_cards(root):
        if card is None:
            invalid += 1
            continue
        errs = validate_card(card)
        if errs:
            invalid += 1
            continue
        try:
            age = (today_date() - date.fromisoformat(card.updated)).days
        except ValueError:
            stale.append({"name": p.name, "dir": sub, "updated": card.updated})
            continue
        if age > STALE_DAYS and card.status == "active":
            stale.append({"name": p.name, "dir": sub, "updated": card.updated})
    total = sum(1 for _ in _all_cards(root))
    # P2-2（2026-12-19 审查）：平台记忆体检失败必须显式上浮进报告（不再静默返回空造成假绿）；
    # ratchet 先查——坏配置由其抛 YAMLError，residue 的降级同被此 except 捕获
    pm_err = None
    pm_residue = []
    pm_ratchet = []
    try:
        pm_ratchet = check_platform_memory_ratchet(root)
        pm_residue = find_platform_memory_residue(root)
    except Exception as e:
        # P2-2：YAMLError 系的错误串必须带基类名——ParserError/ScannerError 等子类名
        # 不含 "YAMLError"，下游无法识别故障类别（契约：err 串须可辨识为 YAML 解析失败）
        if "YAMLError" in [b.__name__ for b in type(e).__mro__[:5]]:
            pm_err = f"YAMLError({type(e).__name__}): {e}"
        else:
            pm_err = f"{type(e).__name__}: {e}"
        pm_residue, pm_ratchet = [], []
    return {
        "orphans": [str(p) for p in find_orphans(root)],
        "ghosts": find_index_ghosts(root),
        "hooks": [],  # 预留：hook 漂移检测（未实现）
        "stale": stale,
        "invalid": invalid,
        "schema_drift": find_schema_drift(root),
        "type_dir_mismatch": find_type_dir_mismatch(root),
        "platform_memory_residue": pm_residue,
        "platform_memory_ratchet": pm_ratchet,
        "platform_memory_config_error": pm_err,
        "notes": f"共检查 {total} 张卡片",
    }


# ---------- 平台记忆体检（2026-12-15）------------------------------------------
# 背景：pointer 模式（平台只收指针）上线后，各平台记忆文件里留了一批
# pointer 化之前推的**整卡全文**（实测 code 14KB / mavis 50KB / deepseek 11KB / pi 7KB），
# 加上已废止口径（STARTUP-GATE、GR-2 需求对齐）→ 每会话固定 token 白白浪费。
# 当时是人工逐个文件清；这两项体检把「清残留」变成常驻可查。
DEPRECATED_PLATFORM_WORDINGS = ("STARTUP-GATE", "GR-2 需求对齐")
RESIDUE_BLOCK_MIN_CHARS = 400  # 旧全文块判据：`## <slug>` 标题 + 正文 > 400 字符（指针行只有 ~150）


def _platform_memory_files(root: Path) -> list[tuple[str, Path]]:
    """列出各平台的实际记忆文件（memory_dir/target_file）；文件不存在跳过。"""
    try:
        from common.config import HubConfig

        cfg = HubConfig.load(root)
    except Exception:
        return []
    out: list[tuple[str, Path]] = []
    for name, meta in (cfg.platforms or {}).items():
        if not isinstance(meta, dict):
            continue
        md, tf = meta.get("memory_dir"), meta.get("target_file")
        if not md or not tf:
            continue
        p = Path(str(md)) / str(tf)
        if p.is_file():
            out.append((name, p))
    return out


def find_platform_memory_residue(root: Path) -> list[dict]:
    """平台记忆文件里的**旧全文残留**与**已废止口径**（只报不改）。

    两类问题：
      1. `stale_fulltext`：文件里出现 `## <slug>` 标题且该块正文 > 400 字符
         —— 即 pointer 化之前的整卡全文（应改指针行：`> **slug** —— …中转路径…`）；
         （slug = 中枢权威卡文件名去 .md）
      2. `deprecated_wording`：仍写着已废止的口径（STARTUP-GATE / GR-2 需求对齐）。

    清理途径：rule 卡旧块可由 `hub sync --platform <p> --push` 自动清；
    exp/methodology 卡旧块需人工删（同 bug 在 mavis/deepseek 已实测）。
    """
    root = Path(root)
    slugs: set[str] = set()
    for sub in AUTHORITY_DIRS:
        d = root / sub
        if d.is_dir():
            slugs.update(p.stem for p in d.glob("*.md"))
    out: list[dict] = []
    for plat, path in _platform_memory_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for w in DEPRECATED_PLATFORM_WORDINGS:
            if w in text:
                out.append(
                    {
                        "platform": plat,
                        "path": str(path),
                        "kind": "deprecated_wording",
                        "detail": w,
                        "hint": "改中枢规则后重推：python engine.py sync --root <hub> --platform " + plat + " --push",
                    }
                )
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            if not ln.startswith("## "):
                continue
            slug = ln[3:].strip()
            if slug not in slugs:
                continue
            j = i + 1
            while j < len(lines) and not lines[j].startswith("## "):
                j += 1
            block_len = sum(len(x) for x in lines[i:j])
            if block_len > RESIDUE_BLOCK_MIN_CHARS:
                out.append(
                    {
                        "platform": plat,
                        "path": str(path),
                        "kind": "stale_fulltext",
                        "detail": f"## {slug}（{block_len} 字符）",
                        "hint": "rule 卡：hub sync --platform " + plat + " --push；其他卡型：人工删除旧块",
                    }
                )
    return out


def check_platform_memory_ratchet(root: Path) -> list[dict]:
    """平台记忆文件体量棘轮（`platforms_global.memory_char_ratchet`，**只许降不许升**）。

    逐平台量：实际字符数 vs 棘轮值；超过则报一项（不会自动抬棘轮）。
    未在棘轮表里的平台不检查（向后兼容）。
    降下来以后请手动/脚本把棘轮改小（可跑 `python -m scripts.memory_ratchet --tighten`）。
    """
    root = Path(root)
    from common.config import load_yaml

    # P2-2（2026-12-19 审查）：strict 解析——坏 hub.config.yaml 必须抛 YAMLError 上浮，
    # 不再静默返回空造成假绿（lint() 捕获进报告，cmd_lint 打印）
    data = load_yaml(root / "hub.config.yaml", strict=True)
    ratchet = ((data.get("platforms_global") or {}).get("memory_char_ratchet")) or {}
    out: list[dict] = []
    for plat, path in _platform_memory_files(root):
        cap = ratchet.get(plat)
        if not isinstance(cap, int):
            continue
        try:
            chars = len(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if chars > cap:
            out.append(
                {
                    "platform": plat,
                    "path": str(path),
                    "chars": chars,
                    "ratchet": cap,
                    "excess": chars - cap,
                }
            )
    return out


"""为 T2 (2026-09-07) L1 门禁添加：仅扫描草稿箱、产出每卡错误清单的 lint 函数。
依赖顶部已 import 的 try_read_card + validate_card（lint.py 行 7）—— 此函数直接复用即可。
"""


def lint_drafts(root: Path, platform: str) -> dict:
    """L1 门禁专用：只扫 .sync/drafts/<platform>_draft/（含 candidates/）的草稿卡。

    返回 dict 格式：
      - checked: int  (扫了几张草稿)
      - errors: list  (每张不合规卡 = {name, errors: list[str]})
      - notes: str
    - errors 为空 = 该卡通过门禁，可晋升
    - errors 非空 = 该卡 frontmatter 不合规，sync.ingest 应阻断（hard）或标红（soft）
    """
    drafts = root / ".sync" / "drafts" / f"{platform}_draft"
    out = {"checked": 0, "errors": [], "notes": ""}
    if not drafts.is_dir():
        out["notes"] = f"草稿目录不存在: {drafts}"
        return out
    candidates = []
    candidates.extend(sorted(drafts.glob("*.md")))
    cands = drafts / "candidates"
    if cands.is_dir():
        candidates.extend(sorted(cands.glob("*.md")))
    for p in candidates:
        out["checked"] += 1
        card = try_read_card(p)
        if card is None:
            out["errors"].append({"name": p.name, "errors": ["frontmatter 无法解析"]})
            continue
        errs = validate_card(card)
        if errs:
            out["errors"].append({"name": p.name, "errors": errs})
    out["notes"] = f"扫 {out['checked']} 张草稿，{len(out['errors'])} 张不合规"
    return out
