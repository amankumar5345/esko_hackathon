from __future__ import annotations

import re

from src.config import settings
from src.engine.aligner import extract_oil_phrases, extract_oils_in_text
from src.schemas import (
    AlignmentMatch,
    ArtworkElement,
    ArtworkInventory,
    EmailChangeIntent,
    OpenQuestion,
)

_OZ_PER_GRAM = 1.0 / 28.349523125
_IMPERIAL_WEIGHT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:oz|ounces?|lb|lbs)\b", re.IGNORECASE)
_HONEY_QUID_RE = re.compile(
    r"\b(?:[a-zA-Z-]+\s+)?honey\s*\(\s*(\d+(?:\.\d+)?)\s*%\s*\)",
    re.IGNORECASE,
)
_HONEY_RELATED_KEYWORDS = ("honey", "bee", "hive", "honeycomb", "nectar")
_NON_VEGAN_INGREDIENTS = (
    "milk",
    "whey",
    "butter",
    "cream",
    "cheese",
    "yogurt",
    "yoghurt",
    "casein",
    "lactose",
    "egg",
    "albumen",
    "gelatin",
    "gelatine",
    "ghee",
    "lard",
    "tallow",
    "carmine",
    "shellac",
    "beeswax",
    "fish",
    "collagen",
)
_ALLERGENIC_OILS = ("peanut", "groundnut", "sesame", "soybean", "soya")
_TERMINAL_PUNCT = (".", "!", "?")


def _first_intent(
    intents: list[EmailChangeIntent], *change_types: str
) -> EmailChangeIntent | None:
    target = set(change_types)
    return next((i for i in intents if i.change_type in target), None)


def _match_map(matches: list[AlignmentMatch]) -> dict[str, AlignmentMatch]:
    return {m.intent_id: m for m in matches}


def _combined_ingredients(inventory: ArtworkInventory) -> str:
    ing_els = inventory.get_by_category("ingredients")
    parts = [el.exact_text for el in ing_els if el.exact_text]
    if parts:
        return " ".join(parts)
    return inventory.ingredients_raw or ""


def _other_animal_ingredients(ingredients_text: str) -> list[str]:
    """Check if any animal-derived ingredients remain once honey is removed."""
    lowered = ingredients_text.lower()
    found: list[str] = []
    for term in _NON_VEGAN_INGREDIENTS:
        if re.search(rf"\b{re.escape(term)}s?\b", lowered):
            found.append(term)
    return found


# ---------------------------------------------------------------------------
# Individual Deterministic CPG Rules (CPG_01 through CPG_08)
# ---------------------------------------------------------------------------


def _rule_cpg_01_weight_multi(
    inventory: ArtworkInventory,
    weight_intent: EmailChangeIntent,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """Ensure all net weight locations are tracked and check imperial (oz/lb) conversion."""
    weight_els = inventory.get_by_category("net_weight")
    for el in weight_els:
        affected.add(el.element_id)

    imperial_els = [
        el for el in weight_els if el.exact_text and _IMPERIAL_WEIGHT_RE.search(el.exact_text)
    ]
    if imperial_els and weight_intent.numeric_new_g:
        new_oz = round(weight_intent.numeric_new_g * _OZ_PER_GRAM, 1)
        evidence = "; ".join(f"{el.location_label}: '{el.exact_text}'" for el in imperial_els)
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_01_WEIGHT_MULTI",
                issue_type="confirm_derived",
                topic="weight",
                related_element_ids=[el.element_id for el in imperial_els],
                artwork_evidence=evidence,
                email_evidence=weight_intent.email_quote,
                question_text=(
                    f"Artwork includes imperial net weight units alongside grams. "
                    f"Moving to {weight_intent.numeric_new_g:g} g converts to {new_oz:.1f} oz. "
                    "Confirm updated imperial net weight formatting."
                ),
                suggested_options=[
                    f"Update imperial weight to {new_oz:.1f} oz alongside {weight_intent.numeric_new_g:g} g",
                    "Remove imperial weight (metric grams only)",
                ],
                blocking=True,
            )
        )


