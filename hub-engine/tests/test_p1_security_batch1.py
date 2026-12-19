"""P1 安全三条的红灯测试（审查报告 2026-12-19 · 批 1）。

先证红再修（门禁类缺陷修复纪律）：
- P1-5 hub_safe_patch 无 root 遏制 → 越界路径必须被拒（path_escape）
- P1-6 hub_ingest_candidate slug 未消毒 → 非法 slug（路径穿越/非法字符）必须被拒（bad_slug）
- P1-7 hub_announce PolicyError 单参构造 → 必须抛带 code 的 PolicyError 而非 TypeError
"""

import pytest

from scripts.bootstrap_hub import bootstrap
from tools.mcp_handlers import hub_announce, hub_ingest_candidate, hub_safe_patch
from tools.mcp_policy import PolicyError


# ── P1-5：safe_patch 入口强制 root 遏制 ──────────────────────────────
def test_safe_patch_rejects_path_escape(tmp_path):
    """path 指向中枢外文件 ⇒ 必须拒绝，且不得改写外部文件。"""
    root = bootstrap(tmp_path / "hub")
    outside = tmp_path / "outside.md"
    outside.write_text("原始内容\n", encoding="utf-8")
    res = hub_safe_patch(
        root,
        path=str(outside),
        old_string="原始内容",
        new_string="被越界改写",
    )
    assert res["ok"] is False
    assert res.get("reason") == "path_escape"
    assert outside.read_text(encoding="utf-8") == "原始内容\n"


def test_safe_patch_rejects_relative_escape(tmp_path):
    """相对路径 ../ 越界 ⇒ 同样拒绝。"""
    root = bootstrap(tmp_path / "hub")
    (tmp_path / "sneaky.md").write_text("x\n", encoding="utf-8")
    res = hub_safe_patch(
        root,
        path="../sneaky.md",
        old_string="x",
        new_string="y",
    )
    assert res["ok"] is False
    assert res.get("reason") == "path_escape"
    assert (tmp_path / "sneaky.md").read_text(encoding="utf-8") == "x\n"


def test_safe_patch_in_bounds_still_works(tmp_path):
    """中枢内合法路径不受影响（防修复引入回归）。"""
    root = bootstrap(tmp_path / "hub")
    target = root / "rules" / "note.md"
    target.write_text("hello\n", encoding="utf-8")
    res = hub_safe_patch(root, path=str(target), old_string="hello", new_string="hello2")
    assert res["ok"] is True
    assert target.read_text(encoding="utf-8") == "hello2\n"


# ── P1-6：ingest slug 白名单消毒 ─────────────────────────────────────
def _ingest_root(tmp_path):
    root = bootstrap(tmp_path)
    (root / "hub.config.yaml").write_text("platforms:\n  trae: {memory_dir: x, target_file: y}\n", encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "bad_slug",
    [
        "../../evil",  # 路径穿越
        "..",  # 纯穿越
        "a/b",  # 含分隔符
        "A B",  # 非法字符
        "x" * 41,  # 超长（>40）
    ],
)
def test_ingest_candidate_rejects_bad_slug(tmp_path, bad_slug):
    root = _ingest_root(tmp_path)
    res = hub_ingest_candidate(root, platform="trae", title="T", body="b", slug=bad_slug)
    assert res["ok"] is False
    assert res.get("error") == "bad_slug"
    # 不得在 drafts 之外落任何文件
    assert not (tmp_path / "evil.md").exists()


def test_ingest_candidate_legal_slug_ok(tmp_path):
    """合法 slug（含中文标题自动生成的 ascii slug）不受影响。"""
    root = _ingest_root(tmp_path)
    res = hub_ingest_candidate(root, platform="trae", title="T", body="b", slug="my-card-01")
    assert res["ok"] is True
    assert res["slug"] == "my-card-01"


# ── P1-7：hub_announce PolicyError 两参 ─────────────────────────────
def test_announce_disallowed_platform_raises_policy_error(tmp_path):
    root = bootstrap(tmp_path)
    with pytest.raises(PolicyError) as ei:
        hub_announce(root, "not-a-platform", "ingest_done")
    assert ei.value.code == "platform_forbidden"
    assert "not-a-platform" in ei.value.message
