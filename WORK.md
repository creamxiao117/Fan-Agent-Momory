# WORK.md（当前状态 · 唯一来源）

更新于：**2026-12-25** · 架构重构主体已落地：判据 **C1–C7 通过，C8 已重定义**；**D 盘迁移、Trae/deepseek 退役、AGY 上下文治理与 AutoDeBug 全线验绿已完成**

> 明细 `docs/superpowers/retro/work-history.md`｜重构计划 `docs/compose/plans/2026-10-02-hub-architecture-refactor.md`｜逐轮 `RUNLOG.md`

## 当前状态（2026-12-25 实测）

- 根目录迁至 **`D:\AIwork\20260817-Fan-Agent-Momory`**（`.venv` Python 3.11.15）；卡片 **917**；`vector.db` **897 docs / stale=0**；`recall@5=93%`（`recall@1=74%`，蓝图占位 **0.0%**）
- 巡检 **10 步**；**pytest 1109 passed**（AutoDeBug `full PASS`，0 失败 / 0 跳过）；`inventory` **114 条**零漂移
- **门禁 9→3 且 scope-gated**（`common/gate_scope.py`，按 staged 触发）；**grade 覆盖 100%**（L1 由 `grade=iron` 派生）
- 平台元数据**单源**（`hub.config.yaml`）：**6 平台全绿**（`agy/code/hermes/mavis/pi/workbuddy`；**Trae CN 与 `deepseek` 已退役**），`capability_reconcile` **0 fail / 0 warn**
- **pi 1.11.0**（MCP 7 工具已通）；**agy** 上下文治理上线（50%/65% · 6 轮 Handoff）；Hermes 3 个 cron 脚本钉死 D 盘 `.venv`
- 定时链：07:30 巡检 / 00:35 夜间合并 / 06:00 密钥哨兵 / 09:00 清理 + `AgentHub-CleanupMigratedBak`（2026-12-26 09:00 自动清理旧备份）

## 活跃待办（按优先级）

| # | 任务 | 判据 / 做法 |
| -- | --- | -- |
| **B1–B2** | ✅ 端点漂移修复（2026-12-16）：`status.collect_llm_status()`/`llm_health` 改配置驱动（`local_chat.url` → Strata :8080 + `autostart`）、删 `~/.lmstudio-manual-offline`；hermes `lm_studio`→`strata`（aliases/`memory_query_rewrite` 同步）；实测巡检 available=True；`state.db` 只读查 0 条 live 会话绑 lm_studio（未手改 DB） | 备份 `config.yaml.bak-20261216-strata` |
| **B3–B4** | ✅ agy 预案卡补 `grade: domain`（消 audit P0）+ `capability_scan --write`（漂移=Codex 升级改 node_repl 路径）→ `--check` PASS | — |
| **B5** | ✅ confirm/ingest 删除边界加固（2026-12-18）：`_protect_minus_own` 把「预改脏源文件」的删除交回提交域（confirm 的 src+pred / ingest 的 consumed 草稿）；先证红（旧代码 2 failed）后修，全量 **1050 passed** | 经验卡 `2026-12-18-sync-protect-exempts-own-deletions-ghost-tracking` · 中枢补全提交 `ca7ecc9` |
| **B6** | ✅ **PYTHONPATH 注入劫持根治**（2026-12-24）：`common/proc.py` 新增 `strip_foreign_pythonpath` / `sanitize_foreign_pythonpath`，并入 `utf8_env()`；已接入 `engine`/`mcp_server`/`patrol_runner`/`hub_mcp_launcher`/`auto_flywheel`/`flywheel`/`hub_orchestrator` 及 3 个 `.cmd`；投毒异源 `numpy.py` 端到端红绿实证通过 | 详 `RUNLOG.md` R40 |
| **B7** | ✅ 审查修复 P1×9+P2×5（2026-12-19，全量 1084 passed） | 延后：663 文件 `git add --renormalize`（CRLF 清理） |
| **B8** | ✅ P0 闭环 + agy 完整贡献者接入 + AutoDeBug 隔离验收（2026-12-24）：多平台预算（agy 读 `usage-monitor` 快照）/分级兜底/A3 失败隔离/双仓策略单源；`agy` 登记 `hub.config.yaml`+`platform_bridge`+`capabilities.*`（1000/1000）；`vector.db` 备份核验 `897/stale=0`；`.check-code.toml` 启用 `runtime_readonly_dirs` | 详 `RUNLOG.md` R39 |
| **B9** | ✅ D 盘迁移与生态全线验绿（2026-12-25）：主仓/中枢迁至 `D:\AIwork\20260817-Fan-Agent-Momory`，155+ 跨仓路径同步；退役 Trae CN 与 `deepseek`（6/6 平台全绿）；Pi 升至 1.11.0、Hermes 3 脚本钉死 `.venv`；AGY 50%/65% 上下文治理上线；AutoDeBug 四线 PASS（主仓 1109/1109、`SkillHub` 98/98） | 详 `RUNLOG.md` R41 |

