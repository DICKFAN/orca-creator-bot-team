#!/usr/bin/env python3
"""Low-context batch topic fetcher for Orca Creator Bot Team (stdlib only)."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

MAX_BODY_BYTES = 2_000_000
DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / "cache"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

SKIP_URL_PARTS = (
    "javascript:",
    "mailto:",
    "tel:",
    "/login",
    "/signin",
    "/signup",
    "/register",
    "/auth",
    "beian.mps.gov.cn",
    "beian.miit.gov.cn",
    "/privacy",
    "/terms",
    "/cookie",
)
SKIP_ANCHOR_EXACT = {
    "隐私政策",
    "用户协议",
    "服务条款",
    "关于我们",
    "联系我们",
    "登录",
    "注册",
    "privacy policy",
    "terms of service",
    "sign in",
    "sign up",
    "log in",
}

RE_COMMENT = re.compile(r"<!--[\s\S]*?-->")
RE_NOISE_TAGS = re.compile(
    r"<(script|style|noscript|svg|nav|footer)\b[^>]*>[\s\S]*?</\1>",
    re.IGNORECASE,
)
RE_JSON_LD = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)
RE_TITLE = re.compile(r"<title\b[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
RE_META = re.compile(r"<meta\b([^>]+)>", re.IGNORECASE)
RE_HEADING = re.compile(r"<h[1-3]\b[^>]*>([\s\S]*?)</h[1-3]>", re.IGNORECASE)
RE_ANCHOR = re.compile(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>([\s\S]*?)</a>', re.IGNORECASE)
RE_TAGS = re.compile(r"<[^>]+>")
RE_ANTIBOT_STRONG = re.compile(
    r"(?:_cf_chl_opt|cf-chl-bypass|challenge-platform|id=[\"']challenge-form[\"']|"
    r"cf-turnstile|verify you are human|just a moment\.\.\.|attention required!\s*\|\s*cloudflare|"
    r"请完成安全验证|g-recaptcha|h-captcha)",
    re.IGNORECASE,
)


def clean_text(raw: str, max_len: int = 0) -> str:
    """Strip HTML tags, unescape entities, collapse whitespace, and optionally truncate."""
    if not raw:
        return ""
    stripped = RE_TAGS.sub(" ", raw)
    unescaped = html.unescape(stripped)
    collapsed = re.sub(r"\s+", " ", unescaped).strip()
    if max_len > 0 and len(collapsed) > max_len:
        if max_len <= 3:
            return collapsed[:max_len]
        return collapsed[: max_len - 3].rstrip() + "..."
    return collapsed


def resolve_url(base_url: str, href: str) -> str:
    """Resolve relative links cleanly and ignore empty/fragment-only links."""
    href_clean = html.unescape((href or "").strip())
    if not href_clean or href_clean.startswith("#"):
        return ""
    lower = href_clean.lower()
    if lower.startswith(("javascript:", "mailto:", "tel:", "data:")):
        return ""
    return urllib.parse.urljoin(base_url, href_clean)


def local_tag_name(tag: str) -> str:
    """Strip XML namespace prefix from an ElementTree tag."""
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def extract_charset(content_type: str, raw_bytes: bytes) -> str:
    """Detect charset from Content-Type header or HTML meta tag."""
    m = re.search(r"charset=([A-Za-z0-9_-]+)", content_type or "", re.IGNORECASE)
    if m:
        return m.group(1)
    head = raw_bytes[:2048].decode("ascii", errors="ignore")
    m2 = re.search(r'charset=["\']?([A-Za-z0-9_-]+)', head, re.IGNORECASE)
    if m2:
        return m2.group(1)
    return "utf-8"


def fetch_url_bytes(url: str, timeout: float) -> tuple[int, str, str, bytes]:
    """Perform a read-only GET request capped at MAX_BODY_BYTES."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200) or 200
        final_url = resp.geturl() or url
        content_type = resp.headers.get("Content-Type") or ""
        body = resp.read(MAX_BODY_BYTES)
        return status, final_url, content_type, body


