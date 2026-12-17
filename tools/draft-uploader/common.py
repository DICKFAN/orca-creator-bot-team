#!/usr/bin/env python3
"""Shared CDP connection, login wait, and content-package parsers for draft uploaders."""

from __future__ import annotations

import datetime as dt
import html
import os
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
    """Extract candidate titles from ### 备选标题 or ## 2. 备选标题 section."""
    titles: list[str] = []
    in_titles = False
    for raw in text.splitlines():
        s = raw.strip()
        if re.match(r"^#{2,3}\s*(?:\d+[.、]\s*)?备选标题", s):
            in_titles = True
            continue
        if in_titles and (re.match(r"^#{2,3}\s+", s) or s == "---"):
            break
        if in_titles and re.match(r"^\d+[.、)]", s):
            cleaned = re.sub(r"^\d+[.、)]\s*(?:\*\*[^*]+\*\*[：:]\s*)?", "", s)
            cleaned = re.sub(r"\s*[（(]\s*\d+\s*字\s*[)）]\s*$", "", cleaned).strip()
            cleaned = cleaned.strip("`").strip()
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
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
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


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
RE_SKIP_IMAGE = re.compile(r"(proof|存证|verify)", re.IGNORECASE)
RE_COVER_IMAGE = re.compile(r"(封面|头图|头条|cover)", re.IGNORECASE)


def collect_wechat_images(
    images_dir: Path | None = None,
    explicit_inline: list[Path] | None = None,
) -> tuple[list[Path], Path | None]:
    """Collect inline images and auto-detect a cover image from a folder or explicit list."""
    if explicit_inline:
        resolved_inline: list[Path] = []
        for p in explicit_inline:
            rp = p.expanduser().resolve()
            if not rp.is_file():
                raise FileNotFoundError(f"指定的微信正文插图不存在: {rp}")
            resolved_inline.append(rp)
        return resolved_inline, None

    if not images_dir:
        return [], None

    rd = images_dir.expanduser().resolve()
    if not rd.is_dir():
        raise NotADirectoryError(f"微信配图目录不存在: {rd}")

    candidates = sorted(
        [
            p
            for p in rd.iterdir()
            if p.is_file()
            and p.suffix.lower() in IMAGE_EXTS
            and not RE_SKIP_IMAGE.search(p.stem)
        ],
        key=lambda p: p.name.lower(),
    )

    auto_cover: Path | None = None
    inline_images: list[Path] = []
    for p in candidates:
        if auto_cover is None and RE_COVER_IMAGE.search(p.stem):
            auto_cover = p
        else:
            inline_images.append(p)
    return inline_images, auto_cover


def _clean_caption_title(img_path: Path) -> str:
    stem = re.sub(r"^\d+[-_.、\s]+", "", img_path.stem).strip()
    stem = re.sub(r"[-_]+", " ", stem).strip()
    return stem or img_path.stem


def _extract_auto_summary(raw_md: str, fallback_paragraphs: list[str]) -> str:
    """Extract explicit summary from Markdown or synthesize <=120-char summary from leading paragraphs."""
    for line in raw_md.splitlines():
        m = re.match(r"^\s*(?:[-*+]\s*)?\*{0,2}(?:推荐摘要|摘要)\*{0,2}[：:]\s*(.+)$", line)
        if m:
            txt = _strip_inline_md(m.group(1)).strip()
            if txt:
                return txt[:120]

    joined = " ".join(p.strip() for p in fallback_paragraphs if p.strip())
    joined = re.sub(r"\s+", " ", joined).strip()
    if not joined:
        return ""
    if len(joined) <= 120:
        return joined
    cut = joined[:120]
    for sep in ("。", "！", "？", "；", "，", " "):
        idx = cut.rfind(sep)
        if idx >= 60:
            return cut[: idx + (0 if sep == " " else 1)].strip()
    return cut[:117].rstrip() + "..."


