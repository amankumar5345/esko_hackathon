"""Interrupt 2 — row-by-row brief review (Accept / Edit / Reject).

Nothing is pre-approved: a pending row stays pending until the reviewer picks an
action, and the finalize action stays disabled while any row is undecided.
Payloads are the unchanged `ReviewResumeInput` / `RowReviewDecision` contracts.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.components.artwork_viewer import show_crop
from app.ui import runner
from app.ui.context import SessionView
from app.ui.insights import DERIVATION_META, REVIEW_STATUS_META, RISK_META, is_explicit_lock, locks, rows
from app.ui.primitives import badge, empty_state, esc, page_header, progress_bar, render, section, stat_grid, table, to_dict
from src.engine.rule_catalog import rule_name
from src.graph.state import ReviewResumeInput
from src.schemas import RowReviewDecision

BRIEF_COLUMNS = [
    "Element",
    "Current value on artwork",
    "New value",
    "Location on artwork",
    "Reason for change",
    "Source",
]
ACTIONS = ["accept", "edit", "reject"]
ACTION_LABELS = {"accept": "Accept", "edit": "Edit", "reject": "Reject"}


def build_six_column_dataframe(rows_in: list[Any]) -> pd.DataFrame:
    """Convert RevisionBriefRow list/dicts into the exact 6-column agency DataFrame."""
    records = []
    for raw in rows_in:
        r = to_dict(raw)
        records.append(
            {
                "Element": r.get("element", ""),
                "Current value on artwork": r.get("current_value", ""),
                "New value": r.get("new_value", ""),
                "Location on artwork": r.get("location_on_artwork", ""),
                "Reason for change": r.get("reason_for_change", ""),
                "Source": r.get("source", ""),
            }
        )
    return pd.DataFrame(records, columns=BRIEF_COLUMNS)


def build_review_decisions(
    brief_rows: list[dict[str, Any]], staged: dict[str, dict[str, Any]]
) -> tuple[list[RowReviewDecision], list[str], bool]:
    """
    Turn staged UI choices into RowReviewDecision objects.
    Returns (decisions, problems, all_rows_decided). Pure function (unit-tested).
    """
    decisions: list[RowReviewDecision] = []
    problems: list[str] = []
    undecided = 0
    for row in brief_rows:
        rid = row["row_id"]
        s = staged.get(rid) or {}
        act = s.get("action")
        if act is None:
            if row.get("review_status") not in ("accepted", "edited"):
                undecided += 1
            continue
        if act == "accept":
            decisions.append(RowReviewDecision(row_id=rid, action="accept", note=(s.get("note") or "").strip() or None))
        elif act == "edit":
            new_val = (s.get("new_value") or "").strip()
            loc = (s.get("location") or "").strip()
            reason = (s.get("reason") or "").strip()
            if not any([new_val, loc, reason]):
                problems.append(f"{rid}: edited fields are empty")
                continue
            decisions.append(
                RowReviewDecision(
                    row_id=rid,
                    action="edit",
                    edited_new_value=new_val or None,
                    edited_location=loc or None,
                    edited_reason=reason or None,
                    note=(s.get("note") or "").strip() or None,
                )
            )
        elif act == "reject":
            note = (s.get("note") or "").strip()
            if not note:
                problems.append(f"{rid}: rejection rationale is required")
                continue
            decisions.append(RowReviewDecision(row_id=rid, action="reject", note=note))
    return decisions, problems, undecided == 0 and not problems


def _staged_for(tid: str, row: dict[str, Any]) -> dict[str, Any]:
    rid, status = row["row_id"], row.get("review_status", "pending")
    ss = st.session_state
    return {
        "action": ss.get(f"rv_act_{tid}_{rid}_{status}"),
        "new_value": ss.get(f"rv_new_{tid}_{rid}", row.get("new_value", "")),
        "location": ss.get(f"rv_loc_{tid}_{rid}", row.get("location_on_artwork", "")),
        "reason": ss.get(f"rv_reason_{tid}_{rid}", row.get("reason_for_change", "")),
        "note": ss.get(f"rv_note_{tid}_{rid}", ""),
    }


def render_review(sv: SessionView) -> None:
    active = sv.interrupt_stage == "brief_review" and sv.interrupt is not None
    brief_rows = rows(sv.values, sv.interrupt)
    page_header(
        "Interrupt 2 · Row-by-row approval",
        "Brief review",
        "Accept, edit or reject every proposed change. Rejected rows are removed from the brief and locked in the Do Not Change manifest with your rationale."
        if active
        else "This brief has been finalized. Decisions below are read-only.",
    )
    if not brief_rows:
        empty_state("No brief rows", "The synthesizer produced no change rows for this session.", "inbox")
        return
    if not active:
        _render_final_table(brief_rows)
        return
    _review_workspace(sv, brief_rows)


def _render_final_table(brief_rows: list[dict]) -> None:
    table(
        BRIEF_COLUMNS + ["Status"],
        [
            [r.get("element"), r.get("current_value"), r.get("new_value"), r.get("location_on_artwork"), r.get("reason_for_change"), r.get("source"), REVIEW_STATUS_META.get(r.get("review_status", ""), ("", ""))[0]]
            for r in brief_rows
        ],
    )


@st.fragment
def _review_workspace(sv: SessionView, brief_rows: list[dict]) -> None:
    tid = sv.thread_id
    staged = {r["row_id"]: _staged_for(tid, r) for r in brief_rows}
    decisions, problems, all_decided = build_review_decisions(brief_rows, staged)

    saved_acc = sum(1 for r in brief_rows if r.get("review_status") == "accepted")
    saved_edit = sum(1 for r in brief_rows if r.get("review_status") == "edited")
    st_acc = sum(1 for s in staged.values() if s["action"] == "accept")
    st_edit = sum(1 for s in staged.values() if s["action"] == "edit")
    st_rej = sum(1 for s in staged.values() if s["action"] == "reject")
    prior_rejects = sum(1 for d in locks(sv.values, sv.interrupt) if "hitl review" in (d.get("lock_reason") or "").lower())
    pending = sum(1 for r in brief_rows if r.get("review_status") == "pending" and staged[r["row_id"]]["action"] is None)
    total = len(brief_rows)

    stat_grid(
        [
            ("Proposed revisions", total + prior_rejects, f"{total} in brief · {prior_rejects} rejected earlier" if prior_rejects else "In this brief", None),
            ("Accepted", saved_acc + st_acc, f"{st_acc} staged" if st_acc else "Saved", "success" if saved_acc + st_acc else None),
            ("Edited", saved_edit + st_edit, f"{st_edit} staged" if st_edit else "Saved", "violet" if saved_edit + st_edit else None),
            ("Rejected", prior_rejects + st_rej, f"{st_rej} staged → Do Not Change" if st_rej else "Locked in manifest", "warning" if prior_rejects + st_rej else None),
            ("Pending decisions", pending, "Finalize unlocks at 0", "error" if pending else "success"),
        ]
    )
    with st.container(key="sticky_rv_progress"):
        progress_bar(total - pending, total, "Rows with a decision")
    render('<div style="height:10px"></div>')

    f1, f2 = st.columns([1.6, 1])
    query = f1.text_input("Search rows", placeholder="Element, value, source, rule…", key=f"rv_search_{tid}").strip().lower()
    status_filter = f2.segmented_control(
        "Show", ["all", "pending", "decided"], format_func=str.title, default="all", key=f"rv_status_{tid}"
    ) or "all"
    risk_filter = st.pills(
        "Risk", list(RISK_META), format_func=lambda k: RISK_META[k][0], selection_mode="multi", default=list(RISK_META), key=f"rv_risk_{tid}"
    ) or []

    def visible(r: dict) -> bool:
        s = staged[r["row_id"]]
        decided = s["action"] is not None or r.get("review_status") in ("accepted", "edited")
        if status_filter == "pending" and decided:
            return False
        if status_filter == "decided" and not decided:
            return False
        if r.get("risk_level") not in risk_filter:
            return False
        if query:
            hay = " ".join(str(r.get(k, "")) for k in ("element", "current_value", "new_value", "location_on_artwork", "reason_for_change", "source", "rule_id", "row_id")).lower()
            return query in hay
        return True

    shown = [r for r in brief_rows if visible(r)]
    if not shown:
        empty_state("No rows match", "Adjust the search or filters.", "inbox")
    for idx, r in enumerate(brief_rows, start=1):
        if r in shown:
            _row_card(tid, idx, r, staged[r["row_id"]])

    with st.expander("Preview the six-column agency table (current values, before staged decisions)"):
        table(BRIEF_COLUMNS, [[r.get("element"), r.get("current_value"), r.get("new_value"), r.get("location_on_artwork"), r.get("reason_for_change"), r.get("source")] for r in brief_rows])

    render('<div style="height:12px"></div>')
    has_staged = bool(decisions)
    c1, c2, c3 = st.columns([1.2, 1.4, 2.4], vertical_alignment="center")
    with c1:
        save = st.button(
            "Save decisions",
            icon=":material/save:",
            key=f"rv_save_{tid}",
            width="stretch",
            disabled=not has_staged or bool(problems) or runner.has_pending_action(),
            help="Apply staged decisions now. Rejected rows move to Do Not Change; you can keep reviewing.",
        )
    with c2:
        fin = st.button(
            "Finalize brief",
            type="primary",
            icon=":material/verified:",
            key=f"cta_rv_finalize_{tid}",
            width="stretch",
            disabled=not all_decided or runner.has_pending_action(),
        )
    with c3:
        if problems:
            render(f'<div class="ui-muted" role="status" style="font-size:.82rem">Fix before saving: {esc("; ".join(problems))}.</div>')
        elif not all_decided:
            render(f'<div class="ui-muted" role="status" style="font-size:.82rem">{pending} row(s) still need Accept, Edit or Reject. Finalize is locked until every row is decided.</div>')
        else:
            render('<div class="ui-muted" role="status" style="font-size:.82rem">Every row has a decision. Finalizing generates the PDF, CSV and Markdown brief.</div>')

    if save and has_staged and not problems:
        runner.queue_action("resume", tid, payload=ReviewResumeInput(decisions=decisions, finalize_now=False).model_dump())
        st.rerun(scope="app")
    if fin and all_decided:
        _confirm_finalize(tid, decisions, st_acc + saved_acc, st_edit + saved_edit, st_rej)


@st.dialog("Finalize revision brief?")
def _confirm_finalize(tid: str, decisions: list[RowReviewDecision], accepted: int, edited: int, rejected: int) -> None:
    render(
        f'<p class="ui-sub" style="margin:0 0 10px">This locks the brief at the current checkpoint and generates the agency deliverables.</p>'
        f'<div style="display:flex;gap:6px;flex-wrap:wrap">{badge(f"{accepted} accepted", "success")}{badge(f"{edited} edited", "violet")}'
        f'{badge(f"{rejected} rejected now", "warning")}</div>'
    )
    render('<div style="height:12px"></div>')
    c1, c2 = st.columns(2)
    if c1.button("Cancel", key="fin_cancel", width="stretch"):
        st.rerun(scope="app")
    if c2.button("Finalize & export", type="primary", key="fin_confirm", width="stretch"):
        runner.queue_action("resume", tid, payload=ReviewResumeInput(decisions=decisions, finalize_now=True).model_dump())
        st.rerun(scope="app")


def _row_card(tid: str, idx: int, r: dict, s: dict) -> None:
    rid, status = r["row_id"], r.get("review_status", "pending")
    act = s["action"]
    risk_label, risk_tone = RISK_META.get(r.get("risk_level", ""), ("Standard", "neutral"))
    st_label, st_tone = REVIEW_STATUS_META.get(status, (status, "neutral"))
    suffix = f"__{act}" if act else ("__accept" if status == "accepted" else ("__edit" if status == "edited" else ""))
    with st.container(key=f"rv_row_{rid}{suffix}"):
        staged_badge = badge(f"Staged: {ACTION_LABELS[act]}", {"accept": "success", "edit": "violet", "reject": "warning"}[act], dot=True) if act else ""
        rule = badge(r["rule_id"], "neutral", mono=True, title=rule_name(r["rule_id"])) if r.get("rule_id") else ""
        render(
            f'<div class="rv-head"><span class="ui-mono">{idx:02d}</span><span class="rv-title">{esc(r.get("element"))}</span>'
            f'{badge(risk_label, risk_tone)}{badge(DERIVATION_META.get(r.get("derivation_type", ""), ""), "neutral")}{rule}'
            f'<span style="margin-left:auto;display:flex;gap:6px">{badge(st_label, st_tone, dot=True)}{staged_badge}</span></div>'
        )
        c_cmp, c_act = st.columns([2.6, 1.15], gap="medium")
        with c_cmp:
            new_cls = "ok" if (act in ("accept", "edit") or status in ("accepted", "edited")) else "new"
            cur_cls = "del" if act in ("accept", "edit") else ""
            if act == "reject":
                new_cls = "del"
            render(
                f'<div class="ui-compare" style="margin-top:10px"><div><p class="ui-lbl">Current on artwork</p><div class="ui-value {cur_cls}">{esc(r.get("current_value"))}</div></div>'
                f'<div><p class="ui-lbl">New value</p><div class="ui-value {new_cls}">{esc(r.get("new_value"))}</div></div></div>'
                f'<div style="font-size:.8rem;color:var(--text-2);margin-top:8px"><b style="color:var(--text)">Location:</b> {esc(r.get("location_on_artwork"))}</div>'
            )
            if r.get("reviewer_note"):
                render(f'<div class="ui-muted" style="font-size:.76rem;margin-top:4px">Reviewer note: {esc(r["reviewer_note"])}</div>')
        with c_act:
            render('<p class="ui-lbl" style="margin-top:10px">Decision</p>')
            st.segmented_control(
                f"Decision for {r.get('element')} ({rid})",
                ACTIONS,
                label_visibility="collapsed",
                format_func=lambda a: ACTION_LABELS[a],
                key=f"rv_act_{tid}_{rid}_{status}",
                width="stretch",
                help="Pending rows are never approved automatically.",
            )
        with st.expander("Evidence & provenance"):
            e1, e2 = st.columns([1.6, 1])
            with e1:
                render(
                    f'<p class="ui-lbl">Reason for change</p><div style="font-size:.85rem;color:var(--text)">{esc(r.get("reason_for_change"))}</div>'
                    f'<p class="ui-lbl" style="margin-top:10px">Source</p><div class="ui-quote">{esc(r.get("source"))}</div>'
                    f'<p class="ui-lbl" style="margin-top:10px">Linked element</p><div class="ui-mono">{esc(r.get("linked_element_id") or "—")}</div>'
                )
            with e2:
                if not show_crop(r.get("crop_b64"), r.get("crop_path"), caption="Artwork crop"):
                    st.caption("No artwork crop for this row.")
        if act == "edit":
            e1, e2 = st.columns([1.3, 1])
            e1.text_area("Edited new value", value=r.get("new_value", ""), key=f"rv_new_{tid}_{rid}", height=90)
            e2.text_input("Edited location", value=r.get("location_on_artwork", ""), key=f"rv_loc_{tid}_{rid}")
            e2.text_input("Edited reason", value=r.get("reason_for_change", ""), key=f"rv_reason_{tid}_{rid}")
            st.text_input("Reviewer note (optional)", key=f"rv_note_{tid}_{rid}", placeholder="e.g. Match 14 pt bold weight on front panel")
        elif act == "reject":
            if r.get("risk_level") == "regulatory_high":
                st.warning(
                    "This is a regulated element. Rejecting keeps the current artwork value, which the rule engine "
                    "flagged as affected by the requested change. Confirm with regulatory before rejecting.",
                    icon=":material/policy:",
                )
            st.text_input(
                "Rejection rationale (required — recorded in the Do Not Change manifest)",
                key=f"rv_note_{tid}_{rid}",
                placeholder="e.g. Deferring this update to the Q2 packaging refresh",
            )
    render('<div style="height:8px"></div>')
