"""门禁判红**必须同时进告警通道**（2026-12-07 F1）。

## 为什么需要

实测缺口（2026-12-01 ~ 12-07 连续 7 天）：

| 日期 | overall | gate_detail 非 pass | alerts |
|---|---|---|---|
| 11-21 | 100.0 | 无 | — |
| 12-07 | **88.0** | `audit=fail` `tests=fail` | **仅 1 条 info** |

⇒ 门禁看见缺陷了，但**没人被通知**。

## 根因

`collect_snapshot_alerts()` 跑在 `snapshot` **步内**，而 `gate_detail` 由
`_apply_gate_health()` 在**全部步跑完之后**才回填 ⇒ 告警采集时门禁结果
尚不存在 ⇒ 永远看不见。

## 判据

- 任一步 `fail` ⇒ **critical** 告警 `gate_failed`（含步名 + 输出摘要）
- 任一步 `warn` ⇒ **warning** 告警 `gate_warned`
- 幂等：同 rule 不重复追加
- 全 pass ⇒ **不新增任何告警**（反向用例，防「无脑报」）
"""

from __future__ import annotations

import pytest

from scripts.patrol.core import StepResult
from scripts.patrol_runner import _append_gate_alerts


def _step(name: str, status: str, output: str = "") -> StepResult:
    return StepResult(name=name, stage=f"{name}阶段", status=status, exit_code=0, output=output)


def test_fail_step_produces_critical_alert() -> None:
    """门禁 fail ⇒ 必须出 critical 告警（这是本次修复的核心断言）。"""
    snap: dict = {"alerts": []}
    _append_gate_alerts(snap, [_step("audit", "fail", "P0=0 P1=2"), _step("tests", "fail", "3 failed")])

    rules = {a["rule"]: a for a in snap["alerts"]}
    assert "gate_failed" in rules, f"门禁 fail 未产生告警: {snap['alerts']}"
    a = rules["gate_failed"]
    assert a["level"] == "critical", "门禁判红必须是阻断级"
    assert "audit" in a["message"] and "tests" in a["message"], "告警必须指名道姓哪几步红"
    assert "P0=0 P1=2" in a["message"], "告警必须带红步输出摘要，否则无法定位"
    assert a.get("suggestion"), "告警必须带可执行建议"


def test_warn_step_produces_warning_alert() -> None:
    """warn ⇒ warning 级（不与 fail 混淆）。"""
    snap: dict = {"alerts": []}
    _append_gate_alerts(snap, [_step("reconcile", "warn", "差异 1")])

    rules = {a["rule"]: a for a in snap["alerts"]}
    assert "gate_warned" in rules and rules["gate_warned"]["level"] == "warning"
    assert "gate_failed" not in rules, "warn 不应升级成 critical"


def test_all_pass_adds_no_alert() -> None:
    """反向用例：全绿 ⇒ **不得**新增告警（防「无脑报」把门禁变成噪音源）。"""
    snap: dict = {"alerts": [{"level": "info", "rule": "pending_confirmation", "message": "原有"}]}
    _append_gate_alerts(snap, [_step("lint", "pass"), _step("audit", "pass"), _step("tests", "pass")])

    assert len(snap["alerts"]) == 1, f"全绿却新增了告警: {snap['alerts']}"
    assert snap["alerts"][0]["rule"] == "pending_confirmation"


def test_idempotent_no_duplicate() -> None:
    """重复调用不追加重复告警（幂等）。"""
    snap: dict = {"alerts": []}
    steps = [_step("tests", "fail", "1 failed")]
    _append_gate_alerts(snap, steps)
    _append_gate_alerts(snap, steps)

    assert sum(1 for a in snap["alerts"] if a["rule"] == "gate_failed") == 1


def test_missing_alerts_key_is_created() -> None:
    """快照无 `alerts` 键 ⇒ 不得崩（回归：setdefault 兜底）。"""
    snap: dict = {}
    _append_gate_alerts(snap, [_step("tests", "fail")])
    assert isinstance(snap.get("alerts"), list) and snap["alerts"]


def test_non_list_alerts_is_repaired() -> None:
    """`alerts` 被写坏成非 list ⇒ 重建为 list，不崩。"""
    snap: dict = {"alerts": "坏值"}
    _append_gate_alerts(snap, [_step("tests", "fail")])
    assert isinstance(snap["alerts"], list) and any(a["rule"] == "gate_failed" for a in snap["alerts"])


@pytest.mark.parametrize("status", ["skip", "pass"])
def test_skip_is_not_reported(status: str) -> None:
    """skip（环境缺失）⇒ 不告警（无证据 ≠ 不一致，避免假红）。"""
    snap: dict = {"alerts": []}
    _append_gate_alerts(snap, [_step("recall", status)])
    assert not [a for a in snap["alerts"] if a["rule"] in ("gate_failed", "gate_warned")]
