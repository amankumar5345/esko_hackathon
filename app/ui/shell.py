"""Application shell: sidebar navigation (with workflow gating) and the top bar."""

from __future__ import annotations

from typing import Callable

import streamlit as st

from app.ui import context as ctx
from app.ui.context import SessionView
from app.ui.primitives import badge, esc, icon, render
from src.config import settings

NavGate = Callable[[SessionView | None], tuple[bool, str]]


def _needs_session(v: SessionView | None) -> tuple[bool, str]:
    return (v is not None, "Start or open a session first")


def _needs_inventory(v: SessionView | None) -> tuple[bool, str]:
    if v is None:
        return False, "Start or open a session first"
    return (v.has_inventory, "Available after artwork ingestion")


def _needs_questions(v: SessionView | None) -> tuple[bool, str]:
    if v is None:
        return False, "Start or open a session first"
    if v.has_questions:
        return True, ""
    if v.has_brief:
        return False, "Skipped — the analysis raised no questions"
    return False, "Available after regulatory ripple analysis"


def _needs_brief(v: SessionView | None) -> tuple[bool, str]:
    if v is None:
        return False, "Start or open a session first"
    if v.has_brief:
        return True, ""
    if v.interrupt_stage == "qa_resolution":
        return False, "Resolve the clarification questions first"
    return False, "Available after the brief is drafted"


def _needs_final(v: SessionView | None) -> tuple[bool, str]:
    if v is None:
        return False, "Start or open a session first"
    if v.finalized:
        return True, ""
    return False, "Locked until every row is reviewed and the brief is finalized"


NAV: list[tuple[str, str, str, NavGate | None]] = [
    ("overview", "Overview", ":material/space_dashboard:", None),
    ("artwork", "Artwork analysis", ":material/image_search:", _needs_inventory),
    ("regulatory", "Regulatory findings", ":material/policy:", _needs_inventory),
    ("clarify", "Conflict resolution", ":material/rule:", _needs_questions),
    ("review", "Brief review", ":material/fact_check:", _needs_brief),
    ("protected", "Protected elements", ":material/lock:", _needs_brief),
    ("export", "Export center", ":material/download:", _needs_final),
]
NAV_GENERAL: list[tuple[str, str, str]] = [
    ("history", "Session history", ":material/history:"),
    ("settings", "Settings", ":material/tune:"),
]


def nav_allowed(view_key: str, sv: SessionView | None) -> tuple[bool, str]:
    for key, _, _, gate in NAV:
        if key == view_key:
            return (True, "") if gate is None else gate(sv)
    return True, ""


def _count_label(view_key: str, sv: SessionView | None) -> str:
    if sv is None:
        return ""
    if view_key == "clarify" and sv.interrupt_stage == "qa_resolution":
        return f" · {len((sv.interrupt or {}).get('questions', []))}"
    if view_key == "review" and sv.interrupt_stage == "brief_review":
        return f" · {(sv.interrupt or {}).get('pending_count', 0)} pending"
    return ""


def render_sidebar(current: str, sv: SessionView | None, theme: str, busy: bool) -> None:
    with st.sidebar:
        render(
            '<div class="ui-brand"><div class="mark">'
            + icon("layers", 16, 2.2)
            + '</div><div><div class="name">Revision Brief</div>'
            '<div class="tag">Packaging artwork intelligence</div></div></div>'
        )
        if st.button(
            "New revision", icon=":material/add:", type="primary", width="stretch", key="cta_new", disabled=busy
        ):
            ctx.go("new", thread_id=None)
            st.rerun()

        if sv is not None:
            tone = ctx.STATUS_TONES.get(sv.status_key, "neutral")
            mode = badge("Offline demo", "info") if sv.offline else badge("Live AI", "accent")
            render(
                f'<div class="ui-session" aria-label="Current session"><div class="ui-eyebrow" style="margin:0 0 4px">Current session</div>'
                f'<div class="t" title="{esc(sv.title)}">{esc(sv.title)}</div>'
                f'<div class="s">{badge(sv.status_label, tone, dot=True)}{mode}</div>'
                f'<div class="ui-mono" style="margin-top:6px;font-size:.7rem">{esc(sv.thread_id)}</div></div>'
            )

        render('<div class="ui-navlabel">Workspace</div>')
        for key, label, ico, gate in NAV:
            ok, why = (True, "") if gate is None else gate(sv)
            on = key == current
            k = f"nav_{key}" + ("__on" if on else "")
            if st.button(
                label + _count_label(key, sv),
                icon=ico if ok else ":material/lock:",
                key=k,
                width="stretch",
                disabled=(not ok) or busy,
                help=None if ok else why,
            ):
                ctx.go(key)
                st.rerun()

        render('<div class="ui-navlabel">General</div>')
        for key, label, ico in NAV_GENERAL:
            on = key == current
            if st.button(label, icon=ico, key=f"nav_{key}" + ("__on" if on else ""), width="stretch", disabled=busy):
                ctx.go(key)
                st.rerun()

        render('<div class="ui-navlabel">Appearance</div>')
        choice = st.segmented_control(
            "Theme",
            options=["dark", "light"],
            format_func=lambda v: "Dark" if v == "dark" else "Light",
            default=theme,
            key=f"theme_seg_{theme}",
            label_visibility="collapsed",
            width="stretch",
        )
        if choice and choice != theme:
            ctx.set_theme(choice)
            st.rerun()

        key_ok = settings.has_api_key()
        verified = st.session_state.get("provider_verified")
        if verified is True:
            prov = badge(f"{settings.provider_label} · verified", "success", dot=True)
        elif verified is False:
            prov = badge(f"{settings.provider_label} · check failed", "error", dot=True)
        elif key_ok:
            prov = badge(f"{settings.provider_label} · key set, not verified", "neutral", dot=True)
        else:
            prov = badge("No AI key · offline demo only", "warning", dot=True)
        render(
            f'<div class="ui-sidefoot"><div class="row">{prov}</div>'
            f'<div class="row" style="margin-top:6px">Checkpoints: <span class="ui-mono">{esc(settings.sqlite_db_path.name)}</span></div></div>'
        )


