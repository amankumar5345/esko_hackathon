"""Executes graph work requested by the UI and renders live progress from real node events.

Actions are queued in session state and executed on the *next* rerun. That rerun
renders the triggering controls in a disabled/processing state first, which
prevents duplicate submissions while the graph is running.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.ui import context as ctx
from app.ui.pipeline import pipeline_html, timeline_html
from app.ui.primitives import badge, esc, page_header, render, show_callout
from src import sessions
from src.errors import to_user_error
from src.graph.progress import NODE_LABELS
from src.graph.workflow import (
    pending_nodes,
    stream_brief_run,
    stream_resume_run,
    stream_retry_run,
)

_ACTION_KEY = "pending_action"
_RESULT_KEY = "last_action_result"

_START_NODES = ("ingest_artwork", "extract_email_intents")


def queue_action(kind: str, thread_id: str, **payload: Any) -> None:
    """kind: start | resume | retry. Executed on the next rerun."""
    st.session_state[_ACTION_KEY] = {"kind": kind, "thread_id": thread_id, **payload}


def has_pending_action() -> bool:
    return st.session_state.get(_ACTION_KEY) is not None


def pop_result() -> dict[str, Any] | None:
    return st.session_state.pop(_RESULT_KEY, None)


def _summarize(node: str, update: Any) -> str:
    if node == "__interrupt__":
        try:
            value = update[0].value  # tuple[Interrupt]
            stage = value.get("stage")
            if stage == "qa_resolution":
                return f"{len(value.get('questions', []))} question(s) need a brand-manager decision."
            if stage == "brief_review":
                return f"{len(value.get('rows', []))} brief row(s) ready for row-by-row review."
        except Exception:
            pass
        return "Paused for human input."
    if isinstance(update, dict):
        log = update.get("audit_log") or []
        if log:
            text = str(log[-1])
            return text.split("] ", 1)[-1] if text.startswith("[") else text
    return ""


def execute_pending_action(graph) -> None:
    """Run the queued action with a live pipeline view, then navigate to the next step."""
    action = st.session_state.pop(_ACTION_KEY, None)
    if not action:
        return
    tid = action["thread_id"]
    kind = action["kind"]

    titles = {
        "start": ("Running analysis", "Artwork ingestion and email extraction run in parallel, then the deterministic rule engine."),
        "resume": ("Continuing workflow", "Applying your decisions and resuming from the saved checkpoint."),
        "retry": ("Retrying from last checkpoint", "Only steps that did not complete are executed again."),
    }
    title, sub = titles.get(kind, titles["resume"])
    page_header("Processing", title, sub, right_html=badge(f"session {tid}", "neutral", mono=True))
    live = st.empty()
    log_box = st.empty()

    if kind == "start":
        running: tuple[str, ...] = _START_NODES
        stream = stream_brief_run(
            graph,
            tid,
            artwork_path=action["artwork_path"],
            email_text=action["email_text"],
            initial_overrides=action.get("overrides"),
            offline_mode=bool(action.get("offline_mode")),
        )
    elif kind == "retry":
        running = pending_nodes(graph, tid) or _START_NODES
        stream = stream_retry_run(graph, tid)
    else:
        running = pending_nodes(graph, tid)
        stream = stream_resume_run(graph, tid, action["payload"])

    for node in running:
        sessions.log_event(tid, node, "resumed" if kind == "retry" else "started", "")

    def refresh(running_nodes: tuple[str, ...]) -> None:
        view = ctx.load_session(graph, tid, running_nodes=running_nodes)
        if view is not None:
            live.html(f'<div class="ui-card" style="padding:14px" aria-live="polite">{pipeline_html(view.stages)}</div>')
        events = sessions.list_events(tid)[-8:]
        log_box.html(
            '<div class="ui-card" style="margin-top:12px"><p class="ui-eyebrow">Live activity</p>'
            f"{timeline_html(events)}</div>"
        )

    refresh(running)
    finished = False
    try:
        for node, update in stream:
            if node == "__interrupt__":
                sessions.log_event(tid, node, "interrupted", _summarize(node, update))
            else:
                sessions.log_event(tid, node, "completed", _summarize(node, update))
            nxt = tuple(n for n in pending_nodes(graph, tid))
            view = ctx.load_session(graph, tid)
            still_running = () if (view and view.interrupt_stage) else nxt
            for n in still_running:
                if n not in running:
                    sessions.log_event(tid, n, "started", "")
            running = still_running
            refresh(running)
        finished = True
    except Exception as exc:  # noqa: BLE001 - converted to a safe message + logged with traceback
        failed_node = running[0] if running else "workflow"
        err = to_user_error(exc, context=f"{kind}:{failed_node}")
        sessions.log_event(tid, failed_node, "failed", f"{err.title}. {err.message}", err.reference)
        sessions.touch_session(tid, "failed")
        finished = True
        st.session_state[_RESULT_KEY] = {
            "ok": False,
            "title": err.title,
            "message": err.message,
            "reference": err.reference,
            "retryable": err.retryable,
            "node": NODE_LABELS.get(failed_node, failed_node),
        }
        ctx.go("overview")
        st.rerun()
    finally:
        if not finished:
            # Script was stopped (e.g. navigation click) before the stream completed.
            sessions.log_event(
                tid, "workflow", "interrupted", "Run stopped before completion. Resume from the last checkpoint."
            )

    view = ctx.load_session(graph, tid)
    stage = view.status_key if view else "processing"
    sessions.touch_session(tid, stage)
    target = {"qa": "clarify", "review": "review", "finalized": "export"}.get(stage, "overview")
    messages = {
        "qa": "Analysis complete — clarification needed",
        "review": "Brief drafted — ready for review",
        "finalized": "Brief finalized and exported",
    }
    st.session_state[_RESULT_KEY] = {"ok": True, "title": messages.get(stage, "Step complete")}
    ctx.go(target)
    st.rerun()


def show_result_toast() -> None:
    """Show the outcome of the last action as a toast (success) or a persistent error callout."""
    result = pop_result()
    if not result:
        return
    if result.get("ok"):
        st.toast(result["title"], icon=":material/check_circle:")
        return
    st.session_state["last_error"] = result


def render_error_banner(thread_id: str | None) -> None:
    err = st.session_state.get("last_error")
    if not err:
        return
    show_callout(
        f"<b>{esc(err['title'])}</b> during <b>{esc(err['node'])}</b>. {esc(err['message'])} "
        f'<span class="ui-mono">Reference: {esc(err["reference"])}</span>',
        tone="error",
    )
    cols = st.columns([1, 1, 4])
    if err.get("retryable") and thread_id and cols[0].button("Retry step", icon=":material/refresh:", key="err_retry"):
        st.session_state.pop("last_error", None)
        queue_action("retry", thread_id)
        st.rerun()
    if cols[1].button("Dismiss", key="err_dismiss", type="tertiary"):
        st.session_state.pop("last_error", None)
        st.rerun()
    render('<div style="height:8px"></div>')
