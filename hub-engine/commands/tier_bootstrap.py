# @version V1.0 / 2026-10-02 / pi / CLI 子命令 tier-bootstrap（会话级确定性预取入口）
"""CLI 子命令：`hub tier-bootstrap` —— 会话级预取（分型 → 检索 → 现成引导块）。

用途：给 agent 侧（如 pi 扩展 `memory-hub.ts`）一个**确定性预取入口**：一次进程调用
完成「任务分型 + 按型检索 + 生成可直接注入的 Markdown」。

契约（不得偏离）：
- **与 MCP `hub_bootstrap` 共用同一 handler** ⇒ 同审计、同 reuse 计数、同 policy，
  不新增任何检索实现。这是"避免出现第二套检索口径"的硬要求（pi 侧不复制中枢知识）。
- `light` 型短路：`skipped=true`、`markdown=""`、**不写审计**（不污染检索统计）。
- 分型知识一律来自 `tools/task_tier`（唯一事实源）；本模块**不含**任何子区字面量。

用法：
  python engine.py tier-bootstrap --root <hub> --context "<用户首条消息>" [--platform pi] \
      [--top-k 3] [--compress-level 1] [--tier code] [--json]

输出（--json）：{ok, tier, task_tier, scope[], skipped, blocks[], markdown, hit_count, audit_id, elapsed_ms}
退出码：0 = 成功（含 light 短路）；1 = 参数/中枢错误
"""

import json
import sys
import time
from pathlib import Path

# 让 commands/ 子包能 import tools/ scripts/ common/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.capability_router import suggest as capability_suggest  # noqa: E402
from tools.mcp_handlers import hub_bootstrap  # noqa: E402
from tools.task_tier import classify, resolve_kind, route_scope  # noqa: E402


def _record_injected(root: Path, platform: str) -> int:
    """把该平台**当前常驻技能**登记为 `injected`（本会话已把它们放进上下文）。

    数据源 = 实测态 `system/capabilities.json`（事实源即客户端技能目录本身）。
    只登记**有 SKILL.md 的技能**：无 SKILL.md 的目录是客户端自带的类别占位，
    不是技能（2026-10-03 实测：hermes 一层目录 34 个 vs 真 SKILL.md 179 个）。
    """
    try:
        import json

        from common.capability_events import record_many

        cap = root / "system" / "capabilities.json"
        if not cap.is_file():
            return 0
        data = json.loads(cap.read_text(encoding="utf-8"))
        names = ((data.get("skills") or {}).get(platform) or {}).get("skills") or []
        return record_many(root, "injected", names, platform=platform, source="tier_bootstrap")
    except Exception:  # noqa: BLE001 - 旁路
        return 0