_HELP: dict[str, str] = {
    "overview": "Overview shows the six-stage workflow for the active session, real processing events, and session statistics.",
    "new": "Upload the current artwork (PDF, PNG or JPG) and paste the change-request email. The offline demo needs no API key.",
    "artwork": "Click a highlighted box to inspect an element. Ctrl/Cmd + scroll or the toolbar zooms; drag to pan; 0 fits the page.",
    "regulatory": "Findings come from deterministic rules CPG_01–CPG_08 and email/artwork alignment checks. They flag review needs; they are not legal approval.",
    "clarify": "Interrupt 1. Every blocking question needs an explicit answer before analysis continues.",
    "review": "Interrupt 2. Accept, edit or reject every row. Rejected rows move to the Do Not Change manifest. Finalize unlocks when nothing is pending.",
    "protected": "Elements the agency must not change: untouched elements plus explicitly rejected changes.",
    "export": "Download the finalized PDF, CSV and Markdown brief. Files are generated from the approved checkpoint.",
    "history": "Sessions created in this workspace. The workspace link in your address bar restores this list after a refresh.",
    "settings": "Theme, AI provider status and session data management.",
}


def render_topbar(current: str, sv: SessionView | None, theme: str) -> None:
    with st.container(key="topbar"):
        left, right = st.columns([2.6, 2.4], vertical_alignment="center")
        crumbs = ['<span>Workspace</span>']
        if sv is not None and current not in ("new", "history", "settings"):
            crumbs.append('<span class="sep">/</span>')
            crumbs.append(f'<span class="sess" title="{esc(sv.title)}">{esc(sv.title)}</span>')
        crumbs.append('<span class="sep">/</span>')
        crumbs.append(f'<span class="cur" aria-current="page">{esc(ctx.VIEWS.get(current, current))}</span>')
        with left:
            render(f'<nav class="ui-crumbs" aria-label="Breadcrumb">{"".join(crumbs)}</nav>')
        with right:
            chips = []
            show_session = sv is not None and current not in ("new", "history", "settings")
            if show_session and sv.checkpoint_at:
                chips.append(badge(f"Checkpoint {sv.checkpoint_at}", "success", dot=True, title="Last state persisted to SQLite"))
            elif show_session:
                chips.append(badge("No checkpoint yet", "neutral", dot=True))
            c1, c2, c3 = st.columns([3, 1.3, 1.3], vertical_alignment="center", gap="small")
            with c1:
                render(f'<div class="ui-chips">{"".join(chips)}</div>')
            with c2:
                with st.popover("Help", icon=":material/help:", help="Help for this page", width="stretch"):
                    st.markdown(f"**{ctx.VIEWS.get(current, 'Help')}**")
                    st.caption(_HELP.get(current, ""))
            with c3:
                target = "light" if theme == "dark" else "dark"
                if st.button(
                    target.title(),
                    icon=":material/light_mode:" if theme == "dark" else ":material/dark_mode:",
                    key="theme_toggle",
                    help=f"Switch to {target} theme",
                    width="stretch",
                ):
                    ctx.set_theme(target)
                    st.rerun()
