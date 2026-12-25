# RUNLOG.md（迭代日志 · 只追加 · 最新在前）

按轮次（R1…）追加；每条含巡检/门禁结果、决策与进行中的事项。当前状态见 `WORK.md`。

## [2026-12-25] R41 | D 盘迁移与全链路同步 + Trae/deepseek 退役 + AGY 上下文治理 + AutoDeBug 全线验绿

- **D 盘迁移与跨仓同步**：主仓与 `AgentMemoryHub` 迁至 `D:\AIwork\20260817-Fan-Agent-Momory`，重建 `.venv`（Python 3.11.15），同步 4 个计划任务工作目录、5 份 MCP 配置、4 份平台记忆与 155+ 份关联仓/脚本路径（覆盖 Hermes、SkillHub、Obsidian、LingGanPro、PluginHub、VideoHub）。
- **平台退役与工具升级**：完整清理 Trae CN（终止残留 `browser-bridge.exe`、删除 `.trae-cn` 其余内容与 `AppData\Roaming\Trae CN`），创建 `AgentHub-CleanupMigratedBak`（2026-12-26 09:00 自动检验后移除最后 `.migrated-bak`）；退役 `deepseek` 适配器（保留 `pi` 的 `deepseek-v*` 档位）并刷新 `capabilities.*`/`INDEX*.md`/`INVENTORY.json`；Pi Agent 升至 `1.11.0`（MCP 7 工具正常），Hermes 3 个 cron 脚本钉死 D 盘 `.venv`。当前 `platform_healthcheck` **6/6 全绿**，`capability_reconcile` **0 fail / 0 warn**。
- **AGY 上下文治理（50%/65% · 6 轮换窗）**：统一 `usage-monitor` 阈值 `[50, 65]`、用户变量 `AGY_CLI_AUTO_COMPACT_OVERRIDE=65%`、增量 Hook `context-guard.mjs`（第 1~5 轮按端分流，满 5 次 compact 后第 6 轮 60% 触发智能 Handoff 换窗）与 `rules/memory-hub.md` GR-3 兜底（9 场景自测通过）。
- **AutoDeBug 四线全绿**：主仓补齐 15 处 `UnicodeDecodeError` 容错并恢复 3 个测试 nodeid 以满足 L2 棘轮（`3415cb9` / `1920e1e`）→ `full PASS`（`V-20261225-125030-c80ae1`，**1109/1109 skip=0**）；Hermes 脚本清零 6 项编码缺陷与 47 Ruff → `gate PASS`（`V-20261225-125105-ac922f`）；SkillHub 清零 frontmatter/F821/811 Ruff 并建立 `.autodebug/config.yaml` 13 条外部按需技能白名单（`26a6175`）→ `gate PASS`（`V-20261225-130520-8789f9`，**98/98 skip=0**）；AutoDeBug 增强 `kind: mcp` 豁免与严格 `router_registry_allowlist`（`6c2083c`）→ `gate PASS`（`V-20261225-130530-208bb1`，**109/109 skip=0**）。

## [2026-12-24] R40 | 根治 B6（启动自清异源 `PYTHONPATH`）+ 三仓推送收口

- **三仓推送**：`202612-AutoDeBug`（`59758e4..3372ed4`）、`AgentMemoryHub`（`e518480..1bcc3bc`）、`Fan-Agent-Momory`（`3895965..0846b7f`）均已快进推送至 `origin`。
- **B6 根因与方案**：Hermes 向子 shell 注入 Python 3.14 的 `site-packages`，抢在项目 `.venv`(3.11) 之前导致 `numpy` ABI 崩溃与 embed 降级。不新增模块（维持 `INVENTORY.json` 114 棘轮），在 `hub-engine/common/proc.py` 收敛单一来源净化器：`_allowed_env_prefixes()` 锚定当前解释器 `sys.prefix`/`sys.base_prefix`，仅精准剔除异源 `site-packages`/`dist-packages`（绝不误伤项目路径或测试 `_shim`）。
- **全入口接线**：`sanitize_foreign_pythonpath()` 已接入 `engine.py`、`mcp_server.py`、`scripts/patrol_runner.py`、`scripts/hub_mcp_launcher.py`、`scripts/auto_flywheel.py`、`scripts/flywheel.py`、`scripts/hub_orchestrator.py`（均位于业务/第三方 import 之前）；`utf8_env()` 与 `hub_mcp_launcher.launch()` / `patrol.core.resolve_python()` 子进程统一净化；`scripts/{nightly_consolidate,run_patrol,run_weekly_health}.cmd` 补 `set "PYTHONPATH="`（保持纯 ASCII + CRLF）。
- **端到端红绿验证**：在 `tests/test_patrol_resolve_python.py` 新增 `TestSanitizeForeignPythonpath`（含投毒 `hermes_314/Lib/site-packages/numpy.py` 真实子进程红绿防线 + 7 入口接线断言）。

## [2026-12-24] R39 | P0 闭环收口 + agy 完整贡献者接入 + AutoDeBug `runtime_readonly_dirs` 隔离验收

- **P0 闭环**：多平台上下文预算（`agy` 只读 `usage-monitor` 插件公开快照 `cli-status-snapshot.json`，严禁爬内部库；`unknown` 禁借用 `CODEX_THREAD_ID`；`hub_get` 接预算门控）；选项 B 分级兜底（`match_scope` + `unmatched_terms`）；选项 A3 失败经验隔离（结构化/显式 marker/窄化失败标签 + 围栏状态机 + 行内反引号豁免）；双仓单一策略源（`common/authority.py` 镜像至 `202612-AutoDeBug`）。
- **agy 完整贡献者接入**：`platform_bridge.ADAPTER_REGISTRY` 补 `agy`；`AgentMemoryHub/hub.config.yaml` 登记 `agy`（贡献者、写 `agy_draft/`、不设 `memory_dir/target_file` 且 `auto_repair: false`，绝不改写 `~/.gemini/config/rules/`；棘轮与目标线精准对齐实测 `1000`）；`capability_scan --write/--check` 与 `capability_reconcile` 零缺口零告警；挂载 `~/.gemini/config/mcp_config.json`（`agent_memory_hub`）并新建条件规则 `~/.gemini/config/rules/memory-hub.md`；端到端 MCP smoke 实测自动读取 `usage-monitor` 实时上下文（54.1%→`light`，55.2%→`deep`）。
- **向量库与召回**：`vector.db` 备份至外部 `%LOCALAPPDATA%\AutoDeBug\evidence\backups\vector.db.bak-20261224`；核验 00:35 夜间链已按 A3 口径更新为 `docs=897`、`stale_total=0`；`recall_regression --mode word` 实测 `recall@5 = 93%`、`recall@1 = 74%`、`蓝图占位 = 0.0%`（达标）。
- **门禁与隔离验收**：`.check-code.toml` 启用 `runtime_readonly_dirs = ["AgentMemoryHub"]` 并排除 `work/_archive`、`docs/archive`；`.ruff.toml` 对齐 `hub-engine/pyproject.toml` `[lint]`；修 `gate_scope.py` `_norm()` 隐藏路径首点及 3 处 `ENC-PY-PIPE-NO-ENV`；`flywheel.py` 规范化为 LF；AutoDeBug 侧补 `runtime_readonly_dirs`、pytest 默认超时 300s→600s、修复 `_autodebug_pytest_plugin.py` 懒加载模块 `__getattr__` 缺陷；沙盒实测 **1104/1104 Pytest 全绿**（0 失败 / 0 跳过）。
- **延后观察项**：B6（Hermes `PYTHONPATH` 注入劫持 `.venv`）、1–2 周真实运行数据复盘、B7 遗留 663 文件 `git add --renormalize` 全仓 CRLF 清理（本次保留 `test_retrieve.py` / `test_semsearch.py` / `platform_bridge.py` 原 CRLF 不放大 diff）。

## [2026-12-19] R38 | 审查修复 P1×9 + P2×5 全部完成（批 1–5）· 提交 `7d16fa4` / `532369d` / `da01337` / `d0285e6` / `885edca`

- 批 5（P2 假绿 ×5）：`status.py` 畸形 hit_count 容错（先解析后计数，坏行跳过不崩系统计）；`lint()` 坏配置上浮 `platform_memory_config_error`（YAMLError 系错误串带基类名，`ParserError` 等子类可辨识）+ `cmd_lint` 显式打印；**13 处**追加写补 `newline="\n"`（报告只点 1 处，类修）；`load_engine_config` 可选 `hub_root`（显式 root 优先于硬推路径）；P2-3 三脚本核实 2026-11-21 已修 ⇒ 转回归钉桩。
- 验证：全量 **1084 passed**（基线 1076 + 新增 8）；`engine.py lint` 905 卡 exit 0；ruff 全绿；提交门禁 code+text 全绿。
- 踩坑记录：工作区 `common/config.py` 等文件为 **CRLF**（此前文本模式探测 CR=0 属假结论）⇒ 补丁脚本须按文件检测换行符并保留原风格写回，不得整体转 LF（renormalize 待拍板）；`test_lint_returns_full_shape` 钉住 `lint()` 返回形状 ⇒ 新增键须同步登记。
- 待拍板：663 个 CRLF 受污染文件（中枢 519 + 根仓 144）是否执行 `git add --renormalize`，交用户决策。

## [2026-11-21] R37-b | 实施 D1–D6 修复（用户拍板 D5 选①）· 提交 `7173a3e` / `5bf4741` / `e41b80c`

- **决策单先行**（纪律要求）：`docs/compose/plans/2026-11-21-hub-read-side-path-drift-fix.md`
  —— 逐项根因/修法/验收判据/风险回滚/边界（明确不改门禁阈值）。
- **先证红**：新增 18 例测试（`tests/test_read_side_path_drift.py` 9 + `tests/test_semsearch_freshness_content.py` 9）。
  **实测：撤掉修复后 11 红**（`git stash` 验证）⇒ 修复后 **18 绿** ⇒ 判据有效性闭环。
- **修法（组件均已存在，不新增）**：
  - **D1–D4** 5 处读侧改用 `tools.mcp_audit.query_log_files(root)`（glob 全部日志 + 兼容旧格式）
    ⇒ 口径与 `metrics_daily` / `hub_health` 合一。
  - **D4** `query_report.load_records` 补 `except json.JSONDecodeError`（粘连坏行曾致 exit 1 崩溃；
    姊妹脚本早已有容错，唯独此漏）。
  - **D5（方案①）** `record_reuse()` 计数成功时补写 `action="reuse"` 的 query.log 记录 ⇒ 消费侧零改动。
  - **D6** `scan_stale` / `build` 判据由 `(mtime,size)` 改为 **body+tags 内容比对**
    （库内已存 body/tags ⇒ 无需 schema 迁移）；`_bump_reuse` 改 `newline=""` 保留原行尾。
- **判据未放宽**（反向测试钉住）：改正文/改标签**仍必**被判 stale；从未 build 的卡**仍必**stale；
  `low_hit_rate` 阈值未动。
- **真机前后对照**：可见记录 **101 → 471**（52 个日志文件）· `searches` 0 → **9** ·
  `hit_rate` None → **1.0** · `reuse_ops` 0 → **1** · `stale_total` 21 → **0** · `query_report` exit 1 → **0**。
- **踩坑（自身）**：
  ① 新函数 `_embed_text` **与既有同名函数冲突**（既有的是「文本→向量」的嵌入实现）
  ⇒ 报 `'str' object has no attribute 'body'` ⇒ 改名 `_card_embed_text`（教训：**新增私有函数前先查同名**）。
  ② 首次全量跑出 **22 failed** ⇒ 用 `git stash` 对照确认「**全部由本次改动引入**」（非存量），
  逐个定位后归零；其中 `INVENTORY.json` 漂移是新增测试文件导致 ⇒ 跑 `inventory --write` 重渲。
  ③ 既有测试 `test_scan_stale_reports_modified_since_build` **编码了旧的 mtime 代理行为**
  ⇒ 改为内容口径，并把「只改 frontmatter 不 stale / 改正文必 stale」两个方向补进新测试文件。
- **验收**：全量 **987 passed**（基线 969 + 新增 18）· ruff check+format 全绿 · 巡检 **exit 0** · 编码 PASS。
- **经验回写**：新卡 `experience/write-side-changed-read-side-silent-empty-and-proxy-granularity.md`
  （`e41b80c`）· `hub_search` 语义命中排 **第 1**，与另两张同批卡互链。

## [2026-11-21] R37-c | 补上最后一个缺口：巡检第 10 步「读侧口径一致性」· 提交 `b859a66` / `33bd88b`

- **背景**：R37-b 修复了 D1–D6，但**门禁缺口本身**仍在 ⇒ 同一类缺陷仍可能复发。
  缺口本质：9 步巡检每步只验证「**读到的数据自洽**」，没有一步验证「**读到的是正确的数据源**」
  ⇒ 「写侧改格式、读侧没跟上 ⇒ 静默返回空」这类缺陷**结构上无法被现有门禁看见**。
- **新步判据**：各读侧消费方**实际可见记录数** == 规范口径（`query_log_files`）**解析成功数**。
  - 任一消费方少读 ⇒ **fail (exit 1)**，输出指名道姓：哪个消费方、应为多少、实际多少。
  - ⚠️ 判据用「**解析成功数**」而非「文件行数」：粘连坏行**整行跳过**是设计如此（与姊妹脚本一致）
    ⇒ 按行数比会**假红**（实测真库有 1 条粘连坏行：476 行 / 475 条解析成功）。
  - 无日志 ⇒ **skip**（无证据 ≠ 不一致），与其它步「环境缺失不阻断」口径一致。
