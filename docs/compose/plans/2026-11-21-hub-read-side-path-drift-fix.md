# 决策单 · 修复中枢读侧口径漂移 + freshness 判据代理错误（D1–D6）

- **日期**：2026-11-21
- **提出**：中枢健康体检（R37）发现 · 用户已拍板 **D5 选①**
- **授权范围**：用户回复「D5选①」⇒ **D1–D6 全部实施**，其中 D5 采用方案①（`record_reuse()` 补写 query.log，口径归一）
- **纪律依据**：`methodology/2026-09-26-gate-fix-prove-red-then-green`（先证红再修）＋「改引擎代码前出决策单」纪律
- **边界（明确不做）**：❌ 不改门禁阈值/预算/新增阻断规则（策略变更需另议）❌ 不改卡片内容（走 `hub-safe-patch`）❌ 不动 `hub.config.yaml` 账本结构

---

## 一、决策摘要

| # | 缺陷 | 决策 | 是否放宽判据 |
| -- | --- | --- | -- |
| D1 | `today_metrics` 恒 0，`low_hit_rate` 告警成死代码 | 读侧改用 `query_log_files(root)` | ❌ 不放宽（判据阈值不动，数据变准后告警自然恢复） |
| D2 | 知识缺口恒空 | `detect_knowledge_gaps` 改收「多文件列表」 | ❌ 不放宽 |
| D3 | 补卡候选恒空 | `missing_query.load_records` 改用 `query_log_files` | ❌ 不放宽 |
| D4 | 报表恒空 + 坏行直接崩 | `query_report.load_records` 改用 `query_log_files` + 补 `except JSONDecodeError` | ❌ 不放宽 |
| D5 | `reuse_ops` 恒 0 | **方案①**：`record_reuse()` 每次计数成功时补写一条 `action="reuse"` 的 query.log 记录 | ❌ 不放宽（口径归一，不改阈值） |
| D6 | freshness 按 mtime 判 ⇒ 误报「待重建」 | `scan_stale` 判据改按 **body+tags 内容比对**；`build` 复用判定同步改内容哈希；`_bump_reuse` 用 `newline=""` 保留行尾 | ❌ **不放宽**（真改正文的卡仍必被判 stale） |

---

## 二、逐项根因与修法

### D1–D4｜读侧路径漂移（4 个文件，同一根因）

- **根因**：写侧 `tools/mcp_audit.py` 于 2026-09-07（`d33e5b7`）起按日切分 ⇒ `query.log-YYYY-MM-DD.jsonl`；
  读侧 4 处仍硬编码 `.sync/state/query.log.jsonl`，该文件最后写入 2026-11-12 ⇒ 读到冻结 2 个多月的化石。
- **修法**：统一改用**已存在**的 `tools.mcp_audit.query_log_files(root)`（glob 全部日志 + 兼容老格式），
  与 `scripts/metrics_daily.py`、`scripts/hub_health.py` 对齐。**不新增组件。**
- **为什么不新建 helper**：`query_log_files` 已是事实上的公共读取入口（2 个脚本在用），复用它才能「口径合一」。

### D5｜`reuse_ops` 恒 0（用户选①）

- **根因**：`status.py:188` / `metrics_daily.py:134` 统计 `action == "reuse"`；
  但真实复用事件走 `tools/mcp_handlers.py::record_reuse()`，它写 `.sync/state/reuse_daily.json`，**从不写 query.log**
  ⇒ 两套账本各记各的 ⇒ 全历史 469 条日志 `action=="reuse"` 计数 = 0。
- **修法（方案①）**：`record_reuse()` 在**计数成功**（`counted += 1`）时，向 query.log 追加一条
  `{"action": "reuse", "platform": ..., "hit_paths": [...], "counted": N}`。
  - **写入时机**：在 `_WriteLock` 内、`_save_reuse_state` 之后，**best-effort**（失败静默，绝不影响检索返回）。
  - **口径**：`reuse_ops` = 当日发生复用的**次数**（每次 `record_reuse` 调用记 1 条），
    与 `metrics_daily` / `status.py` 现有语义「`action=="reuse"` 的记录条数」**完全对齐**，不改消费侧代码。
  - **为什么不在消费侧「凑」**：那会让指标与真实事件脱钩（消费侧自造记录 = 假数据）。
