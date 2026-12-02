"""Per-rerun application context: graph handle, URL-backed navigation and session state.

URL query parameters make the workspace, active session, current view and theme
survive a browser refresh:  ?ws=<workspace>&s=<thread_id>&view=<view>&theme=<dark|light>
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import streamlit as st

from src import sessions
from src.graph.progress import derive_stages, session_status
from src.graph.workflow import extract_interrupt_payload, get_brief_graph, pending_nodes, thread_config

VIEWS: dict[str, str] = {
    "overview": "Overview",
    "new": "New revision",
    "artwork": "Artwork analysis",
    "regulatory": "Regulatory findings",
    "clarify": "Conflict resolution",
    "review": "Brief review",
    "protected": "Protected elements",
    "export": "Export center",
    "history": "Session history",
    "settings": "Settings",
}


@st.cache_resource(show_spinner=False)
def load_graph():
    """One SqliteSaver-backed compiled graph per server process (thread-safe saver)."""
    return get_brief_graph()


@dataclass
class SessionView:
    thread_id: str
    values: dict[str, Any]
    interrupt: dict[str, Any] | None
    interrupt_stage: str | None
    next_nodes: tuple[str, ...]
    checkpoint_at: str | None
    record: sessions.SessionRecord | None
    failure: sessions.EventRecord | None
    status_key: str
    status_label: str
    stages: list = field(default_factory=list)

    @property
    def title(self) -> str:
        if self.record and self.record.title:
            return self.record.title
        inv = self.values.get("inventory")
        name = getattr(inv, "product_name", None) or (inv or {}).get("product_name") if inv else None
        return name or f"Session {self.thread_id}"

    @property
    def offline(self) -> bool:
        return bool(self.values.get("offline_mode")) or bool(self.record and self.record.mode == "offline")

    @property
    def has_inventory(self) -> bool:
        return self.values.get("inventory") is not None

    @property
    def has_brief(self) -> bool:
        return bool(self.values.get("draft_rows")) or self.interrupt_stage == "brief_review" or self.finalized

    @property
    def finalized(self) -> bool:
        return bool(self.values.get("finalized")) and self.values.get("export_bundle") is not None

    @property
    def has_questions(self) -> bool:
        return bool(self.values.get("open_questions"))


def query_get(name: str) -> str | None:
    value = st.query_params.get(name)
    return value if isinstance(value, str) and value else None


def ensure_workspace() -> str:
    ws = query_get("ws")
    if not sessions.is_valid_token(ws):
        ws = st.session_state.get("workspace_id") or sessions.new_workspace_id()
        st.query_params["ws"] = ws
    st.session_state["workspace_id"] = ws
    return ws  # type: ignore[return-value]


def current_theme() -> str:
    theme = query_get("theme") or st.session_state.get("theme") or "dark"
    theme = theme if theme in ("dark", "light") else "dark"
    st.session_state["theme"] = theme
    return theme


def set_theme(theme: str) -> None:
    st.session_state["theme"] = theme
    st.query_params["theme"] = theme


def current_view() -> str:
    view = st.session_state.get("view") or query_get("view") or "overview"
    return view if view in VIEWS else "overview"


def go(view: str, thread_id: str | None = ...) -> None:  # type: ignore[assignment]
    """Navigate (state + URL). Pass thread_id=None to clear the active session."""
    st.session_state["view"] = view
    st.query_params["view"] = view
    if thread_id is not ...:
        set_active_thread(thread_id)


def active_thread_id() -> str | None:
    tid = st.session_state.get("active_thread_id", ...)
    if tid is ...:
        tid = query_get("s")
        if tid and not sessions.is_valid_token(tid):
            tid = None
        st.session_state["active_thread_id"] = tid
    return tid


def set_active_thread(thread_id: str | None) -> None:
    st.session_state["active_thread_id"] = thread_id
    st.session_state.pop("selected_element", None)
    if thread_id:
        st.query_params["s"] = thread_id
    elif "s" in st.query_params:
        del st.query_params["s"]


def _fmt_time(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S UTC")
    except ValueError:
        return value


def load_session(graph, thread_id: str, running_nodes: tuple[str, ...] = ()) -> SessionView | None:
    """Load the persisted checkpoint for `thread_id`. Returns None when nothing is saved."""
    snapshot = graph.get_state(thread_config(thread_id))
    values = dict(snapshot.values) if snapshot and snapshot.values else {}
    record = sessions.get_session(thread_id)
    if not values and record is None:
        return None
    payload = extract_interrupt_payload(graph, thread_id) if values else None
    stage = str(payload.get("stage")) if payload else None
    nxt = tuple(getattr(snapshot, "next", ()) or ())
    failure = sessions.latest_failure(thread_id)
    failed_node = failure.node if failure else None
    status_key, status_label = session_status(values, stage, nxt, failed=bool(failure))
    if not values and record is not None:
        status_key, status_label = ("failed", "Needs retry") if failure else ("empty", "Not started")
    stages = derive_stages(values, stage, nxt, failed_node, running_nodes)
    return SessionView(
        thread_id=thread_id,
        values=values,
        interrupt=payload,
        interrupt_stage=stage,
        next_nodes=nxt,
        checkpoint_at=_fmt_time(getattr(snapshot, "created_at", None)),
        record=record,
        failure=failure,
        status_key=status_key,
        status_label=status_label,
        stages=stages,
    )


STATUS_TONES: dict[str, str] = {
    "finalized": "success",
    "qa": "warning",
    "review": "violet",
    "failed": "error",
    "interrupted": "warning",
    "processing": "accent",
    "empty": "neutral",
}
