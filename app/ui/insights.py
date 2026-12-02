"""Pure derivations over graph state used by several views (no fabricated data)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.ui.primitives import to_dict

EXPLICIT_LOCK_MARKERS = ("rejected", "explicitly kept unchanged")


def is_explicit_lock(lock_reason: str | None) -> bool:
    low = (lock_reason or "").lower()
    return any(m in low for m in EXPLICIT_LOCK_MARKERS)


def elements(values: dict[str, Any]) -> list[dict[str, Any]]:
    inv = to_dict(values.get("inventory"))
    return [to_dict(e) for e in inv.get("elements", []) or []]


def questions(values: dict[str, Any]) -> list[dict[str, Any]]:
    return [to_dict(q) for q in values.get("open_questions") or []]


def resolutions(values: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["question_id"]: r for r in (to_dict(x) for x in values.get("user_resolutions") or [])}


def rows(values: dict[str, Any], interrupt: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    src = (interrupt or {}).get("rows") if interrupt and interrupt.get("stage") == "brief_review" else None
    return [to_dict(r) for r in (src if src is not None else values.get("draft_rows") or [])]


def locks(values: dict[str, Any], interrupt: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    src = (interrupt or {}).get("do_not_change") if interrupt and "do_not_change" in (interrupt or {}) else None
    return [to_dict(d) for d in (src if src is not None else values.get("do_not_change") or [])]


def severity(q: dict[str, Any]) -> str:
    return {"conflict": "critical", "missing_data": "review", "confirm_derived": "confirm"}.get(
        q.get("issue_type", ""), "review"
    )


SEVERITY_META: dict[str, tuple[str, str]] = {
    "critical": ("Conflict", "error"),
    "review": ("Review required", "warning"),
    "confirm": ("Confirm derived value", "info"),
}

REVIEW_STATUS_META: dict[str, tuple[str, str]] = {
    "pending": ("Pending", "neutral"),
    "accepted": ("Accepted", "success"),
    "edited": ("Edited", "violet"),
    "rejected": ("Rejected", "warning"),
}

RISK_META: dict[str, tuple[str, str]] = {
    "regulatory_high": ("Regulatory · high", "error"),
    "brand_medium": ("Brand · medium", "warning"),
    "copy_low": ("Copy · low", "info"),
}

DERIVATION_META: dict[str, str] = {
    "direct_email": "Direct from email",
    "auto_derived": "Derived by rule",
    "user_resolved": "Resolved in Q&A",
}


@dataclass
class ElementInsight:
    status: str  # conflict | review | proposed | approved | protected
    reasons: list[str] = field(default_factory=list)
    row_ids: list[str] = field(default_factory=list)
    question_ids: list[str] = field(default_factory=list)
    rule_ids: list[str] = field(default_factory=list)


def element_insights(values: dict[str, Any], interrupt: dict[str, Any] | None) -> dict[str, ElementInsight]:
    """Classify every artwork element for the colour-coded canvas."""
    els = elements(values)
    qs = questions(values)
    res = resolutions(values)
    rs = rows(values, interrupt)
    lk = {d.get("element_id"): d for d in locks(values, interrupt)}
    affected = set(values.get("affected_element_ids") or [])

    out: dict[str, ElementInsight] = {}
    for el in els:
        eid = el.get("element_id")
        ins = ElementInsight(status="protected")
        for q in qs:
            if eid in (q.get("related_element_ids") or []):
                ins.question_ids.append(q.get("question_id"))
                if q.get("rule_id"):
                    ins.rule_ids.append(q["rule_id"])
        el_rows = [r for r in rs if r.get("linked_element_id") == eid]
        ins.row_ids = [r.get("row_id") for r in el_rows]
        for r in el_rows:
            if r.get("rule_id") and r["rule_id"] not in ins.rule_ids:
                ins.rule_ids.append(r["rule_id"])

        if el_rows:
            statuses = {r.get("review_status") for r in el_rows}
            if statuses <= {"accepted", "edited"}:
                ins.status = "approved"
                ins.reasons.append("All linked revisions approved")
            elif any(r.get("risk_level") == "regulatory_high" and r.get("review_status") == "pending" for r in el_rows):
                ins.status = "review"
                ins.reasons.append("Regulated change awaiting review")
            else:
                ins.status = "proposed"
                ins.reasons.append("Proposed modification awaiting review")
        elif eid in lk:
            ins.status = "protected"
            ins.reasons.append(
                "Rejected change — locked" if is_explicit_lock(lk[eid].get("lock_reason")) else "Unchanged — protected"
            )
        else:
            unresolved = [q for q in qs if q.get("question_id") in ins.question_ids and q.get("question_id") not in res]
            if any(q.get("issue_type") == "conflict" for q in unresolved):
                ins.status = "conflict"
                ins.reasons.append("Unresolved conflict between email and artwork")
            elif unresolved:
                ins.status = "review"
                ins.reasons.append("Regulatory input required")
            elif eid in affected or ins.question_ids:
                ins.status = "proposed"
                ins.reasons.append("Affected by requested change")
            else:
                ins.reasons.append("Not affected by the request")
        out[eid] = ins
    return out


def session_stats(values: dict[str, Any], interrupt: dict[str, Any] | None) -> list[tuple[str, Any, str | None, str | None]]:
    els = elements(values)
    intents = values.get("email_intents") or []
    qs = questions(values)
    res = resolutions(values)
    rs = rows(values, interrupt)
    lk = locks(values, interrupt)
    unresolved_conflicts = sum(1 for q in qs if q.get("issue_type") == "conflict" and q.get("question_id") not in res)
    reg = sum(1 for q in qs if str(q.get("rule_id", "")).startswith("CPG_"))
    approved = sum(1 for r in rs if r.get("review_status") in ("accepted", "edited"))
    return [
        ("Artwork elements", len(els), "Detected on the pack", None),
        ("Requested changes", len(intents), "Atomic intents from email", "accent"),
        ("Regulatory findings", reg, "From CPG_01 – CPG_08", "warning" if reg else None),
        ("Open conflicts", unresolved_conflicts, f"{len(res)}/{len(qs)} questions answered" if qs else "No questions", "error" if unresolved_conflicts else None),
        ("Approved changes", approved, f"of {len(rs)} brief rows" if rs else "Brief not drafted", "success" if approved else None),
        ("Protected elements", len(lk), "Do-Not-Change manifest" if lk else "Computed after synthesis", None),
    ]


def is_hold(row: dict[str, Any]) -> bool:
    text = f"{row.get('new_value', '')}".lower()
    return any(k in text for k in ("hold", "tbd", "placeholder", "pending lab", "fpo")) or row.get("rule_id") in (
        "CPG_04_GTIN_HOLD",
        "CPG_05_NUTRITION_LOCK",
    )
