#!/usr/bin/env python3
"""JSON-driven batch PNG card renderer using the Clear Sky-Blue & White visual spec."""

from __future__ import annotations

import argparse
import html
import json
import struct
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


PRESETS: dict[str, tuple[int, int]] = {
    "xhs": (1080, 1440),
    "wechat_cover": (900, 383),
    "wechat_card": (1200, 750),
}

TONE_MAP: dict[str, dict[str, str]] = {
    "blue": {
        "bg": "#F2F7FF",
        "border": "#CFE0FA",
        "accent": "#2B5CB8",
        "badge_bg": "linear-gradient(135deg, #95BCFA 0%, #487AD1 100%)",
        "badge_fg": "#FFFFFF",
        "bar": "linear-gradient(90deg, #7FB1FA 0%, #487AD1 100%)",
        "dot": "#487AD1",
    },
    "red": {
        "bg": "#FFF6F4",
        "border": "#F4C9C0",
        "accent": "#CC5B48",
        "badge_bg": "linear-gradient(135deg, #EE8B7A 0%, #CC5B48 100%)",
        "badge_fg": "#FFFFFF",
        "bar": "linear-gradient(90deg, #EE8B7A 0%, #CC5B48 100%)",
        "dot": "#CC5B48",
    },
    "green": {
        "bg": "#F1FBF6",
        "border": "#BDE7D3",
        "accent": "#0F8A5F",
        "badge_bg": "linear-gradient(135deg, #43C596 0%, #0F8A5F 100%)",
        "badge_fg": "#FFFFFF",
        "bar": "linear-gradient(90deg, #43C596 0%, #0F8A5F 100%)",
        "dot": "#0F8A5F",
    },
    "muted": {
        "bg": "#F8FAFC",
        "border": "#CBD5E1",
        "accent": "#475569",
        "badge_bg": "#E2E8F0",
        "badge_fg": "#334155",
        "bar": "#94A3B8",
        "dot": "#64748B",
    },
}

EXAMPLE_SPEC: dict[str, Any] = {
    "preset": "xhs",
    "series": "AI 工具实测 · 拆解卡",
    "cards": [
        {
            "filename": "01-封面.png",
            "layout": "cover",
            "page": "01/03",
            "kicker": "macOS 桌面智能体实查",
            "title": "响应快到 26 倍\n但静默发呆照扣费",
            "highlight": "Windows 暂不可用 · Plus 无权限",
            "subtitle": "对照一手官宣与系统卡，拆清 4 个硬门槛与 3 条红线",
            "badges": ["Pro / Business 专属", "macOS 26+ 硬门槛"],
            "footer_tip": "翻完再决定要不要升级套餐",
        },
        {
            "filename": "02-套餐周上限对比.png",
            "layout": "bars",
            "page": "02/03",
            "title": "全额专供每周可用多久？",
            "subtitle": "按官方公开口径估算（与 ChatGPT Work / Codex 共享周额度）",
            "max_value": 25,
            "rows": [
                {
                    "label": "Pro 100 ($100/月)",
                    "sublabel": "仅 Default 档 · 欧美部分地区除外",
                    "value": 5,
                    "value_text": "5 小时/周",
                    "tone": "blue",
                },
                {
                    "label": "Pro 500 Default ($500/月)",
                    "sublabel": "理论最高周时长",
                    "value": 25,
                    "value_text": "25 小时/周",
                    "tone": "green",
                },
                {
                    "label": "Pro 500 Fastest ($500/月)",
                    "sublabel": "极速档耗额飙升 · 超额 500 credits/分",
                    "value": 2.7,
                    "value_text": "2.7 小时/周",
                    "tone": "red",
                },
            ],
            "callout": {
                "title": "官方未公布排期",
                "text": "Plus 与 Windows 暂未开放，切勿提前为单功能升档。",
                "tone": "red",
            },
            "footer_tip": "先看工作机系统版本与 Codex 日常耗额，再算升级账",
        },
        {
            "filename": "03-公众号头条封面.png",
            "preset": "wechat_cover",
            "layout": "cover",
            "kicker": "一手文档实查拆解",
            "title": "桌面语音 Agent 提速 26 倍？",
            "highlight": "看清硬门槛、扣费账单与 3 条安全红线",
            "footer_tip": "对照官方博客 · 帮助中心 · 系统卡附录",
        },
    ],
}


