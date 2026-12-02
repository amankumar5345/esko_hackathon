"""Welcome dashboard (no active session) and session overview (active session)."""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from app.ui import context as ctx
from app.ui import runner
from app.ui.context import SessionView
from app.ui.insights import session_stats
from app.ui.pipeline import pipeline_html, timeline_html
from app.ui.primitives import badge, empty_state, esc, page_header, pretty, render, section, show_callout, stat_grid
from src import sessions
from src.config import settings
from src.demo import build_offline_demo_overrides, load_email_presets
from src.graph.progress import derive_stages

_STAGE_STATUS_LABELS = {
    "empty": "Not started",
    "qa": "Awaiting clarification",
    "review": "Awaiting review",
    "finalized": "Finalized",
    "failed": "Needs retry",
    "interrupted": "Interrupted",
    "processing": "Processing",
    "initialized": "Started",
}


def start_offline_demo(workspace_id: str, preset_key: str = "default") -> None:
    """Queue a zero-API offline demo run for the selected email preset."""
    presets = {p["key"]: p for p in load_email_presets().values()}
    preset = presets.get(preset_key, presets["default"])
    tid = sessions.new_thread_id()
    artwork_path, overrides = build_offline_demo_overrides(tid, preset_key=preset["key"])
    title = {
        "default": "Berry Crunch 480 g → 600 g (demo)",
        "stress_01": "Berry Crunch · conflicting premises (demo)",
        "stress_02": "Berry Crunch · omitted GS1 barcode (demo)",
    }.get(preset["key"], "Berry Crunch demo")
    sessions.register_session(tid, workspace_id, title, "demo_berry_crunch_480g.png", "offline", preset["key"])
    ctx.set_active_thread(tid)
    runner.queue_action(
        "start",
        tid,
        artwork_path=artwork_path,
        email_text=preset["text"],
        overrides=overrides,
        offline_mode=True,
    )


def _fmt(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).strftime("%d %b %Y · %H:%M UTC")
    except ValueError:
        return ts


def render_recent_sessions(workspace_id: str, limit: int = 6, key_prefix: str = "recent") -> None:
    recs = sessions.list_sessions(workspace_id, limit=limit)
    if not recs:
        empty_state(
            "No sessions in this workspace yet",
            "Start a new revision or run the offline demo. Sessions are checkpointed and appear here for resuming.",
            "clock",
        )
        return
    for rec in recs:
        tone = ctx.STATUS_TONES.get(rec.last_stage, "neutral")
        with st.container(border=False, key=f"{key_prefix}_{rec.thread_id}"):
            c1, c2 = st.columns([5, 1.4], vertical_alignment="center")
            with c1:
                mode = badge("Offline", "info") if rec.mode == "offline" else badge("Live", "accent")
                render(
                    f'<div class="ui-card hover tight"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">'
                    f'<b style="color:var(--text);font-size:.88rem">{esc(rec.title)}</b>'
                    f'{badge(_STAGE_STATUS_LABELS.get(rec.last_stage, pretty(rec.last_stage)), tone, dot=True)}{mode}</div>'
                    f'<div class="ui-muted" style="font-size:.76rem;margin-top:4px">{esc(rec.artwork_name or "—")} · '
                    f'updated {esc(_fmt(rec.updated_at))} · <span class="ui-mono">{esc(rec.thread_id)}</span></div></div>'
                )
            with c2:
                label = "Open" if rec.last_stage in ("finalized",) else "Resume"
                if st.button(label, key=f"{key_prefix}_open_{rec.thread_id}", width="stretch", icon=":material/arrow_forward:"):
                    ctx.go("overview", thread_id=rec.thread_id)
                    st.rerun()


def render_welcome(workspace_id: str) -> None:
    render(
        '<div class="ui-hero"><p class="ui-eyebrow">Packaging artwork revision assistant</p>'
        "<h1>From artwork changes to agency-ready briefs.</h1>"
        "<p>Upload the current pack artwork and the product team's change email. The assistant extracts every element, "
        "maps each request to the artwork, runs deterministic regulatory ripple rules, asks you only what it cannot know, "
        "and produces a six-column revision brief with a Do-Not-Change manifest after your row-by-row approval.</p>"
        '<div class="meta">'
        + badge("LangGraph · 2 human checkpoints", "accent")
        + badge("8 deterministic CPG rules", "neutral")
        + badge("PDF · CSV · Markdown", "neutral")
        + "</div></div>"
    )
    render('<div style="height:12px"></div>')
    c1, c2, c3 = st.columns([1.2, 1.2, 2.2])
    if c1.button("Start new revision", type="primary", icon=":material/add:", key="cta_start", width="stretch"):
        ctx.go("new", thread_id=None)
        st.rerun()
    if c2.button("Run sample demo", icon=":material/play_arrow:", key="cta_demo", width="stretch", help="Berry Crunch 480 g → 600 g. Runs fully offline with zero AI calls."):
        start_offline_demo(workspace_id, "default")
        st.rerun()
    with c3:
        if settings.has_api_key():
            render(f'<div style="padding-top:8px">{badge(f"{settings.provider_label} key configured", "success", dot=True)}</div>')
        else:
            render(f'<div style="padding-top:8px">{badge("No AI key — live upload disabled, offline demo available", "warning", dot=True)}</div>')

    render('<div style="height:18px"></div>')
    section("How the workflow runs", "Six stages; the first two run in parallel. Two human checkpoints gate the output.")
    preview = derive_stages({})
    render(f'<div class="ui-card" style="padding:14px">{pipeline_html(preview)}</div>')

    render('<div style="height:18px"></div>')
    section("Recent sessions", "Resume an incomplete workflow from its last checkpoint.")
    render_recent_sessions(workspace_id)


