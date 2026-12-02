from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from langgraph.types import interrupt

from src.config import settings
from src.errors import get_logger
from src.graph.state import (
    BriefGraphState,
    QAInterruptPayload,
    QAResumeInput,
    ReviewInterruptPayload,
    ReviewResumeInput,
)
from src.ingestion.artwork_parser import build_chat_model, parse_artwork
from src.ingestion.email_parser import parse_email_intents
from src.prompts import BRIEF_SYNTHESIS_SYSTEM_PROMPT
from src.schemas import (
    AlignmentMatch,
    ArtworkElement,
    ArtworkInventory,
    BriefSynthesisResult,
    DoNotChangeItem,
    EmailChangeIntent,
    ExportBundle,
    OpenQuestion,
    RevisionBriefRow,
    RowReviewDecision,
    UserResolution,
)

TModel = TypeVar("TModel", bound=BaseModel)
_LOG = get_logger("nodes")


# ---------------------------------------------------------------------------
# Checkpoint Hydration Helpers (Handles Pydantic or Raw Dict State Safely)
# ---------------------------------------------------------------------------


def _coerce_model(item: Any, model_cls: type[TModel]) -> TModel:
    if isinstance(item, model_cls):
        return item
    return model_cls.model_validate(item)


def _coerce_list(items: list[Any] | None, model_cls: type[TModel]) -> list[TModel]:
    if not items:
        return []
    return [_coerce_model(item, model_cls) for item in items]


# ---------------------------------------------------------------------------
# Stage 1 & 2: Parallel Ingestion Nodes
# ---------------------------------------------------------------------------


def ingest_artwork(state: BriefGraphState) -> dict[str, Any]:
    """
    Parallel Branch A: Parse artwork into structured ArtworkInventory + crops.
    If `inventory` was pre-injected (e.g., via CLI --mock-ingest), reuse it directly.
    """
    if state.get("inventory") is not None:
        inv = _coerce_model(state["inventory"], ArtworkInventory)
        return {
            "inventory": inv,
            "audit_log": [
                f"[ingest_artwork] Reused preloaded ArtworkInventory ({len(inv.elements)} elements)."
            ],
        }

    if state.get("offline_mode"):
        raise RuntimeError(
            "Offline mode requires a preloaded ArtworkInventory; refusing to call the vision model."
        )

    inventory = parse_artwork(
        artwork_path=state["artwork_path"],
        run_id=state["run_id"],
    )
    return {
        "inventory": inventory,
        "audit_log": [
            f"[ingest_artwork] Parsed '{inventory.product_name}' "
            f"({len(inventory.elements)} elements across {inventory.page_count} page(s))."
        ],
    }


def extract_email_intents(state: BriefGraphState) -> dict[str, Any]:
    """
    Parallel Branch B: Parse product team email into atomic EmailChangeIntent records.
    If `email_intents` were pre-injected, reuse them directly.
    """
    existing = _coerce_list(state.get("email_intents"), EmailChangeIntent)
    if existing:
        return {
            "email_intents": existing,
            "audit_log": [
                f"[extract_email_intents] Reused {len(existing)} preloaded email intents."
            ],
        }

    if state.get("offline_mode"):
        raise RuntimeError(
            "Offline mode requires preloaded email intents; refusing to call the language model."
        )

    result = parse_email_intents(state["email_text"])
    return {
        "email_intents": result.intents,
        "audit_log": [
            f"[extract_email_intents] Extracted {len(result.intents)} atomic change intent(s)."
        ],
    }


# ---------------------------------------------------------------------------
# Stage 3 & 4: Cross-Modal Alignment & Deterministic CPG Ripple Engine
# ---------------------------------------------------------------------------


