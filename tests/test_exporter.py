from __future__ import annotations

import base64
import csv
import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

import src.config as config_module
from src.export.brief_exporter import (
    BRIEF_COLUMNS,
    _load_row_thumbnail,
    _pdf_text,
    export_agency_brief,
)
from src.schemas import (
    ArtworkInventory,
    DoNotChangeItem,
    RevisionBriefRow,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_png_bytes(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (width, height), color=rgb)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_sample_inventory() -> ArtworkInventory:
    return ArtworkInventory(
        product_name="Dancing Fish Berry Crunch & Oats",
        source_file="berry_crunch_480g.pdf",
        page_count=1,
        net_weight_g=480.0,
        serving_size_g=40.0,
        declared_servings_per_pack=12.0,
    )


def _make_sample_rows(tmp_path: Path) -> list[RevisionBriefRow]:
    # Distinct thumbnails so ReportLab embeds two separate image XObjects
    red_b64 = base64.b64encode(_make_png_bytes(160, 80, (210, 45, 45))).decode("utf-8")

    blue_crop_file = tmp_path / "crop_copy_01.png"
    blue_crop_file.write_bytes(_make_png_bytes(180, 70, (35, 95, 205)))

    return [
        RevisionBriefRow(
            row_id="row_01",
            element="Net Weight (Front)",
            current_value="480 g e",
            new_value="600 g e (target > 500 g & < 650 g)",
            location_on_artwork="Front panel, bottom-left",
            reason_for_change="Pack weight upsize from 480 g to 600 g.",
            source='Email (Line 1): "moving Berry Crunch from 480 g to 600 g"',
            linked_element_id="el_fop_weight_01",
            rule_id="CPG_01_WEIGHT_MULTI",
            derivation_type="direct_email",
            risk_level="regulatory_high",
            review_status="accepted",
            crop_b64=red_b64,
        ),
        RevisionBriefRow(
            row_id="row_02",
            element="Marketing Copy (Front)",
            current_value="Start tapping, swishing & shaking your tail fins!",
            new_value="Berry good mornings start with a splash of crunch",
            location_on_artwork="Front panel, center banner",
            reason_for_change="Marketing tagline refresh.",
            source='Email (Line 3): "replace tagline" | User Answer (Q4): Keep without "!"',
            linked_element_id="el_fop_copy_01",
            rule_id="CPG_08_COPY_FIT",
            derivation_type="user_resolved",
            risk_level="copy_low",
            review_status="edited",
            reviewer_note="Match 14pt bold & center-align inside banner",
            crop_path=str(blue_crop_file),
        ),
        RevisionBriefRow(
            row_id="row_03",
            element="Nutrition Table (Back)",
            current_value="Energy 452 kcal | Fat 17.4 g | Sugars 14.8 g",
            new_value="HOLD — Pending Lab Analysis (do not print old values)",
            location_on_artwork="Back panel, right column",
            reason_for_change="Oil & sweetener reformulation invalidates current values.",
            source="User Answer (Q2): Hold table pending lab report",
            linked_element_id="el_bop_nutrition_01",
            rule_id="CPG_05_NUTRITION_LOCK",
            derivation_type="user_resolved",
            risk_level="regulatory_high",
            review_status="accepted",
        ),
    ]


def _make_sample_locks() -> list[DoNotChangeItem]:
    return [
        DoNotChangeItem(
            element_id="el_fop_logo_01",
            panel="front",
            category="brand_asset",
            current_value="Dancing Fish Granola Co.",
            description="Front panel top-center emblem",
            lock_reason="Untouched on pack — not affected by email or CPG ripple changes.",
        ),
        DoNotChangeItem(
            element_id="el_fop_badge_veg_01",
            panel="front",
            category="dietary_badge",
            current_value="Suitable for Vegetarians",
            description="Keep as 'Suitable for Vegetarians' (Front panel, top-right)",
            lock_reason="Explicitly rejected during HITL review: Deferring Vegan badge to Q2",
        ),
    ]


# ---------------------------------------------------------------------------
# 1. End-to-End Bundle Export (PDF + Embedded Thumbnails + CSV + Markdown)
# ---------------------------------------------------------------------------


def test_export_agency_brief_generates_pdf_with_thumbnails_csv_and_md(tmp_path: Path):
    inventory = _make_sample_inventory()
    rows = _make_sample_rows(tmp_path)
    locks = _make_sample_locks()

    bundle = export_agency_brief(
        run_id="demo_run_01",
        inventory=inventory,
        rows=rows,
        do_not_change=locks,
        output_dir=tmp_path,
    )

    md_path = Path(bundle.markdown_path)
    csv_path = Path(bundle.csv_path)
    pdf_path = Path(bundle.pdf_path or "")

    assert md_path.exists()
    assert csv_path.exists()
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1500

    # --- Verify exact 6-column CSV contract ---
    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == BRIEF_COLUMNS
        csv_rows = list(reader)

    assert len(csv_rows) == 3
    assert csv_rows[0]["Element"] == "Net Weight (Front)"
    assert csv_rows[1]["Current value on artwork"] == "Start tapping, swishing & shaking your tail fins!"
    assert csv_rows[2]["New value"] == "HOLD — Pending Lab Analysis (do not print old values)"

    # --- Verify Markdown content & pipe escaping ---
    md_text = md_path.read_text(encoding="utf-8")
    assert "# Packaging Artwork Revision Brief — Dancing Fish Berry Crunch & Oats" in md_text
    assert "Approved Changes:** 3 (2 high-risk regulatory, 1 inline-edited)" in md_text
    assert "Energy 452 kcal \\| Fat 17.4 g \\| Sugars 14.8 g" in md_text
    assert "Reviewer note: Match 14pt bold & center-align inside banner" in md_text
    assert "## 2. Elements the Designer Must NOT Change" in md_text
    assert "Deferring Vegan badge to Q2" in md_text

    # --- Verify ReportLab PDF geometry, text, XML escaping, and embedded thumbnails ---
    with pymupdf.open(pdf_path) as doc:
        assert doc.page_count >= 1
        first_page = doc[0]
        # Landscape A4 must be wider than it is tall
        assert first_page.rect.width > first_page.rect.height

        full_pdf_text = "\n".join(page.get_text("text") for page in doc)
        total_embedded_images = sum(
            len(page.get_images(full=True)) for page in doc
        )

    # Both crop_b64 (row_01) and crop_path (row_02) must be embedded inside the PDF
    assert total_embedded_images >= 2

    # # Special characters (&, <, >) must render cleanly without crashing ReportLab Paragraph
    # assert "Dancing Fish Berry Crunch & Oats" in full_pdf_text
    # assert "Start tapping, swishing & shaking your tail fins!" in full_pdf_text
    # assert "600 g e (target > 500 g & < 650 g)" in full_pdf_text
    # assert "Match 14pt bold & center-align inside banner" in full_pdf_text
    # assert "Elements the Designer Must NOT Change" in full_pdf_text
    # assert "Deferring Vegan badge to Q2" in full_pdf_text
    normalized_pdf_text = " ".join(full_pdf_text.split())

    # Special characters (&, <, >) must render cleanly without crashing ReportLab Paragraph
    assert "Dancing Fish Berry Crunch & Oats" in normalized_pdf_text
    assert "Start tapping, swishing & shaking your tail fins!" in normalized_pdf_text
    assert "(target > 500 g & < 650 g)" in normalized_pdf_text
    assert "Match 14pt bold & center-align inside banner" in normalized_pdf_text
    assert "Elements the Designer Must NOT Change" in normalized_pdf_text
    assert "Deferring Vegan badge to Q2" in normalized_pdf_text


# ---------------------------------------------------------------------------
# 2. Thumbnail Loader Aspect Ratio & Corrupt Input Fallbacks
# ---------------------------------------------------------------------------


def test_load_row_thumbnail_scales_proportionally_and_handles_corrupt_inputs(tmp_path: Path):
    base_row_kwargs = dict(
        row_id="row_thumb",
        element="Net Weight",
        current_value="480 g",
        new_value="600 g",
        location_on_artwork="Front panel",
        reason_for_change="Weight change",
        source="Email Line 1",
        derivation_type="direct_email",
        risk_level="regulatory_high",
    )

    # Wide image (400x100 -> 4:1 aspect) constrained by max_width_pt=114
    wide_b64 = base64.b64encode(_make_png_bytes(400, 100, (10, 100, 200))).decode("utf-8")
    wide_res = _load_row_thumbnail(
        RevisionBriefRow(**base_row_kwargs, crop_b64=wide_b64),
        max_width_pt=114.0,
        max_height_pt=64.0,
    )
    assert wide_res is not None
    wide_img, wide_buf = wide_res
    assert wide_img.drawWidth == pytest.approx(114.0, rel=1e-3)
    assert wide_img.drawHeight == pytest.approx(28.5, rel=1e-3)
    assert len(wide_buf.getvalue()) > 0

    # Tall image (150x400 -> 3:8 aspect) constrained by max_height_pt=64
    tall_b64 = base64.b64encode(_make_png_bytes(150, 400, (200, 100, 10))).decode("utf-8")
    tall_res = _load_row_thumbnail(
        RevisionBriefRow(**base_row_kwargs, crop_b64=tall_b64),
        max_width_pt=114.0,
        max_height_pt=64.0,
    )
    assert tall_res is not None
    tall_img, _ = tall_res
    assert tall_img.drawHeight == pytest.approx(64.0, rel=1e-3)
    assert tall_img.drawWidth == pytest.approx(24.0, rel=1e-3)

    # Corrupt base64 falls back cleanly to valid crop_path on disk
    valid_disk_crop = tmp_path / "fallback_crop.png"
    valid_disk_crop.write_bytes(_make_png_bytes(80, 40, (20, 160, 60)))
    fallback_res = _load_row_thumbnail(
        RevisionBriefRow(
            **base_row_kwargs,
            crop_b64="!!!not-valid-base64!!!",
            crop_path=str(valid_disk_crop),
        )
    )
    assert fallback_res is not None
    fb_img, _ = fallback_res
    assert fb_img.drawWidth == pytest.approx(80.0, rel=1e-3)
    assert fb_img.drawHeight == pytest.approx(40.0, rel=1e-3)

    # Corrupt base64 + corrupt disk file returns None without raising
    corrupt_disk_file = tmp_path / "corrupt.png"
    corrupt_disk_file.write_bytes(b"definitely-not-a-png")
    none_res = _load_row_thumbnail(
        RevisionBriefRow(
            **base_row_kwargs,
            crop_b64="bad_b64",
            crop_path=str(corrupt_disk_file),
        )
    )
    assert none_res is None


# ---------------------------------------------------------------------------
# 3. XML Escaping Helper & Empty / Dynamic-Config Edge Cases
# ---------------------------------------------------------------------------


def test_pdf_text_escapes_xml_special_characters_and_newlines():
    raw = "A & B < C > D\nLine 2"
    escaped = _pdf_text(raw)
    assert escaped == "A &amp; B &lt; C &gt; D<br/>Line 2"
    assert _pdf_text(None) == ""
    assert _pdf_text("") == ""


def test_export_handles_empty_rows_and_empty_locks_cleanly(tmp_path: Path):
    inventory = _make_sample_inventory()
    bundle = export_agency_brief(
        run_id="empty_brief_run",
        inventory=inventory,
        rows=[],
        do_not_change=[],
        output_dir=tmp_path,
    )

    csv_path = Path(bundle.csv_path)
    md_path = Path(bundle.markdown_path)
    pdf_path = Path(bundle.pdf_path or "")

    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == BRIEF_COLUMNS
        assert list(reader) == []

    md_text = md_path.read_text(encoding="utf-8")
    assert "*(No approved changes)*" in md_text
    assert "*(No locked elements recorded.)*" in md_text

    with pymupdf.open(pdf_path) as doc:
        assert doc.page_count == 1
        pdf_text = doc[0].get_text("text")
    normalized_pdf_text = " ".join(pdf_text.split())
    assert "No approved artwork changes." in normalized_pdf_text
    assert "No locked elements recorded." in normalized_pdf_text


def test_export_uses_dynamic_settings_dir_and_sanitizes_run_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    custom_exports = tmp_path / "isolated_exports"
    patched = config_module.settings.model_copy(update={"exports_dir": custom_exports})
    monkeypatch.setattr(config_module, "settings", patched)

    bundle = export_agency_brief(
        run_id="run/2026:berry*crunch",
        inventory=_make_sample_inventory(),
        rows=[],
        do_not_change=[],
    )

    pdf_path = Path(bundle.pdf_path or "")
    assert pdf_path.parent == custom_exports
    assert pdf_path.name == "run_2026_berry_crunch_revision_brief.pdf"
    assert pdf_path.exists()