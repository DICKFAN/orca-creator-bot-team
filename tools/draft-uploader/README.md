# 创作者零 Token 草稿箱推送器（Draft Uploader）

通过本地 Python Playwright 直连已登录的常驻 Chrome（`http://127.0.0.1:9333`），**不经过大模型上下文、不传 DOM 快照与截图给 AI**，一键将排版好的图文推送到 **小红书** 或 **微信公众号** 草稿箱。

---

## 一、安全红线（写死在代码中）

1. **纯草稿制，绝不发布**：小红书仅点击 `暂存离开`，微信公众号仅点击 `保存为草稿`；两份脚本均不点击 `发布` / `发表` / `群发`，且支持 `-DryRun` 仅填表不保存。
2. **绝不绕过登录与验证码**：若登录过期或触发扫码/人机校验，脚本会自动把对应 Chrome 标签页置顶并暂停等待你在浏览器中手动处理，不做任何自动绕过。
3. **无损操作现有标签页**：仅新建独立标签页执行上传，绝不关闭你原本打开的浏览器标签或进程。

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
# 推荐：从排版好的 HTML 包推送（自动读取标题、摘要、内联样式与本地插图，并上传封面）
.\tools\draft-uploader\upload_wechat_draft.ps1 `
  -HtmlFile ".\workspace\lead\example-wechat-pack\article.html" `
  -Cover ".\workspace\lead\example-wechat-pack\cover.png" `
  -Proof

# 也支持直接从 Markdown 初稿转换推送：
.\tools\draft-uploader\upload_wechat_draft.ps1 `
  -FromMd ".\workspace\script\2026-01-01-example-wechat.md" `
  -TitleIndex 3 `
  -Cover ".\workspace\lead\example-wechat-pack\cover.png"
```

- **自动完成**：复用已登录的 `mp.weixin.qq.com` 会话 `token` → 打开新图文编辑器 → 自动关闭新手引导气泡 → 填入标题、摘要 → 注入微信兼容富文本 HTML → 逐张将正文内本地插图通过编辑器工具栏上传至 `mmbiz.qpic.cn` 图床（校验无 `file://` 与锚点残留）→ 上传并确认裁剪封面图 → 点击 `保存为草稿` → 跳转草稿箱列表并保存截图存证。

---

## 五、总编 / 创作者日常协作约定

- 总编不挂载浏览器 MCP，定稿后可直接在终端运行上述 1 行命令（**0 Token**），或让总编代为执行该 1 行脚本（仅耗 1 步调用，不再反复向大模型发送网页快照）。
