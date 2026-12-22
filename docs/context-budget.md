# P3 上下文预算与任务交接

`hub_search`、`hub_bootstrap` 和 `engine.py tier-bootstrap` 在每次调用时重新计算预算。结果中的 `usage` 区分最近用量和预计峰值。仅限制后续检索和任务快照，无法释放宿主已经占用的历史窗口。

## 用量来源

1. 优先使用 `context_percent` 或成对的 `used_tokens`、`window_tokens`。手动百分比配合预测时还需指定窗口大小。
2. 启用自动感知时，进程须绑定当前会话的 CODEX_THREAD_ID。只查 CODEX_HOME（默认 ~/.codex）下该线程唯一的会话文件，读取末尾最多 2 MiB，取最近一次 token_count 的 last_token_usage.total_tokens 与 model_context_window。样本是上轮近似值，包含缓存输入，不再重复相加。
3. 未绑定线程、样本超过十分钟、窗口未知或发现后续压缩事件时返回 unknown。共享服务应关闭自动探测并由客户端提供本次用量。禁止为猜测用量读取其他线程。
4. `planned_tokens` 填下一步预计读取、生成和预留量之和。若无窗口信息，显式预测会报错。零预留为默认值。

## 阈值与任务交接

按预计占用分档。40% 及以下正常，超过 40% 至 55% 最多三条，超过 55% 至 65% 最多一条，超过 65% 暂停检索。轻度和深度模式只返回摘要。用户指定更小上限时取较小值。

调用 `hub_bootstrap` 时可以传 `task_state`，命令行使用 `--state-file` 指向 UTF-8 JSON 文件。仅将可舍弃的重复过程信息放入 transient。原始日志、敏感值和凭据不应放入快照。

```json
{
  "goal": "修复构建并验证",
  "constraints": ["禁止修改源仓库"],
  "corrections": ["保留默认中间目录"],
  "pending": ["复测故障场景"],
  "evidence": ["外部验收凭证 ID"],
  "transient": ["重复进度", "重复进度"]
}
```

除 transient 外，所有字段原样保留。节流时进行精确去重，优先保留较新的完整条目，保守保留含风险或否定词的条目。授权、用户要求、失败原因和待办必须单列，不能依靠关键词保护。

```powershell
python hub-engine/engine.py tier-bootstrap --root AgentMemoryHub --tier code --context "修复构建" --used-tokens 520 --window-tokens 1000 --planned-tokens 210 --state-file task.json --json
```

此例当前 52%，预计 73%。续接时传回完整 checkpoint，核对目标、限制和待办。不要直接把整份返回结果嵌套回 task_state。before_chars 和 after_chars 是 JSON 字符数。快照由调用方保管，中枢不自动写入项目文件。

## P3 续接与预测

Codex 使用配置中的启动器新建 stdio 进程即可加载更新。既有长连接需重新启动。CLI 自动探测须传 `--platform code` 或 `--platform codex`，默认 pi 不借用 Codex 的线程。自动感知发生在检索入口，无法监控宿主的其他调用。

读取大文件前可给 CLI 重复传 `--planned-file`，只统计长度。MCP 传 `planned_bytes`。按每个 UTF-8 字节预留一个 token，再加 planned_tokens（例如预计测试输出）。这是保守估计，避免对同一输入重复预留。

MCP 用 task_state 创建快照，用 resume_checkpoint 传回完整 checkpoint，两者互斥。未升档时复用快照，升档时才再次压缩。同一任务有新进展时，应更新 state 并作为新的 task_state 提交。原文和大段日志由调用端保存在外部证据目录，evidence 只放引用。快照校验覆盖状态和已应用档位，能发现意外改动，不能认证来源。仅从可信文件恢复，重新确认当前授权。

```powershell
python hub-engine/engine.py tier-bootstrap --root AgentMemoryHub --platform code --tier light --state-file task.json --checkpoint-out checkpoint.json --json
python hub-engine/engine.py tier-bootstrap --root AgentMemoryHub --platform code --tier light --resume-file checkpoint.json --checkpoint-out checkpoint.json --json
```

输出路径应放在项目外的私有目录，每个任务各用一份。写入完成后同目录原子替换，更新时只允许覆盖本次读取的快照。中断后重新读取上次成功写入的文件。用量未知时不主动裁剪，显式预测需先补齐窗口与用量。
