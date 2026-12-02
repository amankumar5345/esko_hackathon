from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

# Ensure project root is importable when invoked as `python scripts/run_cli_smoke.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import settings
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


def _discover_sample_artwork() -> Path | None:
    supported = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
    for file_path in sorted(settings.sample_inputs_dir.iterdir()):
        if file_path.is_file() and file_path.suffix.lower() in supported:
            return file_path
    return None


def _build_mock_berry_crunch_inputs() -> tuple[ArtworkInventory, list[EmailChangeIntent]]:
    """Realistic Berry Crunch 480 g fixture for offline dual-interrupt smoke testing."""
    inventory = ArtworkInventory(
        product_name="Dancing Fish Berry Crunch Granola",
        source_file="mock_berry_crunch_480g.pdf",
        page_count=1,
        net_weight_g=480.0,
        serving_size_g=40.0,
        declared_servings_per_pack=12.0,
        ingredients_raw=(
            "Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%), "
            "Freeze-Dried Berries (8%), Pumpkin Seeds, Sea Salt."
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
                location_label="Front panel, center banner below logo",
                exact_text="Start tapping, swishing & shaking your tail fins!",
            ),
            ArtworkElement(
                element_id="el_fop_badge_veg_01",
                category="dietary_badge",
                panel="front",
                location_label="Front panel, top-right corner",
                exact_text="Suitable for Vegetarians",
                visual_description="Green leaf vegetarian badge",
            ),
            ArtworkElement(
                element_id="el_bop_barcode_01",
                category="barcode",
                panel="back",
                location_label="Back panel, bottom-left quiet zone",
                exact_text="5060123456789",
                visual_description="EAN-13 vertical barcode",
            ),
            ArtworkElement(
                element_id="el_fop_logo_01",
                category="brand_asset",
                panel="front",
                location_label="Front panel, top-center",
                exact_text="Dancing Fish Granola Co.",
                visual_description="Illustrated dancing fish emblem and wordmark",
            ),
            ArtworkElement(
                element_id="el_bop_storage_01",
                category="legal_storage",
                panel="back",
                location_label="Back panel, footer",
                exact_text="Store in a cool, dry place. Reseal pouch after opening.",
            ),
        ],
    )

    intents = [
        EmailChangeIntent(
            intent_id="intent_01",
            change_type="weight_change",
            summary="Increase pack net weight from 480 g to 600 g.",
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
            summary="Simplify oil blend to sunflower oil only.",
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
            summary="Remove old barcode and leave placeholder empty for GS1.",
            old_value_mentioned="current barcode",
            new_value_mentioned="Leave empty for GS1 barcode arriving next week",
            status="deferred_placeholder",
            email_quote="The new barcode is coming from the GS1 team next week, so leave that empty for now.",
            email_line_number=4,
        ),
    ]
    return inventory, intents


def _handle_qa_interrupt(payload: dict, auto_mode: bool) -> QAResumeInput:
    print("\n" + "=" * 72)
    print("INTERRUPT 1 — BRAND MANAGER Q&A RESOLUTION")
    print("=" * 72)
    print(payload.get("summary_message", ""))

    resolutions: list[UserResolution] = []
    for q in payload.get("questions", []):
        qid = q["question_id"]
        options = q.get("suggested_options") or []
        print(f"\n[{qid}] ({q['issue_type']} | {q['rule_id']})")
        print(f"  Artwork: {q['artwork_evidence']}")
        print(f"  Email:   {q['email_evidence']}")
        print(f"  Ask:     {q['question_text']}")
        for idx, opt in enumerate(options, start=1):
            print(f"    {idx}. {opt}")

        if auto_mode:
            chosen = options[0] if options else "Confirmed — proceed with agency hold"
            print(f"  -> [AUTO] Answer: {chosen}")
            resolutions.append(
                UserResolution(
                    question_id=qid,
                    answer=chosen,
                    selected_option=chosen if options else None,
                    apply_change=True,
                )
            )
        else:
            raw = input("  Your answer (type option # or custom text): ").strip()
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                answer = options[int(raw) - 1]
            else:
                answer = raw or (options[0] if options else "Confirmed")
            resolutions.append(
                UserResolution(question_id=qid, answer=answer, apply_change=True)
            )

    return QAResumeInput(resolutions=resolutions)