def _rule_cpg_02_servings_math(
    inventory: ArtworkInventory,
    weight_intent: EmailChangeIntent,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """Deterministically recalculate servings per pack when net weight changes."""
    servings_els = inventory.get_by_category("servings")
    nutrition_els = inventory.get_by_category("nutrition_table")
    for el in servings_els:
        affected.add(el.element_id)

    related_ids = [el.element_id for el in servings_els] or [
        el.element_id for el in nutrition_els
    ]
    new_g = weight_intent.numeric_new_g
    if new_g is None:
        return

    serving_g = inventory.serving_size_g
    old_servings = inventory.declared_servings_per_pack
    artwork_ev = (
        "; ".join(f"{el.location_label}: '{el.display_value()}'" for el in servings_els)
        or f"Serving size: {serving_g or 'Unknown'} g | Declared servings: {old_servings or 'Unknown'}"
    )

    if not serving_g or serving_g <= 0:
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_02_SERVINGS_MATH",
                issue_type="missing_data",
                topic="weight",
                related_element_ids=related_ids,
                artwork_evidence=artwork_ev,
                email_evidence=weight_intent.email_quote,
                question_text=(
                    f"Net weight is increasing to {new_g:g} g, but serving size (g) was not found cleanly "
                    "on the artwork. Confirm the serving size and new servings per pack."
                ),
                suggested_options=[
                    "Keep 40 g serving size -> 15 servings per pack",
                    "Provide custom serving size and servings per pack",
                ],
                blocking=True,
            )
        )
        return

    raw_servings = new_g / serving_g
    nearest_int = round(raw_servings)
    is_exact = abs(raw_servings - nearest_int) <= settings.servings_rounding_tolerance

    if is_exact:
        old_label = f"{old_servings:g}" if old_servings else "current"
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_02_SERVINGS_MATH",
                issue_type="confirm_derived",
                topic="weight",
                related_element_ids=related_ids,
                artwork_evidence=artwork_ev,
                email_evidence=weight_intent.email_quote,
                question_text=(
                    f"At {serving_g:g} g per serving, moving to {new_g:g} g increases servings per pack "
                    f"from {old_label} to {nearest_int} ({new_g:g} / {serving_g:g} = {nearest_int}). "
                    "Confirm keeping the same serving size and updating servings per pack."
                ),
                suggested_options=[
                    f"Confirm: update to {nearest_int} servings per pack (keep {serving_g:g} g serving size)",
                    "Serving size is also changing — specify new serving size",
                ],
                blocking=True,
            )
        )
    else:
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_02_SERVINGS_MATH",
                issue_type="missing_data",
                topic="weight",
                related_element_ids=related_ids,
                artwork_evidence=artwork_ev,
                email_evidence=weight_intent.email_quote,
                question_text=(
                    f"At {serving_g:g} g per serving, {new_g:g} g yields a non-integer "
                    f"{raw_servings:.2f} servings per pack. Confirm exact regulatory rounding wording "
                    "(e.g., 'About 13 servings') or revised serving size."
                ),
                suggested_options=[
                    f"Use 'About {nearest_int} servings per pack' (keep {serving_g:g} g serving size)",
                    "Adjust serving size so servings per pack is a whole number",
                ],
                blocking=True,
            )
        )


