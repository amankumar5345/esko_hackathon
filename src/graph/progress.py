"""Derive workflow stage status from real graph state (no simulated progress).

Every status returned here is computed from the persisted LangGraph checkpoint
values, the active interrupt, the nodes LangGraph reports as `next`, recorded
failure events and (while streaming) the set of nodes currently executing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal

StageStatus = Literal["pending", "running", "completed", "awaiting", "failed", "skipped"]

PHASE_RANK: dict[str, int] = {
    "initialized": 0,
    "ingested": 1,
    "aligned_and_rippled": 2,
    "awaiting_qa": 3,
    "brief_drafted": 4,
    "awaiting_review": 5,
    "finalized": 6,
}

NODE_TO_STAGE: dict[str, tuple[str, ...]] = {
    "ingest_artwork": ("ingest",),
    "extract_email_intents": ("email",),
    "align_and_ripple": ("align", "ripple"),
    "human_qa_interrupt": ("clarify",),
    "synthesize_brief_and_locks": ("brief",),
    "hitl_brief_review": ("brief",),
    "finalize_and_export": ("brief",),
}

NODE_LABELS: dict[str, str] = {
    "ingest_artwork": "Artwork ingestion",
    "extract_email_intents": "Email intent extraction",
    "align_and_ripple": "Alignment & regulatory ripple rules",
    "human_qa_interrupt": "Human clarification",
    "synthesize_brief_and_locks": "Brief synthesis",
    "hitl_brief_review": "Row-by-row review",
    "finalize_and_export": "Finalize & export",
    "__interrupt__": "Paused for human input",
    "workflow": "Workflow",
}


@dataclass(frozen=True)
class Stage:
    key: str
    index: int
    title: str
    subtitle: str
    status: StageStatus
    detail: str


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _len(value: Any) -> int:
    return len(value) if value else 0


def phase_rank(values: dict[str, Any]) -> int:
    return PHASE_RANK.get(str(values.get("phase") or "initialized"), 0)


def derive_stages(
    values: dict[str, Any],
    interrupt_stage: str | None = None,
    pending_nodes: Iterable[str] = (),
    failed_node: str | None = None,
    running_nodes: Iterable[str] = (),
) -> list[Stage]:
    """Return the six workflow stages with statuses derived from real state."""
    rank = phase_rank(values)
    running_stages = {s for n in running_nodes for s in NODE_TO_STAGE.get(n, ())}
    pending_stages = {s for n in pending_nodes for s in NODE_TO_STAGE.get(n, ())}
    failed_stages = set(NODE_TO_STAGE.get(failed_node or "", ()))

    inventory = values.get("inventory")
    elements = _get(inventory, "elements", []) or []
    intents = values.get("email_intents") or []
    questions = values.get("open_questions") or []
    resolutions = values.get("user_resolutions") or []
    rows = values.get("draft_rows") or []
    affected = values.get("affected_element_ids") or []
    matches = values.get("alignment_matches") or []

    conflicts = sum(1 for q in questions if _get(q, "issue_type") == "conflict")
    rule_hits = sum(1 for q in questions if str(_get(q, "rule_id", "")).startswith("CPG_"))
    align_hits = sum(1 for q in questions if str(_get(q, "rule_id", "")).startswith("ALIGN_"))

    done = {
        "ingest": inventory is not None,
        "email": rank >= PHASE_RANK["aligned_and_rippled"] or bool(intents),
        "align": rank >= PHASE_RANK["aligned_and_rippled"],
        "ripple": rank >= PHASE_RANK["aligned_and_rippled"],
        "clarify": bool(resolutions),
        "brief": bool(values.get("finalized")) and values.get("export_bundle") is not None,
    }

    def status_for(key: str) -> StageStatus:
        if key in running_stages:
            return "running"
        if key in failed_stages and not done[key]:
            return "failed"
        if key == "clarify":
            if interrupt_stage == "qa_resolution":
                return "awaiting"
            if done["clarify"]:
                return "completed"
            if rank >= PHASE_RANK["brief_drafted"] and not questions:
                return "skipped"
            return "pending"
        if key == "brief":
            if done["brief"]:
                return "completed"
            if interrupt_stage == "brief_review":
                return "awaiting"
            return "pending"
        if done[key]:
            return "completed"
        return "pending"

    page_count = _get(inventory, "page_count", 0) or 0
    answered = _len(resolutions)
    pending_rows = sum(1 for r in rows if _get(r, "review_status") == "pending")

    details = {
        "ingest": (
            f"{len(elements)} elements · {page_count} page(s)" if inventory is not None else "PDF vector text + vision"
        ),
        "email": f"{_len(intents)} change intent(s)" if done["email"] else "Atomic intents with line provenance",
        "align": (
            f"{_len(matches)} alignment(s) · {align_hits} premise issue(s)"
            if done["align"]
            else "Email ↔ artwork cross-check"
        ),
        "ripple": (
            f"{rule_hits} rule finding(s) · {_len(affected)} affected element(s) · {conflicts} conflict(s)"
            if done["ripple"]
            else "CPG_01 – CPG_08 deterministic rules"
        ),
        "clarify": (
            f"{answered}/{_len(questions)} answered"
            if questions
            else ("No questions needed" if rank >= PHASE_RANK["brief_drafted"] else "Interrupt 1")
        ),
        "brief": (
            "Exported PDF · CSV · Markdown"
            if done["brief"]
            else (f"{_len(rows)} row(s) · {pending_rows} pending" if rows else "Interrupt 2 · export")
        ),
    }

    meta = [
        ("ingest", "Artwork ingestion", "Parallel branch A"),
        ("email", "Email intent extraction", "Parallel branch B"),
        ("align", "Cross-modal alignment", "Email vs artwork"),
        ("ripple", "Regulatory ripple analysis", "Deterministic rules"),
        ("clarify", "Human clarification", "Interrupt 1"),
        ("brief", "Brief review & export", "Interrupt 2"),
    ]
    stages = []
    for idx, (key, title, subtitle) in enumerate(meta, start=1):
        st = status_for(key)
        if st == "pending" and key in pending_stages and not running_stages:
            subtitle = f"{subtitle} · queued"
        stages.append(Stage(key, idx, title, subtitle, st, details[key]))
    return stages


def session_status(
    values: dict[str, Any],
    interrupt_stage: str | None,
    pending_nodes: Iterable[str] = (),
    failed: bool = False,
) -> tuple[str, str]:
    """Return (status_key, human label) for the session as a whole."""
    if not values:
        return "empty", "Not started"
    if values.get("finalized") and values.get("export_bundle") is not None:
        return "finalized", "Finalized"
    if failed:
        return "failed", "Needs retry"
    if interrupt_stage == "qa_resolution":
        return "qa", "Awaiting clarification"
    if interrupt_stage == "brief_review":
        return "review", "Awaiting review"
    if tuple(pending_nodes):
        return "interrupted", "Interrupted — resume available"
    return "processing", "Processing"
