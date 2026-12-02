"""Artwork analysis workspace: interactive canvas + selected-element inspector."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import streamlit as st

from app.ui.artwork_canvas import STATUS_META, artwork_pages_for, render_canvas
from app.ui.context import SessionView
from app.ui.insights import (
    REVIEW_STATUS_META,
    element_insights,
    elements,
    questions,
    resolutions,
    rows,
)
from app.ui.primitives import (
    badge,
    empty_state,
    esc,
    kv,
    legend,
    page_header,
    pretty,
    render,
    section,
    stat_grid,
    table,
    to_dict,
)
from src.engine.rule_catalog import rule_name

_STATUS_TONE = {"conflict": "error", "review": "warning", "proposed": "violet", "approved": "success", "protected": "neutral"}
_LEGEND = [
    ("error", "Conflict / critical"),
    ("warning", "Regulatory review required"),
    ("violet", "Proposed modification"),
    ("success", "Approved revision"),
    ("neutral", "Unchanged / protected"),
]


def show_crop(crop_b64: str | None, crop_path: str | None, caption: str | None = None, width: Any = "stretch") -> bool:
    if crop_b64:
        try:
            st.image(base64.b64decode(crop_b64), caption=caption, width=width)
            return True
        except Exception:
            pass
    if crop_path and Path(crop_path).is_file():
        st.image(crop_path, caption=caption, width=width)
        return True
    return False


def _canvas_height(pages: list[dict]) -> int:
    """Stage height that suits the page aspect ratio (assumes ~720 px canvas width)."""
    if not pages:
        return 480
    ratio = pages[0]["h"] / max(1, pages[0]["w"])
    return int(min(760, max(380, 720 * ratio + 40)))


def _select(element_id: str | None) -> None:
    st.session_state["selected_element"] = element_id
    st.session_state["insp_select"] = element_id


def render_artwork_workspace(sv: SessionView, theme: str) -> None:
    values = sv.values
    inv = to_dict(values.get("inventory"))
    els = elements(values)
    insights = element_insights(values, sv.interrupt)
    page_header(
        "Artwork analysis",
        inv.get("product_name") or "Artwork",
        "Every extracted element with its location on the pack. Colours reflect the current workflow status.",
    )

    net, serv, cnt = inv.get("net_weight_g"), inv.get("serving_size_g"), inv.get("declared_servings_per_pack")
    counts = {k: sum(1 for i in insights.values() if i.status == k) for k in STATUS_META}
    stat_grid(
        [
            ("Net weight", f"{net:g} g" if net else "—", "As printed today", None),
            ("Serving size", f"{serv:g} g" if serv else "—", f"{cnt:g} servings declared" if cnt else "Servings not declared", None),
            ("Elements", len(els), f"{inv.get('page_count', 1)} page(s)", None),
            ("Needs attention", counts["conflict"] + counts["review"], f"{counts['conflict']} conflict · {counts['review']} review", "warning" if counts["conflict"] + counts["review"] else None),
            ("Proposed / approved", f"{counts['proposed']} / {counts['approved']}", "Elements with changes", "violet" if counts["proposed"] else None),
        ]
    )

    if not els:
        empty_state("No artwork elements", "Ingestion has not produced an inventory for this session.", "box")
        return

    # Clicks from the canvas arrive before widgets are created, so state can be set safely here.
    by_id = {e["element_id"]: e for e in els}
    st.session_state.setdefault("selected_element", None)
    if st.session_state.get("selected_element") not in by_id:
        st.session_state["selected_element"] = None

    f1, f2, f3 = st.columns([1.3, 1, 1.2])
    with f1:
        scope = st.segmented_control(
            "Show",
            options=["all", "changes", "attention"],
            format_func=lambda v: {"all": "All elements", "changes": "Changes only", "attention": "Needs attention"}[v],
            default="all",
            key="aw_scope",
        ) or "all"
    with f2:
        panels = sorted({e.get("panel", "unknown") for e in els})
        panel = st.selectbox("Panel", ["All panels"] + panels, format_func=pretty, key="aw_panel")
    with f3:
        rs = rows(values, sv.interrupt)
        if rs:
            opts = [None] + [r["row_id"] for r in rs if r.get("linked_element_id")]
            labels = {r["row_id"]: f"{r.get('element')} → {str(r.get('new_value'))[:40]}" for r in rs}
            chosen_row = st.selectbox(
                "Jump to change request",
                opts,
                format_func=lambda v: "Select a change…" if v is None else labels.get(v, v),
                key="aw_row_jump",
            )
            if chosen_row:
                target = next((r.get("linked_element_id") for r in rs if r["row_id"] == chosen_row), None)
                if target and target != st.session_state.get("selected_element") and st.session_state.get("_last_jump") != chosen_row:
                    st.session_state["_last_jump"] = chosen_row
                    _select(target)
        else:
            qs = [q for q in questions(values) if q.get("related_element_ids")]
            opts = [None] + [q["question_id"] for q in qs]
            chosen_q = st.selectbox(
                "Jump to finding",
                opts,
                format_func=lambda v: "Select a finding…" if v is None else next((f"{q['question_id']} · {rule_name(q.get('rule_id'))}" for q in qs if q["question_id"] == v), v),
                key="aw_q_jump",
            )
            if chosen_q and st.session_state.get("_last_jump") != chosen_q:
                st.session_state["_last_jump"] = chosen_q
                q = next(q for q in qs if q["question_id"] == chosen_q)
                _select(q["related_element_ids"][0])

    def visible(e: dict[str, Any]) -> bool:
        ins = insights[e["element_id"]]
        if panel != "All panels" and e.get("panel") != panel:
            return False
        if scope == "changes" and ins.status == "protected":
            return False
        if scope == "attention" and ins.status not in ("conflict", "review"):
            return False
        return True

    shown = [e for e in els if visible(e)]
    boxes = []
    for e in shown:
        bb = e.get("bbox")
        if not bb:
            continue
        ins = insights[e["element_id"]]
        color, status_label = STATUS_META[ins.status]
        text = e.get("exact_text") or e.get("visual_description") or ""
        boxes.append(
            {
                "id": e["element_id"],
                "page": int(bb.get("page", 1)),
                "x0": bb["x0"], "y0": bb["y0"], "x1": bb["x1"], "y1": bb["y1"],
                "color": color,
                "statusLabel": status_label,
                "label": f"{pretty(e.get('category'))} — {e.get('location_label', '')}",
                "short": pretty(e.get("category")),
                "category": pretty(e.get("panel")),
                "text": text[:220],
            }
        )

    canvas_col, insp_col = st.columns([2.05, 1], gap="medium")
    with canvas_col:
        render(f'<div style="margin:2px 0 8px">{legend([(c if c != "neutral" else "neutral", t) for c, t in _LEGEND])}</div>')
        art_path = values.get("artwork_path")
        if sv.offline and art_path and Path(art_path).name == "demo_berry_crunch_480g.png" and not Path(art_path).exists():
            # The offline demo artwork is generated locally; recreate it if storage was cleaned.
            from src.demo import create_offline_demo_pack_image

            create_offline_demo_pack_image(Path(art_path))
        pages = artwork_pages_for(art_path)
        if pages:
            clicked = render_canvas(
                pages,
                boxes,
                st.session_state.get("selected_element"),
                theme,
                key=f"canvas_{sv.thread_id}",
                height=_canvas_height(pages),
            )
            if clicked and clicked != st.session_state.get("selected_element"):
                _select(clicked)
                st.rerun()
            missing = sum(1 for e in shown if not e.get("bbox"))
            if missing:
                st.caption(f"{missing} element(s) have no location box and are listed in the inventory below only.")
        else:
            empty_state("Preview unavailable", "The artwork file for this session is not on disk, so only the extracted inventory is shown.", "file")

    with insp_col:
        with st.container(key="sticky_inspector"):
            _render_inspector(sv, by_id, insights, shown)

    render('<div style="height:14px"></div>')
    with st.expander(f"Full extracted inventory ({len(els)} elements)"):
        table(
            ["Element ID", "Category", "Panel", "Location", "Text / visual", "Status", "Confidence"],
            [
                [
                    e["element_id"],
                    pretty(e.get("category")),
                    pretty(e.get("panel")),
                    e.get("location_label", ""),
                    (e.get("exact_text") or e.get("visual_description") or "")[:160],
                    STATUS_META[insights[e["element_id"]].status][1],
                    f"{float(e.get('confidence', 1.0)):.2f}",
                ]
                for e in els
            ],
            mono_cols=(0, 6),
        )
        if inv.get("ingredients_raw"):
            st.caption("Verbatim ingredients")
            st.code(inv["ingredients_raw"], language=None, wrap_lines=True)


def _render_inspector(sv: SessionView, by_id: dict[str, dict], insights: dict, shown: list[dict]) -> None:
    options = [None] + [e["element_id"] for e in shown]
    current = st.session_state.get("selected_element")
    if current not in options:
        options.append(current)
    st.session_state.setdefault("insp_select", current)
    if st.session_state.get("insp_select") != current:
        st.session_state["insp_select"] = current
    st.selectbox(
        "Inspect element",
        options,
        format_func=lambda v: "Select an element…" if v is None else f"{pretty(by_id[v].get('category'))} · {by_id[v].get('location_label', '')}",
        key="insp_select",
        placeholder="Select an element or click a box…",
        on_change=lambda: st.session_state.__setitem__("selected_element", st.session_state.get("insp_select")),
    )
    if not current:
        render(
            '<div class="ui-card" style="text-align:center;padding:24px 14px"><p class="ui-eyebrow">Inspector</p>'
            '<p class="ui-sub" style="margin:0 auto">Select an element on the canvas to see its text, proposed change, '
            "email evidence, rule references and approval status.</p></div>"
        )
        return

    el = by_id[current]
    ins = insights[current]
    tone = _STATUS_TONE[ins.status]
    values = sv.values
    confidence = f"{float(el.get('confidence', 1.0)):.2f}"
    details = kv([("Location", el.get("location_label")), ("Why", "; ".join(ins.reasons)), ("Confidence", confidence)])
    linked_rows = [r for r in rows(values, sv.interrupt) if r.get("row_id") in ins.row_ids]
    qmap = {q["question_id"]: q for q in questions(values)}
    res = resolutions(values)

    render(
        f'<div class="ui-card ui-enter"><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">'
        f'{badge(STATUS_META[ins.status][1], tone, dot=True)}{badge(pretty(el.get("panel")), "neutral")}</div>'
        f'<h3 class="ui-h2" style="margin:8px 0 2px">{esc(pretty(el.get("category")))}</h3>'
        f'<div class="ui-mono">{esc(current)}</div>'
        f'<div style="margin-top:10px">{details}</div></div>'
    )
    render('<div style="height:8px"></div>')
    show_crop(el.get("crop_b64"), el.get("crop_path"), caption="Artwork crop")

    render('<p class="ui-lbl" style="margin-top:10px">Original text on artwork</p>')
    render(f'<div class="ui-value">{esc(el.get("exact_text") or el.get("visual_description") or "—")}</div>')

    if linked_rows:
        for r in linked_rows:
            st_label, st_tone = REVIEW_STATUS_META.get(r.get("review_status", "pending"), ("Pending", "neutral"))
            cls = "ok" if r.get("review_status") in ("accepted", "edited") else "new"
            render(
                f'<p class="ui-lbl" style="margin-top:10px">Proposed change {badge(st_label, st_tone)}</p>'
                f'<div class="ui-value {cls}">{esc(r.get("new_value"))}</div>'
                f'<p class="ui-lbl" style="margin-top:10px">Source</p><div class="ui-quote">{esc(r.get("source"))}</div>'
            )
    for qid in ins.question_ids:
        q = qmap.get(qid)
        if not q:
            continue
        answered = res.get(qid)
        state = badge("Answered", "success") if answered else badge("Open", "warning")
        render(
            f'<p class="ui-lbl" style="margin-top:10px">{esc(qid)} · {esc(rule_name(q.get("rule_id")))} {state}</p>'
            f'<div class="ui-quote">{esc(q.get("email_evidence"))}</div>'
        )
    if ins.rule_ids:
        render(
            '<p class="ui-lbl" style="margin-top:10px">Rule references</p><div style="display:flex;gap:6px;flex-wrap:wrap">'
            + "".join(badge(r, "neutral", mono=True, title=rule_name(r)) for r in dict.fromkeys(ins.rule_ids))
            + "</div>"
        )
    if not linked_rows and not ins.question_ids:
        render('<p class="ui-sub" style="font-size:.8rem;margin-top:10px">No change requested for this element.</p>')