def _fallback_align_and_ripple(
    inventory: ArtworkInventory,
    intents: list[EmailChangeIntent],
) -> tuple[list[AlignmentMatch], list[OpenQuestion], list[str]]:
    """
    Lightweight built-in fallback used ONLY while src/engine/aligner.py or
    src/engine/cpg_rules.py are still empty files. Once implemented, the real
    modules are picked up automatically with zero edits here.
    """
    matches: list[AlignmentMatch] = []
    questions: list[OpenQuestion] = []
    affected: set[str] = set()
    q_idx = 1

    category_map: dict[str, tuple[str, ...]] = {
        "weight_change": ("net_weight",),
        "oil_change": ("ingredients",),
        "sweetener_swap": ("ingredients", "flavor_claim", "visual_icon", "dietary_badge"),
        "ingredient_change": ("ingredients", "allergens"),
        "copy_change": ("marketing_copy",),
        "barcode_deferred": ("barcode",),
    }

    for intent in intents:
        cats = category_map.get(intent.change_type, ())
        matched_els = [el for el in inventory.elements if el.category in cats]
        matched_ids = [el.element_id for el in matched_els]
        affected.update(matched_ids)

        matches.append(
            AlignmentMatch(
                intent_id=intent.intent_id,
                matched_element_ids=matched_ids,
                status="exact_match" if matched_ids else "not_found_on_pack",
                notes="Fallback category match (install full aligner.py for deep diff).",
            )
        )

        if intent.change_type == "weight_change" and intent.numeric_new_g and inventory.serving_size_g:
            servings_els = inventory.get_by_category("servings")
            servings_ids = [el.element_id for el in servings_els]
            affected.update(servings_ids)
            new_servings = round(intent.numeric_new_g / inventory.serving_size_g, 2)
            questions.append(
                OpenQuestion(
                    question_id=f"Q{q_idx}",
                    rule_id="CPG_02_SERVINGS_MATH",
                    issue_type="confirm_derived",
                    topic="weight",
                    related_element_ids=servings_ids or matched_ids,
                    artwork_evidence=(
                        f"Serving size: {inventory.serving_size_g} g; "
                        f"declared servings: {inventory.declared_servings_per_pack}"
                    ),
                    email_evidence=intent.email_quote,
                    question_text=(
                        f"Moving to {intent.numeric_new_g:g} g changes servings per pack to "
                        f"{new_servings:g} (at {inventory.serving_size_g:g} g/serving). Confirm?"
                    ),
                    suggested_options=[
                        f"Yes, update to {new_servings:g} servings per pack",
                        "No, serving size is also changing",
                    ],
                )
            )
            q_idx += 1

        if intent.change_type in ("oil_change", "sweetener_swap"):
            nut_els = inventory.get_by_category("nutrition_table")
            nut_ids = [el.element_id for el in nut_els]
            affected.update(nut_ids)
            if not any(q.rule_id == "CPG_05_NUTRITION_LOCK" for q in questions):
                questions.append(
                    OpenQuestion(
                        question_id=f"Q{q_idx}",
                        rule_id="CPG_05_NUTRITION_LOCK",
                        issue_type="missing_data",
                        topic="recipe_nutrition",
                        related_element_ids=nut_ids,
                        artwork_evidence=(
                            nut_els[0].display_value() if nut_els else "Nutrition table on pack"
                        ),
                        email_evidence=intent.email_quote,
                        question_text=(
                            "Recipe changes invalidate current Nutrition Table figures. "
                            "Please provide lab-verified nutrition values or confirm placeholder hold."
                        ),
                        suggested_options=[
                            "Hold Nutrition Table pending lab report (mark TBD for agency)",
                            "Provide updated lab values now",
                        ],
                    )
                )
                q_idx += 1

        if intent.change_type == "barcode_deferred":
            questions.append(
                OpenQuestion(
                    question_id=f"Q{q_idx}",
                    rule_id="CPG_04_GTIN_HOLD",
                    issue_type="missing_data",
                    topic="barcode",
                    related_element_ids=matched_ids,
                    artwork_evidence=(
                        matched_els[0].display_value() if matched_els else "Current barcode on pack"
                    ),
                    email_evidence=intent.email_quote,
                    question_text="What placeholder convention should the agency use for the empty barcode box?",
                    suggested_options=[
                        "White quiet-zone box labeled 'HOLD — Insert GS1 Barcode'",
                        "Completely blank white box (FPO)",
                    ],
                )
            )
            q_idx += 1

    return matches, questions, sorted(affected)


