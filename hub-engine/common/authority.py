# @version V1.0 / 2026-10-05 / pi / 权威区目录的**唯一事实源**
"""权威区 / 非权威区 / 卡片目录 / 目录↔type 的**唯一字面量来源**（2026-10-05 立）。

## 为什么要有这个模块

此前 `authority_dirs` 有 **6 份副本、4 种内容**，而 `hub.config.yaml` 的那份
**没有任何消费方**（`common/config.py::HubConfig` 只暴露 `platforms` / `draft_dir`）
⇒ "声明的单一事实源"形同虚设。2026-10-05 体检实测到的漂移与其后果：

| 副本 | 当时内容 | 后果 |
|---|---|---|
| `tools/lint.py` | 5 权威区（**缺 experience**） | 236 张 experience 卡**不参与孤儿/陈旧判定**（潜在盲区） |
| `scripts/index_consistency.py` | 同上（缺 experience） | 注释自称"与 hub.config.yaml 对齐"，**实际不对齐** |
| `tools/mcp_policy.py` | 5 权威区 + **libs** + **retro** | slug 解析可落到 `retro/log.md` 等**非卡片文件**（越权面） |
| `scripts/metrics_daily.py` | + **libs** + **retro** | `_total_cards()` 把 libs/retro 的 md 计成卡片（指标虚高） |
| `scripts/secret_sentry.py` | 5 权威区 + experience + **notes** | `notes` 不被检索/注入，却按"高危区"扫描（误报） |

同时 `engine.py status` 的卡片分布与 `engine.py audit` 的"权威区文件数"都直接源自
`tools/lint.py::AUTHORITY_DIRS`，故上表第一行也让这两处**永久漏掉 experience**
（audit 打出「INDEX 条目 520 / 权威区文件 284」的自相矛盾）。

## 口径（不要各自再写一份）

- `AUTHORITY_DIRS`   —— 五权威区 + `experience`，与 `hub.config.yaml` 的 `authority_dirs` **逐项一致**
  （experience 于 2026-09-10 由 Fan 拍板升级进权威区）
- `NON_AUTHORITY_DIRS` —— `notes` / `retro`，不参与去重/向量/检索主流程，但**保留可检索/可登记**
  （见 `tools/lint.py` 的 `_NON_AUTH_INDEX_DIRS` 注释：指向它们的 INDEX 登记不是幽灵）
- `CARD_DIRS` —— 参与派生（INDEX 渲染、向量）的目录；与检索口径同源
- `DIR2TYPE` —— 目录 → 期望 `type`（目录为准，供 lint 的 type↔目录 维度）

`hub.config.yaml` 仍是**人读的口径文档**；它与本模块的一致性由
`tests/test_authority_single_source.py` 看守（改一处漏另一处即红）。
"""

from __future__ import annotations

import re
from functools import lru_cache

# 五权威区 + experience（顺序与 hub.config.yaml 的 authority_dirs 声明顺序一致）
AUTHORITY_DIRS: tuple[str, ...] = (
    "rules",
    "blueprints",
    "methodology",
    "longterm",
    "projects",
    "experience",
)

# 非权威区：不参与孤儿/陈旧判定，但保留 INDEX 登记与检索白名单语义
NON_AUTHORITY_DIRS: tuple[str, ...] = ("notes", "retro")

# 参与派生的目录（INDEX 渲染 + 向量 + 检索）
# 顺序固定为检索口径（tools/retrieve.py::_ACTIVE_DIRS 的历史顺序），不要随手重排。
CARD_DIRS: tuple[str, ...] = (
    "rules",
    "methodology",
    "longterm",
    "projects",
    "blueprints",
    "experience",
)

# 目录 → 期望 type。依据见 tools/lint.py::find_type_dir_mismatch 的 docstring：
# type 只用于 sync/confirm 路由，目录才是检索分区，二者不一致会让卡被确认到错目录。
DIR2TYPE: dict[str, str] = {
    "rules": "rule",
    "blueprints": "blueprint",
    "methodology": "methodology",
    "longterm": "longterm",
    "projects": "project",
    "experience": "exp",
    "notes": "note",
    "retro": "retro",
}

# ── 检索隔离、蓝图判定、错误码与上下文预算（单一策略源，B3）────────────────
# 与 AutoDeBug 离线镜像保持同版本契约；请勿修改本模块 docstring 首行（inventory 校验），
# 且勿在此处引入 .json/.md/.html 文件名字面量或独立脚本入口。
POLICY_VERSION = "2026.12.23-a3-b"

_ISOLATE_HEADING = re.compile(
    r"历史失败|失败历史|失败方案|失败案例|废弃方案|负面经验|"
    r"failure_history|已废弃|反面示例|失败尝试|"
    r"失败路径(?=$|[\s：:])|失败记录|错误示例|无效方案|禁止照抄|"
    r"negative experience|failed approach|bad example|"
    r"失败做法|失败步骤|错误方案|failed attempt|what failed",
    re.I,
)
_HISTORY = _ISOLATE_HEADING