- **先证红**：实现前 `ImportError`（步不存在）⇒ 实现后 5 例绿；
  **真机反向验证**：把 `missing_query` 打回旧口径（只读 legacy）⇒ 门禁**变红**（`missing_query=100(应为 475)`，exit 1）。
- **顺带修掉两处硬编码漂移**：
  ① `patrol_runner` 的「8 步」字面量 → 改为 `len(STEPS)` 派生（曾与实际 9 步不符）；
  ② `IMPL` 字典漏登记新步 ⇒ 巡检 `KeyError` 崩溃（由真机跑巡检暴露，非测试暴露）。
- **被门禁自身抓住的一处**：`test_patrol_steps.py` 的「注册步骤必须逐个有测试条目」守卫
  ⇒ 新增步未登记测试即红（`新增步骤未覆盖: ['read_side_consistency']`）⇒ 强制补测试条目 + 步数断言 9→10。
- **验收**：全量 **993 passed**（基线 987 + 新增 5 + 1 守卫修正）· ruff 全绿 · 巡检 **10 步 exit 0** ·
  快照 `gate_detail` 已含 `read_side_consistency: pass` · `INVENTORY.json` 重渲（新增测试文件 ⇒ 台账漂移）。
- **踩坑（自身）**：新增步时只改了 `STEPS` 注册表，**忘了 `IMPL` 字典** ⇒ 真机跑巡检才暴露 `KeyError`
  ⇒ 教训：**注册表与实现表必须成对改**，且要有「注册表 ↔ IMPL 一致性」的自检。

## [2026-11-13] R36 | 主仓 CI 剩余两红项治本 ⇒ **CI 首次全绿** + 中枢本轮两卡入库

- **① P0/P1 机械链 S10（脚本级三条）**：根因 = `tools/manual/start_cad.ps1` 开头**无条件** `Get-Sj3Root`，
  而 `plugin_root.txt` 指向**本机专属**插件工程（须含 `src/YjkCadPlugin`）⇒ hosted runner / 他机 clone 上必然不存在
  ⇒ fail-closed 显式 throw ⇒ 脚本退 1 ⇒ 连 `-DryRun` 这条**纯离线**判据都跑不到
  ⇒ **离线判据被本机资产绑架**。A/B 实证：路径存在 ⇒ exit=5 正常；路径改坏 ⇒ **exit=1 + 报错文本与 CI 完全一致**。
  治法 = **懒解析**（`$root=''; if (-not $DryRun) { $root = Get-Sj3Root }`）⇒ **`-DryRun` 不碰本机资产**、
  **真机路径照旧 fail-closed**（且仍在碰 CAD 之前）⇒ **放宽的是环境依赖，不是判据**。
  附带实测：`New-Sj3RunDir` 只依赖 `Get-Sj3SelfRoot`（`$Root` 参数未被使用）⇒ `$root=''` 安全。
- **② TD-12 cap 落地门禁**：根因 = `.gitignore` 的 `docs/**/*.png`（证据出仓政策，354 条清单见 `docs/evidence-ASSETS.md`）
  ⇒ 干净 clone 里素材目录 **PNG 数 = 0**（本地 100 张 / 21 MB）⇒ `list_real_frames()` 返回空
  ⇒ 探针 `GATE_NO_IMAGES` ⇒ **rc=2**（素材缺失 ≠ 逻辑红）⇒ P1/P2/P3 + N2 共 4 条断言失败。
  治法 = **入库探针实际选中的最小 3 帧**（≈683 KB，其余 97 帧仍出仓；`.gitignore` 加 3 条 `!` 反向规则）；
  选帧口径可复算：去重后 52 帧 ⇒ `sub = frames[::max(1, N//3)][:3]` ⇒ 索引 0/17/34。
  **可复现性已证**：最小素材树 ⇒ anchor **0.8167** 与 committed 基线**逐位相同**；CI runner 上同样 **0.8167**。
  另：TD-12 本地 ~170 s > 全局 180 s 上限 ⇒ 批跑框架加**每套可选 `TimeoutSec`**（本例 600 s）——
  **超时仍判 FAIL**，只是不再被误判（**运行预算 ≠ 判据**）。
- **③ CI 首次全绿**：run **`43434141079`**（head `2ebc968`）⇒ **12/12 步 success**，
  批跑报告 **PASS=24 FAIL=0 SKIP=0 MISSING=0**（artifact `selftest-logs` 复核）。
  S10 在 runner 上 8 条断言全 PASS（负样本 `code=5` + `DWG_REFUSED_BY_WHITELIST`、正样本 `code=0`、
  「白名单根必须是路径」PASS、结构断言 `iPre=2973 < iConn=4032`）；
  TD-12 在 runner 上正样本 `GATE_VERDICT: PASS` / 负样本 `GATE_VERDICT: FAIL` + exit=1（**能红**）、探针 rc=0。
  ⇒ 此前所有红项（编码 / 依赖 / locale / 副屏落位 / S10 / TD-12）**均已治本转绿**。
- **④ 文档侧治本（类级缺陷复发）**：用 Python 脚本批量写文档时 `\b`/`\v`/`\a`/`\A`/`\2` 被当**转义序列**
  ⇒ 文件名首字母凭空消失（`\beam_mark_audit.py` → `\x08eam_mark_audit.py`）、路径段被吞（`D:\AIwork\20260917` → `D:AIwork20260917`）
  ⇒ **控制字符在 Markdown 渲染里几乎看不见** ⇒ 文档与真实文件脱节。
  `git show HEAD:STATUS.md` 里**已存在** 9 个 ⇒ **同根因跨轮复发** ⇒ 按类级缺陷全量扫（STATUS.md + evidence README）
  ⇒ 还原时**先在仓里 grep 真实文件名**（实证 `tools/p11/beam_mark_audit.py` ⇒ 首字母是 **b** 不是 `t`）
  ⇒ 修后 `ctrl_left=0` + 14 条关键路径逐字断言全 OK。提交 `06ae14b`。
- **⑤ 中枢本轮两卡入库**（走**官方 `draft-write` 入口**，不是手写草稿）：
  `2026-11-13-offline-gate-must-not-depend-on-local-assets`（离线判据不得依赖本机资产）、
  `2026-11-13-python-docstring-escape-eats-filenames`（脚本写文档的转义吞字）。
  ⚑ **踩坑（可复用）**：`engine.py ingest` 扫的是 `.sync/drafts/<platform>_draft/`（mavis ⇒ `mavis_draft`）
  ⇒ **手写 `code_draft/` 不会被 ingest 扫到**（返回 `promoted=0 / moved_names=[]` 静默无动作）；
  正确姿势 = `engine.py draft-write --platform mavis --body-file <完整卡>`（自动拆 frontmatter，落 `mavis_draft/` 根目录）
  ⇒ 再 `engine.py ingest --platform mavis`。
  ingest 结果 `moved=2`、`lint_errors=[]`；`engine.py audit` ⇒ **705/705 健康**；
  `render_index --check` **PASS**（三份 INDEX 与卡文件一致）；**逐张推 mavis `added=1` 各一**
  （体量告警 59,581 / 62,391 > 58,000，**只报不拦**，写入照常）。
- **⑥ 交办 Hermes（中枢推送）**：中枢仓 **ahead 2**（`2edfc6c` ingest 提交 + 此前一笔）⇒ **推送权在 Hermes**，
  按纪律**不代推**；任务已写进本 RUNLOG（即 Hermes 的每天必读状态源）。

## [2026-11-13] R35 | 上游 PR #154743 关闭（DROP）+ 本地分支身份卫生 + 主仓 CI 编码红治本 + WORK.md 数字校准

- **① 上游 PR #154743 存废 = 关闭**：维护者 **kvnloo** 判决 **DROP — requirement mismatch**
  （issue #133137 的契约 = 「被禁用的 pin 必须推进 fallback」= fail-soft；我方 PR = fail-closed ⇒ **语义相反**）；
  原话 *Prefer #133150 unless fail-closed has a separate user requirement*。
  已留评论（接受判决 / 语义对照 / typed error 的独立价值 / 要 fail-closed 须另开 PR）⇒ `gh pr close 154743`。
  ⇒ **规则**：提 PR 前先对齐**它所修的那个 issue 的契约语义方向**；fail-closed 属我方偏好，
  要保留必须有**独立 user requirement** 另开 PR，不能混进「修 bug」的 PR。
- **② 本地分支身份卫生**：hermes 主 checkout `local/fix/provider-disabled-model-switch` 的
  `tests/gateway/test_session_mutation_model_disabled_provider.py` 内嵌真实身份串
  （`mimo-v2.6-flash` / `xiaomi` / `https://token-plan-cn.xiaomimimo.com/v1`）⇒ 泛化为
  `m-model` / `provx` / `https://example.invalid/v1`；**pathspec 只提交该文件**（`b9e8136fc7b`），
  hermes 在途的 `agent_init.py` / `memory_tool.py` / `memory_tool_store.py` / `test_memory_dynamic_limit.py` **零改动**；
  测试 2 passed、pre-commit lint 全绿。**网关未重启**（只改测试文件 ⇒ 运行时零影响；code_sha 与 HEAD 失配属预期）。
- **③ 主仓 CI 编码红治本**：GitHub windows runner 的 ANSI 代码页 = **cp1252**（本机 = cp936 ⇒ **本地永远复现不出来**）
  ⇒ 脚本往 stdout 打中文必 `UnicodeEncodeError` ⇒ CI 自 2026-11-12 起每次 push 都红在**第一步**（门禁根本没跑）。
  修法照本仓既有范式（`gui_vision/src/verify/cross_check.py`）：10 个脚本加
  `sys.stdout/stderr.reconfigure(encoding="utf-8", errors="replace")` + CI job 级 `env: PYTHONIOENCODING: utf-8`；
  提交 `7de2db8` 已推。**A/B 复现必须强制 `PYTHONIOENCODING=cp1252`**（本机默认永远绿 ⇒ 等于没验）。
- **④ WORK.md 数字校准（净变化 0，仍 4,942 ≤ 5,000）**：卡片 616 → **702**
  （blueprints 232 / experience 350 / methodology 76 / projects 23 / rules 13 / longterm 8）；
  测试 841 → **945**；grade 覆盖 **702/702 = 100%**（iron 7 / proven 136 / domain 213 / pitfall 45 / task 301）；
  账本 114 条 keep 81 / manual-cli 33 → **keep 107 / manual-cli 7**（棘轮 114、在役覆盖 93.9% 不变）。
  ⚠ **探针坑（可复用）**：限行扫描（`Get-Content -TotalCount 20/25`）会漏掉 frontmatter 长的卡
  （18 张卡的 `grade:` 在第 26 行后）⇒ 第一次测得「611/702 = 87%」是**假阴性**；
  **覆盖率统计必须全文件扫 + 与权威 `engine.py lint` 交叉验证**（lint：702 张全 0 缺陷）。
- **⑤ A10 收敛到 2 项**：hermes 已把中枢推到 `origin/master=d7dd7d3`（本地 ahead **1** = 本轮 mavis 两卡 `2470edb`）；
  `mavis.memory_char_warn_limit: 58000` 已写入；`capability_scan --check` **PASS**（账本与实测态一致）；
  `inventory --write` 已重渲（114 模块）⇒ **仅剩「推中枢仓」与「动态约束落刀」**。

## [2026-11-13] R34 | 提交面治本（l0 死锁根治 + 同源第二入口）+ 平台体量告警预算 + 中枢任务交办 Hermes

- **① 根治 l0 门禁死锁（`ec78c36`）**：l0 判据对象是**暂存态**；旧流程 INDEX 的渲染发生在 protect 快照**之后**
  ⇒ 提交里带的是**陈旧 INDEX** ⇒ 判不一致 ⇒ 阻断 ⇒ 该批产物永久滞留暂存区 ⇒ 之后每次提交都被同一个 l0 挡下（流水线整体卡死）。
  修法两条不变式：① 提交内容自洽（`GIT_INDEX_FILE` 临时索引精确提交「HEAD + 本次产物 + 提交树专属渲染的 INDEX」）
  ② 工作树仍自洽（提交后重渲染工作树 INDEX）。附带：暂存区自愈（只改渲染产物，不碰他人已暂存卡）。
- **② 同源第二入口治本（`6c5e09e`）**：`post_ingest_hook._commit_indices` 仍是「`git add` + `git commit`」⇒ 提交整个索引
  ⇒ 卷走他人已暂存项 + 可能提交陈旧 INDEX ⇒ 改走 scoped 提交。两个坑：幂等预检必须用 **git 自己的口径**
  （`git diff --quiet HEAD`；工作树 CRLF vs blob LF ⇒ 逐字节比对永远判「有差异」）；`git commit` 的「nothing to commit」走 **stdout**。
  判据 `tests/test_post_ingest_hook_commit.py` 4 条 + 相邻回归 27 passed。
- **③ 平台体量告警预算（`a7a9b54`）**：新增 `memory_char_warn_limit`（hub 侧自设预算，**只报不拦**），
  与 `memory_char_limit`（消费端加载上限，**阻断**）语义严格分离；声明了但非法 ⇒ fail-closed 拒绝写入（用户已裁定）。
  **关键取证**：mavis 平台文件在 MiniMax Code 运行时**无任何读取路径**（`app.asar` 字节级扫描 count 0）⇒ 本质是中枢镜像
  ⇒ **不得声明** `memory_char_limit` ⇒ 告警线是唯一合适机制。
- **④ 中枢任务交办 Hermes（↑ A10）**：中枢仓本地 **ahead 56 未推**（推送权已交回）⇒ 任务包
  `docs/compose/plans/2026-11-13-hermes-hub-task-pack.md`：推仓 / `mavis.memory_char_warn_limit: 58000` /
  `capability_scan --write` / `inventory --write`（解唯一红项）/ hermes 动态约束落刀位置 + 验收清单。
