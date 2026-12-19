# @version V1.0 / 2026-12-19 / Hermes / 审查批4 红灯测试（P1-2 / P1-3 / P1-4）
"""审查批 4 红灯测试：先证红、再修（2026-12-19，报告附件 pasted_content_…3acc03）。

- P1-2 infer_evidence 恒真：`has_section or _EV_RESULT.search(line)` 第二析取项在
  行过滤后恒真 ⇒ 小节条件形同虚设，散文里一句「exit 0」也判 measured。
- P1-3 secret_sentry 三重 fail-open：yaml 不可用 / 配置损坏时静默 return []，
  比对通道死掉仍渲染「✓ 干净」⇒ 假绿。修后须显式返回降级标志。
- P1-4 巡检/门禁解释器：patrol 与 gate 用裸 sys.executable 拉起 hub-engine 自有
  脚本（2026-11-13 假红事故同类），须走 resolve_python() 钉到 .venv。
"""

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from common.frontmatter import infer_evidence  # noqa: E402

# ---------- P1-2：evidence 推断恒真 ----------


def test_result_shape_without_verify_section_is_none():
    """P1-2：结果形态只出现在散文（无验证类小节标题）⇒ none，而非 measured。"""
    body = "# 随手记\n\n跑一下就行，exit 0 表示成功。\n"
    assert infer_evidence({}, body) == "none"


def test_result_shape_inside_verify_section_is_measured():
    """防过修基线：验证类小节标题 + 结果形态 ⇒ 仍 measured（修前即绿）。"""
    body = "# 卡\n\n## 验证\n\n298/298 tests pass，exit 0。\n"
    assert infer_evidence({}, body) == "measured"


# ---------- P1-3：secret_sentry fail-open ----------


def test_known_keys_broken_yaml_reports_degraded(tmp_path):
    """P1-3：provider_keys.yaml 损坏 ⇒ 不再静默返回 []，须给出降级原因。

    修前 _load_known_keys 返回裸 list ⇒ 解包即 ValueError（红）。
    """
    from scripts.secret_sentry import _load_known_keys

    (tmp_path / "provider_keys.yaml").write_text("{{{ not: valid: yaml", encoding="utf-8")
    keys, reason = _load_known_keys(tmp_path)
    assert keys == []
    assert reason is not None, "配置损坏必须显式降级，不得静默当「无已知密钥」"


def test_known_keys_missing_file_not_degraded(tmp_path):
    """文件缺席是合法状态（并非所有中枢都有 provider_keys.yaml），reason 应为 None。"""
    from scripts.secret_sentry import _load_known_keys

    keys, reason = _load_known_keys(tmp_path)
    assert keys == []
    assert reason is None


def test_scan_returns_degraded_flag(tmp_path):
    """_scan 返回 (high, low, degraded) 三件套；坏配置 ⇒ degraded 非空。"""
    from scripts.secret_sentry import _scan

    (tmp_path / "provider_keys.yaml").write_text("{{{ broken", encoding="utf-8")
    (tmp_path / "exp").mkdir()
    (tmp_path / "exp" / "clean_card.md").write_text("# 干净卡\n\n这里没有凭证。\n", encoding="utf-8")
    high, low, degraded = _scan(tmp_path)
    assert high == [] and low == []
    assert degraded, "known-key 通道坏掉必须上浮，否则「干净」是假绿"


def test_scan_clean_root_not_degraded(tmp_path):
    """正常中枢（无 provider_keys.yaml、config.yaml 完好）⇒ degraded 为空。"""
    from scripts.secret_sentry import _scan

    (tmp_path / "system").mkdir()
    (tmp_path / "system" / "config.yaml").write_text("llm:\n  api_key: lm-studio\n", encoding="utf-8")
    (tmp_path / "exp").mkdir()
    (tmp_path / "exp" / "clean_card.md").write_text("# 干净卡\n", encoding="utf-8")
    _high, _low, degraded = _scan(tmp_path)
    assert degraded == []


def test_render_shows_degraded_banner(tmp_path):
    """降级时日报必须显式呈现（状态行 + 横幅），不得只渲染「✓ 干净」。"""
    from scripts.secret_sentry import _render

    body = _render(tmp_path, [], [], ["known-key 通道：provider_keys.yaml 解析失败"])
    assert "降级" in body
    assert "✓ 干净" not in body, "有降级在就不许宣称干净"


# ---------- P1-4：巡检/门禁解释器 ----------

_GATE_FILES = (
    ENGINE / "scripts" / "patrol" / "steps.py",
    ENGINE / "scripts" / "patrol" / "pipeline.py",
    ENGINE / "commands" / "gate.py",
)


def test_patrol_and_gate_launch_via_resolve_python():
    """P1-4 门禁：patrol/gate 不得用裸解释器拉起 hub-engine 自有脚本。

    2026-11-13 教训：巡检被 Hermes venv 拉起时该环境无 pytest/ruff ⇒ 假红。
    resolve_python() 钉到 hub-engine/.venv（找不到才回落当前解释器）。
    注：core.py 里 resolve_python 自身的 sys.executable 回落不算（不在扫描清单）。
    """
    # 只匹配 argv 启动形态「sys.executable,」（带逗号）——注释/文档里提及不算，防自指。
    hits = []
    for f in _GATE_FILES:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "sys.executable," in line:
                hits.append(f"{f.name}:{i}")
    assert not hits, f"仍有裸解释器拉起点：{hits}"
