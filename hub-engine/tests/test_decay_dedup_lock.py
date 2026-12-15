"""衰减/退役候选 + 去重自评 + stats 域锁（2026-12-15）。"""

from __future__ import annotations

from pathlib import Path

import sync as sync_mod
from scripts.bootstrap_hub import bootstrap
from sync import ingest


def _drafts_dir(root: Path, platform: str) -> Path:
    d = root / ".sync" / "drafts" / f"{platform}_draft"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _draft(root: Path, name: str, *, extra_fm: str = "", platform: str = "trae", ctype: str = "longterm") -> Path:
    p = _drafts_dir(root, platform) / name
    raw = (
        f"---\ntype: {ctype}\ntags:\n  - test\nupdated: 2026-12-15\nstatus: candidate\n"
        f"reuse_count: 0\n{extra_fm}---\n这是一条足够长的正文内容，用于避免薄卡判定。\n"
    )
    p.write_text(raw, encoding="utf-8")
    return p


class TestDedupSelfcheck:
    def _with_candidates(self, monkeypatch, cands, decision):
        monkeypatch.setattr(sync_mod, "dedup_candidates", lambda root, card: cands)
        monkeypatch.setattr(sync_mod, "dedup_decide", lambda *a, **k: decision)

    def test_multi_candidate_skip_goes_to_conflicts(self, tmp_path, monkeypatch):
        """候选 ≥2 张 ⇒ 小模型不得一次性丢弃（进冲突区交人工）。"""
        root = bootstrap(tmp_path)
        _draft(root, "dup.md")
        self._with_candidates(
            monkeypatch,
            [("a", 0.9), ("b", 0.85)],
            {"action": "skip", "confidence": 0.99, "reason": "重复", "target": "a"},
        )
        stat = ingest(root, "trae", chat_fn=lambda *a, **k: "unused")
        assert stat["duplicate_confirmed"] == 0
        assert (root / ".sync" / "conflicts" / "trae_dup.md").exists()

    def test_single_candidate_skip_still_discards(self, tmp_path, monkeypatch):
        """单候选 + 未自评 ⇒ 保留原口径（丢弃草稿）。"""
        root = bootstrap(tmp_path)
        _draft(root, "dup.md")
        self._with_candidates(
            monkeypatch,
            [("a", 0.9)],
            {"action": "skip", "confidence": 0.99, "reason": "重复", "target": "a"},
        )
        stat = ingest(root, "trae", chat_fn=lambda *a, **k: "unused")
        assert stat["duplicate_confirmed"] == 1

    def test_selfcheck_new_overrides_weak_review(self, tmp_path, monkeypatch):
        """草稿自评 dedupe_verdict: new ⇒ 低风险卡直接入区（不与 1.5B 裁判死磕）。"""
        root = bootstrap(tmp_path)
        _draft(root, "newbie.md", extra_fm="dedupe_verdict: new\ndedupe_note: 与候选主题不同\n")
        self._with_candidates(
            monkeypatch,
            [("a", 0.75)],
            {"action": "review", "confidence": 0.3, "reason": "小模型不确定", "target": None},
        )
        stat = ingest(root, "trae", chat_fn=lambda *a, **k: "unused")
        assert stat["promoted"] == 1
        assert (root / "longterm" / "newbie.md").exists()

    def test_selfcheck_duplicate_never_auto_discards(self, tmp_path, monkeypatch):
        """草稿自评 duplicate ⇒ 也不自动丢弃，进冲突区（避免误删）。"""
        root = bootstrap(tmp_path)
        _draft(root, "dup2.md", extra_fm="dedupe_verdict: duplicate\n")
        self._with_candidates(
            monkeypatch,
            [("a", 0.95)],
            {"action": "skip", "confidence": 0.99, "reason": "重复", "target": "a"},
        )
        stat = ingest(root, "trae", chat_fn=lambda *a, **k: "unused")
        assert stat["duplicate_confirmed"] == 0
        assert (root / ".sync" / "conflicts" / "trae_dup2.md").exists()


class TestStatsLockDomain:
    def test_stats_lock_is_separate_from_writer_lock(self, tmp_path):
        from sync import _WriteLock

        root = tmp_path / "hub"
        (root / ".sync" / "locks").mkdir(parents=True)
        assert _WriteLock(root).lock.name == "writer.lock"
        assert _WriteLock(root, domain="stats").lock.name == "stats.lock"

    def test_record_reuse_works_while_writer_lock_held(self, tmp_path):
        """writer.lock 被占用时，记账（stats 域）仍能写进账本。"""
        from sync import _WriteLock
        from tools.mcp_handlers import _load_reuse_counts, record_reuse

        root = tmp_path / "hub"
        (root / "rules").mkdir(parents=True)
        (root / "rules" / "c.md").write_text(
            "---\ntype: rule\ntags: [t]\nupdated: 2026-12-15\nstatus: active\nreuse_count: 0\n---\n正文\n",
            encoding="utf-8",
        )
        with _WriteLock(root):
            res = record_reuse(root, ["rules/c.md"])
        assert res["counted"] == 1
        assert _load_reuse_counts(root).get("rules/c.md") == 1


class TestArchiveCandidates:
    def test_candidate_rules(self, tmp_path):
        from scripts.stale_detect import detect_archive_candidates

        root = tmp_path / "hub"
        (root / "experience").mkdir(parents=True)
        old = "---\ntype: exp\ntags: [t]\nupdated: 2025-01-01\nstatus: active\nreuse_count: 0\n---\n旧卡正文。\n"
        (root / "experience" / "old-card.md").write_text(old, encoding="utf-8")
        # 被引用的老卡：不入候选（另一张卡正文里提到 linked-card）
        (root / "experience" / "linked-card.md").write_text(old, encoding="utf-8")
        (root / "experience" / "fresh.md").write_text(
            old.replace("2025-01-01", "2026-12-01").replace("旧卡正文。", "参见 linked-card 的做法。"),
            encoding="utf-8",
        )
        # 被复用过的老卡：不入候选
        (root / "experience" / "used.md").write_text(old.replace("reuse_count: 0", "reuse_count: 3"), encoding="utf-8")
        # 新卡：不入候选
        (root / "experience" / "recent.md").write_text(old.replace("2025-01-01", "2026-12-01"), encoding="utf-8")
        cands = detect_archive_candidates(root, days=180)
        names = {c["name"] for c in cands}
        assert "old-card" in names
        assert {"linked-card", "used", "recent"}.isdisjoint(names), names

    def test_archived_card_skipped(self, tmp_path):
        from scripts.stale_detect import detect_archive_candidates

        root = tmp_path / "hub"
        (root / "experience").mkdir(parents=True)
        (root / "experience" / "gone.md").write_text(
            "---\ntype: exp\ntags: [t]\nupdated: 2025-01-01\nstatus: archived\nreuse_count: 0\n---\n旧。\n",
            encoding="utf-8",
        )
        assert detect_archive_candidates(root, days=180) == []
