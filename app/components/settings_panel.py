"""Settings: appearance, AI provider status (with an explicit, real connectivity check) and data."""

from __future__ import annotations

import streamlit as st

from app.ui import context as ctx
from app.ui.primitives import badge, esc, kv, page_header, render, section, show_callout
from src import sessions
from src.config import settings
from src.errors import to_user_error


def _verify_provider() -> None:
    """Make one minimal real request so the status chip reflects actual connectivity."""
    try:
        from src.ingestion.artwork_parser import build_chat_model

        llm = build_chat_model(settings.fast_model)
        llm.invoke("Reply with the single word: ok")
        st.session_state["provider_verified"] = True
        st.toast("AI provider reachable", icon=":material/check_circle:")
    except Exception as exc:  # noqa: BLE001
        err = to_user_error(exc, "settings:verify_provider")
        st.session_state["provider_verified"] = False
        st.session_state["provider_error"] = f"{err.title}. {err.message} (ref {err.reference})"


@st.dialog("Delete this session?")
def _confirm_delete(graph, thread_id: str) -> None:
    render(
        f'<p class="ui-sub" style="margin:0">This permanently removes all checkpoints and history for '
        f'<span class="ui-mono">{esc(thread_id)}</span>. Exported files already downloaded are not affected. This cannot be undone.</p>'
    )
    c1, c2 = st.columns(2)
    if c1.button("Cancel", width="stretch", key="del_cancel"):
        st.rerun()
    if c2.button("Delete permanently", type="primary", width="stretch", key="del_confirm"):
        graph.checkpointer.delete_thread(thread_id)
        sessions.delete_session(thread_id)
        ctx.go("overview", thread_id=None)
        st.toast("Session deleted", icon=":material/delete:")
        st.rerun()


def render_settings(graph, workspace_id: str, theme: str) -> None:
    page_header("Settings", "Workspace settings", "Appearance, AI provider and session data.")

    left, right = st.columns(2, gap="large")
    with left:
        section("Appearance")
        choice = st.radio(
            "Theme", ["dark", "light"], index=0 if theme == "dark" else 1, format_func=str.title, horizontal=True, key=f"set_theme_{theme}"
        )
        if choice != theme:
            ctx.set_theme(choice)
            st.rerun()
        st.caption("Saved in the page URL so it survives refreshes. Animations follow your OS reduced-motion setting.")

        section("Workspace link")
        st.code(f"?ws={workspace_id}", language=None)
        st.caption("Anyone with this link can see this workspace's session list. Do not share it publicly.")

    with right:
        section("AI provider")
        key_state = badge("Configured", "success", dot=True) if settings.has_api_key() else badge("Missing", "warning", dot=True)
        verified = st.session_state.get("provider_verified")
        conn = (
            badge("Reachable (verified this session)", "success", dot=True)
            if verified is True
            else badge("Check failed", "error", dot=True)
            if verified is False
            else badge("Not verified", "neutral", dot=True)
        )
        render(
            '<div class="ui-card">'
            + kv(
                [
                    ("Provider", settings.provider_label),
                    ("Vision model", settings.vision_model),
                    ("Fast model", settings.fast_model),
                    ("Timeout", f"{settings.llm_timeout_s:g} s · {settings.llm_max_retries} retries"),
                    ("Upload limit", f"{settings.max_upload_mb:g} MB · {settings.max_pdf_pages} PDF pages"),
                ],
                mono_keys=("Vision model", "Fast model"),
            )
            + f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">{badge("API key", "neutral")}{key_state}{conn}</div></div>'
        )
        render('<div style="height:8px"></div>')
        if st.button(
            "Test connection",
            icon=":material/network_check:",
            key="verify_provider",
            disabled=not settings.has_api_key(),
            help="Sends one tiny prompt to the configured model. Requires an API key.",
        ):
            with st.spinner("Contacting provider…"):
                _verify_provider()
            st.rerun()
        perr = st.session_state.pop("provider_error", None)
        if perr:
            show_callout(esc(perr), tone="error")
        st.caption("Keys are read from environment variables / Streamlit secrets and are never shown in the interface.")

        tid = ctx.active_thread_id()
        if tid:
            section("Current session data")
            st.caption(f"Session `{tid}`")
            if st.button("Delete session…", icon=":material/delete:", key="del_session"):
                _confirm_delete(graph, tid)
