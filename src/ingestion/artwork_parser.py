from __future__ import annotations

import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

import pymupdf
from langchain_core.messages import HumanMessage, SystemMessage
from PIL import Image
from pydantic import BaseModel, Field

from src.config import settings
from src.errors import get_logger
from src.ingestion.cropper import (
    crop_inventory_elements,
    crop_region,
    encode_image_to_base64,
    load_artwork_pages,
)
from src.prompts import ARTWORK_INVENTORY_SYSTEM_PROMPT, FINE_PRINT_REFINEMENT_PROMPT
from src.schemas import (
    ArtworkElement,
    ArtworkInventory,
    BoundingBox,
    ElementCategory,
    PanelLocation,
)

_LOG = get_logger("artwork_parser")

FINE_PRINT_CATEGORIES: set[str] = {
    "ingredients",
    "nutrition_table",
    "allergens",
    "barcode",
    "servings",
}


# ---------------------------------------------------------------------------
# Internal LLM Extraction Schemas (Flat & Provider-Safe)
# ---------------------------------------------------------------------------


class _RawArtworkElement(BaseModel):
    element_id: str = Field(..., description="Unique snake_case ID e.g. el_fop_weight_01")
    category: ElementCategory
    panel: PanelLocation
    location_label: str = Field(..., description="Human-readable panel and position")
    exact_text: Optional[str] = None
    visual_description: Optional[str] = None
    page: int = Field(default=1, ge=1)
    box_2d: Optional[list[int]] = Field(
        default=None,
        description="[ymin, xmin, ymax, xmax] integers on a 0-1000 scale.",
    )
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


class _RawArtworkInventory(BaseModel):
    product_name: str
    net_weight_g: Optional[float] = None
    serving_size_g: Optional[float] = None
    declared_servings_per_pack: Optional[float] = None
    ingredients_raw: Optional[str] = None
    elements: list[_RawArtworkElement] = Field(default_factory=list)


class _FinePrintRefinement(BaseModel):
    exact_text: str
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


@dataclass
class _PdfTextBlock:
    page: int
    text: str
    bbox: BoundingBox


# ---------------------------------------------------------------------------
# Shared LLM Factory
# ---------------------------------------------------------------------------


def build_chat_model(model_name: str):
    """Instantiate the configured LangChain chat model (Google Gemini or OpenAI)."""
    api_key = settings.validate_api_key()

    if settings.llm_provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=api_key,
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout_s,
            max_retries=settings.llm_max_retries,
        )

    try:
        from langchain_openai import ChatOpenAI
    except ModuleNotFoundError as exc:  # optional dependency
        raise ModuleNotFoundError(
            "LLM_PROVIDER='openai' requires the 'langchain-openai' package (pip install langchain-openai)."
        ) from exc

    return ChatOpenAI(
        model=model_name,
        api_key=api_key,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_s,
        max_retries=settings.llm_max_retries,
    )


# ---------------------------------------------------------------------------
# PDF Vector Extraction & BBox Snapping Helpers
# ---------------------------------------------------------------------------


def _extract_pdf_vector_blocks(artwork_path: Path) -> list[_PdfTextBlock]:
    """Extract embedded vector text blocks and normalized bounding boxes from a PDF."""
    if artwork_path.suffix.lower() != ".pdf":
        return []

    blocks: list[_PdfTextBlock] = []
    with pymupdf.open(artwork_path) as doc:
        for page_index, page in enumerate(doc, start=1):
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                continue

            raw_blocks = page.get_text("blocks")
            for block in raw_blocks:
                # PyMuPDF block tuple: (x0, y0, x1, y1, text, block_no, block_type)
                x0, y0, x1, y1, text, _, block_type = block
                if block_type != 0:  # 0 = text block
                    continue
                cleaned = " ".join(text.split())
                if not cleaned:
                    continue

                nx0 = max(0.0, min(1.0, x0 / rect.width))
                ny0 = max(0.0, min(1.0, y0 / rect.height))
                nx1 = max(0.0, min(1.0, x1 / rect.width))
                ny1 = max(0.0, min(1.0, y1 / rect.height))
                if nx1 <= nx0 or ny1 <= ny0:
                    continue

                blocks.append(
                    _PdfTextBlock(
                        page=page_index,
                        text=cleaned,
                        bbox=BoundingBox(page=page_index, x0=nx0, y0=ny0, x1=nx1, y1=ny1),
                    )
                )
    return blocks


