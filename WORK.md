# WORK.md（当前状态 · 唯一来源）

更新于：**2026-11-21** · 架构重构主体已落地：判据 **C1–C7 通过，C8 已重定义**

> 明细 `docs/superpowers/retro/work-history.md`｜重构计划 `docs/compose/plans/2026-10-02-hub-architecture-refactor.md`｜逐轮 `RUNLOG.md`

## 当前状态（卡片/测试/grade/账本=2026-11-21，其余 2026-11-02）

- 卡片 **748**（blueprints 246/experience 380/methodology 77/projects 24/rules 13/longterm 8）；lint **全 0**
- 巡检 **9 步**；**pytest 969 passed**；健康 **100.0/100** ⇒ ✅ exit 0
  ⚠️ 门禁只证明「读到的数据自洽」，不证明「读的是对的数据」——体检实测 5 个读侧消费方仍读旧日志（见下「🔴 待决策」）。
- **门禁 9→3 且 scope-gated**（`common/gate_scope.py`，按 staged 触发）⇒「他人未提交改动阻断提交」缺陷已消除
- **grade 覆盖 100%**（iron 7/proven 136/domain 214/pitfall 45/task 302）；**L1 由 `grade=iron` 派生**；**正交轴 `evidence`**（t1 92·measured 57）
- 平台元数据**单源**（`hub.config.yaml`）；账本 `capabilities.json|md`+`INVENTORY.json`（**114 条**：keep 107·manual-cli 7·unused 0）
- **pi 接入**：MCP 已通（7 工具）· `agent/AGENTS.md` 托管块已注入 · `memory-hub.ts` 扩展 5 命令 · 回写落 `pi_draft/`
- 定时链：07:30 巡检 / 00:35 夜间合并 / 06:00 密钥哨兵 / 09:00 清理 + Hermes 5 任务（晨报→提升→star-distill+T1→周六评测）

## 2026-11-13 晚 · 平台记忆指针化（已完成 · 详见方法论卡 `2026-11-13-platform-memory-pointer-mode.md`）

三平台合计 **141,250 → 39,362 字符（↓72.1%，≈ 每轮省 50,900 tokens）**；机制＝平台只收「卡名+一句话+检索路径」正文留中枢；`global-rules`（GR-1~GR-4）永远内联；迭代 4 次收敛（教训已进卡）；hermes 动态约束＝「基线+窗口增量」无死上限。

## 活跃待办（按优先级）

| # | 任务 | 判据 / 做法 |
| -- | --- | -- |
| **A1–A3** | ✅ grade 100% + `tier`/`l1_tier` 退役 · `rules/` 23→13 · C8 重定义（`unused`=0·`duplicate`=0·证据覆盖 93.9%·棘轮 114） | RUNLOG R23–R27 |
| **A4** | ✅ 后窗口 37 天全 0 · 产出率 **66%**/重复率 **34%**（「3.2%」是指标 bug 漏计 227 条）· 补「退化可见」 | `2026-11-02-t1-rerun.md` |
| **A5–A7** | ✅ `/hub-write`（预览+确认制）· 检索/失败可见 · 预算帽（棘轮+60%）· 盘点卡去数字化 | R26 |
| **A8–A10** | ✅ `evidence` 字段（none/measured/t1）· 检索侧加成+透出+标 `[measured]`·回填 149 张（`2026-11-02-evidence-axis.md`）｜ workbuddy 收紧为「近 14 天用过+近 7 天零检索」｜ 推中枢仓（`409f5ec`+`adc3055`）· 告警线 58000 · hermes 动态约束（「基线+窗口增量」）· 指针模式 ↓72.1% | 卡 `2026-11-13-platform-memory-pointer-mode.md` |

### 🔴 待决策｜2026-11-21 体检新发现（改引擎代码前须出决策单 + 人工拍板）

**根因**：query.log **写侧** 2026-09-07 起按日切分（`d33e5b7`），**读侧** 5 处仍硬编码旧单文件 `.sync/state/query.log.jsonl`（最后写入 2026-11-12）⇒ 读到冻结 2 个月的化石。

