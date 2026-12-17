#!/usr/bin/env python3
"""Orca Bots local Antigravity token usage statistics tool."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


RE_ORCH_TO_BOT = re.compile(r'orca orchestration send --to "bot:([^"]+)"')
RE_SHARED_GROUP_AS = re.compile(
    r'You are responding in the shared group "[^"]+" as "([^"]+)"'
)
RE_ORCA_BOT_PATH = re.compile(r'\.orca[/\\]bots[/\\]([^/\\"\s\']+)', re.IGNORECASE)
RE_SUBJECT_LINE = re.compile(r"^Subject:\s*(.+)$", re.MULTILINE)
RE_ORIG_INSTR = re.compile(
    r"Original human instruction[^:]*:\s*\r?\n([^\r\n<]+)", re.MULTILINE
)
RE_GROUP_NAME = re.compile(r'You are responding in the shared group "([^"]+)"')
RE_WORKER_MARKER = re.compile(r"You are a dispatched worker\.", re.IGNORECASE)
RE_WORKER_COORD = re.compile(
    r"Your coordinator's Orca session ID is:\s*(?:orca_session_id:)?([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
RE_WORKER_TASK = re.compile(
    r"Your task ID is:\s*(task_[A-Za-z0-9_-]+)", re.IGNORECASE
)
RE_TASK_ID_ANY = re.compile(r"\btask_[a-z0-9]{8,}\b", re.IGNORECASE)
RE_WORKER_DISPATCH_HINT = re.compile(
    r"(?:worker-start|structworker_|worker_done)", re.IGNORECASE
)


@dataclass
class BotInfo:
    """Registered Orca bot metadata."""

    folder_name: str
    folder_path: Path
    norm_path: str
    name: str
    bot_id: str
    agent: str


@dataclass
class ConvMeta:
    """Merged conversation metadata from SQLite or JSON cache."""

    conversation_id: str
    title: str = ""
    preview: str = ""
    workspace_uris: list[str] = field(default_factory=list)
    parent_conversation_id: str = ""
    agent_name: str = ""
    last_modified_time: str = ""


@dataclass
class TokenBucket:
    """Aggregated token counters."""

    calls: int = 0
    input_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.output_tokens

    def add(self, inp: int, cache_read: int, out: int, calls: int = 1) -> None:
        self.calls += calls
        self.input_tokens += inp
        self.cache_read_tokens += cache_read
        self.output_tokens += out


@dataclass
class SessionRecord:
    """Analyzed transcript session record."""

    conversation_id: str
    transcript_path: Path
    is_bot: bool
    owner_name: str
    owner_folder: str
    session_kind: str
    title: str
    ws0: str
    norm_ws0: str
    last_active: dt.datetime | None
    bucket: TokenBucket
    by_day: dict[str, TokenBucket]
    by_model: dict[str, TokenBucket]
    coordinator_session_id: str = ""
    worker_task_id: str = ""


def default_bots_dir() -> Path:
    return Path.home() / ".orca" / "bots"


def default_cli_dir() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli"


def default_agy_sessions_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "orca" / "agy-sessions"
    return Path.home() / "AppData" / "Roaming" / "orca" / "agy-sessions"


def normalize_fs_path(uri_or_path: str) -> str:
    """Normalize a file:/// URI or OS path for reliable Windows comparison."""
    if not uri_or_path:
        return ""
    raw = uri_or_path.strip()
    if raw.lower().startswith("file://"):
        parsed = urlparse(raw)
        path = unquote(parsed.path or "")
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            path = f"//{parsed.netloc}{path}"
        if re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]
    else:
        path = unquote(raw)
    if not path:
        return ""
    return os.path.normcase(os.path.normpath(path))