def _tone(name: str | None, default: str = "blue") -> dict[str, str]:
    key = (name or default).strip().lower()
    return TONE_MAP.get(key, TONE_MAP[default])


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def _multiline_html(val: Any) -> str:
    parts = [_esc(p) for p in str(val or "").splitlines()]
    return "<br>".join(parts)


def _render_header(series: str, page: str, compact: bool) -> str:
    if not series and not page:
        return ""
    pad_mb = "12px" if compact else "22px"
    font_s = "16px" if compact else "21px"
    pill_pad = "6px 14px" if compact else "8px 18px"
    pill_fs = "15px" if compact else "19px"
    series_html = (
        f'<div style="font-size:{font_s};font-weight:700;color:#2B5CB8;letter-spacing:0.4px;white-space:nowrap;">{_esc(series)}</div>'
        if series
        else "<div></div>"
    )
    page_html = (
        f'<div style="padding:{pill_pad};border-radius:999px;background:linear-gradient(135deg,#95BCFA 0%,#487AD1 100%);'
        f'color:#FFFFFF;font-size:{pill_fs};font-weight:700;white-space:nowrap;flex-shrink:0;box-shadow:0 4px 12px rgba(72,122,209,0.22);">{_esc(page)}</div>'
        if page
        else ""
    )
    return f'<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:{pad_mb};">{series_html}{page_html}</div>'


def _render_footer(tip: str, compact: bool) -> str:
    if not tip:
        return ""
    pad = "11px 16px" if compact else "16px 22px"
    fs = "16px" if compact else "22px"
    mt = "12px" if compact else "20px"
    return (
        f'<div style="margin-top:{mt};padding:{pad};border-radius:16px;background:rgba(255,255,255,0.88);'
        'border:1px solid #D5E4FA;box-shadow:0 6px 18px rgba(72,122,209,0.08);display:flex;align-items:center;gap:10px;">'
        f'<span style="font-size:{fs};line-height:1;flex-shrink:0;">💡</span>'
        f'<span style="font-size:{fs};font-weight:600;line-height:1.45;color:#1E293B;">{_multiline_html(tip)}</span>'
        "</div>"
    )


def _render_title_block(title: str, subtitle: str, compact: bool, width: int) -> str:
    is_tall = width <= 1100
    t_fs = "30px" if compact else ("44px" if is_tall else "36px")
    s_fs = "16px" if compact else ("23px" if is_tall else "20px")
    mb = "12px" if compact else "22px"
    sub_html = (
        f'<div style="margin-top:8px;font-size:{s_fs};line-height:1.45;color:#475569;font-weight:500;">{_multiline_html(subtitle)}</div>'
        if subtitle
        else ""
    )
    return (
        f'<div style="margin-bottom:{mb};">'
        f'<div style="font-size:{t_fs};font-weight:800;line-height:1.25;color:#0D1117;letter-spacing:-0.3px;">{_multiline_html(title)}</div>'
        f"{sub_html}</div>"
    )


