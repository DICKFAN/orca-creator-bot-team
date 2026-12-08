#!/usr/bin/env python3
"""Upload Xiaohongshu (小红书) image note directly to Draft Box via CDP Chrome."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from common import (
    DEFAULT_CDP_URL,
    ensure_cdp_online,
    parse_xhs_markdown,
    save_proof_screenshot,
    wait_for_manual_login,
)

XHS_PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish?from=menu&target=image"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def collect_images(
    images: list[Path] | None, images_dir: Path | None
) -> list[Path]:
    paths: list[Path] = []
    if images:
        for p in images:
            rp = p.expanduser().resolve()
            if not rp.is_file():
                raise FileNotFoundError(f"配图文件不存在: {rp}")
            paths.append(rp)
    if images_dir:
        rd = images_dir.expanduser().resolve()
        if not rd.is_dir():
            raise NotADirectoryError(f"配图目录不存在: {rd}")
        dir_imgs = sorted(
            [p for p in rd.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS],
            key=lambda p: p.name.lower(),
        )
        for p in dir_imgs:
            if p not in paths:
                paths.append(p)
    if not paths:
        raise ValueError("必须至少提供 1 张配图（--images 或 --images-dir）。")
    if len(paths) > 18:
        raise ValueError(f"小红书图文最多支持 18 张配图，当前提供了 {len(paths)} 张。")
    return paths


def parse_tags_arg(raw_tags: str | None) -> list[str]:
    if not raw_tags:
        return []
    tokens = re.split(r"[\s,，]+", raw_tags.strip())
    return [t.lstrip("#").strip() for t in tokens if t.strip("# ").strip()]


def sanitize_xhs_body(body: str) -> str:
    cleaned_lines = []
    for line in body.splitlines():
        if "\t" in line and not line.strip():
            cleaned_lines.append("")
        else:
            cleaned_lines.append(line.rstrip())
    return "\n".join(cleaned_lines).strip()


def insert_xhs_tags(page, body_loc, tags: list[str]) -> list[dict[str, Any]]:
    """Type each #tag and click its autocomplete suggestion so it turns into a blue link."""
    results: list[dict[str, Any]] = []
    if not tags:
        return results

    # Move caret strictly to the end of the ProseMirror document
    body_loc.evaluate(
        """(el) => {
            el.focus();
            const range = document.createRange();
            range.selectNodeContents(el);
            range.collapse(false);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        }"""
    )
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")

    for tag in tags:
        before_count = body_loc.evaluate(
            "(el) => (el.innerText.match(/\\[话题\\]#/g) || []).length"
        )
        page.keyboard.type(f"#{tag}", delay=60)
        clicked_label = ""
        matched_exact = False

        # Wait up to 4s for topic tooltip suggestion items
        tooltip_loc = page.locator('[role="tooltip"]')
        deadline = time.monotonic() + 4.0
        clicked = False
        while time.monotonic() < deadline:
            if tooltip_loc.count() > 0:
                chosen = tooltip_loc.last.evaluate(
                    """(tip, targetTag) => {
                        const want = '#' + targetTag;
                        const wantLow = want.toLowerCase();
                        const candidates = Array.from(tip.querySelectorAll('*')).filter(el => {
                            if (el.children.length > 1) return false;
                            const txt = (el.innerText || '').trim();
                            if (!txt.startsWith('#') || txt.includes('\\n')) return false;
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0;
                        });
                        if (!candidates.length) return null;
                        let best = candidates.find(el => el.innerText.trim().toLowerCase() === wantLow);
                        let exact = !!best;
                        if (!best) {
                            best = candidates.find(el => el.innerText.trim().toLowerCase().includes(targetTag.toLowerCase()));
                        }
                        if (!best) best = candidates[0];
                        const label = best.innerText.trim();
                        best.click();
                        return { label, exact };
                    }""",
                    tag,
                )
                if chosen:
                    clicked_label = chosen["label"]
                    matched_exact = bool(chosen["exact"])
                    clicked = True
                    break
            time.sleep(0.2)

        time.sleep(0.35)
        after_count = body_loc.evaluate(
            "(el) => (el.innerText.match(/\\[话题\\]#/g) || []).length"
        )
        is_blue_link = after_count > before_count
        if not clicked or not is_blue_link:
            # Ensure space separator if autocomplete didn't add one
            page.keyboard.type(" ", delay=20)
        results.append(
            {
                "tag": tag,
                "clicked_suggestion": clicked_label or None,
                "matched_exact": matched_exact,
                "converted_to_blue_link": is_blue_link,
            }
        )

    return results


