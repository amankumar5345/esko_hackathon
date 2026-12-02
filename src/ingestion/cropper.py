from __future__ import annotations

import base64
import io
import re
from pathlib import Path

import pymupdf
from PIL import Image

from src.config import settings
from src.schemas import ArtworkInventory, BoundingBox

SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}


def load_artwork_pages(
    artwork_path: str | Path,
    dpi: int | None = None,
) -> list[Image.Image]:
    """
    Load every page of a PDF (rendered at `dpi`) or a single raster image as RGB PIL Images.
    """
    path = Path(artwork_path)
    if not path.exists():
        raise FileNotFoundError(f"Artwork file not found: {path}")

    suffix = path.suffix.lower()
    render_dpi = dpi or settings.pdf_render_dpi

    if suffix == ".pdf":
        pages: list[Image.Image] = []
        with pymupdf.open(path) as doc:
            for page in doc:
                pix = page.get_pixmap(dpi=render_dpi, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                pages.append(img)
        if not pages:
            raise ValueError(f"PDF contains zero renderable pages: {path}")
        return pages

    if suffix in SUPPORTED_IMAGE_SUFFIXES:
        with Image.open(path) as img:
            return [img.convert("RGB")]

    raise ValueError(
        f"Unsupported artwork format '{suffix}'. Supported: .pdf and {sorted(SUPPORTED_IMAGE_SUFFIXES)}"
    )


def encode_image_to_base64(image: Image.Image, fmt: str = "PNG") -> str:
    """Encode a PIL Image to a raw base64 string (without data URI prefix)."""
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def crop_region(
    page_image: Image.Image,
    bbox: BoundingBox,
    padding_px: int | None = None,
    max_width_px: int | None = None,
) -> Image.Image:
    """Crop a normalized BoundingBox from `page_image` with safe boundary clamping."""
    width, height = page_image.size
    pad = settings.crop_padding_px if padding_px is None else padding_px

    left = max(0, int(round(bbox.x0 * width)) - pad)
    top = max(0, int(round(bbox.y0 * height)) - pad)
    right = min(width, int(round(bbox.x1 * width)) + pad)
    bottom = min(height, int(round(bbox.y1 * height)) + pad)

    # Guarantee non-zero crop dimensions even for ultra-thin text spans
    if right <= left:
        right = min(width, left + 2)
    if bottom <= top:
        bottom = min(height, top + 2)

    cropped = page_image.crop((left, top, right, bottom))

    cap_width = settings.max_crop_width_px if max_width_px is None else max_width_px
    if cap_width > 0 and cropped.width > cap_width:
        scale = cap_width / float(cropped.width)
        new_height = max(1, int(round(cropped.height * scale)))
        cropped = cropped.resize((cap_width, new_height), Image.Resampling.LANCZOS)

    return cropped


def _safe_filename(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", raw).strip("_") or "element"


def crop_inventory_elements(
    artwork_path: str | Path,
    inventory: ArtworkInventory,
    run_id: str | None = None,
    pages: list[Image.Image] | None = None,
) -> ArtworkInventory:
    """
    Generate padded PNG thumbnails and base64 previews for every ArtworkElement with a valid bbox.
    Returns a new ArtworkInventory with `crop_path` and `crop_b64` populated.
    """
    settings.ensure_directories()
    rendered_pages = pages if pages is not None else load_artwork_pages(artwork_path)
    prefix = f"{_safe_filename(run_id)}_" if run_id else ""

    updated_elements = []
    for element in inventory.elements:
        if element.bbox is None:
            updated_elements.append(element)
            continue

        page_idx = element.bbox.page - 1
        if not (0 <= page_idx < len(rendered_pages)):
            updated_elements.append(element)
            continue

        cropped_img = crop_region(rendered_pages[page_idx], element.bbox)
        file_name = f"{prefix}{_safe_filename(element.element_id)}.png"
        out_path = settings.crops_dir / file_name
        cropped_img.save(out_path, format="PNG")

        updated_elements.append(
            element.model_copy(
                update={
                    "crop_path": str(out_path),
                    "crop_b64": encode_image_to_base64(cropped_img, fmt="PNG"),
                }
            )
        )

    return inventory.model_copy(update={"elements": updated_elements})