"""Do Not Change manifest: untouched elements vs explicitly rejected / excluded changes."""

from __future__ import annotations

import streamlit as st

from app.components.artwork_viewer import show_crop
from app.ui.context import SessionView
from app.ui.insights import elements, is_explicit_lock, locks
from app.ui.primitives import badge, empty_state, esc, icon, page_header, pretty, render, section, stat_grid


def render_protected(sv: SessionView) -> None:
    items = locks(sv.values, sv.interrupt)
    el_by_id = {e["element_id"]: e for e in elements(sv.values)}
    page_header(
        "Do Not Change manifest",
        "Protected elements",
        "Computed as artwork inventory minus active edits, plus every change you explicitly rejected or excluded.",
    )
    if not items:
        empty_state("Manifest not computed yet", "The manifest is created when the brief is synthesized.", "lock")
        return

    explicit = [d for d in items if is_explicit_lock(d.get("lock_reason"))]
    untouched = [d for d in items if not is_explicit_lock(d.get("lock_reason"))]
    stat_grid(
        [
            ("Protected items", len(items), "Agency must not change", None),
            ("Explicit exclusions", len(explicit), "Rejected or kept unchanged by you", "warning" if explicit else None),
            ("Untouched elements", len(untouched), "Not affected by the request", None),
        ]
    )

    f1, f2, f3 = st.columns([2, 1.3, 1.4])
    query = f1.text_input("Search manifest", placeholder="Element, value, reason…", key="dnc_search").strip().lower()
    panels = sorted({str(el_by_id.get(_base_id(d), {}).get("panel") or d.get("panel", "unknown")) for d in items})
    panel = f2.selectbox("Panel", ["All panels"] + panels, format_func=lambda p: p if p == "All panels" else pretty(p), key="dnc_panel")
    kind = f3.segmented_control(
        "Type", ["all", "explicit", "untouched"], format_func=lambda k: {"all": "All", "explicit": "Exclusions", "untouched": "Untouched"}[k], default="all", key="dnc_kind"
    ) or "all"

    def ok(d: dict) -> bool:
        el = el_by_id.get(_base_id(d), {})
        if panel != "All panels" and str(el.get("panel") or d.get("panel")) != panel:
            return False
        exp = is_explicit_lock(d.get("lock_reason"))
        if kind == "explicit" and not exp:
            return False
        if kind == "untouched" and exp:
            return False
        if query:
            hay = " ".join(str(d.get(k, "")) for k in ("element_id", "panel", "category", "current_value", "description", "lock_reason")).lower()
            return query in hay
        return True

    shown_explicit = [d for d in explicit if ok(d)]
    shown_untouched = [d for d in untouched if ok(d)]
    if not shown_explicit and not shown_untouched:
        empty_state("Nothing matches", "Adjust the search or filters.", "inbox")
        return

    if shown_explicit:
        section("Explicit exclusions", "Changes you rejected during review or chose to keep unchanged in Q&A.")
        for d in shown_explicit:
            _item(d, el_by_id, explicit=True)
    if shown_untouched:
        section("Untouched elements", "Everything on the pack not affected by the requested changes.")
        cols = st.columns(2, gap="medium")
        for i, d in enumerate(shown_untouched):
            with cols[i % 2]:
                _item(d, el_by_id, explicit=False)


def _base_id(d: dict) -> str:
    return str(d.get("element_id", "")).split("::", 1)[0]


def _item(d: dict, el_by_id: dict, explicit: bool) -> None:
    el = el_by_id.get(_base_id(d), {})
    change_only = "::" in str(d.get("element_id", ""))
    tone = "warning" if explicit else "neutral"
    reason = str(d.get("lock_reason") or "").lower()
    if change_only:
        label = "Rejected change only"
    elif "rejected" in reason:
        label = "Rejected in review"
    elif explicit:
        label = "Kept unchanged in Q&A"
    else:
        label = "Unchanged"
    with st.container(border=True):
        c1, c2 = st.columns([2.2, 1], vertical_alignment="top")
        with c1:
            render(
                f'<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap"><span style="color:var(--{"warning-text" if explicit else "muted"})">{icon("lock", 14)}</span>'
                f'<b style="color:var(--text);font-size:.88rem">{esc(pretty(el.get("category") or d.get("category")))}</b>'
                f'{badge(label, tone, dot=True)}{badge(pretty(el.get("panel") or d.get("panel")), "neutral")}</div>'
                f'<div class="ui-mono" style="margin-top:4px;font-size:.7rem">{esc(d.get("element_id"))}</div>'
                f'<p class="ui-lbl" style="margin-top:8px">Keep exactly</p><div class="ui-value">{esc(d.get("current_value"))}</div>'
                f'<div style="font-size:.78rem;color:var(--text-2);margin-top:6px">{esc(el.get("location_label") or d.get("description"))}</div>'
                f'<div style="font-size:.78rem;margin-top:6px;color:var(--{"warning-text" if explicit else "muted"})">{esc(d.get("lock_reason"))}</div>'
            )
        with c2:
            if not show_crop(el.get("crop_b64"), el.get("crop_path")):
                st.caption("No crop")
