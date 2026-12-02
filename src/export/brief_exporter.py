from __future__ import annotations

import base64
import csv
import io
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, StyleSheet1, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

import src.config as config_module
from src.schemas import (
    ArtworkInventory,
    DoNotChangeItem,
    ExportBundle,
    RevisionBriefRow,
)

BRIEF_COLUMNS: list[str] = [
    "Element",
    "Current value on artwork",
    "New value",
    "Location on artwork",
    "Reason for change",
    "Source",
]

# Palette (clean agency-ready navy / slate / semantic risk tones)
_NAVY = colors.HexColor("#102A43")
_SLATE_DARK = colors.HexColor("#243B53")
_SLATE_MID = colors.HexColor("#486581")
_SLATE_LIGHT = colors.HexColor("#F0F4F8")
_BORDER = colors.HexColor("#BCCCDC")
_ROW_ALT = colors.HexColor("#F8FAFC")
_WHITE = colors.white
_ACCENT = colors.HexColor("#4F46E5")

_RISK_META: dict[str, tuple[str, str]] = {
    "regulatory_high": ("REGULATORY HIGH", "#B91C1C"),
    "brand_medium": ("BRAND MEDIUM", "#B45309"),
    "copy_low": ("COPY LOW", "#1D4ED8"),
}

_STATUS_META: dict[str, tuple[str, str]] = {
    "accepted": ("ACCEPTED", "#15803D"),
    "edited": ("EDITED", "#6D28D9"),
    "pending": ("PENDING", "#64748B"),
    "rejected": ("REJECTED", "#B91C1C"),
}


# ---------------------------------------------------------------------------
# Formatting & Thumbnail Helpers
# ---------------------------------------------------------------------------


def _safe_slug(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", raw).strip("_") or "brief"


def _md_escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def _pdf_text(value: str | None) -> str:
    """Safely XML-escape text for ReportLab Paragraph and preserve line breaks."""
    if not value:
        return ""
    return xml_escape(value.strip()).replace("\n", "<br/>")


def _load_row_thumbnail(
    row: RevisionBriefRow,
    max_width_pt: float = 114.0,
    max_height_pt: float = 64.0,
) -> tuple[RLImage, io.BytesIO] | None:
    """
    Decode a row's cropped artwork thumbnail (preferring crop_b64, falling back to crop_path)
    into an aspect-ratio-preserving ReportLab Image flowable.
    Returns `(RLImage, buffer)` so the caller keeps the BytesIO stream alive through doc.build().
    """
    raw_bytes: bytes | None = None

    if row.crop_b64:
        try:
            raw_bytes = base64.b64decode(row.crop_b64)
        except Exception:
            raw_bytes = None

    if raw_bytes is None and row.crop_path:
        crop_file = Path(row.crop_path)
        if crop_file.exists() and crop_file.is_file():
            try:
                raw_bytes = crop_file.read_bytes()
            except Exception:
                raw_bytes = None

    if not raw_bytes:
        return None

    try:
        with PILImage.open(io.BytesIO(raw_bytes)) as pil_img:
            rgb_img = pil_img.convert("RGB")
            orig_w, orig_h = rgb_img.size
            if orig_w <= 0 or orig_h <= 0:
                return None

            # Normalize to clean PNG buffer so ReportLab never trips on exotic encodings
            png_buf = io.BytesIO()
            rgb_img.save(png_buf, format="PNG")
            png_buf.seek(0)
    except Exception:
        return None

    scale = min(max_width_pt / float(orig_w), max_height_pt / float(orig_h), 1.0)
    draw_w = max(18.0, orig_w * scale)
    draw_h = max(14.0, orig_h * scale)

    rl_img = RLImage(png_buf, width=draw_w, height=draw_h)
    rl_img.hAlign = "LEFT"
    return rl_img, png_buf


# ---------------------------------------------------------------------------
# CSV & Markdown Writers
# ---------------------------------------------------------------------------


def write_brief_csv(rows: list[RevisionBriefRow], csv_path: Path) -> Path:
    """Write the exact 6-column agency revision brief as UTF-8 CSV."""
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=BRIEF_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.to_brief_dict())
    return csv_path