> A1–A10 已核销行、2026-11-21 体检 6 缺陷、2026-11-13 指针化 → 迁出至 `docs/superpowers/retro/work-history.md`「WORK.md 迁出 · 2026-12-18」（l0 预算分项帽 5000，实测 5521 超标）

### T1 判据（重跑 + 口径修正）

> **①** 后窗口 ≥10 天且 `invalid/orphans/ghosts` 全 0（37/37 天）**②** 产出率 ≥40% 且重复率 ≤60%（66%/34%）**③** 任一维度非零或产出率 ≤11% ⇒ 未触及根因。口径 `docs/compose/metrics/2026-11-02-t1-rerun.md`（原「后窗口」硬编码 2 天 ⇒ 判据①结构上不可能满足；入区统计漏计 227 条 ⇒ 旧「未触及根因」是**指标 bug 误判**）。

## 架构重构判据现状（C1–C8）

C1 分型单源 `task_tier.py` · C2 平台登记单源 `hub.config.yaml` · C3 尺子双把 `INVENTORY.json`+`capabilities.json`（`--check` 可跑） · C4 门禁瘦身 3 道 scope-gated · C5 流水线 9 步+两件产物 · C6 等级轴 grade 100%·每型 iron ≤3·L1 由 `grade=iron` 派生 · C7 账本对账巡检 pass（差异 0）· C8 瘦身结果 `unused`=0·`duplicate`=0·在役证据覆盖 **93.9%**·模块**棘轮 114**（新增须等量退役，`inventory.py::c8_violations` 自动判定）

## 门禁

- **提交时**（两仓同钩子 `gate_runner.py`）：`code`→ruff×2 · `text`→编码+markdownlint · `l0`→预算+render_index --check；退出码 0/1/2/3
- **每日** 07:30 巡检 9 步 · 00:35 夜间合并 · 06:00 密钥哨兵 · 09:00 清理
- **手动** `recall_regression`（58 条金标准，退出码 2=未达 90%）· `inventory --check`
- 验收：`.venv\Scripts\python.exe -m pytest` → **1109 用例**（2026-12-25 实测全绿）；ruff 全绿；AutoDeBug `full PASS`（`runtime_readonly_dirs` 隔离验收）

## 禁止 / 注意

- **勿执行** `merge-methodology.py`/`deduplicate-experience.py`（有护栏）
- **解释器必须 `.venv\Scripts\python.exe`**（系统 python 缺 jieba → 检索测试静默跳过＝假绿）；中枢卡提交须 `git -C AgentMemoryHub`；跨仓改动两仓提交相邻
- **迁卡/改 slug 后必须 `engine.py build-vectors`**（向量库按**路径**索引，路径变则旧行失效，召回静默掉 7 个点）；**改 `hub.config.yaml` 后必须 `capability_scan --write`**；`INDEX*.md` 是渲染产物禁手改
- **提交门禁自改期间不得 `--no-verify`**；**状态源纪律**：WORK.md=唯一状态，每轮追加 RUNLOG.md（最新在前），**别新建笔记文件**
- 外层超时>内层（pytest 外 420s/内 180s）；归档卡须同步查引用它的夹具；GitHub push 走 **HTTP/1.1**
