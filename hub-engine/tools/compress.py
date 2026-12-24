"""渐进内容压缩（内化自 paulpas/agent-skill-router 路径C，0-10 级缩为 0-5 级）。

给「检索返回/注入」端按用途取不同压缩级省 token，直连 context-budget 纪律。
原则：
- 保护块永远保留：YAML frontmatter（含路由元数据/反触发）与围栏代码块（可执行代码不可损）。
- 用占位符先把保护块抽走，prose 上跑阶梯，再原位还原 → 保护块即使落在被丢弃 section 内也不丢。
- 失败降级：任何异常回退原稿，绝不丢数据（调用方语义安全）。
- 注入语义分级沿用：选路看高级(如 4/5)、审计看 0 级（原文放 sidecar 已含）。

level 阶梯（cumulative）：
  0  原文
  1  折叠连续空行（>=2 空行压成 1）
  2  丢弃「负路由/反模式」section（不适用/禁止命中/避免/别做）
  3  + 丢弃「引用/来源」section（引用/参考/来源/refs/reference）
  4  + 丢弃「示例/用法/流程」section（示例/样例/example/用法/流程/步骤/how to）→ 只留核心知识+头
  5  摘要模式：只留 `#` 标题 + 其后首个非空段落（首个 `##`+ heading 前）
"""

from __future__ import annotations

import re

_MAX_LEVEL = 5

# 按 level 递增的忽略词表（命中并丢弃该 heading 标题下的整段 section）
_LV2 = ("不适用", "禁止命中", "避免", "别做")
_LV3 = _LV2 + ("引用", "参考", "来源", "refs", "reference", "credit")
_LV4 = _LV3 + ("示例", "样例", "example", "用法", "流程", "步骤", "how to")
_NEEDLES = ("", "", _LV2, _LV3, _LV4, ())  # index = level

_PROT_HEAD = "\ue000PROT_"  # 占位符前缀（private-use char，既非 # 开头也非空行，剥离时不当作 heading/空行）

_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_FRONT_RE = re.compile(r"^---\n.*?\n---\n", re.DOTALL)


def _is_protected(line: str) -> bool:
    return line.strip().startswith(_PROT_HEAD)


def _head_depth(line: str) -> int:
    n = 0
    for ch in line:
        if ch == "#":
            n += 1
        else:
            break
    return n


def _is_heading(line: str) -> bool:
    return line.lstrip().startswith("#") and _head_depth(line) > 0


def _fold_blank(lines: list[str]) -> list[str]:
    out: list[str] = []
    blank = 0
    for ln in lines:
        if _is_protected(ln) or ln.strip() != "":
            blank = 0
            out.append(ln)
        else:
            blank += 1
            if blank <= 1:
                out.append(ln)
    return out


def _drop_sections(lines: list[str], needles) -> list[str]:
    """丢弃以命中关键词 heading 为首的整段 section；保护占位行不受影响地保留。"""
    if not needles:
        return lines
    out: list[str] = []
    dropping = False
    drop_depth = 0
    low = tuple(s.lower() for s in needles)
    for ln in lines:
        if _is_protected(ln):
            out.append(ln)  # 保留落在被丢弃 section 内的保护块
            continue
        if _is_heading(ln):
            depth = _head_depth(ln)
            text = ln.lstrip("#").strip().lower()
            if any(k in text for k in low):
                dropping, drop_depth = True, depth
                continue
            if dropping and depth <= drop_depth:
                dropping = False
                drop_depth = 0
            out.append(ln)
            continue
        if dropping:
            continue
        out.append(ln)
    return out