- **D1** `today_metrics` 恒 0 ⇒ **`low_hit_rate` 告警成死代码**（`commands/status.py:159`）：快照 searches=0/hit_rate=None，真实当日 5 次检索/命中率 1.0；88 天仅 2 天非 0
- **D2** 知识缺口恒空（`scripts/hub_daily_report.py:457`）：`total=0`，真实近 7 天 25 次检索
- **D3** 补卡候选恒空（`scripts/missing_query.py:32`）：`--since-days 7` 恒 0 条 ⇒ `missing_daily.md` 每日「无缺口候选」
- **D4** 报表恒空 + **坏行直接崩**（`scripts/query_report.py:29,37-47`）：**exit 1**（legacy 第 9 行两条 JSON 粘连），姊妹脚本都有 `except` 唯独此漏
- **D5** `reuse_ops` 恒 0（`status.py:188`/`metrics_daily.py:134`）：全历史 469 条日志 `action=="reuse"` 计数=0；真实复用走 `record_reuse()` 写 `reuse_daily.json`，从不写 query.log
- **D6** 向量 freshness 判据按 **mtime** 而非内容（`tools/semsearch.py:450-485`；嵌入只取 `body+tags` `:390`）⇒ 仅改 frontmatter 即误判「待重建」。**实测 728/728 卡 body+tags 逐字节一致 ⇒ 真 stale=0，误报 100%**；连带 `_bump_reuse` 把 LF 卡转 CRLF（违反 `.md`=LF，存量 89 张）。**同型第 2 次**（`gate-evidence-window-...`）
- **对照组**：`metrics_daily.py`/`hub_health.py` 用 `query_log_files(root)`（glob 全部日志）⇒ **同一份数据两套口径**，故潜伏 2 个多月
- **修法（已写进卡，未实施）**：① 5 处读侧改用 `query_log_files(root)`（组件已存在）② `query_report.load_records` 补 `except JSONDecodeError` ③ **先证红**：用按日切分日志作夹具断言 `searches > 0` ④ D5 需拍板 ⑤ D6 判据改按 body+tags 比对（**不放宽**）+ `_bump_reuse` 用 `newline=""`
- **证据卡**：`experience/query-log-daily-split-readers-stale-legacy-path.md`（`53b7f83`）· `experience/vector-freshness-mtime-proxy-false-positive.md`（`4f1559c`）
- **门禁缺口**：9 步只验证「读到的数据自洽」，缺「读的是最新/正确数据源」⇒ 建议补第 10 步断言「读侧条数 == 写侧条数」

### T1 判据（重跑 + 口径修正）

> **①** 后窗口 ≥10 天且 `invalid/orphans/ghosts` 全 0（37/37 天）**②** 产出率 ≥40% 且重复率 ≤60%（66%/34%）**③** 任一维度非零或产出率 ≤11% ⇒ 未触及根因。口径 `docs/compose/metrics/2026-11-02-t1-rerun.md`（原「后窗口」硬编码 2 天 ⇒ 判据①结构上不可能满足；入区统计漏计 227 条 ⇒ 旧「未触及根因」是**指标 bug 误判**）。

## 架构重构判据现状（C1–C8）

C1 分型单源 `task_tier.py` · C2 平台登记单源 `hub.config.yaml` · C3 尺子双把 `INVENTORY.json`+`capabilities.json`（`--check` 可跑） · C4 门禁瘦身 3 道 scope-gated · C5 流水线 9 步+两件产物 · C6 等级轴 grade 100%·每型 iron ≤3·L1 由 `grade=iron` 派生 · C7 账本对账巡检 pass（差异 0）· C8 瘦身结果 `unused`=0·`duplicate`=0·在役证据覆盖 **93.9%**·模块**棘轮 114**（新增须等量退役，`inventory.py::c8_violations` 自动判定）

## 门禁

- **提交时**（两仓同钩子 `gate_runner.py`）：`code`→ruff×2 · `text`→编码+markdownlint · `l0`→预算+render_index --check；退出码 0/1/2/3
- **每日** 07:30 巡检 9 步 · 00:35 夜间合并 · 06:00 密钥哨兵 · 09:00 清理
- **手动** `recall_regression`（58 条金标准，退出码 2=未达 90%）· `inventory --check`
- 验收：`.venv\Scripts\python.exe -m pytest` → **969 用例**；ruff 全绿；主仓 CI 全绿（`43434141079`）12/12

## 禁止 / 注意

- **勿执行** `merge-methodology.py`/`deduplicate-experience.py`（有护栏）
- **解释器必须 `.venv\Scripts\python.exe`**（系统 python 缺 jieba → 检索测试静默跳过＝假绿）；中枢卡提交须 `git -C AgentMemoryHub`；跨仓改动两仓提交相邻
- **迁卡/改 slug 后必须 `engine.py build-vectors`**（向量库按**路径**索引，路径变则旧行失效，召回静默掉 7 个点）；**改 `hub.config.yaml` 后必须 `capability_scan --write`**；`INDEX*.md` 是渲染产物禁手改
- **提交门禁自改期间不得 `--no-verify`**；**状态源纪律**：WORK.md=唯一状态，每轮追加 RUNLOG.md（最新在前），**别新建笔记文件**
- 外层超时>内层（pytest 外 420s/内 180s）；归档卡须同步查引用它的夹具；GitHub push 走 **HTTP/1.1**