def markdown_to_wechat_html(
    md_path: Path,
    title_index: int = 1,
    inline_images: list[Path] | None = None,
    images_dir: Path | None = None,
    strip_verify_tags: bool = False,
) -> tuple[str, str, list[Path], str, str]:
    """Convert Markdown script into clean WeChat-compatible inline HTML."""
    raw = md_path.read_text(encoding="utf-8", errors="replace")
    titles = extract_candidate_titles(raw)
    selected_title = ""
    if titles:
        idx = max(1, min(title_index, len(titles))) - 1
        selected_title = titles[idx]
    else:
        for line in raw.splitlines():
            m_h1 = re.match(r"^#\s+(.+)$", line.strip())
            if m_h1:
                selected_title = _strip_inline_md(m_h1.group(1))
                break

    extra_inline: list[Path] = []
    if inline_images is not None:
        extra_inline, _ = collect_wechat_images(explicit_inline=inline_images)
    elif images_dir is not None:
        extra_inline, _ = collect_wechat_images(images_dir=images_dir)

    body_lines = extract_body_lines(raw)
    if strip_verify_tags:
        cleaned_lines: list[str] = []
        for ln in body_lines:
            ln2 = re.sub(r"\*\*\s*【待核实】\s*\*\*", "**官方暂未公布**", ln)
            ln2 = ln2.replace("【待核实】", "官方暂未公布")
            ln2 = re.sub(r"[ \t]{2,}", " ", ln2)
            cleaned_lines.append(ln2)
        body_lines = cleaned_lines

    base_dir = md_path.resolve().parent
    local_images: list[Path] = []
    parsed_blocks: list[tuple[str, str]] = []
    plain_paragraphs: list[str] = []

    def inline_fmt(s: str) -> str:
        s_clean = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)
        escaped = html.escape(s_clean)
        escaped = re.sub(
            r"\*\*(.+?)\*\*",
            r'<strong style="color:#0D1117;">\1</strong>',
            escaped,
        )
        escaped = re.sub(
            r"`([^`]+)`",
            r'<code style="font-family:Consolas,\'Courier New\',monospace;font-size:14px;background-color:#EEF4FD;color:#2B5CB8;padding:1px 6px;border-radius:4px;">\1</code>',
            escaped,
        )
        return escaped

    def is_table_sep(ln: str) -> bool:
        return bool(re.match(r"^\|[-:\s|]+\|$", ln.strip()))

    i = 0
    total = len(body_lines)
    while i < total:
        s = body_lines[i].strip()
        if not s or (s.startswith("<!--") and s.endswith("-->")):
            i += 1
            continue
        if re.match(r"^>.*字数统计说明", s):
            i += 1
            while i < total and body_lines[i].strip().startswith(">"):
                i += 1
            continue
        if s == "---":
            i += 1
            continue

        # Markdown image
        img_m = re.match(r"^!\[[^\]]*\]\(([^)]+)\)$", s)
        if img_m:
            src = img_m.group(1).strip()
            if not src.lower().startswith(("http://", "https://")):
                resolved = (base_dir / src).resolve()
                if not resolved.is_file():
                    raise FileNotFoundError(f"Markdown 引用的本地图片不存在: {resolved}")
                anchor_idx = len(local_images)
                local_images.append(resolved)
                parsed_blocks.append(("img", f"<p>[[UPLOAD_LOCAL_IMG_{anchor_idx}]]</p>"))
            i += 1
            continue

        # Markdown table
        if s.startswith("|") and i + 1 < total and is_table_sep(body_lines[i + 1]):
            header_cells = [c.strip() for c in s.strip("|").split("|")]
            i += 2  # skip header + separator
            data_rows: list[list[str]] = []
            while i < total and body_lines[i].strip().startswith("|"):
                row_s = body_lines[i].strip()
                if not is_table_sep(row_s):
                    row_cells = [c.strip() for c in row_s.strip("|").split("|")]
                    while len(row_cells) < len(header_cells):
                        row_cells.append("")
                    data_rows.append(row_cells[: len(header_cells)])
                i += 1

            col_count = max(1, len(header_cells))
            th_html = []
            for c_idx, h_cell in enumerate(header_cells):
                br = "border-right:1px solid #E2ECF9;" if c_idx < col_count - 1 else ""
                th_html.append(
                    f'<th style="padding:10px 9px;border-bottom:1px solid #CFE0F7;{br}font-weight:bold;color:#0D1117;vertical-align:top;">{inline_fmt(h_cell)}</th>'
                )
            tr_rows_html = []
            for r_idx, row_cells in enumerate(data_rows):
                bg = "#FFFFFF" if r_idx % 2 == 0 else "#F8FBFF"
                bb = "border-bottom:1px solid #E6EEF8;" if r_idx < len(data_rows) - 1 else ""
                tds = []
                for c_idx, val in enumerate(row_cells):
                    br = "border-right:1px solid #E6EEF8;" if c_idx < col_count - 1 else ""
                    tds.append(
                        f'<td style="padding:9px;{bb}{br}vertical-align:top;">{inline_fmt(val)}</td>'
                    )
                tr_rows_html.append(f'<tr style="background-color:{bg};">{"".join(tds)}</tr>')

            table_html = (
                '<section style="margin:0 0 8px 0;overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid #D5E4FA;border-radius:8px;background-color:#FFFFFF;">'
                '<table style="width:100%;border-collapse:collapse;font-size:13px;line-height:1.6;color:#1E293B;text-align:left;">'
                f'<thead><tr style="background-color:#EDF5FE;">{"".join(th_html)}</tr></thead>'
                f'<tbody>{"".join(tr_rows_html)}</tbody>'
                "</table></section>"
                '<p style="margin:0 0 14px 0;text-align:right;font-size:12px;line-height:1.4;color:#64748B;">← 手机端可左右滑动查看完整对比表 →</p>'
            )
            parsed_blocks.append(("table", table_html))
            continue

        # Section heading
        if re.match(r"^#{1,4}\s+", s):
            heading = re.sub(r"^#{1,4}\s+", "", s)
            if re.search(r"(坑|避坑|红线|隐患|风险|别急|警示)", heading):
                border_c, bg_c, txt_c = "#CC5B48", "#FFF5F3", "#9F3222"
            elif re.search(r"(清单|选型|决策|谁该|总结)", heading):
                border_c, bg_c, txt_c = "#0F8A5F", "#EEFBF5", "#0D1117"
            else:
                border_c, bg_c, txt_c = "#487AD1", "#EDF5FE", "#0D1117"
            parsed_blocks.append(
                (
                    "heading",
                    f'<section style="margin:28px 0 16px 0;padding:10px 14px;border-left:4px solid {border_c};background-color:{bg_c};border-radius:0 8px 8px 0;">'
                    f'<p style="margin:0;font-size:17px;font-weight:bold;line-height:1.45;color:{txt_c};">{inline_fmt(heading)}</p>'
                    "</section>",
                )
            )
            i += 1
            continue

        # Blockquote
        if s.startswith(">"):
            q_parts: list[str] = []
            while i < total and body_lines[i].strip().startswith(">"):
                q_line = re.sub(r"^>\s*", "", body_lines[i].strip())
                if q_line:
                    q_parts.append(q_line)
                i += 1
            if q_parts:
                ps = [
                    f'<p style="margin:0{" 0 10px 0" if idx < len(q_parts) - 1 else ""};font-size:15px;line-height:1.75;color:#1E293B;">{inline_fmt(qp)}</p>'
                    for idx, qp in enumerate(q_parts)
                ]
                parsed_blocks.append(
                    (
                        "quote",
                        '<section style="margin:14px 0;padding:12px 16px;background-color:#F4F8FE;border:1px solid #D5E4FA;border-radius:8px;">'
                        + "".join(ps)
                        + "</section>",
                    )
                )
            continue

        # Unordered or ordered list block -> grouped rounded card
        if re.match(r"^[-*+]\s+", s) or re.match(r"^\d+\.\s+", s):
            list_items: list[str] = []
            while i < total:
                cur_s = body_lines[i].strip()
                if re.match(r"^[-*+]\s+", cur_s):
                    item_txt = re.sub(r"^[-*+]\s+", "", cur_s)
                    list_items.append(f"• {inline_fmt(item_txt)}")
                    i += 1
                elif re.match(r"^\d+\.\s+", cur_s):
                    list_items.append(inline_fmt(cur_s))
                    i += 1
                else:
                    break
            ps = [
                f'<p style="margin:0{" 0 10px 0" if idx < len(list_items) - 1 else ""};font-size:15px;line-height:1.8;color:#222831;">{item_html}</p>'
                for idx, item_html in enumerate(list_items)
            ]
            parsed_blocks.append(
                (
                    "list",
                    '<section style="margin:0 0 16px 0;padding:14px 16px;background-color:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;">'
                    + "".join(ps)
                    + "</section>",
                )
            )
            continue

        # Regular paragraph
        plain_paragraphs.append(_strip_inline_md(s))
        parsed_blocks.append(
            (
                "para",
                f'<p style="margin:0 0 14px 0;font-size:15px;line-height:1.8;color:#222831;">{inline_fmt(s)}</p>',
            )
        )
        i += 1

    # Auto-insert extra inline images when Markdown itself did not contain local image tags
    if not local_images and extra_inline:
        heading_idxs = [idx for idx, (kind, _) in enumerate(parsed_blocks) if kind == "heading"]
        table_idxs = [idx for idx, (kind, _) in enumerate(parsed_blocks) if kind == "table"]
        slot_positions: list[int] = []

        # Primary slots: end of each section (just before next heading)
        for h_pos in heading_idxs[1:]:
            slot_positions.append(h_pos)

        # Last section slot (before trailing CTA paragraph if possible)
        if heading_idxs:
            last_h = heading_idxs[-1]
            tail_end = len(parsed_blocks)
            if tail_end - last_h > 2:
                slot_positions.append(tail_end - 1)
            else:
                slot_positions.append(tail_end)

        # Additional slots after tables if still fewer slots than images
        if len(slot_positions) < len(extra_inline):
            for t_idx in table_idxs:
                pos = t_idx + 1
                if pos not in slot_positions:
                    slot_positions.append(pos)

        # Fallback slots spaced evenly across paragraphs if document had no headings
        if len(slot_positions) < len(extra_inline):
            n_blocks = len(parsed_blocks)
            need = len(extra_inline)
            step = max(1, n_blocks // (need + 1))
            pos = step
            while len(slot_positions) < need:
                clamped = min(pos, n_blocks)
                if clamped not in slot_positions:
                    slot_positions.append(clamped)
                else:
                    slot_positions.append(n_blocks)
                pos += step

        chosen_slots = sorted(slot_positions[: len(extra_inline)])
        offset = 0
        for img_idx, (slot_idx, img_path) in enumerate(zip(chosen_slots, extra_inline)):
            anchor_idx = len(local_images)
            local_images.append(img_path)
            caption = _clean_caption_title(img_path)
            img_block = ("img", f"<p>[[UPLOAD_LOCAL_IMG_{anchor_idx}]]</p>")
            cap_block = (
                "caption",
                f'<p style="margin:0 0 22px 0;text-align:center;font-size:12.5px;line-height:1.5;color:#64748B;">图{img_idx + 1}｜{html.escape(caption)}</p>',
            )
            insert_at = slot_idx + offset
            parsed_blocks.insert(insert_at, img_block)
            parsed_blocks.insert(insert_at + 1, cap_block)
            offset += 2

    blocks = [block_html for _, block_html in parsed_blocks]
    wrapped = (
        '<section id="article-content" style="font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Hiragino Sans GB\',\'Microsoft YaHei\',sans-serif;'
        'font-size:15px;line-height:1.8;color:#222831;letter-spacing:0.35px;word-wrap:break-word;text-align:left;">\n'
        + "\n".join(blocks)
        + "\n</section>"
    )
    plain = html_to_plain_text(wrapped)
    summary = _extract_auto_summary(raw, plain_paragraphs)
    return wrapped, plain, local_images, selected_title, summary


def build_wechat_preview_html(
    title: str,
    summary: str,
    html_with_anchors: str,
    inline_images: list[Path],
    out_html_path: Path,
) -> str:
    """Build a standalone preview/copy HTML package compatible with parse_wechat_html_package()."""
    out_dir = out_html_path.expanduser().resolve().parent
    rendered_article = html_with_anchors
    img_names: list[str] = []

    for idx, img_path in enumerate(inline_images):
        resolved_img = img_path.expanduser().resolve()
        try:
            rel_src = Path(os.path.relpath(resolved_img, out_dir)).as_posix()
        except ValueError:
            rel_src = resolved_img.as_posix()
        img_names.append(resolved_img.name)
        caption = html.escape(_clean_caption_title(resolved_img))
        img_tag = (
            '<p style="margin:0 0 8px 0;text-align:center;">'
            f'<img src="{html.escape(rel_src)}" alt="{caption}" data-local-img="{html.escape(resolved_img.name)}" '
            'style="display:block;width:100%;max-width:100%;height:auto;margin:0 auto;border-radius:10px;border:1px solid #DCE7F7;">'
            "</p>"
        )
        rendered_article = rendered_article.replace(
            f"<p>[[UPLOAD_LOCAL_IMG_{idx}]]</p>", img_tag
        )

    img_list_html = (
        "、".join(
            f'<span style="font-family:Consolas,monospace;">{html.escape(n)}</span>'
            for n in img_names
        )
        if img_names
        else "无本地插图"
    )

    escaped_title = html.escape(title or "未命名公众号图文")
    escaped_summary = html.escape(summary or "")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="description" content="{escaped_summary}">
<title>{escaped_title}</title>
<style>
  body {{
    margin: 0;
    padding: 24px 16px 48px;
    background: #F4F7FB;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    color: #1E293B;
  }}
  .toolbar-card {{
    max-width: 720px;
    margin: 0 auto 20px;
    background: #FFFFFF;
    border: 1px solid #DBE6F5;
    border-radius: 14px;
    padding: 18px 20px;
    box-shadow: 0 6px 20px rgba(72, 122, 209, 0.08);
  }}
  .toolbar-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
  }}
  .toolbar-title {{
    font-size: 16px;
    font-weight: 700;
    color: #0D1117;
  }}
  .btn-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .copy-btn {{
    border: none;
    border-radius: 8px;
    padding: 9px 14px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    background: #487AD1;
    color: #FFFFFF;
  }}
  .copy-btn.secondary {{
    background: #EEF4FD;
    color: #2B5CB8;
    border: 1px solid #C5DAF9;
  }}
  .meta-box {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 13px;
    line-height: 1.65;
    color: #334155;
  }}
  .meta-box div + div {{ margin-top: 6px; }}
  .meta-label {{ font-weight: 700; color: #0D1117; }}
  .copy-tip {{ margin-top: 10px; font-size: 12.5px; color: #0F8A5F; min-height: 18px; }}
  .preview-shell {{
    max-width: 720px;
    margin: 0 auto;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 28px 24px 36px;
    box-shadow: 0 8px 26px rgba(15, 23, 42, 0.05);
  }}
</style>
</head>
<body>

<div class="toolbar-card">
  <div class="toolbar-head">
    <div class="toolbar-title">公众号图文排版包（自动生成 · 纯草稿交付 · 兼容微信公众平台）</div>
    <div class="btn-row">
      <button class="copy-btn" onclick="copyRichArticle()">一键复制正文排版（可直接粘贴进公众号编辑器）</button>
      <button class="copy-btn secondary" onclick="copyPlainText('title-text', '主标题')">复制主标题</button>
      <button class="copy-btn secondary" onclick="copyPlainText('summary-text', '推荐摘要')">复制摘要</button>
    </div>
  </div>
  <div class="meta-box">
    <div><span class="meta-label">主标题：</span><span id="title-text">{escaped_title}</span></div>
    <div><span class="meta-label">推荐摘要：</span><span id="summary-text">{escaped_summary}</span></div>
    <div><span class="meta-label">本地配图：</span>{img_list_html}</div>
  </div>
  <div id="copy-status" class="copy-tip"></div>
</div>

<div class="preview-shell">
{rendered_article}
</div>

<script>
function setStatus(msg) {{
  document.getElementById('copy-status').textContent = msg;
}}
function copyPlainText(id, label) {{
  const txt = document.getElementById(id).innerText.trim();
  navigator.clipboard.writeText(txt).then(() => {{
    setStatus('已复制' + label + '：' + txt);
  }}).catch(() => {{
    setStatus('复制失败，请手动选中' + label + '复制。');
  }});
}}
async function copyRichArticle() {{
  const el = document.getElementById('article-content');
  const htmlStr = el.outerHTML;
  const plain = el.innerText;
  try {{
    if (navigator.clipboard && window.ClipboardItem) {{
      const item = new ClipboardItem({{
        'text/html': new Blob([htmlStr], {{ type: 'text/html' }}),
        'text/plain': new Blob([plain], {{ type: 'text/plain' }})
      }});
      await navigator.clipboard.write([item]);
      setStatus('已复制公众号富文本排版！可直接 Ctrl+V 粘贴至微信公众平台编辑器。');
      return;
    }}
  }} catch (e) {{}}
  const range = document.createRange();
  range.selectNodeContents(el);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  document.execCommand('copy');
  sel.removeAllRanges();
  setStatus('已通过选区复制正文排版，请直接粘贴至微信公众平台编辑器。');
}}
</script>
</body>
</html>
"""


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