def _render_cover_body(card: dict[str, Any], width: int, height: int) -> str:
    is_wechat_cover = width >= 850 and height <= 460
    kicker = str(card.get("kicker") or "").strip()
    title = str(card.get("title") or "").strip()
    highlight = str(card.get("highlight") or "").strip()
    subtitle = str(card.get("subtitle") or "").strip()
    badges = [str(b).strip() for b in (card.get("badges") or []) if str(b).strip() and not str(b).strip().startswith("#")]

    if is_wechat_cover:
        kicker_html = (
            f'<div style="display:inline-block;padding:4px 12px;border-radius:999px;background:linear-gradient(135deg,#95BCFA 0%,#487AD1 100%);'
            f'color:#FFFFFF;font-size:14px;font-weight:700;margin-bottom:10px;white-space:nowrap;">{_esc(kicker)}</div>'
            if kicker
            else ""
        )
        hl_html = (
            f'<div style="margin-top:10px;display:inline-block;padding:6px 14px;border-radius:10px;background:#FFF5F3;border:1px solid #F4C9C0;'
            f'color:#CC5B48;font-size:18px;font-weight:800;line-height:1.35;">{_multiline_html(highlight)}</div>'
            if highlight
            else ""
        )
        sub_html = (
            f'<div style="margin-top:8px;font-size:16px;color:#475569;font-weight:500;">{_multiline_html(subtitle)}</div>'
            if subtitle
            else ""
        )
        return (
            '<div style="flex:1;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;">'
            f"{kicker_html}"
            f'<div style="font-size:36px;font-weight:900;line-height:1.2;color:#0D1117;letter-spacing:-0.4px;">{_multiline_html(title)}</div>'
            f"{hl_html}{sub_html}</div>"
        )

    kicker_html = (
        f'<div style="display:inline-block;padding:10px 22px;border-radius:999px;background:linear-gradient(135deg,#95BCFA 0%,#487AD1 100%);'
        f'color:#FFFFFF;font-size:24px;font-weight:700;margin-bottom:30px;white-space:nowrap;box-shadow:0 6px 16px rgba(72,122,209,0.22);">{_esc(kicker)}</div>'
        if kicker
        else ""
    )
    t_fs = "74px" if width <= 1100 else "52px"
    hl_html = (
        f'<div style="margin-top:28px;padding:18px 26px;border-radius:18px;background:#FFF5F3;border:2px solid #F4C9C0;'
        f'color:#CC5B48;font-size:{"38px" if width <= 1100 else "28px"};font-weight:800;line-height:1.35;">{_multiline_html(highlight)}</div>'
        if highlight
        else ""
    )
    sub_html = (
        f'<div style="margin-top:24px;font-size:{"28px" if width <= 1100 else "22px"};line-height:1.5;color:#475569;font-weight:500;">{_multiline_html(subtitle)}</div>'
        if subtitle
        else ""
    )
    badges_html = ""
    if badges:
        pills = "".join(
            f'<span style="padding:10px 20px;border-radius:999px;background:#EEF5FE;border:1.5px solid #C5DAF9;color:#2B5CB8;font-size:22px;font-weight:700;white-space:nowrap;">{_esc(b)}</span>'
            for b in badges[:4]
        )
        badges_html = f'<div style="margin-top:30px;display:flex;flex-wrap:wrap;justify-content:center;gap:12px;">{pills}</div>'

    return (
        '<div style="flex:1;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:16px 10px;">'
        f"{kicker_html}"
        f'<div style="font-size:{t_fs};font-weight:900;line-height:1.22;color:#0D1117;letter-spacing:-0.8px;">{_multiline_html(title)}</div>'
        f"{hl_html}{sub_html}{badges_html}</div>"
    )


def _render_compare_col(col: dict[str, Any], default_tone: str, compact: bool) -> str:
    t = _tone(col.get("tone"), default_tone)
    badge = str(col.get("badge") or "").strip()
    title = str(col.get("title") or "").strip()
    steps = [str(s).strip() for s in (col.get("steps") or []) if str(s).strip()]
    metric = str(col.get("metric") or "").strip()

    badge_html = (
        f'<div style="display:inline-block;padding:6px 14px;border-radius:999px;background:{t["badge_bg"]};'
        f'color:{t["badge_fg"]};font-size:{"15px" if compact else "18px"};font-weight:700;margin-bottom:10px;white-space:nowrap;">{_esc(badge)}</div>'
        if badge
        else ""
    )
    step_items = []
    for idx, st in enumerate(steps):
        arrow = (
            f'<div style="text-align:center;color:{t["dot"]};font-size:{"15px" if compact else "18px"};font-weight:700;line-height:1;margin:5px 0;">↓</div>'
            if idx < len(steps) - 1
            else ""
        )
        step_items.append(
            f'<div style="padding:{"9px 12px" if compact else "13px 16px"};border-radius:12px;background:#FFFFFF;border:1px solid {t["border"]};'
            f'font-size:{"16px" if compact else "20px"};font-weight:600;line-height:1.4;color:#1E293B;">'
            f'<span style="color:{t["accent"]};font-weight:800;margin-right:6px;">{idx + 1}.</span>{_multiline_html(st)}</div>{arrow}'
        )
    metric_html = (
        f'<div style="margin-top:auto;padding-top:12px;">'
        f'<div style="padding:{"10px 12px" if compact else "13px 16px"};border-radius:12px;background:{t["badge_bg"]};'
        f'color:{t["badge_fg"]};font-size:{"17px" if compact else "21px"};font-weight:800;text-align:center;line-height:1.35;">{_multiline_html(metric)}</div></div>'
        if metric
        else ""
    )
    return (
        f'<div style="flex:1;display:flex;flex-direction:column;padding:{"16px" if compact else "22px"};'
        f'border-radius:20px;background:{t["bg"]};border:1.5px solid {t["border"]};">'
        f"{badge_html}"
        f'<div style="font-size:{"21px" if compact else "27px"};font-weight:800;color:#0D1117;line-height:1.3;margin-bottom:14px;">{_multiline_html(title)}</div>'
        f'<div style="display:flex;flex-direction:column;">{"".join(step_items)}</div>'
        f"{metric_html}</div>"
    )