def looks_like_antibot(html_text: str, page_title: str) -> str | None:
    """Detect anti-bot / CAPTCHA gate without attempting any bypass."""
    title_l = (page_title or "").lower()
    if any(
        marker in title_l
        for marker in ("just a moment", "attention required", "verify you are human", "security check")
    ):
        return "命中反爬/人机验证页面（已按规则停止抓取，不绕过验证）"
    if RE_ANTIBOT_STRONG.search(html_text[:25000]):
        return "页面包含人机校验或安全挑战标记（已按规则停止抓取，不绕过验证）"
    return None


def parse_rss_or_atom(xml_text: str, base_url: str, max_items: int, max_snippet: int) -> dict[str, Any]:
    """Parse RSS 2.0 / RSS 1.0 / Atom XML feed into normalized items."""
    cleaned_xml = re.sub(r"<!DOCTYPE[^>]*>", "", xml_text, flags=re.IGNORECASE)
    root = ET.fromstring(cleaned_xml)
    root_name = local_tag_name(root.tag)

    feed_title = ""
    items: list[dict[str, str]] = []

    if root_name == "feed":
        for child in root:
            if local_tag_name(child.tag) == "title" and child.text:
                feed_title = clean_text(child.text, 120)
                break
        entries = [el for el in root if local_tag_name(el.tag) == "entry"]
        for entry in entries:
            title = ""
            link = ""
            pub = ""
            snippet = ""
            for child in entry:
                cname = local_tag_name(child.tag)
                if cname == "title" and not title:
                    title = clean_text("".join(child.itertext()), 160)
                elif cname == "link":
                    href = child.attrib.get("href", "")
                    rel = (child.attrib.get("rel") or "alternate").lower()
                    if href and (rel == "alternate" or not link):
                        link = resolve_url(base_url, href)
                elif cname in ("published", "updated") and not pub:
                    pub = clean_text("".join(child.itertext()), 40)
                elif cname in ("summary", "content") and not snippet:
                    snippet = clean_text("".join(child.itertext()), max_snippet)
            if title or link:
                items.append(
                    {
                        "title": title or link,
                        "url": link,
                        "published": pub,
                        "snippet": snippet,
                    }
                )
            if len(items) >= max_items:
                break
    else:
        channel = None
        for child in root:
            if local_tag_name(child.tag) == "channel":
                channel = child
                break
        containers = list(channel) if channel is not None else list(root)
        item_els = [el for el in containers if local_tag_name(el.tag) == "item"]
        for child in containers:
            if local_tag_name(child.tag) == "title" and child.text:
                feed_title = clean_text(child.text, 120)
                break
        for el in item_els:
            title = ""
            link = ""
            pub = ""
            snippet = ""
            for child in el:
                cname = local_tag_name(child.tag)
                if cname == "title" and not title:
                    title = clean_text("".join(child.itertext()), 160)
                elif cname == "link" and not link:
                    raw_link = (child.text or "") or child.attrib.get("href", "")
                    link = resolve_url(base_url, raw_link)
                elif cname in ("pubdate", "date", "published", "updated") and not pub:
                    pub = clean_text("".join(child.itertext()), 40)
                elif cname in ("description", "encoded", "summary") and not snippet:
                    snippet = clean_text("".join(child.itertext()), max_snippet)
            if title or link:
                items.append(
                    {
                        "title": title or link,
                        "url": link,
                        "published": pub,
                        "snippet": snippet,
                    }
                )
            if len(items) >= max_items:
                break

    return {
        "extractor": "rss-atom",
        "page_title": feed_title,
        "items": items,
    }