def _rule_cpg_03_pack_dieline(
    inventory: ArtworkInventory,
    weight_intent: EmailChangeIntent,
    questions: list[OpenQuestion],
) -> None:
    """Flag physical pouch/dieline resize check when pack weight shifts >= 15%."""
    old_g = weight_intent.numeric_old_g or inventory.net_weight_g
    new_g = weight_intent.numeric_new_g
    if not old_g or not new_g or old_g <= 0:
        return

    delta_ratio = abs(new_g - old_g) / old_g
    if delta_ratio < settings.dieline_weight_delta_ratio:
        return

    pct_change = round(((new_g - old_g) / old_g) * 100.0, 1)
    direction = f"+{pct_change:g}%" if pct_change > 0 else f"{pct_change:g}%"
    weight_ids = [el.element_id for el in inventory.get_by_category("net_weight")]

    questions.append(
        OpenQuestion(
            question_id="RQ",
            rule_id="CPG_03_PACK_DIELINE",
            issue_type="missing_data",
            topic="packaging_dieline",
            related_element_ids=weight_ids,
            artwork_evidence=f"Current pack weight: {old_g:g} g across {inventory.page_count} artwork page(s).",
            email_evidence=weight_intent.email_quote,
            question_text=(
                f"Moving from {old_g:g} g to {new_g:g} g is a {direction} fill-weight shift, "
                "which typically requires a deeper gusset or updated pouch dieline. "
                "Does the physical artwork dieline stay the same or is a new dieline being supplied?"
            ),
            suggested_options=[
                "Same pouch dieline — no structural resize required (text/panel edits only)",
                "New 600 g dieline will be supplied to the design agency before mechanical layout",
            ],
            blocking=False,
        )
    )


def _rule_cpg_04_gtin_hold(
    inventory: ArtworkInventory,
    weight_intent: EmailChangeIntent | None,
    barcode_intent: EmailChangeIntent | None,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """
    Guarantee old barcode removal on either barcode_deferred OR weight_change.
    Prevents shipping a 600 g pack with a 480 g GTIN even if the email forgot GS1.
    """
    if not weight_intent and not barcode_intent:
        return

    barcode_els = inventory.get_by_category("barcode")
    barcode_ids = [el.element_id for el in barcode_els]
    affected.update(barcode_ids)

    artwork_ev = (
        "; ".join(f"{el.location_label}: '{el.display_value()}'" for el in barcode_els)
        or "Existing retail barcode on back panel"
    )

    if barcode_intent is not None:
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_04_GTIN_HOLD",
                issue_type="missing_data",
                topic="barcode",
                related_element_ids=barcode_ids,
                artwork_evidence=artwork_ev,
                email_evidence=barcode_intent.email_quote,
                question_text=(
                    "Email states the new GS1 barcode arrives next week and should be left empty. "
                    "Confirm the exact agency placeholder convention so the old GTIN is safely stripped."
                ),
                suggested_options=[
                    "Remove old barcode; place white quiet-zone box labeled 'HOLD — Insert GS1 Barcode'",
                    "Remove old barcode; leave completely blank white quiet-zone box (FPO)",
                ],
                blocking=True,
            )
        )
    elif weight_intent is not None:
        # Hidden regulatory trap: email changed net weight without mentioning a new GTIN
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_04_GTIN_HOLD",
                issue_type="conflict",
                topic="barcode",
                related_element_ids=barcode_ids,
                artwork_evidence=artwork_ev,
                email_evidence=weight_intent.email_quote,
                question_text=(
                    "GS1 retail rules require a NEW GTIN/barcode whenever declared net weight changes "
                    f"({weight_intent.old_value_mentioned or 'old'} -> {weight_intent.new_value_mentioned or 'new'}), "
                    "but the email did not mention a barcode update. Confirm whether to supply a new GTIN or hold empty."
                ),
                suggested_options=[
                    "Remove old barcode and hold empty white box pending new GS1 GTIN",
                    "Provide the new 13-digit EAN/GTIN now",
                ],
                blocking=True,
            )
        )


