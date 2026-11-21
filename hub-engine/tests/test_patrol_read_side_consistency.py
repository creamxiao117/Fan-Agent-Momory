"""巡检第 10 步：读侧口径一致性门禁（防「写侧改了、读侧没跟上」复发）。

背景（2026-11-21 中枢体检）：
query.log **写侧** 2026-09-07 起按日切分，**读侧** 5 处仍硬编码旧单文件
⇒ 读到冻结 2 个多月的化石 ⇒ **静默返回空**（不报错）⇒ 指标恒 0 / 恒空，
而 9 步巡检**没有一步检查「读的是对的数据源」** ⇒ 缺陷潜伏 2 个多月。

本门禁的判据（**先证红**）：
**各读侧消费方实际可见的记录数，必须等于「按规范口径解析成功的记录数」**。

⚠️ 判据用「解析成功数」而非「文件行数」：
粘连坏行（两条 JSON 写在一行）**整行跳过**是**设计如此**（与姊妹脚本一致）
⇒ 若按行数比，坏行会被误判成「漏读」⇒ 门禁假红。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from scripts.patrol.steps import _step_read_side_consistency  # noqa: E402


def _write_daily(root: Path, day: str, records: list[dict]) -> Path:
    p = root / ".sync" / "state" / f"query.log-{day}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    return p


def _search(query: str, hit_count: int = 1) -> dict:
    return {
        "ts": "2026-11-21T10:00:00+08:00",
        "action": "search",
        "platform": "test",
        "ok": True,
        "query": query,
        "hit_count": hit_count,
    }


# ---------------------------------------------------------------------------
# 1) 正常场景：各消费方口径一致 ⇒ pass
# ---------------------------------------------------------------------------


def test_consistent_readers_pass(tmp_path):
    """各读侧可见记录数一致 ⇒ pass。"""
    root = tmp_path
    _write_daily(root, "2026-11-21", [_search("a"), _search("b"), _search("c")])

    r = _step_read_side_consistency(root)

    assert r.status == "pass", f"口径一致却判红：{r.output}"
    assert "3" in r.output


# ---------------------------------------------------------------------------
# 2) 核心场景：某消费方读不到按日切分日志 ⇒ **必须红**
#    （复现 2026-11-21 的真实缺陷：读侧只读旧单文件）
# ---------------------------------------------------------------------------


def test_reader_missing_daily_split_log_fails(tmp_path, monkeypatch):
    """某消费方只读旧单文件（看不到按日切分）⇒ 门禁必须红。"""
    root = tmp_path
    _write_daily(root, "2026-11-21", [_search("a"), _search("b"), _search("c")])
    # 只写 legacy 单文件（模拟「读侧停留在旧格式」）
    legacy = root / ".sync" / "state" / "query.log.jsonl"
    legacy.write_text(json.dumps(_search("old"), ensure_ascii=False) + "\n", encoding="utf-8")

    # 模拟缺陷：让 missing_query 退回只读 legacy 单文件
    import scripts.missing_query as mq

    monkeypatch.setattr(mq, "LOG", Path(".sync") / "state" / "query.log.jsonl")

    def _legacy_only(r):
        log = Path(r) / mq.LOG
        if not log.exists():
            return []
        out = []
        for line in log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out

    monkeypatch.setattr(mq, "load_records", _legacy_only)

    r = _step_read_side_consistency(root)

    assert r.status == "fail", f"读侧漏读却判绿（假绿）：{r.output}"
    assert r.exit_code != 0
    assert "missing_query" in r.output


# ---------------------------------------------------------------------------
# 3) 粘连坏行不得造成假红（判据用「解析成功数」而非「行数」）
# ---------------------------------------------------------------------------


def test_broken_line_does_not_cause_false_red(tmp_path):
    """粘连坏行整行跳过是设计如此 ⇒ 门禁不得因此报红。"""
    root = tmp_path
    p = root / ".sync" / "state" / "query.log-2026-11-21.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(_search("good1"), ensure_ascii=False)
        + "\n"
        + json.dumps(_search("a"), ensure_ascii=False)
        + json.dumps(_search("b"), ensure_ascii=False)  # 粘连：两条挤一行
        + "\n"
        + json.dumps(_search("good2"), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )

    r = _step_read_side_consistency(root)

    assert r.status == "pass", f"坏行导致假红（判据应按解析成功数）：{r.output}"


# ---------------------------------------------------------------------------
# 4) 空日志目录 ⇒ skip（环境缺失 ≠ 质量缺陷）
# ---------------------------------------------------------------------------


def test_no_logs_skips(tmp_path):
    """没有任何日志 ⇒ skip（无证据不等于不一致）。"""
    r = _step_read_side_consistency(tmp_path)
    assert r.status == "skip", f"无日志时不应判红：{r.output}"


# ---------------------------------------------------------------------------
# 5) 消费方清单必须是「活的」——新增消费方忘记改口径时能被捕获
# ---------------------------------------------------------------------------


def test_consumer_registry_is_not_empty():
    """消费方清单不得为空（否则门禁是空转假绿）。"""
    from scripts.patrol.steps import _READ_SIDE_CONSUMERS

    assert _READ_SIDE_CONSUMERS, "消费方清单为空 ⇒ 门禁空转"
    names = {name for name, _fn in _READ_SIDE_CONSUMERS}
    for expected in ("missing_query", "query_report", "real_query_regression", "metrics_daily"):
        assert expected in names, f"消费方清单缺少 {expected}"