def write_brief_markdown(
    run_id: str,
    inventory: ArtworkInventory,
    rows: list[RevisionBriefRow],
    do_not_change: list[DoNotChangeItem],
    md_path: Path,
    generated_at: str,
) -> Path:
    """Write the complete agency revision brief and Do-Not-Change manifest as Markdown."""
    high_risk_count = sum(1 for r in rows if r.risk_level == "regulatory_high")
    edited_count = sum(1 for r in rows if r.review_status == "edited")
    rejected_locks = [
        item
        for item in do_not_change
        if "rejected" in item.lock_reason.lower()
        or "explicitly kept unchanged" in item.lock_reason.lower()
    ]

    lines: list[str] = [
        f"# Packaging Artwork Revision Brief — {inventory.product_name}",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Source Artwork:** `{Path(inventory.source_file).name if inventory.source_file else 'N/A'}`",
        f"- **Generated (UTC):** {generated_at}",
        f"- **Approved Changes:** {len(rows)} ({high_risk_count} high-risk regulatory, {edited_count} inline-edited)",
        f"- **Locked Do-Not-Change Elements:** {len(do_not_change)} ({len(rejected_locks)} explicit reviewer exclusions)",
        "",
        "## 1. Approved Artwork Changes",
        "",
        "| Element | Current value on artwork | New value | Location on artwork | Reason for change | Source |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    if rows:
        for row in rows:
            d = row.to_brief_dict()
            new_val = d["New value"]
            if row.reviewer_note:
                new_val = f"{new_val} (Reviewer note: {row.reviewer_note})"
            lines.append(
                f"| {_md_escape(d['Element'])} "
                f"| {_md_escape(d['Current value on artwork'])} "
                f"| {_md_escape(new_val)} "
                f"| {_md_escape(d['Location on artwork'])} "
                f"| {_md_escape(d['Reason for change'])} "
                f"| {_md_escape(d['Source'])} |"
            )
    else:
        lines.append("| *(No approved changes)* | — | — | — | — | — |")

    lines.extend(
        [
            "",
            "## 2. Elements the Designer Must NOT Change",
            "",
        ]
    )

    if do_not_change:
        for item in do_not_change:
            lines.append(
                f"- **[{item.panel.upper()}] {item.category}** (`{item.element_id}`): "
                f"Keep `{item.current_value}` — *{item.lock_reason}*"
            )
    else:
        lines.append("- *(No locked elements recorded.)*")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path


# ---------------------------------------------------------------------------
# ReportLab Landscape PDF Writer (6-Column Table + Cropped Thumbnails)
# ---------------------------------------------------------------------------


def _build_pdf_styles() -> dict[str, ParagraphStyle]:
    base: StyleSheet1 = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "BriefTitle",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=20,
            textColor=_NAVY,
            spaceAfter=4,
        ),
        "subtitle": ParagraphStyle(
            "BriefSubtitle",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=_SLATE_MID,
            spaceAfter=10,
        ),
        "section": ParagraphStyle(
            "BriefSection",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            textColor=_SLATE_DARK,
            spaceBefore=10,
            spaceAfter=6,
        ),
        "th": ParagraphStyle(
            "BriefTableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=10.5,
            textColor=_WHITE,
        ),
        "cell": ParagraphStyle(
            "BriefCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10.5,
            textColor=colors.HexColor("#1F2933"),
            wordWrap="CJK",
        ),
        "cell_bold": ParagraphStyle(
            "BriefCellBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.2,
            leading=10.5,
            textColor=_NAVY,
            wordWrap="CJK",
        ),
        "cell_small": ParagraphStyle(
            "BriefCellSmall",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.2,
            leading=9.2,
            textColor=_SLATE_MID,
            wordWrap="CJK",
        ),
        "kpi_label": ParagraphStyle(
            "KpiLabel",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.2,
            leading=9,
            textColor=_SLATE_MID,
        ),
        "kpi_value": ParagraphStyle(
            "KpiValue",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=13,
            textColor=_NAVY,
        ),
    }


