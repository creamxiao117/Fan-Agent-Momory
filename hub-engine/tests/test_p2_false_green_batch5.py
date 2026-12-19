"""批5（2026-12-19 审查报告 P2 抽验）假绿回归网。

覆盖条目：
- P2-1 commands/status.py::collect_today_metrics：畸形 hit_count 不得崩系统计
- P2-2 tools/lint.py + commands/lint.py：坏 hub.config.yaml 必须在 lint() 报告
  显式上浮（platform_memory_config_error）并由 cmd_lint 打印，不再
  `except Exception: return []` 静默假绿；退出码契约不变（非 unhealthy 权重）
- P2-3 三个 legacy query.log 脚本：钉住「读按日切分日志」（2026-11-21 已修，防回归）
- P2-4 追加写必须显式 newline="\n"（engine.py:592 + 全仓同类 12 处，类修）
- P2-5 load_engine_config 支持显式 hub_root（不再无视 --root 硬推路径）

先证红再修：P2-1/2/4/5 在修复前应红；P2-3 钉桩修前即绿（修的是历史缺陷）。
"""

from __future__ import annotations

import inspect
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from commands.status import collect_today_metrics
from common.config import load_engine_config, load_yaml
from tools.lint import check_platform_memory_ratchet, lint

_ENGINE = Path(__file__).resolve().parents[1]
_TZ8 = timezone(timedelta(hours=+8))


def _write_log(root: Path, name: str, records: list[dict]) -> None:
    state = root / ".sync" / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / name).write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )


def _broken_config_hub(tmp_path: Path) -> Path:
    """最小中枢骨架 + 坏 hub.config.yaml（未闭合 flow 序列 ⇒ YAMLError）。"""
    root = tmp_path / "hub"
    (root / "rules").mkdir(parents=True)
    (root / "INDEX.md").write_text("", encoding="utf-8")
    (root / "hub.config.yaml").write_text("platforms: [broken\n", encoding="utf-8")
    return root


# ---------- P2-1：畸形 hit_count 不崩系统计 ----------


def test_status_tolerates_malformed_hit_count(tmp_path):
    root = tmp_path / "hub"
    today = datetime.now(_TZ8).date().isoformat()
    _write_log(
        root,
        "query.log.jsonl",
        [
            {"ts": f"{today}T09:00:00+08:00", "action": "search", "hit_count": 2},
            {"ts": f"{today}T09:05:00+08:00", "action": "search", "hit_count": "oops"},
            {"ts": f"{today}T09:10:00+08:00", "action": "search", "hit_count": 0},
            {"ts": f"{today}T09:15:00+08:00", "action": "reuse"},
        ],
    )
    m = collect_today_metrics(root)
    assert m["searches"] == 2  # 坏行整条跳过，不计入
    assert m["hits"] == 1
    assert m["misses"] == 1
    assert m["reuse_ops"] == 1


# ---------- P2-2：坏配置必须显式上浮，不再静默假绿 ----------


def test_load_yaml_strict_raises_on_broken_yaml(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("a: [unclosed\n", encoding="utf-8")
    assert load_yaml(p) == {}  # 默认口径不变：坏文件 → 空 dict
    with pytest.raises(yaml.YAMLError):
        load_yaml(p, strict=True)
    # 文件缺失仍属合法空（strict 不改变该语义）
    assert load_yaml(tmp_path / "nope.yaml", strict=True) == {}


def test_ratchet_broken_config_raises(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    (root / "hub.config.yaml").write_text("platforms_global: [oops\n", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        check_platform_memory_ratchet(root)


def test_lint_surfaces_broken_platform_config(tmp_path):
    root = _broken_config_hub(tmp_path)
    rep = lint(root)  # 不得抛异常——降级必须进报告而非炸掉 CLI
    err = rep.get("platform_memory_config_error")
    assert err, "坏 hub.config.yaml 必须在报告中显式上浮（P2-2 假绿）"
    assert "YAMLError" in err


def test_cmd_lint_prints_config_error(tmp_path, capsys):
    from commands.lint import cmd_lint

    root = _broken_config_hub(tmp_path)

    class _Args:
        pass

    _Args.root = str(root)
    rc = cmd_lint(_Args())
    out = capsys.readouterr().out
    assert "hub.config.yaml" in out and "解析失败" in out, "cmd_lint 必须打印平台记忆体检降级"
    assert rc == 0  # 退出码契约不变：非 unhealthy 权重（策略变更需另行拍板）


# ---------- P2-3（钉桩：2026-11-21 已修，防回归） ----------


def test_legacy_readers_see_daily_split_logs(tmp_path):
    from scripts.metrics_daily import load_records as metrics_load
    from scripts.query_report import load_records as qreport_load
    from scripts.real_query_regression import load_records as realreg_load

    root = tmp_path / "hub"
    today = date.today().isoformat()
    recs = [
        {"ts": f"{today}T09:00:00+08:00", "action": "search", "query": "q1", "hit_count": 1},
        {"ts": f"{today}T09:01:00+08:00", "action": "search", "query": "q2", "hit_count": 0},
    ]
    _write_log(root, f"query.log-{today}.jsonl", recs)
    for loader in (metrics_load, qreport_load, realreg_load):
        assert len(loader(root)) == 2, f"{loader.__module__} 看不到按日切分日志（P2-3 回归）"


# ---------- P2-4（类修门禁：追加写必须显式 newline） ----------

_PROD_DIRS = ("commands", "tools", "common", "scripts")
_ROOT_FILES = ("engine.py", "sync.py", "mcp_server.py")
# 模式片段拼接，避免门禁扫描时自命中（tests/ 不在扫描范围）
_OPEN_A = re.compile("open\\([^)]*" + '"a"' + "[^)]*\\)")


def _prod_py_files() -> list[Path]:
    files = [_ENGINE / f for f in _ROOT_FILES if (_ENGINE / f).is_file()]
    for d in _PROD_DIRS:
        files.extend(sorted((_ENGINE / d).rglob("*.py")))
    return [f for f in files if "__pycache__" not in f.parts]


def test_append_writes_have_explicit_newline():
    bad: list[str] = []
    for f in _prod_py_files():
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if _OPEN_A.search(line) and "newline" not in line:
                bad.append(f"{f.relative_to(_ENGINE)}:{i}")
    assert not bad, "追加写缺 newline（P2-4 类修）：" + ", ".join(bad)


# ---------- P2-5：load_engine_config 接受显式 hub_root ----------


def test_load_engine_config_accepts_hub_root(tmp_path, monkeypatch):
    monkeypatch.delenv("HUB_CONFIG_PATH", raising=False)
    assert "hub_root" in inspect.signature(load_engine_config).parameters, (
        "load_engine_config 必须接受显式 hub_root（P2-5：不再无视 --root 硬推）"
    )
    hub = tmp_path / "hub"
    (hub / "system").mkdir(parents=True)
    (hub / "system" / "config.yaml").write_text("batch_model: sentinel-b5\n", encoding="utf-8")
    cfg = load_engine_config(hub_root=hub)
    assert cfg.get("batch_model") == "sentinel-b5"