def _format_vector_context(blocks: list[_PdfTextBlock], max_chars: int = 12000) -> str:
    """Format PDF vector text blocks into a compact reference prompt."""
    if not blocks:
        return ""
    lines = ["EMBEDDED PDF VECTOR TEXT (GROUND TRUTH SPELLING & NUMBERS):"]
    total = len(lines[0])
    for idx, blk in enumerate(blocks, start=1):
        line = f"[P{blk.page} B{idx}] {blk.text}"
        if total + len(line) > max_chars:
            lines.append("... (truncated additional minor spans)")
            break
        lines.append(line)
        total += len(line)
    return "\n".join(lines)


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _match_vector_bbox(
    element_text: str | None,
    page: int,
    vector_blocks: list[_PdfTextBlock],
) -> BoundingBox | None:
    """Snap a text element to its exact PDF vector bbox when a strong match exists."""
    if not element_text or not vector_blocks:
        return None

    target = _normalize_for_match(element_text)
    if len(target) < 3:
        return None

    best_score = 0.0
    best_bbox: BoundingBox | None = None

    for blk in vector_blocks:
        if blk.page != page:
            continue
        candidate = _normalize_for_match(blk.text)
        if target == candidate:
            return blk.bbox
        if target in candidate and len(target) >= 4:
            score = 0.92
        else:
            score = SequenceMatcher(None, target, candidate).ratio()

        if score > best_score:
            best_score = score
            best_bbox = blk.bbox

    return best_bbox if best_score >= 0.78 else None


def _parse_box_2d(box_2d: list[int] | None, page: int) -> BoundingBox | None:
    """Safely convert [ymin, xmin, ymax, xmax] (0-1000) into a validated BoundingBox."""
    if not box_2d or len(box_2d) != 4:
        return None
    ymin, xmin, ymax, xmax = box_2d
    if ymax <= ymin or xmax <= xmin:
        return None
    try:
        return BoundingBox.from_1000_scale(
            ymin=float(ymin),
            xmin=float(xmin),
            ymax=float(ymax),
            xmax=float(xmax),
            page=page,
        )
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# High-Resolution Raster Fine-Print Verification Pass
# ---------------------------------------------------------------------------


def _refine_raster_fine_print(
    elements: list[ArtworkElement],
    pages: list[Image.Image],
) -> list[ArtworkElement]:
    """
    For raster artwork (no embedded PDF vector text), zoom into dense fine-print zones
    (ingredients, nutrition table, allergens, barcode) and re-read at high resolution.
    """
    llm = build_chat_model(settings.vision_model).with_structured_output(
        _FinePrintRefinement
    )

    refined_list: list[ArtworkElement] = []
    for element in elements:
        if element.category not in FINE_PRINT_CATEGORIES or element.bbox is None:
            refined_list.append(element)
            continue

        page_idx = element.bbox.page - 1
        if not (0 <= page_idx < len(pages)):
            refined_list.append(element)
            continue

        # Crop without downscaling width so 6pt print remains crisp
        zoom_crop = crop_region(
            pages[page_idx],
            element.bbox,
            padding_px=28,
            max_width_px=0,
        )
        crop_b64 = encode_image_to_base64(zoom_crop, fmt="PNG")

        message = HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        f"Element category: {element.category}\n"
                        f"Location: {element.location_label}\n"
                        f"Initial transcription to verify/correct:\n{element.exact_text or '(none)'}"
                    ),
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{crop_b64}"},
                },
            ]
        )

        try:
            result: _FinePrintRefinement = llm.invoke(
                [SystemMessage(content=FINE_PRINT_REFINEMENT_PROMPT), message]
            )
            if result.exact_text and result.exact_text.strip():
                element = element.model_copy(
                    update={
                        "exact_text": result.exact_text.strip(),
                        "confidence": result.confidence,
                    }
                )
        except Exception as exc:
            # Preserve Pass 1 transcription if Pass 2 hits a transient error (logged, not hidden)
            _LOG.warning(
                "Fine-print refinement failed for %s (%s); keeping pass-1 text.",
                element.element_id,
                type(exc).__name__,
            )

        refined_list.append(element)

    return refined_list


# ---------------------------------------------------------------------------
# Public Ingestion Entry Point + Demo Cache Helpers
# ---------------------------------------------------------------------------


def save_inventory_cache(
    inventory: ArtworkInventory,
    cache_path: str | Path | None = None,
) -> Path:
    """Persist extracted ArtworkInventory JSON for fast offline iteration or demo safety."""
    target = Path(cache_path) if cache_path else settings.cached_inventory_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(inventory.model_dump_json(indent=2), encoding="utf-8")
    return target


def load_inventory_cache(cache_path: str | Path | None = None) -> ArtworkInventory:
    """Load a previously saved ArtworkInventory fixture."""
    target = Path(cache_path) if cache_path else settings.cached_inventory_path
    raw = json.loads(target.read_text(encoding="utf-8"))
    return ArtworkInventory.model_validate(raw)