def _draw_page_footer(canvas, doc, run_id: str, product_name: str) -> None:
    canvas.saveState()
    canvas.setStrokeColor(_BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(doc.leftMargin, 10 * mm, doc.pagesize[0] - doc.rightMargin, 10 * mm)

    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(_SLATE_MID)
    canvas.drawString(
        doc.leftMargin,
        6 * mm,
        f"Artwork Revision Brief  |  {product_name}  |  Run: {run_id}",
    )
    canvas.drawRightString(
        doc.pagesize[0] - doc.rightMargin,
        6 * mm,
        f"Page {doc.page}",
    )
    canvas.restoreState()


def write_brief_pdf(
    run_id: str,
    inventory: ArtworkInventory,
    rows: list[RevisionBriefRow],
    do_not_change: list[DoNotChangeItem],
    pdf_path: Path,
    generated_at: str,
) -> Path:
    """
    Generate an agency-ready Landscape A4 PDF containing:
    - Executive summary strip (product, run ID, risk/approval totals)
    - Exact 6-column Revision Brief table with embedded cropped artwork thumbnails
    - Grounded 'Elements the Designer Must NOT Change' manifest
    """
    styles = _build_pdf_styles()
    # Keep thumbnail BytesIO buffers alive until doc.build() completes
    retained_buffers: list[io.BytesIO] = []

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=landscape(A4),
        leftMargin=28,
        rightMargin=28,
        topMargin=26,
        bottomMargin=36,
        title=f"Artwork Revision Brief - {inventory.product_name}",
        author="Packaging Revision Brief Assistant",
    )

    story: list[Any] = []

    # 1. Header Banner
    source_name = Path(inventory.source_file).name if inventory.source_file else "N/A"
    story.append(
        Paragraph(
            f"Packaging Artwork Revision Brief — {_pdf_text(inventory.product_name)}",
            styles["title"],
        )
    )
    story.append(
        Paragraph(
            f"<b>Source Artwork:</b> {_pdf_text(source_name)} &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"<b>Run ID:</b> {_pdf_text(run_id)} &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"<b>Generated (UTC):</b> {_pdf_text(generated_at)}",
            styles["subtitle"],
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.6, color=_ACCENT, spaceBefore=0, spaceAfter=6))

    # 2. KPI Summary Strip (Total width = 785 pt on Landscape A4)
    high_risk = sum(1 for r in rows if r.risk_level == "regulatory_high")
    edited = sum(1 for r in rows if r.review_status == "edited")
    explicit_exclusions = sum(
        1
        for item in do_not_change
        if "rejected" in item.lock_reason.lower()
        or "explicitly kept unchanged" in item.lock_reason.lower()
    )

    kpi_cells = [
        [
            Paragraph("APPROVED CHANGES", styles["kpi_label"]),
            Paragraph("HIGH-RISK REGULATORY", styles["kpi_label"]),
            Paragraph("INLINE EDITS APPLIED", styles["kpi_label"]),
            Paragraph("DO-NOT-CHANGE LOCKS", styles["kpi_label"]),
            Paragraph("REVIEWER EXCLUSIONS", styles["kpi_label"]),
        ],
        [
            Paragraph(str(len(rows)), styles["kpi_value"]),
            Paragraph(
                f'<font color="#B91C1C">{high_risk}</font>', styles["kpi_value"]
            ),
            Paragraph(str(edited), styles["kpi_value"]),
            Paragraph(str(len(do_not_change)), styles["kpi_value"]),
            Paragraph(str(explicit_exclusions), styles["kpi_value"]),
        ],
    ]
    kpi_table = Table(kpi_cells, colWidths=[157, 157, 157, 157, 157])
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _SLATE_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.6, _BORDER),
                ("LINEBEFORE", (1, 0), (-1, -1), 0.4, _BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(kpi_table)
    story.append(Spacer(1, 8))

    # 3. Section 1 — Exact 6-Column Revision Brief Table (total width = 785 pt)
    story.append(Paragraph("1. Approved Artwork Changes", styles["section"]))

    brief_col_widths = [105, 140, 155, 130, 130, 125]
    table_data: list[list[Any]] = [
        [Paragraph(_pdf_text(col), styles["th"]) for col in BRIEF_COLUMNS]
    ]

    if rows:
        for row in rows:
            risk_label, risk_hex = _RISK_META.get(
                row.risk_level, (row.risk_level.upper(), "#486581")
            )
            status_label, status_hex = _STATUS_META.get(
                row.review_status, (row.review_status.upper(), "#486581")
            )

            # Col 1: Element + Risk & Status badges
            el_html = (
                f"<b>{_pdf_text(row.element)}</b><br/>"
                f'<font size="6.5" color="{risk_hex}"><b>{risk_label}</b></font> '
                f'<font size="6.5" color="{status_hex}">[{status_label}]</font>'
            )
            if row.rule_id:
                el_html += (
                    f'<br/><font size="6.5" color="#627D98">{_pdf_text(row.rule_id)}</font>'
                )

            # Col 2: Current value on artwork
            curr_para = Paragraph(_pdf_text(row.current_value), styles["cell"])

            # Col 3: New value (+ reviewer note when edited)
            new_html = f"<b>{_pdf_text(row.new_value)}</b>"
            if row.reviewer_note:
                new_html += (
                    f'<br/><font size="7" color="#6D28D9">'
                    f"<i>Note: {_pdf_text(row.reviewer_note)}</i></font>"
                )
            new_para = Paragraph(new_html, styles["cell"])

            # Col 4: Location on artwork + embedded cropped thumbnail
            loc_flowables: list[Any] = [
                Paragraph(_pdf_text(row.location_on_artwork), styles["cell"])
            ]
            thumb = _load_row_thumbnail(row, max_width_pt=114.0, max_height_pt=62.0)
            if thumb is not None:
                rl_img, buf = thumb
                retained_buffers.append(buf)
                loc_flowables.append(Spacer(1, 3))
                loc_flowables.append(rl_img)

            # Col 5: Reason for change
            reason_para = Paragraph(_pdf_text(row.reason_for_change), styles["cell"])

            # Col 6: Source provenance
            source_para = Paragraph(_pdf_text(row.source), styles["cell_small"])

            table_data.append(
                [
                    Paragraph(el_html, styles["cell"]),
                    curr_para,
                    new_para,
                    loc_flowables,
                    reason_para,
                    source_para,
                ]
            )
    else:
        table_data.append(
            [
                Paragraph("<i>No approved artwork changes.</i>", styles["cell"]),
                Paragraph("—", styles["cell"]),
                Paragraph("—", styles["cell"]),
                Paragraph("—", styles["cell"]),
                Paragraph("—", styles["cell"]),
                Paragraph("—", styles["cell"]),
            ]
        )

    brief_table = Table(
        table_data,
        colWidths=brief_col_widths,
        repeatRows=1,
    )
    brief_table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), _WHITE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.75, _NAVY),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, _BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    for r_idx in range(1, len(table_data)):
        if r_idx % 2 == 0:
            brief_table_style.append(("BACKGROUND", (0, r_idx), (-1, r_idx), _ROW_ALT))
    brief_table.setStyle(TableStyle(brief_table_style))
    story.append(brief_table)

    # 4. Section 2 — Grounded "Do Not Change" Manifest
    story.append(Spacer(1, 12))
    story.append(HRFlowable(width="100%", thickness=0.6, color=_BORDER, spaceAfter=6))

    lock_header = Paragraph(
        "2. Elements the Designer Must NOT Change (Locked Manifest)",
        styles["section"],
    )

    lock_col_widths = [135, 115, 285, 250]
    lock_data: list[list[Any]] = [
        [
            Paragraph("Panel &amp; Category", styles["th"]),
            Paragraph("Element ID", styles["th"]),
            Paragraph("Current Value to Preserve", styles["th"]),
            Paragraph("Lock Reason", styles["th"]),
        ]
    ]

    excluded_row_indices: list[int] = []
    if do_not_change:
        for idx, item in enumerate(do_not_change, start=1):
            is_explicit = (
                "rejected" in item.lock_reason.lower()
                or "explicitly kept unchanged" in item.lock_reason.lower()
            )
            if is_explicit:
                excluded_row_indices.append(idx)

            panel_cat_html = (
                f"<b>{_pdf_text(item.panel.upper())}</b><br/>"
                f"{_pdf_text(item.category.replace('_', ' ').title())}"
            )
            lock_data.append(
                [
                    Paragraph(panel_cat_html, styles["cell"]),
                    Paragraph(_pdf_text(item.element_id), styles["cell_small"]),
                    Paragraph(_pdf_text(item.current_value), styles["cell"]),
                    Paragraph(_pdf_text(item.lock_reason), styles["cell_small"]),
                ]
            )
    else:
        lock_data.append(
            [
                Paragraph("—", styles["cell"]),
                Paragraph("—", styles["cell"]),
                Paragraph("<i>No locked elements recorded.</i>", styles["cell"]),
                Paragraph("—", styles["cell"]),
            ]
        )

    lock_table = Table(
        lock_data,
        colWidths=lock_col_widths,
        repeatRows=1,
    )
    lock_style = [
        ("BACKGROUND", (0, 0), (-1, 0), _SLATE_DARK),
        ("TEXTCOLOR", (0, 0), (-1, 0), _WHITE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.65, _SLATE_DARK),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, _BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    for r_idx in range(1, len(lock_data)):
        if r_idx in excluded_row_indices:
            lock_style.append(
                ("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#FEF3C7"))
            )
        elif r_idx % 2 == 0:
            lock_style.append(("BACKGROUND", (0, r_idx), (-1, r_idx), _ROW_ALT))
    lock_table.setStyle(TableStyle(lock_style))

    story.append(KeepTogether([lock_header, Spacer(1, 2)]))
    story.append(lock_table)

    # Render PDF with page footer
    on_page = lambda canvas, d: _draw_page_footer(
        canvas, d, run_id=run_id, product_name=inventory.product_name
    )
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return pdf_path


