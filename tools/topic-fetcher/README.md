# 低上下文选题批量抓取工具（`topic-fetcher`）

零第三方依赖的 Python 3 只读抓取工具，专为 **选题研究员（`topic-researcher`）** 和 **脚本撰稿人（`scriptwriter`）** 设计：把多源网页、RSS/Atom 订阅或公开 JSON API 一次抓回并提取为紧凑条目，完整落盘到 JSON 缓存，**向模型上下文只吐出严格限长（默认 ≤ 3,800 字符）的结构化摘要**，避免单轮几十次命令行把 150 KB+ 原始 HTML 灌进模型上下文。

---

## 一、常用命令

```powershell
# 1. 抓取单个榜单/网页并打印精简 Markdown 摘要（完整 JSON 自动存 tools/topic-fetcher/cache/）
powershell -ExecutionPolicy Bypass -File .\tools\topic-fetcher\run_fetch.ps1 -Url "https://aihot.news/hot"

# 2. 一次并发抓取多个来源 + Hacker News Top 10
powershell -ExecutionPolicy Bypass -File .\tools\topic-fetcher\run_fetch.ps1 -Url "https://aihot.news/hot","https://simonwillison.net/atom/everything/" -Hn 10 -MaxItems 12

# 3. 从清单文件批量抓取并输出 JSON
powershell -ExecutionPolicy Bypass -File .\tools\topic-fetcher\run_fetch.ps1 -UrlsFile ".\workspace\data\sources.txt" -Json
```

---

## 二、提取策略与低耗设计

1. **多格式自适应**：
   - **RSS / Atom**：自动解析 `<item>` / `<entry>` 的标题、链接、发布时间与摘要。
   - **JSON API**：自动识别常见列表字段并映射时间、热度与摘要。
   - **HTML 页面**：优先解析 Schema.org `application/ld+json`（`ItemList` / `Article`），无 JSON-LD 时才剥离 `<script>`/`<style>`/`<nav>`/`<footer>` 后提取有意义的正文链接与标题。
2. **上下文防爆**：
   - 默认单次抓取体积上限 2 MB、每源最多 15 条、每条简摘 ≤ 140 字、Markdown 标准输出硬性封顶 **3,800 字符**。
   - 完整数据保存在 `tools/topic-fetcher/cache/YYYY-MM-DD-HHMMSS-digest.json`；若后续需要某几条的完整字段，用小脚本按下标只读对应条目，**禁止用 `cat` 或 `read_file` 直接整份打印 raw HTML / 冗长 JSON**。
3. **只读与合规边界**：
   - 仅执行只读 HTTP `GET`；遇到 HTTP 403/404、超时或人机验证/反爬标记（如 Cloudflare/CAPTCHA）立即停止该站抓取并在报告中如实标明错误，绝不绕过。
