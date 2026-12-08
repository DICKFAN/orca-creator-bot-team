#!/usr/bin/env python3
"""Shared CDP connection, login wait, and content-package parsers for draft uploaders."""

from __future__ import annotations

import datetime as dt
import html
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


DEFAULT_CDP_URL = "http://127.0.0.1:9333"
DEFAULT_LAUNCHER_CMD = Path(__file__).resolve().parent / "launch_creator_chrome.cmd"
PROOFS_DIR = Path(__file__).resolve().parent / "proofs"

RE_HASHTAG_LINE = re.compile(r"^(?:#[^\s#]+(?:\s+|$))+$")
RE_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
RE_P_WRAPPER_IMG = re.compile(
    r"<p\b[^>]*>\s*(<img\b[^>]*>)\s*</p>", re.IGNORECASE | re.DOTALL
)
RE_ATTR_SRC = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def cdp_is_online(cdp_url: str) -> bool:
    url = cdp_url.rstrip("/") + "/json/version"
    try:
        with urllib.request.urlopen(url, timeout=2.0) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def ensure_cdp_online(
    cdp_url: str = DEFAULT_CDP_URL,
    auto_launch: bool = False,
    launcher_cmd: Path = DEFAULT_LAUNCHER_CMD,
) -> None:
    """Verify resident Chrome CDP port is reachable, optionally launching it."""
    if cdp_is_online(cdp_url):
        return

    if auto_launch and launcher_cmd.is_file():
        subprocess.Popen(
            ["cmd", "/c", str(launcher_cmd)],
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if cdp_is_online(cdp_url):
                return
            time.sleep(0.8)

    raise RuntimeError(
        f"未检测到常驻 Chrome 调试端口 ({cdp_url})。"
        f"请先双击运行 {launcher_cmd} 启动创作者常驻浏览器（或传入 --auto-launch）。"
    )


def wait_for_manual_login(
    page,
    check_fn: Callable[[], bool],
    label: str,
    timeout_sec: int = 180,
    wait_login: bool = True,
) -> None:
    """Wait for user to complete login/verification manually in visible Chrome."""
    if check_fn():
        return

    if not wait_login:
        raise RuntimeError(
            f"{label} 需要登录或人工验证，请先在常驻 Chrome 窗口手动完成后重试（当前指定了 --no-wait-login）。"
        )

    try:
        page.bring_to_front()
    except Exception:
        pass

    print(
        f"[等待人工操作] {label} 当前处于登录、扫码或验证页。请在已置顶的 Chrome 窗口中手动完成登录/验证（最长等待 {timeout_sec} 秒）...",
        flush=True,
    )
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if check_fn():
            print(f"[已就绪] {label} 登录/编辑器页面已加载。", flush=True)
            return
        time.sleep(1.5)

    raise TimeoutError(f"等待 {label} 手动登录超时（{timeout_sec} 秒）。")


def extract_candidate_titles(text: str) -> list[str]:
    """Extract candidate titles from ### 备选标题 section."""
    titles: list[str] = []
    in_titles = False
    for raw in text.splitlines():
        s = raw.strip()
        if re.match(r"^###\s*备选标题", s):
            in_titles = True
            continue
        if in_titles and (re.match(r"^###?\s+", s) or s == "---"):
            break
        if in_titles and re.match(r"^\d+[.、)]", s):
            cleaned = re.sub(r"^\d+[.、)]\s*(?:\*\*[^*]+\*\*[：:]\s*)?", "", s)
            cleaned = re.sub(r"\s*[（(]\s*\d+\s*字\s*[)）]\s*$", "", cleaned).strip()
            if cleaned:
                titles.append(cleaned)
    return titles


def extract_body_lines(text: str) -> list[str]:
    """Extract publishable body lines between <!-- 正文开始 --> and <!-- 正文结束 -->."""
    lines = text.splitlines()
    start = None
    end = None
    for idx, line in enumerate(lines):
        if "<!-- 正文开始 -->" in line and start is None:
            start = idx + 1
        elif "<!-- 正文结束 -->" in line and start is not None:
            end = idx
            break
    if start is not None:
        return lines[start : (end if end is not None else len(lines))]

    # Fallback: Section 4 up to Section 5 or ### 配图
    sec_start = None
    for idx, line in enumerate(lines):
        if re.match(r"^##\s*(?:4\.|.*正文)", line):
            sec_start = idx + 1
            break
    if sec_start is not None:
        sec_end = len(lines)
        for idx in range(sec_start, len(lines)):
            if re.match(r"^##\s+", lines[idx]) or re.match(r"^###\s*配图", lines[idx]):
                sec_end = idx
                break
        return lines[sec_start:sec_end]
    return lines


def _strip_inline_md(s: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s.strip()


def parse_xhs_markdown(
    md_path: Path, title_index: int = 1
) -> tuple[str, str, list[str]]:
    """Parse XHS markdown script into (title, plain_body, tags_without_hash)."""
    text = md_path.read_text(encoding="utf-8", errors="replace")
    titles = extract_candidate_titles(text)
    selected_title = ""
    if titles:
        idx = max(1, min(title_index, len(titles))) - 1
        selected_title = titles[idx]

    body_lines = extract_body_lines(text)

    # Trim leading/trailing blank lines
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    while body_lines and not body_lines[-1].strip():
        body_lines.pop()

    # Extract trailing hashtag line if present
    tags: list[str] = []
    if body_lines and RE_HASHTAG_LINE.match(body_lines[-1].strip()):
        tag_line = body_lines.pop().strip()
        tags = [tok.lstrip("#").strip() for tok in tag_line.split() if tok.startswith("#")]
        while body_lines and not body_lines[-1].strip():
            body_lines.pop()

    # Convert Markdown table/lists to clean XHS plain-text paragraphs
    out_lines: list[str] = []
    table_headers: list[str] = []
    for raw in body_lines:
        s = raw.strip()
        if not s:
            # Never emit tabs on blank lines
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        if s.startswith("<!--") and s.endswith("-->"):
            continue
        if re.match(r"^>.*字数统计说明", s):
            continue
        if s.startswith("|"):
            if re.match(r"^\|[-:\s|]+\|$", s):
                continue
            cells = [_strip_inline_md(c) for c in s.strip("|").split("|")]
            if not table_headers:
                table_headers = cells
            else:
                if len(cells) >= 2:
                    head = cells[0]
                    details = "，".join(
                        f"{table_headers[i]}{cells[i]}"
                        if i < len(table_headers) and table_headers[i]
                        else cells[i]
                        for i in range(1, len(cells))
                        if cells[i]
                    )
                    out_lines.append(f"• {head}：{details}" if details else f"• {head}")
            continue
        else:
            table_headers = []

        if re.match(r"^#{1,6}\s+", s):
            s = re.sub(r"^#{1,6}\s+", "", s)
        elif re.match(r"^[-*+]\s+", s):
            s = "• " + re.sub(r"^[-*+]\s+", "", s)
        elif s.startswith(">"):
            s = re.sub(r"^>\s*", "", s)

        out_lines.append(_strip_inline_md(s))

    while out_lines and out_lines[-1] == "":
        out_lines.pop()

    return selected_title, "\n".join(out_lines), tags


class _BalancedElementExtractor(HTMLParser):
    """Extract inner or outer HTML of the first element matching a given id or tag."""

    def __init__(self, target_id: str | None = None, target_tag: str | None = None):
        super().__init__(convert_charrefs=False)
        self.target_id = target_id
        self.target_tag = target_tag.lower() if target_tag else None
        self.capturing = False
        self.depth = 0
        self.capture_tag = ""
        self.chunks: list[str] = []
        self.done = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.done:
            return
        t_low = tag.lower()
        attr_map = dict(attrs)
        if not self.capturing:
            matched = False
            if self.target_id and attr_map.get("id") == self.target_id:
                matched = True
            elif not self.target_id and self.target_tag and t_low == self.target_tag:
                matched = True
            if matched:
                self.capturing = True
                self.capture_tag = t_low
                self.depth = 1
                self.chunks.append(self.get_starttag_text() or f"<{tag}>")
                return
        else:
            if t_low == self.capture_tag:
                self.depth += 1
            self.chunks.append(self.get_starttag_text() or f"<{tag}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.capturing and not self.done:
            self.chunks.append(self.get_starttag_text() or f"<{tag}/>")

    def handle_endtag(self, tag: str) -> None:
        if not self.capturing or self.done:
            return
        t_low = tag.lower()
        self.chunks.append(f"</{tag}>")
        if t_low == self.capture_tag:
            self.depth -= 1
            if self.depth <= 0:
                self.capturing = False
                self.done = True

    def handle_data(self, data: str) -> None:
        if self.capturing and not self.done:
            self.chunks.append(data)

    def handle_entityref(self, name: str) -> None:
        if self.capturing and not self.done:
            self.chunks.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self.capturing and not self.done:
            self.chunks.append(f"&#{name};")


def extract_element_html(raw_html: str, target_id: str | None = None, target_tag: str | None = None) -> str:
    parser = _BalancedElementExtractor(target_id=target_id, target_tag=target_tag)
    parser.feed(raw_html)
    parser.close()
    return "".join(parser.chunks)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("p", "section", "div", "br", "li", "h1", "h2", "h3", "tr"):
            if self.parts and not self.parts[-1].endswith("\n"):
                self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("p", "section", "div", "li", "h1", "h2", "h3", "tr"):
            if self.parts and not self.parts[-1].endswith("\n"):
                self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_plain_text(fragment_html: str) -> str:
    parser = _TextExtractor()
    parser.feed(fragment_html)
    parser.close()
    raw = "".join(parser.parts)
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in raw.splitlines()]
    return "\n".join(l for l in lines if l)


def _extract_text_inside_element(raw_html: str, element_id: str) -> str:
    frag = extract_element_html(raw_html, target_id=element_id)
    if not frag:
        return ""
    return html_to_plain_text(frag).replace("\n", " ").strip()


def parse_wechat_html_package(
    html_path: Path,
) -> tuple[str, str, list[Path], str, str]:
    """Parse HTML package into (html_with_anchors, plain_text, local_images, title, summary)."""
    raw_html = html_path.read_text(encoding="utf-8", errors="replace")
    extracted_title = _extract_text_inside_element(raw_html, "title-text")
    extracted_summary = _extract_text_inside_element(raw_html, "summary-text")

    article_html = extract_element_html(raw_html, target_id="article-content")
    if not article_html:
        body_html = extract_element_html(raw_html, target_tag="body")
        article_html = body_html or raw_html

    base_dir = html_path.resolve().parent
    local_images: list[Path] = []

    def _replace_img_tag(img_tag: str, wrapped_in_p: bool) -> str:
        m = RE_ATTR_SRC.search(img_tag)
        if not m:
            return img_tag
        src = html.unescape((m.group(1) or m.group(2) or "").strip())
        if not src or src.lower().startswith(("http://", "https://", "data:")):
            return img_tag
        resolved = (base_dir / src).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"HTML 内引用的本地图片不存在: {resolved}")
        idx = len(local_images)
        local_images.append(resolved)
        anchor = f"[[UPLOAD_LOCAL_IMG_{idx}]]"
        return f"<p>{anchor}</p>" if wrapped_in_p else f"<p>{anchor}</p>"

    # First replace <p ...><img ...></p> wrappers cleanly
    processed = RE_P_WRAPPER_IMG.sub(
        lambda m: _replace_img_tag(m.group(1), wrapped_in_p=True), article_html
    )

    # Replace any remaining non-http local <img> tags
    def _replace_bare_img(m: re.Match[str]) -> str:
        return _replace_img_tag(m.group(0), wrapped_in_p=False)

    processed = RE_IMG_TAG.sub(_replace_bare_img, processed)
    plain_text = html_to_plain_text(processed)
    return processed, plain_text, local_images, extracted_title, extracted_summary


def markdown_to_wechat_html(
    md_path: Path, title_index: int = 1
) -> tuple[str, str, list[Path], str, str]:
    """Convert Markdown script into clean WeChat-compatible inline HTML."""
    raw = md_path.read_text(encoding="utf-8", errors="replace")
    titles = extract_candidate_titles(raw)
    selected_title = ""
    if titles:
        idx = max(1, min(title_index, len(titles))) - 1
        selected_title = titles[idx]

    body_lines = extract_body_lines(raw)
    base_dir = md_path.resolve().parent
    local_images: list[Path] = []

    def inline_fmt(s: str) -> str:
        escaped = html.escape(s)
        escaped = re.sub(
            r"\*\*(.+?)\*\*",
            r'<strong style="color:#0D1117;">\1</strong>',
            escaped,
        )
        escaped = re.sub(
            r"`([^`]+)`",
            r'<code style="font-family:Consolas,monospace;font-size:14px;background-color:#EEF4FD;color:#2B5CB8;padding:1px 6px;border-radius:4px;">\1</code>',
            escaped,
        )
        return escaped

    blocks: list[str] = []
    for line in body_lines:
        s = line.strip()
        if not s or (s.startswith("<!--") and s.endswith("-->")):
            continue
        if re.match(r"^>.*字数统计说明", s):
            continue
        img_m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", s)
        if img_m:
            src = img_m.group(1).strip()
            if not src.lower().startswith(("http://", "https://")):
                resolved = (base_dir / src).resolve()
                if not resolved.is_file():
                    raise FileNotFoundError(f"Markdown 引用的本地图片不存在: {resolved}")
                anchor_idx = len(local_images)
                local_images.append(resolved)
                blocks.append(f"<p>[[UPLOAD_LOCAL_IMG_{anchor_idx}]]</p>")
            continue
        if re.match(r"^#{1,4}\s+", s):
            heading = re.sub(r"^#{1,4}\s+", "", s)
            blocks.append(
                '<section style="margin:24px 0 14px 0;padding:10px 14px;border-left:4px solid #487AD1;background-color:#EDF5FE;border-radius:0 8px 8px 0;">'
                f'<p style="margin:0;font-size:17px;font-weight:bold;line-height:1.45;color:#0D1117;">{inline_fmt(heading)}</p>'
                "</section>"
            )
            continue
        if s.startswith(">"):
            quote = re.sub(r"^>\s*", "", s)
            blocks.append(
                '<section style="margin:14px 0;padding:12px 16px;background-color:#F4F8FE;border:1px solid #D5E4FA;border-radius:8px;">'
                f'<p style="margin:0;font-size:15px;line-height:1.75;color:#1E293B;">{inline_fmt(quote)}</p>'
                "</section>"
            )
            continue
        if re.match(r"^[-*+]\s+", s):
            item = re.sub(r"^[-*+]\s+", "", s)
            blocks.append(
                f'<p style="margin:0 0 10px 0;font-size:15px;line-height:1.8;color:#222831;">• {inline_fmt(item)}</p>'
            )
            continue
        if s == "---":
            continue
        blocks.append(
            f'<p style="margin:0 0 14px 0;font-size:15px;line-height:1.8;color:#222831;">{inline_fmt(s)}</p>'
        )

    wrapped = (
        '<section style="font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Hiragino Sans GB\',\'Microsoft YaHei\',sans-serif;'
        'font-size:15px;line-height:1.8;color:#222831;letter-spacing:0.35px;word-wrap:break-word;text-align:left;">'
        + "\n".join(blocks)
        + "</section>"
    )
    plain = html_to_plain_text(wrapped)
    return wrapped, plain, local_images, selected_title, ""


def save_proof_screenshot(
    page, prefix: str, out_path: str | None = None
) -> Path:
    """Save a PNG proof screenshot into draft-uploader/proofs/ or custom path."""
    if out_path and out_path != "__AUTO__":
        dest = Path(out_path).expanduser().resolve()
    else:
        ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d-%H%M%S")
        dest = PROOFS_DIR / f"{ts}-{prefix}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(dest), full_page=False)
    return dest