def _render_compare_body(card: dict[str, Any], width: int, height: int) -> str:
    compact = height < 900
    title_html = _render_title_block(card.get("title", ""), card.get("subtitle", ""), compact, width)
    left_html = _render_compare_col(card.get("left") or {}, "muted", compact)
    right_html = _render_compare_col(card.get("right") or {}, "blue", compact)
    footnote = str(card.get("footnote") or "").strip()
    foot_html = (
        f'<div style="margin-top:{"10px" if compact else "16px"};font-size:{"15px" if compact else "19px"};color:#475569;text-align:center;">{_multiline_html(footnote)}</div>'
        if footnote
        else ""
    )
    return (
        f'<div style="flex:1;display:flex;flex-direction:column;">'
        f"{title_html}"
        f'<div style="flex:1;display:flex;gap:{"16px" if compact else "22px"};align-items:stretch;">{left_html}{right_html}</div>'
        f"{foot_html}</div>"
    )


def _render_bars_body(card: dict[str, Any], width: int, height: int) -> str:
    compact = height < 900
    title_html = _render_title_block(card.get("title", ""), card.get("subtitle", ""), compact, width)
    rows = card.get("rows") or []
    raw_max = card.get("max_value")
    if raw_max is None or float(raw_max) <= 0:
        vals = [float(r.get("value") or 0) for r in rows]
        max_val = max(vals) if vals and max(vals) > 0 else 100.0
    else:
        max_val = float(raw_max)

    row_htmls: list[str] = []
    for r in rows:
        t = _tone(r.get("tone"), "blue")
        val = float(r.get("value") or 0)
        pct = round(max(0.0, min(100.0, (val / max_val) * 100.0)), 2)
        bar_w = f"{pct}%" if pct > 0 else "0%"
        label = _esc(r.get("label", ""))
        sublabel = _esc(r.get("sublabel", ""))
        val_txt = _esc(r.get("value_text", str(val)))
        note = _esc(r.get("note", ""))

        sub_span = (
            f'<div style="font-size:{"14px" if compact else "18px"};color:#64748B;margin-top:2px;">{sublabel}</div>'
            if sublabel
            else ""
        )
        note_span = (
            f'<div style="font-size:{"14px" if compact else "17px"};color:{t["accent"]};font-weight:600;margin-top:6px;">{note}</div>'
            if note
            else ""
        )
        row_htmls.append(
            f'<div style="padding:{"12px 14px" if compact else "18px 20px"};border-radius:16px;background:{t["bg"]};border:1.5px solid {t["border"]};">'
            '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:10px;">'
            f'<div><div style="font-size:{"19px" if compact else "25px"};font-weight:800;color:#0D1117;">{label}</div>{sub_span}</div>'
            f'<div style="font-size:{"20px" if compact else "26px"};font-weight:900;color:{t["accent"]};white-space:nowrap;">{val_txt}</div>'
            "</div>"
            f'<div style="width:100%;height:{"14px" if compact else "18px"};border-radius:999px;background:rgba(148,163,184,0.22);overflow:hidden;">'
            f'<div style="width:{bar_w};height:100%;border-radius:999px;background:{t["bar"]};"></div>'
            "</div>"
            f"{note_span}</div>"
        )

    callout = card.get("callout")
    callout_html = ""
    if callout:
        if isinstance(callout, dict):
            ct = _tone(callout.get("tone"), "red")
            c_title = _esc(callout.get("title", ""))
            c_text = _multiline_html(callout.get("text", ""))
        else:
            ct = _tone("red")
            c_title = "提醒"
            c_text = _multiline_html(callout)
        callout_html = (
            f'<div style="margin-top:{"12px" if compact else "18px"};padding:{"12px 16px" if compact else "16px 20px"};'
            f'border-radius:14px;background:{ct["bg"]};border:1.5px solid {ct["border"]};border-left:6px solid {ct["dot"]};">'
            f'<span style="font-size:{"17px" if compact else "21px"};font-weight:800;color:{ct["accent"]};margin-right:8px;">{c_title}：</span>'
            f'<span style="font-size:{"16px" if compact else "21px"};font-weight:600;color:#1E293B;line-height:1.45;">{c_text}</span>'
            "</div>"
        )

    return (
        f'<div style="flex:1;display:flex;flex-direction:column;">'
        f"{title_html}"
        f'<div style="display:flex;flex-direction:column;gap:{"10px" if compact else "16px"};">{"".join(row_htmls)}</div>'
        f"{callout_html}</div>"
    )