def cmd_tier_bootstrap(args) -> int:
    root = Path(args.root)
    if not root.is_dir():
        print(f"中枢根不存在：{root}", file=sys.stderr)
        return 1

    t0 = time.perf_counter()
    # --tier 可强制指定（供 /hub 手动命令与调试）；否则按 context 关键词判定
    tier = args.tier or str(classify(args.context or ""))
    platform = getattr(args, "platform", "pi") or "pi"
    try:
        output = getattr(args, "checkpoint_out", None)
        resume = getattr(args, "resume_file", None)
        source = getattr(args, "state_file", None)
        if output and (not (resume or source) or (source and Path(source).resolve() == Path(output).resolve())):
            raise ValueError("快照输出需要输入状态或恢复快照，不能覆盖原始状态")
        res = hub_bootstrap(
            root,
            task_tier=tier,
            context=args.context or "",
            platform=platform,
            planned_bytes=sum(Path(path).stat().st_size for path in getattr(args, "planned_file", [])),
            top_k=getattr(args, "top_k", 3) or 3,
            auto_context=platform.casefold() in {"code", "codex", "agy", "antigravity"}
            and not getattr(args, "no_auto_context", False),
            resume_checkpoint=json.loads(Path(resume).read_text(encoding="utf-8")) if resume else None,
            used_tokens=getattr(args, "used_tokens", None),
            window_tokens=getattr(args, "window_tokens", None),
            planned_tokens=getattr(args, "planned_tokens", 0),
            task_state=json.loads(Path(args.state_file).read_text(encoding="utf-8"))
            if getattr(args, "state_file", None)
            else None,
            context_percent=getattr(args, "context_percent", None),
            compress_level=getattr(args, "compress_level", 1) or 0,
        )
        if output:
            from tempfile import NamedTemporaryFile

            target = Path(output)
            if target.exists() and (not resume or target.resolve() != Path(resume).resolve()):
                raise ValueError("只允许更新本次恢复的快照文件")
            tmp = None
            try:
                with NamedTemporaryFile(dir=target.parent, delete=False, mode="w", encoding="utf-8") as f:
                    tmp = Path(f.name)
                    json.dump(res["checkpoint"], f, ensure_ascii=False)
                tmp.replace(target)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
    except (ValueError, OSError) as exc:
        print(f"上下文参数无效：{exc}", file=sys.stderr)
        return 2
    # 能力建议（M3/Task 20）：把"本任务该用什么能力"接到任务开头，而不是靠模型临场想。
    # **只建议不安装**（改客户端配置前需用户批准）。
    try:
        caps = {} if res.get("budget") == "pause" else capability_suggest(root, args.context or "", platform=platform)
    except Exception as exc:  # noqa: BLE001 - 能力建议失败不得拖垮记忆预取
        caps = {"error": str(exc)[:200], "suggested": [], "missing": []}

    # (a) 使用登记：**会话引导这一刻**就是"常驻技能已被注入上下文"的事实时刻 ——
    # 平台此刻常驻着哪些技能，就记哪些。累积起来即可回答
    # 「这个技能有没有在某平台的某次会话里被注入过」。旁路，失败绝不影响预取。
    injected = 0 if res.get("budget") == "pause" else _record_injected(root, platform)
    payload = {
        **res,
        "tier": resolve_kind(tier),
        "capability_events_recorded": injected,  # (a) 使用登记：本会话登记了多少条
        "scope": list(route_scope(tier, args.context or "")),
        "hit_count": res.get("hit_count", 0),
        "capabilities": caps,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
    }
    # (c) **检索可见**（2026-11-02 补，pi 接入 P2/Task 10）：把这次预取写进查询账本。
    # 为何必须补：MCP 的 hub_search/hub_bootstrap 会写 `.sync/state/query.log-*.jsonl`（带 platform），
    # 但 **tier-bootstrap 这条路径（pi 扩展唯一走的路）从不写** ⇒ pi 的检索行为**完全不可见** ⇒
    # 「pi 近 7 天零检索」这个早期信号根本无从判断（通道死了也看不出）。
    # ⇒ 这里补写一条（action=bootstrap），让 query_report 的平台维度能看见 pi。
    try:
        from tools.mcp_audit import append_query_log

        append_query_log(
            root,
            {
                "action": "bootstrap",
                "platform": platform,
                "tier": payload["tier"],
                "query": (args.context or "")[:200],
                "hits": payload["hit_count"],
                "top_k": getattr(args, "top_k", 3),
                "elapsed_ms": payload["elapsed_ms"],
                "skipped": bool(payload.get("skipped")),
                "source": "tier_bootstrap",
            },
        )
    except Exception:  # noqa: BLE001 - 审计旁路，绝不影响预取
        pass

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(
            f"[tier] {payload['tier']}  scope={payload['scope']}  "
            f"hits={payload['hit_count']}  {payload['elapsed_ms']}ms"
            + (
                "  (暂停扩展检索)"
                if payload.get("budget") == "pause"
                else "  (skipped: light 不检索)"
                if payload.get("skipped")
                else ""
            )
        )
        print("上下文预算", payload.get("budget"), payload.get("usage"))
        if payload.get("checkpoint"):
            print(json.dumps(payload["checkpoint"], ensure_ascii=False))
        if payload.get("markdown"):
            print(payload["markdown"])
        caps = payload.get("capabilities") or {}
        if caps.get("suggested"):
            print("\n[能力建议]（只建议不安装）")
            for s in caps["suggested"]:
                flag = "需人工触发" if s.get("invoke") == "user" else "可自动触发"
                state = "（未在本平台实测到）" if s in caps.get("missing", []) else "（已装）"
                print(f"  - {s['name']} [{flag}]{state} :: {s['why']}")
    return 0
