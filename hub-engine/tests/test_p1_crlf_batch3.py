"""批 3 CRLF 根治的红灯测试（审查报告 2026-12-19 · P1-1 + 门禁）。

先证红再修（门禁类缺陷修复纪律 + checker-must-be-provably-red）：
- P1-1 行为红：save_card 必须 LF-only 落盘。Windows 上旧实现
  write_text 默认 newline=None → \\n 被翻译成 \\r\\n（663 个跟踪文件被污染的前车之鉴）。
- 门禁红（源码扫描，可被打红）：全仓不得再出现裸
  "write_text" + "(" + "write_card(...)" 形态；auto_fix_lint / auto_process_sleep
  调用链不得再出现裸 .write_text(（.md 写点必须显式 LF）。
"""

from __future__ import annotations

import re
from pathlib import Path

from common.frontmatter import Card, save_card

ENGINE = Path(__file__).resolve().parents[1]
# 模式串用拼接构造，避免本测试文件自身被扫描命中
_BARE_WRITE_CARD = re.compile("write_text" + r"\(\s*write_card\(")


def _mk_card() -> Card:
    return Card(
        type="exp",
        tags=["test", "crlf"],
        updated="2026-12-19",
        extra={"title": "CRLF 探针卡", "slug": "crlf-probe"},
        body="第一行\n第二行\n",
    )


def test_save_card_writes_lf_only(tmp_path):
    """P1-1 行为红：save_card 落盘字节里不得有 \\r（LF 唯一口径）。"""
    p = tmp_path / "probe.md"
    save_card(_mk_card(), p)
    raw = p.read_bytes()
    assert b"\r" not in raw, "save_card 落盘 CRLF：.md 写点必须 newline='\\n'"


def test_lf_helpers_exist_and_write_lf(tmp_path):
    """helper 双件：frontmatter.write_text_lf + frontmatter.write_card_atomic。"""
    from common.frontmatter import write_card_atomic, write_text_lf

    p1 = tmp_path / "a.md"
    write_text_lf(p1, "x\ny\n")
    assert b"\r" not in p1.read_bytes()

    p2 = tmp_path / "b.md"
    write_card_atomic(_mk_card(), p2)
    assert b"\r" not in p2.read_bytes()
    assert "CRLF 探针卡" in p2.read_text(encoding="utf-8")


def test_no_bare_write_text_write_card_in_source():
    """门禁：全仓 .py 不得再有「write_text 直接包 write_card」裸形态（含 tests 夹具）。"""
    hits = []
    for py in ENGINE.rglob("*.py"):
        if "__pycache__" in py.parts or ".venv" in py.parts:
            continue
        text = py.read_text(encoding="utf-8", errors="replace")
        if _BARE_WRITE_CARD.search(text):
            hits.append(str(py.relative_to(ENGINE)).replace("\\", "/"))
    assert not hits, f"仍有裸 write_text 包 write_card 写点: {hits}"


def test_call_chain_files_have_no_bare_write_text():
    """门禁：save_card 调用链两文件不得再有裸 .write_text(（P1-1 修正③）。"""
    for name in ("scripts/auto_fix_lint.py", "scripts/auto_process_sleep.py"):
        text = (ENGINE / name).read_text(encoding="utf-8")
        assert ".write_text(" not in text, f"{name} 仍有裸 write_text 写点"
