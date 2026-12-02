"""Interrupt 1 — human clarification workspace.

Builds a `QAResumeInput` exactly as before (question_id, answer, selected_option,
apply_change). No option is pre-selected: every blocking question needs an
explicit decision before the graph can resume.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import streamlit as st

from app.components.artwork_viewer import show_crop
from app.ui import runner
from app.ui.context import SessionView
from app.ui.insights import SEVERITY_META, elements, questions, resolutions, severity
from app.ui.primitives import badge, empty_state, esc, page_header, progress_bar, render, show_callout
from src.engine.rule_catalog import rule_info, rule_name
from src.graph.state import QAResumeInput
from src.schemas import UserResolution

CUSTOM_OPTION = "Custom answer…"

TOPIC_TITLES: dict[str, str] = {
    "weight": "Net weight & servings",
    "recipe_nutrition": "Recipe, QUID & nutrition",
    "claims": "Dietary badges & claims",
    "barcode": "Barcode / GTIN",
    "copy": "Marketing copy",
    "packaging_dieline": "Pack structure & dieline",
}


def default_apply_change(q: dict[str, Any]) -> bool:
    """Same default as the original panel: optional 'keep existing' style questions default to no change."""
    options = list(q.get("suggested_options") or [])
    if not q.get("blocking", True) and options:
        first = options[0].lower()
        if "keep existing" in first or "no structural resize" in first:
            return False
    return True


def build_resolutions(
    qs: list[dict[str, Any]], answers: dict[str, dict[str, Any]]
) -> tuple[QAResumeInput | None, list[str]]:
    """Validate collected answers. Returns (payload, problems). Pure function (unit-tested)."""
    problems: list[str] = []
    out: list[UserResolution] = []
    for q in qs:
        qid = q["question_id"]
        a = answers.get(qid) or {}
        choice = a.get("choice")
        custom = (a.get("custom") or "").strip()
        if choice is None:
            if q.get("blocking", True):
                problems.append(f"{qid} needs a decision")
            continue
        if choice == CUSTOM_OPTION:
            if not custom:
                problems.append(f"{qid} custom answer is empty")
                continue
            answer, selected = custom, None
        else:
            answer = f"{choice} — {custom}" if custom else choice
            selected = choice
        out.append(
            UserResolution(
                question_id=qid,
                answer=answer,
                selected_option=selected,
                apply_change=bool(a.get("apply", True)),
            )
        )
    if problems:
        return None, problems
    return QAResumeInput(resolutions=out), []


def _evidence_block(q: dict[str, Any], el_by_id: dict[str, dict]) -> None:
    info = rule_info(q.get("rule_id"))
    c1, c2 = st.columns(2, gap="small")
    with c1:
        render(f'<p class="ui-lbl">Current artwork</p><div class="ui-value">{esc(q.get("artwork_evidence") or "—")}</div>')
        related = [el_by_id[e] for e in q.get("related_element_ids", []) if e in el_by_id]
        if related:
            el = related[0]
            show_crop(el.get("crop_b64"), el.get("crop_path"), caption=el.get("location_label"), width=260)
    with c2:
        render(f'<p class="ui-lbl">Requested in email</p><div class="ui-quote">{esc(q.get("email_evidence") or "—")}</div>')
        if info:
            render(
                f'<p class="ui-lbl" style="margin-top:10px">Regulatory implication</p>'
                f'<div style="font-size:.82rem;color:var(--text-2);line-height:1.5">Prevents: {esc(info.prevents)}<br>'
                f'<span style="color:var(--text)">Action: {esc(info.action)}</span></div>'
            )


def render_clarification(sv: SessionView) -> None:
    qs = questions(sv.values)
    el_by_id = {e["element_id"]: e for e in elements(sv.values)}
    active = sv.interrupt_stage == "qa_resolution" and sv.interrupt is not None
    if active:
        qs = [dict(q) for q in sv.interrupt.get("questions", [])]

    page_header(
        "Interrupt 1 · Human clarification",
        "Conflict resolution",
        (sv.interrupt or {}).get("summary_message")
        if active
        else "Decisions recorded at this checkpoint. They are part of the brief's provenance (User Answer Q#).",
    )
    if not qs:
        empty_state("No questions", "The analysis did not raise any clarification questions.", "check")
        return

    if not active:
        _render_readonly(qs, resolutions(sv.values), el_by_id)
        return

    _render_form(sv, qs, el_by_id)


def _render_readonly(qs: list[dict], res: dict[str, dict], el_by_id: dict[str, dict]) -> None:
    for q in qs:
        a = res.get(q["question_id"])
        label, tone = SEVERITY_META[severity(q)]
        with st.container(key=f"qa_card_{q['question_id']}__done" if a else f"qa_card_{q['question_id']}"):
            render(
                f'<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">{badge(q["question_id"], "neutral", mono=True)}'
                f'{badge(label, tone)}{badge(rule_name(q.get("rule_id")), "neutral")}'
                f'{badge("Answered", "success", dot=True) if a else badge("Skipped (optional)", "neutral")}</div>'
                f'<div style="color:var(--text);font-size:.92rem;margin:8px 0">{esc(q.get("question_text"))}</div>'
            )
            if a:
                applied = "Included as an active change" if a.get("apply_change", True) else "Kept unchanged (Do Not Change)"
                render(f'<div class="ui-value ok">{esc(a.get("answer"))}</div><div class="ui-muted" style="font-size:.76rem;margin-top:4px">{applied}</div>')
        render('<div style="height:8px"></div>')


@st.fragment
def _render_form(sv: SessionView, qs: list[dict], el_by_id: dict[str, dict]) -> None:
    tid = sv.thread_id
    answers: dict[str, dict[str, Any]] = {}
    for q in qs:
        qid = q["question_id"]
        answers[qid] = {
            "choice": st.session_state.get(f"qa_opt_{tid}_{qid}"),
            "custom": st.session_state.get(f"qa_custom_{tid}_{qid}", ""),
            "apply": st.session_state.get(f"qa_apply_{tid}_{qid}", default_apply_change(q)),
        }
    blocking = [q for q in qs if q.get("blocking", True)]
    done_blocking = sum(1 for q in blocking if answers[q["question_id"]]["choice"] is not None)
    conflicts = sum(1 for q in qs if q.get("issue_type") == "conflict")

    with st.container(key="sticky_qa_progress"):
        c1, c2 = st.columns([3, 1.2], vertical_alignment="center")
        with c1:
            progress_bar(done_blocking, len(blocking), "Blocking questions resolved")
        with c2:
            render(
                f'<div style="display:flex;gap:6px;justify-content:flex-end;flex-wrap:wrap">'
                f'{badge(f"{len(blocking) - done_blocking} unresolved", "warning" if done_blocking < len(blocking) else "success", dot=True)}'
                f'{badge(f"{conflicts} conflict(s)", "error" if conflicts else "neutral")}</div>'
            )
    render('<div style="height:10px"></div>')

    grouped: dict[str, list[dict]] = defaultdict(list)
    for q in qs:
        grouped[q.get("topic", "other")].append(q)
    order = [t for t in TOPIC_TITLES if t in grouped] + [t for t in grouped if t not in TOPIC_TITLES]

    for topic in order:
        render(f'<p class="ui-eyebrow" style="margin:16px 0 8px">{esc(TOPIC_TITLES.get(topic, topic.replace("_", " ").title()))}</p>')
        for q in grouped[topic]:
            qid = q["question_id"]
            a = answers[qid]
            label, tone = SEVERITY_META[severity(q)]
            suffix = ("__done" if a["choice"] is not None else "") + ("__conflict" if q.get("issue_type") == "conflict" else "")
            with st.container(key=f"qa_card_{qid}{suffix}"):
                render(
                    f'<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">{badge(qid, "neutral", mono=True)}'
                    f'{badge(label, tone, dot=True)}{badge(q.get("rule_id", ""), "neutral", mono=True, title=rule_name(q.get("rule_id")))}'
                    f'{badge("Blocking", "error") if q.get("blocking", True) else badge("Optional", "neutral")}'
                    f'{badge("Decided", "success") if a["choice"] is not None else ""}</div>'
                    f'<div style="color:var(--text);font-size:.95rem;font-weight:500;line-height:1.5;margin:10px 0 12px">{esc(q.get("question_text"))}</div>'
                )
                with st.expander("Supporting evidence", expanded=q.get("issue_type") == "conflict"):
                    _evidence_block(q, el_by_id)
                options = list(q.get("suggested_options") or []) + [CUSTOM_OPTION]
                st.radio(
                    f"Decision for {qid}",
                    options,
                    index=None,
                    key=f"qa_opt_{tid}_{qid}",
                )
                need_custom = a["choice"] == CUSTOM_OPTION
                st.text_input(
                    "Custom answer (required)" if need_custom else "Additional detail for the agency (optional)",
                    key=f"qa_custom_{tid}_{qid}",
                    placeholder="e.g. Energy 440 kcal | Fat 16.2 g | Sugars 13.5 g per 100 g (lab report #…)",
                )
                if need_custom and not (a["custom"] or "").strip():
                    st.caption(":orange[Enter the custom answer to resolve this question.]")
                st.toggle(
                    "Include as an active change in the brief",
                    value=default_apply_change(q),
                    key=f"qa_apply_{tid}_{qid}",
                    help="Off = the related artwork stays unchanged and is listed in the Do Not Change manifest.",
                )
            render('<div style="height:10px"></div>')

    payload, problems = build_resolutions(qs, answers)
    render('<div style="height:6px"></div>')
    c1, c2 = st.columns([1.4, 3], vertical_alignment="center")
    with c1:
        clicked = st.button(
            "Continue analysis",
            type="primary",
            icon=":material/arrow_forward:",
            key=f"cta_qa_submit_{tid}",
            width="stretch",
            disabled=payload is None or runner.has_pending_action(),
        )
    with c2:
        if problems:
            render(f'<div class="ui-muted" role="status" style="font-size:.82rem">Before continuing: {esc("; ".join(problems))}.</div>')
        else:
            render('<div class="ui-muted" role="status" style="font-size:.82rem">All blocking questions answered. Continuing drafts the six-column brief.</div>')
    if clicked and payload is not None:
        runner.queue_action("resume", tid, payload=payload.model_dump())
        st.rerun(scope="app")
    elif clicked:
        show_callout(esc("; ".join(problems)), tone="error")
