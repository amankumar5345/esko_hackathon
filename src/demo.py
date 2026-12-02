"""Offline Berry Crunch demo fixtures and email presets.

Everything here runs locally: the demo artwork is drawn with Pillow and the
email intents are pre-extracted so the offline demo never calls an AI provider.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from src.config import settings
from src.ingestion.cropper import crop_inventory_elements
from src.schemas import ArtworkElement, ArtworkInventory, BoundingBox, EmailChangeIntent

_FALLBACK_EMAILS: dict[str, str] = {
    "default": (
        "Hi team, we are moving Berry Crunch from 480 g to 600 g from the next production run. "
        "We are also simplifying the recipe: the oil is now sunflower oil only, and we are replacing the honey with date syrup. "
        'Please remove the line "Start tapping, swishing & shaking your tail fins!" as marketing is replacing it with new copy '
        '"Berry good mornings start with a splash of crunch". '
        "The new barcode is coming from the GS1 team next week, so leave that empty for now."
    ),
    "stress_01": (
        "Hi team, we are upsizing Berry Crunch from 500 g to 650 g for the next retail run. "
        "We are also cleaning up the recipe: remove the palm oil so the oil is now sunflower oil only, "
        "and replace the maple syrup with date syrup. "
        'Please delete the tagline "Start tapping, swishing and shaking your tail fins" and replace it with '
        '"Berry good mornings start with a splash of crunch". '
        "The GS1 team will send the new barcode next Friday, so keep that space blank for now."
    ),
    "stress_02": (
        "Hi team, quick update for the upcoming retail promo run of Berry Crunch: we are moving the pack "
        "from 480 g to 580 g to fit the new shelf display, and simplifying the recipe so the oil is sunflower oil only "
        "and we are replacing the honey with date syrup. Leave the rest of the pack layout and copy as-is — "
        "this should be a super quick artwork tweak!"
    ),
}


def _read_text_or_fallback(path: Path, fallback_key: str) -> str:
    if path.exists() and path.is_file():
        content = path.read_text(encoding="utf-8").strip()
        if content:
            return content
    return _FALLBACK_EMAILS[fallback_key]


def load_email_presets() -> dict[str, dict[str, str]]:
    """Return ordered demo presets mapping display labels to key, text, and trap summary."""
    return {
        "Default Berry Crunch (480 g -> 600 g)": {
            "key": "default",
            "text": _read_text_or_fallback(
                settings.sample_inputs_dir / "product_email.txt", "default"
            ),
            "caption": (
                "Standard hackathon brief: 480 g -> 600 g (12 -> 15 servings), sunflower oil only, "
                "honey -> date syrup (QUID + Vegan + Honey claim scan), copy swap, and GS1 barcode hold."
            ),
        },
        "Stress Test 1: Conflicting Premises (500 g, Palm Oil, Maple Syrup)": {
            "key": "stress_01",
            "text": _read_text_or_fallback(
                settings.stress_tests_dir / "stress_01_conflicting_premises.txt", "stress_01"
            ),
            "caption": (
                "Triggers ALIGN_WEIGHT_CONFLICT (500 g vs 480 g), ALIGN_SWEETENER_CONFLICT (maple syrup missing), "
                "ALIGN_COPY_MISMATCH ('and' vs '&', missing '!'), and fractional servings (16.25)."
            ),
        },
        "Stress Test 2: Omitted GS1 Barcode (480 g -> 580 g)": {
            "key": "stress_02",
            "text": _read_text_or_fallback(
                settings.stress_tests_dir / "stress_02_omitted_gtin_and_ripples.txt", "stress_02"
            ),
            "caption": (
                "Escalates CPG_04_GTIN_HOLD as a regulatory conflict because email omits new barcode on a weight change, "
                "plus fractional servings (14.50), dieline (+20.8%), nutrition lock, and honey/vegan ripples."
            ),
        },
    }


# ---------------------------------------------------------------------------
# Offline Demo Pack (rendered locally with Pillow, zero network access)
# ---------------------------------------------------------------------------


def _fit_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, fill, size: int, max_w: int) -> None:
    """Draw text with the largest scalable default font size (<= size) that fits max_w."""
    font = ImageFont.load_default(size=size)
    while size > 9 and draw.textlength(text, font=font) > max_w:
        size -= 1
        font = ImageFont.load_default(size=size)
    draw.text(xy, text, fill=fill, font=font)


def create_offline_demo_pack_image(target_path: Path) -> Path:
    """
    Generate a crisp visual 2-panel Berry Crunch 480 g mockup PNG so Offline Demo Mode
    displays real cropped element thumbnails in both the Streamlit UI and ReportLab PDF.
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1400, 900), color=(250, 247, 240))
    draw = ImageDraw.Draw(img)

    # Front Panel (Left) & Back Panel (Right)
    draw.rectangle([30, 30, 680, 870], fill=(242, 234, 218), outline=(16, 42, 67), width=4)
    draw.rectangle([720, 30, 1370, 870], fill=(255, 255, 255), outline=(16, 42, 67), width=4)

    # Panel headers
    draw.rectangle([50, 50, 660, 130], fill=(16, 42, 67))
    _fit_text(draw, (80, 76), "DANCING FISH GRANOLA CO. · BERRY CRUNCH (FRONT PANEL)", fill=(255, 255, 255), size=26, max_w=568)
    draw.rectangle([740, 50, 1350, 110], fill=(36, 59, 83))
    _fit_text(draw, (770, 68), "BERRY CRUNCH · BACK OF PACK (NUTRITION & INGREDIENTS)", fill=(255, 255, 255), size=26, max_w=568)

    # Front elements
    draw.rectangle([470, 150, 650, 220], fill=(220, 252, 231), outline=(21, 128, 61), width=2)
    _fit_text(draw, (488, 174), "Suitable for Vegetarians", fill=(21, 128, 61), size=20, max_w=150)

    draw.rectangle([70, 280, 640, 370], fill=(254, 243, 199), outline=(180, 83, 9), width=2)
    _fit_text(draw, (90, 311), "Start tapping, swishing & shaking your tail fins!", fill=(120, 53, 15), size=20, max_w=538)

    draw.rectangle([360, 410, 650, 495], fill=(254, 249, 195), outline=(202, 138, 4), width=2)
    _fit_text(draw, (380, 438), "Sweetened with Wildflower Honey", fill=(133, 77, 14), size=20, max_w=258)

    draw.rectangle([65, 740, 260, 835], fill=(219, 234, 254), outline=(29, 78, 216), width=3)
    _fit_text(draw, (115, 774), "480 g e", fill=(30, 58, 138), size=30, max_w=133)

    # Back elements
    draw.rectangle([750, 140, 1340, 215], fill=(241, 245, 249), outline=(71, 85, 105), width=2)
    _fit_text(draw, (770, 166), "12 servings per pack  (Serving size: 40 g)", fill=(15, 23, 42), size=20, max_w=558)

    draw.rectangle([750, 240, 1340, 430], fill=(248, 250, 252), outline=(100, 116, 139), width=2)
    _fit_text(draw, (770, 261), "INGREDIENTS:", fill=(15, 23, 42), size=20, max_w=558)
    _fit_text(draw, (770, 291), "Rolled Oats (54%), Rapeseed & Sunflower Oil,", fill=(30, 41, 59), size=20, max_w=558)
    _fit_text(draw, (770, 321), "Wildflower Honey (9%), Freeze-Dried Berries (8%),", fill=(30, 41, 59), size=20, max_w=558)
    _fit_text(draw, (770, 351), "Pumpkin Seeds, Sea Salt.", fill=(30, 41, 59), size=20, max_w=558)

    draw.rectangle([750, 455, 1340, 620], fill=(248, 250, 252), outline=(100, 116, 139), width=2)
    _fit_text(draw, (770, 474), "NUTRITION INFORMATION (per 100 g):", fill=(15, 23, 42), size=20, max_w=558)
    _fit_text(draw, (770, 506), "Energy: 452 kcal  |  Fat: 17.4 g  |  Sat Fat: 2.1 g", fill=(30, 41, 59), size=20, max_w=558)
    _fit_text(draw, (770, 536), "Carbs: 58.2 g  |  Sugars: 14.8 g  |  Protein: 11.2 g", fill=(30, 41, 59), size=20, max_w=558)

    draw.rectangle([750, 650, 1030, 775], fill=(255, 255, 255), outline=(15, 23, 42), width=2)
    for x in range(775, 1005, 8):
        w = 4 if (x // 8) % 3 == 0 else 2
        draw.rectangle([x, 668, x + w, 740], fill=(15, 23, 42))
    _fit_text(draw, (825, 744), "5 060123 456789", fill=(15, 23, 42), size=20, max_w=193)

    draw.rectangle([1080, 680, 1340, 775], fill=(219, 234, 254), outline=(29, 78, 216), width=3)
    _fit_text(draw, (1115, 716), "Net Weight: 480 g", fill=(30, 58, 138), size=22, max_w=213)

    draw.rectangle([750, 795, 1340, 850], fill=(241, 245, 249), outline=(148, 163, 184), width=1)
    _fit_text(draw, (770, 812), "Store in a cool, dry place. Reseal pouch after opening.", fill=(51, 65, 85), size=20, max_w=558)

    # Atomic write so concurrent demo sessions never read a half-written file
    tmp_path = target_path.with_suffix(f".{os.getpid()}.tmp")
    img.save(tmp_path, format="PNG")
    os.replace(tmp_path, target_path)
    return target_path


def build_offline_demo_intents(preset_key: str) -> list[EmailChangeIntent]:
    """Return preset-matched atomic intents so all 3 demo scenarios work offline."""
    if preset_key == "stress_01":
        return [
            EmailChangeIntent(
                intent_id="intent_01",
                change_type="weight_change",
                summary="Upsize pack net weight from 500 g to 650 g.",
                old_value_mentioned="500 g",
                new_value_mentioned="650 g",
                numeric_old_g=500.0,
                numeric_new_g=650.0,
                status="confirmed",
                email_quote="Hi team, we are upsizing Berry Crunch from 500 g to 650 g for the next retail run.",
                email_line_number=1,
            ),
            EmailChangeIntent(
                intent_id="intent_02",
                change_type="oil_change",
                summary="Remove palm oil so oil is sunflower oil only.",
                old_value_mentioned="palm oil",
                new_value_mentioned="sunflower oil only",
                status="partial_spec",
                email_quote="We are also cleaning up the recipe: remove the palm oil so the oil is now sunflower oil only, and replace the maple syrup with date syrup.",
                email_line_number=2,
            ),
            EmailChangeIntent(
                intent_id="intent_03",
                change_type="sweetener_swap",
                summary="Replace maple syrup with date syrup.",
                old_value_mentioned="maple syrup",
                new_value_mentioned="date syrup",
                status="partial_spec",
                email_quote="We are also cleaning up the recipe: remove the palm oil so the oil is now sunflower oil only, and replace the maple syrup with date syrup.",
                email_line_number=2,
            ),
            EmailChangeIntent(
                intent_id="intent_04",
                change_type="copy_change",
                summary="Replace front marketing tagline.",
                old_value_mentioned="Start tapping, swishing and shaking your tail fins",
                new_value_mentioned="Berry good mornings start with a splash of crunch",
                status="confirmed",
                email_quote='Please delete the tagline "Start tapping, swishing and shaking your tail fins" and replace it with "Berry good mornings start with a splash of crunch".',
                email_line_number=3,
            ),
            EmailChangeIntent(
                intent_id="intent_05",
                change_type="barcode_deferred",
                summary="Keep barcode space blank for GS1 barcode arriving next Friday.",
                old_value_mentioned="current barcode",
                new_value_mentioned="Keep space blank for GS1 barcode arriving next Friday",
                status="deferred_placeholder",
                email_quote="The GS1 team will send the new barcode next Friday, so keep that space blank for now.",
                email_line_number=4,
            ),
        ]

    if preset_key == "stress_02":
        return [
            EmailChangeIntent(
                intent_id="intent_01",
                change_type="weight_change",
                summary="Move pack net weight from 480 g to 580 g for retail promo run.",
                old_value_mentioned="480 g",
                new_value_mentioned="580 g",
                numeric_old_g=480.0,
                numeric_new_g=580.0,
                status="confirmed",
                email_quote="Hi team, quick update for the upcoming retail promo run of Berry Crunch: we are moving the pack from 480 g to 580 g to fit the new shelf display, and simplifying the recipe so the oil is sunflower oil only and we are replacing the honey with date syrup.",
                email_line_number=1,
            ),
            EmailChangeIntent(
                intent_id="intent_02",
                change_type="oil_change",
                summary="Simplify oil blend to sunflower oil only.",
                old_value_mentioned="oil blend",
                new_value_mentioned="sunflower oil only",
                status="partial_spec",
                email_quote="Hi team, quick update for the upcoming retail promo run of Berry Crunch: we are moving the pack from 480 g to 580 g to fit the new shelf display, and simplifying the recipe so the oil is sunflower oil only and we are replacing the honey with date syrup.",
                email_line_number=1,
            ),
            EmailChangeIntent(
                intent_id="intent_03",
                change_type="sweetener_swap",
                summary="Replace honey with date syrup.",
                old_value_mentioned="honey",
                new_value_mentioned="date syrup",
                status="partial_spec",
                email_quote="Hi team, quick update for the upcoming retail promo run of Berry Crunch: we are moving the pack from 480 g to 580 g to fit the new shelf display, and simplifying the recipe so the oil is sunflower oil only and we are replacing the honey with date syrup.",
                email_line_number=1,
            ),
        ]

    # Default Berry Crunch preset
    return [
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
            summary="Remove current barcode and hold empty for GS1.",
            old_value_mentioned="current barcode",
            new_value_mentioned="Leave empty for GS1 barcode arriving next week",
            status="deferred_placeholder",
            email_quote="The new barcode is coming from the GS1 team next week, so leave that empty for now.",
            email_line_number=4,
        ),
    ]