_CODE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"(?:netsdk|nu|cs|msb|lnk|rc|ts|err|ruff|ca|ide|bc|vst|syslib|winerror)\d{3,8}"
    r"|[cefwbi]\d{3,5}"
    r")(?![a-z0-9])",
    re.I,
)
_NON_ERROR_TOKENS = frozenset(
    {
        "c11",
        "c14",
        "c17",
        "c20",
        "c23",
        "c89",
        "c90",
        "c99",
        "py39",
        "py310",
        "py311",
        "py312",
        "py313",
        "py314",
    }
)
_NEGATION_RE = re.compile(
    r"禁止|严禁|不得|不要|勿|不可|不能|不许|绝不|切勿|\b(?:no|not|never|forbid\w*|deny|prohibit\w*|don't)\b",
    re.I,
)
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_ISO_START_RE = re.compile(r"^[ ]{0,3}<!--\s*hub:isolate:start(?:\s+[^>]*)?\s*-->[ \t]*$", re.I)
_ISO_END_RE = re.compile(r"^[ ]{0,3}<!--\s*hub:isolate:end\s*-->[ \t]*$", re.I)
_INLINE_CODE_SPLIT_RE = re.compile(r"(`[^`\n]+`)")
_STRIKE_SPAN_RE = re.compile(r"(?<!~)~~(?!~)([^~\n]+?)(?<!~)~~(?!~)")
_INLINE_LABEL_PREFIX_RE = re.compile(r"^(?:[-+*>_ \t]|\d+[.)]|[^\w#\s【\[(（])*")
_BRACKET_WRAP_RE = re.compile(r"^[【\[](.+?)[】\]](.*)$")
_WORD_CHAR_RE = re.compile(r"[\w\u4e00-\u9fff]")
_SAFE_AFTER_NEG_RE = re.compile(r"^[。；！？→，,、:：)\]]")


def budget(limit: int, usage: float | None) -> tuple[int, str]:
    """按上下文占用百分比收紧返回条数上限（40/55/65 三档）。"""
    if usage is None:
        return limit, "unknown"
    if not 0 <= usage <= 100:
        raise ValueError("上下文占用必须在 0 到 100 之间")
    if usage > 65:
        return 0, "pause"
    if usage > 55:
        return min(limit, 1), "deep"
    if usage > 40:
        return min(limit, 3), "light"
    return limit, "normal"


def blueprint(zone, stem, kind=""):
    """判定是否为仅限预研的蓝图卡（大小写无关）。"""
    z = str(zone or "").strip().casefold()
    k = str(kind or "").strip().casefold()
    s = str(stem or "").strip().casefold()
    return z == "blueprints" or k == "blueprint" or s.endswith("-blueprint")


def isolated(meta):
    """判定 frontmatter 是否将整张卡标记为隔离/负面记录（键与值大小写无关）。"""
    folded = {str(k).strip().casefold(): v for k, v in (meta or {}).items()}

    def value(key):
        return str(folded.get(key.casefold(), "")).strip().casefold()

    return (
        value("executable") in {"false", "no", "0"}
        or value("default_injection") in {"false", "no", "0"}
        or value("exposure") == "diagnostic_only"
        or any(
            value(k)
            in {
                "negative",
                "failed",
                "failure",
                "fail",
                "rejected",
                "unsuccessful",
                "invalid",
                "obsolete",
                "deprecated",
                "失败",
                "负面",
            }
            for k in ("outcome", "polarity", "result", "verdict")
        )
    )


def eligible(status, zone, meta, research=False, stem="", kind=""):
    """判定卡片在当前检索模式（执行/预研）下是否允许参与召回。"""
    if isolated(meta):
        return False
    st = str(status or "").strip().casefold()
    eff_kind = kind or (meta or {}).get("type", "")
    if blueprint(zone, stem, eff_kind):
        return research and st in {"active", "reference"}
    return st == "active"


def _strip_strikethrough_line(raw_line: str) -> tuple[bool, str]:
    """处理非围栏、非标题行上的删除线：豁免行内反引号；否定反转风险整行丢弃。

    返回 (keep_line, result_line)。
    """
    nl = ""
    if raw_line.endswith("\r\n"):
        nl = "\r\n"
        body = raw_line[:-2]
    elif raw_line.endswith(("\n", "\r")):
        nl = raw_line[-1]
        body = raw_line[:-1]
    else:
        body = raw_line

    parts = _INLINE_CODE_SPLIT_RE.split(body)
    # 快速检查：若所有非代码段都不含双波浪线，原样返回
    if not any("~~" in part for idx, part in enumerate(parts) if idx % 2 == 0):
        return True, raw_line

    changed = False
    new_parts: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            # 行内反引号代码原样保留
            new_parts.append(part)
            continue
        if not _STRIKE_SPAN_RE.search(part):
            new_parts.append(part)
            continue
        changed = True
        tail_rest = "".join(parts[idx + 1 :])
        # 检查每个删除线片段是否存在否定反转风险
        for m in _STRIKE_SPAN_RE.finditer(part):
            span = m.group(1)
            if _NEGATION_RE.search(span):
                after = (part[m.end() :] + tail_rest).lstrip()
                if after and not _SAFE_AFTER_NEG_RE.match(after):
                    return False, ""
        stripped_part = _STRIKE_SPAN_RE.sub("", part)
        new_parts.append(stripped_part)

    if not changed:
        return True, raw_line

    rebuilt = "".join(new_parts)
    # 整理剥离产生的多余空格（保留行首缩进）
    indent_len = len(rebuilt) - len(rebuilt.lstrip(" \t"))
    indent = rebuilt[:indent_len]
    content = re.sub(r"[ \t]{2,}", " ", rebuilt[indent_len:]).strip(" \t")
    # 去掉无意义的空列表残骸（如 "- " 或 "1. "）
    bare = re.sub(r"^(?:[-+*>|]|\d+[.)])+\s*", "", content).strip()
    if not _WORD_CHAR_RE.search(bare):
        return False, ""
    return True, f"{indent}{content}{nl}"