def _render_alerts_body(card: dict[str, Any], width: int, height: int) -> str:
    compact = height < 900
    title_html = _render_title_block(card.get("title", ""), card.get("subtitle", ""), compact, width)
    items = card.get("cards") or []
    cols = int(card.get("columns") or (2 if width >= 1100 and len(items) >= 3 else 1))
    cols = 2 if cols >= 2 else 1

    card_htmls: list[str] = []
    for idx, it in enumerate(items):
        t = _tone(it.get("tone"), "blue")
        num = _esc(it.get("num") or f"{idx + 1:02d}")
        badge = _esc(it.get("badge", ""))
        it_title = _multiline_html(it.get("title", ""))
        body = _multiline_html(it.get("body", ""))
        hl = _multiline_html(it.get("highlight", ""))

        badge_span = (
            f'<span style="padding:4px 12px;border-radius:999px;background:#FFFFFF;border:1px solid {t["border"]};'
            f'color:{t["accent"]};font-size:{"14px" if compact else "17px"};font-weight:700;white-space:nowrap;">{badge}</span>'
            if badge
            else ""
        )
        hl_div = (
            f'<div style="margin-top:8px;padding:7px 12px;border-radius:10px;background:#FFFFFF;border:1px solid {t["border"]};'
            f'color:{t["accent"]};font-size:{"15px" if compact else "19px"};font-weight:700;line-height:1.4;">{hl}</div>'
            if hl
            else ""
        )
        card_htmls.append(
            f'<div style="padding:{"14px 16px" if compact else "20px 22px"};border-radius:18px;background:{t["bg"]};'
            f'border:1.5px solid {t["border"]};display:flex;flex-direction:column;">'
            '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">'
            '<div style="display:flex;align-items:center;gap:12px;">'
            f'<div style="width:{"34px" if compact else "42px"};height:{"34px" if compact else "42px"};border-radius:12px;background:{t["badge_bg"]};'
            f'color:{t["badge_fg"]};font-size:{"16px" if compact else "20px"};font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;">{num}</div>'
            f'<div style="font-size:{"20px" if compact else "26px"};font-weight:800;color:#0D1117;line-height:1.3;">{it_title}</div>'
            "</div>"
            f"{badge_span}</div>"
            f'<div style="font-size:{"16px" if compact else "22px"};line-height:1.55;color:#334155;">{body}</div>'
            f"{hl_div}</div>"
        )

    grid_style = (
        f'display:grid;grid-template-columns:repeat({cols},minmax(0,1fr));gap:{"14px" if compact else "18px"};'
        if cols == 2
        else f'display:flex;flex-direction:column;gap:{"12px" if compact else "18px"};'
    )
    return (
        f'<div style="flex:1;display:flex;flex-direction:column;">'
        f"{title_html}"
        f'<div style="{grid_style}">{"".join(card_htmls)}</div></div>'
    )


