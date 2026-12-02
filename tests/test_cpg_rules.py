from __future__ import annotations

import pytest

from src.engine.aligner import align_intents_to_inventory
from src.engine.cpg_rules import run_cpg_ripple_rules
from src.graph.nodes import align_and_ripple
from src.graph.state import create_initial_state
from src.schemas import ArtworkElement, ArtworkInventory, EmailChangeIntent


def _berry_crunch_inventory(
    *,
    serving_size_g: float | None = 40.0,
    declared_servings: float | None = 12.0,
    include_imperial: bool = False,
    include_honey_badge: bool = True,
    extra_animal_ingredient: str = "",
    front_copy: str = "Start tapping, swishing & shaking your tail fins!",
) -> ArtworkInventory:
    fop_weight = "480 g (16.9 oz)" if include_imperial else "480 g e"
    extra_ing = f", {extra_animal_ingredient}" if extra_animal_ingredient else ""
    ingredients = (
        "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, "
        f"Wildflower Honey (9%), Freeze-Dried Berries (8%), Pumpkin Seeds{extra_ing}, Sea Salt."
    )

    elements = [
        ArtworkElement(
            element_id="el_fop_weight_01",
            category="net_weight",
            panel="front",
            location_label="Front panel, bottom-left",
            exact_text=fop_weight,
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
            exact_text=f"{int(declared_servings) if declared_servings else 12} servings per pack (Serving size: {serving_size_g or 40:g} g)",
        ),
        ArtworkElement(
            element_id="el_bop_ingredients_01",
            category="ingredients",
            panel="back",
            location_label="Back panel, left column",
            exact_text=ingredients,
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
            exact_text=front_copy,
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
        ),
    ]

    if include_honey_badge:
        elements.append(
            ArtworkElement(
                element_id="el_fop_honey_claim_01",
                category="flavor_claim",
                panel="front",
                location_label="Front panel, mid-right burst",
                exact_text="Lightly sweetened with wildflower honey",
                visual_description="Small golden honey dipper illustration",
            )
        )

    return ArtworkInventory(
        product_name="Dancing Fish Berry Crunch Granola",
        source_file="berry_crunch_480g.pdf",
        page_count=1,
        net_weight_g=480.0,
        serving_size_g=serving_size_g,
        declared_servings_per_pack=declared_servings,
        ingredients_raw=ingredients,
        elements=elements,
    )