def _next_step(sv: SessionView) -> tuple[str, str, str] | None:
    if sv.interrupt_stage == "qa_resolution":
        n = len((sv.interrupt or {}).get("questions", []))
        return ("clarify", f"{n} question(s) need your decision", "Open conflict resolution")
    if sv.interrupt_stage == "brief_review":
        n = (sv.interrupt or {}).get("pending_count", 0)
        return ("review", f"Brief drafted · {n} row(s) pending review", "Open brief review")
    if sv.finalized:
        return ("export", "Brief finalized · deliverables ready", "Open export center")
    return None


def render_session_overview(graph, sv: SessionView) -> None:
    mode = badge("Offline demo · no AI calls", "info") if sv.offline else badge("Live AI analysis", "accent")
    page_header("Session overview", sv.title, None, right_html=mode)

    if sv.status_key in ("interrupted", "failed") and not st.session_state.get("last_error"):
        fail = sv.failure
        msg = (
            f"<b>{esc(fail.message)}</b> <span class='ui-mono'>ref {esc(fail.reference)}</span>"
            if fail
            else "<b>This run stopped before completing.</b> Completed steps are checkpointed; only the remaining steps will run."
        )
        show_callout(msg, tone="warning" if sv.status_key == "interrupted" else "error")
        if st.button("Resume from last checkpoint", icon=":material/refresh:", type="primary", key="ov_retry"):
            runner.queue_action("retry", sv.thread_id)
            st.rerun()

    nxt = _next_step(sv)
    if nxt:
        view_key, text, cta = nxt
        c1, c2 = st.columns([4, 1.4], vertical_alignment="center")
        with c1:
            tone = "success" if view_key == "export" else "warning"
            show_callout(f"<b>Next step:</b> {esc(text)}", tone=tone, ico="sparkle")
        with c2:
            if st.button(cta, type="primary", key=f"ov_next_{view_key}", width="stretch", icon=":material/arrow_forward:"):
                ctx.go(view_key)
                st.rerun()

    render('<div style="height:6px"></div>')
    render(f'<div class="ui-card" style="padding:14px">{pipeline_html(sv.stages)}</div>')
    render('<div style="height:14px"></div>')
    stat_grid(session_stats(sv.values, sv.interrupt))

    left, right = st.columns([1.35, 1], gap="large")
    with left:
        section("Requested changes", "Atomic intents with verbatim email provenance.")
        intents = sv.values.get("email_intents") or []
        if not intents:
            empty_state("No intents yet", "Email extraction has not completed for this session.", "inbox")
        for raw in intents:
            i = raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
            status_tone = {"confirmed": "success", "partial_spec": "warning", "deferred_placeholder": "info"}.get(i.get("status"), "neutral")
            render(
                f'<div class="ui-card tight" style="margin-bottom:8px"><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">'
                f'{badge(pretty(i.get("change_type")), "accent")}{badge(pretty(i.get("status")), status_tone)}'
                f'<span class="ui-mono" style="margin-left:auto">Line {esc(i.get("email_line_number") or "?")}</span></div>'
                f'<div style="color:var(--text);font-size:.88rem;margin:6px 0">{esc(i.get("summary"))}</div>'
                f'<div class="ui-quote">{esc(i.get("email_quote"))}</div></div>'
            )
    with right:
        section("Activity timeline", "Recorded processing events for this session.")
        events = sessions.list_events(sv.thread_id)
        render(f'<div class="ui-card">{timeline_html(events, sv.values.get("audit_log") or [])}</div>')
        with st.expander("Graph audit log"):
            for entry in sv.values.get("audit_log") or []:
                st.text(entry)

    render('<div style="height:10px"></div>')
    if st.button("Close session", icon=":material/close:", key="ov_close", type="tertiary"):
        ctx.go("overview", thread_id=None)
        st.rerun()
