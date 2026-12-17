# Memory

One line per fact, newest first. Longer notes go in memory/<topic>.md.

- 轻量 Worker 与 0-Token 交付规范：新建配图优先用 `<PROJECT_ROOT>\tools\draft-uploader\render_cards.ps1`（JSON 批量渲染），且启动 Worker 必显式传 `--agent antigravity --model <light-model> --effort medium`；仅推稿或打开发布页时禁启 Worker，直接 1 行调用 `upload_wechat_draft.ps1 -FromMd -ImagesDir -Cover -ExportHtml -Proof`、`upload_xhs_draft.ps1` 或 `open_creator_page.ps1`。
- 2026-12-08 硬件/本地部署“纯 GPU 全装 vs 混合卸载”边界红线与小红书二次编辑蓝链 `#话题` 复检规则已沉淀至 <PROJECT_ROOT>\workspace\lead\style-memory-card.md 第 5 节。
- 2026-12-08 小红书图文联动与纯文本排版、封面与信息卡设计及配图小字事实红线等 3 条去故事化通用准则已沉淀至 <PROJECT_ROOT>\workspace\lead\style-memory-card.md 第 5 节。
- 2026-12-07 小红书配图默认视觉规范已沉淀至 <PROJECT_ROOT>\workspace\lead\style-memory-card.md 第 5 节：1080×1440（3:4）浅冰蓝淡紫渐变底（#E2F4FE→#E8E6FE）+ 悬浮磨砂白卡 + 渐变雾霾蓝胶囊/序号徽章 + 暖珊瑚红强调色。
- 2026-12-07 <PROJECT_ROOT>\workspace\lead\style-memory-card.md 已含人称语感、禁用词红线、四平台字数基线与 2 条通用规则，但第 1 节账号名称/核心定位/受众画像/主力平台目前仍为模板占位项。