def _render_checklist_body(card: dict[str, Any], width: int, height: int) -> str:
    compact = height < 900
    title_html = _render_title_block(card.get("title", ""), card.get("subtitle", ""), compact, width)
    sections = card.get("sections") or []
    use_cols = 2 if (width >= 1100 and len(sections) == 2) else 1

    sec_htmls: list[str] = []
    for sec in sections:
        t = _tone(sec.get("tone"), "green")
        badge = _esc(sec.get("badge", ""))
        sec_title = _multiline_html(sec.get("title", ""))
        items = sec.get("items") or []

        badge_div = (
            f'<div style="display:inline-block;padding:5px 14px;border-radius:999px;background:{t["badge_bg"]};'
            f'color:{t["badge_fg"]};font-size:{"14px" if compact else "18px"};font-weight:700;margin-bottom:8px;white-space:nowrap;">{badge}</div>'
            if badge
            else ""
        )
        rows: list[str] = []
        for it in items:
            if isinstance(it, dict):
                lead = _esc(it.get("lead", ""))
                txt = _multiline_html(it.get("text", ""))
            else:
                lead = ""
                txt = _multiline_html(it)
            lead_html = f'<strong style="color:#0D1117;">{lead}：</strong>' if lead else ""
            rows.append(
                f'<div style="display:flex;align-items:flex-start;gap:10px;font-size:{"16px" if compact else "21px"};line-height:1.5;color:#1E293B;">'
                f'<span style="width:10px;height:10px;border-radius:999px;background:{t["dot"]};margin-top:10px;flex-shrink:0;"></span>'
                f"<div>{lead_html}{txt}</div></div>"
            )
        sec_htmls.append(
            f'<div style="padding:{"16px 18px" if compact else "22px 24px"};border-radius:20px;background:{t["bg"]};border:1.5px solid {t["border"]};'
            'display:flex;flex-direction:column;">'
            f"<div>{badge_div}</div>"
            f'<div style="font-size:{"21px" if compact else "28px"};font-weight:800;color:#0D1117;margin-bottom:14px;line-height:1.3;">{sec_title}</div>'
            f'<div style="display:flex;flex-direction:column;gap:{"10px" if compact else "14px"};">{"".join(rows)}</div></div>'
        )

    wrap_style = (
        f'display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:{"16px" if compact else "20px"};flex:1;'
        if use_cols == 2
        else f'display:flex;flex-direction:column;gap:{"14px" if compact else "20px"};'
    )
    return (
        f'<div style="flex:1;display:flex;flex-direction:column;">'
        f"{title_html}"
        f'<div style="{wrap_style}">{"".join(sec_htmls)}</div></div>'
    )


