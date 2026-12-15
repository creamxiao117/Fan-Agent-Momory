"""规则档位 rule_profile（2026-12-15）。

## 为什么有它

中枢规则体系（GR-1 Todo 必绑 / GR-2 复述对齐 / 启动门禁逐字报告 / 五型路由 / T1 自我复验）
是为**弱模型**（会幻觉、不按规则执行）写的补丁。强模型（GPT-6.3 Astra 等）不需要，
留着只是每轮固定 token + 行为摩擦 ⇒ 按平台 `rule_profile` 裁剪。

## 本文件钉死

1. 默认 `strict` ⇒ 行为逐字不变（向后兼容）。
2. `strong` 档：不内联 `global-rules` 全文，改内联「精简铁律」。
3. 卡级 `profiles:` 声明 ⇒ 只在这些档位推送（缺省 = 全档位）。
4. 非法档位 fail-closed（拒绝写入，不静默降级）。
5. 幂等：strong 档推两次 ⇒ 第二次 skipped。
"""

from __future__ import annotations

import yaml

from tools.platform_bridge import (
    STRONG_INLINE_BODY,
    STRONG_INLINE_TITLE,
    card_in_profile,
    covered_inline_slugs,
    inline_rule_slugs,
    profile_for,
    push,
)


def _cfg_set(root, name: str, key: str, value) -> None:
    cfg_path = root / "hub.config.yaml"
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    data.setdefault("platforms", {}).setdefault(name, {})[key] = value
    cfg_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _card(root, name: str, body: str, extra_fm: str = "") -> None:
    p = root / "rules" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"---\ntype: rule\ntags: [t]\nupdated: 2026-12-15\nstatus: active\nreuse_count: 0\n{extra_fm}---\n{body}\n",
        encoding="utf-8",
    )


def _setup(tmp_path):
    from tests.test_platform_bridge import _register_platform

    root = tmp_path / "hub"
    root.mkdir(parents=True, exist_ok=True)
    (root / "rules").mkdir(parents=True, exist_ok=True)
    (root / "hub.config.yaml").write_text(yaml.safe_dump({"platforms": {}}, allow_unicode=True), encoding="utf-8")
    mem = tmp_path / "plat"
    mem.mkdir()
    (mem / "MEMORY.md").write_text("## 已有\n旧内容\n", encoding="utf-8")
    _register_platform(root, "testplat", mem)
    _cfg_set(root, "testplat", "memory_push_mode", "pointer")
    return root, mem / "MEMORY.md"


class TestProfileConfig:
    def test_default_is_strict(self):
        cfg = type("C", (), {"platforms": {"p": {}}})()
        assert profile_for(cfg, "p") == "strict"

    def test_strong_declared(self):
        cfg = type("C", (), {"platforms": {"p": {"rule_profile": "strong"}}})()
        assert profile_for(cfg, "p") == "strong"

    def test_invalid_fail_closed(self):
        cfg = type("C", (), {"platforms": {"p": {"rule_profile": "bogus"}}})()
        try:
            profile_for(cfg, "p")
        except ValueError:
            return
        raise AssertionError("非法 rule_profile 应抛错（fail-closed）")

    def test_inline_slugs(self):
        assert "global-rules" in inline_rule_slugs("strict")
        assert "global-rules" in inline_rule_slugs("standard")
        assert inline_rule_slugs("strong") == set()
        # 已被“内联形式”覆盖（含 strong 的精简铁律）⇒ 任何档位都不进指针清单
        assert covered_inline_slugs("strong") == {"global-rules"}


class TestCardProfileFilter:
    def test_no_field_allows_all(self, tmp_path):
        _card(tmp_path, "plain", "正文")
        p = tmp_path / "rules" / "plain.md"

        class C:
            path = p

        assert card_in_profile(C(), "strong") is True

    def test_declared_profiles_filter(self, tmp_path):
        _card(tmp_path, "weak-only", "正文", extra_fm="profiles: [strict, standard]\n")
        p = tmp_path / "rules" / "weak-only.md"

        class C:
            path = p

        assert card_in_profile(C(), "strict") is True
        assert card_in_profile(C(), "strong") is False


class TestStrongProfilePush:
    def test_strong_inlines_short_rules_not_global(self, tmp_path):
        root, target = _setup(tmp_path)
        _card(root, "global-rules", "# 全局规则\n\n## GR-1\n\nUNIQUE_GLOBAL_BODY_MARKER")
        _card(root, "some-rule", "# 某规则\n\n> 一句话\n\n正文")
        _cfg_set(root, "testplat", "rule_profile", "strong")

        stat = push(root, "testplat", only_rules=True)
        assert stat["status"] == "ok", stat
        text = target.read_text(encoding="utf-8")
        assert "UNIQUE_GLOBAL_BODY_MARKER" not in text, "strong 档不该内联 global-rules 全文"
        assert "按需查中枢" in text, "strong 档应内联精简铁律"
        assert "some-rule" in text, "指针清单仍应列出规则卡"
        assert "global-rules" not in text, "global-rules 不应再出现在指针清单"

    def test_strict_profile_keeps_global_inline(self, tmp_path):
        root, target = _setup(tmp_path)
        _card(root, "global-rules", "# 全局规则\n\n## GR-1\n\nUNIQUE_GLOBAL_BODY_MARKER")

        stat = push(root, "testplat", only_rules=True)
        assert stat["status"] == "ok", stat
        text = target.read_text(encoding="utf-8")
        assert "UNIQUE_GLOBAL_BODY_MARKER" in text, "默认 strict 档行为必须逐字不变"

    def test_strong_skips_strict_only_card(self, tmp_path):
        root, target = _setup(tmp_path)
        _card(root, "weak-patch", "# 补丁\n\n> 弱模型专用\n\n正文", extra_fm="profiles: [strict, standard]\n")
        _card(root, "kept-rule", "# 保留\n\n> 通用\n\n正文")
        _cfg_set(root, "testplat", "rule_profile", "strong")

        push(root, "testplat", only_rules=True)
        text = target.read_text(encoding="utf-8")
        assert "weak-patch" not in text, "仅 strict/standard 的卡不该推到 strong 档"
        assert "kept-rule" in text

    def test_strong_push_idempotent(self, tmp_path):
        root, target = _setup(tmp_path)
        _card(root, "global-rules", "# 全局规则\n\n## GR-1\n\n正文")
        _cfg_set(root, "testplat", "rule_profile", "strong")

        s1 = push(root, "testplat", only_rules=True)
        s2 = push(root, "testplat", only_rules=True)
        assert s1["status"] == "ok" and s2["status"] == "ok"
        assert s2["replaced"] == 0 and s2["added"] == 0, f"strong 档推送不幂等：{s2}"
        assert STRONG_INLINE_TITLE in target.read_text(encoding="utf-8")

    def test_strong_inline_body_is_terse(self):
        """精简铁律必须显著短于 global-rules 全文（否则“精简”名不副实）。"""
        assert len(STRONG_INLINE_BODY) < 1200