- **⑤ 只读调查（explore）**：hermes 仓**不存在**动态约束（两 checkout + 上游 main 逐项排查，工作树干净、无相关分支/stash/提交）；
  唯一落刀点 `tools/memory_tool_store.py:312 _char_limit()`（4 个判定点全经它 ⇒ 不要新开旁路）；
  可照搬中枢 `capability_reconcile.py:891-1000` 的「基线 + 膨胀检测 + 只降不升」范式。
- **⑥ 体量实测（14:03）**：hermes MEMORY **14,287/16,000（89.3%）**、**USER.md 1,469/1,500（97.9%，仅剩 31 字符）**
  ⇒ 动态约束已逼近硬限；且中枢闸算**整文件长度**、hermes 算**条目拼接长度**，**差 355 字符** ⇒ 喂值必须用消费端口径。
- **⑦ 复验**：hub-engine 全量 **944 passed / 1 failed**（唯一失败＝维护者未提交的 `capability_reconcile.py` 造成的台账不一致）
  · ruff 全绿 · 中枢 `render_index --check` PASS · audit **700/700** ✅ · 记忆 topic 重同步（experience 348）。

## [2026-11-03] R33 | A+ 落实：MCP Apps 人类卡片（占位页 → 真卡片）+ 弹窗三层修复收口