def load_registered_bots(
    bots_dir: Path,
) -> tuple[list[BotInfo], dict[str, BotInfo], dict[str, BotInfo], dict[str, BotInfo]]:
    """Load registered Orca bots from ~/.orca/bots/*/bot.json."""
    bots: list[BotInfo] = []
    path_to_bot: dict[str, BotInfo] = {}
    name_to_bot: dict[str, BotInfo] = {}
    folder_to_bot: dict[str, BotInfo] = {}

    if not bots_dir.is_dir():
        return bots, path_to_bot, name_to_bot, folder_to_bot

    for entry in sorted(bots_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        bot_json = entry / "bot.json"
        if not bot_json.is_file():
            continue
        try:
            data = json.loads(bot_json.read_text(encoding="utf-8"))
        except Exception:
            continue
        name = str(data.get("name") or entry.name).strip()
        norm_path = normalize_fs_path(str(entry))
        bot = BotInfo(
            folder_name=entry.name,
            folder_path=entry,
            norm_path=norm_path,
            name=name,
            bot_id=str(data.get("id") or ""),
            agent=str(data.get("agent") or ""),
        )
        bots.append(bot)
        path_to_bot[norm_path] = bot
        name_to_bot[name] = bot
        folder_to_bot[entry.name.lower()] = bot

    return bots, path_to_bot, name_to_bot, folder_to_bot


def merge_meta(meta_map: dict[str, ConvMeta], candidate: ConvMeta) -> None:
    """Merge metadata entries, preferring non-empty workspace_uris and newer timestamp."""
    existing = meta_map.get(candidate.conversation_id)
    if existing is None:
        meta_map[candidate.conversation_id] = candidate
        return
    cand_has_ws = bool(candidate.workspace_uris)
    ext_has_ws = bool(existing.workspace_uris)
    if cand_has_ws and not ext_has_ws:
        meta_map[candidate.conversation_id] = candidate
    elif ext_has_ws and not cand_has_ws:
        return
    elif (candidate.last_modified_time or "") > (existing.last_modified_time or ""):
        meta_map[candidate.conversation_id] = candidate


def load_meta_from_json_cache(cache_path: Path, meta_map: dict[str, ConvMeta]) -> None:
    """Fallback loader for cache/conversation_metadata.json."""
    if not cache_path.is_file():
        return
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return
    convs = data.get("conversations") or {}
    if not isinstance(convs, dict):
        return
    for cid, payload in convs.items():
        if not isinstance(payload, dict):
            continue
        summary = payload.get("summary") or {}
        if not isinstance(summary, dict):
            continue
        ws_uris = summary.get("WorkspaceURIs") or []
        if not isinstance(ws_uris, list):
            ws_uris = []
        mtime = str(
            summary.get("UpdatedAt")
            or payload.get("last_modified_time")
            or ""
        )
        merge_meta(
            meta_map,
            ConvMeta(
                conversation_id=str(summary.get("ID") or cid),
                title=str(summary.get("Title") or ""),
                preview=str(summary.get("Preview") or ""),
                workspace_uris=[str(u) for u in ws_uris if u],
                parent_conversation_id="",
                agent_name=str(summary.get("AgentName") or ""),
                last_modified_time=mtime,
            ),
        )


def load_meta_from_root(root_dir: Path, meta_map: dict[str, ConvMeta]) -> None:
    """Read conversation_summaries.db read-only, falling back to JSON cache on error."""
    db_path = root_dir / "conversation_summaries.db"
    cache_path = root_dir / "cache" / "conversation_metadata.json"
    if db_path.is_file():
        uri = db_path.resolve().as_uri() + "?mode=ro"
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(uri, uri=True, timeout=2.0)
            rows = con.execute(
                "SELECT conversation_id, title, preview, workspace_uris, "
                "parent_conversation_id, agent_name, last_modified_time "
                "FROM conversation_summaries"
            ).fetchall()
            for row in rows:
                cid, title, preview, ws_raw, parent_id, agent_name, mtime = row
                ws_uris: list[str] = []
                if ws_raw:
                    try:
                        parsed = json.loads(ws_raw)
                        if isinstance(parsed, list):
                            ws_uris = [str(u) for u in parsed if u]
                    except Exception:
                        ws_uris = []
                merge_meta(
                    meta_map,
                    ConvMeta(
                        conversation_id=str(cid or ""),
                        title=str(title or ""),
                        preview=str(preview or ""),
                        workspace_uris=ws_uris,
                        parent_conversation_id=str(parent_id or ""),
                        agent_name=str(agent_name or ""),
                        last_modified_time=str(mtime or ""),
                    ),
                )
            return
        except sqlite3.Error:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    load_meta_from_json_cache(cache_path, meta_map)


def load_all_metadata(cli_dir: Path, agy_sessions_dir: Path) -> dict[str, ConvMeta]:
    """Load and merge conversation metadata across CLI and Orca agy-sessions roots."""
    meta_map: dict[str, ConvMeta] = {}
    if cli_dir.is_dir():
        load_meta_from_root(cli_dir, meta_map)
    if agy_sessions_dir.is_dir():
        for entry in sorted(agy_sessions_dir.iterdir(), key=lambda p: p.name):
            if entry.is_dir():
                load_meta_from_root(entry, meta_map)

    # Inherit workspace_uris from parent conversation when missing on child.
    for meta in meta_map.values():
        if meta.workspace_uris or not meta.parent_conversation_id:
            continue
        visited: set[str] = {meta.conversation_id}
        parent_id = meta.parent_conversation_id
        while parent_id and parent_id not in visited:
            visited.add(parent_id)
            parent = meta_map.get(parent_id)
            if parent is None:
                break
            if parent.workspace_uris:
                meta.workspace_uris = list(parent.workspace_uris)
                break
            parent_id = parent.parent_conversation_id

    return meta_map


def collect_transcripts(cli_dir: Path, agy_sessions_dir: Path) -> list[Path]:
    """Discover transcript.jsonl files across both roots and deduplicate by conversation ID."""
    candidates: list[Path] = []
    cli_brain = cli_dir / "brain"
    if cli_brain.is_dir():
        candidates.extend(cli_brain.rglob("transcript.jsonl"))
    if agy_sessions_dir.is_dir():
        for entry in agy_sessions_dir.iterdir():
            brain_dir = entry / "brain"
            if brain_dir.is_dir():
                candidates.extend(brain_dir.rglob("transcript.jsonl"))

    best_by_cid: dict[str, tuple[tuple[int, float], Path]] = {}
    for tf in candidates:
        if tf.parent.name != "logs" or tf.parent.parent.name != ".system_generated":
            continue
        cid = tf.parents[2].name
        try:
            st = tf.stat()
            score = (st.st_size, st.st_mtime)
        except OSError:
            continue
        prev = best_by_cid.get(cid)
        if prev is None or score > prev[0]:
            best_by_cid[cid] = (score, tf)

    return [item[1] for item in best_by_cid.values()]


def parse_iso_to_local(ts: str) -> dt.datetime | None:
    """Parse ISO-8601 UTC/offset timestamp string into local aware datetime."""
    if not ts:
        return None
    cleaned = ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone()


def clean_single_line(text: str, max_len: int = 48) -> str:
    """Collapse whitespace and truncate by display width."""
    collapsed = re.sub(r"\s+", " ", text or "").strip()
    if display_width(collapsed) <= max_len:
        return collapsed
    return truncate_display(collapsed, max_len)


RE_USER_REQUEST = re.compile(r"<USER_REQUEST>([\s\S]*?)</USER_REQUEST>")
RE_META_BLOCKS = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>[\s\S]*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>"
)


def extract_clean_user_prompt(raw_text: str) -> str:
    """Strip Orca wrapper tags and injected system blocks to recover the user's actual message."""
    if not raw_text:
        return ""
    m_req = RE_USER_REQUEST.search(raw_text)
    body = m_req.group(1) if m_req else RE_META_BLOCKS.sub(" ", raw_text)
    if ">>>" in body:
        body = body.rsplit(">>>", 1)[-1]
    blocks = [b.strip() for b in re.split(r"\r?\n\s*\r?\n", body) if b.strip()]
    kept: list[str] = []
    for blk in blocks:
        if blk.startswith("[") and blk.endswith("]"):
            continue
        if "you are in your first run" in blk.lower() and (
            blk.startswith("[") or "Orca" in blk
        ):
            continue
        kept.append(blk)
    return "\n".join(kept).strip()


def extract_session_title(
    meta_title: str,
    meta_preview: str,
    first_user: str,
    session_kind: str,
    last_window_user: str = "",
) -> str:
    """Choose a concise human-readable title/summary for a session."""
    if session_kind == "Home Chat":
        cleaned_last = extract_clean_user_prompt(last_window_user)
        if cleaned_last:
            return clean_single_line(cleaned_last, 44)
        if meta_title and not meta_title.lstrip().startswith("[tool "):
            return clean_single_line(meta_title, 44)
        return "Home Chat 直聊"

    if meta_title and not meta_title.lstrip().startswith("[tool "):
        return clean_single_line(meta_title, 44)

    subj_match = RE_SUBJECT_LINE.search(first_user or "")
    if subj_match:
        return clean_single_line(subj_match.group(1), 44)

    instr_match = RE_ORIG_INSTR.search(first_user or "")
    if instr_match:
        return clean_single_line(instr_match.group(1), 44)

    grp_match = RE_GROUP_NAME.search(first_user or "")
    if grp_match:
        return clean_single_line(f"群聊「{grp_match.group(1)}」", 44)

    if session_kind == "首次初始化":
        return "首次初始化固化规则"

    if session_kind == "后台维护":
        return "后台记忆整理 / 巡检"

    source = meta_preview or first_user or ""
    source = re.sub(r"\[Orca: your other chats active[\s\S]*?>>>", " ", source)
    source = re.sub(r"</?USER_REQUEST>", " ", source)
    source = re.sub(r"\[Orca:[^\]]+\]", " ", source)
    source = re.sub(r"────[^─]+────", " ", source)
    cleaned = clean_single_line(source, 44)
    return cleaned or "(无标题)"


