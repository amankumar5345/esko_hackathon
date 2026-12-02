from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from PIL import Image, ImageDraw

import src.config as config_module
import src.ingestion.artwork_parser as artwork_parser_module
import src.ingestion.cropper as cropper_module
import src.ingestion.email_parser as email_parser_module
from src.ingestion.artwork_parser import (
    _FinePrintRefinement,
    _RawArtworkElement,
    _RawArtworkInventory,
    _extract_pdf_vector_blocks,
    _match_vector_bbox,
    _parse_box_2d,
    load_inventory_cache,
    parse_artwork,
    save_inventory_cache,
)
from src.ingestion.cropper import (
    crop_inventory_elements,
    crop_region,
    encode_image_to_base64,
    load_artwork_pages,
)
from src.ingestion.email_parser import (
    _extract_grams,
    _normalize_quotes,
    _number_email_lines,
    _resolve_line_number,
    parse_email_intents,
)
from src.schemas import (
    ArtworkElement,
    ArtworkInventory,
    BoundingBox,
    EmailChangeIntent,
    EmailExtractionResult,
)


# ---------------------------------------------------------------------------
# Offline Fixtures & Fake Structured-Output LLM Stub
# ---------------------------------------------------------------------------


class _FakeStructuredRunnable:
    def __init__(self, response: Any, call_log: list[dict[str, Any]], schema_name: str):
        self._response = response
        self._call_log = call_log
        self._schema_name = schema_name

    def invoke(self, messages: Any) -> Any:
        self._call_log.append({"schema": self._schema_name, "messages": messages})
        if callable(self._response):
            return self._response(messages)
        return self._response


class _FakeChatModel:
    """Drop-in replacement for build_chat_model() returning schema-keyed fixtures."""

    def __init__(self, responses_by_schema: dict[type, Any], call_log: list[dict[str, Any]]):
        self._responses_by_schema = responses_by_schema
        self._call_log = call_log

    def with_structured_output(self, schema: type) -> _FakeStructuredRunnable:
        if schema not in self._responses_by_schema:
            raise AssertionError(f"Unexpected structured output schema requested: {schema}")
        return _FakeStructuredRunnable(
            response=self._responses_by_schema[schema],
            call_log=self._call_log,
            schema_name=schema.__name__,
        )


