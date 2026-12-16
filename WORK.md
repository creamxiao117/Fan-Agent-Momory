# WORK.md（当前状态 · 唯一来源）

更新于：**2026-11-21** · 架构重构主体已落地：判据 **C1–C7 通过，C8 已重定义**

> 明细 `docs/superpowers/retro/work-history.md`｜重构计划 `docs/compose/plans/2026-10-02-hub-architecture-refactor.md`｜逐轮 `RUNLOG.md`

## 当前状态（卡片/测试/grade/账本=2026-11-21，其余 2026-11-02）

- 卡片 **750**（blueprints 246/experience 382/methodology 77/projects 24/rules 13/longterm 8）；lint **全 0**
- 巡检 **10 步**（+`read_side_consistency`）；**pytest 993 passed**；健康 **100.0/100** ⇒ ✅ exit 0
  ⚠️ 门禁只证明「读到的数据自洽」，不证明「读的是对的数据」——2026-11-21 已修 6 处（见下「✅ 已修复」），但该门禁缺口本身仍在。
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
| **B1–B2** | ✅ 端点漂移修复（2026-12-16）：`status.collect_llm_status()`/`llm_health` 改配置驱动（`local_chat.url` → Strata :8080 + `autostart`）、删 `~/.lmstudio-manual-offline`；hermes `lm_studio`→`strata`（aliases/`memory_query_rewrite` 同步）；实测巡检 available=True；`state.db` 只读查 0 条 live 会话绑 lm_studio（未手改 DB） | 备份 `config.yaml.bak-20261216-strata` |
| **B3–B4** | ✅ agy 预案卡补 `grade: domain`（消 audit P0）+ `capability_scan --write`（漂移=Codex 升级改 node_repl 路径）→ `--check` PASS | — |

### ✅ 已修复｜2026-11-21 体检 6 缺陷（用户拍板 D5 选①）· 提交 `7173a3e`+`5bf4741`+`e41b80c`

**决策单**：`docs/compose/plans/2026-11-21-hub-read-side-path-drift-fix.md`

| # | 缺陷 | 修法 | 修复前 → 修复后 |
| -- | --- | --- | --- |
| D1–D4 | 读侧仍读旧单文件（写侧 2026-09-07 起按日切分） | 5 处改用 `query_log_files(root)`（组件已存在） | 可见记录 101 → **471**；`searches` 0 → **9**；`hit_rate` None → **1.0** |
| D4 | 粘连坏行致 `query_report` **exit 1 崩溃** | 补 `except JSONDecodeError` | exit 1 → **0** |
| D5 | `reuse_ops` 恒 0（两套账本） | **方案①**：`record_reuse()` 补写 `action=reuse` | 0 → **1**（口径=当日被复用卡数） |
| D6 | freshness 用 mtime 代理内容 ⇒ 100% 误报 | 判据改按 `body+tags` 内容比对 | `stale_total` 21 → **0** |
| D6-c | `_bump_reuse` 把 LF 卡转 CRLF | `newline=""` 读写 | 行尾原样保留 |

- **判据均未放宽**：改正文/改标签**仍必**被检出（反向测试钉住）；`low_hit_rate` 阈值未动。
- **先证红**：新增 18 例（撤修复时 **11 红**）；全量 **987 passed**（基线 969）· ruff 全绿 · 巡检 exit 0。
- **门禁缺口已补**：新增第 10 步 `read_side_consistency`（断言「各消费方可见记录数 == 规范口径解析成功数」）⇒ 提交 `b859a66`。
- **证据卡**：`query-log-daily-split-readers-stale-legacy-path`·`vector-freshness-mtime-proxy-false-positive`·`write-side-changed-read-side-silent-empty-and-proxy-granularity`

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