def _first_str(obj: dict[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def parse_json_payload(raw_text: str, base_url: str, max_items: int, max_snippet: int) -> dict[str, Any]:
    """Normalize public JSON API payloads containing item arrays."""
    data = json.loads(raw_text)
    rows: list[Any] = []
    title_hint = ""

    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        title_hint = _first_str(data, ("title", "name", "feed_title"))
        for key in ("items", "data", "articles", "results", "hits", "stories", "posts", "list", "entries"):
            val = data.get(key)
            if isinstance(val, list):
                rows = val
                break
            if isinstance(val, dict):
                for subk in ("items", "list", "results", "stories", "articles"):
                    if isinstance(val.get(subk), list):
                        rows = val[subk]
                        break
                if rows:
                    break

    items: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        t = clean_text(_first_str(row, ("title", "name", "headline", "subject")), 160)
        u = resolve_url(
            base_url,
            _first_str(row, ("url", "link", "html_url", "permalink", "story_url")),
        )
        pub = clean_text(
            _first_str(
                row,
                ("published_at", "published", "pubDate", "created_at", "date", "time", "createdAt"),
            ),
            40,
        )
        snip = clean_text(
            _first_str(row, ("summary", "description", "snippet", "excerpt", "content_text", "text")),
            max_snippet,
        )
        if not snip:
            metric_bits: list[str] = []
            for mk, label in (
                ("score", "score"),
                ("points", "pts"),
                ("likes", "赞"),
                ("comments", "评"),
                ("num_comments", "评"),
                ("views", "看"),
            ):
                if isinstance(row.get(mk), (int, float)):
                    metric_bits.append(f"{label}:{int(row[mk])}")
            if metric_bits:
                snip = " ".join(metric_bits)
        if t or u:
            items.append({"title": t or u, "url": u, "published": pub, "snippet": snip})
        if len(items) >= max_items:
            break

    return {
        "extractor": "json-api",
        "page_title": title_hint,
        "items": items,
    }


def _collect_jsonld_items(node: Any, base_url: str, max_snippet: int, out: list[dict[str, str]]) -> None:
    if isinstance(node, list):
        for child in node:
            _collect_jsonld_items(child, base_url, max_snippet, out)
        return
    if not isinstance(node, dict):
        return

    if "@graph" in node:
        _collect_jsonld_items(node["@graph"], base_url, max_snippet, out)

    raw_type = node.get("@type")
    types = raw_type if isinstance(raw_type, list) else [raw_type]
    types_lower = {str(t).lower() for t in types if t}

    if "itemlist" in types_lower and isinstance(node.get("itemListElement"), list):
        for elem in node["itemListElement"]:
            if not isinstance(elem, dict):
                continue
            target = elem.get("item") if isinstance(elem.get("item"), dict) else elem
            title = clean_text(
                str(target.get("headline") or target.get("name") or elem.get("name") or ""),
                160,
            )
            raw_url = (
                target.get("url")
                or target.get("@id")
                or elem.get("url")
                or ""
            )
            if isinstance(raw_url, dict):
                raw_url = raw_url.get("@id") or raw_url.get("url") or ""
            url = resolve_url(base_url, str(raw_url))
            pub = clean_text(str(target.get("datePublished") or elem.get("datePublished") or ""), 40)
            snip = clean_text(str(target.get("description") or elem.get("description") or ""), max_snippet)
            if title or url:
                out.append({"title": title or url, "url": url, "published": pub, "snippet": snip})
        return

    if types_lower & {"newsarticle", "article", "blogposting", "socialmediaposting"}:
        title = clean_text(str(node.get("headline") or node.get("name") or ""), 160)
        main_ent = node.get("mainEntityOfPage")
        raw_url = node.get("url") or (
            main_ent.get("@id") if isinstance(main_ent, dict) else main_ent
        ) or ""
        url = resolve_url(base_url, str(raw_url))
        pub = clean_text(str(node.get("datePublished") or node.get("dateModified") or ""), 40)
        snip = clean_text(str(node.get("description") or ""), max_snippet)
        if title or url:
            out.append({"title": title or url, "url": url, "published": pub, "snippet": snip})


def parse_html_page(html_text: str, base_url: str, max_items: int, max_snippet: int) -> dict[str, Any]:
    """Extract structured items via JSON-LD first, then compact HTML fallback."""
    title_match = RE_TITLE.search(html_text)
    page_title = clean_text(title_match.group(1), 160) if title_match else ""

    meta_desc = ""
    meta_pub = ""
    for m in RE_META.finditer(html_text[:40000]):
        attrs = m.group(1)
        name_m = re.search(r'(?:name|property)=["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        cont_m = re.search(r'content=["\']([^"\']*)["\']', attrs, re.IGNORECASE)
        if not name_m or not cont_m:
            continue
        key = name_m.group(1).strip().lower()
        val = cont_m.group(1).strip()
        if key in ("description", "og:description", "twitter:description") and not meta_desc:
            meta_desc = clean_text(val, max_snippet)
        elif key in ("article:published_time", "og:updated_time", "pubdate", "date") and not meta_pub:
            meta_pub = clean_text(val, 40)

    # Priority 1: Schema.org JSON-LD
    jsonld_items: list[dict[str, str]] = []
    for jm in RE_JSON_LD.finditer(html_text):
        raw_json = jm.group(1).strip()
        if not raw_json:
            continue
        try:
            parsed = json.loads(raw_json)
        except ValueError:
            continue
        _collect_jsonld_items(parsed, base_url, max_snippet, jsonld_items)

    deduped_ld: list[dict[str, str]] = []
    seen_ld: set[tuple[str, str]] = set()
    for it in jsonld_items:
        sig = (it["url"], it["title"])
        if sig in seen_ld:
            continue
        seen_ld.add(sig)
        if not it["published"] and meta_pub:
            it["published"] = meta_pub
        deduped_ld.append(it)
        if len(deduped_ld) >= max_items:
            break

    if deduped_ld:
        return {
            "extractor": "json-ld",
            "page_title": page_title,
            "page_description": meta_desc,
            "items": deduped_ld,
        }

    # Priority 2: Generic HTML fallback (noise-stripped)
    stripped = RE_COMMENT.sub(" ", html_text)
    stripped = RE_NOISE_TAGS.sub(" ", stripped)

    items: list[dict[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for href, inner in RE_ANCHOR.findall(stripped):
        full_url = resolve_url(base_url, href)
        if not full_url:
            continue
        url_l = full_url.lower()
        if any(part in url_l for part in SKIP_URL_PARTS):
            continue
        anchor_text = clean_text(inner, 160)
        if len(anchor_text) < 8 or anchor_text.lower() in SKIP_ANCHOR_EXACT:
            continue
        sig = (full_url, anchor_text)
        if sig in seen_pairs:
            continue
        seen_pairs.add(sig)
        items.append(
            {
                "title": anchor_text,
                "url": full_url,
                "published": meta_pub,
                "snippet": "",
            }
        )
        if len(items) >= max_items:
            break

    if not items:
        headings: list[str] = []
        for h_inner in RE_HEADING.findall(stripped):
            htxt = clean_text(h_inner, 120)
            if htxt and htxt not in headings:
                headings.append(htxt)
            if len(headings) >= 5:
                break
        if page_title or meta_desc or headings:
            snip = meta_desc or clean_text(" / ".join(headings), max_snippet)
            items.append(
                {
                    "title": page_title or (headings[0] if headings else base_url),
                    "url": base_url,
                    "published": meta_pub,
                    "snippet": snip,
                }
            )

    return {
        "extractor": "html-fallback",
        "page_title": page_title,
        "page_description": meta_desc,
        "items": items,
    }


def fetch_source(url: str, timeout: float, max_items: int, max_snippet: int) -> dict[str, Any]:
    """Fetch and extract compact structured items from one URL without raising."""
    try:
        status_code, final_url, content_type, body = fetch_url_bytes(url, timeout)
    except urllib.error.HTTPError as exc:
        return {
            "source_url": url,
            "final_url": url,
            "status": "error",
            "http_status": exc.code,
            "extractor": "none",
            "page_title": "",
            "error": f"HTTP {exc.code}: {exc.reason}",
            "items": [],
        }
    except urllib.error.URLError as exc:
        return {
            "source_url": url,
            "final_url": url,
            "status": "error",
            "http_status": 0,
            "extractor": "none",
            "page_title": "",
            "error": f"网络错误: {exc.reason}",
            "items": [],
        }
    except TimeoutError:
        return {
            "source_url": url,
            "final_url": url,
            "status": "error",
            "http_status": 0,
            "extractor": "none",
            "page_title": "",
            "error": f"请求超时（>{timeout:g}s）",
            "items": [],
        }
    except Exception as exc:
        return {
            "source_url": url,
            "final_url": url,
            "status": "error",
            "http_status": 0,
            "extractor": "none",
            "page_title": "",
            "error": f"读取失败: {exc}",
            "items": [],
        }

    charset = extract_charset(content_type, body)
    text = body.decode(charset, errors="replace")
    ct_lower = content_type.lower()
    head_l = text.lstrip()[:64].lower()

    try:
        if (
            "xml" in ct_lower
            or "rss" in ct_lower
            or "atom" in ct_lower
            or head_l.startswith(("<?xml", "<rss", "<feed", "<rdf:rdf"))
        ):
            parsed = parse_rss_or_atom(text, final_url, max_items, max_snippet)
        elif "json" in ct_lower or head_l.startswith(("{", "[")):
            parsed = parse_json_payload(text, final_url, max_items, max_snippet)
        else:
            title_m = RE_TITLE.search(text)
            title_txt = clean_text(title_m.group(1), 160) if title_m else ""
            antibot_msg = looks_like_antibot(text, title_txt)
            if antibot_msg:
                return {
                    "source_url": url,
                    "final_url": final_url,
                    "status": "error",
                    "http_status": status_code,
                    "extractor": "blocked",
                    "page_title": title_txt,
                    "error": antibot_msg,
                    "items": [],
                }
            parsed = parse_html_page(text, final_url, max_items, max_snippet)
    except Exception as exc:
        return {
            "source_url": url,
            "final_url": final_url,
            "status": "error",
            "http_status": status_code,
            "extractor": "parse-error",
            "page_title": "",
            "error": f"解析失败: {exc}",
            "items": [],
        }

    return {
        "source_url": url,
        "final_url": final_url,
        "status": "ok",
        "http_status": status_code,
        "extractor": parsed.get("extractor", ""),
        "page_title": parsed.get("page_title", ""),
        "items": parsed.get("items", [])[:max_items],
    }


def fetch_hn_top(count: int, timeout: float, max_snippet: int) -> dict[str, Any]:
    """Fetch top N stories from the official public Hacker News Firebase API."""
    api_url = "https://hacker-news.firebaseio.com/v0/topstories.json"
    try:
        status_code, _, _, body = fetch_url_bytes(api_url, timeout)
        ids = json.loads(body.decode("utf-8", errors="replace"))
        if not isinstance(ids, list):
            raise ValueError("topstories 返回格式非数组")
        target_ids = [int(i) for i in ids[:count]]
    except Exception as exc:
        return {
            "source_url": api_url,
            "final_url": api_url,
            "status": "error",
            "http_status": 0,
            "extractor": "hackernews-api",
            "page_title": f"Hacker News Top {count}",
            "error": f"获取 HN 榜单失败: {exc}",
            "items": [],
        }

    def fetch_item(item_id: int) -> dict[str, str] | None:
        item_url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
        try:
            _, _, _, ibody = fetch_url_bytes(item_url, timeout)
            obj = json.loads(ibody.decode("utf-8", errors="replace"))
        except Exception:
            return None
        if not isinstance(obj, dict) or obj.get("deleted") or obj.get("dead"):
            return None
        title = clean_text(str(obj.get("title") or ""), 160)
        story_url = str(obj.get("url") or f"https://news.ycombinator.com/item?id={item_id}")
        ts = obj.get("time")
        pub = ""
        if isinstance(ts, (int, float)):
            pub = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).astimezone().strftime(
                "%Y-%m-%d %H:%M"
            )
        score = int(obj.get("score") or 0)
        desc = int(obj.get("descendants") or 0)
        snip = clean_text(f"HN 热度: {score} 分 / {desc} 评论", max_snippet)
        return {"title": title or story_url, "url": story_url, "published": pub, "snippet": snip}

    items: list[dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for res in pool.map(fetch_item, target_ids):
            if res is not None:
                items.append(res)

    return {
        "source_url": api_url,
        "final_url": api_url,
        "status": "ok" if items else "error",
        "http_status": status_code,
        "extractor": "hackernews-api",
        "page_title": f"Hacker News Top {len(items)}",
        "items": items,
        **({} if items else {"error": "未获取到有效 HN 条目"}),
    }


def load_urls_file(path: Path) -> list[str]:
    """Read URLs from a text file, ignoring blanks and # comments."""
    if not path.is_file():
        raise SystemExit(f"未找到 URL 列表文件: {path}")
    urls: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        urls.append(line)
    return urls


def render_markdown_digest(digest: dict[str, Any], cache_path: Path, max_stdout_chars: int) -> str:
    """Format a compact Markdown summary strictly bounded by max_stdout_chars."""
    lines: list[str] = [
        (
            f"缓存文件: {cache_path} | 来源: {digest['source_count']} 个 | "
            f"成功: {digest['ok_count']} | 提取条目: {digest['total_items']} 条"
        ),
        "",
    ]
    for idx, src in enumerate(digest["sources"], 1):
        heading = src.get("page_title") or src.get("source_url")
        if src.get("status") != "ok":
            lines.append(
                f"## {idx}. {heading} [失败: {src.get('error', '未知错误')}] ({src.get('source_url')})"
            )
            lines.append("")
            continue
        lines.append(
            f"## {idx}. {heading} ({src.get('extractor')}, {len(src.get('items', []))} 条) - {src.get('source_url')}"
        )
        for j, it in enumerate(src.get("items", []), 1):
            pub_part = f" [{it['published']}]" if it.get("published") else ""
            snip_part = f" ({it['snippet']})" if it.get("snippet") else ""
            lines.append(f"{j}. {it['title']} — {it['url']}{pub_part}{snip_part}")
        lines.append("")

    rendered = "\n".join(lines).rstrip()
    if max_stdout_chars > 0 and len(rendered) > max_stdout_chars:
        suffix = "\n... [已截断，完整条目请用脚本按字段读取缓存 JSON]"
        budget = max(0, max_stdout_chars - len(suffix))
        rendered = rendered[:budget].rstrip() + suffix
    return rendered


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="低上下文消耗的批量选题抓取与精简摘要工具（纯标准库，只读抓取并落盘 JSON）。"
    )
    parser.add_argument(
        "--url",
        action="append",
        dest="urls",
        default=[],
        help="要抓取的网页、RSS/Atom 或公开 JSON API 地址（可多次传入）",
    )
    parser.add_argument(
        "--urls-file",
        type=Path,
        help="包含待抓取 URL 列表的文件（每行一个，支持 # 注释）",
    )
    parser.add_argument(
        "--hn",
        type=int,
        default=0,
        help="额外抓取 Hacker News 官方 API Top N 条目（如 --hn 10）",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=15,
        help="每个来源最多提取的条目数（默认 15）",
    )
    parser.add_argument(
        "--max-snippet",
        type=int,
        default=140,
        help="每条摘要最大字符数（默认 140）",
    )
    parser.add_argument(
        "--max-stdout-chars",
        type=int,
        default=3800,
        help="Markdown 标准输出最大字符上限（默认 3800，防撑爆模型上下文）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=12.0,
        help="单个 HTTP 请求超时秒数（默认 12.0）",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="完整结构化 JSON 落盘路径（默认写入 topic-fetcher/cache/YYYY-MM-DD-HHMMSS-digest.json）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="向标准输出打印结构化 JSON 摘要（不截断 JSON 语法）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    urls: list[str] = []
    seen_urls: set[str] = set()
    raw_inputs = list(args.urls or [])
    if args.urls_file:
        raw_inputs.extend(load_urls_file(args.urls_file))

    for u in raw_inputs:
        cleaned = u.strip()
        if cleaned and cleaned not in seen_urls:
            seen_urls.add(cleaned)
            urls.append(cleaned)

    if not urls and args.hn <= 0:
        parser.error("请至少提供一个 --url、--urls-file 或大于 0 的 --hn 参数。")

    sources: list[dict[str, Any]] = []
    if urls:
        workers = min(4, len(urls))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            sources.extend(
                pool.map(
                    lambda u: fetch_source(u, args.timeout, args.max_items, args.max_snippet),
                    urls,
                )
            )
    if args.hn > 0:
        sources.append(fetch_hn_top(args.hn, args.timeout, args.max_snippet))

    now_local = dt.datetime.now().astimezone()
    out_path = args.out
    if out_path is None:
        out_path = DEFAULT_CACHE_DIR / f"{now_local.strftime('%Y-%m-%d-%H%M%S')}-digest.json"
    out_path = out_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ok_count = sum(1 for s in sources if s.get("status") == "ok")
    total_items = sum(len(s.get("items") or []) for s in sources)
    digest: dict[str, Any] = {
        "generated_at": now_local.isoformat(timespec="seconds"),
        "cache_file": str(out_path),
        "source_count": len(sources),
        "ok_count": ok_count,
        "total_items": total_items,
        "sources": sources,
    }
    out_path.write_text(json.dumps(digest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(digest, ensure_ascii=False, indent=2))
    else:
        print(render_markdown_digest(digest, out_path, args.max_stdout_chars))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