def _handle_review_interrupt(payload: dict, auto_mode: bool) -> ReviewResumeInput:
    print("\n" + "=" * 72)
    print("INTERRUPT 2 — HITL ROW-BY-ROW BRIEF REVIEW")
    print("=" * 72)
    rows = payload.get("rows", [])
    locks = payload.get("do_not_change", [])
    print(f"Draft rows: {len(rows)} | Currently locked (Do Not Change): {len(locks)}")

    decisions: list[RowReviewDecision] = []
    for idx, row in enumerate(rows):
        print(f"\n[{row['row_id']}] {row['element']}  ({row['risk_level']} | {row['derivation_type']})")
        print(f"  Location: {row['location_on_artwork']}")
        print(f"  Current:  {row['current_value']}")
        print(f"  New:      {row['new_value']}")
        print(f"  Source:   {row['source']}")

        if auto_mode:
            # Exercise all 3 governance paths in smoke test: Accept, Edit (2nd row), Reject (last row)
            if idx == 1:
                edited_val = f"{row['new_value']} [Verified by Brand Mgr]"
                print(f"  -> [AUTO] EDIT -> {edited_val}")
                decisions.append(
                    RowReviewDecision(
                        row_id=row["row_id"],
                        action="edit",
                        edited_new_value=edited_val,
                        note="Smoke-test inline edit",
                    )
                )
            elif idx == len(rows) - 1 and len(rows) >= 3:
                print("  -> [AUTO] REJECT (verify automatic move to Do-Not-Change manifest)")
                decisions.append(
                    RowReviewDecision(
                        row_id=row["row_id"],
                        action="reject",
                        note="Smoke-test rejection — keep existing element",
                    )
                )
            else:
                print("  -> [AUTO] ACCEPT")
                decisions.append(RowReviewDecision(row_id=row["row_id"], action="accept"))
        else:
            choice = input("  Action [a=accept / e=edit / r=reject] (default a): ").strip().lower() or "a"
            if choice == "r":
                note = input("  Rejection note: ").strip() or "Excluded by brand manager"
                decisions.append(
                    RowReviewDecision(row_id=row["row_id"], action="reject", note=note)
                )
            elif choice == "e":
                new_val = input("  Edited New Value: ").strip() or row["new_value"]
                note = input("  Edit note (optional): ").strip() or None
                decisions.append(
                    RowReviewDecision(
                        row_id=row["row_id"],
                        action="edit",
                        edited_new_value=new_val,
                        note=note,
                    )
                )
            else:
                decisions.append(RowReviewDecision(row_id=row["row_id"], action="accept"))

    return ReviewResumeInput(decisions=decisions, finalize_now=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Headless CLI smoke runner for the LangGraph packaging brief workflow."
    )
    parser.add_argument("--artwork", type=str, default=None, help="Path to artwork PDF/PNG/JPG.")
    parser.add_argument(
        "--email",
        type=str,
        default=str(settings.sample_inputs_dir / "product_email.txt"),
        help="Path to product team email text file.",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Automatically answer Interrupt 1 and exercise Accept/Edit/Reject at Interrupt 2.",
    )
    parser.add_argument(
        "--mock-ingest",
        action="store_true",
        help="Skip Vision/Email API calls and inject a realistic Berry Crunch fixture.",
    )
    parser.add_argument(
        "--in-memory",
        action="store_true",
        help="Use InMemorySaver instead of SQLite persistence.",
    )
    args = parser.parse_args()

    email_path = Path(args.email)
    email_text = email_path.read_text(encoding="utf-8") if email_path.exists() else ""

    overrides: dict | None = None
    if args.mock_ingest:
        mock_inv, mock_intents = _build_mock_berry_crunch_inputs()
        artwork_path = mock_inv.source_file
        overrides = {"inventory": mock_inv, "email_intents": mock_intents}
        print("[CLI] Running with --mock-ingest (offline Berry Crunch fixture).")
    else:
        art_file = Path(args.artwork) if args.artwork else _discover_sample_artwork()
        if art_file is None or not art_file.exists():
            raise FileNotFoundError(
                "No artwork PDF/PNG/JPG found in data/sample_inputs/. "
                "Pass --artwork <path> or run with --mock-ingest to test the graph offline."
            )
        artwork_path = str(art_file)

    thread_id = f"cli_{uuid.uuid4().hex[:8]}"
    graph = compile_brief_graph(use_sqlite=not args.in_memory)

    print(f"[CLI] Starting LangGraph run | thread_id={thread_id} | sqlite={not args.in_memory}")
    start_brief_run(
        graph=graph,
        thread_id=thread_id,
        artwork_path=artwork_path,
        email_text=email_text,
        initial_overrides=overrides,
    )

    # Loop cleanly across Interrupt 1 (Q&A) and Interrupt 2 (HITL Review)
    while True:
        payload = extract_interrupt_payload(graph, thread_id)
        if payload is None:
            break

        stage = payload.get("stage")
        if stage == "qa_resolution":
            resume_obj = _handle_qa_interrupt(payload, auto_mode=args.auto)
            resume_brief_run(graph, thread_id, resume_obj.model_dump())
        elif stage == "brief_review":
            resume_obj = _handle_review_interrupt(payload, auto_mode=args.auto)
            resume_brief_run(graph, thread_id, resume_obj.model_dump())
        else:
            raise RuntimeError(f"Unexpected interrupt stage: {stage}")

    final_state = graph.get_state(thread_config(thread_id)).values
    bundle = final_state.get("export_bundle")
    print("\n" + "=" * 72)
    print("WORKFLOW FINALIZED SUCCESSFULLY")
    print("=" * 72)
    print(f"Approved Rows:       {len(final_state.get('draft_rows', []))}")
    print(f"Do-Not-Change Locks: {len(final_state.get('do_not_change', []))}")
    if bundle:
        md_p = bundle.markdown_path if hasattr(bundle, "markdown_path") else bundle["markdown_path"]
        csv_p = bundle.csv_path if hasattr(bundle, "csv_path") else bundle["csv_path"]
        print(f"Markdown Brief:      {md_p}")
        print(f"CSV Brief:           {csv_p}")
    print("\nAudit Trail:")
    for entry in final_state.get("audit_log", []):
        print(f"  - {entry}")


if __name__ == "__main__":
    main()