def align_and_ripple(state: BriefGraphState) -> dict[str, Any]:
    """
    Join node after parallel ingestion:
    1. Aligns extracted email intents against every matching element on the pack.
    2. Executes deterministic CPG ripple rules (CPG_01 through CPG_08).
    """
    if state.get("inventory") is None:
        raise RuntimeError("align_and_ripple requires a populated ArtworkInventory.")

    inventory = _coerce_model(state["inventory"], ArtworkInventory)
    intents = _coerce_list(state.get("email_intents"), EmailChangeIntent)

    used_full_engine = False
    try:
        from src.engine.aligner import align_intents_to_inventory
        from src.engine.cpg_rules import run_cpg_ripple_rules

        alignment_matches, align_questions = align_intents_to_inventory(inventory, intents)
        ripple_questions, affected_ids = run_cpg_ripple_rules(
            inventory=inventory,
            intents=intents,
            alignment_matches=alignment_matches,
        )
        # Merge and re-number questions cleanly as Q1..Qn
        combined = align_questions + ripple_questions
        open_questions = [
            q.model_copy(update={"question_id": f"Q{idx}"})
            for idx, q in enumerate(combined, start=1)
        ]
        used_full_engine = True
    except ImportError:
        alignment_matches, open_questions, affected_ids = _fallback_align_and_ripple(
            inventory, intents
        )

    engine_tag = "full CPG engine" if used_full_engine else "built-in fallback engine"
    return {
        "alignment_matches": alignment_matches,
        "open_questions": open_questions,
        "affected_element_ids": affected_ids,
        "phase": "aligned_and_rippled",
        "audit_log": [
            f"[align_and_ripple] Completed via {engine_tag}: "
            f"{len(alignment_matches)} alignments, {len(open_questions)} open question(s), "
            f"{len(affected_ids)} affected element(s)."
        ],
    }


# ---------------------------------------------------------------------------
# Stage 5: Interrupt 1 — Human Q&A Resolution Gate
# ---------------------------------------------------------------------------


def human_qa_interrupt(state: BriefGraphState) -> dict[str, Any]:
    """
    Interrupt 1: Pauses graph execution until the brand manager resolves conflicts
    and missing regulated inputs. Zero side effects occur before `interrupt()`.
    """
    questions = _coerce_list(state.get("open_questions"), OpenQuestion)
    payload = QAInterruptPayload(
        questions=questions,
        summary_message=(
            f"Found {len(questions)} item(s) requiring brand manager confirmation "
            "before drafting the agency revision brief."
        ),
    )

    # Graph suspends here; Command(resume=...) injects the user's answers into `raw_resume`
    raw_resume = interrupt(payload.model_dump())

    if isinstance(raw_resume, QAResumeInput):
        resolutions = raw_resume.resolutions
    elif isinstance(raw_resume, dict) and "resolutions" in raw_resume:
        resolutions = QAResumeInput.model_validate(raw_resume).resolutions
    elif isinstance(raw_resume, list):
        resolutions = _coerce_list(raw_resume, UserResolution)
    else:
        raise ValueError(
            "Invalid Q&A resume payload. Expected QAResumeInput dict or list of UserResolution items."
        )

    return {
        "user_resolutions": resolutions,
        "phase": "awaiting_qa",
        "audit_log": [
            f"[human_qa_interrupt] Received {len(resolutions)} brand manager resolution(s)."
        ],
    }


# ---------------------------------------------------------------------------
# Stage 6A: Brief Synthesis & Grounded Do-Not-Change Computation
# ---------------------------------------------------------------------------