def parse_artwork(
    artwork_path: str | Path,
    run_id: str | None = None,
    enable_raster_refinement: bool = True,
    use_cache_if_enabled: bool = True,
) -> ArtworkInventory:
    """
    Stage 1 Ingestion:
    1. Loads artwork pages (PDF or PNG/JPG) and extracts embedded PDF vector text if present.
    2. Runs Vision LLM structured inventory extraction.
    3. Snaps PDF bounding boxes to vector coordinates OR runs zoomed-in raster fine-print refinement.
    4. Crops per-element PNG thumbnails via Pillow for UI and agency brief grounding.
    """
    path = Path(artwork_path)
    pages = load_artwork_pages(path)

    # Fast demo safety fallback when DEMO_CACHE_MODE=true
    if (
        use_cache_if_enabled
        and settings.demo_cache_mode
        and settings.cached_inventory_path.exists()
    ):
        cached = load_inventory_cache(settings.cached_inventory_path)
        return crop_inventory_elements(path, cached, run_id=run_id, pages=pages)

    vector_blocks = _extract_pdf_vector_blocks(path)
    has_vector_text = len(vector_blocks) > 0

    # Build multimodal message containing all artwork pages (capped width for fast upload)
    content_blocks: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"Analyze this packaging artwork file ('{path.name}', {len(pages)} page(s)) "
                "and extract the complete ArtworkInventory JSON."
            ),
        }
    ]

    if has_vector_text:
        content_blocks.append({"type": "text", "text": _format_vector_context(vector_blocks)})

    for page_num, img in enumerate(pages, start=1):
        # Resize very large pages solely for Pass 1 layout scan; cropping still uses full-res `pages`
        scan_img = img
        if scan_img.width > 1800:
            scale = 1800 / float(scan_img.width)
            scan_img = scan_img.resize(
                (1800, max(1, int(round(scan_img.height * scale)))),
                Image.Resampling.LANCZOS,
            )
        img_b64 = encode_image_to_base64(scan_img, fmt="PNG")
        content_blocks.append({"type": "text", "text": f"--- Page {page_num} ---"})
        content_blocks.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{img_b64}"},
            }
        )

    llm = build_chat_model(settings.vision_model).with_structured_output(
        _RawArtworkInventory
    )
    raw_inventory: _RawArtworkInventory = llm.invoke(
        [
            SystemMessage(content=ARTWORK_INVENTORY_SYSTEM_PROMPT),
            HumanMessage(content=content_blocks),
        ]
    )

    # Convert raw elements into strictly validated ArtworkElement models
    seen_ids: set[str] = set()
    validated_elements: list[ArtworkElement] = []

    for idx, raw_el in enumerate(raw_inventory.elements, start=1):
        if not raw_el.exact_text and not raw_el.visual_description:
            continue

        # Guarantee unique element_id even if the LLM repeats an ID
        el_id = raw_el.element_id.strip() or f"el_item_{idx:02d}"
        if el_id in seen_ids:
            el_id = f"{el_id}_{idx:02d}"
        seen_ids.add(el_id)

        page_num = max(1, min(raw_el.page, len(pages)))
        vision_bbox = _parse_box_2d(raw_el.box_2d, page=page_num)
        vector_bbox = _match_vector_bbox(raw_el.exact_text, page_num, vector_blocks)
        final_bbox = vector_bbox or vision_bbox

        validated_elements.append(
            ArtworkElement(
                element_id=el_id,
                category=raw_el.category,
                panel=raw_el.panel,
                location_label=raw_el.location_label.strip(),
                exact_text=raw_el.exact_text.strip() if raw_el.exact_text else None,
                visual_description=(
                    raw_el.visual_description.strip()
                    if raw_el.visual_description
                    else None
                ),
                bbox=final_bbox,
                confidence=raw_el.confidence,
            )
        )

    # Pass 2: Zoom into fine print when working from raster PNG/JPG or scanned PDF
    if enable_raster_refinement and not has_vector_text:
        validated_elements = _refine_raster_fine_print(validated_elements, pages)

    # Synchronize top-level ingredients_raw with the verified ingredients element if available
    ingredients_raw = raw_inventory.ingredients_raw
    ing_elements = [el for el in validated_elements if el.category == "ingredients" and el.exact_text]
    if ing_elements:
        ingredients_raw = "\n".join(el.exact_text for el in ing_elements if el.exact_text)

    inventory = ArtworkInventory(
        product_name=raw_inventory.product_name.strip() or path.stem,
        source_file=str(path),
        page_count=len(pages),
        net_weight_g=raw_inventory.net_weight_g if (raw_inventory.net_weight_g or 0) > 0 else None,
        serving_size_g=raw_inventory.serving_size_g if (raw_inventory.serving_size_g or 0) > 0 else None,
        declared_servings_per_pack=(
            raw_inventory.declared_servings_per_pack
            if (raw_inventory.declared_servings_per_pack or 0) > 0
            else None
        ),
        ingredients_raw=ingredients_raw,
        elements=validated_elements,
    )

    return crop_inventory_elements(path, inventory, run_id=run_id, pages=pages)