def _update_fence_state(stripped_nl: str, fence_char: str, fence_len: int) -> tuple[bool, str, int]:
    """维护 CommonMark 围栏状态机，返回 (is_fence_line, new_char, new_len)。"""
    if fence_char:
        close_m = re.match(
            rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$",
            stripped_nl,
        )
        if close_m:
            return True, "", 0
        return True, fence_char, fence_len
    open_m = _FENCE_OPEN_RE.match(stripped_nl)
    if open_m:
        marker, rest = open_m.group(1), open_m.group(2)
        if not (marker[0] == "`" and marker in rest):
            return True, marker[0], len(marker)
    return False, "", 0


def _is_isolated_short_label(s_left: str) -> bool:
    """仅匹配纯粹的独立失败引导短标签（避免误伤散文对比句）。"""
    norm_label = _INLINE_LABEL_PREFIX_RE.sub("", s_left).strip()
    br_m = _BRACKET_WRAP_RE.match(norm_label)
    if br_m:
        norm_label = (br_m.group(1) + br_m.group(2)).strip()
    norm_label = norm_label.rstrip("*_：: \t")
    return bool(
        norm_label
        and len(norm_label) <= 32
        and not re.search(r"[。！？；]", norm_label)
        and _ISOLATE_HEADING.match(norm_label)
    )


def _step_heading_or_line(raw_line: str, stripped_nl: str, blocked: int) -> tuple[int, str | None]:
    """处理非围栏、非显式隔离块内的单行，返回 (new_blocked, output_or_none)。"""
    st_head_m = re.match(r"^([ ]{0,3}(?:#{1,6})[ \t]*)(.*?)~~([^~\n]+)~~(.*)$", stripped_nl)
    if st_head_m and _ISOLATE_HEADING.search(st_head_m.group(3)):
        lvl_m = re.match(r"^[ ]{0,3}(#{1,6})", st_head_m.group(1))
        level = len(lvl_m.group(1)) if lvl_m else 7
        return (blocked if (blocked and level > blocked) else level), None

    s_left = stripped_nl.lstrip()
    hm = re.match(r"^(#{1,6})(?:\s+|(?=\S))(.+)$", s_left)
    if hm:
        level = len(hm.group(1))
        if blocked and blocked <= 6 and level > blocked:
            return blocked, None
        heading = re.sub(r"[（(]含[^（）()\n]*反例[）)]", "", hm.group(2))
        if _ISOLATE_HEADING.search(heading):
            return level, None
        keep_line, out_line = _strip_strikethrough_line(raw_line)
        return 0, (out_line if keep_line else None)

    if _is_isolated_short_label(s_left):
        return (blocked or 7), None
    if blocked:
        return blocked, None
    keep_line, out_line = _strip_strikethrough_line(raw_line)
    return 0, (out_line if keep_line else None)


@lru_cache(maxsize=2048)
def visible(text: str) -> str:
    """A3 隔离视图：围栏状态机 + 显式标记 + 收窄失败标题/短标签 + 反引号豁免删除线。"""
    keep: list[str] = []
    blocked = 0
    iso_depth = 0
    fence_char = ""
    fence_len = 0

    for raw_line in text.splitlines(keepends=True):
        stripped_nl = raw_line.rstrip("\r\n")
        in_fence, fence_char, fence_len = _update_fence_state(stripped_nl, fence_char, fence_len)
        if in_fence:
            if not blocked and not iso_depth:
                keep.append(raw_line)
            continue
        if _ISO_START_RE.match(stripped_nl):
            iso_depth += 1
            continue
        if _ISO_END_RE.match(stripped_nl):
            iso_depth = max(0, iso_depth - 1)
            continue
        if iso_depth:
            continue
        blocked, out_line = _step_heading_or_line(raw_line, stripped_nl, blocked)
        if out_line is not None:
            keep.append(out_line)
    return "".join(keep)


def error_codes(query: str) -> set[str]:
    """提取查询中的编译/工具错误码（排除语言标准与 Python 版本号）。"""
    return {code.lower() for code in _CODE.findall(query) if code.lower() not in _NON_ERROR_TOKENS}