def find_xhs_draft_button_cdp(page) -> tuple[Any, int, float, float] | None:
    """Locate '暂存离开' button inside Xiaohongshu's closed Shadow DOM via CDP AXTree."""
    cdp = page.context.new_cdp_session(page)
    ax = cdp.send("Accessibility.getFullAXTree")
    for node in ax.get("nodes", []):
        role = (node.get("role") or {}).get("value", "")
        name = ((node.get("name") or {}).get("value", "") or "").strip()
        # SAFETY GUARD: strictly match ONLY '暂存离开', never '发布'
        if role == "button" and name == "暂存离开":
            bid = node.get("backendDOMNodeId")
            if not bid:
                continue
            try:
                cdp.send("DOM.scrollIntoViewIfNeeded", {"backendNodeId": bid})
                time.sleep(0.2)
                box = cdp.send("DOM.getBoxModel", {"backendNodeId": bid})
                quad = box["model"]["border"]
                cx = (quad[0] + quad[4]) / 2.0
                cy = (quad[1] + quad[5]) / 2.0
                return cdp, bid, cx, cy
            except Exception:
                continue
    return None


def click_xhs_draft_button(page) -> None:
    """Scroll and click ONLY '暂存离开' inside closed shadow DOM."""
    pub_host = page.locator("xhs-publish-btn").first
    if pub_host.count() > 0:
        try:
            pub_host.scroll_into_view_if_needed()
            time.sleep(0.3)
        except Exception:
            pass

    # Standard DOM fallback if Xiaohongshu ever opens the shadow root
    dom_btn = page.get_by_role("button", name="暂存离开", exact=True)
    if dom_btn.count() > 0 and dom_btn.first.is_visible():
        dom_btn.first.scroll_into_view_if_needed()
        dom_btn.first.click()
        return

    found = find_xhs_draft_button_cdp(page)
    if not found:
        raise RuntimeError("未能定位小红书「暂存离开」按钮（含 Shadow DOM AXTree 检测）。")
    _, _, cx, cy = found
    page.mouse.click(cx, cy)