# ---------------------------------------------------------------------------
# Public Entry Point Called by src/graph/nodes.py
# ---------------------------------------------------------------------------


def export_agency_brief(
    run_id: str,
    inventory: ArtworkInventory,
    rows: list[RevisionBriefRow],
    do_not_change: list[DoNotChangeItem],
    output_dir: str | Path | None = None,
) -> ExportBundle:
    """
    Generate the complete agency deliverable bundle (Markdown, CSV, and ReportLab PDF
    with embedded cropped thumbnails and Do-Not-Change manifest).
    """
    active_settings = config_module.settings
    target_dir = Path(output_dir) if output_dir else active_settings.exports_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_id = _safe_slug(run_id)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    md_path = target_dir / f"{safe_id}_revision_brief.md"
    csv_path = target_dir / f"{safe_id}_revision_brief.csv"
    pdf_path = target_dir / f"{safe_id}_revision_brief.pdf"

    write_brief_csv(rows=rows, csv_path=csv_path)
    write_brief_markdown(
        run_id=run_id,
        inventory=inventory,
        rows=rows,
        do_not_change=do_not_change,
        md_path=md_path,
        generated_at=generated_at,
    )
    write_brief_pdf(
        run_id=run_id,
        inventory=inventory,
        rows=rows,
        do_not_change=do_not_change,
        pdf_path=pdf_path,
        generated_at=generated_at,
    )

    return ExportBundle(
        markdown_path=str(md_path),
        csv_path=str(csv_path),
        pdf_path=str(pdf_path),
        generated_at=generated_at,
    )