@pytest.fixture()
def isolated_ingestion_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect all storage/cache paths to tmp_path so tests never touch repo storage/."""
    test_settings = config_module.settings.model_copy(
        update={
            "storage_dir": tmp_path / "storage",
            "crops_dir": tmp_path / "storage" / "crops",
            "exports_dir": tmp_path / "storage" / "exports",
            "cached_inventory_path": tmp_path / "data" / "cached_inventory.json",
            "demo_cache_mode": False,
            "crop_padding_px": 10,
            "max_crop_width_px": 200,
            "pdf_render_dpi": 144,
        }
    )
    test_settings.ensure_directories()

    monkeypatch.setattr(config_module, "settings", test_settings)
    monkeypatch.setattr(cropper_module, "settings", test_settings)
    monkeypatch.setattr(artwork_parser_module, "settings", test_settings)
    monkeypatch.setattr(email_parser_module, "settings", test_settings)
    return test_settings


@pytest.fixture()
def sample_png_path(tmp_path: Path) -> Path:
    """Create a 1000x800 PNG with distinct colored regions for deterministic crop checks."""
    img = Image.new("RGB", (1000, 800), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Red weight zone: normalized x=[0.10, 0.30], y=[0.10, 0.25]
    draw.rectangle([100, 80, 300, 200], fill=(220, 40, 40))
    # Blue ingredients zone: normalized x=[0.50, 0.90], y=[0.50, 0.80]
    draw.rectangle([500, 400, 900, 640], fill=(30, 90, 210))

    out = tmp_path / "berry_crunch_480g.png"
    img.save(out, format="PNG")
    return out


@pytest.fixture()
def sample_vector_pdf_path(tmp_path: Path) -> Path:
    """Create a real 1-page vector PDF with known text blocks at separated coordinates."""
    out = tmp_path / "berry_crunch_480g.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)

    # Top-left Front Net Weight block (~x: 40..160, y: 60..90)
    page.insert_text((48, 80), "Net Weight: 480 g e", fontsize=14)
    # Mid-pack Tagline block (~x: 60..420, y: 280..310)
    page.insert_text(
        (60, 300),
        "Start tapping, swishing & shaking your tail fins!",
        fontsize=12,
    )
    # Bottom-left Ingredients block (~x: 48..520, y: 560..620)
    page.insert_text(
        (48, 580),
        "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%).",
        fontsize=10,
    )
    doc.save(out)
    doc.close()
    return out


# ---------------------------------------------------------------------------
# 1. PNG & PDF Loading and Cropping Tests
# ---------------------------------------------------------------------------


def test_load_artwork_pages_png_pdf_and_error_cases(
    sample_png_path: Path,
    sample_vector_pdf_path: Path,
    tmp_path: Path,
):
    png_pages = load_artwork_pages(sample_png_path)
    assert len(png_pages) == 1
    assert png_pages[0].size == (1000, 800)
    assert png_pages[0].mode == "RGB"

    pdf_pages = load_artwork_pages(sample_vector_pdf_path, dpi=144)
    assert len(pdf_pages) == 1
    # 600x800 pt at 144 DPI (2x 72 pt/in) renders to 1200x1600 px
    assert pdf_pages[0].size == (1200, 1600)

    with pytest.raises(FileNotFoundError):
        load_artwork_pages(tmp_path / "missing_file.pdf")

    bad_file = tmp_path / "notes.txt"
    bad_file.write_text("not an image", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported artwork format"):
        load_artwork_pages(bad_file)


def test_crop_region_applies_padding_clamping_and_max_width(
    isolated_ingestion_settings,
    sample_png_path: Path,
):
    page = load_artwork_pages(sample_png_path)[0]

    # Blue region is 400px wide + 20px padding = 420px -> must downscale to max_crop_width_px=200
    blue_bbox = BoundingBox(page=1, x0=0.50, y0=0.50, x1=0.90, y1=0.80)
    cropped_blue = crop_region(page, blue_bbox)
    assert cropped_blue.width == 200
    assert cropped_blue.height > 0

    # Center pixel of cropped blue region must remain distinctly blue
    r, g, b = cropped_blue.getpixel((cropped_blue.width // 2, cropped_blue.height // 2))
    assert b > 180 and r < 80

    # Edge-hugging box with padding must clamp cleanly to [0, width/height]
    corner_bbox = BoundingBox(page=1, x0=0.0, y0=0.0, x1=0.05, y1=0.05)
    cropped_corner = crop_region(page, corner_bbox, padding_px=50, max_width_px=0)
    assert cropped_corner.width == 100  # 0..100 (50px box + 50px right pad, left clamped to 0)
    assert cropped_corner.height == 90  # 0..90 (40px box + 50px bottom pad, top clamped to 0)


def test_crop_inventory_elements_writes_pngs_and_valid_base64(
    isolated_ingestion_settings,
    sample_png_path: Path,
):
    inventory = ArtworkInventory(
        product_name="Berry Crunch",
        source_file=str(sample_png_path),
        page_count=1,
        elements=[
            ArtworkElement(
                element_id="el_fop_weight_01",
                category="net_weight",
                panel="front",
                location_label="Front bottom-left",
                exact_text="480 g e",
                bbox=BoundingBox(page=1, x0=0.10, y0=0.10, x1=0.30, y1=0.25),
            ),
            ArtworkElement(
                element_id="el_no_bbox_02",
                category="brand_asset",
                panel="front",
                location_label="Front top-center",
                visual_description="Brand emblem",
                bbox=None,
            ),
            ArtworkElement(
                element_id="el_out_of_range_page_03",
                category="barcode",
                panel="back",
                location_label="Page 3 missing",
                exact_text="5060123456789",
                bbox=BoundingBox(page=3, x0=0.1, y0=0.1, x1=0.3, y1=0.3),
            ),
        ],
    )

    enriched = crop_inventory_elements(sample_png_path, inventory, run_id="run/01")

    el_weight = enriched.get_by_id("el_fop_weight_01")
    assert el_weight is not None
    assert el_weight.crop_path is not None
    assert Path(el_weight.crop_path).exists()
    assert el_weight.crop_b64 is not None

    # Decode base64 back to a valid PIL Image and verify red fill inside crop
    raw_bytes = base64.b64decode(el_weight.crop_b64)
    decoded = Image.open(io.BytesIO(raw_bytes))
    r, g, b = decoded.getpixel((decoded.width // 2, decoded.height // 2))
    assert r > 180 and b < 80

    # Elements without valid bbox/page stay untouched without crashing
    assert enriched.get_by_id("el_no_bbox_02").crop_path is None
    assert enriched.get_by_id("el_out_of_range_page_03").crop_path is None


# ---------------------------------------------------------------------------
# 2. PDF Vector Extraction, BBox Snapping & Mocked parse_artwork Tests
# ---------------------------------------------------------------------------


def test_pdf_vector_extraction_and_bbox_snapping(sample_vector_pdf_path: Path):
    blocks = _extract_pdf_vector_blocks(sample_vector_pdf_path)
    assert len(blocks) >= 3

    texts = " ".join(b.text for b in blocks)
    assert "Net Weight: 480 g e" in texts
    assert "Wildflower Honey (9%)" in texts

    # Exact & substring matching snaps to the true upper-page vector coordinates
    snapped_weight = _match_vector_bbox("Net Weight: 480 g e", page=1, vector_blocks=blocks)
    assert snapped_weight is not None
    assert snapped_weight.y1 < 0.20  # Placed at y=80 on an 800pt page

    # Ingredients placed at y=580 -> lower half of page
    snapped_ing = _match_vector_bbox(
        "Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%).",
        page=1,
        vector_blocks=blocks,
    )
    assert snapped_ing is not None
    assert snapped_ing.y0 > 0.65

    # Wrong page or non-existent string returns None
    assert _match_vector_bbox("Net Weight: 480 g e", page=2, vector_blocks=blocks) is None
    assert _match_vector_bbox("Completely Unrelated Nutrition Text", page=1, vector_blocks=blocks) is None

    # Validate 0-1000 scale parser guards
    assert _parse_box_2d([100, 200, 300, 500], page=1) == BoundingBox(
        page=1, x0=0.2, y0=0.1, x1=0.5, y1=0.3
    )
    assert _parse_box_2d([500, 200, 100, 500], page=1) is None  # inverted y
    assert _parse_box_2d([100, 200], page=1) is None            # wrong length


def test_parse_artwork_pdf_snaps_to_vector_bbox_and_deduplicates_ids(
    isolated_ingestion_settings,
    sample_vector_pdf_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    call_log: list[dict[str, Any]] = []
    # Vision LLM returns a deliberately wrong bottom-right box [750, 750, 950, 950]
    # and repeats the same element_id twice to test deduplication.
    fake_raw = _RawArtworkInventory(
        product_name="Dancing Fish Berry Crunch",
        net_weight_g=480.0,
        serving_size_g=40.0,
        declared_servings_per_pack=12.0,
        ingredients_raw="Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%).",
        elements=[
            _RawArtworkElement(
                element_id="el_dup",
                category="net_weight",
                panel="front",
                location_label="Front top-left",
                exact_text="Net Weight: 480 g e",
                page=1,
                box_2d=[750, 750, 950, 950],  # deliberately inaccurate vision box
            ),
            _RawArtworkElement(
                element_id="el_dup",
                category="ingredients",
                panel="back",
                location_label="Back bottom-left",
                exact_text="Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%).",
                page=1,
                box_2d=[10, 10, 100, 100],    # deliberately inaccurate vision box
            ),
        ],
    )

    monkeypatch.setattr(
        artwork_parser_module,
        "build_chat_model",
        lambda _model: _FakeChatModel({_RawArtworkInventory: fake_raw}, call_log),
    )

    inventory = parse_artwork(
        sample_vector_pdf_path,
        run_id="pdf_snap_test",
        enable_raster_refinement=True,
    )

    # Vector PDF skips Pass 2 raster refinement -> exactly 1 LLM call
    assert len(call_log) == 1
    assert call_log[0]["schema"] == "_RawArtworkInventory"

    # Duplicate element IDs were deduplicated automatically
    ids = [el.element_id for el in inventory.elements]
    assert len(set(ids)) == 2

    # Net weight snapped to real PDF vector bbox near top (y1 < 0.20), NOT vision's 0.75..0.95
    weight_el = inventory.get_by_category("net_weight")[0]
    assert weight_el.bbox is not None
    assert weight_el.bbox.y1 < 0.20
    assert weight_el.crop_path is not None and Path(weight_el.crop_path).exists()

    # Ingredients snapped to real PDF vector bbox near bottom (y0 > 0.65), NOT vision's 0.01..0.10
    ing_el = inventory.get_by_category("ingredients")[0]
    assert ing_el.bbox is not None
    assert ing_el.bbox.y0 > 0.65


def test_parse_artwork_png_runs_fine_print_refinement_only_on_dense_categories(
    isolated_ingestion_settings,
    sample_png_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    call_log: list[dict[str, Any]] = []
    fake_raw = _RawArtworkInventory(
        product_name="Berry Crunch Raster",
        net_weight_g=480.0,
        serving_size_g=40.0,
        declared_servings_per_pack=12.0,
        ingredients_raw="Ingredients: Rolled Oats (54%), Rapseed Oil, Hony (9%).",  # garbled Pass 1 OCR
        elements=[
            _RawArtworkElement(
                element_id="el_ing_01",
                category="ingredients",
                panel="back",
                location_label="Back bottom-right",
                exact_text="Ingredients: Rolled Oats (54%), Rapseed Oil, Hony (9%).",
                page=1,
                box_2d=[500, 500, 800, 900],
            ),
            _RawArtworkElement(
                element_id="el_copy_01",
                category="marketing_copy",
                panel="front",
                location_label="Front top-left",
                exact_text="Start tapping, swishing & shaking your tail fins!",
                page=1,
                box_2d=[100, 100, 250, 300],
            ),
        ],
    )
    fake_refined = _FinePrintRefinement(
        exact_text="Ingredients: Rolled Oats (54%), Rapeseed & Sunflower Oil, Wildflower Honey (9%).",
        confidence=0.99,
    )

    monkeypatch.setattr(
        artwork_parser_module,
        "build_chat_model",
        lambda _model: _FakeChatModel(
            {
                _RawArtworkInventory: fake_raw,
                _FinePrintRefinement: fake_refined,
            },
            call_log,
        ),
    )

    inventory = parse_artwork(
        sample_png_path,
        run_id="png_refine_test",
        enable_raster_refinement=True,
    )

    # 1 Pass-1 layout scan + 1 Pass-2 zoom refinement (ingredients only; marketing_copy skipped)
    assert [c["schema"] for c in call_log] == [
        "_RawArtworkInventory",
        "_FinePrintRefinement",
    ]
    ing_el = inventory.get_by_id("el_ing_01")
    assert ing_el is not None
    assert "Wildflower Honey (9%)" in (ing_el.exact_text or "")
    assert ing_el.confidence == 0.99
    # Top-level ingredients_raw stays synchronized with refined text
    assert "Wildflower Honey (9%)" in (inventory.ingredients_raw or "")


def test_inventory_cache_roundtrip_and_demo_cache_mode_skips_llm(
    isolated_ingestion_settings,
    sample_png_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    original = ArtworkInventory(
        product_name="Cached Berry Crunch",
        source_file=str(sample_png_path),
        page_count=1,
        net_weight_g=480.0,
        elements=[
            ArtworkElement(
                element_id="el_fop_weight_01",
                category="net_weight",
                panel="front",
                location_label="Front bottom-left",
                exact_text="480 g e",
                bbox=BoundingBox(page=1, x0=0.10, y0=0.10, x1=0.30, y1=0.25),
            )
        ],
    )

    saved_path = save_inventory_cache(original)
    assert saved_path.exists()
    reloaded = load_inventory_cache(saved_path)
    assert reloaded.product_name == "Cached Berry Crunch"

    # Enable DEMO_CACHE_MODE and verify build_chat_model is NEVER invoked
    demo_settings = isolated_ingestion_settings.model_copy(update={"demo_cache_mode": True})
    monkeypatch.setattr(artwork_parser_module, "settings", demo_settings)
    monkeypatch.setattr(
        artwork_parser_module,
        "build_chat_model",
        lambda _model: (_ for _ in ()).throw(AssertionError("LLM must not be called in DEMO_CACHE_MODE")),
    )

    result = parse_artwork(sample_png_path, run_id="demo_cache_run")
    assert result.product_name == "Cached Berry Crunch"
    assert result.elements[0].crop_path is not None
    assert Path(result.elements[0].crop_path).exists()


# ---------------------------------------------------------------------------
# 3. Email Parsing, Smart Quotes & Deterministic Gram Extraction Tests
# ---------------------------------------------------------------------------


def test_email_helpers_line_numbering_quotes_and_grams():
    # Single-paragraph email splits cleanly on sentence boundaries
    paragraph = (
        'Hi team, moving Berry Crunch from 480 g to 600 g. '
        'Replace "Start tapping!" with “Berry good mornings”. '
        'Leave barcode empty for GS1.'
    )
    numbered, lines = _number_email_lines(paragraph)
    assert len(lines) == 3
    assert "[Line 1]" in numbered
    assert "[Line 3]" in numbered

    # Smart curly quotes match ASCII straight quotes cleanly
    assert _normalize_quotes("“Berry good mornings”") == '"Berry good mornings"'
    assert (
        _resolve_line_number(
            'Replace "Start tapping!" with "Berry good mornings".',
            lines,
            fallback=99,
        )
        == 2
    )

    # Deterministic gram + kilogram conversions
    assert _extract_grams("480 g") == 480.0
    assert _extract_grams("600 grams") == 600.0
    assert _extract_grams("0.6 kg") == 600.0
    assert _extract_grams("1.25 kilograms") == 1250.0
    assert _extract_grams("no weight mentioned") is None
    assert _extract_grams(None) is None


def test_parse_email_intents_backfills_grams_and_corrects_line_numbers(
    isolated_ingestion_settings,
    monkeypatch: pytest.MonkeyPatch,
):
    call_log: list[dict[str, Any]] = []
    email_text = (
        "Hi team, we are moving Berry Crunch from 480 g to 600 g from the next production run. "
        "We are also simplifying the recipe: the oil is now sunflower oil only, and we are replacing the honey with date syrup. "
        'Please remove the line "Start tapping, swishing & shaking your tail fins!" as marketing is replacing it with new copy “Berry good mornings start with a splash of crunch”. '
        "The new barcode is coming from the GS1 team next week, so leave that empty for now."
    )

    # Simulate an LLM that forgot numeric_old_g/numeric_new_g and returned wrong line numbers
    fake_extraction = EmailExtractionResult(
        intents=[
            EmailChangeIntent(
                intent_id="raw_w",
                change_type="weight_change",
                summary="Move weight from 480 g to 600 g.",
                old_value_mentioned=None,
                new_value_mentioned=None,
                numeric_old_g=None,
                numeric_new_g=None,
                status="confirmed",
                email_quote="Hi team, we are moving Berry Crunch from 480 g to 600 g from the next production run.",
                email_line_number=99,
            ),
            EmailChangeIntent(
                intent_id="raw_c",
                change_type="copy_change",
                summary="Swap marketing copy.",
                old_value_mentioned="Start tapping, swishing & shaking your tail fins!",
                new_value_mentioned="Berry good mornings start with a splash of crunch",
                status="confirmed",
                email_quote='Please remove the line "Start tapping, swishing & shaking your tail fins!" as marketing is replacing it with new copy "Berry good mornings start with a splash of crunch".',
                email_line_number=1,  # intentionally wrong
            ),
            EmailChangeIntent(
                intent_id="raw_b",
                change_type="barcode_deferred",
                summary="Hold barcode empty for GS1.",
                status="deferred_placeholder",
                email_quote="The new barcode is coming from the GS1 team next week, so leave that empty for now.",
                email_line_number=None,
            ),
        ]
    )

    monkeypatch.setattr(
        email_parser_module,
        "build_chat_model",
        lambda _model: _FakeChatModel({EmailExtractionResult: fake_extraction}, call_log),
    )

    result = parse_email_intents(email_text)
    assert len(call_log) == 1
    assert [i.intent_id for i in result.intents] == ["intent_01", "intent_02", "intent_03"]

    # Weight fallback parsed 480.0 and 600.0 straight from the verbatim email quote
    weight_intent = result.intents[0]
    assert weight_intent.numeric_old_g == 480.0
    assert weight_intent.numeric_new_g == 600.0
    assert weight_intent.email_line_number == 1

    # Curly-quote copy intent resolved back to Line 3 despite LLM returning Line 1
    assert result.intents[1].email_line_number == 3
    # Missing line number on barcode intent resolved cleanly to Line 4
    assert result.intents[2].email_line_number == 4


def test_parse_email_intents_rejects_blank_input():
    with pytest.raises(ValueError, match="cannot be empty"):
        parse_email_intents("   \n  ")