def _berry_crunch_intents(include_barcode: bool = True) -> list[EmailChangeIntent]:
    intents = [
        EmailChangeIntent(
            intent_id="intent_01",
            change_type="weight_change",
            summary="Move net weight from 480 g to 600 g.",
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
    ]
    if include_barcode:
        intents.append(
            EmailChangeIntent(
                intent_id="intent_05",
                change_type="barcode_deferred",
                summary="Remove old barcode and leave empty for GS1.",
                old_value_mentioned="current barcode",
                new_value_mentioned="Leave empty for GS1 barcode next week",
                status="deferred_placeholder",
                email_quote="The new barcode is coming from the GS1 team next week, so leave that empty for now.",
                email_line_number=4,
            )
        )
    return intents


def test_full_berry_crunch_ripples_caught():
    inv = _berry_crunch_inventory()
    intents = _berry_crunch_intents()

    matches, align_qs = align_intents_to_inventory(inv, intents)
    ripple_qs, affected = run_cpg_ripple_rules(inv, intents, matches)

    assert align_qs == []
    rule_ids = {q.rule_id for q in ripple_qs}

    # Every core CPG cascade must fire deterministically
    assert "CPG_02_SERVINGS_MATH" in rule_ids
    assert "CPG_03_PACK_DIELINE" in rule_ids
    assert "CPG_04_GTIN_HOLD" in rule_ids
    assert "CPG_05_NUTRITION_LOCK" in rule_ids
    assert "CPG_06_INGREDIENT_ORDER" in rule_ids
    assert "CPG_07_VEGAN_HONEY" in rule_ids
    assert "CPG_08_COPY_FIT" in rule_ids

    # Servings math must compute 600 / 40 = 15 exactly
    servings_q = next(q for q in ripple_qs if q.rule_id == "CPG_02_SERVINGS_MATH")
    assert "15" in servings_q.question_text
    assert servings_q.issue_type == "confirm_derived"

    # Both honey claim conflict AND vegan eligibility must trigger
    cpg7_qs = [q for q in ripple_qs if q.rule_id == "CPG_07_VEGAN_HONEY"]
    assert len(cpg7_qs) == 2
    assert any(q.issue_type == "conflict" and "el_fop_honey_claim_01" in q.related_element_ids for q in cpg7_qs)
    assert any("Vegan" in q.question_text for q in cpg7_qs)

    # Dual weight locations & untouched brand logo properly separated
    assert "el_fop_weight_01" in affected
    assert "el_bop_weight_02" in affected
    assert "el_bop_nutrition_01" in affected
    assert "el_bop_barcode_01" in affected
    assert "el_fop_logo_01" not in affected


def test_hidden_gtin_trap_when_email_omits_barcode():
    inv = _berry_crunch_inventory(include_honey_badge=False)
    intents = _berry_crunch_intents(include_barcode=False)

    matches, _ = align_intents_to_inventory(inv, intents)
    ripple_qs, affected = run_cpg_ripple_rules(inv, intents, matches)

    gtin_qs = [q for q in ripple_qs if q.rule_id == "CPG_04_GTIN_HOLD"]
    assert len(gtin_qs) == 1
    assert gtin_qs[0].issue_type == "conflict"
    assert "NEW GTIN" in gtin_qs[0].question_text
    assert "el_bop_barcode_01" in affected


def test_imperial_weight_conversion_triggered():
    inv = _berry_crunch_inventory(include_imperial=True)
    intents = [_berry_crunch_intents()[0]]

    matches, _ = align_intents_to_inventory(inv, intents)
    ripple_qs, _ = run_cpg_ripple_rules(inv, intents, matches)

    cpg1 = [q for q in ripple_qs if q.rule_id == "CPG_01_WEIGHT_MULTI"]
    assert len(cpg1) == 1
    assert "21.2 oz" in cpg1[0].question_text


def test_fractional_servings_requests_regulatory_rounding():
    inv = _berry_crunch_inventory(serving_size_g=45.0, declared_servings=11.0)
    intents = [_berry_crunch_intents()[0]]

    matches, _ = align_intents_to_inventory(inv, intents)
    ripple_qs, _ = run_cpg_ripple_rules(inv, intents, matches)

    servings_q = next(q for q in ripple_qs if q.rule_id == "CPG_02_SERVINGS_MATH")
    assert servings_q.issue_type == "missing_data"
    assert "13.33" in servings_q.question_text


def test_non_vegan_pack_does_not_suggest_vegan_badge():
    inv = _berry_crunch_inventory(
        include_honey_badge=False,
        extra_animal_ingredient="Skimmed Milk Powder (4%)",
    )
    sweetener_only = [_berry_crunch_intents()[2]]

    matches, _ = align_intents_to_inventory(inv, sweetener_only)
    ripple_qs, _ = run_cpg_ripple_rules(inv, sweetener_only, matches)

    assert not any(q.rule_id == "CPG_07_VEGAN_HONEY" for q in ripple_qs)


def test_aligner_detects_copy_wording_and_weight_conflicts():
    inv = _berry_crunch_inventory(
        front_copy="Start tapping, swishing and shaking your tail fins!"  # 'and' instead of '&'
    )
    intents = _berry_crunch_intents()
    intents[0] = intents[0].model_copy(update={"numeric_old_g": 500.0, "old_value_mentioned": "500 g"})

    matches, align_qs = align_intents_to_inventory(inv, intents)
    rule_ids = {q.rule_id for q in align_qs}

    assert "ALIGN_WEIGHT_CONFLICT" in rule_ids
    assert "ALIGN_COPY_MISMATCH" in rule_ids
    assert matches[0].status == "conflict"
    assert matches[3].status == "partial_mismatch"


def test_langgraph_node_uses_full_cpg_engine_automatically():
    inv = _berry_crunch_inventory()
    intents = _berry_crunch_intents()
    state = create_initial_state("unit_test_run", "mock.pdf", "Move to 600g")
    state["inventory"] = inv
    state["email_intents"] = intents

    out = align_and_ripple(state)
    assert any("full CPG engine" in entry for entry in out["audit_log"])
    assert len(out["open_questions"]) >= 7
    assert out["open_questions"][0].question_id == "Q1"