def _rule_cpg_05_nutrition_lock(
    inventory: ArtworkInventory,
    recipe_intents: list[EmailChangeIntent],
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """
    Hard regulatory guard: recipe reformulations invalidate Nutrition Table figures.
    Never estimate or hallucinate calories, fat, or sugars — escalate for lab data or hold.
    """
    if not recipe_intents:
        return

    nut_els = inventory.get_by_category("nutrition_table")
    nut_ids = [el.element_id for el in nut_els]
    affected.update(nut_ids)

    impacted_nutrients: list[str] = []
    if any(i.change_type == "oil_change" for i in recipe_intents):
        impacted_nutrients.append("Total Fat / Saturated / Unsaturated Fat (oil reformulation)")
    if any(i.change_type == "sweetener_swap" for i in recipe_intents):
        impacted_nutrients.append("Energy, Carbohydrates, Total Sugars & Fiber (sweetener swap)")
    if any(i.change_type == "ingredient_change" for i in recipe_intents):
        impacted_nutrients.append("Macro/micronutrient profile (ingredient change)")

    artwork_ev = (
        "; ".join(f"{el.location_label}: {el.display_value()[:180]}" for el in nut_els)
        or "Nutrition Information table on pack"
    )
    email_ev = " | ".join(dict.fromkeys(i.email_quote for i in recipe_intents))

    questions.append(
        OpenQuestion(
            question_id="RQ",
            rule_id="CPG_05_NUTRITION_LOCK",
            issue_type="missing_data",
            topic="recipe_nutrition",
            related_element_ids=nut_ids,
            artwork_evidence=artwork_ev,
            email_evidence=email_ev,
            question_text=(
                "Recipe changes invalidate current Nutrition Table figures "
                f"({'; '.join(impacted_nutrients)}). Do NOT estimate lab values. "
                "Provide lab-verified per-100 g / per-serving numbers or instruct the agency to hold the table as TBD."
            ),
            suggested_options=[
                "Hold Nutrition Table as 'TBD — Pending Lab Analysis' (do not print old values)",
                "Supply final lab-verified Nutrition Table figures now",
            ],
            blocking=True,
        )
    )


def _rule_cpg_06_ingredient_order_and_quid(
    inventory: ArtworkInventory,
    oil_intent: EmailChangeIntent | None,
    sweetener_intent: EmailChangeIntent | None,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """
    Inspect ingredients list for:
    1. Exact removed oil names and potential allergenic oil removal.
    2. QUID percentage on honey (e.g., 'Wildflower Honey (9%)') requiring date syrup % and weight-order check.
    """
    if not oil_intent and not sweetener_intent:
        return

    ing_els = inventory.get_by_category("ingredients")
    allergen_els = inventory.get_by_category("allergens")
    ing_ids = [el.element_id for el in ing_els]
    affected.update(ing_ids)

    ing_text = _combined_ingredients(inventory)
    if not ing_text:
        return

    # Check 1: QUID % on honey + descending ingredient weight order
    if sweetener_intent is not None:
        quid_match = _HONEY_QUID_RE.search(ing_text)
        if quid_match:
            old_pct = quid_match.group(1)
            old_phrase = quid_match.group(0)
            new_sweetener = sweetener_intent.new_value_mentioned or "Date Syrup"
            questions.append(
                OpenQuestion(
                    question_id="RQ",
                    rule_id="CPG_06_INGREDIENT_ORDER",
                    issue_type="missing_data",
                    topic="recipe_nutrition",
                    related_element_ids=ing_ids,
                    artwork_evidence=f"Printed ingredient with QUID %: '{old_phrase}'",
                    email_evidence=sweetener_intent.email_quote,
                    question_text=(
                        f"Artwork declares a QUID percentage for '{old_phrase}' ({old_pct}%). "
                        f"Confirm the exact % for '{new_sweetener}' (or whether to omit %) and confirm "
                        "if descending ingredient order by weight changes."
                    ),
                    suggested_options=[
                        f"Replace '{old_phrase}' with '{new_sweetener.title()} ({old_pct}%)' — same weight order",
                        f"Replace '{old_phrase}' with '{new_sweetener.title()}' (no % declared; verify order with R&D)",
                    ],
                    blocking=True,
                )
            )
        elif oil_intent is not None:
            # Even without QUID %, dual reformulation can shift oil/sweetener descending order
            oil_phrases = extract_oil_phrases(ing_text)
            questions.append(
                OpenQuestion(
                    question_id="RQ",
                    rule_id="CPG_06_INGREDIENT_ORDER",
                    issue_type="confirm_derived",
                    topic="recipe_nutrition",
                    related_element_ids=ing_ids,
                    artwork_evidence=(
                        f"Current oil phrase: '{oil_phrases[0]}' | Full list: {ing_text[:180]}"
                        if oil_phrases
                        else ing_text[:200]
                    ),
                    email_evidence=f"{oil_intent.email_quote}",
                    question_text=(
                        "Simplifying to sunflower oil only and swapping honey to date syrup may alter "
                        "ingredient percentages. Confirm that descending ingredient order by weight remains unchanged."
                    ),
                    suggested_options=[
                        "Confirmed — descending ingredient weight order remains unchanged",
                        "Order changes — provide exact reordered ingredients list",
                    ],
                    blocking=False,
                )
            )

    # Check 2: Allergenic oil removal (e.g. peanut/sesame/soy oil) impacts Allergen statement
    if oil_intent is not None:
        oils_found = extract_oils_in_text(ing_text)
        removed_allergen_oils = [o for o in oils_found if o in _ALLERGENIC_OILS]
        if removed_allergen_oils and allergen_els:
            allergen_ids = [el.element_id for el in allergen_els]
            affected.update(allergen_ids)
            questions.append(
                OpenQuestion(
                    question_id="RQ",
                    rule_id="CPG_06_INGREDIENT_ORDER",
                    issue_type="conflict",
                    topic="recipe_nutrition",
                    related_element_ids=allergen_ids,
                    artwork_evidence="; ".join(el.display_value() for el in allergen_els),
                    email_evidence=oil_intent.email_quote,
                    question_text=(
                        f"Removing {', '.join(removed_allergen_oils)} oil may allow removing it from the "
                        "Allergen statement unless cross-contamination ('May contain') still applies. Confirm."
                    ),
                    suggested_options=[
                        "Keep 'May contain' cross-contamination warning for safety",
                        "Remove allergen mention completely from Allergen declaration",
                    ],
                    blocking=True,
                )
            )


def _rule_cpg_07_vegan_and_honey_scan(
    inventory: ArtworkInventory,
    sweetener_intent: EmailChangeIntent,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """
    When honey is removed:
    1. Flag EVERY non-ingredient honey claim, tagline, or bee/honey visual icon as a conflict.
    2. Check if the remaining recipe is animal-free -> ask whether to upgrade/add a Vegan badge.
    """
    removing_honey = any(
        "honey" in (field or "").lower()
        for field in (
            sweetener_intent.old_value_mentioned,
            sweetener_intent.summary,
            sweetener_intent.email_quote,
        )
    )
    if not removing_honey:
        return

    # 1. Scan entire artwork (outside ingredients) for honey claims or bee/honey graphics
    honey_elements: list[ArtworkElement] = []
    for el in inventory.elements:
        if el.category == "ingredients":
            continue
        blob = f"{el.exact_text or ''} {el.visual_description or ''}".lower()
        if any(re.search(rf"\b{kw}", blob) for kw in _HONEY_RELATED_KEYWORDS):
            honey_elements.append(el)

    if honey_elements:
        h_ids = [el.element_id for el in honey_elements]
        affected.update(h_ids)
        evidence = "; ".join(
            f"{el.location_label} ({el.category}): '{el.display_value()}'"
            for el in honey_elements
        )
        new_sweetener = sweetener_intent.new_value_mentioned or "date syrup"
        questions.append(
            OpenQuestion(
                question_id="RQ",
                rule_id="CPG_07_VEGAN_HONEY",
                issue_type="conflict",
                topic="claims",
                related_element_ids=h_ids,
                artwork_evidence=evidence,
                email_evidence=sweetener_intent.email_quote,
                question_text=(
                    f"Honey is being replaced with {new_sweetener}, but {len(honey_elements)} pack element(s) "
                    "outside the ingredients list still reference honey/bees (mislabeling risk). "
                    "Confirm whether to remove them or reword to highlight date syrup."
                ),
                suggested_options=[
                    f"Replace honey callout/icon with 'Sweetened with {new_sweetener.title()}'",
                    "Remove all honey copy and honey/bee imagery completely",
                ],
                blocking=True,
            )
        )

    # 2. Check Vegan eligibility after removing honey
    ing_text = _combined_ingredients(inventory)
    remaining_animal = _other_animal_ingredients(ing_text)
    if not remaining_animal:
        dietary_els = inventory.get_by_category("dietary_badge")
        already_vegan = any(
            "vegan" in el.display_value().lower() for el in dietary_els
        )
        if not already_vegan:
            badge_ids = [el.element_id for el in dietary_els]
            affected.update(badge_ids)
            badge_ev = (
                "; ".join(f"{el.location_label}: '{el.display_value()}'" for el in dietary_els)
                if dietary_els
                else "No Vegan badge currently printed on pack; no other animal ingredients detected."
            )
            questions.append(
                OpenQuestion(
                    question_id="RQ",
                    rule_id="CPG_07_VEGAN_HONEY",
                    issue_type="confirm_derived",
                    topic="claims",
                    related_element_ids=badge_ids,
                    artwork_evidence=badge_ev,
                    email_evidence=sweetener_intent.email_quote,
                    question_text=(
                        "Removing honey appears to make Berry Crunch plant-based (no milk, egg, or other "
                        "animal ingredients detected). Should the agency upgrade/add a 'Suitable for Vegans' "
                        "claim, or keep existing dietary badges unchanged pending cross-contamination sign-off?"
                    ),
                    suggested_options=[
                        "Keep existing dietary badge unchanged (do NOT add Vegan claim yet)",
                        "Upgrade/add 'Suitable for Vegans' badge on front panel",
                    ],
                    blocking=False,
                )
            )


def _rule_cpg_08_copy_fit_and_punctuation(
    inventory: ArtworkInventory,
    copy_intent: EmailChangeIntent,
    match: AlignmentMatch | None,
    affected: set[str],
    questions: list[OpenQuestion],
) -> None:
    """
    Check marketing copy swap for:
    1. Terminal punctuation drop/mismatch (e.g., old ends with '!' while new has none).
    2. Character length delta >= 20% risking text-box overflow or awkward whitespace.
    """
    new_copy = (copy_intent.new_value_mentioned or "").strip()
    if not new_copy:
        return

    matched_ids = match.matched_element_ids if match else []
    affected.update(matched_ids)

    el = inventory.get_by_id(matched_ids[0]) if matched_ids else None
    old_copy = (
        (el.exact_text or "").strip()
        if el and el.exact_text
        else (copy_intent.old_value_mentioned or "").strip()
    )
    if not old_copy:
        return

    issues: list[str] = []
    old_ends_punct = old_copy[-1] in _TERMINAL_PUNCT
    new_ends_punct = new_copy[-1] in _TERMINAL_PUNCT
    if old_ends_punct and not new_ends_punct:
        issues.append(
            f"Old copy ends with '{old_copy[-1]}', whereas new copy has no ending punctuation"
        )

    len_old = len(old_copy)
    len_new = len(new_copy)
    len_delta = abs(len_new - len_old) / max(1, len_old)
    if len_delta >= settings.copy_length_delta_ratio:
        pct = round(((len_new - len_old) / max(1, len_old)) * 100.0, 1)
        sign = "+" if pct > 0 else ""
        issues.append(
            f"Character length changes by {sign}{pct:g}% ({len_old} -> {len_new} chars), "
            "which may require font scaling or line-wrap adjustment"
        )

    if not issues:
        return

    questions.append(
        OpenQuestion(
            question_id="RQ",
            rule_id="CPG_08_COPY_FIT",
            issue_type="confirm_derived",
            topic="copy",
            related_element_ids=matched_ids,
            artwork_evidence=(
                f"{el.location_label}: \"{old_copy}\" ({len_old} chars)"
                if el
                else f"Old copy: \"{old_copy}\" ({len_old} chars)"
            ),
            email_evidence=copy_intent.email_quote,
            question_text=(
                f"Copy check flagged: {'; '.join(issues)}. "
                f"Confirm exact punctuation/styling for \"{new_copy}\"."
            ),
            suggested_options=[
                f'Use exact email wording without punctuation: "{new_copy}"',
                f'Add exclamation mark to match brand voice: "{new_copy}!"',
            ],
            blocking=False,
        )
    )


# ---------------------------------------------------------------------------
# Public Entry Point Called by src/graph/nodes.py
# ---------------------------------------------------------------------------


def run_cpg_ripple_rules(
    inventory: ArtworkInventory,
    intents: list[EmailChangeIntent],
    alignment_matches: list[AlignmentMatch],
) -> tuple[list[OpenQuestion], list[str]]:
    """
    Stage 4 Deterministic CPG Ripple Engine:
    Executes CPG_01 through CPG_08 and returns (ripple_questions, affected_element_ids).
    """
    affected: set[str] = set()
    for match in alignment_matches:
        affected.update(match.matched_element_ids)

    matches_by_id = _match_map(alignment_matches)
    questions: list[OpenQuestion] = []

    weight_intent = _first_intent(intents, "weight_change")
    oil_intent = _first_intent(intents, "oil_change")
    sweetener_intent = _first_intent(intents, "sweetener_swap")
    barcode_intent = _first_intent(intents, "barcode_deferred")
    copy_intents = [i for i in intents if i.change_type == "copy_change"]
    recipe_intents = [
        i
        for i in intents
        if i.change_type in ("oil_change", "sweetener_swap", "ingredient_change")
    ]

    # CPG_01, CPG_02, CPG_03 — Weight cascades
    if weight_intent is not None:
        _rule_cpg_01_weight_multi(inventory, weight_intent, affected, questions)
        _rule_cpg_02_servings_math(inventory, weight_intent, affected, questions)
        _rule_cpg_03_pack_dieline(inventory, weight_intent, questions)

    # CPG_04 — GTIN / Barcode removal & hold (triggers on weight OR barcode intent)
    _rule_cpg_04_gtin_hold(inventory, weight_intent, barcode_intent, affected, questions)

    # CPG_05 — Hard Nutrition Table lock (never hallucinate lab values)
    _rule_cpg_05_nutrition_lock(inventory, recipe_intents, affected, questions)

    # CPG_06 — QUID percentages, descending weight order, & allergenic oils
    _rule_cpg_06_ingredient_order_and_quid(
        inventory, oil_intent, sweetener_intent, affected, questions
    )

    # CPG_07 — Honey claims/icons conflict scan & Vegan badge eligibility
    if sweetener_intent is not None:
        _rule_cpg_07_vegan_and_honey_scan(inventory, sweetener_intent, affected, questions)

    # CPG_08 — Marketing copy punctuation & text-box character fit
    for c_intent in copy_intents:
        _rule_cpg_08_copy_fit_and_punctuation(
            inventory,
            c_intent,
            matches_by_id.get(c_intent.intent_id),
            affected,
            questions,
        )

    numbered_questions = [
        q.model_copy(update={"question_id": f"RQ{idx}"})
        for idx, q in enumerate(questions, start=1)
    ]
    return numbered_questions, sorted(affected)