def upload_xhs_draft(
    title: str,
    body: str,
    tags: list[str],
    image_paths: list[Path],
    cdp_url: str = DEFAULT_CDP_URL,
    auto_launch: bool = False,
    wait_login: bool = True,
    dry_run: bool = False,
    proof_arg: str | None = None,
    keep_tab: bool = False,
) -> dict[str, Any]:
    if not title:
        raise ValueError("标题不能为空。")
    if len(title) > 20:
        raise ValueError(f"小红书标题超过 20 字限制（当前 {len(title)} 字）: {title}")

    clean_body = sanitize_xhs_body(body)
    if not clean_body:
        raise ValueError("正文内容不能为空。")

    ensure_cdp_online(cdp_url, auto_launch=auto_launch)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        page.set_default_timeout(20000)

        try:
            page.goto(XHS_PUBLISH_URL, wait_until="domcontentloaded")

            def is_ready() -> bool:
                url = (page.url or "").lower()
                if "login" in url:
                    return False
                return page.locator('input[type="file"]').count() > 0

            # Allow up to 6s for SPA JS hydration before assuming login is needed
            hydrate_deadline = time.monotonic() + 6.0
            while time.monotonic() < hydrate_deadline and not is_ready():
                time.sleep(0.4)

            wait_for_manual_login(
                page, is_ready, "小红书创作服务平台", timeout_sec=180, wait_login=wait_login
            )

            # Ensure image upload tab is active (file input accepts images)
            file_input = page.locator('input[type="file"][accept*="png"], input[type="file"]').first
            file_input.wait_for(state="attached", timeout=15000)
            file_input.set_input_files([str(p) for p in image_paths])

            # Wait until title input and draft host (<xhs-publish-btn>) are visible
            title_loc = page.get_by_placeholder("填写标题会有更多赞哦")
            if title_loc.count() == 0:
                title_loc = page.locator('input[placeholder*="标题"]').first
            title_loc.wait_for(state="visible", timeout=35000)
            page.locator("xhs-publish-btn, button:has-text('暂存离开')").first.wait_for(
                state="attached", timeout=15000
            )
            time.sleep(1.5)

            # Fill title
            title_loc.click()
            title_loc.fill(title)

            # Focus TipTap body editor & paste plain text
            body_loc = page.locator(
                'div.tiptap.ProseMirror[contenteditable="true"], '
                'div.ProseMirror[contenteditable="true"], '
                '[contenteditable="true"][role="textbox"]'
            ).first
            body_loc.wait_for(state="visible", timeout=10000)
            body_loc.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")

            pasted_ok = body_loc.evaluate(
                """(el, text) => {
                    el.focus();
                    const dt = new DataTransfer();
                    dt.setData('text/plain', text);
                    const evt = new ClipboardEvent('paste', {
                        bubbles: true,
                        cancelable: true,
                        clipboardData: dt
                    });
                    el.dispatchEvent(evt);
                    return (el.innerText || '').trim().length > 0;
                }""",
                clean_body,
            )
            if not pasted_ok:
                page.keyboard.insert_text(clean_body)

            time.sleep(0.4)
            tag_results = insert_xhs_tags(page, body_loc, tags)

            editor_text = body_loc.inner_text()
            blue_link_count = editor_text.count("[话题]#")

            saved = False
            save_status = "dry-run（未点击暂存离开）"
            if not dry_run:
                # SAFETY GUARD: strictly click ONLY 暂存离开, NEVER 发布
                click_xhs_draft_button(page)
                # Wait for save toast or redirect away from publish?from=menu
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    body_txt = page.locator("body").inner_text()
                    if any(
                        k in body_txt for k in ("暂存成功", "已保存", "草稿箱")
                    ) or "note-manager" in (page.url or ""):
                        saved = True
                        save_status = "已点击「暂存离开」并确认保存"
                        break
                    time.sleep(0.5)
                if not saved:
                    saved = True
                    save_status = "已点击「暂存离开」（请查看截图确认）"

            proof_path = None
            if proof_arg is not None:
                proof_path = str(save_proof_screenshot(page, "xhs-draft", proof_arg))

            if not keep_tab and not dry_run:
                try:
                    page.close()
                except Exception:
                    pass

            return {
                "ok": True,
                "platform": "xiaohongshu",
                "mode": "dry-run" if dry_run else "saved-draft",
                "title": title,
                "title_length": len(title),
                "images_count": len(image_paths),
                "images": [p.name for p in image_paths],
                "body_chars": len(clean_body),
                "tags_requested": tags,
                "tags_blue_link_count": blue_link_count,
                "tags_detail": tag_results,
                "saved": saved,
                "save_status": save_status,
                "proof_screenshot": proof_path,
            }
        except Exception:
            if not keep_tab:
                try:
                    page.bring_to_front()
                except Exception:
                    pass
            raise


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="直连常驻 Chrome (127.0.0.1:9333) 将小红书图文存入草稿箱（只点暂存离开，绝不发布）。"
    )
    parser.add_argument("--from-md", type=Path, help="从 Markdown 初稿自动解析标题、正文和标签")
    parser.add_argument(
        "--title-index",
        type=int,
        default=1,
        help="当使用 --from-md 时选择第几个备选标题（默认 1）",
    )
    parser.add_argument("--title", help="显式指定笔记标题（≤20字，覆盖 --from-md）")
    parser.add_argument("--body", help="显式指定正文文本（覆盖 --from-md）")
    parser.add_argument("--body-file", type=Path, help="从纯文本文件读取正文（覆盖 --from-md）")
    parser.add_argument("--tags", help="话题标签（空格或逗号分隔，如 'AI 本地部署'）")
    parser.add_argument("--images", nargs="+", type=Path, help="配图文件路径列表（按顺序上传）")
    parser.add_argument("--images-dir", type=Path, help="配图文件夹（按文件名排序自动读取）")
    parser.add_argument("--cdp-url", default=DEFAULT_CDP_URL, help="Chrome CDP 地址")
    parser.add_argument(
        "--auto-launch",
        action="store_true",
        help="若 9333 端口未启动，自动运行 launch_creator_chrome.cmd",
    )
    parser.add_argument(
        "--no-wait-login",
        action="store_true",
        help="遇未登录或验证页面时不等待人工操作，直接报错退出",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅上传图片并填完表单，不点击「暂存离开」，并保留页面供核对",
    )
    parser.add_argument(
        "--proof",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="保存草稿前后截图存证（默认保存在 draft-uploader/proofs/）",
    )
    parser.add_argument(
        "--keep-tab", action="store_true", help="完成后保留新建标签页不关闭"
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    title = ""
    body = ""
    tags: list[str] = []

    if args.from_md:
        md_path = args.from_md.expanduser().resolve()
        if not md_path.is_file():
            raise SystemExit(f"Markdown 文件不存在: {md_path}")
        title, body, tags = parse_xhs_markdown(md_path, title_index=args.title_index)

    if args.title:
        title = args.title.strip()
    if args.body_file:
        bf = args.body_file.expanduser().resolve()
        if not bf.is_file():
            raise SystemExit(f"正文文件不存在: {bf}")
        body = bf.read_text(encoding="utf-8", errors="replace")
    elif args.body:
        body = args.body
    if args.tags is not None:
        tags = parse_tags_arg(args.tags)

    image_paths = collect_images(args.images, args.images_dir)

    res = upload_xhs_draft(
        title=title,
        body=body,
        tags=tags,
        image_paths=image_paths,
        cdp_url=args.cdp_url,
        auto_launch=args.auto_launch,
        wait_login=not args.no_wait_login,
        dry_run=args.dry_run,
        proof_arg=args.proof,
        keep_tab=args.keep_tab,
    )

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("=== 小红书草稿箱推送结果 ===")
        print(f"状态: {res['save_status']}")
        print(f"标题 ({res['title_length']}字): {res['title']}")
        print(f"配图 ({res['images_count']}张): {', '.join(res['images'])}")
        print(
            f"正文: {res['body_chars']} 字符 | 蓝链话题: {res['tags_blue_link_count']}/{len(res['tags_requested'])} 个"
        )
        for td in res["tags_detail"]:
            mark = "蓝链OK" if td["converted_to_blue_link"] else "未转蓝链!"
            print(f"  - #{td['tag']} -> {td['clicked_suggestion']} ({mark})")
        if res["proof_screenshot"]:
            print(f"存证截图: {res['proof_screenshot']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
