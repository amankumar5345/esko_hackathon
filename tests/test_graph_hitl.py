from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterator

import pytest

import src.config as config_module
import src.graph.nodes as nodes_module
import src.graph.workflow as workflow_module
from src.graph.state import QAResumeInput, ReviewResumeInput
from src.graph.workflow import (
    compile_brief_graph,
    extract_interrupt_payload,
    resume_brief_run,
    start_brief_run,
    thread_config,
)
from src.schemas import (
    ArtworkElement,
    ArtworkInventory,
    EmailChangeIntent,
    RowReviewDecision,
    UserResolution,
)


# ---------------------------------------------------------------------------
# Fixtures & Helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Replace the frozen Settings singleton with a tmp_path-backed copy running in
    deterministic offline mode (zero LLM calls, zero writes to repo storage/).
    """
    test_settings = config_module.settings.model_copy(
        update={
            "storage_dir": tmp_path / "storage",
            "crops_dir": tmp_path / "storage" / "crops",
            "exports_dir": tmp_path / "storage" / "exports",
            "sqlite_db_path": tmp_path / "storage" / "test_brief_state.sqlite",
            "demo_cache_mode": True,
        }
    )
    test_settings.ensure_directories()

    monkeypatch.setattr(config_module, "settings", test_settings)
    monkeypatch.setattr(nodes_module, "settings", test_settings)
    monkeypatch.setattr(workflow_module, "settings", test_settings)
    return test_settings


def _close_sqlite_checkpointer(graph) -> None:
    """Explicitly release SQLite file handles to avoid Windows file locks."""
    checkpointer = getattr(graph, "checkpointer", None)
    conn = getattr(checkpointer, "conn", None)
    if conn is not None:
        conn.close()


@pytest.fixture()
def graph_factory(isolated_settings) -> Iterator:
    """Factory that tracks every compiled graph and closes its SQLite conn on teardown."""
    created_graphs = []

    def _make(use_sqlite: bool = True, db_path: Path | None = None):
        target_db = db_path or isolated_settings.sqlite_db_path
        graph = compile_brief_graph(use_sqlite=use_sqlite, db_path=target_db)
        created_graphs.append(graph)
        return graph

    yield _make

    for g in created_graphs:
        _close_sqlite_checkpointer(g)


def _berry_crunch_fixture() -> tuple[ArtworkInventory, list[EmailChangeIntent]]:
    inventory = ArtworkInventory(
        product_name="Dancing Fish Berry Crunch Granola",
        source_file="berry_crunch_480g.pdf",
        page_count=1,
        net_weight_g=480.0,
        serving_size_g=40.0,
        declared_servings_per_pack=12.0,
        ingredients_raw=(
            "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, "
            "Wildflower Honey (9%), Freeze-Dried Berries (8%), Pumpkin Seeds, Sea Salt."
        ),
        elements=[
            ArtworkElement(
                element_id="el_fop_weight_01",
                category="net_weight",
                panel="front",
                location_label="Front panel, bottom-left",
                exact_text="480 g e",
            ),
            ArtworkElement(
                element_id="el_bop_weight_02",
                category="net_weight",
                panel="back",
                location_label="Back panel, bottom-right",
                exact_text="Net Weight: 480 g",
            ),
            ArtworkElement(
                element_id="el_bop_servings_01",
                category="servings",
                panel="back",
                location_label="Back panel, top of Nutrition Table",
                exact_text="12 servings per pack (Serving size: 40 g)",
            ),
            ArtworkElement(
                element_id="el_bop_ingredients_01",
                category="ingredients",
                panel="back",
                location_label="Back panel, left column",
                exact_text=(
                    "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, "
                    "Wildflower Honey (9%), Freeze-Dried Berries (8%), Pumpkin Seeds, Sea Salt."
                ),
            ),
            ArtworkElement(
                element_id="el_bop_nutrition_01",
                category="nutrition_table",
                panel="back",
                location_label="Back panel, right column",
                exact_text="Energy 452 kcal | Fat 17.4 g | Sat Fat 2.1 g | Sugars 14.8 g per 100 g",
            ),
            ArtworkElement(
                element_id="el_fop_copy_01",
                category="marketing_copy",
                panel="front",
                location_label="Front panel, center banner",
                exact_text="Start tapping, swishing & shaking your tail fins!",
            ),
            ArtworkElement(
                element_id="el_fop_badge_veg_01",
                category="dietary_badge",
                panel="front",
                location_label="Front panel, top-right",
                exact_text="Suitable for Vegetarians",
                visual_description="Green leaf vegetarian badge",
            ),
            ArtworkElement(
                element_id="el_bop_barcode_01",
                category="barcode",
                panel="back",
                location_label="Back panel, bottom-left quiet zone",
                exact_text="5060123456789",
                visual_description="EAN-13 barcode",
            ),
            ArtworkElement(
                element_id="el_fop_logo_01",
                category="brand_asset",
                panel="front",
                location_label="Front panel, top-center",
                exact_text="Dancing Fish Granola Co.",
                visual_description="Dancing fish emblem and wordmark",
            ),
            ArtworkElement(
                element_id="el_bop_storage_01",
                category="legal_storage",
                panel="back",
                location_label="Back panel, footer",
                exact_text="Store in a cool, dry place.",
            ),
        ],
    )

    intents = [
        EmailChangeIntent(
            intent_id="intent_01",
            change_type="weight_change",
            summary="Move pack net weight from 480 g to 600 g.",
            old_value_mentioned="480 g",
            new_value_mentioned="600 g",
            numeric_old_g=480.0,
            numeric_new_g=600.0,
            status="confirmed",
            email_quote="Hi team, we are moving Berry Crunch from 480 g to 600 g from the next production run.",
            email_line_number=1,
        ),
        EmailChangeIntent(
            intent_id="intent_02",
            change_type="oil_change",
            summary="Simplify oil to sunflower oil only.",
            old_value_mentioned="oil blend",
            new_value_mentioned="sunflower oil only",
            status="partial_spec",
            email_quote="We are also simplifying the recipe: the oil is now sunflower oil only, and we are replacing the honey with date syrup.",
            email_line_number=2,
        ),
        EmailChangeIntent(
            intent_id="intent_03",
            change_type="sweetener_swap",
            summary="Replace honey with date syrup.",
            old_value_mentioned="honey",
            new_value_mentioned="date syrup",
            status="partial_spec",
            email_quote="We are also simplifying the recipe: the oil is now sunflower oil only, and we are replacing the honey with date syrup.",
            email_line_number=2,
        ),
        EmailChangeIntent(
            intent_id="intent_04",
            change_type="copy_change",
            summary="Replace front marketing tagline.",
            old_value_mentioned="Start tapping, swishing & shaking your tail fins!",
            new_value_mentioned="Berry good mornings start with a splash of crunch",
            status="confirmed",
            email_quote='Please remove the line "Start tapping, swishing & shaking your tail fins!" as marketing is replacing it with new copy "Berry good mornings start with a splash of crunch".',
            email_line_number=3,
        ),
        EmailChangeIntent(
            intent_id="intent_05",
            change_type="barcode_deferred",
            summary="Remove current barcode and hold empty for GS1.",
            old_value_mentioned="current barcode",
            new_value_mentioned="Leave empty for GS1 barcode arriving next week",
            status="deferred_placeholder",
            email_quote="The new barcode is coming from the GS1 team next week, so leave that empty for now.",
            email_line_number=4,
        ),
    ]
    return inventory, intents


def _build_qa_answers(qa_payload: dict, keep_vegan_unchanged: bool = True) -> QAResumeInput:
    """Build deterministic UserResolution answers for every Interrupt 1 question."""
    resolutions: list[UserResolution] = []
    for q in qa_payload["questions"]:
        options = q.get("suggested_options") or []
        is_vegan_q = q["rule_id"] == "CPG_07_VEGAN_HONEY" and "Vegan" in q["question_text"]
        if keep_vegan_unchanged and is_vegan_q:
            resolutions.append(
                UserResolution(
                    question_id=q["question_id"],
                    answer="Keep existing Vegetarian badge unchanged pending cross-contamination sign-off",
                    apply_change=False,
                )
            )
        else:
            chosen = options[0] if options else "Confirmed"
            resolutions.append(
                UserResolution(
                    question_id=q["question_id"],
                    answer=chosen,
                    selected_option=chosen if options else None,
                    apply_change=True,
                )
            )
    return QAResumeInput(resolutions=resolutions)


# ---------------------------------------------------------------------------
# Test 1: Interrupt 1 (Q&A Pause & Resume -> Advances to Interrupt 2)
# ---------------------------------------------------------------------------


def test_interrupt_1_qa_pause_and_resume_to_review(graph_factory):
    graph = graph_factory(use_sqlite=False)
    inv, intents = _berry_crunch_fixture()
    thread_id = "test_qa_resume_01"

    start_brief_run(
        graph=graph,
        thread_id=thread_id,
        artwork_path=inv.source_file,
        email_text="Berry Crunch 480g -> 600g",
        initial_overrides={"inventory": inv, "email_intents": intents},
    )

    # Graph must suspend cleanly at Interrupt 1 with deterministic CPG questions
    qa_payload = extract_interrupt_payload(graph, thread_id)
    assert qa_payload is not None
    assert qa_payload["stage"] == "qa_resolution"

    rule_ids = {q["rule_id"] for q in qa_payload["questions"]}
    assert {
        "CPG_02_SERVINGS_MATH",
        "CPG_04_GTIN_HOLD",
        "CPG_05_NUTRITION_LOCK",
        "CPG_07_VEGAN_HONEY",
    }.issubset(rule_ids)

    # Resume Interrupt 1 with resolutions (explicitly keeping Vegetarian badge unchanged)
    qa_resume = _build_qa_answers(qa_payload, keep_vegan_unchanged=True)
    resume_brief_run(graph, thread_id, qa_resume.model_dump())

    # Graph must advance past synthesis and pause at Interrupt 2
    review_payload = extract_interrupt_payload(graph, thread_id)
    assert review_payload is not None
    assert review_payload["stage"] == "brief_review"
    assert len(review_payload["rows"]) >= 6
    assert review_payload["pending_count"] == len(review_payload["rows"])

    # Untouched logo + Q&A-excluded dietary badge must be locked in Do-Not-Change
    locked_by_id = {item["element_id"]: item for item in review_payload["do_not_change"]}
    assert "el_fop_logo_01" in locked_by_id
    assert "el_bop_storage_01" in locked_by_id
    assert "el_fop_badge_veg_01" in locked_by_id
    assert "Explicitly kept unchanged per User Answer" in locked_by_id["el_fop_badge_veg_01"]["lock_reason"]


# ---------------------------------------------------------------------------
# Test 2: Interrupt 2 Multi-Turn Review Loop (Pending Rows Prevent Finalization)
# ---------------------------------------------------------------------------


def test_interrupt_2_loops_until_all_rows_decided_and_finalize_flag_set(graph_factory):
    graph = graph_factory(use_sqlite=False)
    inv, intents = _berry_crunch_fixture()
    thread_id = "test_review_loop_02"

    start_brief_run(
        graph=graph,
        thread_id=thread_id,
        artwork_path=inv.source_file,
        email_text="Berry Crunch 480g -> 600g",
        initial_overrides={"inventory": inv, "email_intents": intents},
    )
    qa_payload = extract_interrupt_payload(graph, thread_id)
    assert qa_payload is not None
    resume_brief_run(graph, thread_id, _build_qa_answers(qa_payload).model_dump())

    review_1 = extract_interrupt_payload(graph, thread_id)
    assert review_1 is not None
    rows = review_1["rows"]
    total_rows = len(rows)

    # Pass A: Accept ONLY the first row while requesting finalize_now=True -> must NOT finalize
    partial_resume = ReviewResumeInput(
        decisions=[RowReviewDecision(row_id=rows[0]["row_id"], action="accept")],
        finalize_now=True,
    )
    resume_brief_run(graph, thread_id, partial_resume.model_dump())

    review_2 = extract_interrupt_payload(graph, thread_id)
    assert review_2 is not None
    assert review_2["stage"] == "brief_review"
    assert review_2["pending_count"] == total_rows - 1
    assert review_2["rows"][0]["review_status"] == "accepted"

    # Pass B: Accept remaining rows with finalize_now=False -> still pauses for final sign-off
    remaining_decisions = [
        RowReviewDecision(row_id=r["row_id"], action="accept") for r in rows[1:]
    ]
    resume_brief_run(
        graph,
        thread_id,
        ReviewResumeInput(decisions=remaining_decisions, finalize_now=False).model_dump(),
    )

    review_3 = extract_interrupt_payload(graph, thread_id)
    assert review_3 is not None
    assert review_3["stage"] == "brief_review"
    assert review_3["pending_count"] == 0

    # Pass C: Confirm finalize_now=True -> exits Interrupt 2 and reaches END
    resume_brief_run(
        graph,
        thread_id,
        ReviewResumeInput(decisions=[], finalize_now=True).model_dump(),
    )
    assert extract_interrupt_payload(graph, thread_id) is None
    final_state = graph.get_state(thread_config(thread_id)).values
    assert final_state["finalized"] is True
    assert final_state["phase"] == "finalized"


# ---------------------------------------------------------------------------
# Test 3: Interrupt 2 Accept / Edit / Reject & Reject-to-Do-Not-Change Sync
# ---------------------------------------------------------------------------


def test_interrupt_2_accept_edit_reject_syncs_do_not_change_and_exports(graph_factory):
    graph = graph_factory(use_sqlite=False)
    inv, intents = _berry_crunch_fixture()
    thread_id = "test_hitl_gov_03"

    start_brief_run(
        graph=graph,
        thread_id=thread_id,
        artwork_path=inv.source_file,
        email_text="Berry Crunch 480g -> 600g",
        initial_overrides={"inventory": inv, "email_intents": intents},
    )
    qa_payload = extract_interrupt_payload(graph, thread_id)
    assert qa_payload is not None
    resume_brief_run(graph, thread_id, _build_qa_answers(qa_payload).model_dump())

    review_payload = extract_interrupt_payload(graph, thread_id)
    assert review_payload is not None
    rows = review_payload["rows"]
    initial_row_count = len(rows)
    initial_lock_count = len(review_payload["do_not_change"])
    assert initial_row_count >= 4

    accepted_row = rows[0]
    edited_row = rows[1]
    rejected_row = rows[-1]

    decisions: list[RowReviewDecision] = [
        RowReviewDecision(row_id=accepted_row["row_id"], action="accept"),
        RowReviewDecision(
            row_id=edited_row["row_id"],
            action="edit",
            edited_new_value="600 g e (bold 14pt Helvetica)",
            edited_location="Back panel, bottom-right above barcode",
            note="Agency typography lock",
        ),
        RowReviewDecision(
            row_id=rejected_row["row_id"],
            action="reject",
            note="Deferring this update to Q2 packaging refresh",
        ),
    ]
    for middle_row in rows[2:-1]:
        decisions.append(RowReviewDecision(row_id=middle_row["row_id"], action="accept"))

    resume_brief_run(
        graph,
        thread_id,
        ReviewResumeInput(decisions=decisions, finalize_now=True).model_dump(),
    )

    # Graph completed without further interrupts
    assert extract_interrupt_payload(graph, thread_id) is None
    final_state = graph.get_state(thread_config(thread_id)).values
    assert final_state["finalized"] is True

    final_rows = final_state["draft_rows"]
    final_locks = final_state["do_not_change"]

    # Rejected row removed from active brief and synced into Do-Not-Change manifest
    assert len(final_rows) == initial_row_count - 1
    assert all(r.row_id != rejected_row["row_id"] for r in final_rows)

    expected_lock_id = rejected_row["linked_element_id"] or rejected_row["row_id"]
    matching_locks = [item for item in final_locks if item.element_id == expected_lock_id]
    assert len(matching_locks) == 1
    assert "Explicitly rejected during HITL review" in matching_locks[0].lock_reason
    assert "Deferring this update to Q2 packaging refresh" in matching_locks[0].lock_reason
    assert len(final_locks) >= initial_lock_count

    # Edited row reflects inline brand manager updates
    updated_edited = next(r for r in final_rows if r.row_id == edited_row["row_id"])
    assert updated_edited.review_status == "edited"
    assert updated_edited.new_value == "600 g e (bold 14pt Helvetica)"
    assert updated_edited.location_on_artwork == "Back panel, bottom-right above barcode"
    assert updated_edited.reviewer_note == "Agency typography lock"

    # Exported Markdown & CSV artifacts exist and honor governance decisions
    bundle = final_state["export_bundle"]
    assert bundle is not None
    md_path = Path(bundle.markdown_path)
    csv_path = Path(bundle.csv_path)
    assert md_path.exists()
    assert csv_path.exists()

    with csv_path.open("r", encoding="utf-8") as fh:
        csv_rows = list(csv.DictReader(fh))
    assert len(csv_rows) == len(final_rows)
    assert list(csv_rows[0].keys()) == [
        "Element",
        "Current value on artwork",
        "New value",
        "Location on artwork",
        "Reason for change",
        "Source",
    ]

    md_text = md_path.read_text(encoding="utf-8")
    assert "600 g e (bold 14pt Helvetica)" in md_text
    assert "Elements the Designer Must NOT Change" in md_text
    assert "Deferring this update to Q2 packaging refresh" in md_text


# ---------------------------------------------------------------------------
# Test 4: SQLite Checkpoint Recovery Across Full Graph Recompilation
# ---------------------------------------------------------------------------


def test_sqlite_checkpoint_recovery_across_restarts(isolated_settings):
    db_path = isolated_settings.sqlite_db_path
    inv, intents = _berry_crunch_fixture()
    thread_id = "sqlite_recovery_thread_01"

    # --- Process 1: Start run and pause at Interrupt 1 (Q&A) ---
    graph_proc_1 = compile_brief_graph(use_sqlite=True, db_path=db_path)
    try:
        start_brief_run(
            graph=graph_proc_1,
            thread_id=thread_id,
            artwork_path=inv.source_file,
            email_text="Berry Crunch 480g -> 600g",
            initial_overrides={"inventory": inv, "email_intents": intents},
        )
        p1_interrupt = extract_interrupt_payload(graph_proc_1, thread_id)
        assert p1_interrupt is not None
        assert p1_interrupt["stage"] == "qa_resolution"
        expected_q_count = len(p1_interrupt["questions"])
    finally:
        _close_sqlite_checkpointer(graph_proc_1)

    assert db_path.exists()

    # --- Process 2: Cold-restart graph from SQLite, recover Interrupt 1, resume to Interrupt 2 ---
    graph_proc_2 = compile_brief_graph(use_sqlite=True, db_path=db_path)
    try:
        recovered_qa = extract_interrupt_payload(graph_proc_2, thread_id)
        assert recovered_qa is not None
        assert recovered_qa["stage"] == "qa_resolution"
        assert len(recovered_qa["questions"]) == expected_q_count

        # Verify Pydantic models deserialized cleanly under strict msgpack allowlist
        persisted_state = graph_proc_2.get_state(thread_config(thread_id)).values
        assert isinstance(persisted_state["inventory"], ArtworkInventory)
        assert persisted_state["inventory"].product_name == inv.product_name

        resume_brief_run(
            graph_proc_2,
            thread_id,
            _build_qa_answers(recovered_qa).model_dump(),
        )
        p2_interrupt = extract_interrupt_payload(graph_proc_2, thread_id)
        assert p2_interrupt is not None
        assert p2_interrupt["stage"] == "brief_review"
        expected_row_count = len(p2_interrupt["rows"])
    finally:
        _close_sqlite_checkpointer(graph_proc_2)

    # --- Process 3: Cold-restart again at Interrupt 2, approve all, and finalize ---
    graph_proc_3 = compile_brief_graph(use_sqlite=True, db_path=db_path)
    try:
        recovered_review = extract_interrupt_payload(graph_proc_3, thread_id)
        assert recovered_review is not None
        assert recovered_review["stage"] == "brief_review"
        assert len(recovered_review["rows"]) == expected_row_count

        accept_all = ReviewResumeInput(
            decisions=[
                RowReviewDecision(row_id=r["row_id"], action="accept")
                for r in recovered_review["rows"]
            ],
            finalize_now=True,
        )
        resume_brief_run(graph_proc_3, thread_id, accept_all.model_dump())

        assert extract_interrupt_payload(graph_proc_3, thread_id) is None
        final_state = graph_proc_3.get_state(thread_config(thread_id)).values
        assert final_state["finalized"] is True
        assert final_state["export_bundle"] is not None
        assert Path(final_state["export_bundle"].markdown_path).exists()
    finally:
        _close_sqlite_checkpointer(graph_proc_3)


# ---------------------------------------------------------------------------
# Test 5: Conditional Bypass of Interrupt 1 When Zero Open Questions Exist
# ---------------------------------------------------------------------------


def test_bypasses_qa_interrupt_when_no_open_questions(graph_factory):
    graph = graph_factory(use_sqlite=False)
    inv, _ = _berry_crunch_fixture()

    # Exact-match copy swap with identical punctuation ('!') and ~0% length delta -> 0 questions
    clean_copy_intent = EmailChangeIntent(
        intent_id="intent_01",
        change_type="copy_change",
        summary="Update front tagline with same length and exclamation mark.",
        old_value_mentioned="Start tapping, swishing & shaking your tail fins!",
        new_value_mentioned="Start crunching, splashing & enjoying your bowls!",
        status="confirmed",
        email_quote='Replace "Start tapping, swishing & shaking your tail fins!" with "Start crunching, splashing & enjoying your bowls!".',
        email_line_number=1,
    )

    thread_id = "test_skip_qa_05"
    start_brief_run(
        graph=graph,
        thread_id=thread_id,
        artwork_path=inv.source_file,
        email_text=clean_copy_intent.email_quote,
        initial_overrides={"inventory": inv, "email_intents": [clean_copy_intent]},
    )

    # Should skip qa_resolution completely and land straight on brief_review
    payload = extract_interrupt_payload(graph, thread_id)
    assert payload is not None
    assert payload["stage"] == "brief_review"
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["linked_element_id"] == "el_fop_copy_01"