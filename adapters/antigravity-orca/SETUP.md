# Orca / Antigravity 接入指南（Skills + Subagents + `/schedule`）

本指南说明如何在你的内容创作项目中启用这套改编版「内容创作者多 Agent 团队」，原生适配 **Orca / Antigravity** 的规则发现（`AGENTS.md`）、渐进式加载 Skill（`.agents/skills/`）与 Subagent 机制（`define_subagent` + `invoke_subagent`）。

---

## 第一步：把团队规则与工作区装入你的目标项目

假设本仓库本地路径为 `D:\orca-creator-bot-team\`，你的内容工作项目路径为 `D:\MyCreatorProject\`，在 PowerShell 中执行以下复制命令：

```powershell
$src = "D:\orca-creator-bot-team"
$dst = "D:\MyCreatorProject"

# 1. 复制团队宪法（Antigravity 自动向上级目录发现 AGENTS.md）
Copy-Item "$src\AGENTS.md" "$dst\AGENTS.md" -Force

# 2. 复制渐进式 Skill（Antigravity 自动发现 .agents/skills/*/SKILL.md）
New-Item -ItemType Directory -Force "$dst\.agents\skills" | Out-Null
Copy-Item "$src\skills\creator-content-team" "$dst\.agents\skills\creator-content-team" -Recurse -Force

# 3. 复制共享工作区目录与模板库
Copy-Item "$src\workspace-template" "$dst\workspace" -Recurse -Force
Copy-Item "$src\templates" "$dst\templates" -Recurse -Force
Copy-Item "$src\subagents" "$dst\subagents" -Recurse -Force

# 4. 初始化风格记忆卡与 30 天已发选题台账
Copy-Item "$dst\templates\style-memory-card.md" "$dst\workspace\lead\style-memory-card.md" -Force
"# 最近 30 天已发布选题台账`n`n| 发布日期 | 平台 | 选题标题 | 原文链接/产物路径 |`n|---|---|---|---|" | Set-Content -Encoding UTF8 "$dst\workspace\lead\published-history.md"
```

> **提示**：如果你希望所有项目都能调用该 Skill，也可以把 `creator-content-team` 复制到全局目录 `~/.gemini/config/skills/creator-content-team`。

---

## 第二步：在会话中注册 3 名专员 Subagent（`define_subagent` 参数参考）

在 Orca / Antigravity 中，主会话本身激活 `creator-content-team` Skill 即可扮演 **「内容主管（`content-lead`）」**；或者使用 `define_subagent` 注册以下三名专员后，通过 `invoke_subagent` 并发或串行派活：

### 1. `topic-researcher`（选题研究员）
- **`Name`**：`topic-researcher`
- **`Description`**：`内容团队选题研究员：只读检索 X/小红书/B站/网页热点并做 30 天去重，仅写入 workspace/research/YYYY-MM-DD-任务名.md。`
- **`EnableWriteTools`**：`true`（需要在 `workspace/research/` 写入研究结果）
- **`EnableMCPTools`**：`true`（若接入检索类 MCP）
- **`EnableSubagentTools`**：`false`
- **`SystemPrompt`**：完整复制 [01-topic-researcher.md](../../subagents/01-topic-researcher.md) 中代码块内的提示词

### 2. `scriptwriter`（脚本撰稿人）
- **`Name`**：`scriptwriter`
- **`Description`**：`内容团队脚本撰稿人：基于已确认选题与 style-memory-card.md 撰写口播脚本/长文，附【待核实】清单，仅写入 workspace/script/。`
- **`EnableWriteTools`**：`true`
- **`EnableMCPTools`**：`false`
- **`EnableSubagentTools`**：`false`
- **`SystemPrompt`**：完整复制 [02-scriptwriter.md](../../subagents/02-scriptwriter.md) 中代码块内的提示词

### 3. `distribution-ops`（分发运营）
- **`Name`**：`distribution-ops`
- **`Description`**：`内容团队分发运营：把已定稿件改写为多平台草稿、对 workspace/data/ 导出做 3 行抽查复盘并分拣商务邮件草稿，仅写入 workspace/distribution/。绝不直接发布或发送。`
- **`EnableWriteTools`**：`true`
- **`EnableMCPTools`**：`false`
- **`EnableSubagentTools`**：`false`
- **`SystemPrompt`**：完整复制 [03-distribution-ops.md](../../subagents/03-distribution-ops.md) 中代码块内的提示词

> **冷启动提示**：第一天起跑时，可以先只定义 `topic-researcher` 和 `scriptwriter` 两个专员，跑通“选题 → 闸口 ① 人工拍板 → 写稿 → 闸口 ② 终稿确认”闭环后，再开启 `distribution-ops`。

---

## 第三步：派活与定时调度示范（克制频率）

### 日常调用示例（直接发给主会话 / 内容主管）
```text
请以「内容主管」身份激活 creator-content-team：
我想做一期面向独立开发者的“多 Agent 协作实测”B站视频 + X 长帖串。
请先复述任务并派发 topic-researcher 调研近 14 天热点与竞品切入点，交付后等我过闸口 ① 再写脚本。
```

### 安全定时调度示例（使用 `/schedule`）
遵循 `routine-cost-audit.md` 的频率红线（每日最多 1 次，严禁 15 分钟轮询）：
- **每日 07:30 选题扫描**：`/schedule` 设置为每个工作日 `30 7 * * 1-5`，提示内容主管派 `topic-researcher` 扫描并写入 `workspace/research/`。
- **每周一 09:00 周排期**：`/schedule` 设置为每周一 `0 9 * * 1`，提示内容主管读取 `workspace/research/` 生成周排期表至 `workspace/lead/`。
- **每周五 17:00 周报与成本审计**：`/schedule` 设置为每周五 `0 17 * * 5`，对照 [routine-audit-weekly.md](../../templates/routine-audit-weekly.md) 审计本周所有调度任务采纳率。