def _build_do_not_change_manifest(
    inventory: ArtworkInventory,
    draft_rows: list[RevisionBriefRow],
    resolutions: list[UserResolution],
    questions: list[OpenQuestion],
) -> list[DoNotChangeItem]:
    """
    Deterministically compute the 'Do Not Change' manifest as:
    (All ArtworkInventory elements) MINUS (Elements actively edited in draft_rows).
    Explicitly annotates elements kept unchanged by a Q&A decision.
    """
    edited_ids = {
        row.linked_element_id for row in draft_rows if row.linked_element_id
    }

    # Map elements explicitly excluded during Q&A (apply_change=False)
    q_by_id = {q.question_id: q for q in questions}
    qa_excluded_reasons: dict[str, str] = {}
    for res in resolutions:
        if not res.apply_change and res.question_id in q_by_id:
            for el_id in q_by_id[res.question_id].related_element_ids:
                qa_excluded_reasons[el_id] = (
                    f"Explicitly kept unchanged per User Answer ({res.question_id}): {res.answer}"
                )

    locked: list[DoNotChangeItem] = []
    for el in inventory.elements:
        if el.element_id in edited_ids:
            continue
        reason = qa_excluded_reasons.get(
            el.element_id,
            "Untouched on pack — not affected by email or CPG ripple changes.",
        )
        locked.append(
            DoNotChangeItem(
                element_id=el.element_id,
                panel=el.panel,
                category=el.category,
                current_value=el.display_value(),
                description=f"{el.location_label}: preserve exact {el.category.replace('_', ' ')}",
                lock_reason=reason,
            )
        )
    return locked


def _attach_element_crops(
    rows: list[RevisionBriefRow],
    inventory: ArtworkInventory,
) -> list[RevisionBriefRow]:
    """Copy Pillow crop_path and crop_b64 from the linked ArtworkElement onto each brief row."""
    enriched: list[RevisionBriefRow] = []
    for idx, row in enumerate(rows, start=1):
        row_id = row.row_id.strip() or f"row_{idx:02d}"
        el: ArtworkElement | None = (
            inventory.get_by_id(row.linked_element_id) if row.linked_element_id else None
        )
        updates: dict[str, Any] = {"row_id": row_id}
        if el is not None:
            updates["crop_path"] = el.crop_path
            updates["crop_b64"] = el.crop_b64
        enriched.append(row.model_copy(update=updates))
    return enriched


# Rules whose answer replaces the linked row's new value outright
_VALUE_DECIDING_RULES = {"CPG_04_GTIN_HOLD", "CPG_08_COPY_FIT", "CPG_01_WEIGHT_MULTI"}
# Rules whose answer describes the pack as a whole rather than the referenced element
_STANDALONE_RULES = {"CPG_03_PACK_DIELINE"}


