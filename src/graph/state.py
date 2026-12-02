from __future__ import annotations

import operator
from typing import Annotated, Literal, Optional, TypedDict

from pydantic import BaseModel, Field

from src.schemas import (
    AlignmentMatch,
    ArtworkInventory,
    DoNotChangeItem,
    EmailChangeIntent,
    ExportBundle,
    OpenQuestion,
    RevisionBriefRow,
    RowReviewDecision,
    UserResolution,
)

GraphPhase = Literal[
    "initialized",
    "ingested",
    "aligned_and_rippled",
    "awaiting_qa",
    "brief_drafted",
    "awaiting_review",
    "finalized",
]


# ---------------------------------------------------------------------------
# Typed Interrupt Payloads (Shared Contract Between LangGraph & Streamlit UI)
# ---------------------------------------------------------------------------


class QAInterruptPayload(BaseModel):
    """Payload surfaced when the graph pauses at Interrupt 1 (human_qa_interrupt)."""

    stage: Literal["qa_resolution"] = "qa_resolution"
    questions: list[OpenQuestion]
    summary_message: str


class QAResumeInput(BaseModel):
    """Resume payload passed into Command(resume=...) to complete Interrupt 1."""

    resolutions: list[UserResolution]


class ReviewInterruptPayload(BaseModel):
    """Payload surfaced when the graph pauses at Interrupt 2 (hitl_brief_review)."""

    stage: Literal["brief_review"] = "brief_review"
    rows: list[RevisionBriefRow]
    do_not_change: list[DoNotChangeItem]
    pending_count: int


class ReviewResumeInput(BaseModel):
    """Resume payload passed into Command(resume=...) to apply row decisions."""

    decisions: list[RowReviewDecision] = Field(default_factory=list)
    finalize_now: bool = False


# ---------------------------------------------------------------------------
# LangGraph State Definition
# ---------------------------------------------------------------------------


class BriefGraphState(TypedDict):
    """
    Shared state across the 6-stage packaging revision pipeline.

    Parallel fan-out note:
    - `ingest_artwork` writes ONLY `inventory` (plus appends to `audit_log` / `errors`).
    - `extract_email_intents` writes ONLY `email_intents` (plus appends to `audit_log` / `errors`).
    - Reducer-annotated fields (`audit_log`, `errors`) safely merge concurrent branch updates.
    """

    # Inputs
    run_id: str
    artwork_path: str
    email_text: str
    # True for the offline demo: every node must avoid external AI calls.
    offline_mode: bool

    # Stage 1 & 2 (written by parallel ingestion branches)
    inventory: Optional[ArtworkInventory]
    email_intents: list[EmailChangeIntent]

    # Stage 3 & 4 (alignment + deterministic CPG ripple engine)
    alignment_matches: list[AlignmentMatch]
    open_questions: list[OpenQuestion]
    affected_element_ids: list[str]

    # Stage 5 (Interrupt 1 resolutions)
    user_resolutions: list[UserResolution]

    # Stage 6 (brief synthesis + Interrupt 2 HITL review + exports)
    draft_rows: list[RevisionBriefRow]
    do_not_change: list[DoNotChangeItem]
    finalized: bool
    export_bundle: Optional[ExportBundle]

    # Observability & lifecycle (append-only reducers for parallel safety)
    phase: GraphPhase
    audit_log: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]


def create_initial_state(
    run_id: str,
    artwork_path: str,
    email_text: str,
    offline_mode: bool = False,
) -> BriefGraphState:
    """Construct a clean initial state dict for graph.invoke(..., config=...)."""
    return {
        "run_id": run_id,
        "artwork_path": artwork_path,
        "email_text": email_text,
        "offline_mode": offline_mode,
        "inventory": None,
        "email_intents": [],
        "alignment_matches": [],
        "open_questions": [],
        "affected_element_ids": [],
        "user_resolutions": [],
        "draft_rows": [],
        "do_not_change": [],
        "finalized": False,
        "export_bundle": None,
        "phase": "initialized",
        "audit_log": [f"Initialized run '{run_id}'."],
        "errors": [],
    }