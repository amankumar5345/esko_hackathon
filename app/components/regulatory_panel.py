"""Regulatory intelligence: CPG rule catalog + searchable, severity-grouped findings."""

from __future__ import annotations

import streamlit as st

from app.ui.context import SessionView
from app.ui.insights import REVIEW_STATUS_META, SEVERITY_META, elements, is_hold, questions, resolutions, rows, severity
from app.ui.primitives import badge, empty_state, esc, page_header, render, section, show_callout, stat_grid
from src.engine.rule_catalog import CPG_RULES, rule_info, rule_name

_SEV_ORDER = ["critical", "review", "confirm"]


def render_regulatory(sv: SessionView) -> None:
    values = sv.values
    qs = questions(values)
    res = resolutions(values)
    rs = rows(values, sv.interrupt)
    el_by_id = {e["element_id"]: e for e in elements(values)}

    page_header(
        "Regulatory findings",
        "Ripple effects & conflicts",
        "Deterministic rules CPG_01–CPG_08 plus email-vs-artwork alignment checks, evaluated on this session's real data.",
    )
    show_callout(
        "These are internal rule checks that flag items needing human or regulatory review. "
        "<b>Passing or resolving a check is not a statement of legal or regulatory compliance.</b>",
        tone="info",
        ico="shield",
    )
    render('<div style="height:10px"></div>')

    if sv.values.get("phase") in (None, "initialized") and not qs:
        empty_state("Analysis not complete", "Findings appear once alignment and ripple analysis have run.", "shield")
        return

    open_qs = [q for q in qs if q["question_id"] not in res]
    holds = [r for r in rs if is_hold(r)]
    stat_grid(
        [
            ("Findings", len(qs), "Rule + alignment checks", None),
            ("Conflicts", sum(1 for q in qs if severity(q) == "critical"), "Email disagrees with artwork", "error" if any(severity(q) == "critical" for q in qs) else None),
            ("Review required", sum(1 for q in qs if severity(q) == "review"), "Regulated input missing", "warning"),
            ("Open", len(open_qs), f"{len(res)} resolved by you", "warning" if open_qs else "success"),
            ("Agency holds", len(holds), "Placeholders in brief", "info" if holds else None),
        ]
    )

    # ---------------------------------------------------------------- rule catalog
    section("Rule coverage", "Which deterministic rules were triggered by this request.")
    hits: dict[str, int] = {}
    for q in qs:
        hits[q.get("rule_id", "")] = hits.get(q.get("rule_id", ""), 0) + 1
    for r in rs:
        if r.get("rule_id") and r["rule_id"] not in hits:
            hits[r["rule_id"]] = 0
    cards = []
    for info in CPG_RULES:
        n = hits.get(info.rule_id)
        state = (
            badge(f"{n} finding(s)", "warning", dot=True)
            if n
            else (badge("Applied in brief", "violet", dot=True) if n == 0 else badge("Not triggered", "neutral"))
        )
        cards.append(
            f'<div class="ui-card hover tight"><div style="display:flex;justify-content:space-between;gap:6px;align-items:center">'
            f'<span class="ui-mono" style="font-size:.7rem">{esc(info.rule_id)}</span>{state}</div>'
            f'<div style="color:var(--text);font-weight:600;font-size:.86rem;margin:6px 0 2px">{esc(info.name)}</div>'
            f'<div class="ui-muted" style="font-size:.74rem">Trigger: {esc(info.trigger)}</div>'
            f'<div style="color:var(--text-2);font-size:.78rem;margin-top:6px;line-height:1.45">{esc(info.check)}</div></div>'
        )
    render(f'<div class="ui-stagger" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;margin-bottom:18px">{"".join(cards)}</div>')

    # ---------------------------------------------------------------- findings
    section("Findings", "Grouped by severity. Expand a finding for its evidence and recommended action.")
    if not qs:
        empty_state("No findings", "The rules raised no questions for this request. Brief rows may still carry rule references.", "check")
        return

    f1, f3 = st.columns([2, 1.2])
    query = f1.text_input("Search findings", placeholder="Rule ID, element, text…", key="reg_search").strip().lower()
    sev_filter = st.pills(
        "Severity",
        options=_SEV_ORDER,
        format_func=lambda s: SEVERITY_META[s][0],
        selection_mode="multi",
        default=_SEV_ORDER,
        key="reg_sev",
    ) or []
    state_filter = f3.segmented_control(
        "Status", options=["all", "open", "resolved"], format_func=str.title, default="all", key="reg_state"
    ) or "all"

    def match(q: dict) -> bool:
        if severity(q) not in sev_filter:
            return False
        is_res = q["question_id"] in res
        if state_filter == "open" and is_res:
            return False
        if state_filter == "resolved" and not is_res:
            return False
        if query:
            hay = " ".join(
                [q.get("rule_id", ""), rule_name(q.get("rule_id")), q.get("question_text", ""), q.get("artwork_evidence", ""), q.get("email_evidence", "")]
                + [el_by_id.get(e, {}).get("location_label", "") for e in q.get("related_element_ids", [])]
            ).lower()
            return query in hay
        return True

    shown = [q for q in qs if match(q)]
    if not shown:
        empty_state("No findings match", "Adjust the search or filters.", "inbox")
        return

    for sev in _SEV_ORDER:
        group = [q for q in shown if severity(q) == sev]
        if not group:
            continue
        label, tone = SEVERITY_META[sev]
        render(f'<div style="margin:14px 0 6px">{badge(f"{label} · {len(group)}", tone, dot=True)}</div>')
        for q in group:
            info = rule_info(q.get("rule_id"))
            answer = res.get(q["question_id"])
            status = badge("Resolved", "success", dot=True) if answer else badge("Open", "warning", dot=True)
            title = f"{q['question_id']} · {rule_name(q.get('rule_id'))}"
            with st.expander(f"{title}  —  {'resolved' if answer else 'open'}", expanded=(sev == "critical" and not answer)):
                affected = [el_by_id.get(e) for e in q.get("related_element_ids", [])]
                affected_html = "".join(
                    badge(f"{e.get('location_label', e.get('element_id'))}", "neutral") for e in affected if e
                ) or '<span class="ui-muted">No specific element</span>'
                linked = [r for r in rs if r.get("rule_id") == q.get("rule_id")]
                linked_html = "".join(
                    badge(f"{r['row_id']}: {REVIEW_STATUS_META.get(r.get('review_status', 'pending'), ('', 'neutral'))[0]}", REVIEW_STATUS_META.get(r.get('review_status', 'pending'), ('', 'neutral'))[1], mono=True)
                    for r in linked
                )
                render(
                    f'<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px">'
                    f'{badge(q.get("rule_id", ""), "neutral", mono=True)}{badge(label, tone)}{status}'
                    f'{badge("Blocking", "error") if q.get("blocking", True) else badge("Optional", "neutral")}</div>'
                    f'<div style="color:var(--text);font-size:.9rem;line-height:1.5">{esc(q.get("question_text"))}</div>'
                    f'<div class="ui-compare" style="margin-top:10px"><div><p class="ui-lbl">Artwork evidence</p><div class="ui-value">{esc(q.get("artwork_evidence"))}</div></div>'
                    f'<div><p class="ui-lbl">Triggering change (email)</p><div class="ui-quote">{esc(q.get("email_evidence"))}</div></div></div>'
                    f'<p class="ui-lbl" style="margin-top:10px">Affected artwork elements</p><div style="display:flex;gap:6px;flex-wrap:wrap">{affected_html}</div>'
                    + (f'<p class="ui-lbl" style="margin-top:10px">Recommended action</p><div style="color:var(--text-2);font-size:.85rem">{esc(info.action)}</div>' if info else "")
                    + (f'<p class="ui-lbl" style="margin-top:10px">Resolution</p><div class="ui-value ok">{esc(answer.get("answer"))}</div>' if answer else "")
                    + (f'<p class="ui-lbl" style="margin-top:10px">Linked brief rows</p><div style="display:flex;gap:6px;flex-wrap:wrap">{linked_html}</div>' if linked else "")
                )

    if holds:
        section("Agency holds in the brief", "Rows that instruct the agency to hold or use a placeholder instead of inventing data.")
        for r in holds:
            render(
                f'<div class="ui-card tight" style="margin-bottom:6px"><b style="color:var(--text)">{esc(r.get("element"))}</b> '
                f'{badge(r.get("rule_id") or "hold", "info", mono=True)}<div class="ui-value" style="margin-top:6px">{esc(r.get("new_value"))}</div></div>'
            )
