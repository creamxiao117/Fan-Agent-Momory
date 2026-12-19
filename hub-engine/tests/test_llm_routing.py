"""任务难度路由（llm_routing）+ 推理档（reasoning_effort）——2026-12-15。

## 为什么有它

本机本地栈换轨：LM Studio（已卸载）→ **Strata**（8080，qwen4-35b-a3b-balanced，支持请求级
`reasoning_effort`）；语义检索用小模型 **bge-small-zh-v1.5**（512 维，进程内 transformers）。
用户裁定：**小模型能胜任的活就它干；其余本地任务交 qwen4，按难度选推理档，简单任务用 low**。
"""

from __future__ import annotations

import engine


class TestRoutingEffort:
    def test_tier_lookup_and_fallback(self):
        cfg = {"llm_routing": {"simple": {"effort": "low"}, "hard": {"effort": "high"}, "default": {"effort": "low"}}}
        assert engine._routing_effort(cfg, "simple") == "low"
        assert engine._routing_effort(cfg, "hard") == "high"
        assert engine._routing_effort(cfg, "unknown") == "low"  # 兜到 default
        assert engine._routing_effort(cfg) == "low"
        assert engine._routing_effort({}, "simple") is None  # 未配置 ⇒ 不传（向后兼容）

    def test_post_chat_sends_reasoning_effort(self, monkeypatch):
        captured = {}

        class FakeResp:
            def raise_for_status(self):
                return None

            def json(self):
                return {"choices": [{"message": {"content": " ok "}}]}

        def fake_post(url, json=None, timeout=None):  # noqa: A002 - 与 requests 签名一致
            captured.update(json)
            return FakeResp()

        monkeypatch.setattr("requests.post", fake_post)
        out = engine._post_chat("http://x/v1/chat/completions", "m", "hi", 64, 10, effort="low")
        assert out == "ok"
        assert captured["reasoning_effort"] == "low"

    def test_post_chat_omits_effort_when_none(self, monkeypatch):
        captured = {}

        class FakeResp:
            def raise_for_status(self):
                return None

            def json(self):
                return {"choices": [{"message": {"content": "ok"}}]}

        def fake_post(url, json=None, timeout=None):  # noqa: A002
            captured.update(json)
            return FakeResp()

        monkeypatch.setattr("requests.post", fake_post)
        engine._post_chat("http://x/v1/chat/completions", "m", "hi", 64, 10)
        assert "reasoning_effort" not in captured


class TestSmartChatEffort:
    def test_dedup_prompt_gets_simple_tier_effort(self, monkeypatch):
        """去重类提示词 ⇒ simple 档 ⇒ effort=low（被传给 _local_chat）。"""
        seen = {}

        def fake_local_chat(prompt, root, model=None, effort=None):
            seen["effort"] = effort
            return "{}"

        monkeypatch.setattr(engine, "_local_chat", fake_local_chat)
        monkeypatch.setattr(
            engine,
            "load_engine_config",
            lambda *a, **k: {
                "local_chat": {"url": "http://127.0.0.1:1/v1/chat/completions", "model": "m"},
                "llm_routing": {"simple": {"effort": "low"}, "default": {"effort": "low"}},
            },
        )
        monkeypatch.setattr(engine.LLMHealthChecker, "is_available", lambda self: True)
        engine.smart_chat("你是记忆库去重决策器，请输出 JSON", "/tmp/nonexistent")
        assert seen["effort"] == "low"
