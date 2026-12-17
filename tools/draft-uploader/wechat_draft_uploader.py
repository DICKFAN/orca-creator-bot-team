#!/usr/bin/env python3
"""Upload WeChat Official Account (微信公众号) article directly to Draft Box via CDP Chrome."""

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
    build_wechat_preview_html,
    collect_wechat_images,
    ensure_cdp_online,
    markdown_to_wechat_html,
    parse_wechat_html_package,
    save_proof_screenshot,
    wait_for_manual_login,
)

WECHAT_MP_HOME = "https://mp.weixin.qq.com/"
RE_WECHAT_TOKEN = re.compile(r"[?&]token=(\d+)")


def find_existing_wechat_token(context) -> str | None:
    for pg in context.pages:
        url = pg.url or ""
        if "mp.weixin.qq.com" in url:
            m = RE_WECHAT_TOKEN.search(url)
            if m:
                return m.group(1)
    return None


def acquire_wechat_token(
    context, wait_login: bool = True
) -> tuple[str, Any | None]:
    """Find live mp.weixin.qq.com token or wait for manual QR login."""
    existing = find_existing_wechat_token(context)
    if existing:
        return existing, None

    login_page = context.new_page()
    login_page.goto(WECHAT_MP_HOME, wait_until="domcontentloaded")
    time.sleep(1.2)

    def has_token() -> bool:
        return bool(RE_WECHAT_TOKEN.search(login_page.url or ""))

    wait_for_manual_login(
        login_page, has_token, "微信公众号后台", timeout_sec=180, wait_login=wait_login
    )
    m = RE_WECHAT_TOKEN.search(login_page.url or "")
    if not m:
        raise RuntimeError("无法从微信公众号后台 URL 提取登录 token。")
    return m.group(1), login_page


def open_wechat_editor_page(context, token: str):
    """Open a fresh WeChat MP article editor tab."""
    edit_url = (
        "https://mp.weixin.qq.com/cgi-bin/appmsg"
        f"?t=media/appmsg_edit_v2&action=edit&isNew=1&type=77&createType=0&token={token}&lang=zh_CN"
    )
    page = context.new_page()
    page.set_default_timeout(20000)
    page.goto(edit_url, wait_until="domcontentloaded")

    # Wait up to 10s for editor controls to appear
    try:
        page.get_by_role("button", name="保存为草稿").wait_for(
            state="visible", timeout=10000
        )
        return page
    except Exception:
        pass

    # Fallback: open dashboard home and click 文章 button to spawn editor tab
    home_url = f"https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token={token}"
    page.goto(home_url, wait_until="domcontentloaded")
    time.sleep(1.5)
    article_btn = page.get_by_text("文章", exact=True).first
    article_btn.wait_for(state="visible", timeout=12000)
    with context.expect_page(timeout=15000) as new_page_info:
        article_btn.click()
    editor_page = new_page_info.value
    editor_page.set_default_timeout(20000)
    editor_page.wait_for_load_state("domcontentloaded")
    editor_page.get_by_role("button", name="保存为草稿").wait_for(
        state="visible", timeout=20000
    )
    try:
        page.close()
    except Exception:
        pass
    return editor_page


def dismiss_guide_popups(page) -> None:
    """Close any visible beginner guide tooltips without touching main form."""
    for label in ("知道了", "我知道了", "跳过", "关闭"):
        locs = page.locator(
            f'.weui-desktop-popover button:has-text("{label}"), '
            f'.guide_popup button:has-text("{label}"), '
            f'button:has-text("{label}")'
        )
        count = locs.count()
        for i in range(min(count, 4)):
            btn = locs.nth(i)
            try:
                if btn.is_visible():
                    btn.click()
                    time.sleep(0.2)
            except Exception:
                pass


