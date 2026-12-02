"""Lightweight session registry and processing-event log.

LangGraph checkpoints (storage/brief_state.sqlite) remain the source of truth for
workflow state. This registry only stores display metadata (title, artwork name,
mode), which workspace a session belongs to, and timestamped node events so the
UI can show real history and an activity timeline.

All SQL uses bound parameters. A "workspace" is an unguessable token kept in the
browser URL, so one browser's session list is not shown to another.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import src.config as config_module

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_sessions (
    thread_id     TEXT PRIMARY KEY,
    workspace_id  TEXT NOT NULL,
    title         TEXT NOT NULL,
    artwork_name  TEXT NOT NULL DEFAULT '',
    mode          TEXT NOT NULL DEFAULT 'live',
    preset_key    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    last_stage    TEXT NOT NULL DEFAULT 'initialized'
);
CREATE INDEX IF NOT EXISTS idx_sessions_ws ON brief_sessions(workspace_id, updated_at);
CREATE TABLE IF NOT EXISTS brief_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  TEXT NOT NULL,
    ts         TEXT NOT NULL,
    node       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    message    TEXT NOT NULL DEFAULT '',
    reference  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_events_thread ON brief_events(thread_id, id);
"""


@dataclass(frozen=True)
class SessionRecord:
    thread_id: str
    workspace_id: str
    title: str
    artwork_name: str
    mode: str
    preset_key: str
    created_at: str
    updated_at: str
    last_stage: str


@dataclass(frozen=True)
class EventRecord:
    thread_id: str
    ts: str
    node: str
    kind: str  # started | completed | interrupted | failed | resumed | info
    message: str
    reference: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_workspace_id() -> str:
    return secrets.token_urlsafe(12)


def new_thread_id() -> str:
    return f"ui_{secrets.token_hex(6)}"


def is_valid_token(value: str | None) -> bool:
    return bool(value) and bool(_TOKEN_RE.match(value or ""))


def _db_path() -> Path:
    settings = config_module.settings
    settings.ensure_directories()
    return settings.storage_dir / "sessions.sqlite"


@contextmanager
def _connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path or _db_path()), timeout=10)
    try:
        conn.executescript(_SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def register_session(
    thread_id: str,
    workspace_id: str,
    title: str,
    artwork_name: str,
    mode: str,
    preset_key: str = "",
    db_path: Path | None = None,
) -> None:
    now = utc_now()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO brief_sessions
                (thread_id, workspace_id, title, artwork_name, mode, preset_key, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(thread_id) DO NOTHING
            """,
            (thread_id, workspace_id, title[:120], artwork_name[:160], mode, preset_key, now, now),
        )


def adopt_session(thread_id: str, workspace_id: str, db_path: Path | None = None) -> None:
    """Make a session opened by ID visible in this workspace's history (creates a minimal row)."""
    now = utc_now()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO brief_sessions
                (thread_id, workspace_id, title, artwork_name, mode, preset_key, created_at, updated_at)
            VALUES (?, ?, ?, '', 'live', '', ?, ?)
            ON CONFLICT(thread_id) DO UPDATE SET workspace_id = excluded.workspace_id,
                                                  updated_at = excluded.updated_at
            """,
            (thread_id, workspace_id, f"Session {thread_id}", now, now),
        )


def touch_session(thread_id: str, stage: str, db_path: Path | None = None) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE brief_sessions SET updated_at = ?, last_stage = ? WHERE thread_id = ?",
            (utc_now(), stage, thread_id),
        )


def rename_session(thread_id: str, title: str, db_path: Path | None = None) -> None:
    clean = " ".join(title.split())[:120]
    if not clean:
        return
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE brief_sessions SET title = ?, updated_at = ? WHERE thread_id = ?",
            (clean, utc_now(), thread_id),
        )


def get_session(thread_id: str, db_path: Path | None = None) -> SessionRecord | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT thread_id, workspace_id, title, artwork_name, mode, preset_key,
                   created_at, updated_at, last_stage
            FROM brief_sessions WHERE thread_id = ?
            """,
            (thread_id,),
        ).fetchone()
    return SessionRecord(*row) if row else None


def list_sessions(workspace_id: str, limit: int = 50, db_path: Path | None = None) -> list[SessionRecord]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT thread_id, workspace_id, title, artwork_name, mode, preset_key,
                   created_at, updated_at, last_stage
            FROM brief_sessions WHERE workspace_id = ?
            ORDER BY updated_at DESC LIMIT ?
            """,
            (workspace_id, int(limit)),
        ).fetchall()
    return [SessionRecord(*r) for r in rows]


def delete_session(thread_id: str, db_path: Path | None = None) -> None:
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM brief_events WHERE thread_id = ?", (thread_id,))
        conn.execute("DELETE FROM brief_sessions WHERE thread_id = ?", (thread_id,))


def log_event(
    thread_id: str,
    node: str,
    kind: str,
    message: str = "",
    reference: str = "",
    db_path: Path | None = None,
) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO brief_events (thread_id, ts, node, kind, message, reference) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, utc_now(), node, kind, message[:500], reference[:32]),
        )


def list_events(thread_id: str, limit: int = 200, db_path: Path | None = None) -> list[EventRecord]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT thread_id, ts, node, kind, message, reference FROM brief_events
            WHERE thread_id = ? ORDER BY id ASC LIMIT ?
            """,
            (thread_id, int(limit)),
        ).fetchall()
    return [EventRecord(*r) for r in rows]


def latest_failure(thread_id: str, db_path: Path | None = None) -> EventRecord | None:
    """Most recent failure event if no later successful completion/resume happened."""
    events = list_events(thread_id, limit=500, db_path=db_path)
    for ev in reversed(events):
        if ev.kind == "failed":
            return ev
        if ev.kind in ("completed", "interrupted", "resumed"):
            return None
    return None