def _deterministic_brief_fallback(
    inventory: ArtworkInventory,
    intents: list[EmailChangeIntent],
    matches: list[AlignmentMatch],
    questions: list[OpenQuestion],
    resolutions: list[UserResolution],
) -> list[RevisionBriefRow]:
    """
    Deterministic fallback synthesizer used if LLM API is unavailable or disabled
    (e.g., offline CLI smoke tests). Guarantees valid 6-column rows with provenance.
    """
    rows: list[RevisionBriefRow] = []
    match_by_intent = {m.intent_id: m for m in matches}
    res_by_qid = {r.question_id: r for r in resolutions}
    row_counter = 1

    # 1. Direct email intents mapped to each matched artwork element
    for intent in intents:
        m = match_by_intent.get(intent.intent_id)
        el_ids = m.matched_element_ids if m else []
        source_str = (
            f'Email (Line {intent.email_line_number or "?"}): "{intent.email_quote}"'
        )
        risk = (
            "copy_low"
            if intent.change_type == "copy_change"
            else "regulatory_high"
        )

        if not el_ids:
            rows.append(
                RevisionBriefRow(
                    row_id=f"row_{row_counter:02d}",
                    element=intent.change_type.replace("_", " ").title(),
                    current_value=intent.old_value_mentioned or "Verify on artwork",
                    new_value=intent.new_value_mentioned or intent.summary,
                    location_on_artwork="Check full pack",
                    reason_for_change=intent.summary,
                    source=source_str,
                    derivation_type="direct_email",
                    risk_level=risk,
                )
            )
            row_counter += 1
            continue

        for el_id in el_ids:
            el = inventory.get_by_id(el_id)
            if el is None:
                continue
            new_val = intent.new_value_mentioned or intent.summary
            if intent.change_type == "barcode_deferred":
                new_val = "Remove current barcode; leave white placeholder box for GS1 barcode"
            rows.append(
                RevisionBriefRow(
                    row_id=f"row_{row_counter:02d}",
                    element=f"{el.category.replace('_', ' ').title()} ({el.panel.title()})",
                    current_value=el.display_value(),
                    new_value=new_val,
                    location_on_artwork=el.location_label,
                    reason_for_change=intent.summary,
                    source=source_str,
                    linked_element_id=el.element_id,
                    derivation_type="direct_email",
                    risk_level=risk,
                )
            )
            row_counter += 1

    # 2. User-resolved ripple questions (servings, nutrition hold, barcode convention, etc.)
    existing_el_ids = {r.linked_element_id for r in rows if r.linked_element_id}
    for q in questions:
        res = res_by_qid.get(q.question_id)
        if not res or not res.apply_change:
            continue

        target_id = q.related_element_ids[0] if q.related_element_ids else None

        # Structural decisions (dieline) are not an edit of the element they reference:
        # emit a standalone row instead of hijacking that element's change row.
        if q.rule_id in _STANDALONE_RULES:
            rows.append(
                RevisionBriefRow(
                    row_id=f"row_{row_counter:02d}",
                    element="Pack structure / dieline",
                    current_value=q.artwork_evidence,
                    new_value=res.answer,
                    location_on_artwork="Whole pack (structural dieline)",
                    reason_for_change=f"Resolved via {q.rule_id}: {q.question_text}",
                    source=f"User Answer ({q.question_id}): {res.answer}",
                    rule_id=q.rule_id,
                    derivation_type="user_resolved",
                    risk_level="brand_medium",
                )
            )
            row_counter += 1
            continue

        # Update an existing row (e.g., barcode placeholder) instead of duplicating it
        if target_id and target_id in existing_el_ids:
            for idx, existing_row in enumerate(rows):
                if existing_row.linked_element_id == target_id:
                    if q.rule_id in _VALUE_DECIDING_RULES or q.rule_id.startswith("ALIGN_"):
                        # The answer *is* the new value (placeholder convention, corrected premise, copy wording)
                        merged_value = res.answer
                    else:
                        # Additional ripple requirement (e.g. QUID %): keep the original instruction too
                        merged_value = f"{existing_row.new_value}; {res.answer}"
                    rows[idx] = existing_row.model_copy(
                        update={
                            "new_value": merged_value,
                            "source": (
                                f"{existing_row.source} | User Answer ({q.question_id}): {res.answer}"
                            ),
                            "derivation_type": "user_resolved",
                            "rule_id": existing_row.rule_id or q.rule_id,
                        }
                    )
                    break
            continue

        el = inventory.get_by_id(target_id) if target_id else None
        rows.append(
            RevisionBriefRow(
                row_id=f"row_{row_counter:02d}",
                element=(
                    el.category.replace("_", " ").title()
                    if el
                    else q.topic.replace("_", " ").title()
                ),
                current_value=el.display_value() if el else q.artwork_evidence,
                new_value=res.answer,
                location_on_artwork=el.location_label if el else "Confirm panel placement",
                reason_for_change=f"Resolved via {q.rule_id}: {q.question_text}",
                source=f"User Answer ({q.question_id}): {res.answer}",
                linked_element_id=el.element_id if el else None,
                rule_id=q.rule_id,
                derivation_type=(
                    "auto_derived" if q.issue_type == "confirm_derived" else "user_resolved"
                ),
                risk_level="regulatory_high" if q.topic in ("weight", "recipe_nutrition", "barcode") else "brand_medium",
            )
        )
        row_counter += 1

    return rows