def build_offline_demo_overrides(
    thread_id: str,
    preset_key: str = "default",
) -> tuple[str, dict[str, Any]]:
    """Build realistic Berry Crunch fixture + real cropped thumbnails for zero-API live demos."""
    demo_img_path = create_offline_demo_pack_image(settings.uploads_dir / "demo_berry_crunch_480g.png")
    W, H = 1400.0, 900.0

    def _box(x0: float, y0: float, x1: float, y1: float) -> BoundingBox:
        return BoundingBox(page=1, x0=x0 / W, y0=y0 / H, x1=x1 / W, y1=y1 / H)

    raw_inv = ArtworkInventory(
        product_name="Dancing Fish Berry Crunch Granola",
        source_file=str(demo_img_path),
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
                bbox=_box(65, 740, 260, 835),
            ),
            ArtworkElement(
                element_id="el_bop_weight_02",
                category="net_weight",
                panel="back",
                location_label="Back panel, bottom-right",
                exact_text="Net Weight: 480 g",
                bbox=_box(1080, 680, 1340, 775),
            ),
            ArtworkElement(
                element_id="el_bop_servings_01",
                category="servings",
                panel="back",
                location_label="Back panel, top of Nutrition block",
                exact_text="12 servings per pack (Serving size: 40 g)",
                bbox=_box(750, 140, 1340, 215),
            ),
            ArtworkElement(
                element_id="el_bop_ingredients_01",
                category="ingredients",
                panel="back",
                location_label="Back panel, upper-mid block",
                exact_text=(
                    "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, "
                    "Wildflower Honey (9%), Freeze-Dried Berries (8%), Pumpkin Seeds, Sea Salt."
                ),
                bbox=_box(750, 240, 1340, 430),
            ),
            ArtworkElement(
                element_id="el_bop_nutrition_01",
                category="nutrition_table",
                panel="back",
                location_label="Back panel, lower-mid Nutrition Table",
                exact_text="Energy 452 kcal | Fat 17.4 g | Sat Fat 2.1 g | Carbs 58.2 g | Sugars 14.8 g per 100 g",
                bbox=_box(750, 455, 1340, 620),
            ),
            ArtworkElement(
                element_id="el_fop_copy_01",
                category="marketing_copy",
                panel="front",
                location_label="Front panel, center banner",
                exact_text="Start tapping, swishing & shaking your tail fins!",
                bbox=_box(70, 280, 640, 370),
            ),
            ArtworkElement(
                element_id="el_fop_honey_claim_01",
                category="flavor_claim",
                panel="front",
                location_label="Front panel, mid-right callout burst",
                exact_text="Sweetened with Wildflower Honey",
                visual_description="Golden honey callout box",
                bbox=_box(360, 410, 650, 495),
            ),
            ArtworkElement(
                element_id="el_fop_badge_veg_01",
                category="dietary_badge",
                panel="front",
                location_label="Front panel, top-right corner",
                exact_text="Suitable for Vegetarians",
                visual_description="Green vegetarian badge",
                bbox=_box(470, 150, 650, 220),
            ),
            ArtworkElement(
                element_id="el_bop_barcode_01",
                category="barcode",
                panel="back",
                location_label="Back panel, bottom-left quiet zone",
                exact_text="5060123456789",
                visual_description="EAN-13 barcode",
                bbox=_box(750, 650, 1030, 775),
            ),
            ArtworkElement(
                element_id="el_fop_logo_01",
                category="brand_asset",
                panel="front",
                location_label="Front panel, top header",
                exact_text="Dancing Fish Granola Co.",
                visual_description="Brand header banner and logo",
                bbox=_box(50, 50, 660, 130),
            ),
            ArtworkElement(
                element_id="el_bop_storage_01",
                category="legal_storage",
                panel="back",
                location_label="Back panel, footer strip",
                exact_text="Store in a cool, dry place. Reseal pouch after opening.",
                bbox=_box(750, 795, 1340, 850),
            ),
        ],
    )

    cropped_inv = crop_inventory_elements(demo_img_path, raw_inv, run_id=thread_id)
    intents = build_offline_demo_intents(preset_key)
    return str(demo_img_path), {"inventory": cropped_inv, "email_intents": intents}