def classify_session_kind(
    ws0: str,
    meta_title: str,
    first_user: str,
    total_user_turns: int = 1,
    has_non_first_day_activity: bool = False,
) -> str:
    """Classify a bot session into 后台维护 / 首次初始化 / Home Chat / 群聊/派单 / 日常对话."""
    ws0_lower = (ws0 or "").lower()
    title_lower = (meta_title or "").lower()
    user_lower = (first_user or "").lower()

    if (
        "acp-tool-free" in ws0_lower
        or "memory tidy up" in title_lower
        or "memory management" in title_lower
    ):
        return "后台维护"
    if "you are in your first run" in user_lower:
        if total_user_turns > 1 or has_non_first_day_activity:
            return "Home Chat"
        return "首次初始化"
    if (
        "shared group" in user_lower
        or "orca_session_id:bot-group-member" in user_lower
        or "from: orca_session_id:" in user_lower
    ):
        return "群聊/派单"
    return "日常对话"


def extract_worker_refs(first_user: str) -> tuple[str, str]:
    """Extract coordinator session ID and task ID from a dispatched worker prompt."""
    if not first_user or not RE_WORKER_MARKER.search(first_user):
        return "", ""
    coord_match = RE_WORKER_COORD.search(first_user)
    task_match = RE_WORKER_TASK.search(first_user)
    coord_id = coord_match.group(1).strip() if coord_match else ""
    task_id = task_match.group(1).strip() if task_match else ""
    return coord_id, task_id


def collect_spawned_task_ids(transcript_path: Path) -> set[str]:
    """Collect dispatched task_* IDs referenced inside a bot's own transcript."""
    has_hint = False
    found_ids: set[str] = set()
    try:
        with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                if not has_hint and RE_WORKER_DISPATCH_HINT.search(raw_line):
                    has_hint = True
                for tid in RE_TASK_ID_ANY.findall(raw_line):
                    found_ids.add(tid.lower())
    except OSError:
        return set()
    return found_ids if has_hint else set()