def synthesize_brief_and_locks(state: BriefGraphState) -> dict[str, Any]:
    """
    Synthesize the 6-column RevisionBriefRow list and compute the grounded
    Do-Not-Change manifest from untouched ArtworkInventory elements.
    """
    if state.get("inventory") is None:
        raise RuntimeError("synthesize_brief_and_locks requires a populated ArtworkInventory.")

    inventory = _coerce_model(state["inventory"], ArtworkInventory)
    intents = _coerce_list(state.get("email_intents"), EmailChangeIntent)
    matches = _coerce_list(state.get("alignment_matches"), AlignmentMatch)
    questions = _coerce_list(state.get("open_questions"), OpenQuestion)
    resolutions = _coerce_list(state.get("user_resolutions"), UserResolution)

    # Compact inventory JSON (strip base64 thumbnails before sending to LLM!)
    inventory_for_llm = inventory.model_copy(
        update={
            "elements": [
                el.model_copy(update={"crop_b64": None}) for el in inventory.elements
            ]
        }
    )

    used_llm = False
    fallback_note = ""
    if state.get("offline_mode") or settings.demo_cache_mode:
        draft_rows = _deterministic_brief_fallback(
            inventory, intents, matches, questions, resolutions
        )
        fallback_note = " (offline mode: no AI calls)"
    else:
        try:
            llm = build_chat_model(settings.vision_model).with_structured_output(
                BriefSynthesisResult
            )
            prompt_payload = {
                "artwork_inventory": inventory_for_llm.model_dump(exclude_none=True),
                "email_intents": [i.model_dump(exclude_none=True) for i in intents],
                "alignment_matches": [m.model_dump(exclude_none=True) for m in matches],
                "open_questions": [q.model_dump(exclude_none=True) for q in questions],
                "user_resolutions": [r.model_dump(exclude_none=True) for r in resolutions],
            }
            result: BriefSynthesisResult = llm.invoke(
                [
                    SystemMessage(content=BRIEF_SYNTHESIS_SYSTEM_PROMPT),
                    HumanMessage(
                        content=(
                            "Produce the complete RevisionBriefRow list from the following "
                            "grounded packaging state:\n\n"
                            f"{json.dumps(prompt_payload, indent=2)}"
                        )
                    ),
                ]
            )
            draft_rows = result.rows
            used_llm = True
        except Exception as exc:
            # Never hide the failure: log it and record the fallback in the audit trail.
            _LOG.warning(
                "LLM brief synthesis failed (%s); using deterministic synthesizer.",
                type(exc).__name__,
            )
            draft_rows = _deterministic_brief_fallback(
                inventory, intents, matches, questions, resolutions
            )
            fallback_note = f" (LLM unavailable: {type(exc).__name__})"

    draft_rows = _attach_element_crops(draft_rows, inventory)
    do_not_change = _build_do_not_change_manifest(
        inventory, draft_rows, resolutions, questions
    )

    mode_label = "LLM synthesizer" if used_llm else "deterministic synthesizer"
    return {
        "draft_rows": draft_rows,
        "do_not_change": do_not_change,
        "phase": "brief_drafted",
        "audit_log": [
            f"[synthesize_brief_and_locks] Generated {len(draft_rows)} brief row(s) "
            f"and locked {len(do_not_change)} Do-Not-Change element(s) via {mode_label}{fallback_note}."
        ],
    }


# ---------------------------------------------------------------------------
# Stage 6B: Interrupt 2 — Row-by-Row HITL Review Gate
# ---------------------------------------------------------------------------