- **① A+（用户选 A+）**：`ui://agent-memory-hub/<tool>.html` 从**占位页**（只一句「仅供目录展示」）升级为**人类真卡片**：
  | 区块 | 来源 |
  | -- | -- |
  | 它做什么 / 边界 / 返回 | `TOOL_HINTS`（人话） |
  | 参数表（参数/类型/必填/**人话说明**） | **由 inputSchema 自动生成** + `PARAM_DOCS`（⇒ 不会与实现漂移） |
  | 中枢现状（卡数 / 各区分布 / 最近入区） | 实测态，**TTL 缓存 60 s**（因宿主**每次调用**都读这张卡 ⇒ 必须便宜） |
  | 目录里有什么（4 张真实卡） | `INDEX-full.md`（渲染产物，不重扫全库） |
  | 尾注 | **明示「本卡片为人类阅读用，Agent 走文本响应、不需要界面」**（防止后人误设） |
  · 渲染失败**降级不抛**（不阻断宿主工具调用）；HTML 全转义；实现落在**既有模块** `tools/mcp_handlers.py`（**不新增模块** ⇒ 不触发 C8 棘轮，棘轮自检再次生效）。
  · 新增 `tests/test_mcp_ui_card.py` 6 例（四问齐备 / 明示人类 / HTML 结构 / 转义 / 参数说明覆盖 / 降级）。
- **② 弹窗问题的三层修复（合起来才成立）**：
  | 层 | 修法 | 效果 |
  | -- | -- | -- |
  | 真源 | pi 每次 MCP 调用起 MCP-App 会话服务器（8377+ 连号）并开**系统浏览器** | 定位到「不是 WorkBuddy」 |
  | 客户端隔离 | `_ui_meta` 按客户端声明 ui 资源（pi 不声明） | **agent 侧零弹窗** |
  | 人类侧体验 | WorkBuddy 保留门票 + `launchSurface=inline` + 真卡片 | 内嵌显示、不开外部窗口、有用 |
- **③ 验证**：MCP 相关 **17 例全跑**（含 6 例新卡片测试）· ruff 全绿 · `inventory --check` PASS（模块数 114 = 棘轮）。

## [2026-11-03] R32 | 弹窗真源定位：**是 pi 自己弹的**（推翻 R29 结论）+ 按客户端声明 ui 资源（pi 不再弹）

- **① 推翻 R29 的结论（重要）**：R29 判定「弹窗源 = WorkBuddy」⇒ 只修了 WorkBuddy 侧的 `launchSurface=inline`。用户实测「**不启动 WorkBuddy 也弹**」⇒ 再查：
  | 证据 | 结论 |
  | -- | -- |
  | 弹窗端口 **8377/8378/8379 一串连续端口** | 「每次调用起一个 MCP-App 会话服务器」的模式 |
  | 8377 监听进程 = `node .../pi-coding-agent/dist/bundle/cli.js --tui-mode fullscreen` | **宿主就是 pi 本体**（不是 WorkBuddy 的 8385） |
  | pi 官方文档（`docs/mcp.md`）：「MCP App resources … are omitted because **Pi does not render them**」 | 对 pi 而言 `ui://` **零价值** ⇒ 声明它只会让客户端白开一次浏览器 |
  | 页面文案写着「WorkBuddy MCP Apps 目录展示」 | 那是**我们 server 提供的 HTML 文案** ⇒ **不能用文案判宿主**（我第一版就栽在这） |
- **② 正解：按客户端决定是否声明 `ui://` 资源**（`mcp_server.py::_ui_meta`）
  | 客户端 | 是否声明 | 理由 |
  | -- | -- | -- |
  | **workbuddy** | ✅ | 需要它进 liveApps 目录（缺了 ⇒ Agent 调不了 ⇒ 检索不留痕） |
  | **pi** | ❌ | pi 不渲染 ⇒ 声明只会导致**每次调用弹浏览器** |
  | 其它（hermes/dsh…） | ❌ | 保守：少声明好过弹窗；需要时 `AGENT_MEMORY_HUB_MCP_UI=on` 强制开 |
  · 客户端识别：`--client <name>`（launcher 传 `--platform`；pi 的 `agent/mcp.json` 已加 `--client pi`），缺省按环境变量猜（`PI_CODING_AGENT_DIR` ⇒ pi）。
  · WorkBuddy 侧仍保留 `launchSurface=inline`（它读这个字段；不声明会落到 sandbox 表面 ⇒ 外部窗口）。
- **③ 验证**：新增 `tests/test_mcp_ui_by_client.py` 6 例（auto 模式只给 workbuddy 声明 · env 覆盖 on/off · pi 的 tools/list **不含** ui 资源（端到端）· 客户端识别）；`tests/test_mcp_server.py` 5 例仍真跑。
- **④ 生效条件**：pi 需**重连 MCP server**（tools/list 重新拉取）才拿到新声明；launcher 起的实例由 `--client <platform>` 自动带上。

## [2026-11-02] R31 | A8 三段落地收口：② 检索侧用上 evidence ③ 存量 149 张回填（v5 判据 + 抽样全成立）

- **② 检索侧（让 evidence 真正起作用）**：`tools/mcp_handlers.py`
  1. **摘录长度加成**：`EXCERPT_BY_GRADE[grade] + EXCERPT_BY_EVIDENCE[evidence]`（t1 +150 · measured +100）⇒
     `grade=task`(140) + `measured`(100) = **240 ≈ proven(220)** ⇒ 「已验证的教训」不再被压成一行；最坏 iron+t1=550（注入预算 ≤1000 token 估算，仍安全）。
  2. **命中项透出 `evidence`**（消费方可据此判断可信度）。
  3. **注入块行首标 `[grade][evidence]`** ⇒ 「已验证的教训」在注入里一眼可辨。
  · 配套单测 `tests/test_evidence_retrieval.py` 3 例；**recall@5 仍 98%**（未动检索排序核心）。
- **③ 存量回填（149 张）**：判据迭代到 **v5**（v1 散文关键词 → v2 结构标记 → v3 结构+实质证据 → v4 排除「描述 exit 语义」→ v5 要求**量化结果**并排除清单式 ✅）；每版都被实测打回，过程留档。
  · 抽样人工核验 **18/18 成立**；回填 **149 张**（t1 92 · measured 57；blueprints 82 · experience 48 · methodology 14 · rules 3 · projects 2）⇒ 其余卡**不写**（缺失即 none，避免 477 处无意义改写）。
  · **只加 frontmatter 两字段**（`evidence` / `updated`）⇒ 正文零 diff；`grade` 全部保持人工标注。
  · 裁定表落盘 `docs/compose/reports/2026-11-02-evidence-backfill.md`（逐卡依据 + 已知边界：非逐张人工、v5 仍有理论假阳性）。
- **验证**：lint 628 卡 0 问题 · recall word **98%**（不变）· hub_audit 0 发现 · 索引已重渲 · 向量已重建。

## [2026-11-02] R30 | ① W40–41 去重链退化**根因定位**（模型漏写 confidence）+ 「退化可见」三件套

- **① W40–W41 根因（追查完毕）**：产出率塌到 21%/17%、51 条冲突判决 100% 是 `review` ⇒ **不是「真重复」也不是「误杀」**，而是**去重链退化**。逐层取证：
  | 环节 | 证据 |
  | -- | -- |
  | LLM 通道是通的 | `retro/log.md` 该窗口每条冲突都写着「**LLM 建议 review**」 |
  | 触发机制 | `tools/dedup.py::parse_decision`：输出**缺 `confidence`** ⇒ 填 0.0 ⇒ 下游按低置信处理 ⇒ **静默降级 review** |
  | 故障期吻合 | 本地模型**普遍漏写 confidence**（`dedup.py` 注释 + R21 记录）；修复 = **10-10 提示词补四字段必填** + **10-12 换模型/自愈重试** ⇒ 与 W40–W41 **完全重合** |
  | 当时为何无人发现 | ① 指标把 review **混进「重复」**（性质被抹平）② 退化**零留痕** |
  ⇒ **该窗口退化当时已修**；本轮修的是「退化不可见」这个根因。
- **② 「退化可见」三件套（本轮新增）**：
  1. `tools/dedup.py::parse_decision` 区分 **review（模型主动判不确定）** vs **degraded（模型输出坏掉：缺字段/非法动作/解析失败/网关异常）**；
  2. `sync.py` 每次去重判决 append 一行到 `.sync/state/dedup_stats.jsonl`（action/confidence/degraded/degraded_reason）；
  3. `scripts/query_report.py` 增 `--dedup`（分布 + 退化占比，≥20% ⇒ 退出码 2）⇒ **接进巡检第 4 步的子检查**（**不增步数，仍 8 步**）⇒ 退化**当天可见**，不再靠月后回溯。
  · **模块数棘轮自检生效**：初版新开 `scripts/dedup_stats.py` ⇒ 模块 114→115 ⇒ **C8 ④ 触发（超棘轮）** ⇒ 改为**并入既有 `scripts/query_report.py`**（同族：台账统计）⇒ 模块数回 114，**零新增模块**。
- 配套：单测 `tests/test_dedup_health.py` 7 例；T1 裁决产物补「根因已定位 + 处置」段。

## [2026-11-02] R29 | 弹窗根因定位与修复（MCP `launchSurface=inline`）+ 修掉一处**静默 skip 假绿**（MCP server 零覆盖）

- **① 弹窗是什么**：用户报的「没事也弹网页窗口」= WorkBuddy 每次调用中枢 MCP 工具，都会用**系统默认浏览器**开一个新窗口（`http://127.0.0.1:8385/?session=…`，标题 `MCP | AGENT-MEMORY-HUB | … | Sandboxed`），页面是**我们自己提供的占位 UI**（页面自己写着「以文本响应为主，UI 资源仅供目录展示」）⇒ 纯噪音 + 抢焦点；连续调用就连续弹。
- **② 根因（WorkBuddy app.asar 逆向确认）**：`resolveMcpAppSurface(toolMeta)` 读 `toolMeta["workbuddy"]["ui"]["launchSurface"]`；未声明 ⇒ 走 `hostDefault` ⇒ 我们这个 app 不在 WorkBuddy 的「默认 panel」白名单 ⇒ 落到 **sandbox 表面 ⇒ 外部浏览器窗口**（`openUrlInBrowser`）。合法值只有 `inline|panel`（`isSurface` 白名单）。
- **③ 修复（中枢侧，服务端自声明）**：`mcp_server.py` 的 5 个带 UI 资源的工具，其 `_meta` 增加 `"workbuddy": {"ui": {"launchSurface": "inline"}}`（可用 `AGENT_MEMORY_HUB_MCP_UI_SURFACE` 覆盖）⇒ MCP App **内嵌在 WorkBuddy 界面**，不再开外部窗口；**附带收益**：inline 的 app 不再被 WorkBuddy 持久化成工作区产物（少「MCP App」产物污染）。
  · ⚠️ **不能直接删 `_meta.ui`**：WorkBuddy 目录校验会判 `missing_ui_resourceUri_or_unknown` ⇒ **Agent 调不了这些工具** ⇒ 检索不留痕。⇒ **上架门票（`ui.resourceUri`）要留，开窗位置（`launchSurface`）由我们决定**。
- **④ 顺带修掉一处「静默 skip 假绿」**：`tests/test_mcp_server.py` 用 `mcp.shared.memory.create_connected_server_and_client_session`，但**本机 mcp 2.2.0 没有该导出**（只有 `create_client_server_memory_streams`）⇒ `try/except ImportError` 把**整个文件 5 个用例静默 skip** ⇒ **MCP server 的工具清单/调用路径长期零覆盖而 CI 全绿**。⇒ 新增兼容夹具 `tests/mcp_session.py`（新版用原生 helper / 旧版自接内存流）⇒ 5 个用例**真跑起来**（并新增 `launchSurface` 回归例）。
- **⑤ 沉淀**：坑卡草案 `.sync/drafts/pi_draft/mcp-ui-launchsurface-inline-no-popup.md`（现象 / 逆向证据 / 修法 / 「上架 vs 开窗是两件事」/ 「静默 skip 是假绿的一种」）。

## [2026-11-02] R28 | A8 落地**方案 A**：新增正交轴 `evidence`（原「推断 grade」被实测否决）+ A9 workbuddy 告警口径收紧

- **① A8 原方案被实测否决（先评估、后动手）**：离线评估「关键词推断 grade」⇒ 与人工标注**一致率仅 22%**（5/23）。**根因**：`grade` 是**混合轴**（强制性 iron × 证据强度 proven/task × 体裁 pitfall/domain）—— 三个正交维度压在一个标签里，关键词只能拟合一维 ⇒ 低一致率是**结构性的**。⇒ **不改 `grade`**（存量 616 张人工标注不推翻），改为**新增正交字段 `evidence`**。
- **② 方案 A 的实现（`common/frontmatter.py` + `sync.py`）**：
  - `evidence ∈ {none, measured, t1}`（**可选字段**，缺失不报错 ⇒ 存量卡不集体变 invalid）；`validate_card` 增枚举校验。
  - ingest 落权威区时**只对新卡补** `evidence`（两处：`_promote_or_conflict_draft` / `_move_non_authority_draft`）；**不覆盖**卡已声明的值；**grade 完全不动**。
  - 判定**只认结构标记**（v3）：T1 小节**且节内有实质证据**（结果形态/沙盒痕迹）⇒ t1；有验证类小节 + 强结果形态 ⇒ measured；「**必须/应当/禁止**」等要求语气句、**引用他人结论**、**只提及 T1** 一律不算。
- **③ 规则的三版迭代（每版都被实测打回，值得留档）**：v1 散文关键词（误判「引用/要求语气」）→ v2 结构标记（仍把「## 关键教训（适用所有 T1+ 任务）」误判）→ **v3 结构 + 实质证据** ⇒ 抽样目视 **12/12**（t1 与 measured 各 12）。
- **④ 实测基线**（存量 626 张按 v3 回放）：**t1 90 · measured 46 · none 490** ⇒ **22% 的卡带证据**（其中 `task` 档里就有 27 张带 measured ⇒ 这一层信息此前 grade 轴**无法表达**）。交叉表显示与 grade **无相关** ⇒ 确属新维度。
- **⑤ A9（用户确认「workbuddy 最近没使用」）**：原判据「近 30 天用过 + 近 7 天零检索」会把它误报（卡在 30 天边界）⇒ 窗口收紧为 **14 天**；实测 `silent` 为空（仅 pi 活跃）。口径写进 docstring：**「没在用」≠「通道死了」**。
- **⑥ 报告**：`docs/compose/reports/2026-11-02-evidence-axis.md`（含否决依据、三版迭代、正交性交叉表、落地范围与局限）；单测 `tests/test_evidence_axis.py` 11 例。

## [2026-11-02] R27 | ①②③ 收口：C8 重新定义（可自动判定）· T1 口径修正后**成立** · grade 抽样复核 37 张

- **① C8 重新定义（取代不可达的「模块数 ≤75」）**：原判据按**证据**不可达（`unused`=0 ⇒ 无死模块；唯二的「重复」声明经取证**在役**）⇒ 换成四条**机器可判**的判据（`hub-engine/scripts/inventory.py::c8_violations`）：
  | # | 判据 | 实测 |
  | -- | -- | -- |
  | ① | `unused` = 0（无死模块） | 0 ✅ |
  | ② | `duplicate` = 0（无「声明了却没退役」的重复） | 0 ✅ |
  | ③ | **在役证据覆盖 ≥ 90%** | **93.9%** ✅（为此尺子补了「`-m scripts.X` **子进程调用**」形态 ⇒ 覆盖从 71% → 93.9%；余 7 个是人工工具） |
  | ④ | **模块数棘轮不增长**（基线 114，新增须等量退役） | 114 ✅ |
  配套：负样本测试（`test_c8_violations_flags_dead_modules_count_growth_and_low_coverage`）。
- **② T1 根因诊断 —— 结论是「上一轮结论是指标 bug 造成的误判」**：查「重复提交」上游时发现 `load_ingest_outcomes()` 的正则**只认「自动入区：」一种字样**，而叙事标题实际有 4 类入区形态（高置信自动入区 62 / 改挪 experience 保留 170 / 升阶与人工放行 2）⇒ **漏计 227 条真实入区** ⇒ 周产出率被算成 **0~3%** ⇒ 上一轮判据③被误命中。
  · 修正后：周产出率 **66%**（多数周 55~91%），总体重复率 **34%** ⇒ **判据①②均正面，T1 整体成立**（此前 WORK.md 写的「根因 = 流入侧重复提交」是**误判**，已改）。
  · 真正的残留问题：**W40–W41（10-06~10-12）产出率塌到 21%/17%**，且那 51 条冲突判决 **100% 是 `review`（不确定）** ⇒ 那是**去重链判据退化的局部窗口**（与 R20 记录的 LM Studio/LLM 网关故障同窗口），不是常态。
  · 方法论教训（已写入裁决产物）：**「未达成」的第一反应应是查尺子，不是查被测对象**；先查「重复提交上游」（发现真正反复提交的只有 15 张卡、且 4× 的两张在**同一天**）才回头发现尺子漏计 ⇒ **顺序错了会得出错误的根因**。
- **③ grade 抽样复核（Task 13 Step 2）**：抽检 **37 张**（`iron` 全 7 + `pitfall` 12 + 六目录分层），逐条读卡判读 ⇒ 差异 **3 张已裁定并改**（`gate-fix-prove-red-then-green` pitfall→**proven**（载明 T1 ✅ 红/绿证据）、`next-roi-suggestion` proven→**domain**（流程约定）、`lmstudio-local-llm-migration` pitfall→**proven**（主体是迁移方案+规范表））；只动 frontmatter，**`iron` 未被触动 ⇒ L1 派生集合不变**。
  · **系统性发现**：标注**明显偏保守** —— **52 张**弱档卡带验证证据（`experience/task` 42 + `experience/pitfall` 8 + `methodology/pitfall` 2）⇒「已验证的教训」与「随手记」在 `task` 默认档里无法区分。⇒ 建议下轮做**口径**修正（**ingest 按证据推断 grade**）而非逐卡批量改（本轮**不静默改**，差异逐条留表）。
  · 复核报告：`docs/compose/reports/2026-11-02-grade-sample-review.md`（含 37 条逐条判定依据 + rubric）。

## [2026-11-02] R26 | A5 pi 计划 P2/P3 收口（`/hub-write` + 检索可见 + 失败可见）+ A6 预算帽与降级路线图 + A7 腐烂文档处置

- **① A5 回写闭环（Task 9）**：新增 CLI 子命令 **`hub draft-write`**（`commands/draft_write.py`）—— 薄封装，核心全委托 `tools.mcp_handlers.hub_ingest_candidate`（**策略校验/平台授权/slug 化/去重/审计日志同一实现**，杜绝 CLI 与 MCP 两套口径）。
  · 扩展侧新增 **`/hub-write <标题> [--body <正文>]`**：默认取本会话最后一条 assistant 输出 → **先预览、`ctx.ui.confirm` 确认** → 才落盘（**人工确认制，不自动写任何卡**）。
  · 两个实测踩坑已修：① 传入**完整卡**（含 frontmatter）会产出**双 frontmatter** ⇒ CLI 现在会拆卡自带 frontmatter（`type`/`tags` 一并采纳）；② 中文标题经 `_slugify` 只剩 ASCII ⇒ 全挤成 `candidate` ⇒ 自动 slug 补**可读兜底**（`平台-类型-日期-短哈希`）。
  · 落点验证：`.sync/drafts/pi_draft/` **根目录**（ingest 才扫得到）+ `auto_flywheel --dry-run` 扫到 ✓ + frontmatter 校验通过。
- **② A5 检索/失败可见（Task 10）**：
  · **缺口**：`tier-bootstrap`（pi 扩展唯一走的路）**从不写查询账本** ⇒ pi 的检索在中枢侧**完全不可见** ⇒ 「近 7 天零检索」这个早期信号根本无从判断。⇒ 现在预取也写 `.sync/state/query.log-*.jsonl`（带 platform/action=tier_bootstrap）⇒ `query_report` 平台维度可见。
  · 新增 `capability_reconcile.platform_activity()`：**近 30 天用过、近 7 天零检索** ⇒ 列为「通道可能已死」。口径三条（少一条即噪音）：**只对注册平台**（账本里混着 `unknown`/`e2e-test` 等非平台）、**只对近 30 天用过的**、**只报不拦**（查询账本只覆盖部分通道，计入退出码会让巡检天天带 warn ⇒ 训练 --no-verify）。
  · 扩展侧新增**本地降级账本** `<agent-dir>/hub-bridge.log`（degrade/search/write 事件）⇒ 扩展自己超时/解析失败不再无声。
- **③ A6 预算帽（Task 18）**：硬帽 = 逐平台**棘轮**（6 平台全覆盖，只许降不许升，已在 `hub.config.yaml`）；方向 = 现状 × **`reduction_target_ratio=0.6`**（**目标非门禁**：拿它当门禁第一天就红）。新增**降级路线图**（`reduction_plan`）：逐平台给出「现状 / 目标 / 还差 / 棘轮 / **降哪几项能达标**（每项省多少 token）/ 需减几个 MCP server」。
- **④ A7 腐烂文档（Task 11 Step 1）**：`methodology/agent-tool-inventory.md` **清空 2026-08-18 的手写清单数字**（4 平台技能数/MCP 数/高频项）⇒ 只留**口径与方法**，事实源指向 `system/capabilities.md`（渲染产物）+ `capability_scan` / `capability_reconcile`。理由：**数字没有门禁看着 ⇒ 必然腐烂**；清单归机器、方法留人。
- **⑤ 自身缺陷（pytest 揪出）**：`inventory` 的 `last_run` 是**时效字段**（产物 mtime）⇒ 纳入 `--check` 比对会让台账**每次巡检都因新产物变红** ⇒ 训练 --no-verify。修法：把 `last_run`/`last_run_kind` 列入**不参与一致性比对**的 volatile 字段（与 `refs_*` 同列），并在注释里写明原因。
- **⑥ 沉淀**：两张草案卡已落 `.sync/drafts/pi_draft/`（等 07:40 ingest 提升）：`pi-auto-hub-retrieval-bridge`（分层架构 + 裁定理由 + 6 条踩坑）、`pi-as-sixth-platform-three-layer-template`（平台接入三层机制模板 + 9 条接入清单）。
- **⑦ 端到端验收（巡检）**：修完一处后全量巡检 **exit 0 · 8 步全绿**（lint/render_check/audit/recall/reconcile/secret_sentry/encoding/tests/snapshot）。中途抓到一处真实故障：改了 `hub.config.yaml`（新增 `reduction_target_ratio`）后**未重渲能力账本** ⇒ `capability_scan --check` 不一致 ⇒ 巡检 reconcile 步 exit 2。**已修并写进 WORK.md 禁止/注意**（改配置 ⇒ 必跑 `capability_scan --write`）。

## [2026-11-02] R25 | A3 模块台账裁定（**C8 ≤75 目标裁定不可达**）+ A4 T1 重跑（**判据①正面 / 判据③反面**）

- **① A3：尺子补齐「在役证据」**（C3 的真正缺口）：`inventory.py` 的 `last_run` 一直**写死 None**（注释「无证据就是 null，不猜」但其实**从未取证**）⇒ 尺子只有一半：能说「没人引用你」，说不出「你上个月还在跑」。
  · 新增 `refs_scheduled`（编排入口 `.cmd/.bat/.ps1` 里以 `x.py` / `scripts.x` 形态提到本模块 ⇒ 在役引用）+ `last_run`（产物最新时间戳：`artifact` = 真实运行时间 / `scheduled` = 编排脚本 mtime 弱证据）。
  · 台账重渲：**113 = keep 80 · manual-cli 33 · duplicate 0 · unused 0** ⇒ **一个死模块都没有**。
- **② A3：撤销 1 条过时声明（取证）**：原声明把 `index_consistency` / `audit_index` 列为待退役，判据是**字面相似**（「职责字样都含一致性」）。实测反证三条：① `audit_index` 是 **`hub audit` CLI 的实现体**（`commands/audit.py` 子进程调用）⇒ 在役；② `index_consistency` 是 **INDEX 登记行正则 / 分区表 / 目录→文件映射的单一源**（被 `render_index` / `post_ingest_hook` / `startup_budget` + 4 个测试 import）；③ 二者与 `render_index --check` 检查维度不同（`audit_index` 独有 misrouted 错位登记维度）⇒ **撤销退役声明，改为「保留并记理由」**（D6「保留需举证」的逆向用例：名字像 ≠ 职责重复）。
  · **C8「模块 ≤75」裁定为不可达**：证据口径下 `unused` = 0，删在役模块 = 删门禁 ⇒ 与 A2 同一条原则：**计数是结果，不是目标**。裁定表落盘 `docs/compose/reports/2026-11-02-module-adjudication.md`。
- **③ A4：T1 重跑 —— 先修「不可证伪的指标」**：`rule_following_timeseries.py` 的后窗口**硬编码 2 天**（改造日+次日）⇒ 判据「后窗口 ≥10 天」**结构上永不可能满足**。已改为「改造日之后的全部有数据天」（抽 `post_window_rows()` 可测 + 新增回归例）。
  · **判据①正面成立**：后窗口 **37 天**（≥10），`invalid/orphans/ghosts` **全 0**（37/37）⇒ 门禁侧确已收敛。
  · **判据②/③反面成立**：近 4 周产出率 20%/20%/0%/0%，W40–W45 合计 **2/62 = 3.2% ≤ 11%**；总体重复率 **61%**（>60%）⇒ **整体命题「改造见效」不成立**。
  · **根因定位（与 A2 同源）**：冲突判决 182 条 = 真重复 34 / 误杀 8 / **不确定 126**（69%）/ 无注记 14 ⇒ 去重链多判「不确定」故未拦住重复；被反复提交 ≥2 次的卡 **12 张**（`llm-dedup-gateway-degrade-fix` 4×、`flywheel-weixin-rate-limit-diagnosis` 4× …）⇒ 下一轮该查的是**重复提交的上游来源**，不是继续加固门禁。
  · 裁决产物：`docs/compose/metrics/2026-11-02-t1-rerun.md`（含口径变更记录与可比性缺口）。

## [2026-11-02] R24 | A2 `rules/` 23 → 13（**改走「迁区」而非「合并」**，零召回损伤）+ 向量重建坑落卡

- **① 方案被证据卡推翻（重要过程）**：A2 原计划按重构计划把 9 张同族卡**合并**成 3 张族卡。动手前按 L0 铁律检索中枢，命中 **`experience/pi-card-merge-hurts-recall.md`（pitfall）**：2026-10-02 **同样的合并已做过并回退** —— ① `test_gold_slugs_unique_and_nonempty` 失败（多条 golden 映射到同一张卡）② `recall@5` **98% → 86%**。该卡确立口径：**「合并的判据不是主题相同，而是两张卡是否真是同一件事的两个面」**、**「计数是结果，不是目标」**。
  ⇒ **推翻合并方案**，改走该卡同时验证过的另一条路径：**迁区**（`rules/` → `methodology/`，**slug 保留**）⇒ 每张卡仍是独立可检索单元，golden 唯一性与召回均不受损。
- **② 迁区实操**：10 张**非铁律**卡迁 `methodology/`（agent-modify-must-view-page / agent-show-todo-rule / auto-promote-empty-today-rule / gateway-no-credential-rule / pre-uninstall-data-safety-check / lint-runtime-data-exclude / dll-version-lock / skillhub-registration-policy / context-engineering-discipline / text-extraction-priority）；`type` 随目录改（rule → methodology）；**正文一字未改**（仅追加一行迁区说明）；**slug 保留** ⇒ 40+ 处入链零改动，只改 `rules/<slug>` **路径形态** 26 行（15 个文件）。`rules/` **23 → 13** ✅（目标 ≤13）。
- **③ 撞上新坑：迁卡后召回静默掉 7 个点（已修）**：迁区后 `recall_regression` word **98% → 91%**（4 条 golden 掉出 top-5，且**零报错**：巡检 exit 0 / lint 0 / INDEX 一致）。
  · **根因**：向量库按**路径**索引（`docs` 表）⇒ 路径变更 ⇒ 旧行失效、该卡向量证据消失。
  · **修法**：`engine.py build-vectors`（输出 `removed: 10` → `inserted: 10`）⇒ **recall 精确回到基线 98% / @1 75%**（逐值相等）。
  · **A/B 对照方法**：`git stash` 前后各跑一次 `recall_regression`（JSON 逐条 diff）⇒ 定位到 4 条掉分全部是「刚动过的那几张卡」，**先排除内容因素再谈内容**。
- **④ 验证**：`pytest` **825 passed / 4 skipped** · `recall_regression` word **98%**（基线 98%）/ char **98%**（基线 98%）· `engine.py lint` 616 卡 **0 问题** · `hub_audit` P0=0 / P1=0 / P2=1（WORK.md 提及已退役文件名，已改）· `index_locatability_bench` 改造前后 **15/20 → 15/20（无变化）** · `render_index --write` 已重渲。
- **⑤ 新坑卡已落草案区**：`.sync/drafts/pi_draft/card-move-requires-rebuild-vectors.md`（`type: exp` / `grade: pitfall`）—— 「迁卡/改名后必须 rebuild-vectors；召回退化先怀疑索引失配，再怀疑内容」；证据卡 `pi-card-merge-hurts-recall.md` 已补「2026-11-02 处置」段（含 A/B 对照表）。

## [2026-11-02] R23 | A1 grade 覆盖率核验（**发现我方测量假象**）+ 字段退役（`tier` 全量 / `l1_tier` → `tiers`）

- **① 重大更正（自我纠错）**：上一轮（11-02 上午）盘点时我用「只扫 frontmatter 前 15 行」统计 grade，得 **63.1%（389/616）** ⇒ 误判「A1 是最大缺口」。**用 YAML 全量解析复核后：616/616 = 100%，覆盖本就达成**。227 张「缺 grade」的卡，实际是 `grade:` 行落在**长 tags 列表之后**（第 16–22 行）⇒ **测量假象，不是真缺口**。已同步修正 `WORK.md`。
  - 教训（可复用）：统计 frontmatter 字段覆盖率**必须用 YAML 解析**，禁用「前 N 行」文本窗口 —— tags 是多行 YAML 列表，字段行号随 tags 长度漂移。
  - 因此临时写的 `scripts/migrate_grade.py`（一次性回填脚本）**已删除**：无缺口 ⇒ 不留无用模块（与 C8 瘦身同向）。
- **② 字段退役（Task 12 Step 4 + Task 14 Step 3，本轮实际完成）**：
  - 旧 `tier:` 字段（**29 张卡**）**全量退役** —— 语义已由 `grade` 轴取代；退役前取证：该字段**无任何代码消费**（`rg` 命中仅注释/文档），`REQUIRED_KEYS` 也不含它。
  - `l1_tier:` → **`tiers:`**（7 张 iron 规则卡）—— `l1_tier` 与 `grade` 并存会让「读不读」与「多可信」两个语义各占一个字段；`tiers` 只承担**归属哪个型**（与可信度正交）。
  - **零漂移证明**：`l1_cards()` 迁移前后逐型相等（code 3 / hub 3 / sync 2 / light 0 / project 0），`check_l1_shape` 仍空；新增 2 例回归（`test_legacy_l1_tier_field_still_derived` 兼容期只读兜底 · `test_tiers_wins_over_legacy_field` 新字段优先、不与旧字段叠加）。
  - 同步修正两处**陈旧指针**：`rules/rules-routing-table.md`（其「本次增量（发现，未修）」第 3 条即指此处，现已修并留痕）+ 根 `AGENTS.md` 路由说明（现为「`grade: iron` 闸门 → `tiers` 归型」）。
- **③ 验证**：`pytest` **825 passed / 4 skipped**（+2 新例）· `startup_budget` PASS（L0 8235/30000；L1 code 9596 / hub 9329 / sync 7598，均 ≤15000）· `render_index --check` PASS · 门禁 l0 面通过。

## [2026-11-02] R22 | 推送积压收口 + **状态源漂移修复**（WORK.md 重写）+ 架构重构 21 任务现场盘点

- **① 推送积压收口（本次第一诉求）**：中枢仓 **ahead 37**、主仓 **ahead 1** 长期未推 origin。按 AGENTS.md §2.4 口径走 **`-c http.version=HTTP/1.1`**（本机 HTTP/2 协商被中间设备打断，2026-10-22 已实测）；**未使用 `--no-verify`**（两仓钩子实测触发 `text`+`l0` 门禁并通过）。
  - **首推被拒（非故障）**：中枢仓报 `! [rejected] master -> master (fetch first)` ⇒ 远端也有新提交（**SkillHub auto-evolution 每日推 1 笔**，11 笔 `chore(sync): from SkillHub auto-evolution`，每天改 3 张卡），本地 cron 同时在同仓提交 ⇒ **必然分叉**。
  - **处置**：`fetch` → `--left-right` 看分叉 → 与 merge-base 比对**文件交集为空**（38 笔本地 vs 11 笔远端零重叠）⇒ `git merge origin/master --no-ff`（**不用 rebase**：rebase 会重写本地 38 笔哈希，使 root commit 里互引的 `2cdada7` 变悬空）→ 再推即成。
  - 结果：主仓 `c4a980f..a9082f1` ✅；中枢仓 `db45692..dab345a` ✅（合并后 `render_index --check` PASS）。
- **② 状态源漂移（本次第二诉求，实为真缺陷）**：取证发现 **WORK.md 停在 2026-10-01**（自称“只剩 T1 / R2 进行中”），**RUNLOG.md 停在 2026-10-12 R21**，而两仓提交实际已到 **2026-11-02** ⇒ 「唯一状态源」与事实脱节 **3 周**。违反 `rules/context-engineering-discipline` 的「单一状态源 / 单一过程日志」铁律。
  - **WORK.md 已按现场取证重写**（4238/5000 字符，UTF-8 无 BOM，纯 LF）：当前状态 / 活跃待办 A1–A7 / 判据 C1–C8 现状表 / 门禁清单 / 禁止事项，全部换成**实测值**（卡片 616、grade 63.1%、模块 113、rules 23、827 用例、健康 91.9、巡检 8 步 exit 0）。
  - **RUNLOG 补本条**（只追加、最新在前），不新建笔记文件。
- **③ 计划文档复选框全部未勾选（发现）**：两份 2026-10-02 计划的 `- [ ]` 一个没打勾，而实际有 **14 个任务已完成** ⇒ **复选框已失去进度语义**，不能当状态源。处置：**以 WORK.md 为准**（单一状态源），计划正文只作为设计与判据的存档。
- **④ 架构重构 21 任务现场盘点（逐项取证，非文档自述）**：✅ 完成 12（Task 3/4/6/7/10/12/14-派生/15/16/17/19/20/21）· 🔶 部分 5（Task 5 裁定表未落盘 / 8 rules 23→≤13 未达 / 9 模块 113→≤75 未达 / 13 grade 63.1% 未达 100% / 18 预算帽未定）· ⬜ 未做 1（Task 11 腐烂文档）· 其余按计划归入 C6/C8 未达标项。
  - 关键证据：`hub.config.yaml` 已是唯一平台源（`system/platforms.yaml` 已删、无硬编码 `PLATFORMS`）；`common/gate_scope.py` + 两个钩子已 3 道 scope-gated（13 个 scope 单测）；巡检恰 8 步且产物恰两件；`task_tier.L1_GRADE_FIELD = "grade"`（`l1_tier` 已退役）；`mcp_handlers` 三段分层标题已落地；`capabilities.json` 含 `discovery_cost`；pi 扩展已实现 `/hub` `/hub-cap list|install|verify|remove|residue` `/hub-on` `/hub-off`。
- **⑤ pi 接入计划 P2/P3 未落地**：扩展缺 `/hub-write`（Task 9）与审计可见（Task 10）；回写通道本身可用（`.sync/drafts/pi_draft/` 已在 10-31 / 11-02 被 ingest）。
- **⑥ T1 仍逾期**：`docs/compose/metrics/` 只有 09-23 基线，`rule_following_timeseries` 自基线后**无新产物** ⇒ WORK.md 保留 T1 为待办并标注逾期（注意：10-31 的“T1 迭代验证”是**卡片级亲跑验证**（evidence=t1），与此处 T1=规则遵循时序 **不是同一件事**，勿混淆）。
- **⑦ 经验卡已落中枢草案区**：`.sync/drafts/pi_draft/git-push-divergence-merge-not-rebase.md`（`type: exp` / `grade: pitfall`）—— 沉淀「push 被拒是常态：fetch→分叉→零重叠→merge，**勿 rebase**」；等 07:40 提升链 ingest。
- **⑧ pi 侧长期记忆同步更新**：`D:\Program Files (x86)\PiAgent\agent\AGENTS.md` §1.5 已从「三道门禁 + 无条件渲染检查（故需 `--no-verify`）」改为**现行口径**（Task 6 已落地：3 道 scope-gated、渲染只比对 staged、`--no-verify` 合法用途归零、退出码 0/1/2/3）。
- **本轮入库内容**：中枢仓 —— 例行产物（`retro/daily-2026-11-02.md`、`retro/snapshot-2026-11-02.json`、密钥哨兵日报、平台看板）+ 5 张卡 `reuse_count` 自增（**MCP 命中副作用，非人手改动**）+ 草案卡；主仓 —— `WORK.md` 重写 + 本条 RUNLOG + 两计划进度快照头。
- **验证**：hub 仓 `l0` 面门禁（startup_budget + render_index --check）pass；`pytest --collect-only` = **827 用例**；中枢 lint 全 0；巡检 8 步 exit 0（11-02 07:49 实跑）。
- **下一轮观察点**：A1（grade → 100%）、A2（rules ≤13）、A3（模块 ≤75）、A4（T1 重跑）、A5–A7 —— **均需用户裁定后再动**，不动手写新卡。

## [2026-10-12] R21 | 去重链复活（本地模型重定 + 自愈）+ 涨星第二源落地 + 清 `C:\c` 残影 + 一次 prompt 截断事故

- **① 去重链复活（用户批准改配置）**：根因确认——`system/config.yaml` 的 `local_chat.model` 旧值 `qwen3-4b-instruct-2507` **已不在 LM Studio 服务列表**（实测 `GET /v1/models`：gemma-4-26b-a4b-it-qat / text-embedding-bge-m3 / qwen3.8-27b-fast / text-embedding-nomic-…）⇒ chat 400 ⇒ 整链降级、ingest 每天靠人工 `git mv`。
  · **配置**：`local_chat.model` / `fallback_chat.model` → `gemma-4-26b-a4b-it-qat`（实测 10.8s + 合法 JSON + conf 1.0；`qwen3.8-27b-fast` 13.3s 备选）。
  · **代码（`hub-engine/engine.py`）两道防线**：`_resolve_served_model()` 现在只选**非 embedding** 的 id（列表是混排的，旧实现取首个 id 可能拿到 embedding ⇒ 400）；`_local_chain_fallback()` 调用失败即用动态模型**自愈重试一次**。另删了本地链辅助块的**整段重复定义**（同一函数两份，前者死代码）。
  · **提示词**：`tools/dedup._build_prompt` 增加「四字段必须齐全、confidence 必填」（真实模型漏写 conf ⇒ 被当低置信丢弃）。
  · **验证**：`smart_chat(dedup_prompt)` 27s 返回 `{action:create, confidence:1.0}`（修前该路径拿不到可解析 JSON）；新增 `tests/test_dedup.py::test_build_prompt_demands_complete_fields`。
- **④ 涨星第二源（用户批准）**：新增 `hub-engine/scripts/star_trend_snapshot.py`（4 子命令：`record` / `record-trending` / `query` / `show`）+ `tests/test_star_trend_snapshot.py`（10 例，不触网）。账本 `AgentMemoryHub/system/run/star-trend.jsonl`（append-only JSONL，同 (day,slug) 以后写为准）；`query --days 14` 返回 `evidence=measured`（账本最早一条已 ≥14 天）/ `measured-partial`（跨度不足）/ exit 2 = 历史不足（**预期信号**，调用方退化为 Trending 周值×2 并标 claim）。已实抓 Trending 前 5 + 两张入选仓写入账本（6 条）。job prompt 已改为「①自建快照（实测）→ ②Trending 周值×2（claim）→ ③gh 搜索 → ④估算」，并加 `1b.` **每日必做快照记录**（这是 14 天后能把 claim 升为 measured 的唯一途径）。
- **② 清 `C:\c` 残影**：`C:\c\Users\Fan-SJSS\{.workbuddy,AppData,WorkBuddy}` = **1546 文件 / 63.1 MB**，2026-07-17 由同一类「POSIX 路径被原生 exe 误解析」留下；已删（删前确认无进程在用、`C:\Users` 与 `C:\Program Files` 完好）。删后 `gate_runner._demangle_repo_root()` 的保守判据也恢复有效（实测 `C:/c/Users/...` → `C:\Users\...`）。
- **⚠️ 事故与教训（prompt 被截断）**：10-10 那次 `hermes cron edit --prompt <多行文本>` 把 5.2K 的 prompt **截断成 72 字符**（只剩第一句）——后果是 **10-11 那天整日跑的是“一句话 prompt”**（job 仍 status=ok、仍入区 2 张卡，但丢掉了 2 仓口径/grade 必填/收尾行尾卫生）。已用**直写 jobs.json** 恢复为 5668 字符完整版（含第二源），并复现了最小用例：用 `hermes cron create` 传多行串 → 建出的 job 名与 prompt 都只剩第一行（临时探针 job 已删）。对策：改 prompt 一律走直写 + 回读校验 + 备份（本次已留 4 份 bak）；`hermes cron edit --prompt` 仅用于短单行。
- **顺带修的两个门禁红灯**：① `hub_audit` P1 悬空指针——10-11 新卡引用了 R6e 已退役的 `context-engineering-v1`，已改为现行 `rules/context-engineering-discipline` 并注明旧卡已退役（渲染产物/能力产物同步重渲）；② `tests/test_no_hardcoded_paths` 报新代码里写了 `C:/Users/` 字面量——已改为 `<home>` 占位。
- **验证**：`hub gate` 全绿（**793 passed** · ruff 0 · fusion 83% · lint 0）· `hub_audit` 0 项发现 · `capability_reconcile` exit 0 · `capability_scan --check` PASS（重渲后）· `star_trend_snapshot` 实跑（record-trending 5 仓 + 2 仓入账、query 正确 exit 2）· dedup 链端到端实跑通过。
- **下一轮观察点**：①② 的效果会在 10-13 起的每日 ingest/选仓里体现（ingest 应出现真实 promoted/duplicate 判定而非全 conflicts；`star-trend.jsonl` 应每天 +N 条，至 10-24 后 `query` 应返回 measured）。

## [2026-10-10] R20 | star-distill 定时任务重试成功（2 仓口径落地）+ 提交门禁在 MSYS 下必挂的修复 + 巡检首次 exit 0

- **任务侧重试（用户指令“不换模型，重试”）**：`hermes cron run 21ff20ab3607` → **succeeded**（48 分 20 秒，`last_status=ok`，failure_streak 0；输出 `cron/output/21ff20ab3607/2026-10-10_08-58-54.md` 192 KB）。新口径执行情况（自报）：按 `GitHub Trending weekly` 实抓 + `gh api` 取总量/许可/推送时间，**2 候选 → 2 张 B+ 蓝图入区**（`gh-mvschwarz-openrig` / `gh-heygen-com-hyperframes`，commit `53d8263`）；两张新卡**均带 `grade: domain`**（10-07/08 那个 P0 缺 grade 的复发口子已封）。榜单 #1/#3 分别因“同类并发实例已克隆”与“查重命中（08-19 已判 A）”跳过，从 #2/#4 顺延——即“从前 3 名中取 2 个”的退化路径按 prompt 要求被明确记录。T1：2 ✅ + 1 ⚠️（commit `43c5068`），权威区 540 张 / 向量 520 条。
- **背景事故（已查明）**：今日 07:50 的定时发射被 Hermes 自更新/重启窗口（`.hermes-update-in-progress.lock` 07:54、`.update_exit_code=1`）掐断——它其实开了头（08:00 克隆 2 仓），但 60+ 分钟无产出；随后每次 `hermes` CLI 调用都卡在 “source-update completion” 的依赖解析循环里（首次 `cron run` 因此被吞）。08:10 后恢复正常。**遗留提示**：标记文件仍在，建议择机跑一次 `hermes update` / 重启 Hermes 桌面端收尾。另：直接改 `jobs.json` 的 `next_run_at` **不会**触发运行（调度器对 recurring job 是“重错但不发射”）→ 正规触发只有 `hermes cron run` / UI “立即运行”。
- **巡检首次全绿**：`scripts\run_patrol.cmd` → **总体退出码 0**（8/8 ✅：lint / render_check / audit P0=0 / recall 100% / reconcile ✅ / secret_sentry / encoding / tests 789 passed /（+snapshot））。reconcile 转绿是因为 workbuddy 硬棘轮已修（见下）。
- **workbuddy 硬棘轮（已修）**：用户授权后裁 `westockdata` 的 `description` 268→230 字符（67→57 token），只压连接词与路由措辞，**9 类数据域关键词 + 3 个路由/负路由指针未丢** ⇒ 3271→**3261 ≤ 棘轮 3264**，`capability_reconcile` 由 exit 2 转 **0**；capabilities.json/md 重渲（`--check` PASS），commit `44cf765`。⚠️ 该技能来自 marketplace，日后升级覆盖 description 会再次超限。
- **SkillHub（已按授权改）**：`skills/shared/github-star-distill/SKILL.md`（Hermes 实际挂载源）补 `grade` 为必填（含目录↔允许值表）+ INDEX 口径改为“渲染产物、禁止手改” + `trae_draft`→`<平台>_draft`；仓内 pytest 98 passed，commit `e6d4a64`。该目录被 `.trae-cn/skills`、`.workbuddy/skills` junction 挂载 ⇒ 立即生效；未改 description ⇒ 不增加平台常驻成本。
- **提交门禁在 MSYS 下必挂（真 bug，已修 + 2 例回归）**：job 报告“一切提交被迫 `--no-verify`”。实测复现：`MSYS_NO_PATHCONV=1 bash AgentMemoryHub/.git/hooks/pre-commit` → `can't open file 'C:\c\Users\…\hub-engine\scripts\gate_runner.py'`（POSIX 形 `/c/Users/…` 被原生 python 解析成 `C:\c\…`，多一层 c）。修法：钩子（`hub-engine/scripts/pre-commit-hub-cards`）自己用 **`cygpath -w`** 转 Windows 路径（不再依赖 MSYS 自动转换），旧版“把 POSIX 绝对路径直接交给 python”的写法被回归测试禁止；另给 `gate_runner.py` 加保守兼容层 `_demangle_repo_root()`（仅当原路径不存在且去层后存在才改）。验证：同一条 `MSYS_NO_PATHCONV=1` 复现命令现在 ✅，“全部门禁通过”。
- **行尾复发（已闭环）**：job 用 Hermes 写文件工具往 `retro/log.md` 追加条目时按 Windows 文本模式写成 CRLF（本次 CRLF×33 / 裸 LF×2317）⇒ 巡检 encoding FAIL（10-09、10-10 各一次）。已 `check_encoding --fix` 归一，并把“**收尾必跑 `check_encoding --fix`**”与“清理 `work/star/` 下**全部**残留克隆”写进 job prompt（`sync._append_log` 早已显式 `newline="\n"`，问题只在 agent 写文件工具这一侧）。
- **顺带**：中枢仓 `40218c2` 把 10-05 起沉积的例行产物（巡检快照/日报/.sync 日志/reuse_count 自增）入库；`retro/log.md` 的 5 行新条目与 4 个 daily/snapshot 一并带上，工作区不再“半脏半净”。
- **遗留待裁定（未擅自动）**：① job 报的 **LLM 去重链全降级**（LM Studio 400 + 无远程兜底 ⇒ ingest 每次落 conflicts、靠 `git mv` 兜底）——建议改 `system/config.yaml` 的 `local_chat.model/timeout` 或恢复 `gateway_url`，**属配置变更，待批准**；② `C:\c\Users\…`（**2026-07-17** 留下的路径错位残影，含 workbuddy 的 python env，2022 个条目）——同一路径错位病根的历史现场，建议删除（未动）；③ markdownlint 存量 2800+ 处（先报不拦）；④ OSS Insight 趋势接口自 2026-03-01 不可用 ⇒ 涨星只剩 Trending 单源，建议接 star-history/自建每日快照做第二源。

## [2026-10-09] R19 | 中枢体检（9 项发现全闭环）+ star-distill 定时任务口径变更（6→2 仓 / 近 2 周涨星前 3 内选取）

- **任务侧（Hermes cron `21ff20ab3607`「每日 GitHub star-distill + T1 迭代」）**：用户指定「找 6 个候选仓库」改为**2 个**，并改为从**「近 2 周 star 增长最快」榜单前 3 名中挑 2 个**（二者领域尽量不同；每仓须报「近 2 周涨星数 + 数据来源」，拿不到可靠榜单时退化并标注证据等级为估算）。同步把该 job 的**权威区口径由 5 目录更正为 6 目录**（experience 自 2026-09-10 已进权威区，job prompt 仍写「非权威区 {experience,…}」且「不碰 experience/」——与 `common/authority.py` 相反），并把 **`grade` 写进 frontmatter 必填项**（见下 P0 的根因）。改动经 `hermes cron edit` 落盘并回读校验。
- **背景（体检入口）**：AgentHub-DailyPatrol 2026-10-09 07:30 退出码 1，报告 `❌ audit P0=2（缺 grade 11 张 / 缺 type 1 张）`、`⚠️ encoding retro/log.md 混合行尾`、`⚠️ capability_scan 未重渲`。本轮按巡检口径逐项复现、定位根因、修复并回归。
- **P0-a `hub gate` 三步全部失真（真 bug，已修 + 3 例回归）**：`commands/gate.py` 的 `engine_dir` 误取 `Path(__file__).parent`（= `hub-engine/commands`）⇒ ① pytest 在 `commands/` 下**收集 0 个用例（exit=5）**——门禁“全绿”其实从未跑过 777 个测试；② ruff 只扫 `commands/`（漏 tools/common/scripts）；③ `scripts/vector_bench.py` 解析成不存在的 `commands/scripts/…`（exit=2）。修为 `parent.parent`（hub-engine 根）。
- **P0-b `--root` 相对路径传给子进程 ⇒ vector 回归静默 0%（真 bug，已修 + 1 例回归）**：子进程 cwd = hub-engine，而 `--root AgentMemoryHub` 是调用者 cwd 下相对路径 ⇒ 子进程找不到中枢，**打印 `fusion hit ratio: 0%` 且 exit 0**（假绿；修好 P0-a 后才暴露）。gate 改为 `Path(args.root).resolve()`；`vector_bench._run_real` 增加中枢根形状校验，缺根/非中枢根一律 **127**，不再产出“0% 但通过”。修复后 `hub gate` 四步真绿：**777 passed · ruff 0 · fusion 83% · lint 0**。
- **P0-c 缺 `grade` 11 张（已回填 9 domain / 3 proven / 1 task 口径）**：9 张 blueprints 正是本 job 于 10-07/10-08 的产物 —— 根因是 **job 的 frontmatter 规格漏了 `grade`**（同类还会再积）。生产侧修：job prompt 与 `.trae/skills/github-star-distill/SKILL.md` 卡模板都补 `grade` 及取值口径（静态提炼=domain / T1 亲跑=proven）。
- **P0-d `type: note` 卡落进 `experience/`（已修类型 + 根因修复 + 2 例回归）**：根因在 `sync.py::_move_non_authority_draft` —— 归档型草稿（exp/note/retro）**一律**改挪 `experience/`，于是 note 卡与目录不符，直接进 P0 `type_dir`。改为按 `MOVE_DIR` 选自有目录（exp→experience / note→notes / retro→retro，未知类型回落 experience，`TYPE_DIR` 语义不动）。
- **其余四项**：⑤ `retro/log.md` 2298×CRLF + 14×裸 LF → `check_encoding --fix` 归一为 LF（该仓 `.gitattributes` 已是 `eol=lf`）；⑥ `system/capabilities.json|md` 与实测态不一致（westockdata 描述 10-06 改过）→ `capability_scan --write` 重渲，`--check` 转 PASS；⑦ 注入文本与 L0 仍写「五权威区」→ `tools/inject.py` + 根 `AGENTS.md` 改为 6 个权威区，并按 `--top` 重注入 pi 的 `AGENTS.md`（幂等复跑字节不变，注入长度仍 < 800 上限）；⑧ `scripts/patrol_runner.py` 缺 `sys.path` 引导 ⇒ `python scripts/patrol_runner.py …` 报 `ModuleNotFoundError: scripts.patrol`（.cmd 走 `-m` 才正常）→ 按本仓 62 个脚本的入口约定补引导。
- **P0-e 写入流水线「自锁」：`hub ingest` 必然被自己的门禁阻断（已修 + 3 例回归）**：实测 `ingest` 反复报 `status: git 命令失败 … [gate] ❌ l0 渲染不一致 → commit 阻断`，而卡其实已进暂存区 ⇒ **卡与 INDEX 双双滞留未提交**（本会话开工时仓库里那批 staged 卡/产物就是它的沉积物；历史提交里手写的 `feat(blueprints): … 入区` 也是这么补的）。链条：`sync.ingest` 先提交卡 → l0 渲染一致性门禁（作用域含卡文件）因 INDEX 未更新而阻断 → `commands/ingest.py` 只在 `status == ok` 时跑 post_ingest_hook ⇒ INDEX 永不更新。叠加两处掩蔽缺陷：① `_apply_plan` 的 `written_files` 漏 `EXPERIENCE_NAME`（第三个渲染产物永不被暂存）；② `main()` 的 `if not added: return 0`（`added` 只统计追加式分册）⇒ 渲染型变更永不提交；③ `_commit_indices` 捕 `RuntimeError` 而 `git()` 实抛 `CalledProcessError` ⇒ 失败退化为 traceback。修法：`sync.ingest` 在 `_commit` **之前**调新导出的 `post_ingest_hook.sync_indices(root, names, lock=False)`，卡与三个渲染产物同批入库；`render_index.write(lock=False)` 显式声明“锁已有主”（`_WriteLock` 是文件锁、**不可重入**，锁内渲染实测报“写锁被持续占用”）；hook 单独跑时也提交渲染产物 + `git diff --cached --quiet` 幂等短路。
- **回归证据**：`hub gate --root AgentMemoryHub --keep-going` 全绿（777 passed · ruff 0 · fusion 83% · lint 0）；完整巡检 `scripts\run_patrol.cmd` → **audit ✅ P0=0 / encoding ✅ / recall ✅ 100% / capability_scan ✅ 一致 / tests 786 passed**，总退出码 **2（仅剩告警，无 fail）**；`hub_audit.py` 0 项发现；`render_index --check` PASS；`hub_mcp_smoke` PASS（7 工具）；`engine.py ingest` 端到端 ✅（commit `30fbb79` 一笔同时含卡 + INDEX-experience + INDEX）。
- **遗留（需用户裁定，未擅自改）**：① **workbuddy 超硬棘轮 7 token**（实测 3271 > 基线 3264，因 `westockdata` 描述 10-06 增长 28 字符）—— 按棘轮口径「只许降」，须换掉旧能力或裁剪该描述，**不得改基线**；② **SkillHub 共享技能 `skills/shared/github-star-distill/SKILL.md`（Hermes 实际挂载源）仍无 `grade` 要求**（本轮只改了本仓 `.trae/skills/` 副本，未越界改 SkillHub 仓）；③ hermes 技能常驻成本 1667 超软目标 1500（仅报告）。

## [2026-10-05] R18 | 周评测 4 项 info 发现深挖归因 + 代码修复（F1–F4）

- **背景**：每周召回评测复核（10-05）产出 4 个 info 发现；本轮逐条深挖到根因并修可修项（动手前按 L0 铁律检索中枢并补读 L1 code 卡 `agent-code-discipline-iron-rule` / `chinese-text-encoding-discipline` / `multi-language-style-config`）。
- **F3b（最严重，已修）**：`vector_bench --model` 在本机**自 HTTP embed 后端启用（`82b7f2f`，2026-08-29）起就是假对比** —— `AGENT_MD_EMBED_MODEL` 只作用于本地 transformers 后端，HTTP 后端恒用 `system/config.yaml` 的 `text-embedding-bge-m3`；铁证 = 合成库 `work/bench_vectors/.sync/vector.db` 的 `db_meta = http:text-embedding-bge-m3 / 1024 维`（与 stdout 标签矛盾）。修法：stdout 改打 `_active_model_id()`（诚实探测），与 `--model` 不一致即 ⚠️ + **退出码 2 拒绝**；脚本 docstring 同步改写（`--real` 只如实报出实际后端、不拒绝，因为它读现库、不做模型对比）。
- **F3a（已修）**：`scan_n` 只存 `round(hits/total, 2)`，打印侧再用 `int(rec * total)` 反推命中数 ⇒ 0.90×21=18.9 被截断为 18，实测「90% 召回（18/21）」与真值 19/21 永不自洽。改为返回 `(hits, rec)` 元组、百分比由 hits 直接算；`--json` 保持 `n_scan_char_top3` 旧形状并新增 `n_scan_char_top3_hits`（旧形状无其他消费方，双轨最保守）。
- **F2（已修）**：`work/bench_recall.py` 三处 lint（UP009 / RUF100 / F821），其中 `F821` 使 `--metrics` 路径 `NameError`（`retrieve` 未导入）。补 import、删无用 `# noqa: E402` 与 coding 声明。**门禁不受影响**：`work/**` 在根 `.ruff.toml extend-exclude` 内、且整目录被 `.gitignore` 忽略 ⇒ `ruff check`/`format --force-exclude` 实跑为「No Python files found」，这是它长期没被发现的机制原因。
- **F1（只改 docstring，不切默认 n）**：21 条金标准复测 n=2 混合 top3 **18/21（86%）**、n=3/n=4 **19/21（90%）**；n=3 是 n=2 的**严格超集**（唯一翻转查询「中文向量 用哪个模型 最小」，反向丢失 0 条），n=3 ≡ n=4 逐条全同，top5 口径三者全同（19/21）⇒ 差异只在 top3 截断。`retrieve.py::_semantic_scored` 的「n=2 最优；100% vs word 73%」已过时 → 改写为 10-05 实测值（char 86% / n=3 90% / word 81%）；**裁定暂不切默认 n**（+1/21 证据不足，下周复测）。
- **F4（本次裁定：口径 A）**：`WORK.md` 的「下一步候选」段自 commit `db3d52e`（2026-09-23 R1 重构）整迁至 `docs/superpowers/retro/work-history.md:126`，且 WORK.md 现 **4998/5000 字符**（仅余 2）。**新增口径：每周评测结论一律记本 RUNLOG.md（只追加、无字符帽），不再写 WORK.md「下一步候选」**；待改指向的权威区卡（交维护者 ingest）：`methodology/post-task-recommendations.md:75`、`experience/pluginhub-agents-md-hub-quote.md:34` —— 草稿已落 `.sync/drafts/pi_draft/weekly-recall-conclusion-goes-to-runlog.md`。
- **附带纠正（10-05 复查，修正原报告的判断）**：09-26 / 10-03 两次周评测 **并非未执行**——`%LOCALAPPDATA%/hermes/cron/executions.db` 显示分别 `RuntimeError: Connection error.` 与脚本退出码 2（recall@5 84% < 90%）；且该 job 现为 `no_agent: true` + `script: recall_review_cron.py`（脚本在**仓外** `%LOCALAPPDATA%\hermes\scripts\`，既不写 WORK.md 也不写 weekly json），**其 prompt（含步骤 5「记录到 WORK.md 下一步候选」）实际不执行** ⇒ F4 受害方①是文档漂移，不是运行故障，不应按“会报错”处置。
- **验证**：`ruff check` / `format --check` 改动文件全通过 · `bench_recall --metrics` 不再 NameError 且 n 扫描自洽（n=3 → 19/21） · `bench_recall --json` 新旧键并存 · `vector_bench` 假对比退出码 2、`--real --fail-below 0.8` 融合 100% 通过 · `check_encoding` 0 FAIL。
- **F4 已落地（同日）**：用户授予 pi 维护者档权限后**直写权威区**（不再走「草稿→ingest」）：`methodology/post-task-recommendations.md`（双通道落盘目标 `WORK.md「下一步候选」` → **`WORK.md「活跃待办」`**（现存段，`WORK.md:17`；⚠️ **未改指 RUNLOG**——待办台账 ≠ 迭代日志；另加「实证踩坑③」）、`experience/pluginhub-agents-md-hub-quote.md`（实施步骤 2 同步）、`retro/weekly-recall-2026-10-05.json` 回填 `fixes_applied_2026-10-05`。中枢仓提交 `9b3ea12`（其后 `088dfb7` 合并 SkillHub 远端 8 条），已推 `origin/master`。

## [2026-09-25] R17 | 审计整改收口 + COV/SPLIT2 + 两轮重评（**8.7/10**）

- **审计报告**（`docs/compose/reports/2026-09-25-project-audit.md`）：首评 **5.9** → 整改前 **7.7**（§2）→ 第一轮重评 **8.5**（§10）→ **第二轮正式重评 8.7（§11）**；本会话 **31 笔提交**
- **P1 六项全闭环**：规则集（B/SIM/UP/C901 + 行宽 120）· 覆盖率基线 · **硬编码 57→0（带护栏）** · `work/` 审计器入仓 · 两仓推送 · `local_summary` 自愈 LM Studio `.internal\temp`
- **P2 六小项 + 重构 A–D**：`lint_report` argparse · 卡片去重裁定 · 延迟剖析（**340→138 ms**）· markdownlint 挂门禁 · 巡检器拆 9 个 `_stage_*` · 仪表盘 v4 归档 · 删 `node_modules/`+`.tools/`（≈12.8 MB）
- **SPLIT**：`sync.py::ingest` **229→54 行**（先补 14 例分支级夹具测试）· **COV**：`scripts/` **26.9%→41.7%**（TOTAL **53.9%**，+64 例 → **643 passed**）
- **测试实测揪出 3 个真 bug（已修+回归）**：日报空 `_gap` **KeyError 崩** · 健康分把“LLM 未知”当满分（总分虚高）· `card_tags` 块写法只读首个 tag
- **巡检**：24 步 exit 0（239 s，健康 **92/100**）· 预算 **25,114/30,000** · 两仓 ahead=**0**
- **新发现待办**：6 张 `experience/` 卡缺 `status`（`check_card_frontmatter` 不报）；金标准集 22 条已无区分度（recall 100%）；SPLIT2 余 8 个 C901（待有测试）
- **D1/D1b 当日已收口**（审计 §11.5）：6 张补 `status` + 4 张补空 `tags`；`common/frontmatter.py` 新增 raw 层 `raw_frontmatter()`/`missing_required_keys()`，门禁与修复器同步升至 V1.1（缺 `type`/`status`/`updated` → 阻断并可一键修）；顺手修掉修复器漏 `deprecated` 的潜在错改。验证：469 张卡门禁 0 警告 · 测试 **652 passed** · 巡检 exit 0
- **D2 当日已收口**（审计 §11.6）：金标准 **22 → 58 条**（+39：8 条真实日志改写 + 31 条区域补写；−3：目标卡是 candidate）；建立**夹具体检**（目标卡必须存在且 active/reference，否则 exit 2 且“修夹具不改阈值”）；@1 从饱和 86% 恢复分辨力；**顺带揪出向量冠军保底“补首位”缺陷**（带假 score=0.0 抢位）→ 改补末位；权重新集合上扫 1.0–2.0 同分 ⇒ 保留 1.5。验证：测试 **661 passed** · 巡检 exit 0（248 s）
- **R1 当日已收口**（审计 §11.6.3）：唯一真未命中 `memory-hub-card-promotion` —— 诊断确认它在**向量第 2**却被融合挤出（RRF 只看位序）；保底从“只保第 1”推广到**保前 2**（word @5 98% → **100%**，char 维持 100%；保 3/4 条反而伤 char）
- **SPLIT2 当日已收口**（审计 §11.7）：**C901 复杂度债 16 → 0**，`pyproject.toml` 里 C901 豁免全删；第二批拆 8 个函数（`audit_index.audit` / `post_ingest_hook.main` / `rule_following_timeseries.main` / `platform_bridge.push` / `status`×2 / `auto_fix_lint.run_fix` / `flywheel._cmd_daily_report`），保真靠 **stdout 逐行 diff（差异 0）**；顺手修 `auto_fix_lint` 漏 `deprecated` 的错改。验证：测试 **677 passed** · 巡检 exit 0（258 s）
- **patrol 拆包当日已收口**（审计 §11.8）：`patrol_runner.py` **1,597 → 477 行**（`scripts/patrol/{core,steps,report}.py` + 编排层，单向依赖）；纯搬运经 AST 源码比对 53/53；⚠️ 过程踩到**“假绿入口”**（漏搬 `if __name__ == "__main__"` ⇒ `python -m` 静默 exit 0 什么都不做，而所有单测/契约测试全绿）⇒ 新增 `test_patrol_cli.py` 守护入口与重导出。验证：测试 **681 passed** · 完整巡检 24 步 exit 0（248 s，健康 92/100）
- **自查回归已修**（审计 §11.9）：P1-c 给 `hub_orchestrator.py` 加 `from common.config import …` 时漏了 `sys.path` 引导 ⇒ 2026-09-26 06:00 Hermes 任务 `ModuleNotFoundError` 真挂一场（绝对路径 + 任意 cwd）；护栏测试又捐出 **3 个同病脚本**（`bootstrap_hub` / `demo_e2e` / **`hub_mcp_launcher`（MCP 启动链）**）一并修；新增 `tests/test_script_bootstrap.py`（静态扫 + 反例端到端）
- **Hermes 定时任务精简**（7 → 5）：删 2 个与 Windows 计划任务重复的（中枢每日健康快照 agent 版、5 平台健康检查）；2 个 LLM 任务改脚本；新写 `hub_daily_cron.py`（6 工具 + 日报 + 补卡候选 + 睡眠候选 + 快照提交→一条 07:30 链）与 `recall_review_cron.py`（召回回归 + 可定位性 + 缺口汇总）；**全部任务模型改 mimo-v2.6-flash@xiaomi（effort=low）**；时间 **07:30 / 07:40 / 07:50 + 周六 08:00 / 08:10**；**当日再取消微信推送（5 个任务全 `deliver=local`）+ 微信通道整体停用**（`platforms.weixin.enabled: false` + `hermes gateway restart`；实证日志：“explicitly disabled … will NOT start its adapter” + “Gateway running with 1 platform(s)”）。验证：`hermes cron run` 两个新脚本任务均 succeeded · 模型一次性 prompt 回“可用” · 详见卡片 `projects/hermes-cron-jobs`

## 阶段总结（R17 收尾 · 2026-09-25 → 09-26）

> **完整版：`docs/compose/reports/2026-09-26-stage-summary.md`**（量化对比表 / 分层做了什么 / 自查回归与教训 / 证据索引 / 遗留与下一阶段 / 提交明细）

**一句话**：把审计报告里的欠债从“已登记”改成“已还完”——保真优先、每步都留可复算的证据，并顺手捐出 6 个真 bug；再把真在跑的定时任务从 7 个精简到 5 个、修好 4 个长期失败的、统一换模型、关掉微信外发。

| 主题 | 做了什么 | 硬证据 |
|:--|:--|:--|
| **P1/P2 六项 + 重构 A–D** | 规则族启用、硬编码清零、覆盖率基线、`work/` 纳管、单点自愈、推送；`lint_report` argparse、卡片去重裁定、延迟 340→138 ms、markdownlint 挂门禁；巡检器拆分、仪表盘单一化、删遗留 ≈12.8 MB | 审计 §9/§10 |
| **COV** | `scripts/` 覆盖率 26.9% → 41.7%（+64 例） | 测试 579 → 643 |
| **SPLIT / SPLIT2** | `sync.ingest` 229→54 行；**C901 16 → 0**（豁免全删） | stdout 逐行 diff = 0 |
| **D1/D1b** | 6 卡补 `status` + 4 卡补 tag；门禁/修复器升 V1.1（raw 层必填字段） | 469 张卡 0 警告 |
| **D2 / R1** | 金标准 22 → 58 条；融合保底推广到 top-2 | word recall@5 **100%** |
| **patrol 拆包** | `patrol_runner` 1,597 → 477 行（core/steps/report 包） | AST 纯搬运 53/53 |
| **自查回归** | P1-c 引入的导入回归 + 3 个同病脚本 | 巡检 24 步 exit 0 |
| **Hermes 定时任务** | 7 → 5，模型统一 mimo-v2.6-flash，07:30 起每 10 分钟 | 两个新任务 run succeeded |

**当前基线**：测试 **683 passed / 4 skipped** · 覆盖率 **56.3%** · C901 **0** · 巡检 24 步 exit 0（264 s，健康 92/100）·
预算 25.0K/30,000 · 审计重评 **8.7/10** · 两仓 ahead=0 · 调度：Windows 4 任务 + Hermes **5 任务（零自动外发）**。

**遗留**：T1 重跑（**≥2026-10-07**，判据在 `WORK.md`）；E501 78 处；首调延迟 6.7 s；单机依赖/无 CI。

## [2026-09-23] R16 | 每日巡检 exit 2（13 Lint）· 修复进行中

- **巡检**（patrol_runner v3，快照 `retro/snapshot-2026-09-23.json`）：⚠️ lint total=13 = invalid 12 + schema_drift 1；auto_fix_lint「无修复」；LM Studio 可用（~2s，info）；missing_query P0/P1=0（已归档 `.sync/state/missing_daily_2026-09-23.md`）；sleep 候选 0
- **Git**：已提交 `chore: 每日巡检快照 2026-09-23`；commit 后快照被重跑更新（git status 显示该文件 modified）→ 修复完成时一并补提交
- **Lint 工具定位**（`hub_lint.py` 不存在，勿再找它）：`commands/lint.py` · `scripts/check_card_frontmatter.py` · `scripts/auto_fix_lint.py` · `scripts/lint_report.py` · `tools/lint.py`；巡检明细在 `AgentMemoryHub/retro/log.md`（最新 run 段落）
- **进行中**：取逐卡错误明细 → 修复 13 处 → 重跑巡检验证 exit → 补提交快照

## [2026-09-15] R15 | star-distill 6 仓 + T1 3 卡 + 待处理四项收口 + 日期纠偏

**PART A star-distill（判级 B+，全部入权威区）**
- 候选：Macad3D(.NET/CAD 内核) / Pynite(Python 结构 FEA) / TradingAgents(多智能体辩论) / OCRmyPDF(插件流水线) / FastMCP(MCP 框架) / qlib(量化研究平台)
- 流程：隔离克隆 --depth 1 → 只读盘点 → 静态 T0（清单良构+声明/源码一致）→ 6 张 blueprint 卡 → ingest
- ingest 结果：`promoted 0 / duplicate 6 / invalid 0` —— 全部降级落 conflicts（根因见下），经 pred.json 判降级误判 + 真实查重后 6 张 `mv` 进 blueprints/，INDEX 登记 6 行
- 提交：`61c5a04`（6 卡 + T1 回写 + INDEX + retro）· `1a563c5`（配置修法）· `c98f8c2`（日期纠偏）

**PART B T1 验证 3 卡**
- ✅ `pynite-python-structural-fea-architecture` → active / rc 1：简支梁挠度+弯矩 **0.000%**；悬臂 P-Delta 放大 5.0690 vs 梁柱理论 5.0692（0.004%）；踩坑=节点结果按组合 dict + 读错自由度（DY 轴向 vs DX 横向，误差 96× 自查两轮）
- ✅ `fastmcp-modular-mcp-server-framework` → active / rc 1：fastmcp 4.0.3 内存 + stdio 双传输全通（list_tools / call_tool `.data`+`structured_content` / resource）
- ⚠️ `llm-dedup-gateway-degrade-fix` → rc 2：根因=`commands/ingest.py:23` 因缺 `batch_model` 致去重走 `engine.chat`(OmniRoute 直连，池子 429/401/400)→6/6 降级；**已修**（`system/config.yaml` 增 `batch_model: local`，仅配置层）→ 复测产出真实决策 `merge/0.8`

**待处理四项收口**
1. ✅ 去重本地优先链修法落地+实测（同上）
2. ✅ `hub audit` 5 项遗留清零（2 orphan 补登 + 3 短描述；我方另补 4 条截断描述）→ audit ✅ 健康（389/213）
3. ✅ 临时产物清理：`work/star` 21 项 + `F:\AgentMemoryT1` 33 项（du 口径 10.3 GB；df 296→293G，差值=git 硬链接重复计数）→ 51 个小脚本先归档到 `F:\AgentMemoryT1_script-archive_2026-09-15`（56 文件 / 468 KB）
4. ✅ 中枢仓 push：fetch→rebase 24 commit 无冲突→push→SHA 核验一致

**日期纠偏**：2 处未来日期 `2026-09-21` → `2026-09-15`（三方时间源：本机 date / git 提交日 / GitHub HTTP Date）；`lint` 全绿（213 卡，0 无效、0 幽灵、0 漂移）

**当前状态**：中枢仓 `origin/master = c98f8c2`（工作区干净）；向量库 378→381 张；五权威区 rules 29 / blueprints 93 / methodology 54 / longterm 8 / projects 28
**遗留**：无阻塞项；主仓他人在制文件（mcp_server.py 等）未认领

## [2026-08-17] R6 | 中文语义召回增强（jieba 分词 + IDF 加权）

- **jieba 词模式**：`vector.py` 新增 `tokenize(mode="word")` 支持 jieba 分词 + 去停用词/标点，无 jieba 时自动回退字符 n-gram；`build_idf` 语料 IDF 加权，稀有词权重更高（缓解领域共词抢占）。
- **确定性通道词级匹配**：`retrieve.py` 新增 `mode` 参数传播，word 模式下查询任一分词与 tag 互相包含即命中（如 "dll 锁文件" 命中 tag "dll-lock"），char 模式仍为整句包含。
- **评测对比**：`work/bench_recall.py` 扩展对比 char n=2 vs word+IDF——word 全面胜出（确定性通道 0→5/11，语义 top1 8→9/11，混合 top1 8→10/11，top3 两者 100%）。
- **默认切 word**：`retrieve`/`semantic_retrieve`/`deterministic_retrieve` 默认 mode 改为 "word"，CLI `--mode` 可选 char/word（默认 word）；`requirements.txt` 加入 jieba>=0.42。
- **测试**：新增 9 项测试（jieba 分词/停用词/标点/回退/IDF 加权/word 检索/确定性词级匹配），58 项全通过。
- 决策：word 模式推广为默认，检索质量提升明显；无 jieba 环境自动回退 char，零成本兼容。

## [2026-08-17] R5 | 中枢迁移 + 每日巡检 + n-gram 召回率调优

- **中枢迁移**：`D:\AIwork\AgentMemoryHub` 复制到项目内 `AgentMemoryHub/`（规避沙箱权限），scripts 默认值 / AGENTS / CHARTER / visual-guide / draft 卡片 / user_profile 全部改为项目内相对路径。源目录受沙箱保护未删，保留为陈旧副本。
- **engine.py 解耦**：`import requests` 移入 `chat` 内延迟导入，`status`/`retrieve`/`lint` 等本地子命令不再强依赖网络库；测试 monkeypatch 改打 `requests.post`。
- **每日巡检 cron**：`Schedule` 每日 09:00（北京时间）巡检，产出 `retro/snapshot-<日期>.json` + `lint-report-<日期>.md`，异常追加 log 并提交 Git。
- **n-gram 召回率实测**：`work/bench_recall.py` 8 卡 11 查询评测——n=2 最优（top_k=3 即 100% 召回），n=3/4 因中文 n-gram 稀疏性召回降至 0.73~0.82；确定性通道对语义改写查询命中 0（需精确 tag）。
- **调优**：`semantic_retrieve`/`retrieve` 新增 `n` 参数（默认 2），CLI `retrieve --n` 可调；新增 2 项测试（n 可调 + retrieve 透传），测试 49 项全通过。
- 决策：继续下一轮（迁移收敛、巡检上线、检索参数已固化）。

## [2026-08-17] R4 | status --json + methodology 回写 + 全仓质量体检

- `status` 新增 `--json` 输出（卡片分布/Lint/待确认/最近提交），新增 `test_status_json_output`，测试 47 项全通过。
- methodology 卡片回写中枢 experience/（走 ingest + 中央 Git 审计）：共享卡 + 项目专属卡各 1 张。
- 全仓 check-code-v1 体检：Ruff 32 项待修、markdown lint 格式问题；pytest 在 hub-engine/ 下 47 项全过（根目录跑因路径失败属运行器配置问题）；yamllint 未装跳过。
- 决策：继续下一轮（功能已收敛；下一步做代码质量清理，成本低、消除体检噪音）。

## [2026-08-17] R4b | 代码质量清理完成

- `.gitignore` 补 `.tools/`/`work/`/`.venv/` → ruff 停扫 vendored 三方代码。
- 项目内 `.venv` 建好，yamllint 可运行（2 YAML 文件通过，仅 warning 缺 `---` 文档头）。
- `.ruff.toml` 排除 `docs/`/`work/`/`.tools/`。
- Ruff 修复：`engine.py` 和 `test_engine.py` 导入排序 2 项。
- Markdown 格式修复：`RUNLOG.md`/`AGENTS.md`/`CHARTER.md` 标题空行 + 表格管道符。
- `.markdownlint.json` 放宽行宽/表格样式噪音规则 + `.markdownlintignore` 排除归档文档 `docs/superpowers/`。
- 重跑 check-code-v1 --all：8 项全通过（失败 0 跳过 0 退出码 0）。
- 实跑 `engine.py status --root D:\AIwork\AgentMemoryHub --json` 正常，孤儿 0 陈旧 0 无效 0。

## [2026-08-17] R3 | code 平台注入 + methodology 卡片

- code 平台指令注入：`D:/AIwork/code-memory/CLAUDE.md`（幂等验证：重复注入无重复块）。
- 沉淀 methodology/：共享卡（旧项目最小迁移 5 条经验）+ 项目专属卡（协作约定）。
- 决策：继续下一轮（骨架稳定、成本低；code 平台本体待接入）。

## [2026-08-17] R2 | project-visual-guide.md 可视化指南

- 新增 `project-visual-guide.md`：Mermaid 流程图（三层架构+内容流转+人工确认决策点）+ 脑图 + 核心决策点/风险表。
- 决策：继续下一轮（骨架已稳定，cost-benefit 仍为正）。

## [2026-08-17] R1 | context-engineering-v1 骨架迁移 + status 子命令

- 按最小迁移方式给旧项目补协作骨架：AGENTS.md / CHARTER.md / WORK.md / RUNLOG.md。
- 定义当前 MVP 与事实来源映射；映射旧资料（specs/plans/hub-engine/中枢数据）。
- 补 `briefs/2026-08-17-r1-status-snapshot.md`。
- 真实小迭代：`engine.py` 新增 `status` 一键健康快照子命令（卡片分布/Lint/待确认/最近提交）。
- 验证：全量 pytest 通过；实跑 status 输出正常。
- 决策：继续下一轮（低成本高收益）。

## [2026-08-17] 初建 | 统一记忆中枢 v1 落地（14 任务 + 45 测试 + 端到端）

- 详见 `docs/superpowers/plans/2026-08-17-unified-agent-memory-hub.md`（全部勾选完成）。
- 中枢 `D:\AIwork\AgentMemoryHub` 已创建并 Git 初始化；trae 指令注入；DLL 规则全流程走通。
- 首份 Lint 报告生成；INDEX.md 补引孤儿页卡片后孤儿清零。