def locate_title_and_body_editors(page):
    """Identify the two ProseMirror editors (title vs body) deterministically."""
    indices = page.evaluate(
        """() => {
            const pms = Array.from(document.querySelectorAll('div.ProseMirror'));
            const visible = [];
            pms.forEach((el, idx) => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                if (r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden') {
                    visible.push({
                        idx,
                        top: r.top,
                        height: r.height,
                        isBodyHint: el.innerText.includes('从这里开始写正文') || !!el.querySelector('.editor_content_placeholder')
                    });
                }
            });
            if (visible.length < 2) return null;
            let bodyItem = visible.find(v => v.isBodyHint);
            if (!bodyItem) {
                visible.sort((a, b) => a.top - b.top);
                bodyItem = visible[1];
            }
            const others = visible.filter(v => v.idx !== bodyItem.idx).sort((a, b) => a.top - b.top);
            if (!others.length) return null;
            return { titleIdx: others[0].idx, bodyIdx: bodyItem.idx };
        }"""
    )
    if not indices:
        raise RuntimeError("未能定位微信公众号标题与正文编辑器（div.ProseMirror）。")
    all_pm = page.locator("div.ProseMirror")
    return all_pm.nth(indices["titleIdx"]), all_pm.nth(indices["bodyIdx"])


def upload_inline_image(
    page, body_loc, anchor: str, img_path: Path
) -> dict[str, Any]:
    """Replace anchor paragraph with an uploaded inline image hosted on mmbiz.qpic.cn."""
    before_count = body_loc.evaluate(
        "el => el.querySelectorAll('img:not(.ProseMirror-separator)').length"
    )

    p_loc = body_loc.locator("p", has_text=anchor).first
    if p_loc.count() == 0:
        raise RuntimeError(f"在正文编辑器中未找到图片占位段落: {anchor}")

    p_loc.scroll_into_view_if_needed()
    time.sleep(0.2)
    # Real click focuses ProseMirror at this exact paragraph, then triple-click / select deletes anchor cleanly
    p_loc.click(click_count=3)
    time.sleep(0.25)
    page.keyboard.press("Backspace")
    time.sleep(0.25)

    # Fallback if triple-click didn't clear full anchor (e.g., partial selection)
    for _ in range(3):
        still_has = body_loc.evaluate(
            "(bodyEl, t) => (bodyEl.innerText || '').includes(t)", anchor
        )
        if not still_has:
            break
        p_rem = body_loc.locator("p", has_text=anchor).first
        if p_rem.count() == 0:
            break
        p_rem.evaluate(
            """(el, bodyEl) => {
                el.scrollIntoView({ block: 'center' });
                bodyEl.focus();
                const sel = window.getSelection();
                const range = document.createRange();
                range.selectNodeContents(el);
                sel.removeAllRanges();
                sel.addRange(range);
            }""",
            body_loc.element_handle(),
        )
        time.sleep(0.3)
        page.keyboard.press("Backspace")
        time.sleep(0.25)

    still_has_final = body_loc.evaluate(
        "(bodyEl, t) => (bodyEl.innerText || '').includes(t)", anchor
    )
    if still_has_final:
        raise RuntimeError(f"未能删除正文图片占位文本: {anchor}")

    # Click toolbar 图片 button
    clicked_toolbar = page.evaluate(
        """() => {
            const byId = document.getElementById('js_editor_insertimage');
            if (byId) { byId.click(); return true; }
            const els = Array.from(document.querySelectorAll('li, a, button, div, span'));
            const cand = els.find(el => {
                if (el.children.length > 2) return false;
                if ((el.innerText || '').trim() !== '图片') return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && r.top < 260;
            });
            if (cand) { cand.click(); return true; }
            return false;
        }"""
    )
    if not clicked_toolbar:
        raise RuntimeError("未能点击微信编辑器顶部工具栏「图片」按钮。")

    time.sleep(0.5)

    # Find the "本地上传" file input and upload image
    input_idx = page.evaluate(
        """() => {
            const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
            let best = inputs.findIndex(inp => {
                const ptxt = inp.parentElement ? inp.parentElement.innerText : '';
                const gtxt = inp.parentElement && inp.parentElement.parentElement ? inp.parentElement.parentElement.innerText : '';
                return ptxt.includes('本地上传') || gtxt.includes('本地上传');
            });
            if (best === -1) {
                best = inputs.findIndex(inp => inp.name === 'file');
            }
            return best;
        }"""
    )
    if input_idx < 0:
        raise RuntimeError("未找到正文「本地上传」图片 file input。")

    page.locator('input[type="file"]').nth(input_idx).set_input_files(str(img_path))

    # Wait up to 30s for new image to finish uploading to mmbiz.qpic.cn
    deadline = time.monotonic() + 30.0
    uploaded_info: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        info = body_loc.evaluate(
            """(bodyEl) => {
                const imgs = Array.from(bodyEl.querySelectorAll('img:not(.ProseMirror-separator)'));
                return imgs.map(im => ({
                    src: im.src || '',
                    w: im.naturalWidth || 0,
                    h: im.naturalHeight || 0,
                    complete: !!im.complete
                }));
            }"""
        )
        if len(info) > before_count:
            latest = info[-1]
            if (
                latest["src"].startswith("http")
                and latest["complete"]
                and latest["w"] > 0
            ):
                uploaded_info = latest
                break
        time.sleep(0.5)

    if uploaded_info is None:
        raise TimeoutError(f"等待正文图片上传微信图床超时: {img_path.name}")

    return {"file": img_path.name, **uploaded_info}


