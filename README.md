# Orca Creator Bot Team — 内容创作者多 Agent 团队与零 Token 工具套件

面向 **Orca ADE / Antigravity / Claude Code / Cursor** 的本地多 Agent 内容创作者协作套件：以 **「1 位总编 + 3 位专员」** 为核心架构，融入 **验证即交付、写隔离、两道人工闸口、去故事化记忆沉淀** 规则，并配套 **3 套零 Token 本地工程脚本**（一键机械验收、多 Bot Token 统计、小红书/公众号草稿箱推送）。

---

## 一、团队协作架构

```mermaid
flowchart LR
    U["创作者 / 老板<br/>（闸口① 选题确认 · 闸口② 终稿确认）"] --> L["总编 Content Lead<br/>独占写 workspace/lead/"]
    L -->|6+2 单向派活| R["选题研究员 Topic Researcher<br/>独占写 workspace/research/"]
    L -->|6+2 单向派活| S["脚本撰稿人 Scriptwriter<br/>独占写 workspace/script/"]
    L -->|6+2 单向派活| D["分发运营 Distribution Ops<br/>独占写 workspace/distribution/"]
    R -->|run_check.ps1 机械验收| L
    S -->|run_check.ps1 机械验收| L
    D -->|run_check.ps1 机械验收| L
    L -->|草稿定稿| U
    U -->|0 Token 本地脚本| P["Playwright 草稿箱推送<br/>小红书 / 微信公众号（仅存草稿）"]
```

- **单入口总编**：日常只对接「总编」，专员之间禁止横向群聊，所有派活严格写清 `6+2` 要素（含显式传入 `style-memory-card.md` 路径），专员按 `4+1` 格式附可核验证据回报。
- **严格写隔离**：每个角色只写自己的工作区子目录，下游只读上游，原始导入区 `workspace/data/` 绝对只读。
- **两道人工闸口 + 纯草稿制**：任何 Agent **只输出草稿或建议清单**，绝不代发帖子、评论、点赞、回复商务邮件或承诺报价档期。

---

## 二、仓库目录结构

| 目录 / 文件 | 说明 |
|---|---|
| [AGENTS.md](AGENTS.md) | 团队最高优先级规则宪法（职责边界、验证即交付、写隔离、去故事化纠错四步法、调度成本红线） |
| [orca-bots/](orca-bots/README.md) | 4 个 Orca 桌面原生 Bot 脱敏模板（`SOUL.md`、`MEMORY.md` 与长期规则文件） |
| [skills/](skills/creator-content-team/SKILL.md) | 4 个即装即用的 Agent Skills（总控 [creator-content-team](skills/creator-content-team/SKILL.md) 及 3 位专员独立 Skill） |
| [subagents/](subagents/00-content-lead.md) | 升级版 7+2 结构提示词（[00-content-lead](subagents/00-content-lead.md)、[01-topic-researcher](subagents/01-topic-researcher.md)、[02-scriptwriter](subagents/02-scriptwriter.md)、[03-distribution-ops](subagents/03-distribution-ops.md)） |
| [templates/](templates/handoff.md) | 6 份工程协作模板（[派活](templates/handoff.md)、[回报](templates/report.md)、[提示词骨架](templates/prompt-skeleton.md)、[验收清单](templates/acceptance-checklist.md)、[风格记忆卡](templates/style-memory-card.md)、[周五成本审计](templates/routine-audit-weekly.md)） |
| [adapters/](adapters/antigravity-orca/SETUP.md) | 多平台开箱适配：[Orca / Antigravity](adapters/antigravity-orca/SETUP.md) · [Claude Code](adapters/claude-code/content-lead.md) · [Cursor](adapters/cursor/creator-team-core.mdc) |
| [workspace-template/](workspace-template/README.md) | 本地共享工作区空模板（含预设通用规则的 `style-memory-card.md` 与空 `published-history.md` 台账） |
| [tools/acceptance-checker/](tools/acceptance-checker/README.md) | **一键机械验收脚本**：1 条命令完成字数、标题上限、禁用词 0 命中、内部残留、URL 来源与 30 天去重核查 |
| [tools/bot-token-stats/](tools/bot-token-stats/README.md) | **Bot Token 消耗统计脚本**：自动扫描多处本地会话日志，按 Bot / 日期 / 会话类型 / 模型精准汇总并导出 MD/CSV |
| [tools/draft-uploader/](tools/draft-uploader/README.md) | **0 Token 草稿箱推送器**：Playwright 直连常驻 Chrome（`127.0.0.1:9333`）存小红书与公众号草稿（含蓝链 `#话题` 与微信图床上传） |

