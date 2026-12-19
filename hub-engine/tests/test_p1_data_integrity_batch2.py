"""P1 数据完整性两条的红灯测试（审查报告 2026-12-19 · 批 2）。

先证红再修（门禁类缺陷修复纪律）：
- P1-8 _WriteLock TOCTOU：exists()→write_text 非原子，窗口内他人持锁会被静默覆盖（偷锁）。
  用「exists 返回 False 后、写入前他人抢先建锁」的确定性交错来证红；修后必须 RuntimeError。
- P1-9 dedup skip 直接 unlink 丢草稿：record_diff 只存 reason 文本不含 body，
  未 git 提交的草稿即永久丢失。修后草稿必须 move 到 .sync/drafts_rejected/ 留痕可溯。
"""

from __future__ import annotations

import json
import os
import time as _t
from pathlib import Path

import pytest

import sync as sync_mod
from scripts.bootstrap_hub import bootstrap
from sync import ingest
from tools.memory_diff import read_records

DEAD_PID = 999999  # 几乎不可能存活的 PID（tasklist 查无 → 非存活）


# ── P1-8：_WriteLock 原子创建（O_CREAT|O_EXCL）───────────────────────
def test_lock_not_stolen_when_appears_between_check_and_write(tmp_path, monkeypatch):
    """TOCTOU 交错确定性复现：锁文件落盘前一刻，他人抢先建了活锁。

    注入点选 os.open（修后实现的原子创建入口）：
    - 现实现（exists→write_text 非原子）：根本不调 os.open ⇒ 注入不触发 ⇒ 照常「偷锁」
      成功、不抛 RuntimeError ⇒ 本测试红。
    - 修后（os.open O_CREAT|O_EXCL）：注入先建他人活锁（PID 死但 mtime 新 ⇒ 非僵尸）
      ⇒ FileExistsError → 重试耗尽 → RuntimeError，且他人签名原样保留 ⇒ 绿。
    """
    root = bootstrap(tmp_path)
    lock = sync_mod._WriteLock(root)
    other_sig = f"{DEAD_PID}|other-holder|host|0|writer"
    real_open = os.open
    fired = False

    def fake_open(path, flags, mode=0o666, **kwargs):
        nonlocal fired
        if not fired and str(path) == str(lock.lock):
            fired = True
            # 模拟交错：本进程建锁文件前一刻，另一进程抢先落盘（活锁：mtime 新）
            lock.lock.parent.mkdir(parents=True, exist_ok=True)
            lock.lock.write_text(other_sig + "\n", encoding="utf-8")
        return real_open(path, flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", fake_open)
    monkeypatch.setattr(sync_mod._t, "sleep", lambda s: None)  # 退避睡眠免等

    with pytest.raises(RuntimeError):
        lock.__enter__()
    # 交错注入应已发生（现实现不调 os.open ⇒ fired=False ⇒ 上面 raises 先失败＝红）
    assert fired, "os.open 注入点未触发：现实现未走原子创建路径"
    # 他人锁签名必须原样保留（未被偷写）
    assert lock.lock.read_text(encoding="utf-8").strip() == other_sig.strip()


def test_lock_roundtrip_still_works(tmp_path):
    """常规获取/释放不受修复影响（防回归基线）。"""
    root = bootstrap(tmp_path)
    lock = sync_mod._WriteLock(root)
    with lock:
        assert lock.lock.exists()
        assert str(os.getpid()) in lock.lock.read_text(encoding="utf-8")
    assert not lock.lock.exists()


def test_zombie_lock_cleanup_still_works(tmp_path):
    """僵尸锁（死 PID + 超时 mtime）仍被自动清理（防回归基线）。"""
    root = bootstrap(tmp_path)
    lock = sync_mod._WriteLock(root)
    lock.lock.parent.mkdir(parents=True, exist_ok=True)
    lock.lock.write_text(f"{DEAD_PID}|dead|host|0|writer\n", encoding="utf-8")
    old = _t.time() - (sync_mod._WriteLock.LOCK_TIMEOUT + 60)
    os.utime(lock.lock, (old, old))
    with lock:
        assert str(os.getpid()) in lock.lock.read_text(encoding="utf-8")


# ── P1-9：dedup skip 不再直接 unlink，move 到 rejected 区 ────────────
def _draft(root: Path, name: str, *, platform: str = "trae") -> Path:
    d = root / ".sync" / "drafts" / f"{platform}_draft"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    raw = (
        "---\ntype: longterm\ntags:\n  - test\nupdated: 2026-12-19\nstatus: candidate\n"
        "reuse_count: 0\n---\n这是一条足够长的正文内容，用于避免薄卡判定。\n"
    )
    p.write_text(raw, encoding="utf-8")
    return p


def test_skip_discard_moves_to_rejected_area(tmp_path, monkeypatch):
    """单候选高置信 skip ⇒ 草稿移入 .sync/drafts_rejected/，diff 留痕含去向。"""
    root = bootstrap(tmp_path)
    p = _draft(root, "dup.md")
    monkeypatch.setattr(sync_mod, "dedup_candidates", lambda root_, card: [("a", 0.9)])
    monkeypatch.setattr(
        sync_mod,
        "dedup_decide",
        lambda *a, **k: {"action": "skip", "confidence": 0.99, "reason": "重复", "target": "a"},
    )
    stat = ingest(root, "trae", chat_fn=lambda *a, **k: "unused")
    assert stat["duplicate_confirmed"] == 1
    # 草稿不再原地消失：rejected 区必须留有完整正文
    rej = root / ".sync" / "drafts_rejected" / "trae_dup.md"
    assert rej.exists(), "skip 丢弃的草稿应 move 到 .sync/drafts_rejected/ 而非 unlink"
    assert "足够长的正文内容" in rej.read_text(encoding="utf-8")
    assert not p.exists()
    # memory_diff 记录可追溯到去向
    recs = [r for r in read_records(root) if r.get("name") == "dup.md" and r.get("op") == "delete"]
    assert recs, "应有 delete 记录"
    assert "drafts_rejected" in json.dumps(recs, ensure_ascii=False), "diff 记录应含 rejected 去向"