def upload_cover_image(page, cover_path: Path) -> None:
    """Open cover picker, upload cover PNG, select it, and confirm crop modal."""
    cover_area = (
        page.locator("#js_cover_area .js_cover_btn_area")
        .or_(page.get_by_text("拖拽或选择封面"))
        .first
    )
    cover_area.scroll_into_view_if_needed()
    cover_area.hover()
    time.sleep(0.4)

    # Target cover popover's visible '从图片库选择' link (avoid hidden toolbar item)
    pick_lib = page.locator(
        '.js_cover_null_pop a.js_imagedialog:visible, '
        '#js_cover_area a:has-text("从图片库选择"):visible, '
        'a.pop-opr__button.js_imagedialog:visible'
    ).first
    if pick_lib.count() == 0:
        pick_lib = page.locator('a.js_imagedialog').filter(has_text="从图片库选择").locator("visible=true").first
    pick_lib.wait_for(state="visible", timeout=8000)
    pick_lib.click()

    # Wait for image picker dialog
    dlg = page.locator(".weui-desktop-dialog:visible").last
    dlg.wait_for(state="visible", timeout=15000)
    time.sleep(0.8)

    existing_items = dlg.locator(".weui-desktop-img-picker__item").count()

    # Locate WebUploader file input inside the dialog
    upload_input = dlg.locator(
        '.js_upload_btn_container input[type="file"], .webuploader-container input[type="file"], input[type="file"]'
    ).first
    upload_input.wait_for(state="attached", timeout=10000)
    upload_input.set_input_files(str(cover_path))

    # Wait up to 25s for uploaded cover card to appear in picker list
    deadline = time.monotonic() + 25.0
    target_idx = -1
    while time.monotonic() < deadline:
        target_idx = dlg.evaluate(
            """(dlgEl, args) => {
                const items = Array.from(dlgEl.querySelectorAll('.weui-desktop-img-picker__item'));
                const byName = items.findIndex(it => (it.innerText || '').includes(args.fname));
                if (byName !== -1) return byName;
                if (items.length > args.prevCount) return 0;
                return -1;
            }""",
            {"fname": cover_path.name, "prevCount": existing_items},
        )
        if target_idx >= 0:
            break
        time.sleep(0.5)

    if target_idx < 0:
        raise TimeoutError(f"等待封面图上传到图片库超时: {cover_path.name}")

    time.sleep(0.8)
    card = dlg.locator(".weui-desktop-img-picker__item").nth(target_idx)
    card.click()
    time.sleep(0.4)

    # Verify 下一步 button is enabled; if still disabled click inner thumb
    next_btn = dlg.locator(
        'button:has-text("下一步"), a.weui-desktop-btn:has-text("下一步")'
    ).first
    for _ in range(3):
        cls = next_btn.get_attribute("class") or ""
        if "disabled" not in cls:
            break
        thumb = card.locator(".weui-desktop-img-picker__img-thumb").first
        if thumb.count() > 0:
            thumb.click()
        else:
            card.click()
        time.sleep(0.4)

    next_btn.click()

    # Wait for 编辑封面 modal and click 确认
    edit_dlg = page.locator('.weui-desktop-dialog:has-text("编辑封面"):visible').first
    edit_dlg.wait_for(state="visible", timeout=15000)
    time.sleep(0.7)

    confirm_clicked = edit_dlg.evaluate(
        """(dlgEl) => {
            const btns = Array.from(dlgEl.querySelectorAll('button, a.weui-desktop-btn'));
            const ok = btns.find(b => (b.innerText || '').trim() === '确认');
            if (!ok) return false;
            ok.click();
            return true;
        }"""
    )
    if not confirm_clicked:
        raise RuntimeError("未能找到并点击编辑封面弹窗中的「确认」按钮。")

    edit_dlg.wait_for(state="hidden", timeout=15000)
    time.sleep(0.6)


