# Orca 桌面客户端原生 Bots 配置模板

本目录提供一套已在 **Orca ADE 桌面端**跑通、并经过实测 Token 瘦身优化的 4 角色创作者 Bot 模板，**已脱敏剥离本机路径、账号标识与日常流水账**，可直接复用至你自己的 Orca 环境中。

| 目录 | Bot 名称 | 角色定位 | 独占写入区 |
|---|---|---|---|
| [00-content-lead](00-content-lead) | `总编` | 团队唯一日常入口：6+2 单向派活、一键机械验收、守住两道人工闸口 | `workspace/lead/` |
| [01-topic-researcher](01-topic-researcher) | `选题研究员` | 多平台热点扫描、一手溯源、30 天台账去重与评分表输出 | `workspace/research/` |
| [02-scriptwriter](02-scriptwriter) | `脚本撰稿人` | 口播脚本 / 公众号长文 / 小红书图文 / X 长帖串初稿撰写与自检 | `workspace/script/` |
| [03-distribution-ops](03-distribution-ops) | `分发运营` | 多平台原生草稿改写、3 行原始抽查复盘、商务邮件分拣草稿 | `workspace/distribution/` |

> **安全说明**：本目录故意不包含 `bot.json`（含本机 UUID 与头像 ID）、`AGENTS.md`/`CLAUDE.md`（由 Orca 运行时自动生成）、`.orca/` 状态或个人历史日志。

---

## 一、在 Orca Bots 菜单创建这 4 个 Bot

1. 确保在 Orca 设置中开启 **Settings → Bots → Enable bots**。
2. 先准备好你的本地工作项目目录 `<PROJECT_ROOT>`（把仓库根目录下的 `AGENTS.md`、`subagents/`、`templates/`、`workspace-template/`（改名为 `workspace/`）与 `tools/` 复制进去）。
3. 在 Orca 左侧栏 **Bots → `+` → New bot → Start from scratch** 依次创建 4 个 Bot（`总编`、`选题研究员`、`脚本撰稿人`、`分发运营`）。
4. 将本目录下对应角色的 `SOUL.md`、`MEMORY.md` 与 `memory/*.md` 中的 `<PROJECT_ROOT>` 替换为你的真实本地路径后，写入 `~/.orca/bots/<你的Bot目录>/`（或在首条对话里让对应 Bot 读取 `subagents/*.md` 与 `workspace/lead/style-memory-card.md` 固化）。
5. 点击左侧栏 **Bots → `+` → New group** 建群（如 `内容创作`），把 4 个 Bot 拉进群里，日常只需在群里 `@总编` 统筹即可。

---

## 二、省 90% Token 的 5 条实测配置建议（强烈建议）

根据真实生产会话日志复盘，多 Bot 群聊如果不加限制容易发生“上下文滚雪球 + 跨模型缓存失效 + 浏览器 DOM 撑爆对话 + 派生重活 Worker”，请按以下 5 点配置：

1. **所有 Bot 统一锁定单一固定模型**（尤其是 `总编`、`选题研究员`、`脚本撰稿人`）：在 Orca 模型选择器中为每个 Bot 锁定单一常规模型，避免规划/执行双模型频繁切换导致历史上下文缓存失效。
2. **「总编」不挂载浏览器 MCP，图文渲染/传稿全部脚本化**：保持 4 个 Bot 默认都不挂载 `chrome-devtools` MCP；卡片配图用 [render_cards.ps1](../tools/draft-uploader/render_cards.ps1)（JSON 批量渲染），Markdown 直推公众号/小红书草稿与打开后台页直接调用 [../tools/draft-uploader](../tools/draft-uploader) 的 0-Token 脚本；若确需派生配图渲染 Worker，显式指定轻量模型档位（`--model <light-model> --effort medium`）。
3. **「选题研究员」改用低上下文批量抓取器**：通过 [../tools/topic-fetcher](../tools/topic-fetcher) 抓取榜单与 RSS 并控制单轮搜索/命令次数，避免把 150 KB+ 原始网页灌入上下文。
4. **坚持“一选题一新线程”与 `Item` 状态闭环**：每定稿 1 篇内容（过闸口 ②）、单线程满 12 轮或跨天时，点群顶部 `+ → New thread` 开新线程；派活后及时把 Item 设为 `waiting`、收尾切为 `needs-you`/`done`，避免系统重复唤醒。
5. **调低默认后台自跑任务**：在每个 Bot 的 **Settings** 中按需关闭 **Look around**，并将 **Memory upkeep** 调为低频，避免后台静默消耗配额。
