from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# Controlled Vocabularies
# ---------------------------------------------------------------------------

ElementCategory = Literal[
    "net_weight",
    "servings",
    "ingredients",
    "nutrition_table",
    "allergens",
    "dietary_badge",
    "marketing_copy",
    "flavor_claim",
    "barcode",
    "brand_asset",
    "legal_storage",
    "visual_icon",
    "other",
]

PanelLocation = Literal[
    "front",
    "back",
    "left_side",
    "right_side",
    "top",
    "bottom",
    "unknown",
]

ChangeType = Literal[
    "weight_change",
    "oil_change",
    "sweetener_swap",
    "ingredient_change",
    "copy_change",
    "barcode_deferred",
    "design_change",
    "other",
]

IntentStatus = Literal["confirmed", "partial_spec", "deferred_placeholder"]

AlignmentStatus = Literal[
    "exact_match",
    "partial_mismatch",
    "conflict",
    "not_found_on_pack",
]

QuestionIssueType = Literal["conflict", "missing_data", "confirm_derived"]

QuestionTopic = Literal[
    "weight",
    "recipe_nutrition",
    "copy",
    "barcode",
    "claims",
    "packaging_dieline",
]

DerivationType = Literal["direct_email", "auto_derived", "user_resolved"]
RiskLevel = Literal["regulatory_high", "brand_medium", "copy_low"]
ReviewStatus = Literal["pending", "accepted", "edited", "rejected"]
ReviewAction = Literal["accept", "edit", "reject"]


# ---------------------------------------------------------------------------
# Stage 1: Artwork Ground Truth & Spatial Inventory
# ---------------------------------------------------------------------------