def hitl_brief_review(state: BriefGraphState) -> dict[str, Any]:
    """
    Interrupt 2: Pauses for brand manager row-by-row Accept / Edit / Reject review.
    Rejected rows are removed from `draft_rows` and automatically locked inside
    `do_not_change` with explicit reviewer rationale.
    """
    current_rows = _coerce_list(state.get("draft_rows"), RevisionBriefRow)
    current_locks = _coerce_list(state.get("do_not_change"), DoNotChangeItem)
    pending_count = sum(1 for r in current_rows if r.review_status == "pending")

    payload = ReviewInterruptPayload(
        rows=current_rows,
        do_not_change=current_locks,
        pending_count=pending_count,
    )

    # Graph suspends here; Command(resume=...) supplies ReviewResumeInput
    raw_review = interrupt(payload.model_dump())
    review_input = _coerce_model(raw_review, ReviewResumeInput)

    decision_map: dict[str, RowReviewDecision] = {
        dec.row_id: dec for dec in review_input.decisions
    }

    updated_rows: list[RevisionBriefRow] = []
    updated_locks: list[DoNotChangeItem] = list(current_locks)
    locked_ids = {item.element_id for item in updated_locks}
    rejected_count = 0
    edited_count = 0
    accepted_count = 0
    rejected_rows: list[tuple[RevisionBriefRow, RowReviewDecision]] = []
    inventory = (
        _coerce_model(state["inventory"], ArtworkInventory)
        if state.get("inventory") is not None
        else None
    )

    for row in current_rows:
        dec = decision_map.get(row.row_id)
        if dec is None:
            updated_rows.append(row)
            continue

        if dec.action == "reject":
            rejected_count += 1
            rejected_rows.append((row, dec))
            continue

        if dec.action == "edit":
            edited_count += 1
            updates: dict[str, Any] = {
                "review_status": "edited",
                "reviewer_note": dec.note,
            }
            if dec.edited_new_value:
                updates["new_value"] = dec.edited_new_value
            if dec.edited_location:
                updates["location_on_artwork"] = dec.edited_location
            if dec.edited_reason:
                updates["reason_for_change"] = dec.edited_reason
            updated_rows.append(row.model_copy(update=updates))
            continue

        # action == "accept"
        accepted_count += 1
        updated_rows.append(
            row.model_copy(
                update={
                    "review_status": "accepted",
                    "reviewer_note": dec.note or row.reviewer_note,
                }
            )
        )

    # Reject -> Do-Not-Change sync. Resolved after the loop so we know whether another
    # still-active row edits the same artwork element (e.g. ingredients touched by both
    # the oil and the sweetener change). In that case only the rejected change is locked
    # out; the element itself is not frozen, which would contradict the active row.
    active_element_ids = {r.linked_element_id for r in updated_rows if r.linked_element_id}
    for row, dec in rejected_rows:
        reviewer_reason = dec.note or "Brand manager excluded change"
        el = (
            inventory.get_by_id(row.linked_element_id)
            if inventory is not None and row.linked_element_id
            else None
        )
        panel = el.panel if el is not None else row.location_on_artwork
        category = el.category if el is not None else row.element
        shares_active_element = bool(
            row.linked_element_id and row.linked_element_id in active_element_ids
        )
        if shares_active_element:
            lock_id = f"{row.linked_element_id}::{row.row_id}"
            description = (
                f"Do not apply rejected change '{row.new_value}' ({row.location_on_artwork}); "
                "other approved edits to this element still apply"
            )
            lock_reason = (
                f"Explicitly rejected during HITL review (change only): {reviewer_reason}"
            )
        else:
            lock_id = row.linked_element_id or row.row_id
            description = f"Keep as '{row.current_value}' ({row.location_on_artwork})"
            lock_reason = f"Explicitly rejected during HITL review: {reviewer_reason}"

        if lock_id in locked_ids:
            # Element was already locked as untouched: upgrade it to an explicit rejection.
            updated_locks = [
                item.model_copy(update={"lock_reason": lock_reason, "description": description})
                if item.element_id == lock_id
                else item
                for item in updated_locks
            ]
            continue
        updated_locks.append(
            DoNotChangeItem(
                element_id=lock_id,
                panel=panel,
                category=category,
                current_value=row.current_value,
                description=description,
                lock_reason=lock_reason,
            )
        )
        locked_ids.add(lock_id)

    all_decided = all(r.review_status in ("accepted", "edited") for r in updated_rows)
    finalized = bool(review_input.finalize_now and all_decided)

    return {
        "draft_rows": updated_rows,
        "do_not_change": updated_locks,
        "finalized": finalized,
        "phase": "finalized" if finalized else "awaiting_review",
        "audit_log": [
            f"[hitl_brief_review] Applied decisions — accepted={accepted_count}, "
            f"edited={edited_count}, rejected={rejected_count}, finalized={finalized}."
        ],
    }


