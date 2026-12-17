# Orca Bots Token 消耗统计工具

本地零第三方依赖的 Python 3 统计工具，专用于精确核算 **Orca Bots**（底层运行于 Antigravity）在各会话、各日期、各运行类型下的真实 Token 消耗。

---

## 一、快速上手

在 PowerShell 中进入本目录（或在项目根目录直接调用）：

```powershell
# 1. 默认查看全部时间所有 Bot 的统计（含汇总、类型拆分、每日明细、会话明细）
.\tools\bot-token-stats\run_stats.ps1

# 2. 只看今天（最近 1 个自然日）的消耗
.\tools\bot-token-stats\run_stats.ps1 -Days 1

# 3. 查看近 7 天汇总，并按模型拆解
.\tools\bot-token-stats\run_stats.ps1 -Days 7 -ByModel

# 4. 只看指定 Bot（支持逗号分隔多个）
.\tools\bot-token-stats\run_stats.ps1 -Bot 总编,选题研究员

# 5. 一并查看普通工作区会话（非 Bot）
.\tools\bot-token-stats\run_stats.ps1 -All

# 6. 导出 Markdown 报告与 Excel 友好的 UTF-8 BOM CSV 明细
.\tools\bot-token-stats\run_stats.ps1 -ExportMd -ExportCsv

# 7. 若需剔除 Bot 派出的 Worker 会话，或强制离线不调 orca CLI
.\tools\bot-token-stats\run_stats.ps1 -ExcludeWorkers
.\tools\bot-token-stats\run_stats.ps1 -NoOrcaCli
```

也可直接调用 Python 脚本（完整参数支持 `--since YYYY-MM-DD`、`--until YYYY-MM-DD`、`--no-sessions`、`--exclude-workers`、`--no-orca-cli`、`--json` 及自定义路径）：

```powershell
python .\tools\bot-token-stats\bot_token_stats.py --days 7 --export-md
```

---

## 二、Token 指标口径说明

从底层 `transcript.jsonl` 每次模型调用记录中按本地时间精确累计：

| 指标列 | 原始字段 | 含义说明 |
|---|---|---|
| **新增输入** | `input_tokens` | 本步新增、未命中缓存的输入 Token（首次系统提示词、工具返回、用户新消息等） |
| **缓存读取** | `cache_read_tokens` | 命中上下文缓存的历史前缀 Token；单步完整上下文 = `新增输入 + 缓存读取` |
| **输出** | `output_tokens` | 模型本步生成内容（回复与工具调用指令）消耗的 Token |
| **总计 Token** | 三者相加 | `新增输入 + 缓存读取 + 输出` |

> 说明：长群聊或长会话不断追加工具输出时，`缓存读取`会逐轮滚雪球增长；当单次会话占比过高时，可新开群聊线程或在原生会话中使用 `/compact` 压缩上下文。

---

## 三、数据源与 Bot 归属逻辑

Orca 运行的 Antigravity Bot 会将日志保存在**两处本地目录**，脚本会同时扫描并按 `conversation_id` 自动去重（单只扫一处会漏掉一半以上的真实消耗）：

1. `~/.gemini/antigravity-cli/brain/<会话ID>/.system_generated/logs/transcript.jsonl`
2. `%APPDATA%\orca\agy-sessions\<会话目录>\brain/<会话ID>/.system_generated/logs/transcript.jsonl`

**Bot 归属与分类规则**：
1. 从 `~/.orca/bots/*/bot.json` 读取所有已注册 Bot 的名称与目录；
2. 以只读模式（`?mode=ro`，异常时回退 `cache/conversation_metadata.json`）读取 `conversation_summaries.db` 获取每个会话的 `workspace_uris`（缺省时自动沿父子会话继承）；
3. 优先按主工作区路径精确匹配 Bot；对后台定时任务（如凌晨 3 点的 `Memory upkeep` 处于 `acp-tool-free` 临时目录）及无元数据会话，解析首条输入中的 `orca orchestration send --to "bot:..."`、共享群聊身份提示及 `.orca/bots/<folder>` 路径进行精确归类；
4. **自动识别 Bot 派出的 Worker（`派生Worker`）**：两级归因——① 离线解析 Bot 自身日志（仅限主工作区属于已注册 Bot 的日志）派发的 `task_*` ID 与 Worker 首条提示中的 `Your task ID is:` 精确关联（即使跨天也可识别）；② 若仍未匹配且未传 `--no-orca-cli`，再按需通过 `orca bot chats --bot <name> --all --json` 校验 `coordinator's Orca session ID`；加 `--exclude-workers` / `-ExcludeWorkers` 可将派生 Worker 排除出 Bot 汇总；
5. 按触发方式将 Bot 会话自动拆分为：`群聊/派单`、`派生Worker`、`Home Chat`、`日常对话`、`首次初始化`、`后台维护`。

---

## 四、配合每周五成本审计（Weekly Cost Audit）

每周五配合 [routine-audit-weekly.md](../../templates/routine-audit-weekly.md) 做定时任务与成本审计时，执行：

```powershell
.\tools\bot-token-stats\run_stats.ps1 -Days 7 -ByModel -ExportMd
```

生成的报告默认保存在 `tools/bot-token-stats/reports/YYYY-MM-DD-bot-token-report.md`，可直接对照报告中的「按 Bot × 会话类型拆分」与「按日期汇总」两张表核查 `后台维护`（如 `Look around` / `Memory upkeep`）、`派生Worker` 与高频群聊占比，决定是否降频或拆新线程。
