"""端点配置驱动（WORK.md B1，2026-12-16）：去 LM Studio/1234 硬编码。

- `commands/status.collect_llm_status()` 不再写死 1234，改读 `local_chat.url`（Strata :8080）
- `tools.llm_health.configured_local_llm_base()` 单源取值
- `ensure_llm_service()` 默认拉起命令走向量 `local_chat.autostart`（旧 vbs 仅遗留兜底）
"""

from __future__ import annotations

from tools import llm_health


class TestConfiguredBase:
    def test_reads_local_chat_url(self, monkeypatch):
        monkeypatch.setattr(
            llm_health,
            "_local_chat_cfg",
            lambda: {"url": "http://127.0.0.1:8080/v1/chat/completions"},
        )
        assert llm_health.configured_local_llm_base() == "http://127.0.0.1:8080"

    def test_falls_back_when_missing(self, monkeypatch):
        monkeypatch.setattr(llm_health, "_local_chat_cfg", lambda: {})
        assert llm_health.configured_local_llm_base() == "http://127.0.0.1:1234"


class TestAutostartCmdFromConfig:
    def test_enabled_with_command(self, monkeypatch):
        monkeypatch.setattr(
            llm_health,
            "_local_chat_cfg",
            lambda: {"autostart": {"enabled": True, "command": "py", "args": ["srv.py", "--port", "8080"]}},
        )
        assert llm_health._configured_autostart_cmd() == ["py", "srv.py", "--port", "8080"]

    def test_disabled_or_missing(self, monkeypatch):
        monkeypatch.setattr(llm_health, "_local_chat_cfg", lambda: {"autostart": {"enabled": False, "command": "py"}})
        assert llm_health._configured_autostart_cmd() is None
        monkeypatch.setattr(llm_health, "_local_chat_cfg", lambda: {})
        assert llm_health._configured_autostart_cmd() is None


class TestEnsureLlmServiceUsesConfigCmd:
    def test_default_cmd_comes_from_config(self, monkeypatch, tmp_path):
        spawned = {}

        class FakeProc:
            pass

        def fake_popen(cmd, **kw):
            spawned["cmd"] = cmd
            return FakeProc()

        monkeypatch.setattr("subprocess.Popen", fake_popen)
        monkeypatch.setattr(llm_health, "_configured_autostart_cmd", lambda: ["cfgpy", "srv.py"])
        monkeypatch.setattr(llm_health, "_manual_offline_flag", lambda: tmp_path / "no-flag")
        monkeypatch.setattr(llm_health.LLMHealthChecker, "is_available", lambda self: False)
        monkeypatch.setattr(llm_health, "reset_self_heal_state", lambda: None)
        llm_health.reset_self_heal_state()
        ok = llm_health.ensure_llm_service(base_url="http://x:1", interval=0.01, retries=1)
        assert ok is False
        assert spawned["cmd"] == ["cfgpy", "srv.py"]


class TestStatusCollectLlmStatus:
    def test_uses_configured_base_not_1234(self, monkeypatch):
        from commands import status as status_mod

        captured = {}

        class FakeChecker:
            def __init__(self, base):
                captured["base"] = base

            def reset_cooldown(self):
                return None

            def get_status(self):
                return type(
                    "S",
                    (),
                    {
                        "available": True,
                        "url": captured["base"],
                        "models": ["m"],
                        "response_time": 0.01,
                        "last_check": None,
                        "last_error": "",
                    },
                )()

        monkeypatch.setattr(llm_health, "configured_local_llm_base", lambda: "http://127.0.0.1:8080")
        monkeypatch.setattr(llm_health, "ensure_local_llm", lambda **kw: {"ready": True, "message": "ok"})
        monkeypatch.setattr(llm_health.LLMHealthChecker, "get_instance", lambda base: FakeChecker(base))
        out = status_mod.collect_llm_status()
        assert captured["base"] == "http://127.0.0.1:8080"
        assert out["available"] is True and out["url"] == "http://127.0.0.1:8080"
