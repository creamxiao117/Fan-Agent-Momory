"""ensure_local_llm（去重/周检前自动拉起本地 LLM）+ 看板采集/渲染 + 周检（qwen4）。

2026-12-15：本地模型栈换轨 Strata（8080 / qwen4-35b-a3b）。用户裁定：
  去重任务与每周健康检查开始前，先查本地 LLM 状态，没启动就把服务拉起来。
"""

from __future__ import annotations

from pathlib import Path

import engine
from scripts.bootstrap_hub import bootstrap
from scripts.hub_health import (
    _weekly_prompt,
    collect_dashboard_data,
    render_dashboard_html,
    run_weekly_review,
)
from tools import llm_health


class TestEnsureLocalLlm:
    def _patch_cfg(self, monkeypatch, local_cfg: dict):
        monkeypatch.setattr(llm_health, "_local_chat_cfg", lambda: local_cfg)

    def test_online_no_start(self, monkeypatch):
        self._patch_cfg(monkeypatch, {"url": "http://127.0.0.1:8080/v1/chat/completions"})
        monkeypatch.setattr(llm_health.LLMHealthChecker, "is_available", lambda self: True)
        res = llm_health.ensure_local_llm()
        assert res["ready"] is True and res["started"] is False

    def test_offline_no_autostart(self, monkeypatch):
        self._patch_cfg(monkeypatch, {"url": "http://127.0.0.1:8080/v1/chat/completions"})
        monkeypatch.setattr(llm_health.LLMHealthChecker, "is_available", lambda self: False)
        llm_health._ensure_attempt.clear()
        res = llm_health.ensure_local_llm()
        assert res["ready"] is False and res["started"] is False

    def test_offline_autostart_spawns_and_waits(self, monkeypatch, tmp_path):
        log = tmp_path / "x.log"
        self._patch_cfg(
            monkeypatch,
            {
                "url": "http://127.0.0.1:8080/v1/chat/completions",
                "autostart": {"enabled": True, "command": "fake-python", "args": ["srv.py"], "ready_timeout": 5},
            },
        )
        seq = iter([False, False, True])  # 首查离线 → 拉起 → 第 2 次轮询变在线
        monkeypatch.setattr(llm_health.LLMHealthChecker, "is_available", lambda self: next(seq, True))
        spawned = {}

        class FakeProc:
            pass

        def fake_popen(cmd, **kw):
            spawned["cmd"] = cmd
            return FakeProc()

        monkeypatch.setattr("subprocess.Popen", fake_popen)
        llm_health._ensure_attempt.clear()
        res = llm_health.ensure_local_llm(timeout=5, poll=0.01, log_path=log)
        assert res["ready"] is True and res["started"] is True
        assert spawned["cmd"] == ["fake-python", "srv.py"]


class TestDashboard:
    def test_collect_and_render(self, tmp_path):
        root = bootstrap(tmp_path)
        data = collect_dashboard_data(root, None)
        for key in ("health_scores", "lint", "platforms", "queues", "llm_status", "generated_at"):
            assert key in data, key
        html = render_dashboard_html(data)
        assert html.startswith("<!DOCTYPE html>")
        assert "/*__DATA__*/null" not in html
        assert "记忆中枢 · 健康看板" in html
        assert str(root).replace("\\", "\\\\") in html or str(root) in html

    def test_weekly_prompt_carries_data(self, tmp_path):
        root = bootstrap(tmp_path)
        data = collect_dashboard_data(root, None)
        prompt = _weekly_prompt(data)
        assert "周检助手" in prompt and "实测数据" in prompt


class TestWeeklyReview:
    def test_writes_report(self, tmp_path, monkeypatch):
        root = bootstrap(tmp_path)
        monkeypatch.setattr(
            "tools.llm_health.ensure_local_llm",
            lambda **kw: {
                "ready": True,
                "started": False,
                "message": "本地 LLM 已在线",
                "base": "http://x",
                "waited": 0,
            },
        )
        monkeypatch.setattr(engine, "smart_chat", lambda prompt, hub, difficulty=None: "**总评：健康**\n\n- 结论一")
        res = run_weekly_review(root, None)
        out = Path(res["path"])
        assert out.is_file()
        text = out.read_text(encoding="utf-8")
        assert "**总评：健康**" in text
        assert "qwen4" in text
