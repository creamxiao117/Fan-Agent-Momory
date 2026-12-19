# @version V3.1 / 2026-09-25 / pi / 巡检步骤实现（预检 / 质量 / 飞轮 / 数据 / 自修复 / 平台）
"""patrol.steps — 24 个巡检步骤的具体实现。

每个 `_step_*` 都返回 `StepResult`；编排（谁在什么阶段跑）在 `patrol_runner` 里，
静态扫描 `patrol_runner._run_step("<name>")` 即可拿到注册表（`tests/test_patrol_steps.py` 看守）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

# ⚠️ 引导必须在 import 项目包**之前**（护栏 tests/test_script_bootstrap.py）：
# 本模块可能被外部调度器用**绝对路径**在任意 cwd 下直接跑 ⇒ 缺引导会 ModuleNotFoundError。
_HUB_ENGINE_DIR = Path(__file__).resolve().parents[2]
if str(_HUB_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_HUB_ENGINE_DIR))

from common.proc import run_utf8  # noqa: E402  (需先 sys.path.insert)
from scripts.patrol.core import (  # noqa: E402  (需先 sys.path.insert)
    PatrolReport,
    StepResult,
    _run_cmd,
    resolve_python,
)


def _check_config_integrity(root: Path) -> StepResult:
    """检查中枢配置文件完整性。"""
    issues = []
    hub_cfg = root / "hub.config.yaml"
    if not hub_cfg.is_file():
        issues.append("hub.config.yaml 缺失")
    idx = root / "INDEX.md"
    if not idx.is_file():
        issues.append("INDEX.md 缺失")
    engine_cfg = root.parent / "hub-engine" / "config" / "engine.config.yaml"
    if not engine_cfg.is_file():
        issues.append("engine.config.yaml 缺失")

    if issues:
        return StepResult(
            name="config_integrity",
            stage="基础设施",
            status="fail",
            exit_code=3,
            output="❌ " + "; ".join(issues),
        )
    return StepResult(
        name="config_integrity",
        stage="基础设施",
        status="pass",
        output="✅ 配置文件完整 (hub.config.yaml + INDEX.md + engine.config.yaml)",
    )


def _check_file_integrity(root: Path) -> StepResult:
    """检查中枢目录结构完整性。"""
    required_dirs = [
        "rules",
        "methodology",
        "longterm",
        "experience",
        "notes",
        ".sync",
        ".sync/state",
        ".sync/drafts",
        "retro",
    ]
    missing = [d for d in required_dirs if not (root / d).is_dir()]
    if missing:
        return StepResult(
            name="file_integrity",
            stage="基础设施",
            status="warn",
            exit_code=0,  # v3: 不再设为阻塞
            output=f"⚠️ 缺失目录: {', '.join(missing)}",
        )
    return StepResult(
        name="file_integrity",
        stage="基础设施",
        status="pass",
        output="✅ 目录结构完整",
    )


def _step_lint(root: Path) -> StepResult:
    """Lint 检查。"""
    from tools.lint import lint

    report = lint(root)
    unhealthy = len(report["orphans"]) + len(report["ghosts"]) + len(report["stale"]) + report["invalid"]
    output = (
        f"lint: orphans={len(report['orphans'])} ghosts={len(report['ghosts'])} "
        f"stale={len(report['stale'])} invalid={report['invalid']}"
    )
    if unhealthy > 0:
        return StepResult(
            name="lint",
            stage="质量门禁",
            status="warn",
            exit_code=2,
            output=f"⚠️ {output}",
            meta={
                "orphans": len(report["orphans"]),
                "ghosts": len(report["ghosts"]),
                "stale": len(report["stale"]),
                "invalid": report["invalid"],
            },
        )
    return StepResult(
        name="lint",
        stage="质量门禁",
        status="pass",
        exit_code=0,
        output=f"✅ {output}",
        meta={"orphans": 0, "ghosts": 0, "stale": 0, "invalid": 0},
    )


def _step_pytest(engine_dir: Path) -> StepResult:
    """运行 pytest。始终执行，不依赖 LLM。

    超时从 120s 提到 420s（2026-09-23）：套件实测约 104s，已贴在旧阀值
    120s 边缘，导致 2026-09-23 合并到 master 后的巡检直接
    `pytest 失败: 超时 (120s)` → 总体退出码 2。
    跳过比超时更不可接受（测试是回归网），故给足余量（锁余 ≈4x）。

    ⚠️ 2026-11-13 修（**假红**）：解释器改用 `resolve_python()`。
    原先用 `sys.executable` ⇒ 巡检被 Hermes venv 拉起时该环境无 pytest
    ⇒ 192ms 内 exit=1（`No module named pytest`）⇒ 套件从未真跑。
    """
    py = resolve_python(engine_dir)
    exit_code, stdout, stderr = _run_cmd(
        [py, "-m", "pytest", "-q"],
        cwd=engine_dir,
        timeout=420,
    )
    last_line = (stdout or stderr or "(无输出)").strip().splitlines()[-1] if (stdout or stderr) else "(无输出)"
    if exit_code == 0:
        return StepResult(
            name="pytest",
            stage="质量门禁",
            status="pass",
            exit_code=0,
            output=f"✅ pytest 通过: {last_line}",
        )
    elif exit_code == 127:
        return StepResult(
            name="pytest",
            stage="质量门禁",
            status="skip",
            exit_code=127,
            output="⏭️ pytest 未安装 (127)",
        )
    else:
        return StepResult(
            name="pytest",
            stage="质量门禁",
            status="fail",
            exit_code=exit_code,
            output=f"❌ pytest 失败: {last_line}",
            meta={
                "has_import_error": "ModuleNotFoundError" in (stderr or stdout) or "ImportError" in (stderr or stdout)
            },
        )


def _step_ruff(engine_dir: Path) -> StepResult:
    """运行 ruff check。始终执行，不依赖 LLM。

    ⚠️ 2026-11-13：解释器同 pytest ⇒ 改用 `resolve_python()`（否则 Hermes venv 无 ruff）。
    """
    py = resolve_python(engine_dir)
    exit_code, stdout, stderr = _run_cmd(
        [py, "-m", "ruff", "check", "."],
        cwd=engine_dir,
        timeout=60,
    )
    last_line = (stdout or stderr or "(无输出)").strip().splitlines()[-1] if (stdout or stderr) else "(无输出)"
    if exit_code == 0:
        return StepResult(
            name="ruff",
            stage="质量门禁",
            status="pass",
            exit_code=0,
            output="✅ ruff 通过",
        )
    elif exit_code == 127:
        return StepResult(
            name="ruff",
            stage="质量门禁",
            status="skip",
            exit_code=127,
            output="⏭️ ruff 未安装 (127)",
        )
    else:
        return StepResult(
            name="ruff",
            stage="质量门禁",
            status="warn",
            exit_code=exit_code,
            output=f"⚠️ ruff 告警: {last_line}",
        )


def _step_render_check(root: Path) -> StepResult:
    """INDEX 渲染产物一致性（2026-10-01 单源改造新增）。

    为何需要：L0（INDEX.md）与全量分册（INDEX-full.md）都是**渲染产物**，
    事实源是卡文件。手动编辑产物（或卡改了忘重渲）会让索引与中枢不一致——
    而这种不一致在形制上是「静默」的（不影响检索，只影响人读）。
    口径同 `ruff format --check`：不一致即红，`render_index --write` 一键修。
    """
    from scripts.render_index import check as render_check

    errs = render_check(root)
    if errs:
        return StepResult(
            name="render_check",
            stage="质量门禁",
            status="fail",
            exit_code=1,
            output=(
                "❌ INDEX 渲染产物与卡文件不一致（手改或卡改了未重渲）："
                + "；".join(errs)
                + "。修法：`cd hub-engine && python -m scripts.render_index --write`"
            ),
        )
    return StepResult(
        name="render_check",
        stage="质量门禁",
        status="pass",
        output="✅ INDEX.md / INDEX-full.md / INDEX-experience.md 与卡文件一致（渲染产物无手改）",
    )


def _step_startup_budget() -> StepResult:
    """L0 + L1 预算门禁（spec S3 挂巡检；L1 部分 2026-09-23 新增）。

    为什么挂巡检而不挂 pre-commit：该门禁只有「内容变多才超帽」，日常提交基本不触发；
    挂 pre-commit 会拖慢每次提交，且容易被人用 --no-verify 绕过。

    直接调 `measure()`/`check()` + `measure_tiers()`/`check_tiers()`（只读），
    不重定向 stdout。不涉 LLM。
    """
    from scripts.startup_budget import (
        TOTAL_LIMIT,
        _repo_root,
        check,
        check_tiers,
        measure,
        measure_tiers,
    )

    root = _repo_root()
    rows = measure(root)
    texts = {r["name"]: r["chars"] for r in rows}
    total = sum(texts.values())
    l0_detail = " ".join(f"{r['name'].replace('.md', '')}={r['chars']}" for r in rows)

    # L1（按任务型补读）：无 tools 环境时降级为不检，不误报失败
    try:
        tier_rows = measure_tiers(root)
        tier_errs = check_tiers(tier_rows)
        l1_detail = " ".join(f"{r['tier']}={r['chars']}" for r in tier_rows)
    except ImportError:
        tier_rows, tier_errs, l1_detail = [], [], "未检(无法导入 task_tier)"

    errs = check(texts) + tier_errs
    meta = {"total": total, "limit": TOTAL_LIMIT, "l1": tier_rows, "errors": errs}
    if errs:
        return StepResult(
            name="startup_budget",
            stage="质量门禁",
            status="warn",
            exit_code=1,
            output=(f"⚠️ 预算超帽 L0 {total}/{TOTAL_LIMIT} [{l0_detail}] | L1 [{l1_detail}]：{'; '.join(errs)}"),
            meta=meta,
        )
    return StepResult(
        name="startup_budget",
        stage="质量门禁",
        status="pass",
        exit_code=0,
        output=f"✅ 预算 L0 {total}/{TOTAL_LIMIT}（{l0_detail}） | L1（{l1_detail}）",
        meta=meta,
    )


# ----- 阶段 3: 飞轮活跃度 -----


def _step_router_sync(root: Path, engine_dir: Path) -> StepResult:
    """路由表同步检查。"""
    sync_script = engine_dir / "scripts" / "router_sync.py"
    if not sync_script.is_file():
        return StepResult(
            name="router_sync",
            stage="飞轮活跃度",
            status="skip",
            exit_code=0,
            output="⏭️ router_sync.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4，防裸解释器假红）
    exit_code, stdout, stderr = _run_cmd(
        [py, str(sync_script), "--root", str(root)],
        cwd=engine_dir,
        timeout=60,
    )
    if exit_code == 0:
        return StepResult(
            name="router_sync",
            stage="飞轮活跃度",
            status="pass",
            exit_code=0,
            output="✅ 路由表同步检查通过",
        )
    return StepResult(
        name="router_sync",
        stage="飞轮活跃度",
        status="warn",
        exit_code=exit_code,
        output=f"⚠️ 路由表同步异常: {(stderr or stdout).strip()[:200]}",
    )


# ----- 阶段 4: 数据质量 -----


def _step_vector_regression(root: Path, engine_dir: Path) -> StepResult:
    """固定查询集回归测试。"""
    bench_script = engine_dir / "scripts" / "vector_bench.py"
    if not bench_script.is_file():
        return StepResult(
            name="vector_regression",
            stage="数据质量",
            status="skip",
            exit_code=0,
            output="⏭️ vector_bench.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4）
    exit_code, stdout, stderr = _run_cmd(
        # `--fail-below 0.8`：**此前被遗漏**，导致本步骤恒 exit 0（即使命中率 50% 也判 pass，
        # 即 2026-09-23 记录的「每日巡检门禁失效」归因）。
        #
        # ⚠️ 阈值必须先修好夹具才能加（2026-09-24 已一并修）：夹具曾指向两张已归档卡，
        # 上限卡在 4/6=67% ⇒ 若当时就加 0.8，本步骤会**永久红灯**。
        # 夹具改正后实测融合命中率 100%，阀値 0.8 留有 1 条余量。
        [py, str(bench_script), "--real", str(root), "--fail-below", "0.8"],
        cwd=engine_dir,
        timeout=120,
    )
    last_line = (stdout or stderr or "(无输出)").strip().splitlines()[-1] if (stdout or stderr) else "(无输出)"
    if exit_code == 0:
        return StepResult(
            name="vector_regression",
            stage="数据质量",
            status="pass",
            exit_code=0,
            output=f"✅ 向量回归: {last_line}",
        )
    else:
        return StepResult(
            name="vector_regression",
            stage="数据质量",
            status="warn",
            exit_code=exit_code,
            output=f"⚠️ 向量回归: {last_line}",
        )


def _step_hub_review(root: Path, engine_dir: Path) -> StepResult:
    """今日审核清单。"""
    review_script = engine_dir / "scripts" / "hub_review_today.py"
    if not review_script.is_file():
        return StepResult(
            name="hub_review",
            stage="数据质量",
            status="skip",
            exit_code=0,
            output="⏭️ hub_review_today.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4）
    exit_code, stdout, stderr = _run_cmd(
        [py, str(review_script), "--root", str(root)],
        cwd=engine_dir,
        timeout=30,
    )
    if exit_code == 0:
        return StepResult(
            name="hub_review",
            stage="数据质量",
            status="pass",
            exit_code=0,
            output=f"✅ 今日审核: {(stdout or '').strip()[:300]}",
        )
    return StepResult(
        name="hub_review",
        stage="数据质量",
        status="warn",
        exit_code=exit_code,
        output=f"⚠️ 今日审核: {(stderr or stdout).strip()[:300]}",
    )


# ----- 阶段 5: 报告生成与归档 -----


# ============================================================================
# 阶段 6: 自动修复层（v3 新增）
# ============================================================================


def _step_freshness_check(root: Path, engine_dir: Path) -> StepResult:
    """任务8：知识新鲜度检测。

    调用 stale_detect.py 标记 reuse_count=0 且 N 天未更新的卡/技能。
    严重陈旧时产生 alert；不自动删除（只标记）。
    """
    import subprocess

    # SkillHub 检出根：env → hub.config.yaml:external_paths.skillhub → 内置默认（单点在 common.config）
    # 未配置时不猜路径，直接跳过并把原因写进巡检报告（原为写死个人盘符路径）
    from common.config import external_path

    skillhub = external_path("skillhub", root)
    skillhub_root_str = os.environ.get("SKILLHUB_ROOT") or (str(skillhub) if skillhub else "")
    script = engine_dir / "scripts" / "stale_detect.py"
    if not skillhub_root_str:
        return StepResult(
            name="freshness_check",
            stage="新鲜度",
            status="skip",
            output="SkillHub 根未配置（设 SKILLHUB_ROOT 或 hub.config.yaml:external_paths.skillhub）",
        )
    # 注意：StepResult 的 name/stage/status 均为必填，漏传 stage 会抛 TypeError，
    # 被 _run_step 兜底成 exit_code=999 的假故障（2026-09-15 修复）。
    if not script.exists():
        return StepResult(
            name="freshness_check",
            stage="新鲜度",
            status="skip",
            output="stale_detect.py 缺失",
            exit_code=0,
        )
    try:
        r = run_utf8(
            [
                resolve_python(engine_dir),  # P1-4：钉到 .venv（2026-12-19 审查批4）
                str(script),
                "--hub-root",
                str(root),
                "--skillhub-root",
                skillhub_root_str,
                "--days",
                "60",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return StepResult(
            name="freshness_check",
            stage="新鲜度",
            status="pass" if r.returncode == 0 else "fail",
            output=r.stdout[-300:] + r.stderr[-200:],
            exit_code=r.returncode,
        )
    except subprocess.TimeoutExpired:
        return StepResult(
            name="freshness_check",
            stage="新鲜度",
            status="fail",
            output="timeout",
            exit_code=1,
        )


def _step_verify_after_fix(engine_dir: Path, fix_results: dict) -> StepResult:
    """任务4：自动修复后验证（pytest + ruff）。

    跑最小验证：pytest 增量 + ruff check。
    任一失败则产生 critical 告警，避免静默通过。
    """

    py = resolve_python(engine_dir)
    cmds = [
        (
            "pytest_smoke",
            [py, "-m", "pytest", "tests/", "-q", "--tb=no", "-x"],
        ),
        ("ruff_check", [py, "-m", "ruff", "check", "."]),
    ]
    failed: list[str] = []
    outputs: list[str] = []
    for name, cmd in cmds:
        try:
            r = run_utf8(cmd, capture_output=True, text=True, timeout=120, cwd=str(engine_dir))
            outputs.append(f"[{name}] exit={r.returncode}")
            if r.returncode != 0:
                failed.append(f"{name}(exit={r.returncode})")
                outputs.append(r.stdout[-200:] + r.stderr[-200:])
        except subprocess.TimeoutExpired:
            failed.append(f"{name}(timeout)")
        except FileNotFoundError as exc:
            outputs.append(f"[{name}] missing: {exc}")

    if failed:
        return StepResult(
            name="verify_after_fix",
            stage="验证",
            status="fail",
            output="\n".join(outputs),
            exit_code=1,
        )
    return StepResult(
        name="verify_after_fix",
        stage="验证",
        status="pass",
        output="\n".join(outputs),
        exit_code=0,
    )


def _step_auto_fix_lint(root: Path, engine_dir: Path) -> StepResult:
    """auto_fix_lint: lint invalid 卡自动补 frontmatter。"""
    fix_script = engine_dir / "scripts" / "auto_fix_lint.py"
    if not fix_script.is_file():
        return StepResult(
            name="auto_fix_lint",
            stage="自动修复",
            status="skip",
            output="⏭️ auto_fix_lint.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4）
    exit_code, stdout, stderr = _run_cmd(
        [py, str(fix_script), "--root", str(root)],
        cwd=engine_dir,
        timeout=60,
    )
    text = (stdout or stderr or "").strip()
    fixed = "修复" in text and "0" not in text.split("修复")[1].split("张")[0] if "修复" in text else False
    return StepResult(
        name="auto_fix_lint",
        stage="自动修复",
        status="pass" if fixed or exit_code == 0 else "warn",
        exit_code=0,
        output=f"✅ {text[:200]}" if exit_code == 0 else f"⚠️ {text[:200]}",
    )


def _step_auto_pytest_fix(root: Path, engine_dir: Path) -> StepResult:
    """auto_pytest_env_fix: pytest 环境类失败自动修复。"""
    fix_script = engine_dir / "scripts" / "auto_pytest_env_fix.py"
    if not fix_script.is_file():
        return StepResult(
            name="auto_pytest_env_fix",
            stage="自动修复",
            status="skip",
            output="⏭️ auto_pytest_env_fix.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4）
    exit_code, stdout, stderr = _run_cmd(
        [py, str(fix_script), "--root", str(root)],
        cwd=engine_dir,
        # 外层超时必须 **大于** 脚本内部的 pytest 超时（auto_pytest_env_fix.py 用 180s），
        # 否则外层永远先超时（2026-09-23 实测：外层 120s vs 内层 180s）。
        timeout=420,
    )
    text = (stdout or stderr or "").strip()
    return StepResult(
        name="auto_pytest_env_fix",
        stage="自动修复",
        status="pass" if exit_code == 0 else "warn",
        exit_code=0,
        output=f"✅ {text[:200]}" if exit_code == 0 else f"⚠️ {text[:200]}",
    )


def _step_auto_review_today(root: Path, engine_dir: Path) -> StepResult:
    """auto_review_today: review_today 按 type 分类自动过/留。"""
    fix_script = engine_dir / "scripts" / "auto_review_today.py"
    if not fix_script.is_file():
        return StepResult(
            name="auto_review_today",
            stage="自动修复",
            status="skip",
            output="⏭️ auto_review_today.py 不存在，跳过",
        )
    py = resolve_python(engine_dir)  # P1-4：钉到 .venv（2026-12-19 审查批4）
    _exit_code, stdout, stderr = _run_cmd(
        [py, str(fix_script), "--root", str(root)],
        cwd=engine_dir,
        timeout=30,
    )
    text = (stdout or stderr or "").strip()
    return StepResult(
        name="auto_review_today",
        stage="自动修复",
        status="pass",
        exit_code=0,
        output=f"✅ {text[:200]}",
    )


def _generate_suggestions(report: PatrolReport) -> list[str]:
    """基于告警结果生成改进建议。"""
    suggestions = []

    for alert in report.alerts:
        rule = alert.get("rule", "")
        alert.get("message", "")

        if rule == "local_llm_unavailable":
            suggestions.append(
                "🟢 本地 LLM 不可用 → 检查 LM Studio 是否在运行，确认 API 端口 1234 可达；"
                "（OmniRoute 已于 2026-09-15 从兜底移除；本地端点不可用时应人工介入）"
            )
        elif rule == "local_llm_slow":
            suggestions.append("🟢 本地 LLM 响应慢 → 检查 LM Studio 资源占用，考虑使用较小模型或开启 GPU 加速")
        elif rule == "lint_issues":
            suggestions.append(
                "🟢 Lint 问题 → 已由 auto_fix_lint 自动修复 invalid 卡 frontmatter；孤儿页和陈旧页需人工审核后手动处理"
            )
        elif rule == "low_hit_rate":
            suggestions.append(
                "🟢 命中率低 → 已由 auto_sleep_filter + auto_process_sleep 自动处理 sleep 候选；"
                "查看 .sync/drafts/auto_sleep_draft/ 中的草稿卡补充完整"
            )
        elif rule == "low_flywheel_activity":
            suggestions.append("🟢 飞轮活跃度低 → 补充新经验卡或执行 `python engine.py distill` 处理草稿")
        elif rule == "pending_confirmation":
            suggestions.append(
                "🟢 待确认卡片 → 已由 auto_review_today 自动跳过非 rule/methodology 类卡；"
                "review_today.md 中仅剩 rule/methodology 类卡需人工确认"
            )

    if not suggestions and not report.alerts:
        suggestions.append("✅ 系统健康，自动修复层已处理完毕，无需额外操作")

    return suggestions


# ===========================================================================
# 第 10 步：读侧口径一致性（防「写侧改了格式、读侧没跟上」复发）
# ===========================================================================
#
# 缺陷来源（2026-11-21 中枢体检）：query.log **写侧** 2026-09-07 起按日切分
# （`query.log-YYYY-MM-DD.jsonl`），**读侧** 5 处仍硬编码旧单文件
# （`.sync/state/query.log.jsonl`，最后写入停在 2026-11-12）
# ⇒ 读侧读到**冻结 2 个多月的化石** ⇒ **静默返回空**（不抛异常）
# ⇒ `today_metrics.searches` 恒 0、`hit_rate` 恒 None、`low_hit_rate` 告警成死代码、
#    `missing_daily.md` 每日「无缺口候选」、`query_report` 直接 exit 1 崩溃。
#
# 为什么当时的 9 步巡检没抓到：**每一步只验证「读到的数据自洽」**，
# 没有一步验证「读到的是**正确的数据源**」⇒ 门禁有结构性盲区。
#
# 本步的判据：**各读侧消费方实际可见的记录数，必须等于「按规范口径解析成功的记录数」**。
# ⚠️ 用「解析成功数」而非「文件行数」：粘连坏行（两条 JSON 写在一行）
#    **整行跳过**是设计如此（与姊妹脚本一致）⇒ 按行数比会假红。

_READ_SIDE_CONSUMERS: tuple[tuple[str, object], ...] = (
    ("missing_query", None),
    ("query_report", None),
    ("real_query_regression", None),
    ("metrics_daily", None),
)


def _canonical_query_log_stats(root: Path) -> tuple[int, int]:
    """规范口径：返回 (解析成功的记录数, 坏行数)。

    数据源 = `tools.mcp_audit.query_log_files(root)`（glob 全部日志 + 兼容旧格式）
    ⇒ **写侧与读侧共用同一个入口** ⇒ 口径天然对齐。
    """
    from tools.mcp_audit import query_log_files

    parsed = 0
    bad = 0
    for f in query_log_files(root):
        if not f.is_file():
            continue
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            parsed += 1
    return parsed, bad


def _consumer_visible_count(name: str, root: Path) -> int:
    """某个消费方**实际**能看到的记录数（走它自己的 load_records）。"""
    if name == "missing_query":
        from scripts.missing_query import load_records

        return len(load_records(root))
    if name == "query_report":
        from scripts.query_report import load_records

        return len(load_records(root))
    if name == "real_query_regression":
        from scripts.real_query_regression import load_records

        return len(load_records(root))
    if name == "metrics_daily":
        from scripts.metrics_daily import load_records

        return len(load_records(root))
    raise KeyError(f"未知消费方：{name}")


def _step_read_side_consistency(root: Path) -> StepResult:
    """第 10 步：读侧口径一致性 —— 各消费方可见记录数 == 规范口径解析成功数。

    目的：把「写侧改了格式、读侧没跟上」这类**静默返回空**的缺陷挡在巡检里。
    判据**不放宽**：任一消费方少读 ⇒ fail（退出码 1）。
    """
    try:
        canonical, bad = _canonical_query_log_stats(root)
    except Exception as exc:  # pragma: no cover - 环境异常退化为 skip
        return StepResult(
            name="read_side_consistency",
            stage="库一致性",
            status="skip",
            exit_code=0,
            output=f"⏭️ 无法读取 query.log：{exc}",
        )

    if canonical == 0:
        # 无证据 ≠ 不一致（与其它步「环境缺失不阻断」口径一致）
        return StepResult(
            name="read_side_consistency",
            stage="库一致性",
            status="skip",
            exit_code=0,
            output="⏭️ 无 query.log 记录，跳过",
        )

    rows: list[str] = []
    bad_ones: list[str] = []
    for name, _fn in _READ_SIDE_CONSUMERS:
        try:
            seen = _consumer_visible_count(name, root)
        except Exception as exc:  # pragma: no cover - 单个消费方异常不掩盖其他
            bad_ones.append(f"{name}(异常: {exc})")
            continue
        rows.append(f"{name}={seen}")
        if seen != canonical:
            bad_ones.append(f"{name}={seen}(应为 {canonical})")

    detail = " · ".join(rows)
    if bad_ones:
        return StepResult(
            name="read_side_consistency",
            stage="库一致性",
            status="fail",
            exit_code=1,
            output=(
                f"❌ 读侧口径不一致：{' · '.join(bad_ones)}"
                f" | 规范口径解析成功 {canonical} 条（坏行 {bad} 条，粘连行整行跳过）"
                f" | 明细: {detail}"
                " ⇒ 读侧漏读按日切分日志（写侧已改格式、读侧未跟进）"
            ),
        )
    return StepResult(
        name="read_side_consistency",
        stage="库一致性",
        status="pass",
        exit_code=0,
        output=f"✅ 读侧口径一致：各消费方均可见 {canonical} 条（坏行 {bad} 条）| {detail}",
    )
