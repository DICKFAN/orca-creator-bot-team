#!/usr/bin/env python3
"""Open Xiaohongshu / WeChat Creator Platform in the resident CDP Chrome (0-Token)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from playwright.sync_api import sync_playwright

from common import DEFAULT_CDP_URL, ensure_cdp_online

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


PLATFORM_TARGETS: dict[str, dict[str, str]] = {
    "xhs": {
        "label": "小红书创作平台（图文发布页）",
        "domain": "creator.xiaohongshu.com",
        "url": "https://creator.xiaohongshu.com/publish/publish?from=menu&target=image",
    },
    "wechat": {
        "label": "微信公众号后台",
        "domain": "mp.weixin.qq.com",
        "url": "https://mp.weixin.qq.com/",
    },
}


def open_creator_pages(
    platform: str = "xhs",
    cdp_url: str = DEFAULT_CDP_URL,
    new_tab: bool = False,
) -> dict[str, Any]:
    ensure_cdp_online(cdp_url=cdp_url, auto_launch=True)

    targets = ["xhs", "wechat"] if platform == "both" else [platform]
    opened: list[dict[str, str]] = []

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()

        for key in targets:
            spec = PLATFORM_TARGETS[key]
            existing_page = None
            if not new_tab:
                for pg in context.pages:
                    if spec["domain"] in (pg.url or ""):
                        existing_page = pg
                        break

            if existing_page is not None:
                try:
                    existing_page.bring_to_front()
                except Exception:
                    pass
                opened.append(
                    {
                        "platform": key,
                        "label": spec["label"],
                        "action": "focused-existing",
                        "url": existing_page.url or spec["url"],
                    }
                )
            else:
                pg = context.new_page()
                pg.goto(spec["url"], wait_until="domcontentloaded")
                try:
                    pg.bring_to_front()
                except Exception:
                    pass
                opened.append(
                    {
                        "platform": key,
                        "label": spec["label"],
                        "action": "opened-new-tab",
                        "url": pg.url or spec["url"],
                    }
                )

    return {
        "ok": True,
        "cdp_url": cdp_url,
        "opened": opened,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="0-Token 一键拉起常驻 Chrome 并打开/置顶小红书或微信公众号创作者页面。"
    )
    parser.add_argument(
        "--platform",
        choices=("xhs", "wechat", "both"),
        default="xhs",
        help="目标平台：xhs（小红书发布页）/ wechat（公众号后台）/ both（两者都打开）",
    )
    parser.add_argument("--cdp-url", default=DEFAULT_CDP_URL, help="Chrome CDP 地址")
    parser.add_argument(
        "--new-tab",
        action="store_true",
        help="即使已有同域名标签页也强制新建标签页",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    res = open_creator_pages(
        platform=args.platform,
        cdp_url=args.cdp_url,
        new_tab=args.new_tab,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("=== 创作者平台页面已就绪 ===")
        for item in res["opened"]:
            act = "已置顶已有标签" if item["action"] == "focused-existing" else "已打开新标签"
            print(f"- {item['label']} ({act}): {item['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
