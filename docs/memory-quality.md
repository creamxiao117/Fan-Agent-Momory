# P4 记忆质量治理

新建 MCP 连接后生效。保留磁盘原卡，检索和取卡时生成可见内容。

## 蓝图

普通检索、默认目录和项目引导隐藏蓝图。按目录、卡片类型和文件名后缀识别。显式预研用 `hub_search` 的 `types=["blueprint"]` 或 `hub_bootstrap` 的 `task_tier="ideation"`。每次检索最多两条蓝图索引，受更小的上下文预算限制。索引标记为 `research_only`、`executable=false`。直接取卡也不提供蓝图操作步骤。需要盘点时使用质量审计。

## 隔离与反馈

负面记录标注 `outcome: failed` 或 `polarity: negative`。混合卡将失败内容置于独立的“## 失败方案”小节，用同级标题开始已验证结论。避免把两种内容写在同一段。自动过滤依赖标记，无法判断所有自然语言中的隐含否定。

`hub_get` 默认返回过滤后的卡片。显式附加 `feedback` 时仅记录实际使用结果，允许 resolved、unhelpful、misleading。反馈沿用本地尽力写入的查询日志，调用成功不保证持久化。普通命中不计为解决问题。反馈不自动修改权威卡片。

## 只读审计

调用 `hub_index(quality=true)`。可用 types 指定目录。只返回路径、分组和计数，未自动删除、合并或改写任何卡。

- duplicates 对比同项目可见正文。near_duplicates 比较至少五条长度不低于十二字符的行，行集合交并比至少 85%。这两项均不判断语义等价。
- review_conflicts 标记同目录、同项目、同标题但正文不同的复核对象。忽略常用模板标题。
- expired 检查 expires 日期。stale_unused 标记超过 180 天未更新且无复用记录的卡片。仅对 active 和 reference 执行这组检查。
- isolated 记录显式隔离或过滤后没有可见正文的卡片。filtered 记录过滤过部分内容的卡片，包括删除线。
- feedback 汇总日志枚举顺序中的前 30 个文件，旧格式日志优先，其余按日期倒序。无反馈表示尚无记录。