---

## 三、3 分钟快速上手

### 1. 初始化你的工作区
```powershell
# 克隆本仓库
git clone https://github.com/DICKFAN/orca-creator-bot-team.git
cd orca-creator-bot-team

# 复制空工作区模板为你的实际工作区（workspace/ 已被 .gitignore 忽略，不会误传隐私）
Copy-Item .\workspace-template .\workspace -Recurse -Force
```
打开 `workspace\lead\style-memory-card.md` 填写第 1 节（账号名称、定位、受众、主力平台）。

### 2. 按你使用的工具接入角色
- **Orca 桌面端原生 Bots**：按 [orca-bots/README.md](orca-bots/README.md) 在 Bots 菜单创建 4 个 Bot 并填入模板配置，建群 `@总编` 调度。
- **Antigravity / Orca 对话 Skills**：将 `skills\creator-*` 复制到 `~/.gemini/config/skills/`（全局）或项目 `.agents\skills\`，按 [adapters/antigravity-orca/SETUP.md](adapters/antigravity-orca/SETUP.md) 使用。
- **Claude Code / Cursor**：分别复制 [adapters/claude-code](adapters/claude-code/content-lead.md) 至 `.claude/agents/` 或 [adapters/cursor](adapters/cursor/creator-team-core.mdc) 至 `.cursor/rules/`。

### 3. 日常配合 3 套零 Token 本地工具
```powershell
# ① 一键机械验收专员交稿（1 条命令替代多轮碎查）
.\tools\acceptance-checker\run_check.ps1 -Path ".\workspace\script\2026-01-01-example-xhs.md"

# ② 统计各 Bot 真实 Token 消耗（支持 -Days 1 / -Days 7 / -ExportMd / -ExportCsv）
.\tools\bot-token-stats\run_stats.ps1 -Days 7 -ByModel

# ③ 0 Token 存入小红书 / 微信公众号草稿箱（仅存草稿，绝不发布）
.\tools\draft-uploader\launch_creator_chrome.cmd
.\tools\draft-uploader\upload_xhs_draft.ps1 -FromMd ".\workspace\script\2026-01-01-example-xhs.md" -TitleIndex 2 -ImagesDir ".\workspace\lead\cards" -Proof
.\tools\draft-uploader\upload_wechat_draft.ps1 -HtmlFile ".\workspace\lead\pack\article.html" -Cover ".\workspace\lead\pack\cover.png" -Proof
```

---

## 四、实战总结：如何把团队 Token 消耗压低 90%+

来自真实多 Bot 生产环境日志的成本复盘与工程防线（已固化进 `orca-bots/00-content-lead/SOUL.md`）：

1. **一选题一新会话 + 满 5 轮 `/compact`**：长群聊不断叠加工具输出会把上下文推高到数十万 Token，导致每句话都重读海量历史；状态已落盘 `workspace/lead/`，按篇开新聊可直接砍掉 **~75%** 重复消耗。
2. **总编不挂载浏览器 MCP，网页传稿全部脚本化**：让大模型用浏览器 MCP 逐页点击与截屏会迅速撑爆上下文；改用 [tools/draft-uploader](tools/draft-uploader/README.md) 本地 Playwright 直连常驻浏览器，传稿近乎 **0 Token**。
3. **总编锁定单一固定模型**：避免在规划与执行两种模型档位之间频繁切换导致上下文缓存失效、重复按全额未缓存输入计费。
4. **机械验收脚本化**：用 [tools/acceptance-checker](tools/acceptance-checker/README.md) 1 条命令完成字数、禁用词、残留、URL 与去重检查，避免多轮碎命令往返。

---

## 五、安全与合规红线

- **人工拍板不可替代**：选题确认（闸口 ①）与终稿确认（闸口 ②）必须由创作者本人拍板；工具与 Agent 永不自动点击「发布」「发表」「群发」或外发邮件。
- **绝不绕过认证与反爬**：若平台要求登录、扫码或人机验证，[draft-uploader](tools/draft-uploader/README.md) 只会将可见浏览器窗口置顶并等待人工操作，不做任何绕过。

---

## 六、致谢与来源

- 本项目的角色分层与基础协作框架改编自 [doublesq97-ui/bot-team-playbook](https://github.com/doublesq97-ui/bot-team-playbook)（向开源作者致谢）。
- 验证闭环、去故事化记忆治理与定时任务成本审计方法论吸收并工程化落地自 **Grok Bot Field Notes** 实战原则。

---

## License

[MIT](LICENSE)