def _summary(lines: list[str]) -> list[str]:
    """摘要：保留 `#` 标题 + 首个非空段落，遇到首个 `##`+ heading 截断（保护块仍保留）。"""
    out: list[str] = []
    seen_title = False
    hit_next_head = False
    pending_intro: list[str] = []
    for ln in lines:
        if _is_protected(ln):
            out.append(ln)  # 保护块始终保留
            continue
        if hit_next_head:
            continue  # 首个 ##+ 之后的 prose 丢弃（保护块已在上行保留）
        if _is_heading(ln):
            if _head_depth(ln) == 1 and not seen_title:
                seen_title = True
                out.append(ln)
            elif seen_title:
                # 首个二级+标题：保留它（作摘要结束标志），之后再丢弃 prose
                hit_next_head = True
                out.append(ln)
            else:
                out.append(ln)
            continue
        if seen_title:
            if ln.strip() == "" or pending_intro:
                out.append(ln)
            else:
                pending_intro.append(ln)
                out.append(ln)
        else:
            out.append(ln)
    return out


def _protect(text: str) -> tuple[str, dict[str, str]]:
    """抽走 frontmatter 与围栏代码块，换成占位符；返回 (占位文本, {token: 原内容})。"""
    tokens: dict[str, str] = {}
    n = 0

    def _gen(kind: str, original: str) -> str:
        nonlocal n
        tok = f"{_PROT_HEAD}{kind}{n}"
        n += 1
        tokens[tok] = original
        return tok

    # 先抽 frontmatter（在最前），再抽代码块
    m = _FRONT_RE.match(text)
    if m:
        text = _FRONT_RE.sub(_gen("FM", m.group(0)), text, count=1)
    text = _CODE_RE.sub(lambda mm: _gen("CB", mm.group(0)), text)
    return text, tokens


def _restore(text: str, tokens: dict[str, str]) -> str:
    for tok, orig in tokens.items():
        text = text.replace(tok, orig)
    return text


def compress_card_text(text: str, level: int = 0, max_level: int = _MAX_LEVEL) -> str:
    """把卡片正文按 level 渐进压缩；任何异常一律回退原稿（调用方语义安全）。"""
    try:
        lv = min(max(0, int(level if level is not None else 0)), max_level)
        if lv <= 0 or not text:
            return text
        prose, tokens = _protect(text)
        lines = prose.split("\n")
        if lv >= 1:
            lines = _fold_blank(lines)
        for lv_i in range(2, min(lv, 4) + 1):
            lines = _drop_sections(lines, _NEEDLES[lv_i])
        if lv >= 5:
            lines = _summary(lines)
        return _restore("\n".join(lines), tokens)
    except Exception:
        return text


