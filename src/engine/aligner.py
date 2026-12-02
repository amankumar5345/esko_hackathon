from __future__ import annotations

import re
from difflib import SequenceMatcher

from src.schemas import (
    AlignmentMatch,
    ArtworkElement,
    ArtworkInventory,
    EmailChangeIntent,
    OpenQuestion,
)

_OIL_NAMES = (
    "sunflower",
    "rapeseed",
    "canola",
    "palm",
    "coconut",
    "olive",
    "soybean",
    "soya",
    "corn",
    "vegetable",
    "peanut",
    "groundnut",
    "sesame",
    "rice bran",
    "safflower",
    "avocado",
)

_GRAM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:g|grams?)\b", re.IGNORECASE)
_OIL_PHRASE_RE = re.compile(
    r"\b(?:cold[- ]pressed\s+|high[- ]oleic\s+|organic\s+|refined\s+)?"
    r"(?:sunflower|rapeseed|canola|palm|coconut|olive|soybean|soya|corn|vegetable|peanut|groundnut|sesame|rice\s+bran|safflower|avocado)"
    r"(?:\s*(?:,|/|&|\band\b)\s*(?:sunflower|rapeseed|canola|palm|coconut|olive|soybean|soya|corn|vegetable|peanut|groundnut|sesame|rice\s+bran|safflower|avocado))*"
    r"\s+oils?\b",
    re.IGNORECASE,
)


def _normalize_quotes(text: str) -> str:
    return (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", _normalize_quotes(text)).strip()


def _extract_grams_from_text(text: str | None) -> list[float]:
    if not text:
        return []
    return [float(m) for m in _GRAM_RE.findall(text)]


def extract_oils_in_text(text: str | None) -> list[str]:
    """Return deduplicated oil types present in an ingredients or claim string."""
    if not text:
        return []
    lowered = text.lower()
    found: list[str] = []
    for oil in _OIL_NAMES:
        if re.search(rf"\b{re.escape(oil)}\b", lowered):
            found.append(oil)
    return found


def extract_oil_phrases(text: str | None) -> list[str]:
    """Extract verbatim oil blend phrases (e.g. 'Rapeseed & Sunflower Oil')."""
    if not text:
        return []
    return [m.group(0).strip() for m in _OIL_PHRASE_RE.finditer(text)]


def _align_weight_change(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
    questions: list[OpenQuestion],
) -> AlignmentMatch:
    weight_elements = inventory.get_by_category("net_weight")
    matched_ids = [el.element_id for el in weight_elements]

    # Catch stray weight mentions printed inside other blocks (e.g., pack callouts)
    if intent.numeric_old_g is not None:
        old_g_int = f"{intent.numeric_old_g:g}"
        for el in inventory.elements:
            if el.element_id in matched_ids or el.category in ("servings", "nutrition_table"):
                continue
            if el.exact_text and re.search(rf"\b{re.escape(old_g_int)}\s*g\b", el.exact_text, re.IGNORECASE):
                matched_ids.append(el.element_id)

    if not matched_ids:
        questions.append(
            OpenQuestion(
                question_id="AQ",
                rule_id="ALIGN_WEIGHT_NOT_FOUND",
                issue_type="conflict",
                topic="weight",
                related_element_ids=[],
                artwork_evidence="No net weight element located in extracted artwork inventory.",
                email_evidence=intent.email_quote,
                question_text=(
                    f"Email requests changing net weight to {intent.new_value_mentioned or intent.summary}, "
                    "but no net weight declaration was found on the artwork. Confirm exact location(s) to update."
                ),
                suggested_options=[
                    "Front panel bottom-left and Back panel bottom-right",
                    "Specify exact panel coordinates manually",
                ],
                blocking=True,
            )
        )
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=[],
            status="not_found_on_pack",
            notes="No net_weight elements detected on artwork.",
        )

    # Check for premise conflict between email's old weight and actual printed weights
    printed_weights: list[float] = []
    for el_id in matched_ids:
        el = inventory.get_by_id(el_id)
        if el and el.category == "net_weight":
            printed_weights.extend(_extract_grams_from_text(el.exact_text))
    if not printed_weights and inventory.net_weight_g:
        printed_weights.append(inventory.net_weight_g)

    if intent.numeric_old_g is not None and printed_weights:
        mismatched = [w for w in printed_weights if abs(w - intent.numeric_old_g) > 0.5]
        if mismatched:
            evidence = "; ".join(
                f"{el.location_label}: '{el.display_value()}'"
                for el in weight_elements
            )
            questions.append(
                OpenQuestion(
                    question_id="AQ",
                    rule_id="ALIGN_WEIGHT_CONFLICT",
                    issue_type="conflict",
                    topic="weight",
                    related_element_ids=matched_ids,
                    artwork_evidence=evidence,
                    email_evidence=intent.email_quote,
                    question_text=(
                        f"Email refers to current weight '{intent.numeric_old_g:g} g', "
                        f"but artwork prints {', '.join(f'{w:g} g' for w in sorted(set(printed_weights)))}. "
                        f"Confirm this is the correct artwork file and that all weight panels should move to "
                        f"'{intent.new_value_mentioned or intent.numeric_new_g}'."
                    ),
                    suggested_options=[
                        f"Artwork is correct — update printed weight(s) to {intent.new_value_mentioned or f'{intent.numeric_new_g:g} g'}",
                        "Pause brief — wrong artwork file uploaded",
                    ],
                    blocking=True,
                )
            )
            return AlignmentMatch(
                intent_id=intent.intent_id,
                matched_element_ids=matched_ids,
                status="conflict",
                notes=f"Email old weight ({intent.numeric_old_g:g} g) conflicts with printed weight(s) {printed_weights}.",
            )

    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=matched_ids,
        status="exact_match",
        notes=f"Matched {len(matched_ids)} net weight occurrence(s) across artwork panels.",
    )


