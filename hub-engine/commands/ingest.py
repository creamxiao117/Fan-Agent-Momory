# @version V1.0 / 2026-09-07 / Hermes / hub CLI 子命令 ingest（engine.py P1 拆分）
"""CLI 子命令：`hub ingest` 对应的业务实现（从 engine.py V1.0 拆出）。

V1.0 (2026-09-07): engine.py P1 拆分原样搬入，行为零变化。
"""

import sys
from pathlib import Path

# 让 commands/ 子包能 import tools/ scripts/ common/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def cmd_ingest(args) -> int:

    from common.config import load_engine_config
    from common.proc import run_utf8
    from engine import chat, smart_chat  # lazy: 避免循环导入
    from sync import ingest

    cfg = load_engine_config()
    batch_model = str(cfg.get("batch_model", "") or "").strip()
    if batch_model:
        # 2026-12-15 用户裁定：去重任务开始前先查本地 LLM 状态，没启动就拉起来再干活。
        # （本机现役 = Strata :8080 qwen4-35b-a3b；首次加载约 4~6 分钟）
        try:
            from tools.llm_health import ensure_local_llm

            ens = ensure_local_llm()
            print(f"[llm_ensure] {ens['message']}")
        except Exception as exc:  # noqa: BLE001 - 拉起失败不得阻断 ingest（会退化为冲突区人工）
            print(f"[llm_ensure] 跳过（{type(exc).__name__}: {exc}）")
    chat_fn = (lambda prompt, root: smart_chat(prompt, root)) if batch_model else chat
    stat = ingest(
        Path(args.root),
        args.platform,
        chat_fn=chat_fn,
        strict_lint=getattr(args, "strict_lint", False),
    )
    # T2 (2026-09-07): 把 L1 lint 软门禁的 errors 直接打印（标红）
    lint_errs = stat.get("lint_errors") or []
    if lint_errs:
        print(
            f"  [L1 门禁] {len(lint_errs)} 张草稿不合规（软告警，{'-strict' if stat.get('status') == 'lint_blocked' else '继续 ingest'}）:"
        )
        for e in lint_errs[:5]:
            print(f"    - {e['name']}: {e['errors'][:2]}")
        if len(lint_errs) > 5:
            print(f"    ... 还有 {len(lint_errs) - 5} 张（省略）")
    # 2026-10-21 体检：把「真重复」与「决策不可用（LLM 挂/输出坏）⇒ 交人工」分开报。
    # 原先只报 duplicate=N（=进冲突区数），会把「LLM 不可用卡住一批」误读成「一堆重复卡」。
    llm_undecided = stat.get("llm_undecided") or 0
    dup_confirmed = stat.get("duplicate_confirmed") or 0
    if llm_undecided:
        print(
            f"  ⚠️ [去重降级] {llm_undecided} 张卡的 LLM 去重决策不可用（本地 LLM 不可用/输出无法解析）"
            f" ⇒ 已降级为 review 并进冲突区**待人工终审**（**不是重复卡**）"
            f"；提升命令：engine.py confirm --root <hub> <卡名> --from-conflicts"
        )
    if dup_confirmed:
        print(f"  [去重] {dup_confirmed} 张卡经 LLM 高置信判定为真重复（已丢弃草稿）")
    print(stat)

    # T1 (2026-09-07): ingest 成功后自动跑 post_ingest_hook 同步 INDEX.md
    # 解耦设计：hook 失败不阻塞 ingest（独立 commit/独立回退），可通过 --no-index 跳过
    if stat.get("status") == "ok" and not getattr(args, "no_index", False):
        moved = stat.get("moved", 0)
        promoted = stat.get("promoted", 0)
        if (moved + promoted) > 0:
            moved_names = stat.get("moved_names", []) + stat.get("promoted_names", [])
            if moved_names:
                hook_py = Path(__file__).resolve().parent.parent / "scripts" / "post_ingest_hook.py"
                python_exe = sys.executable
                try:
                    # ⚑ run_utf8：hook 打印中文 ⇒ 产出端不钉 UTF-8 时是 GBK 字节 ⇒
                    # 之前 r.stdout 会变 None ⇒ splitlines() AttributeError（被兜成 WARN，功能退化）
                    r = run_utf8(
                        [
                            python_exe,
                            str(hook_py),
                            "--root",
                            str(args.root),
                            "--names",
                            ",".join(moved_names),
                        ],
                        capture_output=True,
                        timeout=60,
                    )
                    if r.returncode == 0:
                        for line in r.stdout.splitlines():
                            print(f"  [hook] {line}")
                    else:
                        print(
                            f"  [hook WARN] exit={r.returncode}: {r.stderr.strip()[:200]}",
                            file=sys.stderr,
                        )
                except Exception as e:
                    print(f"  [hook WARN] {type(e).__name__}: {e}", file=sys.stderr)

    return 0 if stat["status"] == "ok" else 1
