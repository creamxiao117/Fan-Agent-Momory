"""平台记忆体检（2026-12-15）：残留检测 + 体量棘轮 + 档位查表 + 抽样复核。

这些是「优化路线 P0~P2」的回归网：
- P0-1 `find_platform_memory_residue`：旧全文块 / 已废止口径（STARTUP-GATE 等）
- P0-2 `check_platform_memory_ratchet`：平台记忆体量棘轮（只许降不许升）
- P1-1 `suggest_profile` / `profile_review`：模型→档位查表（不再逐平台拍脑袋）
- P2-2 `sample-review`：月度抽样复核（替代强制 T1 文献仪式）
"""

from __future__ import annotations

from pathlib import Path

import yaml

from tools.lint import check_platform_memory_ratchet, find_platform_memory_residue


def _hub_with_platform(tmp_path: Path, mem_text: str, ratchet: int | None = None) -> Path:
    root = tmp_path / "hub"
    (root / "rules").mkdir(parents=True, exist_ok=True)
    (root / "experience").mkdir(parents=True, exist_ok=True)
    mem = tmp_path / "plat"
    mem.mkdir()
    (mem / "MEMORY.md").write_text(mem_text, encoding="utf-8")
    cfg = {"platforms": {"demo": {"memory_dir": str(mem).replace("\\", "/"), "target_file": "MEMORY.md"}}}
    if ratchet is not None:
        cfg["platforms_global"] = {"memory_char_ratchet": {"demo": ratchet}}
    (root / "hub.config.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    # 一张真卡（slug = demo-rule）
    (root / "rules" / "demo-rule.md").write_text(
        "---\ntype: rule\ntags: [t]\nupdated: 2026-12-15\nstatus: active\nreuse_count: 0\n---\n正文\n",
        encoding="utf-8",
    )
    return root


class TestResidue:
    def test_stale_fulltext_detected(self, tmp_path):
        body = "旧全文正文。" * 100
        root = _hub_with_platform(tmp_path, f"## demo-rule\n\n{body}\n")
        issues = find_platform_memory_residue(root)
        kinds = [i["kind"] for i in issues]
        assert "stale_fulltext" in kinds, issues

    def test_pointer_line_is_not_flagged(self, tmp_path):
        text = (
            "> **demo-rule** —— 一句话摘要\n"
            "> 中枢路径：`AgentMemoryHub/rules/demo-rule.md`（用 hub_search 按需取全文）\n"
        )
        root = _hub_with_platform(tmp_path, text)
        assert find_platform_memory_residue(root) == []

    def test_deprecated_wording_detected(self, tmp_path):
        root = _hub_with_platform(tmp_path, "## 启动门禁 STARTUP-GATE\n- 输出门禁报告\n")
        issues = find_platform_memory_residue(root)
        assert any(i["kind"] == "deprecated_wording" for i in issues)

    def test_missing_memory_file_is_silent(self, tmp_path):
        root = _hub_with_platform(tmp_path, "x")
        (tmp_path / "plat" / "MEMORY.md").unlink()
        assert find_platform_memory_residue(root) == []


class TestRatchet:
    def test_excess_reported(self, tmp_path):
        root = _hub_with_platform(tmp_path, "x" * 500, ratchet=400)
        rows = check_platform_memory_ratchet(root)
        assert len(rows) == 1 and rows[0]["excess"] == 100

    def test_within_ratchet_ok(self, tmp_path):
        root = _hub_with_platform(tmp_path, "x" * 300, ratchet=400)
        assert check_platform_memory_ratchet(root) == []

    def test_no_ratchet_table_is_noop(self, tmp_path):
        root = _hub_with_platform(tmp_path, "x" * 999)
        assert check_platform_memory_ratchet(root) == []


class TestProfileTable:
    def _cfg(self):
        data = {
            "platforms_global": {
                "rule_profile_table": {
                    "strong": ["gpt-6*", "deepseek-v4*"],
                    "standard": ["minimax-m3*"],
                    "strict": ["*"],
                }
            },
            "platforms": {
                "code": {"model": "gpt-6.3-astra", "rule_profile": "strong"},
                "old": {"model": "deepseek-v3-flash", "rule_profile": "strict"},
                "nomodel": {"rule_profile": "strict"},
                "unknown": {"model": "weird-model", "rule_profile": "strict"},
            },
        }
        return type("C", (), {"data": data, "platforms": data["platforms"]})()

    def test_suggest(self):
        from tools.platform_bridge import suggest_profile

        cfg = self._cfg()
        assert suggest_profile(cfg, "code") == "strong"
        assert suggest_profile(cfg, "old") == "strict"
        assert suggest_profile(cfg, "nomodel") is None  # 未声明 model ⇒ 不猜
        assert suggest_profile(cfg, "unknown") == "strict"  # 兜底 *

    def test_review_rows_and_apply(self, tmp_path):
        from tools.platform_bridge import profile_review

        root = tmp_path / "hub"
        (root / "rules").mkdir(parents=True)
        (root / "hub.config.yaml").write_text(
            yaml.safe_dump(
                {
                    "platforms_global": {"rule_profile_table": {"strong": ["gpt-6*"], "strict": ["*"]}},
                    "platforms": {"code": {"model": "gpt-6.3-astra", "rule_profile": "strict"}},
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        rows = profile_review(root)
        assert rows == [{"platform": "code", "model": "gpt-6.3-astra", "current": "strict", "suggested": "strong"}]
        profile_review(root, apply=True)
        data = yaml.safe_load((root / "hub.config.yaml").read_text(encoding="utf-8"))
        assert data["platforms"]["code"]["rule_profile"] == "strong"


class TestSampleReview:
    def test_sampling_is_deterministic_and_records(self, tmp_path):
        import engine

        root = tmp_path / "hub"
        for i in range(40):
            (root / "experience").mkdir(parents=True, exist_ok=True)
            (root / "experience" / f"c{i}.md").write_text(
                f"---\ntype: exp\ntags: [t]\nupdated: 2026-12-15\nstatus: active\nreuse_count: 0\n---\n正文{i}\n",
                encoding="utf-8",
            )
        args = type("A", (), {"root": str(root), "pct": 50, "month": "2026-12", "json": True})()

        def run():
            import contextlib
            import io
            import json

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                engine._cmd_sample_review(args)
            return json.loads(buf.getvalue())

        a, b = run(), run()
        assert a["items"] == b["items"], "同月重跑抽样必须稳定"
        assert 0 < len(a["items"]) < 40

        slug = a["items"][0]["slug"]
        rec = type(
            "A",
            (),
            {
                "root": str(root),
                "pct": 50,
                "month": "2026-12",
                "json": True,
                "record_slug": slug,
                "verdict": "pass",
                "note": "ok",
            },
        )()
        engine._cmd_sample_review(rec)
        out = run()
        assert out["summary"]["reviewed"] == 1 and out["summary"]["pass_rate"] == 1.0