def render_card_html(card: dict[str, Any], default_preset: str, default_series: str) -> tuple[str, int, int]:
    preset_name = str(card.get("preset") or default_preset or "xhs").strip().lower()
    base_w, base_h = PRESETS.get(preset_name, PRESETS["xhs"])
    width = int(card.get("width") or base_w)
    height = int(card.get("height") or base_h)

    series = str(card.get("series") if card.get("series") is not None else default_series).strip()
    page = str(card.get("page") or "").strip()
    footer_tip = str(card.get("footer_tip") or "").strip()
    layout = str(card.get("layout") or "alerts").strip().lower()

    compact = height < 900
    is_wechat_cover = width >= 850 and height <= 460

    if layout == "cover":
        body_html = _render_cover_body(card, width, height)
    elif layout == "compare":
        body_html = _render_compare_body(card, width, height)
    elif layout == "bars":
        body_html = _render_bars_body(card, width, height)
    elif layout == "checklist":
        body_html = _render_checklist_body(card, width, height)
    else:
        body_html = _render_alerts_body(card, width, height)

    header_html = _render_header(series, page, compact)
    footer_html = _render_footer(footer_tip, compact)

    outer_pad = "22px 28px" if is_wechat_cover else ("28px 36px" if compact else "42px 46px")
    card_pad = "24px 30px" if is_wechat_cover else ("26px 32px" if compact else "36px 40px")
    card_radius = "20px" if is_wechat_cover else "28px"

    full_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    font-family: "Microsoft YaHei", "PingFang SC", "Hiragino Sans GB", "Segoe UI", "Apple Color Emoji", "Segoe UI Emoji", sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .stage {{
    position: relative;
    width: {width}px;
    min-height: {height}px;
    padding: {outer_pad};
    display: flex;
    flex-direction: column;
    background: linear-gradient(155deg, #E2F4FE 0%, #DDEEFE 48%, #E8E6FE 100%);
    overflow: hidden;
  }}
  .bg-layer {{
    position: absolute;
    inset: 0;
    overflow: hidden;
    pointer-events: none;
    z-index: 0;
  }}
  .bg-grid {{
    position: absolute;
    top: 0;
    right: 0;
    width: 48%;
    height: 44%;
    background-image:
      linear-gradient(to right, rgba(72, 122, 209, 0.065) 1px, transparent 1px),
      linear-gradient(to bottom, rgba(72, 122, 209, 0.065) 1px, transparent 1px);
    background-size: 32px 32px;
    mask-image: radial-gradient(circle at top right, rgba(0,0,0,0.85), transparent 72%);
    -webkit-mask-image: radial-gradient(circle at top right, rgba(0,0,0,0.85), transparent 72%);
    pointer-events: none;
  }}
  .bg-wave {{
    position: absolute;
    top: -36px;
    right: -36px;
    width: 460px;
    height: 360px;
    pointer-events: none;
    opacity: 0.45;
  }}
  .bg-orb {{
    position: absolute;
    bottom: -110px;
    right: -90px;
    width: 380px;
    height: 380px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(149, 188, 250, 0.34) 0%, rgba(149, 188, 250, 0) 70%);
    pointer-events: none;
  }}
  .main-card {{
    position: relative;
    z-index: 1;
    flex: 1;
    display: flex;
    flex-direction: column;
    background: rgba(255, 255, 255, 0.88);
    border: 1.5px solid rgba(255, 255, 255, 0.96);
    border-radius: {card_radius};
    padding: {card_pad};
    box-shadow: 0 18px 46px rgba(72, 122, 209, 0.14);
  }}
  .footer-wrap {{
    position: relative;
    z-index: 1;
  }}
</style>
</head>
<body>
  <div class="stage" id="card-stage">
    <div class="bg-layer">
      <div class="bg-grid"></div>
      <svg class="bg-wave" viewBox="0 0 460 360" fill="none">
        <path d="M90,-10 C180,90 250,40 330,120 C395,185 430,160 470,220" stroke="#95BCFA" stroke-width="2.5" stroke-opacity="0.55"/>
        <path d="M135,-10 C220,75 290,30 370,105 C425,158 450,145 480,195" stroke="#487AD1" stroke-width="2" stroke-opacity="0.35"/>
        <path d="M180,-10 C260,60 325,20 405,90" stroke="#95BCFA" stroke-width="1.8" stroke-opacity="0.45"/>
      </svg>
      <div class="bg-orb"></div>
    </div>
    <div class="main-card">
      {header_html}
      {body_html}
    </div>
    <div class="footer-wrap">{footer_html}</div>
  </div>
