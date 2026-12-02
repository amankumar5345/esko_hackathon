"""Streamlit entry point: `streamlit run app/streamlit_app.py`."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Ensure project root is importable when running `streamlit run app/streamlit_app.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st


def _sync_streamlit_secrets() -> None:
    """Copy Streamlit Cloud secrets into os.environ *before* src.config is imported.

    Only key names are ever surfaced; values are never logged or rendered.
    """
    try:
        for key, value in st.secrets.items():
            if isinstance(value, str):
                if value.strip():
                    os.environ[key] = value.strip()
            elif hasattr(value, "items"):
                for nested_key, nested_value in value.items():
                    if isinstance(nested_value, str) and nested_value.strip():
                        os.environ[nested_key] = nested_value.strip()
    except Exception:  # no secrets.toml present -> rely on .env / environment
        pass


_sync_streamlit_secrets()

st.set_page_config(
    page_title="Revision Brief · Packaging Artwork",
    page_icon=":material/layers:",
    layout="wide",
    initial_sidebar_state="auto",
)

from app.ui import context as ctx  # noqa: E402
from app.ui import runner, shell  # noqa: E402
from app.ui.primitives import show_callout  # noqa: E402
from app.ui.theme import inject_theme  # noqa: E402


def main() -> None:
    theme = ctx.current_theme()
    inject_theme(theme)
    workspace_id = ctx.ensure_workspace()
    graph = ctx.load_graph()

    busy = runner.has_pending_action()
    thread_id = ctx.active_thread_id()
    sv = ctx.load_session(graph, thread_id) if thread_id else None
    if thread_id and sv is None:
        ctx.set_active_thread(None)
        st.toast("That session was not found in the checkpoint store.", icon=":material/error:")

    view = ctx.current_view()
    allowed, reason = shell.nav_allowed(view, sv)
    if not allowed:
        view = "overview"
        ctx.go("overview")

    shell.render_sidebar(view, sv, theme, busy)
    shell.render_topbar(view, sv, theme)

    if busy:
        runner.execute_pending_action(graph)
        return

    runner.show_result_toast()
    runner.render_error_banner(thread_id)

    if view == "overview":
        from app.components.dashboard import render_session_overview, render_welcome

        if sv is None:
            render_welcome(workspace_id)
        else:
            render_session_overview(graph, sv)
    elif view == "new":
        from app.components.intake import render_intake

        render_intake(workspace_id)
    elif view == "artwork" and sv is not None:
        from app.components.artwork_viewer import render_artwork_workspace

        render_artwork_workspace(sv, theme)
    elif view == "regulatory" and sv is not None:
        from app.components.regulatory_panel import render_regulatory

        render_regulatory(sv)
    elif view == "clarify" and sv is not None:
        from app.components.qa_panel import render_clarification

        render_clarification(sv)
    elif view == "review" and sv is not None:
        from app.components.review_table import render_review

        render_review(sv)
    elif view == "protected" and sv is not None:
        from app.components.locked_panel import render_protected

        render_protected(sv)
    elif view == "export" and sv is not None:
        from app.components.export_center import render_export_center

        render_export_center(sv)
    elif view == "history":
        from app.components.history import render_history

        render_history(graph, workspace_id, thread_id)
    elif view == "settings":
        from app.components.settings_panel import render_settings

        render_settings(graph, workspace_id, theme)
    else:
        show_callout("Open or start a session to use this page.", tone="info")


main()
