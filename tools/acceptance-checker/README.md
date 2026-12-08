# 交付物一键机械验收工具（Acceptance Checker）

为「总编」定制的零依赖本地验收脚本，用 **1 条命令（约 500 Token 输出）** 替代多轮零碎命令，完成 [acceptance-checklist.md](../../templates/acceptance-checklist.md) 中的全部机械核验。

---

## 一、快速使用

在仓库/项目根目录下执行：

```powershell
# 自动识别类型与平台（总编验收标准调用）
powershell -ExecutionPolicy Bypass -File .\tools\acceptance-checker\run_check.ps1 -Path ".\workspace\script\2026-01-01-example-xhs.md"

# 校验选题研究表（含来源 URL、发布时间与 30 天台账去重比对）
.\tools\acceptance-checker\run_check.ps1 -Path ".\workspace\research\2026-01-01-example-topics.md"

# 输出结构化 JSON（或使用 -Strict 将 WARN 也置为非零退出码）
.\tools\acceptance-checker\run_check.ps1 -Path ".\workspace\script\2026-01-01-example-wechat.md" -Json
```

---

## 二、覆盖的机械检查项

1. **文件落盘与写隔离**：核对 `YYYY-MM-DD-*.md` 命名、是否在合法角色目录下（禁止写入 `workspace/data/`），并汇报 `data/` 现存文件数。
2. **正文提取与平台基线**：优先截取 `<!-- 正文开始 -->` 至 `<!-- 正文结束 -->`（排除自检/待核实附表），核对去空白与 Markdown 符号后的纯文本字数是否命中 [style-memory-card.md](../../workspace-template/lead/style-memory-card.md) 第 4 节基线；对脚本类额外核对 5 个备选标题与 2 个封面文案（小红书强制检查标题 `≤20` 字）。
3. **禁用词 0 命中**：动态读取风格记忆卡第 3 节（空洞开头、互联网黑话、模板收尾、平台违禁词），仅扫描可发布正文与标题封面，避免文末自检记录误报。
4. **内部残留扫描**：检查正文及标题中是否残留 `TODO` / `FIXME` / `XXX` / `TBD` 或内部角色代号。
5. **`【待核实】` 与一手来源**：统计 `【待核实】` 标注位置与汇总清单，统计去重后的一手 `http(s)://` 链接数与域名数。
6. **排版红线**：检测空白行是否误夹带制表符 `\t`。
7. **角色专属校验**：
   - `research`：逐行检查候选表格是否带一手链接与发布时间，并与 [published-history.md](../../workspace-template/lead/published-history.md) 近 30 天记录做相似度交叉比对。
   - `distribution`：检查各平台字数标注、数据复盘抽查记录与商务邮件留白防护。

---

## 三、返回码约定

- `0`：`PASS` 或 `WARN`（全部红线通过；`WARN` 需人工关注提醒项）
- `2`：`FAIL`（或加 `-Strict` 时出现 `WARN`），存在禁用词命中、内部残留、缺来源、标题超字数或越权写入等硬伤，应退回专员修正。