</body>
</html>
"""
    return full_html, width, height


def read_png_dimensions(png_path: Path) -> tuple[int, int]:
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"无效的 PNG 文件: {png_path}")
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def launch_headless_browser(pw):
    try:
        return pw.chromium.launch(headless=True)
    except Exception:
        chrome_exe = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if chrome_exe.is_file():
            return pw.chromium.launch(headless=True, executable_path=str(chrome_exe))
        return pw.chromium.launch(headless=True, channel="chrome")


def render_spec(spec_path: Path, out_dir: Path | None = None) -> dict[str, Any]:
    raw = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    cards = raw.get("cards") or []
    if not cards:
        raise ValueError("JSON 规格中缺少 cards 数组。")

    target_dir = (
        out_dir.expanduser().resolve()
        if out_dir
        else Path(raw.get("out_dir") or spec_path.parent).expanduser().resolve()
    )
    target_dir.mkdir(parents=True, exist_ok=True)

    default_preset = str(raw.get("preset") or "xhs")
    default_series = str(raw.get("series") or "")
    results: list[dict[str, Any]] = []

    with sync_playwright() as pw:
        browser = launch_headless_browser(pw)
        try:
            page = browser.new_page(device_scale_factor=1)
            for idx, card in enumerate(cards):
                filename = str(card.get("filename") or f"{idx + 1:02d}-card.png").strip()
                if not filename.lower().endswith(".png"):
                    filename += ".png"
                out_path = target_dir / filename
                card_html, width, height = render_card_html(
                    card, default_preset=default_preset, default_series=default_series
                )
                page.set_viewport_size({"width": width, "height": height})
                page.set_content(card_html, wait_until="load")
                overflow_px = int(
                    page.evaluate(
                        """(targetH) => {
                            const stage = document.getElementById('card-stage');
                            const card = document.querySelector('.main-card');
                            const footer = document.querySelector('.footer-wrap');
                            const stageRect = stage ? stage.getBoundingClientRect() : null;
                            const cardOverflow = card ? Math.max(0, card.scrollHeight - card.clientHeight) : 0;
                            const footerBottom = footer && stageRect ? Math.ceil(footer.getBoundingClientRect().bottom - stageRect.top) : 0;
                            const stageOverflow = stage ? Math.max(0, stage.scrollHeight - targetH) : 0;
                            return Math.max(0, stageOverflow, cardOverflow, footerBottom - targetH);
                        }""",
                        height,
                    )
                )
                page.screenshot(path=str(out_path), full_page=False)
                if not out_path.is_file() or out_path.stat().st_size == 0:
                    raise RuntimeError(f"生成的 PNG 为空: {out_path}")
                actual_w, actual_h = read_png_dimensions(out_path)
                results.append(
                    {
                        "file": str(out_path),
                        "filename": out_path.name,
                        "layout": str(card.get("layout") or "alerts"),
                        "width": actual_w,
                        "height": actual_h,
                        "bytes": out_path.stat().st_size,
                        "overflow_px": overflow_px,
                        "overflow_warning": overflow_px > 0,
                    }
                )
        finally:
            browser.close()

    return {
        "ok": True,
        "out_dir": str(target_dir),
        "count": len(results),
        "overflow_warnings": sum(1 for r in results if r["overflow_warning"]),
        "cards": results,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="JSON 驱动「清透浅蓝白」批量卡片渲染器（替代手写一次性 HTML/Playwright 画图脚本）。"
    )
    parser.add_argument("--spec", type=Path, help="卡片规格 JSON 文件路径")
    parser.add_argument("--out-dir", type=Path, help="PNG 输出目录（覆盖 JSON 内的 out_dir）")
    parser.add_argument(
        "--example-spec",
        action="store_true",
        help="打印标准 JSON 规格示例并退出",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出渲染结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.example_spec:
        print(json.dumps(EXAMPLE_SPEC, ensure_ascii=False, indent=2))
        return 0

    if not args.spec:
        parser.error("请传入 --spec <json_path> 或 --example-spec。")

    spec_path = args.spec.expanduser().resolve()
    if not spec_path.is_file():
        raise SystemExit(f"规格 JSON 不存在: {spec_path}")

    res = render_spec(spec_path, out_dir=args.out_dir)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"=== 批量卡片渲染完成 ({res['count']} 张) ===")
        print(f"输出目录: {res['out_dir']}")
        for item in res["cards"]:
            warn = f" [WARN 溢出 {item['overflow_px']}px]" if item["overflow_warning"] else ""
            print(
                f"  - {item['filename']} ({item['width']}x{item['height']}, {item['bytes']} B, {item['layout']}){warn}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