def _align_oil_change(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
    questions: list[OpenQuestion],
) -> AlignmentMatch:
    ing_elements = inventory.get_by_category("ingredients")
    oil_claim_elements = [
        el
        for el in inventory.elements
        if el.category in ("flavor_claim", "marketing_copy", "dietary_badge")
        and el.exact_text
        and "oil" in el.exact_text.lower()
    ]
    matched_ids = [el.element_id for el in ing_elements + oil_claim_elements]

    combined_ing_text = " ".join(
        el.exact_text for el in ing_elements if el.exact_text
    ) or (inventory.ingredients_raw or "")
    oils_on_pack = extract_oils_in_text(combined_ing_text)
    target_oils = extract_oils_in_text(intent.new_value_mentioned or intent.summary)
    primary_target = target_oils[0] if target_oils else "sunflower"

    if not ing_elements:
        questions.append(
            OpenQuestion(
                question_id="AQ",
                rule_id="ALIGN_OIL_NO_INGREDIENTS",
                issue_type="conflict",
                topic="recipe_nutrition",
                related_element_ids=[],
                artwork_evidence="No ingredients block found in artwork inventory.",
                email_evidence=intent.email_quote,
                question_text="Email specifies an oil reformulation, but no ingredients list was detected on the pack. Confirm exact ingredient text to update.",
                suggested_options=["Provide updated ingredients list verbatim"],
                blocking=True,
            )
        )
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=matched_ids,
            status="not_found_on_pack",
            notes="Ingredients block missing from artwork inventory.",
        )

    other_oils = [o for o in oils_on_pack if o != primary_target]

    # Conflict if pack already lists ONLY the target oil (nothing to simplify) or lists no oils at all
    if not oils_on_pack or (primary_target in oils_on_pack and not other_oils):
        pack_summary = (
            f"Only '{primary_target} oil' found"
            if primary_target in oils_on_pack
            else "No oil ingredient detected in printed ingredients list"
        )
        questions.append(
            OpenQuestion(
                question_id="AQ",
                rule_id="ALIGN_OIL_CONFLICT",
                issue_type="conflict",
                topic="recipe_nutrition",
                related_element_ids=matched_ids,
                artwork_evidence=f"{pack_summary}: {combined_ing_text[:220]}",
                email_evidence=intent.email_quote,
                question_text=(
                    f"Email states '{intent.summary}', but artwork shows: {pack_summary}. "
                    "Confirm whether any oil edit is actually needed on this version of the pack."
                ),
                suggested_options=[
                    f"Leave oil ingredient as '{primary_target.title()} Oil' (no edit needed)",
                    "Replace/add exact oil wording (specify below)",
                ],
                blocking=True,
            )
        )
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=matched_ids,
            status="conflict",
            notes=f"Oil simplification premise mismatch: {pack_summary}.",
        )

    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=matched_ids,
        status="exact_match",
        notes=f"Found oils {oils_on_pack} on pack; removing {other_oils} to keep {primary_target} oil only.",
    )