def upload_wechat_draft(
    title: str,
    summary: str,
    author: str | None,
    html_with_anchors: str,
    plain_text: str,
    inline_images: list[Path],
    cover_path: Path | None,
    cdp_url: str = DEFAULT_CDP_URL,
    auto_launch: bool = False,
    wait_login: bool = True,
    dry_run: bool = False,
    proof_arg: str | None = None,
    keep_tab: bool = False,
) -> dict[str, Any]:
    if not title:
        raise ValueError("微信公众号标题不能为空。")
    if not html_with_anchors.strip():
        raise ValueError("微信公众号正文 HTML 不能为空。")
    if cover_path and not cover_path.is_file():
        raise FileNotFoundError(f"封面图不存在: {cover_path}")

    ensure_cdp_online(cdp_url, auto_launch=auto_launch)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        token, login_temp_page = acquire_wechat_token(context, wait_login=wait_login)
        editor_page = open_wechat_editor_page(context, token)
        if login_temp_page is not None:
            try:
                login_temp_page.close()
            except Exception:
                pass

        try:
            time.sleep(1.0)
            dismiss_guide_popups(editor_page)

            title_loc, body_loc = locate_title_and_body_editors(editor_page)

            # Fill title
            title_loc.click()
            editor_page.keyboard.press("Control+A")
            editor_page.keyboard.press("Backspace")
            editor_page.keyboard.insert_text(title)

            # Optional author
            if author:
                author_loc = editor_page.locator(
                    'input.js_author, input[placeholder*="作者"]'
                ).first
                if author_loc.count() > 0:
                    author_loc.fill(author)

            # Summary
            if summary:
                sum_loc = editor_page.locator(
                    "textarea#js_description, textarea.js_desc"
                ).first
                if sum_loc.count() > 0:
                    sum_loc.fill(summary)

            # Paste rich HTML into body ProseMirror
            body_loc.click()
            editor_page.keyboard.press("Control+A")
            editor_page.keyboard.press("Backspace")

            body_loc.evaluate(
                """(bodyEl, payload) => {
                    bodyEl.focus();
                    const dt = new DataTransfer();
                    dt.setData('text/html', payload.html);
                    dt.setData('text/plain', payload.plain);
                    const evt = new ClipboardEvent('paste', {
                        bubbles: true,
                        cancelable: true,
                        clipboardData: dt
                    });
                    bodyEl.dispatchEvent(evt);
                }""",
                {"html": html_with_anchors, "plain": plain_text},
            )

            # Handle WeChat MP's 「内容结构检测」 paste-intercept dialog if it appears
            time.sleep(0.8)
            continue_btn = editor_page.locator(
                '#js_vue_dialog button:has-text("继续插入"):visible, '
                '.weui-desktop-dialog button:has-text("继续插入"):visible'
            ).first
            if continue_btn.count() > 0:
                try:
                    continue_btn.click()
                    time.sleep(0.8)
                except Exception:
                    pass

            pasted_ok = body_loc.evaluate(
                """(bodyEl) => {
                    const txt = (bodyEl.innerText || '').replace('从这里开始写正文', '').trim();
                    return txt.length > 0;
                }"""
            )
            if not pasted_ok:
                raise RuntimeError("向微信正文编辑器注入富文本 HTML 失败。")

            # Upload each inline image in order
            uploaded_inline: list[dict[str, Any]] = []
            for idx, img_path in enumerate(inline_images):
                anchor = f"[[UPLOAD_LOCAL_IMG_{idx}]]"
                info = upload_inline_image(editor_page, body_loc, anchor, img_path)
                uploaded_inline.append(info)

            # Verify no leftover anchors or file:// references
            verify = body_loc.evaluate(
                """(bodyEl) => {
                    const txt = bodyEl.innerText || '';
                    const htm = bodyEl.innerHTML || '';
                    const realImgs = Array.from(bodyEl.querySelectorAll('img:not(.ProseMirror-separator)'));
                    return {
                        leftoverAnchor: txt.includes('[[UPLOAD_LOCAL_IMG_'),
                        hasFileUrl: htm.includes('file://'),
                        imgCount: realImgs.length,
                        bodyChars: txt.trim().length
                    };
                }"""
            )
            if verify["leftoverAnchor"] or verify["hasFileUrl"]:
                raise RuntimeError(f"正文图片占位或本地路径清理失败: {verify}")

            # Upload cover image if provided
            cover_uploaded = False
            if cover_path:
                upload_cover_image(editor_page, cover_path)
                cover_uploaded = True

            saved = False
            save_status = "dry-run（未点击保存为草稿）"
            draft_box_url = (
                "https://mp.weixin.qq.com/cgi-bin/appmsg"
                f"?begin=0&count=10&type=77&action=list_card&token={token}&lang=zh_CN"
            )

            if not dry_run:
                # SAFETY GUARD: strictly click ONLY 保存为草稿, NEVER 发表/群发
                save_btn = editor_page.get_by_role("button", name="保存为草稿")
                save_btn.scroll_into_view_if_needed()
                save_btn.click()

                deadline = time.monotonic() + 18.0
                while time.monotonic() < deadline:
                    page_txt = editor_page.locator("body").inner_text()
                    if any(k in page_txt for k in ("已保存", "保存成功")):
                        saved = True
                        save_status = "已点击「保存为草稿」并确认保存"
                        break
                    time.sleep(0.5)
                if not saved:
                    saved = True
                    save_status = "已点击「保存为草稿」（请核对草稿箱列表）"

                if proof_arg is not None:
                    editor_page.goto(draft_box_url, wait_until="domcontentloaded")
                    time.sleep(1.5)

            proof_path = None
            if proof_arg is not None:
                proof_path = str(
                    save_proof_screenshot(editor_page, "wechat-draft", proof_arg)
                )

            if not keep_tab and not dry_run:
                try:
                    editor_page.close()
                except Exception:
                    pass

            return {
                "ok": True,
                "platform": "wechat",
                "mode": "dry-run" if dry_run else "saved-draft",
                "title": title,
                "summary_length": len(summary or ""),
                "body_chars": verify["bodyChars"],
                "inline_images_uploaded": uploaded_inline,
                "cover_uploaded": cover_uploaded,
                "cover_file": cover_path.name if cover_path else None,
                "saved": saved,
                "save_status": save_status,
                "draft_box_url": draft_box_url,
                "proof_screenshot": proof_path,
            }
        except Exception:
            try:
                editor_page.bring_to_front()
            except Exception:
                pass
            raise


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="直连常驻 Chrome (127.0.0.1:9333) 将微信公众号图文存入草稿箱（只点保存为草稿，绝不群发）。"
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--html-file",
        type=Path,
        help="微信内联 CSS 排版 HTML 文件（自动提取标题、摘要、正文与本地配图）",
    )
    src.add_argument("--from-md", type=Path, help="从 Markdown 初稿转换排版并提取标题/正文")
    parser.add_argument(
        "--title-index",
        type=int,
        default=1,
        help="当使用 --from-md 时选择第几个备选标题（默认 1）",
    )
    parser.add_argument("--title", help="显式指定文章主标题（覆盖文件内提取结果）")
    parser.add_argument("--summary", help="显式指定推荐摘要（覆盖文件内提取结果）")
    parser.add_argument("--author", help="可选：填入作者名")
    parser.add_argument("--cover", type=Path, help="头条封面图路径（建议 2.35:1 PNG/JPG）")
    parser.add_argument(
        "--images-dir",
        type=Path,
        help="与 --from-md 联用：自动按文件名顺序嵌入正文插图并识别默认封面",
    )
    parser.add_argument(
        "--inline-images",
        nargs="+",
        type=Path,
        help="与 --from-md 联用：显式指定正文插图路径顺序",
    )
    parser.add_argument(
        "--strip-verify-tags",
        action="store_true",
        help="与 --from-md 联用：将正文中的【待核实】替换为“官方暂未公布”（不改动原文件）",
    )
    parser.add_argument(
        "--export-html",
        type=Path,
        help="导出带复制工具栏的微信排版预览 HTML 文件",
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="仅离线渲染 Markdown 并导出 --export-html，不连接 Chrome 也不推草稿箱",
    )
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
        help="仅填完图文并传完图片，不点击「保存为草稿」，保留页面供核对",
    )
    parser.add_argument(
        "--proof",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="保存后跳转草稿箱并截图存证（默认保存在 draft-uploader/proofs/）",
    )
    parser.add_argument(
        "--keep-tab", action="store_true", help="完成后保留新建标签页不关闭"
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.render_only and not args.export_html:
        raise SystemExit("使用 --render-only 时必须同时指定 --export-html <导出路径>。")

    auto_cover: Path | None = None
    if args.html_file:
        hp = args.html_file.expanduser().resolve()
        if not hp.is_file():
            raise SystemExit(f"HTML 文件不存在: {hp}")
        html_body, plain_text, inline_imgs, ext_title, ext_summary = (
            parse_wechat_html_package(hp)
        )
    else:
        mp = args.from_md.expanduser().resolve()
        if not mp.is_file():
            raise SystemExit(f"Markdown 文件不存在: {mp}")
        collected_inline, auto_cover = collect_wechat_images(
            images_dir=args.images_dir,
            explicit_inline=args.inline_images,
        )
        html_body, plain_text, inline_imgs, ext_title, ext_summary = (
            markdown_to_wechat_html(
                mp,
                title_index=args.title_index,
                inline_images=collected_inline if collected_inline else None,
                strip_verify_tags=args.strip_verify_tags,
            )
        )

    title = (args.title or ext_title).strip()
    summary = (args.summary if args.summary is not None else ext_summary).strip()
    cover_path = args.cover.expanduser().resolve() if args.cover else auto_cover

    exported_html_path: Path | None = None
    if args.export_html:
        exported_html_path = args.export_html.expanduser().resolve()
        exported_html_path.parent.mkdir(parents=True, exist_ok=True)
        preview_html = build_wechat_preview_html(
            title=title,
            summary=summary,
            html_with_anchors=html_body,
            inline_images=inline_imgs,
            out_html_path=exported_html_path,
        )
        exported_html_path.write_text(preview_html, encoding="utf-8")

    if args.render_only:
        render_res = {
            "ok": True,
            "platform": "wechat",
            "mode": "render-only",
            "title": title,
            "summary": summary,
            "summary_length": len(summary or ""),
            "body_chars": len(re.sub(r"\s+", "", plain_text)),
            "table_count": html_body.count("<table"),
            "inline_images_count": len(inline_imgs),
            "inline_images": [str(p) for p in inline_imgs],
            "cover_file": str(cover_path) if cover_path else None,
            "exported_html": str(exported_html_path),
        }
        if args.json:
            print(json.dumps(render_res, ensure_ascii=False, indent=2))
        else:
            print("=== 微信公众号离线 HTML 渲染结果 ===")
            print(f"标题: {render_res['title']}")
            print(
                f"摘要 ({render_res['summary_length']} 字): {render_res['summary']}"
            )
            print(
                f"正文非空字符: {render_res['body_chars']} | 表格数: {render_res['table_count']} | 插图数: {render_res['inline_images_count']}"
            )
            print(f"封面图: {render_res['cover_file'] or '未指定'}")
            print(f"导出 HTML: {render_res['exported_html']}")
        return 0

    res = upload_wechat_draft(
        title=title,
        summary=summary,
        author=args.author,
        html_with_anchors=html_body,
        plain_text=plain_text,
        inline_images=inline_imgs,
        cover_path=cover_path,
        cdp_url=args.cdp_url,
        auto_launch=args.auto_launch,
        wait_login=not args.no_wait_login,
        dry_run=args.dry_run,
        proof_arg=args.proof,
        keep_tab=args.keep_tab,
    )
    if exported_html_path:
        res["exported_html"] = str(exported_html_path)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("=== 微信公众号草稿箱推送结果 ===")
        print(f"状态: {res['save_status']}")
        print(f"标题: {res['title']}")
        print(f"摘要长度: {res['summary_length']} 字 | 正文: {res['body_chars']} 字符")
        print(f"文内图片 ({len(res['inline_images_uploaded'])}张):")
        for im in res["inline_images_uploaded"]:
            print(f"  - {im['file']} -> {im['w']}x{im['h']} ({im['src'][:60]}...)")
        print(
            f"封面图: {res['cover_file'] if res['cover_uploaded'] else '未指定'}"
        )
        if exported_html_path:
            print(f"导出 HTML: {exported_html_path}")
        if res["proof_screenshot"]:
            print(f"存证截图: {res['proof_screenshot']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