def load_orca_bot_chat_map(registered_bots: list[BotInfo]) -> dict[str, BotInfo]:
    """Query `orca bot chats --bot <name> --all --json` lazily to map chat IDs to bots."""
    if not registered_bots:
        return {}

    def query_one(bot: BotInfo) -> tuple[BotInfo, list[str]]:
        try:
            proc = subprocess.run(
                ["orca", "bot", "chats", "--bot", bot.name, "--all", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
            )
        except (OSError, subprocess.SubprocessError):
            return bot, []
        if proc.returncode != 0 or not proc.stdout.strip():
            return bot, []
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            return bot, []
        chats = (payload.get("result") or {}).get("chats") or []
        ids: list[str] = []
        for ch in chats:
            if not isinstance(ch, dict):
                continue
            cid = str(ch.get("id") or "").strip()
            if cid.lower().startswith("chat:"):
                cid = cid[5:].strip()
            if cid:
                ids.append(cid.lower())
        return bot, ids

    chat_map: dict[str, BotInfo] = {}
    max_workers = min(4, max(1, len(registered_bots)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for bot, chat_ids in pool.map(query_one, registered_bots):
            for cid in chat_ids:
                chat_map[cid] = bot
    return chat_map


def attribute_session(
    ws0: str,
    first_user: str,
    path_to_bot: dict[str, BotInfo],
    name_to_bot: dict[str, BotInfo],
    folder_to_bot: dict[str, BotInfo],
) -> tuple[bool, str, str, str]:
    """Resolve whether a transcript belongs to a registered bot."""
    norm_ws0 = normalize_fs_path(ws0)
    if norm_ws0 and norm_ws0 in path_to_bot:
        bot = path_to_bot[norm_ws0]
        return True, bot.name, bot.folder_name, norm_ws0

    if not ws0 or "acp-tool-free" in ws0.lower():
        for pattern, lookup in (
            (RE_ORCH_TO_BOT, name_to_bot),
            (RE_SHARED_GROUP_AS, name_to_bot),
        ):
            m = pattern.search(first_user or "")
            if m:
                bot = lookup.get(m.group(1).strip())
                if bot is not None:
                    return True, bot.name, bot.folder_name, norm_ws0

        m_path = RE_ORCA_BOT_PATH.search(first_user or "")
        if m_path:
            bot = folder_to_bot.get(m_path.group(1).strip().lower())
            if bot is not None:
                return True, bot.name, bot.folder_name, norm_ws0

    label = Path(norm_ws0).name if norm_ws0 else "(未知工作区)"
    return False, label, "", norm_ws0


def parse_transcript(
    transcript_path: Path,
    meta: ConvMeta | None,
    path_to_bot: dict[str, BotInfo],
    name_to_bot: dict[str, BotInfo],
    folder_to_bot: dict[str, BotInfo],
    since_date: dt.date | None,
    until_date: dt.date | None,
) -> SessionRecord | None:
    """Stream-parse a transcript.jsonl file and aggregate filtered step tokens."""
    cid = transcript_path.parents[2].name
    ws0 = meta.workspace_uris[0] if (meta and meta.workspace_uris) else ""
    meta_title = meta.title if meta else ""
    meta_preview = meta.preview if meta else ""

    first_user = ""
    first_user_date: dt.date | None = None
    total_user_turns = 0
    last_user_any = ""
    last_window_user = ""
    has_non_first_day_activity = False
    bucket = TokenBucket()
    by_day: dict[str, TokenBucket] = {}
    by_model: dict[str, TokenBucket] = {}
    last_active: dt.datetime | None = None
    has_any_token_step = False

    with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue

            if obj.get("type") == "USER_INPUT" and obj.get("content"):
                raw_user = str(obj["content"])
                if not first_user:
                    first_user = raw_user
                u_dt = parse_iso_to_local(str(obj.get("created_at") or ""))
                if first_user_date is None and u_dt is not None:
                    first_user_date = u_dt.date()
                cleaned_u = extract_clean_user_prompt(raw_user)
                if cleaned_u:
                    total_user_turns += 1
                    last_user_any = raw_user
                    if u_dt is not None:
                        u_date = u_dt.date()
                        in_win = (since_date is None or u_date >= since_date) and (
                            until_date is None or u_date <= until_date
                        )
                        if in_win:
                            last_window_user = raw_user
                    elif since_date is None and until_date is None:
                        last_window_user = raw_user

            inp = obj.get("input_tokens")
            cache_read = obj.get("cache_read_tokens")
            out = obj.get("output_tokens")
            if inp is None and cache_read is None and out is None:
                continue

            has_any_token_step = True
            step_dt = parse_iso_to_local(str(obj.get("created_at") or ""))
            if step_dt is None:
                try:
                    step_dt = dt.datetime.fromtimestamp(
                        transcript_path.stat().st_mtime
                    ).astimezone()
                except OSError:
                    step_dt = None

            if step_dt is not None:
                step_date = step_dt.date()
                if since_date is not None and step_date < since_date:
                    continue
                if until_date is not None and step_date > until_date:
                    continue
                if first_user_date is not None and step_date != first_user_date:
                    has_non_first_day_activity = True
                day_key = step_date.isoformat()
                if last_active is None or step_dt > last_active:
                    last_active = step_dt
            else:
                if since_date is not None or until_date is not None:
                    continue
                day_key = "未知日期"

            i_val = int(inp or 0)
            c_val = int(cache_read or 0)
            o_val = int(out or 0)
            model_name = str(obj.get("model") or "unknown")

            bucket.add(i_val, c_val, o_val)
            if day_key not in by_day:
                by_day[day_key] = TokenBucket()
            by_day[day_key].add(i_val, c_val, o_val)

            if model_name not in by_model:
                by_model[model_name] = TokenBucket()
            by_model[model_name].add(i_val, c_val, o_val)

    if not has_any_token_step or bucket.calls == 0:
        return None

    is_bot, owner_name, owner_folder, norm_ws0 = attribute_session(
        ws0, first_user, path_to_bot, name_to_bot, folder_to_bot
    )
    coord_id, task_id = ("", "") if is_bot else extract_worker_refs(first_user)
    session_kind = (
        classify_session_kind(
            ws0,
            meta_title,
            first_user,
            total_user_turns=total_user_turns,
            has_non_first_day_activity=has_non_first_day_activity,
        )
        if is_bot
        else "普通会话"
    )
    title = extract_session_title(
        meta_title,
        meta_preview,
        first_user,
        session_kind,
        last_window_user=last_window_user or last_user_any,
    )

    return SessionRecord(
        conversation_id=cid,
        transcript_path=transcript_path,
        is_bot=is_bot,
        owner_name=owner_name,
        owner_folder=owner_folder,
        session_kind=session_kind,
        title=title,
        ws0=ws0,
        norm_ws0=norm_ws0,
        last_active=last_active,
        bucket=bucket,
        by_day=by_day,
        by_model=by_model,
        coordinator_session_id=coord_id,
        worker_task_id=task_id,
    )


def char_width(ch: str) -> int:
    if unicodedata.category(ch).startswith("M") or unicodedata.category(ch) == "Cf":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    return sum(char_width(ch) for ch in text)


def truncate_display(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    ellipsis = "..."
    target = max(0, max_width - len(ellipsis))
    out: list[str] = []
    width = 0
    for ch in text:
        w = char_width(ch)
        if width + w > target:
            break
        out.append(ch)
        width += w
    return "".join(out) + ellipsis


def pad_display(text: str, width: int, align: str = "<") -> str:
    cur = display_width(text)
    pad = max(0, width - cur)
    if align == ">":
        return (" " * pad) + text
    return text + (" " * pad)


def format_table(
    headers: list[str],
    rows: list[list[str]],
    alignments: list[str] | None = None,
) -> str:
    """Render an aligned plain-text table supporting CJK display widths."""
    if alignments is None:
        alignments = ["<"] * len(headers)
    widths = [display_width(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], display_width(cell))

    lines: list[str] = []
    header_line = "  ".join(
        pad_display(h, widths[i], alignments[i]) for i, h in enumerate(headers)
    )
    sep_line = "  ".join("-" * widths[i] for i in range(len(headers)))
    lines.append(header_line)
    lines.append(sep_line)
    for row in rows:
        lines.append(
            "  ".join(
                pad_display(row[i], widths[i], alignments[i])
                for i in range(len(headers))
            )
        )
    return "\n".join(lines)


def format_md_table(
    headers: list[str],
    rows: list[list[str]],
    alignments: list[str] | None = None,
) -> str:
    """Render a GitHub-flavored Markdown table."""
    if alignments is None:
        alignments = ["<"] * len(headers)

    def esc(val: str) -> str:
        return val.replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(esc(h) for h in headers) + " |",
        "| "
        + " | ".join("---:" if a == ">" else "---" for a in alignments)
        + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(esc(c) for c in row) + " |")
    return "\n".join(lines)


def fmt_int(n: int) -> str:
    return f"{n:,}"


def fmt_pct(part: int, whole: int) -> str:
    if whole <= 0:
        return "0.0%"
    return f"{(part / whole) * 100:.1f}%"


def parse_date_arg(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError as exc:
        raise SystemExit(f"日期格式无效: {value!r}，请使用 YYYY-MM-DD。") from exc


def build_report_data(
    registered_bots: list[BotInfo],
    sessions: list[SessionRecord],
    selected_bots: set[str] | None,
) -> dict[str, Any]:
    """Aggregate parsed sessions into bot, kind, daily, model, and non-bot views."""
    bot_sessions = [s for s in sessions if s.is_bot]
    non_bot_sessions = [s for s in sessions if not s.is_bot]

    if selected_bots:
        bot_sessions = [s for s in bot_sessions if s.owner_name in selected_bots]

    # 1. Per-bot summary (keep registered bots even if 0 in selected range)
    bot_buckets: dict[str, TokenBucket] = {}
    bot_session_counts: dict[str, int] = {}
    bot_folders: dict[str, str] = {}
    for b in registered_bots:
        if selected_bots and b.name not in selected_bots:
            continue
        bot_buckets[b.name] = TokenBucket()
        bot_session_counts[b.name] = 0
        bot_folders[b.name] = b.folder_name

    for s in bot_sessions:
        if s.owner_name not in bot_buckets:
            bot_buckets[s.owner_name] = TokenBucket()
            bot_session_counts[s.owner_name] = 0
            bot_folders[s.owner_name] = s.owner_folder
        bot_session_counts[s.owner_name] += 1
        bot_buckets[s.owner_name].add(
            s.bucket.input_tokens,
            s.bucket.cache_read_tokens,
            s.bucket.output_tokens,
            s.bucket.calls,
        )

    bot_grand = TokenBucket()
    for bkt in bot_buckets.values():
        bot_grand.add(bkt.input_tokens, bkt.cache_read_tokens, bkt.output_tokens, bkt.calls)

    bot_rows_sorted = sorted(
        bot_buckets.items(),
        key=lambda kv: (-kv[1].total_tokens, kv[0]),
    )

    # 2. Bot x session_kind breakdown
    kind_buckets: dict[tuple[str, str], TokenBucket] = {}
    kind_session_counts: dict[tuple[str, str], int] = {}
    for s in bot_sessions:
        key = (s.owner_name, s.session_kind)
        if key not in kind_buckets:
            kind_buckets[key] = TokenBucket()
            kind_session_counts[key] = 0
        kind_session_counts[key] += 1
        kind_buckets[key].add(
            s.bucket.input_tokens,
            s.bucket.cache_read_tokens,
            s.bucket.output_tokens,
            s.bucket.calls,
        )

    kind_rows_sorted = sorted(
        kind_buckets.items(),
        key=lambda kv: (-kv[1].total_tokens, kv[0][0], kv[0][1]),
    )

    # 3. Daily x Bot breakdown
    daily_buckets: dict[tuple[str, str], TokenBucket] = {}
    for s in bot_sessions:
        for day_key, dbkt in s.by_day.items():
            key = (day_key, s.owner_name)
            if key not in daily_buckets:
                daily_buckets[key] = TokenBucket()
            daily_buckets[key].add(
                dbkt.input_tokens, dbkt.cache_read_tokens, dbkt.output_tokens, dbkt.calls
            )

    daily_rows_sorted = sorted(
        daily_buckets.items(),
        key=lambda kv: (kv[0][0], kv[1].total_tokens),
        reverse=True,
    )

    # 4. Bot x Model breakdown
    model_buckets: dict[tuple[str, str], TokenBucket] = {}
    for s in bot_sessions:
        for model_name, mbkt in s.by_model.items():
            key = (s.owner_name, model_name)
            if key not in model_buckets:
                model_buckets[key] = TokenBucket()
            model_buckets[key].add(
                mbkt.input_tokens, mbkt.cache_read_tokens, mbkt.output_tokens, mbkt.calls
            )

    model_rows_sorted = sorted(
        model_buckets.items(),
        key=lambda kv: (-kv[1].total_tokens, kv[0][0], kv[0][1]),
    )

    # 5. Non-bot workspace summary
    non_bot_buckets: dict[str, TokenBucket] = {}
    non_bot_counts: dict[str, int] = {}
    for s in non_bot_sessions:
        key = s.owner_name
        if key not in non_bot_buckets:
            non_bot_buckets[key] = TokenBucket()
            non_bot_counts[key] = 0
        non_bot_counts[key] += 1
        non_bot_buckets[key].add(
            s.bucket.input_tokens,
            s.bucket.cache_read_tokens,
            s.bucket.output_tokens,
            s.bucket.calls,
        )

    non_bot_rows_sorted = sorted(
        non_bot_buckets.items(),
        key=lambda kv: (-kv[1].total_tokens, kv[0]),
    )

    # 6. Session detail list (newest first)
    bot_sessions_sorted = sorted(
        bot_sessions,
        key=lambda s: (
            s.last_active.timestamp() if s.last_active else 0.0,
            s.bucket.total_tokens,
        ),
        reverse=True,
    )

    return {
        "bot_sessions": bot_sessions_sorted,
        "non_bot_sessions": non_bot_sessions,
        "bot_rows": bot_rows_sorted,
        "bot_session_counts": bot_session_counts,
        "bot_folders": bot_folders,
        "bot_grand": bot_grand,
        "kind_rows": kind_rows_sorted,
        "kind_session_counts": kind_session_counts,
        "daily_rows": daily_rows_sorted,
        "model_rows": model_rows_sorted,
        "non_bot_rows": non_bot_rows_sorted,
        "non_bot_counts": non_bot_counts,
    }


def render_tables(
    report: dict[str, Any],
    registered_bots: list[BotInfo],
    since_date: dt.date | None,
    until_date: dt.date | None,
    selected_bots: set[str] | None,
    include_non_bots: bool,
    by_model: bool,
    show_sessions: bool,
    markdown: bool = False,
) -> str:
    """Render either terminal-aligned text or Markdown report."""
    now_str = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    if since_date and until_date:
        range_str = f"{since_date.isoformat()} ~ {until_date.isoformat()}"
    elif since_date:
        range_str = f"{since_date.isoformat()} ~ 至今"
    elif until_date:
        range_str = f"最早 ~ {until_date.isoformat()}"
    else:
        range_str = "全部时间"

    bot_sessions: list[SessionRecord] = report["bot_sessions"]
    non_bot_sessions: list[SessionRecord] = report["non_bot_sessions"]
    bot_grand: TokenBucket = report["bot_grand"]
    fmt_tbl = format_md_table if markdown else format_table

    parts: list[str] = []
    worker_count = sum(1 for s in bot_sessions if s.session_kind == "派生Worker")
    worker_note = f"（含 {worker_count} 个派生Worker）" if worker_count > 0 else ""
    if markdown:
        parts.append("# Orca Bots Token 消耗统计报告\n")
        parts.append(f"- **统计时间**: {now_str}")
        parts.append(f"- **时间范围**: {range_str}")
        parts.append(
            f"- **已注册 Bot**: {len(registered_bots)} 个"
            + (f"（筛选: {', '.join(sorted(selected_bots))}）" if selected_bots else "")
        )
        parts.append(f"- **纳入 Bot 会话**: {len(bot_sessions)} 个{worker_note}")
        if not include_non_bots:
            parts.append(
                f"- **未计入非 Bot 普通会话**: {len(non_bot_sessions)} 个（加 `--all` 可查看）"
            )
        parts.append("")
    else:
        parts.append("=== Orca Bots Token 消耗统计 ===")
        parts.append(
            f"统计时间: {now_str} | 时间范围: {range_str} | "
            f"已注册 Bot: {len(registered_bots)} | 匹配 Bot 会话: {len(bot_sessions)}{worker_note}"
        )
        if not include_non_bots:
            parts.append(
                f"提示: 已跳过 {len(non_bot_sessions)} 个非 Bot 普通会话（如需一并查看请加 --all）。"
            )
        if selected_bots:
            parts.append(f"Bot 筛选: {', '.join(sorted(selected_bots))}")
        parts.append("")

    # Table 1: By Bot
    t1_headers = [
        "Bot",
        "目录",
        "会话数",
        "调用次数",
        "新增输入",
        "缓存读取",
        "输出",
        "总计 Token",
        "占比",
    ]
    t1_align = ["<", "<", ">", ">", ">", ">", ">", ">", ">"]
    t1_rows: list[list[str]] = []
    for bot_name, bkt in report["bot_rows"]:
        t1_rows.append(
            [
                bot_name,
                report["bot_folders"].get(bot_name, ""),
                str(report["bot_session_counts"].get(bot_name, 0)),
                fmt_int(bkt.calls),
                fmt_int(bkt.input_tokens),
                fmt_int(bkt.cache_read_tokens),
                fmt_int(bkt.output_tokens),
                fmt_int(bkt.total_tokens),
                fmt_pct(bkt.total_tokens, bot_grand.total_tokens),
            ]
        )
    t1_rows.append(
        [
            "合计",
            "-",
            str(len(bot_sessions)),
            fmt_int(bot_grand.calls),
            fmt_int(bot_grand.input_tokens),
            fmt_int(bot_grand.cache_read_tokens),
            fmt_int(bot_grand.output_tokens),
            fmt_int(bot_grand.total_tokens),
            "100.0%" if bot_grand.total_tokens > 0 else "0.0%",
        ]
    )
    parts.append("## 1. 按 Bot 汇总" if markdown else "[1] 按 Bot 汇总")
    parts.append(fmt_tbl(t1_headers, t1_rows, t1_align))
    parts.append("")

    # Table 2: By Bot x Kind
    if report["kind_rows"]:
        t2_headers = [
            "Bot",
            "类型",
            "会话数",
            "调用次数",
            "新增输入",
            "缓存读取",
            "输出",
            "总计 Token",
        ]
        t2_align = ["<", "<", ">", ">", ">", ">", ">", ">"]
        t2_rows = [
            [
                bot_name,
                kind,
                str(report["kind_session_counts"][(bot_name, kind)]),
                fmt_int(bkt.calls),
                fmt_int(bkt.input_tokens),
                fmt_int(bkt.cache_read_tokens),
                fmt_int(bkt.output_tokens),
                fmt_int(bkt.total_tokens),
            ]
            for (bot_name, kind), bkt in report["kind_rows"]
        ]
        parts.append(
            "## 2. 按 Bot × 会话类型拆分" if markdown else "[2] 按 Bot × 会话类型拆分"
        )
        parts.append(fmt_tbl(t2_headers, t2_rows, t2_align))
        parts.append("")

    # Table 3: Daily x Bot
    if report["daily_rows"]:
        t3_headers = [
            "日期",
            "Bot",
            "调用次数",
            "新增输入",
            "缓存读取",
            "输出",
            "总计 Token",
        ]
        t3_align = ["<", "<", ">", ">", ">", ">", ">"]
        t3_rows = [
            [
                day_key,
                bot_name,
                fmt_int(bkt.calls),
                fmt_int(bkt.input_tokens),
                fmt_int(bkt.cache_read_tokens),
                fmt_int(bkt.output_tokens),
                fmt_int(bkt.total_tokens),
            ]
            for (day_key, bot_name), bkt in report["daily_rows"]
        ]
        parts.append(
            "## 3. 按日期汇总（本地时间）" if markdown else "[3] 按日期汇总（本地时间）"
        )
        parts.append(fmt_tbl(t3_headers, t3_rows, t3_align))
        parts.append("")

    # Table 4: Sessions
    if show_sessions and bot_sessions:
        t4_headers = [
            "最后活跃",
            "Bot",
            "类型",
            "会话ID",
            "调用",
            "新增输入",
            "缓存读取",
            "输出",
            "总计 Token",
            "标题/摘要",
        ]
        t4_align = ["<", "<", "<", "<", ">", ">", ">", ">", ">", "<"]
        t4_rows = [
            [
                s.last_active.strftime("%Y-%m-%d %H:%M") if s.last_active else "-",
                s.owner_name,
                s.session_kind,
                s.conversation_id[:8],
                fmt_int(s.bucket.calls),
                fmt_int(s.bucket.input_tokens),
                fmt_int(s.bucket.cache_read_tokens),
                fmt_int(s.bucket.output_tokens),
                fmt_int(s.bucket.total_tokens),
                s.title,
            ]
            for s in bot_sessions
        ]
        parts.append("## 4. Bot 会话明细" if markdown else "[4] Bot 会话明细")
        parts.append(fmt_tbl(t4_headers, t4_rows, t4_align))
        parts.append("")

    # Optional: By Model
    if by_model and report["model_rows"]:
        t5_headers = [
            "Bot",
            "模型",
            "调用次数",
            "新增输入",
            "缓存读取",
            "输出",
            "总计 Token",
        ]
        t5_align = ["<", "<", ">", ">", ">", ">", ">"]
        t5_rows = [
            [
                bot_name,
                model_name,
                fmt_int(bkt.calls),
                fmt_int(bkt.input_tokens),
                fmt_int(bkt.cache_read_tokens),
                fmt_int(bkt.output_tokens),
                fmt_int(bkt.total_tokens),
            ]
            for (bot_name, model_name), bkt in report["model_rows"]
        ]
        parts.append("## 5. 按 Bot × 模型拆分" if markdown else "[5] 按 Bot × 模型拆分")
        parts.append(fmt_tbl(t5_headers, t5_rows, t5_align))
        parts.append("")

    # Optional: Non-Bot Workspaces
    if include_non_bots and report["non_bot_rows"]:
        t6_headers = [
            "工作区",
            "会话数",
            "调用次数",
            "新增输入",
            "缓存读取",
            "输出",
            "总计 Token",
        ]
        t6_align = ["<", ">", ">", ">", ">", ">", ">"]
        t6_rows: list[list[str]] = []
        nb_grand = TokenBucket()
        for ws_label, bkt in report["non_bot_rows"]:
            nb_grand.add(
                bkt.input_tokens, bkt.cache_read_tokens, bkt.output_tokens, bkt.calls
            )
            t6_rows.append(
                [
                    ws_label,
                    str(report["non_bot_counts"][ws_label]),
                    fmt_int(bkt.calls),
                    fmt_int(bkt.input_tokens),
                    fmt_int(bkt.cache_read_tokens),
                    fmt_int(bkt.output_tokens),
                    fmt_int(bkt.total_tokens),
                ]
            )
        t6_rows.append(
            [
                "非 Bot 合计",
                str(len(non_bot_sessions)),
                fmt_int(nb_grand.calls),
                fmt_int(nb_grand.input_tokens),
                fmt_int(nb_grand.cache_read_tokens),
                fmt_int(nb_grand.output_tokens),
                fmt_int(nb_grand.total_tokens),
            ]
        )
        parts.append("## 6. 非 Bot 普通会话汇总" if markdown else "[6] 非 Bot 普通会话汇总")
        parts.append(fmt_tbl(t6_headers, t6_rows, t6_align))
        parts.append("")

    if markdown:
        parts.append(
            "> 口径说明：`新增输入 (input_tokens)` 为当步未命中缓存的新增输入；"
            "`缓存读取 (cache_read_tokens)` 为命中上下文缓存读取；"
            "`输出 (output_tokens)` 为模型输出；"
            "`总计 Token = 新增输入 + 缓存读取 + 输出`。"
        )
    else:
        parts.append(
            "口径说明: 新增输入(input_tokens)=当步新增上下文 | "
            "缓存读取(cache_read_tokens)=命中缓存读取 | "
            "输出(output_tokens)=模型生成 | 总计=三者之和"
        )

    return "\n".join(parts)


def resolve_export_path(raw_arg: str, default_filename: str) -> Path:
    if raw_arg == "__AUTO__":
        return Path(__file__).resolve().parent / "reports" / default_filename
    return Path(raw_arg).expanduser()


def write_csv_report(
    csv_path: Path,
    sessions: list[SessionRecord],
    range_str: str,
) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "日期范围",
                "是否Bot",
                "Bot或工作区",
                "Bot目录",
                "会话类型",
                "会话ID",
                "会话标题",
                "最后活跃时间",
                "调用次数",
                "新增输入(input_tokens)",
                "缓存读取(cache_read_tokens)",
                "输出(output_tokens)",
                "总计Token",
                "模型列表",
                "日志路径",
            ]
        )
        for s in sessions:
            writer.writerow(
                [
                    range_str,
                    "是" if s.is_bot else "否",
                    s.owner_name,
                    s.owner_folder,
                    s.session_kind,
                    s.conversation_id,
                    s.title,
                    s.last_active.strftime("%Y-%m-%d %H:%M:%S") if s.last_active else "",
                    s.bucket.calls,
                    s.bucket.input_tokens,
                    s.bucket.cache_read_tokens,
                    s.bucket.output_tokens,
                    s.bucket.total_tokens,
                    "; ".join(sorted(s.by_model.keys())),
                    str(s.transcript_path),
                ]
            )


def build_json_payload(
    report: dict[str, Any],
    registered_bots: list[BotInfo],
    since_date: dt.date | None,
    until_date: dt.date | None,
    selected_bots: set[str] | None,
    include_non_bots: bool,
    by_model: bool,
    exports: dict[str, str],
) -> dict[str, Any]:
    bot_grand: TokenBucket = report["bot_grand"]

    def bkt_dict(b: TokenBucket) -> dict[str, int]:
        return {
            "calls": b.calls,
            "input_tokens": b.input_tokens,
            "cache_read_tokens": b.cache_read_tokens,
            "output_tokens": b.output_tokens,
            "total_tokens": b.total_tokens,
        }

    payload: dict[str, Any] = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "filter": {
            "since": since_date.isoformat() if since_date else None,
            "until": until_date.isoformat() if until_date else None,
            "bots": sorted(selected_bots) if selected_bots else None,
        },
        "registered_bots_count": len(registered_bots),
        "matched_bot_sessions_count": len(report["bot_sessions"]),
        "matched_worker_sessions_count": sum(
            1 for s in report["bot_sessions"] if s.session_kind == "派生Worker"
        ),
        "non_bot_sessions_count": len(report["non_bot_sessions"]),
        "bots_summary": [
            {
                "bot": bot_name,
                "folder": report["bot_folders"].get(bot_name, ""),
                "sessions": report["bot_session_counts"].get(bot_name, 0),
                "share_percent": round(
                    (bkt.total_tokens / bot_grand.total_tokens) * 100, 2
                )
                if bot_grand.total_tokens > 0
                else 0.0,
                **bkt_dict(bkt),
            }
            for bot_name, bkt in report["bot_rows"]
        ],
        "bots_total": bkt_dict(bot_grand),
        "bot_kind_summary": [
            {
                "bot": bot_name,
                "session_kind": kind,
                "sessions": report["kind_session_counts"][(bot_name, kind)],
                **bkt_dict(bkt),
            }
            for (bot_name, kind), bkt in report["kind_rows"]
        ],
        "daily_summary": [
            {
                "date": day_key,
                "bot": bot_name,
                **bkt_dict(bkt),
            }
            for (day_key, bot_name), bkt in report["daily_rows"]
        ],
        "sessions": [
            {
                "conversation_id": s.conversation_id,
                "bot": s.owner_name,
                "folder": s.owner_folder,
                "session_kind": s.session_kind,
                "title": s.title,
                "last_active": s.last_active.isoformat(timespec="seconds")
                if s.last_active
                else None,
                "models": sorted(s.by_model.keys()),
                "transcript_path": str(s.transcript_path),
                **(
                    {"coordinator_session_id": s.coordinator_session_id}
                    if s.coordinator_session_id
                    else {}
                ),
                **({"worker_task_id": s.worker_task_id} if s.worker_task_id else {}),
                **bkt_dict(s.bucket),
            }
            for s in report["bot_sessions"]
        ],
        "exports": exports,
    }

    if by_model:
        payload["bot_model_summary"] = [
            {
                "bot": bot_name,
                "model": model_name,
                **bkt_dict(bkt),
            }
            for (bot_name, model_name), bkt in report["model_rows"]
        ]

    if include_non_bots:
        payload["non_bot_summary"] = [
            {
                "workspace": ws_label,
                "sessions": report["non_bot_counts"][ws_label],
                **bkt_dict(bkt),
            }
            for ws_label, bkt in report["non_bot_rows"]
        ]
        payload["non_bot_sessions"] = [
            {
                "conversation_id": s.conversation_id,
                "workspace": s.owner_name,
                "title": s.title,
                "last_active": s.last_active.isoformat(timespec="seconds")
                if s.last_active
                else None,
                "models": sorted(s.by_model.keys()),
                "transcript_path": str(s.transcript_path),
                **bkt_dict(s.bucket),
            }
            for s in report["non_bot_sessions"]
        ]

    return payload


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="统计 Orca Bots（底层 Antigravity 日志）的本地 Token 消耗。"
    )
    parser.add_argument(
        "--bot",
        action="append",
        dest="bots",
        help="按 Bot 名称筛选（可多次传入，如 --bot 总编 --bot 选题研究员）",
    )
    parser.add_argument(
        "--days",
        type=int,
        help="只统计最近 N 个本地自然日（含今天，如 --days 1 表示今天，--days 7 表示近 7 天）",
    )
    parser.add_argument("--since", help="起始本地日期 YYYY-MM-DD（含当日）")
    parser.add_argument("--until", help="结束本地日期 YYYY-MM-DD（含当日）")
    parser.add_argument(
        "--all",
        "--include-non-bots",
        action="store_true",
        dest="include_non_bots",
        help="额外列出非 Bot 普通工作区会话汇总",
    )
    parser.add_argument(
        "--by-model",
        action="store_true",
        help="增加按 Bot × 模型拆分统计表",
    )
    parser.add_argument(
        "--no-sessions",
        action="store_true",
        help="隐藏单条会话明细表，仅保留汇总表",
    )
    parser.add_argument(
        "--export-md",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="导出 Markdown 报告（不传路径时默认写入 reports/YYYY-MM-DD-bot-token-report.md）",
    )
    parser.add_argument(
        "--export-csv",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="导出会话级 CSV（UTF-8 BOM，默认写入 reports/YYYY-MM-DD-bot-token-sessions.csv）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以结构化 JSON 格式输出到标准输出",
    )
    parser.add_argument(
        "--exclude-workers",
        action="store_true",
        help="不将 Bot 派出的 Worker 会话归入 Bot 汇总（留在非 Bot 列表）",
    )
    parser.add_argument(
        "--no-orca-cli",
        action="store_true",
        help="禁用 `orca bot chats` 兜底查询，仅使用离线日志关联",
    )
    parser.add_argument(
        "--bots-dir",
        type=Path,
        default=default_bots_dir(),
        help="覆盖 Orca bots 目录（默认 ~/.orca/bots）",
    )
    parser.add_argument(
        "--cli-dir",
        type=Path,
        default=default_cli_dir(),
        help="覆盖 Antigravity CLI 目录（默认 ~/.gemini/antigravity-cli）",
    )
    parser.add_argument(
        "--agy-sessions-dir",
        type=Path,
        default=default_agy_sessions_dir(),
        help="覆盖 Orca agy-sessions 目录（默认 %%APPDATA%%\\orca\\agy-sessions）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.days is not None and args.days < 1:
        raise SystemExit("--days 必须大于等于 1。")

    today = dt.datetime.now().astimezone().date()
    since_date = parse_date_arg(args.since)
    until_date = parse_date_arg(args.until)

    if args.days is not None:
        days_since = today - dt.timedelta(days=args.days - 1)
        if since_date is None or days_since > since_date:
            since_date = days_since
        if until_date is None:
            until_date = today

    if since_date and until_date and since_date > until_date:
        raise SystemExit("起始日期 --since 不能晚于结束日期 --until。")

    registered_bots, path_to_bot, name_to_bot, folder_to_bot = load_registered_bots(
        args.bots_dir
    )
    meta_map = load_all_metadata(args.cli_dir, args.agy_sessions_dir)
    transcript_files = collect_transcripts(args.cli_dir, args.agy_sessions_dir)

    sessions: list[SessionRecord] = []
    for tf in transcript_files:
        cid = tf.parents[2].name
        rec = parse_transcript(
            tf,
            meta_map.get(cid),
            path_to_bot,
            name_to_bot,
            folder_to_bot,
            since_date,
            until_date,
        )
        if rec is not None:
            sessions.append(rec)

    if not args.exclude_workers:
        worker_candidates = [
            s
            for s in sessions
            if not s.is_bot and (s.worker_task_id or s.coordinator_session_id)
        ]
        if worker_candidates:
            task_id_to_bot: dict[str, BotInfo] = {}
            for tf in transcript_files:
                cid = tf.parents[2].name
                meta = meta_map.get(cid)
                ws0 = meta.workspace_uris[0] if (meta and meta.workspace_uris) else ""
                norm_ws0 = normalize_fs_path(ws0)
                if not norm_ws0 or norm_ws0 not in path_to_bot:
                    continue
                owner_bot = path_to_bot[norm_ws0]
                for tid in collect_spawned_task_ids(tf):
                    task_id_to_bot[tid] = owner_bot

            unresolved: list[SessionRecord] = []
            for s in worker_candidates:
                matched_bot = (
                    task_id_to_bot.get(s.worker_task_id.lower())
                    if s.worker_task_id
                    else None
                )
                if matched_bot is not None:
                    s.is_bot = True
                    s.owner_name = matched_bot.name
                    s.owner_folder = matched_bot.folder_name
                    s.session_kind = "派生Worker"
                elif s.coordinator_session_id:
                    unresolved.append(s)

            if unresolved and not args.no_orca_cli:
                chat_map = load_orca_bot_chat_map(registered_bots)
                for s in unresolved:
                    matched_bot = chat_map.get(s.coordinator_session_id.lower())
                    if matched_bot is not None:
                        s.is_bot = True
                        s.owner_name = matched_bot.name
                        s.owner_folder = matched_bot.folder_name
                        s.session_kind = "派生Worker"

    selected_bots = set(args.bots) if args.bots else None
    report = build_report_data(registered_bots, sessions, selected_bots)

    if since_date and until_date:
        range_str = f"{since_date.isoformat()} ~ {until_date.isoformat()}"
    elif since_date:
        range_str = f"{since_date.isoformat()} ~ 至今"
    elif until_date:
        range_str = f"最早 ~ {until_date.isoformat()}"
    else:
        range_str = "全部时间"

    exports: dict[str, str] = {}
    today_str = today.isoformat()

    if args.export_md is not None:
        md_path = resolve_export_path(
            args.export_md, f"{today_str}-bot-token-report.md"
        )
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_content = render_tables(
            report,
            registered_bots,
            since_date,
            until_date,
            selected_bots,
            args.include_non_bots,
            args.by_model,
            not args.no_sessions,
            markdown=True,
        )
        md_path.write_text(md_content + "\n", encoding="utf-8")
        exports["markdown"] = str(md_path)

    if args.export_csv is not None:
        csv_path = resolve_export_path(
            args.export_csv, f"{today_str}-bot-token-sessions.csv"
        )
        csv_rows = list(report["bot_sessions"])
        if args.include_non_bots:
            csv_rows.extend(report["non_bot_sessions"])
        write_csv_report(csv_path, csv_rows, range_str)
        exports["csv"] = str(csv_path)

    if args.json:
        payload = build_json_payload(
            report,
            registered_bots,
            since_date,
            until_date,
            selected_bots,
            args.include_non_bots,
            args.by_model,
            exports,
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            render_tables(
                report,
                registered_bots,
                since_date,
                until_date,
                selected_bots,
                args.include_non_bots,
                args.by_model,
                not args.no_sessions,
                markdown=False,
            )
        )
        if exports:
            print("")
            for kind, path in exports.items():
                print(f"已导出 ({kind}): {path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
