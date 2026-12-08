#!/usr/bin/env python3
"""One-command mechanical acceptance checker for creator-team deliverables."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


DEFAULT_WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"

DEFAULT_FORBIDDEN_PHRASES = [
    "在这个信息爆炸的时代",
    "随着 AI 技术的飞速发展",
    "随着AI技术的飞速发展",
    "众所周知",
    "不得不说",
    "赋能",
    "抓手",
    "闭环",
    "重塑",
    "生态矩阵",
    "赛道颠覆",
    "弯道超车",
    "让我们拭目以待",
    "未来可期",
    "你学会了吗",
    "欢迎在评论区留言",
    "全网第一",
    "绝对有效",
    "100%赚钱",
]

PLATFORM_LIMITS: dict[str, dict[str, Any]] = {
    "wechat": {"label": "公众号", "min": 1500, "max": 2800},
    "xhs": {"label": "小红书", "min": 400, "max": 800, "title_max": 20},
    "bilibili": {"label": "B站 / YouTube 口播", "min": 1100, "max": 1600},
    "x": {"label": "X 长帖串", "tweet_max": 140},
}

RE_URL = re.compile(r"https?://[^\s\)\]>\"'，。；、]+")
RE_DATE_FILENAME = re.compile(r"^\d{4}-\d{2}-\d{2}-.+\.md$")
RE_META_HEADING = re.compile(
    r"^##\s*(?:\d+[.、\s]*)?(?:【待核实】|待核实|去\s*AI\s*味|.*自检|完成证明|30\s*天去重)"
)
RE_INTERNAL_TOKEN = re.compile(
    r"(?:\b(?:TODO|FIXME|XXX|TBD)\b|@?(?:content-lead|topic-researcher|scriptwriter|distribution-ops)\b)",
    re.IGNORECASE,
)


def detect_type(file_path: Path, explicit_type: str) -> str:
    if explicit_type != "auto":
        return explicit_type
    parts = [p.lower() for p in file_path.parts]
    for role in ("research", "script", "distribution", "lead"):
        if role in parts:
            return role
    name_lower = file_path.name.lower()
    if "选题" in name_lower:
        return "research"
    if any(k in name_lower for k in ("图文", "脚本", "长文", "长帖")):
        return "script"
    if any(k in name_lower for k in ("分发", "复盘", "改写", "邮件")):
        return "distribution"
    return "lead"


def detect_platform(
    file_path: Path,
    text: str,
    deliverable_type: str,
    explicit_platform: str,
) -> str | None:
    if explicit_platform != "auto":
        return explicit_platform
    if deliverable_type == "research":
        return None
    head = file_path.name + "\n" + "\n".join(text.splitlines()[:45])
    if "公众号" in head or "wechat" in head.lower():
        return "wechat"
    if "小红书" in head or "xhs" in head.lower():
        return "xhs"
    if any(k in head for k in ("B站", "YouTube", "口播", "bilibili")):
        return "bilibili"
    if any(k in head for k in ("长帖串", "Thread", "X 平台长帖", "X长帖")):
        return "x"
    return None


def load_forbidden_phrases(style_card_path: Path) -> list[str]:
    """Parse Section 3 forbidden phrases from style-memory-card.md and merge defaults."""
    phrases: list[str] = list(DEFAULT_FORBIDDEN_PHRASES)
    seen = set(phrases)
    if not style_card_path.is_file():
        return phrases

    text = style_card_path.read_text(encoding="utf-8", errors="replace")
    in_sec3 = False
    sec3_lines: list[str] = []
    for line in text.splitlines():
        if re.match(r"^##\s*3\.", line):
            in_sec3 = True
            continue
        if in_sec3 and (line.strip() == "---" or re.match(r"^##\s+", line)):
            break
        if in_sec3:
            sec3_lines.append(line)

    sec3_text = "\n".join(sec3_lines)
    for m in re.finditer(r"[“\"]([^”\"\n]+)[”\"]", sec3_text):
        raw_chunk = m.group(1).strip()
        for part in raw_chunk.split("/"):
            item = part.strip(" ！!。.?？，,")
            if item and item not in seen and "微信号" not in item:
                seen.add(item)
                phrases.append(item)
    return phrases


def extract_sections(lines: list[str]) -> dict[str, Any]:
    """Split deliverable into publishable content, body, titles, covers, and trailing meta."""
    meta_start_idx = len(lines)
    for idx, line in enumerate(lines):
        if RE_META_HEADING.match(line.strip()):
            meta_start_idx = idx
            break

    # Publishable slice excludes trailing self-check/proof/pending-fact sections.
    publishable_lines = lines[:meta_start_idx]

    # Body extraction priority:
    # 1) <!-- 正文开始 --> ... <!-- 正文结束 -->
    # 2) ## 4. / ## .*正文 ... before next ## or ### 配图
    # 3) publishable_lines as fallback
    body_start = None
    body_end = None
    for idx, line in enumerate(lines):
        if "<!-- 正文开始 -->" in line and body_start is None:
            body_start = idx + 1
        elif "<!-- 正文结束 -->" in line and body_start is not None:
            body_end = idx
            break

    if body_start is not None:
        if body_end is None:
            body_end = meta_start_idx
        body_lines = lines[body_start:body_end]
        body_mode = "markers"
    else:
        sec_start = None
        for idx, line in enumerate(publishable_lines):
            if re.match(r"^##\s*(?:4\.|.*正文)", line):
                sec_start = idx + 1
                break
        if sec_start is not None:
            sec_end = len(publishable_lines)
            for idx in range(sec_start, len(publishable_lines)):
                if re.match(r"^##\s+", publishable_lines[idx]) or re.match(
                    r"^###\s*配图", publishable_lines[idx]
                ):
                    sec_end = idx
                    break
            body_lines = publishable_lines[sec_start:sec_end]
            body_mode = "section_4"
        else:
            body_lines = publishable_lines
            body_mode = "publishable_fallback"

    # Extract Section 2 titles & cover lines (before ## 3.)
    titles: list[tuple[int, str]] = []
    covers: list[tuple[int, str]] = []
    in_titles = False
    in_covers = False
    for idx, line in enumerate(publishable_lines, 1):
        s = line.strip()
        if re.match(r"^###\s*备选标题", s):
            in_titles = True
            in_covers = False
            continue
        if re.match(r"^###\s*.*封面", s):
            in_covers = True
            in_titles = False
            continue
        if re.match(r"^##\s+", s) or s == "---":
            in_titles = False
            in_covers = False
            continue
        if in_titles and re.match(r"^\d+[.、)]", s):
            cleaned = re.sub(r"^\d+[.、)]\s*(?:\*\*[^*]+\*\*[：:]\s*)?", "", s)
            cleaned = re.sub(r"\s*[（(]\s*\d+\s*字\s*[)）]\s*$", "", cleaned).strip()
            titles.append((idx, cleaned))
        if in_covers and re.match(r"^(?:[-*]|\d+[.、)])\s*\*\*(?:封面|方案)", s):
            covers.append((idx, s))

    return {
        "meta_start_idx": meta_start_idx,
        "publishable_lines": publishable_lines,
        "body_lines": body_lines,
        "body_mode": body_mode,
        "titles": titles,
        "covers": covers,
    }


def count_body_chars(body_lines: list[str]) -> tuple[int, int]:
    """Compute (pure_text_chars, raw_non_ws_chars) on body lines."""
    pure_parts: list[str] = []
    raw_lines: list[str] = []
    for line in body_lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("<!--") and s.endswith("-->"):
            continue
        if re.match(r"^>.*字数统计说明", s):
            continue
        if re.match(r"^\|?[-:\s|]+\|$", s):
            continue
        raw_lines.append(line)
        cleaned = line
        cleaned = re.sub(r"<!--.*?-->", "", cleaned)
        cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned)
        cleaned = re.sub(r"^\s*>\s?", "", cleaned)
        cleaned = re.sub(r"^\s*[-*+]\s+", "", cleaned)
        cleaned = re.sub(r"^\s*\d+\.\s+", "", cleaned)
        cleaned = cleaned.replace("|", "").replace("**", "").replace("__", "").replace("`", "")
        cleaned = re.sub(r"\s+", "", cleaned)
        pure_parts.append(cleaned)

    pure_text = "".join(pure_parts)
    raw_non_ws = re.sub(r"\s+", "", "\n".join(raw_lines))
    return len(pure_text), len(raw_non_ws)


def clean_url(url: str) -> str:
    return url.rstrip(".,;:!?`'\"）)]")


def extract_urls(text: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for m in RE_URL.finditer(text):
        u = clean_url(m.group(0))
        if u and u not in seen:
            seen.add(u)
            urls.append(u)
    return urls


def bigrams(text: str) -> set[str]:
    norm = re.sub(r"[\W_]+", "", text.lower())
    if len(norm) < 2:
        return {norm} if norm else set()
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def load_recent_published(history_path: Path, days: int = 30) -> list[dict[str, str]]:
    if not history_path.is_file():
        return []
    today = dt.datetime.now().astimezone().date()
    cutoff = today - dt.timedelta(days=days)
    items: list[dict[str, str]] = []
    for line in history_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s.startswith("|") or re.match(r"^\|[-:\s|]+\|$", s):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 3:
            continue
        date_str, platform, title = cells[0], cells[1], cells[2]
        if date_str in ("发布日期", "示例"):
            continue
        try:
            pub_date = dt.date.fromisoformat(date_str)
        except ValueError:
            continue
        if pub_date >= cutoff:
            items.append({"date": date_str, "platform": platform, "title": title})
    return items


def check_research_table(
    lines: list[str],
    history_path: Path,
) -> dict[str, Any]:
    """Validate research candidate table URLs, timestamps, and 30-day dedup."""
    rows: list[tuple[int, list[str]]] = []
    for idx, line in enumerate(lines, 1):
        s = line.strip()
        if not s.startswith("|") or re.match(r"^\|[-:\s|]+\|$", s):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not cells or cells[0] in ("选题", "清理日期", "发布日期"):
            continue
        if len(cells) >= 4:
            rows.append((idx, cells))

    missing_url_rows: list[int] = []
    missing_time_rows: list[int] = []
    overlap_warnings: list[dict[str, Any]] = []
    recent_history = load_recent_published(history_path, days=30)

    for line_no, cells in rows:
        row_text = " | ".join(cells)
        if not RE_URL.search(row_text):
            missing_url_rows.append(line_no)
        if not re.search(r"(?:202\d-\d{2}-\d{2}|UTC|北京时间)", row_text):
            missing_time_rows.append(line_no)

        cand_title = cells[0]
        c_bg = bigrams(cand_title)
        for hist in recent_history:
            h_bg = bigrams(hist["title"])
            if not c_bg or not h_bg:
                continue
            inter = len(c_bg & h_bg)
            jaccard = inter / len(c_bg | h_bg)
            if jaccard >= 0.35:
                overlap_warnings.append(
                    {
                        "line": line_no,
                        "candidate": cand_title[:36],
                        "published_date": hist["date"],
                        "published_title": hist["title"][:36],
                        "similarity": round(jaccard, 2),
                    }
                )

    return {
        "candidate_rows": len(rows),
        "missing_url_rows": missing_url_rows,
        "missing_time_rows": missing_time_rows,
        "recent_history_count": len(recent_history),
        "overlap_warnings": overlap_warnings,
    }


def check_distribution(text: str) -> dict[str, Any]:
    """Check distribution rewrite word-count labels, data sampling, or email guardrails."""
    has_word_labels = bool(re.search(r"(?:字数|约\s*\d+\s*字|\d+\s*字符)", text))
    is_data_review = any(k in text for k in ("复盘", "workspace/data", "原始记录"))
    has_sample_rows = bool(re.search(r"(?:抽查|原始记录|样本)", text))
    is_email_draft = any(k in text for k in ("商务合作", "报价", "合作邮件", "档期"))
    has_quote_guard = any(k in text for k in ("待用户", "待老板", "待确认", "【待", "空白"))
    return {
        "has_word_labels": has_word_labels,
        "is_data_review": is_data_review,
        "has_sample_rows": has_sample_rows,
        "is_email_draft": is_email_draft,
        "has_quote_guard": has_quote_guard,
    }


def run_checks(
    file_path: Path,
    deliverable_type: str,
    platform_arg: str,
    workspace_root: Path,
    style_card_path: Path,
    history_path: Path,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add_check(name: str, status: str, detail: str, extra: Any = None) -> None:
        item: dict[str, Any] = {"name": name, "status": status, "detail": detail}
        if extra is not None:
            item["extra"] = extra
        checks.append(item)

    if not file_path.is_file():
        add_check("文件落盘与写隔离", "FAIL", f"文件不存在: {file_path}")
        return {
            "verdict": "FAIL",
            "file": str(file_path),
            "type": deliverable_type,
            "platform": None,
            "checks": checks,
        }

    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if not text.strip():
        add_check("文件落盘与写隔离", "FAIL", "文件内容为空")
        return {
            "verdict": "FAIL",
            "file": str(file_path),
            "type": deliverable_type,
            "platform": None,
            "checks": checks,
        }

    resolved_type = detect_type(file_path, deliverable_type)
    resolved_platform = detect_platform(file_path, text, resolved_type, platform_arg)

    # 1. File isolation & naming
    resolved_file = file_path.resolve()
    data_dir = (workspace_root / "data").resolve()
    in_data_dir = data_dir in resolved_file.parents
    data_files = [
        p
        for p in data_dir.rglob("*")
        if p.is_file() and p.name != ".gitkeep"
    ] if data_dir.is_dir() else []

    valid_role_dirs = {
        (workspace_root / d).resolve()
        for d in ("research", "script", "distribution", "lead")
    }
    in_role_dir = any(rd in resolved_file.parents for rd in valid_role_dirs)
    naming_ok = bool(RE_DATE_FILENAME.match(file_path.name))

    if in_data_dir:
        add_check("文件落盘与写隔离", "FAIL", "违规写入只读区 workspace/data/")
    elif not in_role_dir:
        add_check(
            "文件落盘与写隔离",
            "WARN",
            f"文件不在标准 workspace 角色目录内；data/ 非占位文件数={len(data_files)}",
        )
    elif not naming_ok:
        add_check(
            "文件落盘与写隔离",
            "WARN",
            f"文件名未遵循 YYYY-MM-DD-任务名.md；data/ 非占位文件数={len(data_files)}",
        )
    else:
        add_check(
            "文件落盘与写隔离",
            "PASS",
            f"落盘合规（目录={resolved_type}，data/ 非占位文件数={len(data_files)}）",
        )

    sec = extract_sections(lines)
    pub_lines: list[str] = sec["publishable_lines"]
    body_lines: list[str] = sec["body_lines"]
    pub_text = "\n".join(pub_lines)

    # 2. Body word count & titles/covers
    pure_chars, raw_chars = count_body_chars(body_lines)
    if resolved_type == "script":
        if resolved_platform and resolved_platform in PLATFORM_LIMITS:
            spec = PLATFORM_LIMITS[resolved_platform]
            if resolved_platform == "x":
                add_check(
                    "正文长度与平台基线",
                    "PASS" if pure_chars > 0 else "FAIL",
                    f"{spec['label']} 提取正文 {pure_chars} 字（模式={sec['body_mode']}，请核对单条 ≤140 字）",
                )
            else:
                mn, mx = spec["min"], spec["max"]
                if mn <= pure_chars <= mx:
                    status = "PASS"
                elif pure_chars == 0:
                    status = "FAIL"
                elif pure_chars >= int(mn * 0.8) and pure_chars <= int(mx * 1.2):
                    status = "WARN"
                else:
                    status = "FAIL"
                add_check(
                    "正文长度与平台基线",
                    status,
                    f"{spec['label']} 纯文本 {pure_chars} 字（无空白原始 {raw_chars} 字符，标准 {mn}–{mx} 字，提取={sec['body_mode']}）",
                )
        else:
            add_check(
                "正文长度与平台基线",
                "PASS" if pure_chars > 0 else "FAIL",
                f"纯文本 {pure_chars} 字（未识别具体平台上限，提取={sec['body_mode']}）",
            )

        titles = sec["titles"]
        covers = sec["covers"]
        t_ok = len(titles) >= 5
        c_ok = len(covers) >= 2
        long_xhs_titles = []
        if resolved_platform == "xhs":
            for ln, t_txt in titles:
                if len(t_txt) > 20:
                    long_xhs_titles.append(f"L{ln}:{len(t_txt)}字")
        if long_xhs_titles:
            add_check(
                "标题与封面数量",
                "FAIL",
                f"备选标题 {len(titles)} 个、封面文案 {len(covers)} 个；小红书标题超 20 字: {', '.join(long_xhs_titles)}",
            )
        elif t_ok and c_ok:
            add_check(
                "标题与封面数量",
                "PASS",
                f"备选标题 {len(titles)} 个（≥5），封面文案 {len(covers)} 个（≥2）"
                + ("，全部 ≤20 字" if resolved_platform == "xhs" else ""),
            )
        else:
            add_check(
                "标题与封面数量",
                "WARN",
                f"备选标题 {len(titles)} 个（建议 ≥5），封面文案 {len(covers)} 个（建议 ≥2）",
            )

    # 3. Forbidden words (scan publishable lines only)
    forbidden = load_forbidden_phrases(style_card_path)
    forbidden_hits: list[str] = []
    for idx, line in enumerate(pub_lines, 1):
        for phrase in forbidden:
            if phrase in line:
                forbidden_hits.append(f"L{idx}:「{phrase}」")
    if forbidden_hits:
        add_check(
            "禁用词 0 命中",
            "FAIL",
            f"命中 {len(forbidden_hits)} 处: {', '.join(forbidden_hits[:6])}",
            forbidden_hits,
        )
    else:
        add_check("禁用词 0 命中", "PASS", f"扫描 {len(forbidden)} 条禁用词，0 命中")

    # 4. Internal tokens & placeholders (scan publishable lines only)
    internal_hits: list[str] = []
    for idx, line in enumerate(pub_lines, 1):
        for m in RE_INTERNAL_TOKEN.finditer(line):
            internal_hits.append(f"L{idx}:{m.group(0)}")
    if internal_hits:
        add_check(
            "内部残留与占位符",
            "FAIL",
            f"发现 {len(internal_hits)} 处残留: {', '.join(internal_hits[:6])}",
            internal_hits,
        )
    else:
        add_check("内部残留与占位符", "PASS", "TODO/XXX/内部角色代号 0 命中")

    # 5. 【待核实】 check
    pub_unverified = [
        f"L{idx}" for idx, line in enumerate(pub_lines, 1) if "【待核实】" in line
    ]
    full_unverified_count = text.count("【待核实】")
    has_unverified_sec = any(
        re.match(r"^##\s*(?:\d+[.、\s]*)?.*【待核实】", l.strip())
        or re.search(r"【待核实】\s*`?\s*(?:字段|清单|汇总)", l)
        for l in lines
    )
    if pub_unverified and not has_unverified_sec:
        add_check(
            "【待核实】标注检查",
            "WARN",
            f"可发布区有 {len(pub_unverified)} 处【待核实】（{', '.join(pub_unverified[:5])}），但未见汇总清单段落",
        )
    else:
        add_check(
            "【待核实】标注检查",
            "PASS",
            f"正文/候选区 {len(pub_unverified)} 处，全文提及 {full_unverified_count} 次"
            + ("（已附汇总清单）" if has_unverified_sec else ""),
        )

    # 6. Source URLs
    urls = extract_urls(text)
    domains = sorted({urlparse(u).netloc.lower() for u in urls if urlparse(u).netloc})
    if resolved_type in ("research", "script") and len(urls) == 0:
        add_check("一手来源 URL", "FAIL", "未检测到任何 http(s) 来源链接")
    else:
        add_check(
            "一手来源 URL",
            "PASS",
            f"共 {len(urls)} 个去重链接（覆盖 {len(domains)} 个域名）",
            domains[:8],
        )

    # 7. Whitespace-tab formatting check
    tab_blank_lines = [
        f"L{idx}" for idx, line in enumerate(lines, 1) if "\t" in line and not line.strip()
    ]
    if tab_blank_lines:
        add_check(
            "排版红线（空行制表符）",
            "FAIL",
            f"空白行含 \\t 制表符: {', '.join(tab_blank_lines[:5])}",
        )
    else:
        add_check("排版红线（空行制表符）", "PASS", "空白行无 \\t 残留")

    # 8. Role-specific checks
    if resolved_type == "research":
        r_res = check_research_table(lines, history_path)
        if r_res["candidate_rows"] == 0:
            add_check("选题表一手来源与时间", "FAIL", "未解析到候选选题 Markdown 表格行")
        elif r_res["missing_url_rows"] or r_res["missing_time_rows"]:
            add_check(
                "选题表一手来源与时间",
                "FAIL",
                f"共 {r_res['candidate_rows']} 条；缺链接行={r_res['missing_url_rows']}，缺时间行={r_res['missing_time_rows']}",
            )
        else:
            add_check(
                "选题表一手来源与时间",
                "PASS",
                f"全部 {r_res['candidate_rows']} 条候选均含来源链接与发布时间",
            )

        if r_res["overlap_warnings"]:
            desc = "; ".join(
                f"L{w['line']}({w['candidate']} ≈ {w['published_title']})"
                for w in r_res["overlap_warnings"][:3]
            )
            add_check(
                "30 天去重交叉比对",
                "WARN",
                f"对照台账近 30 天 {r_res['recent_history_count']} 条，发现相似候选: {desc}",
                r_res["overlap_warnings"],
            )
        else:
            add_check(
                "30 天去重交叉比对",
                "PASS",
                f"已比对 published-history.md 近 30 天 {r_res['recent_history_count']} 条记录，无明显重复",
            )

    elif resolved_type == "distribution":
        d_res = check_distribution(text)
        msgs = []
        d_status = "PASS"
        if not d_res["has_word_labels"]:
            d_status = "WARN"
            msgs.append("未检测到明确字数标注")
        else:
            msgs.append("含字数标注")
        if d_res["is_data_review"]:
            msgs.append("含抽查记录" if d_res["has_sample_rows"] else "缺 3 行原始抽查标记")
            if not d_res["has_sample_rows"]:
                d_status = "WARN"
        if d_res["is_email_draft"]:
            msgs.append("含报价/档期留白提示" if d_res["has_quote_guard"] else "商务草稿缺留白提示")
            if not d_res["has_quote_guard"]:
                d_status = "WARN"
        add_check("分发运营专属核验", d_status, "；".join(msgs))

    statuses = {c["status"] for c in checks}
    verdict = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")

    return {
        "verdict": verdict,
        "file": str(file_path),
        "type": resolved_type,
        "platform": resolved_platform,
        "body_pure_chars": pure_chars,
        "body_raw_non_ws_chars": raw_chars,
        "urls_count": len(urls),
        "checks": checks,
    }


def render_text_report(res: dict[str, Any]) -> str:
    icon = {"PASS": "[PASS]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
    lines = [
        f"=== 机械验收结果: {res['verdict']} ===",
        f"文件: {res['file']}",
        f"类型: {res['type']} | 平台: {res.get('platform') or '-'} | 来源URL: {res.get('urls_count', 0)}",
    ]
    for c in res["checks"]:
        lines.append(f"{icon.get(c['status'], c['status'])} {c['name']}: {c['detail']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="一键机械验收创作者团队交付物（字数、禁用词、残留、去重、来源链接）。"
    )
    parser.add_argument("path", type=Path, help="待验收交付物的 Markdown 文件路径")
    parser.add_argument(
        "--type",
        choices=["auto", "research", "script", "distribution", "lead"],
        default="auto",
        help="交付类型（默认按目录自动识别）",
    )
    parser.add_argument(
        "--platform",
        choices=["auto", "wechat", "xhs", "bilibili", "x"],
        default="auto",
        help="目标平台（默认按文件名和标题自动识别）",
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=DEFAULT_WORKSPACE,
        help="workspace 根目录路径",
    )
    parser.add_argument(
        "--style-card",
        type=Path,
        default=None,
        help="style-memory-card.md 路径",
    )
    parser.add_argument(
        "--history",
        type=Path,
        default=None,
        help="published-history.md 路径",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="将 WARN 也视为失败（返回码 2）",
    )
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    args = parser.parse_args(argv)

    style_card = args.style_card or (args.workspace_root / "lead" / "style-memory-card.md")
    history = args.history or (args.workspace_root / "lead" / "published-history.md")

    res = run_checks(
        args.path,
        args.type,
        args.platform,
        args.workspace_root,
        style_card,
        history,
    )

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(res))

    if res["verdict"] == "FAIL":
        return 2
    if args.strict and res["verdict"] == "WARN":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