- **附带影响**：query.log 会新增 `action="reuse"` 记录 ⇒ `query_report` 的平台维度分布会多出 reuse 桶（**符合预期**）。

### D6｜freshness 判据用 mtime 代理内容

- **根因**：`tools/semsearch.py:450-485` 的 `scan_stale` 用 `_sig()`（mtime+size）判断「内容已变但向量未同步」；
  而嵌入文本 `text = f"{card.body} {' '.join(card.tags)}"`（`:390`）**不含 frontmatter**
  ⇒ 仅改 `reuse_count` 的卡 mtime 必变 ⇒ 被误判「待重建」。
- **决定性实测**：逐卡比对「向量库存的 body+tags」vs「当前卡的 body+tags」⇒ **728/728 逐字节一致 ⇒ 真 stale = 0**。
- **修法**：
  1. `scan_stale` 改为比对 **DB 里的 body/tags** 与 **当前卡的 body/tags**（内容级）⇒ 真 stale 才计数。
  2. `build()` 的复用判定（`:392`）同步改内容比对 ⇒ `reuse_count` 自增不再触发**无意义的重新 embedding**
     （本次实测白跑 21 次）。
  3. `_bump_reuse` 用 `newline=""` 读写 ⇒ 保留原行尾（兑现其 docstring 的「最小 diff」承诺，修 LF→CRLF 漂移）。
- **不放宽的证明**：正文真被改动的卡，其 `body` 必然变化 ⇒ 仍必被判 stale ⇒ 门禁强度不降。

---

## 三、验收判据（先证红、再修绿）

每个缺陷配一条**必红**测试（改前红、改后绿），测试夹具用**按日切分**日志（而非 legacy 文件）：

| 测试 | 断言 | 改前 | 改后 |
| -- | -- | -- | -- |
| D1 | `collect_today_metrics` 对按日切分日志返回 `searches > 0` | ❌ 红 | ✅ 绿 |
| D2 | `detect_knowledge_gaps` 对按日切分日志返回 `total > 0` | ❌ 红 | ✅ 绿 |
| D3 | `missing_query.aggregate` 对按日切分日志返回非空候选 | ❌ 红 | ✅ 绿 |
| D4 | `query_report.load_records` 读到按日切分日志 + **坏行不崩** | ❌ 红 | ✅ 绿 |
| D5 | `record_reuse()` 计数后，query.log 出现 `action=="reuse"`；`reuse_ops > 0` | ❌ 红 | ✅ 绿 |
| D6-a | 只改 frontmatter 的卡 **不**计入 stale | ❌ 红 | ✅ 绿 |
| D6-b | 改正文的卡 **必**计入 stale（防「修松」） | ✅ 绿 | ✅ 绿 |
| D6-c | `_bump_reuse` 保留原行尾（LF 卡不被转 CRLF） | ❌ 红 | ✅ 绿 |

---

## 四、风险与回滚

| 风险 | 缓解 |
| -- | -- |
| 改 `scan_stale` 判据 ⇒ 可能漏报真 stale | D6-b 反向测试钉住「改正文必被检出」；内容比对比 mtime **更准**（mtime 是代理） |
| 读侧从 1 个文件改 N 个文件 ⇒ 内存/耗时增加 | 日志总量 469 条（切分 369 + legacy 101），量级可忽略 |
| D5 写 query.log ⇒ 日志量增加 | 每次检索最多 1 条（按日节流后更少），量级可忽略 |
| 改 `status.py` / 脚本 ⇒ 影响巡检快照口径 | 巡检 9 步会重跑验证；快照 `today_metrics` 从 0 变真实值属**预期修正** |
| 回滚 | 全部改动在 `hub-engine/` 单仓，`git revert` 单条提交即可 |

---

## 五、提交纪律

- 改 `hub-engine` 代码 ⇒ 提交须走 `pre-commit` 钩子（ruff + 编码 + markdownlint），**禁 `--no-verify`**。
- 写完每个 `.py` 必跑 `ruff check --fix && ruff format`（`agent-code-discipline-iron-rule`）。
- 中枢卡回写走 `engine.py ingest --platform hermes`（自动提交 + INDEX 同步）。
- 两仓改动**相邻提交、message 互引**。