class BoundingBox(BaseModel):
    """Normalized [0.0, 1.0] bounding box on a rendered artwork page."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    x0: float = Field(..., ge=0.0, le=1.0)
    y0: float = Field(..., ge=0.0, le=1.0)
    x1: float = Field(..., ge=0.0, le=1.0)
    y1: float = Field(..., ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_box_order(self) -> BoundingBox:
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError(
                f"Invalid bounding box coordinates: ({self.x0}, {self.y0}, {self.x1}, {self.y1})."
            )
        return self

    @classmethod
    def from_1000_scale(
        cls,
        ymin: float,
        xmin: float,
        ymax: float,
        xmax: float,
        page: int = 1,
    ) -> BoundingBox:
        """Convert Gemini Vision [ymin, xmin, ymax, xmax] (0-1000) into normalized coords."""
        clamp = lambda v: max(0.0, min(1.0, v / 1000.0))
        return cls(
            page=page,
            x0=clamp(xmin),
            y0=clamp(ymin),
            x1=clamp(xmax),
            y1=clamp(ymax),
        )


class ArtworkElement(BaseModel):
    """Single text block, table, badge, or graphic extracted from the packaging artwork."""

    model_config = ConfigDict(extra="ignore")

    element_id: str = Field(..., min_length=2, description="Unique ID e.g. el_fop_weight_01")
    category: ElementCategory
    panel: PanelLocation
    location_label: str = Field(..., description="Human-readable spot e.g. Front panel, bottom-left")
    exact_text: Optional[str] = Field(
        default=None,
        description="Verbatim text as printed on the pack (preserve punctuation and line breaks).",
    )
    visual_description: Optional[str] = Field(
        default=None,
        description="Description of non-text visuals, badges, icons, or layout styling.",
    )
    bbox: Optional[BoundingBox] = None
    crop_path: Optional[str] = None
    crop_b64: Optional[str] = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _require_text_or_visual(self) -> ArtworkElement:
        if not self.exact_text and not self.visual_description:
            raise ValueError(
                f"ArtworkElement '{self.element_id}' must provide exact_text or visual_description."
            )
        return self

    def display_value(self) -> str:
        """Primary display string for brief tables and conflict evidence."""
        if self.exact_text and self.exact_text.strip():
            return self.exact_text.strip()
        return (self.visual_description or "").strip()


class ArtworkInventory(BaseModel):
    """Complete structured representation of the current packaging artwork."""

    model_config = ConfigDict(extra="ignore")

    product_name: str
    source_file: str = ""
    page_count: int = Field(default=1, ge=1)
    net_weight_g: Optional[float] = Field(default=None, gt=0)
    serving_size_g: Optional[float] = Field(default=None, gt=0)
    declared_servings_per_pack: Optional[float] = Field(default=None, gt=0)
    ingredients_raw: Optional[str] = None
    elements: list[ArtworkElement] = Field(default_factory=list)

    def get_by_id(self, element_id: str) -> Optional[ArtworkElement]:
        return next((el for el in self.elements if el.element_id == element_id), None)

    def get_by_category(self, *categories: ElementCategory) -> list[ArtworkElement]:
        cat_set = set(categories)
        return [el for el in self.elements if el.category in cat_set]

    def search_text(self, keyword: str) -> list[ArtworkElement]:
        needle = keyword.lower()
        return [
            el
            for el in self.elements
            if (el.exact_text and needle in el.exact_text.lower())
            or (el.visual_description and needle in el.visual_description.lower())
        ]


# ---------------------------------------------------------------------------
# Stage 2: Atomic Email Extraction
# ---------------------------------------------------------------------------


class EmailChangeIntent(BaseModel):
    """One atomic change requested in the product team email, with verbatim provenance."""

    model_config = ConfigDict(extra="ignore")

    intent_id: str = Field(..., min_length=2, description="Unique ID e.g. intent_01")
    change_type: ChangeType
    summary: str
    old_value_mentioned: Optional[str] = None
    new_value_mentioned: Optional[str] = None
    numeric_old_g: Optional[float] = Field(default=None, gt=0)
    numeric_new_g: Optional[float] = Field(default=None, gt=0)
    status: IntentStatus
    email_quote: str = Field(..., min_length=3, description="Exact verbatim sentence from email.")
    email_line_number: Optional[int] = Field(default=None, ge=1)


class EmailExtractionResult(BaseModel):
    """Top-level structured output wrapper for LLM email parsing."""

    model_config = ConfigDict(extra="ignore")

    intents: list[EmailChangeIntent] = Field(default_factory=list)
    sender_notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Stage 3 & 4: Cross-Modal Alignment, Conflicts & Ripple Questions
# ---------------------------------------------------------------------------


class AlignmentMatch(BaseModel):
    """Links an extracted email intent to every matching element on the artwork."""

    model_config = ConfigDict(extra="ignore")

    intent_id: str
    matched_element_ids: list[str] = Field(default_factory=list)
    status: AlignmentStatus
    notes: str = ""


class OpenQuestion(BaseModel):
    """Blocking gap, conflict, or auto-derived calculation requiring brand manager input."""

    model_config = ConfigDict(extra="ignore")

    question_id: str = Field(..., min_length=2, description="e.g. Q1, Q2")
    rule_id: str = Field(..., description="Origin rule e.g. CPG_05_NUTRITION_LOCK or ALIGN_CONFLICT")
    issue_type: QuestionIssueType
    topic: QuestionTopic
    related_element_ids: list[str] = Field(default_factory=list)
    artwork_evidence: str
    email_evidence: str
    question_text: str
    suggested_options: list[str] = Field(default_factory=list)
    blocking: bool = True


class UserResolution(BaseModel):
    """Brand manager answer collected at Interrupt 1."""

    model_config = ConfigDict(extra="ignore")

    question_id: str
    answer: str = Field(..., min_length=1)
    selected_option: Optional[str] = None
    apply_change: bool = True
    resolved_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


# ---------------------------------------------------------------------------
# Stage 6: Revision Brief, HITL Decisions & Do-Not-Change Manifest
# ---------------------------------------------------------------------------


class RevisionBriefRow(BaseModel):
    """One actionable row in the 6-column design agency revision brief."""

    model_config = ConfigDict(extra="ignore")

    row_id: str = Field(..., min_length=2, description="e.g. row_01")

    # Exact 6 required brief columns
    element: str
    current_value: str
    new_value: str
    location_on_artwork: str
    reason_for_change: str
    source: str

    # Governance, traceability & visual grounding metadata
    linked_element_id: Optional[str] = None
    rule_id: Optional[str] = None
    derivation_type: DerivationType
    risk_level: RiskLevel
    review_status: ReviewStatus = "pending"
    reviewer_note: Optional[str] = None
    crop_path: Optional[str] = None
    crop_b64: Optional[str] = None

    @field_validator("element", "current_value", "new_value", "location_on_artwork", "reason_for_change", "source")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Required brief column cannot be blank.")
        return cleaned

    def to_brief_dict(self) -> dict[str, str]:
        """Export exact 6-column schema required by the agency brief."""
        return {
            "Element": self.element,
            "Current value on artwork": self.current_value,
            "New value": self.new_value,
            "Location on artwork": self.location_on_artwork,
            "Reason for change": self.reason_for_change,
            "Source": self.source,
        }


class BriefSynthesisResult(BaseModel):
    """Top-level structured output wrapper for brief generation."""

    model_config = ConfigDict(extra="ignore")

    rows: list[RevisionBriefRow] = Field(default_factory=list)


class RowReviewDecision(BaseModel):
    """Single Accept / Edit / Reject decision submitted at Interrupt 2."""

    model_config = ConfigDict(extra="ignore")

    row_id: str
    action: ReviewAction
    edited_new_value: Optional[str] = None
    edited_location: Optional[str] = None
    edited_reason: Optional[str] = None
    note: Optional[str] = None

    @model_validator(mode="after")
    def _validate_edit_payload(self) -> RowReviewDecision:
        if self.action == "edit" and not any(
            [self.edited_new_value, self.edited_location, self.edited_reason]
        ):
            raise ValueError(
                f"Decision for '{self.row_id}' has action='edit' but no edited fields provided."
            )
        return self


class DoNotChangeItem(BaseModel):
    """Explicitly locked artwork element the design agency must leave untouched."""

    model_config = ConfigDict(extra="ignore")

    element_id: str
    panel: str
    category: str
    current_value: str
    description: str
    lock_reason: str


class ExportBundle(BaseModel):
    """Paths to generated agency deliverable files."""

    model_config = ConfigDict(extra="ignore")

    markdown_path: str
    csv_path: str
    pdf_path: Optional[str] = None
    generated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