def _align_sweetener_swap(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
    questions: list[OpenQuestion],
) -> AlignmentMatch:
    old_kw = (intent.old_value_mentioned or "honey").strip().lower()
    # Simplify e.g. "wildflower honey" -> check both full term and base keyword
    search_terms = [old_kw]
    if "honey" in old_kw and "honey" not in search_terms:
        search_terms.append("honey")

    ing_elements = inventory.get_by_category("ingredients")
    matched_ing_ids: list[str] = []
    for el in ing_elements:
        haystack = (el.exact_text or "").lower()
        if any(term in haystack for term in search_terms):
            matched_ing_ids.append(el.element_id)

    # Also locate non-ingredient mentions (handled in detail by CPG_07, linked here for traceability)
    extra_hits = [
        el.element_id
        for el in inventory.elements
        if el.element_id not in matched_ing_ids
        and el.category != "ingredients"
        and any(term in el.display_value().lower() for term in search_terms)
    ]
    all_matched = matched_ing_ids + extra_hits

    if not matched_ing_ids:
        ing_evidence = (
            ing_elements[0].display_value()[:220]
            if ing_elements
            else (inventory.ingredients_raw or "No ingredients list extracted")
        )
        questions.append(
            OpenQuestion(
                question_id="AQ",
                rule_id="ALIGN_SWEETENER_CONFLICT",
                issue_type="conflict",
                topic="recipe_nutrition",
                related_element_ids=[el.element_id for el in ing_elements] or all_matched,
                artwork_evidence=ing_evidence,
                email_evidence=intent.email_quote,
                question_text=(
                    f"Email requests replacing '{intent.old_value_mentioned or 'honey'}' with "
                    f"'{intent.new_value_mentioned or 'new sweetener'}', but '{old_kw}' was not found "
                    "in the artwork's ingredients list. Confirm which sweetener on the pack should be replaced."
                ),
                suggested_options=[
                    f"Add '{intent.new_value_mentioned or 'Date Syrup'}' in place of existing sweetener",
                    "Pause — verify artwork version before editing ingredients",
                ],
                blocking=True,
            )
        )
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=all_matched or [el.element_id for el in ing_elements],
            status="conflict",
            notes=f"'{old_kw}' not found verbatim in printed ingredients list.",
        )

    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=all_matched,
        status="exact_match",
        notes=f"Matched '{old_kw}' in {len(matched_ing_ids)} ingredient block(s) and {len(extra_hits)} additional pack element(s).",
    )


def _align_copy_change(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
    questions: list[OpenQuestion],
) -> AlignmentMatch:
    target_old = _normalize_ws(intent.old_value_mentioned or "")
    candidates = inventory.get_by_category("marketing_copy", "flavor_claim")
    if not candidates:
        candidates = [el for el in inventory.elements if el.exact_text]

    best_el: ArtworkElement | None = None
    best_ratio = 0.0
    exact_hits: list[ArtworkElement] = []

    for el in candidates:
        el_text = _normalize_ws(el.exact_text or "")
        if not el_text or not target_old:
            continue
        if el_text == target_old or target_old in el_text:
            exact_hits.append(el)
            continue
        ratio = SequenceMatcher(None, target_old.lower(), el_text.lower()).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_el = el

    if exact_hits:
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=[el.element_id for el in exact_hits],
            status="exact_match",
            notes=f"Exact verbatim copy match across {len(exact_hits)} element(s).",
        )

    if best_el is not None and best_ratio >= 0.65:
        questions.append(
            OpenQuestion(
                question_id="AQ",
                rule_id="ALIGN_COPY_MISMATCH",
                issue_type="conflict",
                topic="copy",
                related_element_ids=[best_el.element_id],
                artwork_evidence=f"{best_el.location_label}: \"{best_el.exact_text}\"",
                email_evidence=intent.email_quote,
                question_text=(
                    f"Email quotes copy to remove as \"{intent.old_value_mentioned}\", "
                    f"but the artwork prints \"{best_el.exact_text}\" ({best_el.location_label}). "
                    f"Confirm this is the exact line to replace with \"{intent.new_value_mentioned}\"."
                ),
                suggested_options=[
                    f"Yes — replace artwork line \"{best_el.exact_text}\" with \"{intent.new_value_mentioned}\"",
                    "No — leave this line unchanged and locate different copy",
                ],
                blocking=True,
            )
        )
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=[best_el.element_id],
            status="partial_mismatch",
            notes=f"Close match ({best_ratio:.0%}) on '{best_el.element_id}', but wording/punctuation differs from email quote.",
        )

    questions.append(
        OpenQuestion(
            question_id="AQ",
            rule_id="ALIGN_COPY_NOT_FOUND",
            issue_type="conflict",
            topic="copy",
            related_element_ids=[],
            artwork_evidence=(
                "Marketing copy found on pack: "
                + (
                    "; ".join(f'"{el.exact_text}"' for el in candidates[:4] if el.exact_text)
                    or "None"
                )
            ),
            email_evidence=intent.email_quote,
            question_text=(
                f"Could not locate \"{intent.old_value_mentioned}\" on the current artwork. "
                f"Confirm where \"{intent.new_value_mentioned}\" should be placed or which existing copy it replaces."
            ),
            suggested_options=[
                f"Add \"{intent.new_value_mentioned}\" as new front-panel tagline",
                "Skip this copy change — line already removed",
            ],
            blocking=True,
        )
    )
    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=[],
        status="not_found_on_pack",
        notes="Quoted marketing copy not found on artwork.",
    )