# ---------------------------------------------------------------------------
# Stage 6C: Finalize & Export Deliverable Bundle
# ---------------------------------------------------------------------------


def _fallback_export_brief(
    run_id: str,
    product_name: str,
    rows: list[RevisionBriefRow],
    do_not_change: list[DoNotChangeItem],
) -> ExportBundle:
    """Clean built-in Markdown + CSV exporter used until src/export/brief_exporter.py is built."""
    settings.ensure_directories()
    safe_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", run_id).strip("_") or "brief"
    md_path = settings.exports_dir / f"{safe_id}_revision_brief.md"
    csv_path = settings.exports_dir / f"{safe_id}_revision_brief.csv"

    # 1. Write 6-column CSV
    fieldnames = [
        "Element",
        "Current value on artwork",
        "New value",
        "Location on artwork",
        "Reason for change",
        "Source",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.to_brief_dict())

    # 2. Write Markdown agency brief + Do Not Change manifest
    def _esc(val: str) -> str:
        return val.replace("|", "\\|").replace("\n", " ")

    md_lines = [
        f"# Packaging Artwork Revision Brief — {product_name}",
        f"**Run ID:** `{run_id}`  |  **Approved Changes:** {len(rows)}  |  **Locked Elements:** {len(do_not_change)}",
        "",
        "## 1. Approved Artwork Changes",
        "",
        "| Element | Current value on artwork | New value | Location on artwork | Reason for change | Source |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in rows:
        d = row.to_brief_dict()
        md_lines.append(
            f"| {_esc(d['Element'])} | {_esc(d['Current value on artwork'])} | "
            f"{_esc(d['New value'])} | {_esc(d['Location on artwork'])} | "
            f"{_esc(d['Reason for change'])} | {_esc(d['Source'])} |"
        )

    md_lines.extend(["", "## 2. Elements the Designer Must NOT Change", ""])
    for item in do_not_change:
        md_lines.append(
            f"- **[{item.panel.upper()}] {item.category}** (`{item.element_id}`): "
            f"Keep `{item.current_value}` — *{item.lock_reason}*"
        )

    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return ExportBundle(markdown_path=str(md_path), csv_path=str(csv_path), pdf_path=None)


def finalize_and_export(state: BriefGraphState) -> dict[str, Any]:
    """Terminal node: Writes the approved 6-column agency brief and Do-Not-Change manifest."""
    inventory = _coerce_model(state["inventory"], ArtworkInventory)
    rows = _coerce_list(state.get("draft_rows"), RevisionBriefRow)
    do_not_change = _coerce_list(state.get("do_not_change"), DoNotChangeItem)

    try:
        from src.export.brief_exporter import export_agency_brief

        bundle = export_agency_brief(
            run_id=state["run_id"],
            inventory=inventory,
            rows=rows,
            do_not_change=do_not_change,
        )
    except ImportError:
        bundle = _fallback_export_brief(
            run_id=state["run_id"],
            product_name=inventory.product_name,
            rows=rows,
            do_not_change=do_not_change,
        )

    return {
        "finalized": True,
        "export_bundle": bundle,
        "phase": "finalized",
        "audit_log": [
            f"[finalize_and_export] Exported brief -> MD: {bundle.markdown_path} | CSV: {bundle.csv_path}"
        ],
    }