def current_usage():
    """仅在进程绑定了唯一 Codex 线程时读取末尾用量事件，不使用会话累计值。"""
    import json
    import os
    from datetime import datetime, timezone
    from pathlib import Path
    from uuid import UUID

    thread = os.getenv("CODEX_THREAD_ID", "")
    if not thread:
        return None
    try:
        if str(UUID(thread)) != thread:
            return None
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        sessions = home / "sessions"
        paths = list(sessions.glob(f"????/??/??/rollout-*-{thread}.jsonl"))
        if len(paths) != 1 or not paths[0].resolve().is_relative_to(sessions.resolve()):
            return None
        with paths[0].open("rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 2 * 1024 * 1024))
            if f.tell():
                f.readline(2 * 1024 * 1024)
            lines = f.read(2 * 1024 * 1024).splitlines()
        for line in reversed(lines):
            prefix = line[:240]
            if b'"compacted"' in prefix or b'"context_compacted"' in prefix:
                return None
            if b'"token_count"' not in prefix:
                continue
            event = json.loads(line)
            payload = event["payload"]
            if event["type"] != "event_msg" or payload["type"] != "token_count":
                continue
            ts = event["timestamp"]
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds()
            if not 0 <= age <= 600:
                return None
            info = payload["info"]
            used = info["last_token_usage"]["total_tokens"]
            window = info["model_context_window"]
            if type(used) is not int or type(window) is not int or used <= 0 or window <= 0:
                return None
            return {"source": "codex_last_turn", "used_tokens": used, "window_tokens": window, "sampled_at": ts}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None
    return None


def agy_plugin_usage() -> dict | None:
    """从已安装的 Antigravity usage-monitor 插件公开快照只读上下文百分比（绝不爬内部数据库）。"""
    import json
    import os
    from datetime import datetime, timezone
    from pathlib import Path

    snap_name = "cli-status-snapshot" + ".json"
    candidates: list[Path] = []
    override_dir = os.environ.get("USAGE_MONITOR_DATA_DIR", "").strip()
    if override_dir:
        candidates.append(Path(override_dir) / snap_name)
    gemini_base = Path(os.environ.get("ANTIGRAVITY_GEMINI_DIR") or (Path.home() / ".gemini"))
    candidates.append(gemini_base / "antigravity" / "sidecar_data" / "usage-monitor" / "panel" / "data" / snap_name)
    candidates.append(gemini_base / "antigravity-cli" / "sidecar_data" / "usage-monitor" / "panel" / "data" / snap_name)

    best_payload: dict | None = None
    best_ts = -1.0
    for path in candidates:
        try:
            if not path.is_file():
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(raw, dict):
            continue
        updated = raw.get("updatedAtMs")
        if isinstance(updated, bool) or not isinstance(updated, (int, float)) or updated <= 0:
            continue
        if float(updated) > best_ts:
            best_ts = float(updated)
            best_payload = raw

    if best_payload is None:
        return None
    now_ms = datetime.now(timezone.utc).timestamp() * 1000.0
    age_sec = (now_ms - best_ts) / 1000.0
    if not 0 <= age_sec <= 600:
        return None

    active = best_payload.get("activeConversation")
    if not isinstance(active, dict):
        return None
    ac_id = str(active.get("cascadeId") or "").strip()
    conv_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if conv_id:
        if ac_id.casefold() != conv_id.casefold():
            return None
    else:
        running = best_payload.get("runningCount", 0)
        if isinstance(running, bool) or not isinstance(running, (int, float)) or running > 1 or age_sec > 120:
            return None

    used_pct = active.get("usedPct")
    if isinstance(used_pct, bool) or not isinstance(used_pct, (int, float)) or not 0 <= float(used_pct) <= 100:
        return None
    return {
        "source": "agy_usage_monitor_plugin",
        "current_percent": float(used_pct),
        "cascade_id": ac_id,
        "sampled_at": datetime.fromtimestamp(best_ts / 1000.0, timezone.utc).isoformat(),
    }


def _resolve_context_source(percent, used_tokens, window_tokens, auto_context: bool, platform: str | None) -> dict:
    """解析上下文占用来源：显式输入优先，否则仅按平台白名单读取绑定来源。"""
    if percent is not None:
        if type(percent) not in (float, int) or not 0 <= percent <= 100 or used_tokens is not None:
            raise ValueError("请提供 0–100 的百分比或实际用量，两者不能同时指定")
        return {"source": "provided_percent", "window_tokens": window_tokens}
    if used_tokens is not None or window_tokens is not None:
        if type(used_tokens) is not int or used_tokens < 0 or window_tokens is None:
            raise ValueError("used_tokens 和 window_tokens 必须成对提供")
        return {"source": "provided_tokens", "used_tokens": used_tokens, "window_tokens": window_tokens}
    if not auto_context:
        return {"source": "unknown"}
    plat = (platform or "").strip().casefold()
    if plat in {"agy", "antigravity"}:
        return agy_plugin_usage() or {"source": "unknown"}
    if platform is None or plat in {"codex", "code"}:
        return current_usage() or {"source": "unknown"}
    return {"source": "unknown"}


def context_plan(
    percent=None,
    used_tokens=None,
    window_tokens=None,
    planned_tokens=0,
    auto_context=True,
    planned_bytes=0,
    platform: str | None = None,
):
    """调用方显式输入优先。预测占用只用于收紧预算，不冒充实测占用。"""
    if type(planned_tokens) is not int or planned_tokens < 0:
        raise ValueError("planned_tokens 必须为非负整数")
    if type(planned_bytes) is not int or planned_bytes < 0:
        raise ValueError("planned_bytes 必须为非负整数")
    # 对尚未读取的 UTF-8 文本保守预留每字节一个 token。
    reserve = planned_tokens + planned_bytes
    if window_tokens is not None and (type(window_tokens) is not int or window_tokens <= 0):
        raise ValueError("window_tokens 必须为正整数")
    data = _resolve_context_source(percent, used_tokens, window_tokens, auto_context, platform)
    window = data.get("window_tokens")
    if percent is None:
        percent = (
            data["current_percent"]
            if "current_percent" in data
            else (min(100, data["used_tokens"] * 100 / window) if window else None)
        )
    if reserve and not window:
        raise ValueError("预测消耗需要已知的上下文窗口大小")
    projected = percent
    if reserve:
        if "used_tokens" in data:
            projected = min(100, (data["used_tokens"] + reserve) * 100 / window)
        else:
            from decimal import Decimal

            projected = min(100, float(Decimal(str(percent)) + Decimal(reserve * 100) / window))
    return {
        **data,
        "current_percent": percent,
        "projected_percent": projected,
        "planned_tokens": planned_tokens,
        "planned_bytes": planned_bytes,
        "reserved_tokens": reserve,
    }


_LEVELS = {"unknown": 0, "normal": 0, "light": 1, "deep": 2, "pause": 3}


def _digest(state, stage):
    import hashlib
    import json

    raw = json.dumps([1, stage, state], ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def resume_state(checkpoint: dict, stage: str) -> dict:
    """校验完整性，未升档时复用原快照。校验和不代表授权。"""
    if not isinstance(checkpoint, dict):
        raise ValueError("快照必须是对象")
    state = checkpoint.get("state")
    previous = checkpoint.get("stage")
    if (
        checkpoint.get("version") != 1
        or not isinstance(state, dict)
        or not isinstance(previous, str)
        or previous not in _LEVELS
        or checkpoint.get("digest") != _digest(state, previous)
    ):
        raise ValueError("快照版本或内容校验失败，请从可信原件恢复")
    if _LEVELS[stage] > _LEVELS[previous]:
        return compact_state(state, stage)
    return {**compact_state(state, "normal"), "stage": previous, "digest": checkpoint["digest"], "reused": True}


def compact_state(state: dict, stage: str) -> dict:
    """只压缩明确标为可丢弃的过程信息，所有其他字段原样保留。"""
    import json

    if not isinstance(state, dict):
        raise ValueError("task_state 必须是对象")
    items = state.get("transient", [])
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise ValueError("transient 必须是字符串数组")
    protected = {k: v for k, v in state.items() if k != "transient"}
    if stage in {"normal", "unknown"}:
        retained = items
    else:
        # 只对可丢弃项去重。带有否定、授权、失败或待办语义的行保守保留。
        unique = list(dict.fromkeys(reversed(items)))
        guard = re.compile(
            r"禁止|严禁|不得|不要|不可|不能|不许|绝不|切勿|勿动|未授权|未通过|未完成|否认|拒绝|"
            r"授权|失败|风险|纠正|取消|必须|仅限|待办|证据|错误|待确认|红线|回滚|"
            r"\b(?:no|not|never|deny|fail\w*|error|pending|todo|must|permission|forbid\w*)\b",
            re.I,
        )
        allowance = {"light": 1800, "deep": 480, "pause": 0}[stage]
        retained = []
        for item in unique:
            if guard.search(item):
                retained.append(item)
            elif allowance and len(item) + 1 <= allowance:
                retained.append(item)
                allowance -= len(item) + 1
        retained.reverse()
    snapshot = dict(protected)
    if "transient" in state:
        snapshot["transient"] = retained

    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    return {
        "version": 1,
        "stage": stage,
        "digest": _digest(snapshot, stage),
        "reused": False,
        "state": snapshot,
        "before_chars": size(state),
        "after_chars": size(snapshot),
        "removed_items": len(items) - len(retained),
        "protected_fields": list(protected),
    }
