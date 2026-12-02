"""Session history: workspace sessions, open-by-ID recovery, rename."""

from __future__ import annotations

import streamlit as st

from app.components.dashboard import render_recent_sessions
from app.ui import context as ctx
from app.ui.primitives import page_header, render, section, show_callout
from src import sessions
from src.graph.workflow import thread_config


def render_history(graph, workspace_id: str, active_tid: str | None) -> None:
    page_header(
        "Session history",
        "Revision sessions",
        "Every session is checkpointed to SQLite after each step, so you can close the browser and resume later.",
    )
    show_callout(
        "This list belongs to the workspace link in your address bar. Bookmark it to return to these sessions "
        "after closing the browser.",
        tone="info",
    )
    render('<div style="height:12px"></div>')

    left, right = st.columns([2, 1], gap="large")
    with left:
        section("Sessions in this workspace")
        render_recent_sessions(workspace_id, limit=50, key_prefix="hist")
    with right:
        section("Open by session ID", "Recover a session started elsewhere.")
        with st.form("open_by_id", clear_on_submit=True, border=False):
            tid = st.text_input("Session ID", placeholder="ui_1a2b3c4d5e6f").strip()
            submitted = st.form_submit_button("Open session", icon=":material/login:", width="stretch")
        if submitted:
            if not sessions.is_valid_token(tid):
                st.error("Enter a valid session ID (letters, digits, '_' or '-').")
            else:
                snap = graph.get_state(thread_config(tid))
                if snap and snap.values:
                    sessions.adopt_session(tid, workspace_id)
                    ctx.go("overview", thread_id=tid)
                    st.rerun()
                else:
                    st.error("No saved checkpoint exists for that session ID.")

        if active_tid:
            rec = sessions.get_session(active_tid)
            section("Rename current session")
            with st.form("rename", border=False):
                name = st.text_input("Session name", value=rec.title if rec else "", max_chars=120)
                if st.form_submit_button("Save name", width="stretch"):
                    if rec is None:
                        sessions.adopt_session(active_tid, workspace_id)
                    sessions.rename_session(active_tid, name)
                    st.toast("Session renamed", icon=":material/check_circle:")
                    st.rerun()
