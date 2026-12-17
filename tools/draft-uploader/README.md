# 创作者零 Token 草稿箱推送与配图渲染工具（Draft Uploader）

通过本地 Python Playwright 直连已登录的常驻 Chrome（`http://127.0.0.1:9333`），**不经过大模型上下文、不传 DOM 快照与截图给 AI**，提供四项零/低 Token 本地能力：
- 一键推送 **小红书** 图文至草稿箱（含蓝链 `#话题`）；
- 一键推送 **微信公众号** 长图文至草稿箱（原生支持 `-FromMd` 转微信内联 CSS HTML、上传插图与封面）；
- 声明式 **JSON 批量渲染配图 PNG**（`render_cards.ps1`）；
- **0-Token 一键打开** 小红书 / 公众号创作者后台（`open_creator_page.ps1` 及双击 `.cmd`）。

---

## 一、安全红线（写死在代码中）

1. **纯草稿制，绝不发布**：小红书仅点击 `暂存离开`，微信公众号仅点击 `保存为草稿`；两份脚本均不点击 `发布` / `发表` / `群发`，且支持 `-DryRun` 仅填表不保存。
2. **绝不绕过登录与验证码**：若登录过期或触发扫码/人机校验，脚本会自动把对应 Chrome 标签页置顶并暂停等待你在浏览器中手动处理，不做任何自动绕过。
3. **无损操作现有标签页**：仅新建或前置目标标签页，绝不关闭你原本打开的浏览器标签或进程。

---

## 二、前置条件

1. 安装 Python Playwright 依赖并确保本机已安装 Chrome：
   ```powershell
   pip install playwright
   ```
2. 运行本目录提供的常驻浏览器启动脚本（如已打开则跳过）：
   [launch_creator_chrome.cmd](launch_creator_chrome.cmd)
3. 在该 Chrome 窗口中保持小红书创作平台 / 微信公众号后台登录状态（或加上 `-AutoLaunch` 参数由脚本自动拉起浏览器）。

---

## 三、小红书草稿箱一键推送

```powershell
# 从 Markdown 初稿自动提取标题、正文、#话题，并上传指定目录下的 PNG 配图
.\tools\draft-uploader\upload_xhs_draft.ps1 `
  -FromMd ".\workspace\script\2026-01-01-example-xhs.md" `
  -TitleIndex 2 `
  -ImagesDir ".\workspace\lead\example-xhs-cards" `
  -Proof
```

- **自动完成**：上传全部配图 → 填入 `≤20` 字标题 → 注入干净正文（空白行无 `\t`） → 逐个输入 `#话题` 并点选下拉联想转为**可点击蓝链**（核对 `[话题]#` 数量）→ 点击 `暂存离开` → 保存截图存证到 `tools/draft-uploader/proofs/`。
- **常用参数**：`-DryRun`（仅填完供预览不保存）、`-KeepTab`（完成后保留标签页）、`-Title` / `-Tags` 覆盖 Markdown 提取内容。

---

## 四、微信公众号草稿箱一键推送

```powershell
# 方式 A：从排版好的 HTML 包推送（自动读取标题、摘要、内联样式与本地插图，并上传封面）
.\tools\draft-uploader\upload_wechat_draft.ps1 `
  -HtmlFile ".\workspace\lead\example-wechat-pack\article.html" `
  -Cover ".\workspace\lead\example-wechat-pack\cover.png" `
  -Proof

# 方式 B：直接从 Markdown 初稿转换推送（自动渲染表格/列表、嵌入目录配图、探测封面并导出预览 HTML）
.\tools\draft-uploader\upload_wechat_draft.ps1 `
  -FromMd ".\workspace\script\2026-01-01-example-wechat.md" `
  -ImagesDir ".\workspace\lead\example-wechat-pack" `
  -StripVerifyTags `
  -ExportHtml ".\workspace\lead\example-wechat-pack\wechat-article.html" `
  -Proof
```

- **自动完成**：复用已登录的 `mp.weixin.qq.com` 会话 `token` → 打开新图文编辑器 → 自动关闭新手引导气泡 → 填入标题、摘要 → 注入微信兼容富文本 HTML（原生支持 Markdown 表格、列表卡片、小节配色与自动插图） → 逐张将正文内本地插图通过编辑器工具栏上传至 `mmbiz.qpic.cn` 图床（校验无 `file://` 与锚点残留）→ 上传并确认裁剪封面图 → 点击 `保存为草稿` → 跳转草稿箱列表并保存截图存证。
- **离线预渲染**：加上 `-RenderOnly -ExportHtml <路径>` 可在**不连 Chrome、不推草稿**的情况下预先导出可复制预览 HTML 并核对插图与表格。

---

## 五、JSON 驱动批量卡片渲染器（替代手写画图脚本）

```powershell
# 查看标准 JSON 规格示例（支持 cover / compare / bars / alerts / checklist 五种版式，xhs / wechat_cover / wechat_card 三种预设尺寸）
.\tools\draft-uploader\render_cards.ps1 -ExampleSpec

# 批量渲染整套配图 PNG（自动校对尺寸与溢出检测）
.\tools\draft-uploader\render_cards.ps1 `
  -Spec ".\workspace\lead\example-pack\cards-spec.json" `
  -OutDir ".\workspace\lead\example-cards" `
  -Json
```

---

## 六、0-Token 一键打开创作者平台页面

无需唤醒任何大模型，直接双击快捷方式或运行 1 行命令即可拉起常驻 Chrome 并置顶/打开对应后台：

- 双击：[打开小红书发布页.cmd](打开小红书发布页.cmd) / [打开公众号后台.cmd](打开公众号后台.cmd)
- 命令行：
```powershell
.\tools\draft-uploader\open_creator_page.ps1 -Platform xhs   # 可选 xhs / wechat / both
```

---

## 七、总编 / 创作者日常协作约定

- 总编不挂载浏览器 MCP，定稿后可直接在终端运行上述 1 行命令（**0 Token**），或让总编直接 1 行调用脚本执行（不再另起高阶 Worker，也不反复向大模型发送网页快照）。