def _align_barcode_deferred(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
) -> AlignmentMatch:
    barcodes = inventory.get_by_category("barcode")
    ids = [el.element_id for el in barcodes]
    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=ids,
        status="exact_match" if ids else "not_found_on_pack",
        notes=(
            f"Matched {len(ids)} barcode element(s) for GS1 hold."
            if ids
            else "No barcode element detected on pack."
        ),
    )


def _align_generic_intent(
    inventory: ArtworkInventory,
    intent: EmailChangeIntent,
) -> AlignmentMatch:
    if intent.change_type == "ingredient_change":
        els = inventory.get_by_category("ingredients", "allergens")
        ids = [el.element_id for el in els]
        return AlignmentMatch(
            intent_id=intent.intent_id,
            matched_element_ids=ids,
            status="exact_match" if ids else "not_found_on_pack",
            notes=f"Matched {len(ids)} ingredient/allergen block(s).",
        )

    keywords = [
        tok
        for tok in re.findall(r"[a-zA-Z0-9]{4,}", (intent.old_value_mentioned or intent.summary).lower())
        if tok not in {"from", "with", "that", "this", "line", "copy", "pack", "team", "change"}
    ]
    matched_ids = [
        el.element_id
        for el in inventory.elements
        if any(kw in el.display_value().lower() for kw in keywords)
    ]
    return AlignmentMatch(
        intent_id=intent.intent_id,
        matched_element_ids=matched_ids,
        status="exact_match" if matched_ids else "not_found_on_pack",
        notes=f"Keyword alignment matched {len(matched_ids)} element(s).",
    )


def align_intents_to_inventory(
    inventory: ArtworkInventory,
    intents: list[EmailChangeIntent],
) -> tuple[list[AlignmentMatch], list[OpenQuestion]]:
    """
    Stage 3 Cross-Modal Aligner:
    Links every atomic EmailChangeIntent to all matching ArtworkElement IDs
    and emits conflict OpenQuestions whenever the email disagrees with the pack.
    """
    matches: list[AlignmentMatch] = []
    questions: list[OpenQuestion] = []

    for intent in intents:
        if intent.change_type == "weight_change":
            match = _align_weight_change(inventory, intent, questions)
        elif intent.change_type == "oil_change":
            match = _align_oil_change(inventory, intent, questions)
        elif intent.change_type == "sweetener_swap":
            match = _align_sweetener_swap(inventory, intent, questions)
        elif intent.change_type == "copy_change":
            match = _align_copy_change(inventory, intent, questions)
        elif intent.change_type == "barcode_deferred":
            match = _align_barcode_deferred(inventory, intent)
        else:
            match = _align_generic_intent(inventory, intent)
        matches.append(match)

    numbered_questions = [
        q.model_copy(update={"question_id": f"AQ{idx}"})
        for idx, q in enumerate(questions, start=1)
    ]
    return matches, numbered_questions