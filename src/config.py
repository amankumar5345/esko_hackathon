from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _normalize_provider(value: str | None) -> str:
    """Map LLM_PROVIDER to a supported value instead of crashing on import for typos/aliases."""
    raw = (value or "google").strip().lower()
    if raw in {"google", "gemini", "google-genai", "genai"}:
        return "google"
    if raw in {"openai", "gpt"}:
        return "openai"
    return "google"


def _as_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


class Settings(BaseModel):
    """Application settings loaded once from environment variables."""

    model_config = ConfigDict(frozen=True)

    # Project paths
    project_root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    sample_inputs_dir: Path = PROJECT_ROOT / "data" / "sample_inputs"
    stress_tests_dir: Path = PROJECT_ROOT / "data" / "stress_tests"
    storage_dir: Path = PROJECT_ROOT / "storage"
    crops_dir: Path = PROJECT_ROOT / "storage" / "crops"
    exports_dir: Path = PROJECT_ROOT / "storage" / "exports"
    uploads_dir: Path = PROJECT_ROOT / "storage" / "uploads"
    sqlite_db_path: Path = PROJECT_ROOT / "storage" / "brief_state.sqlite"
    cached_inventory_path: Path = (
        PROJECT_ROOT / "data" / "sample_inputs" / "cached_inventory.json"
    )

    # LLM provider & models
    llm_provider: Literal["google", "openai"] = Field(
        default_factory=lambda: _normalize_provider(os.getenv("LLM_PROVIDER"))  # type: ignore[arg-type]
    )
    google_api_key: str | None = Field(
        default_factory=lambda: os.getenv("GOOGLE_API_KEY")
    )
    openai_api_key: str | None = Field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY")
    )
    vision_model: str = Field(
        default_factory=lambda: os.getenv("VISION_MODEL", "gemini-2.5-pro")
    )
    fast_model: str = Field(
        default_factory=lambda: os.getenv("FAST_MODEL", "gemini-2.5-flash")
    )
    llm_temperature: float = 0.0
    llm_timeout_s: float = Field(
        default_factory=lambda: _as_float(os.getenv("LLM_TIMEOUT_S"), default=120.0)
    )
    llm_max_retries: int = Field(
        default_factory=lambda: int(_as_float(os.getenv("LLM_MAX_RETRIES"), default=2))
    )

    # Upload safety limits
    max_upload_mb: float = Field(
        default_factory=lambda: _as_float(os.getenv("MAX_UPLOAD_MB"), default=25.0)
    )
    max_pdf_pages: int = Field(
        default_factory=lambda: int(_as_float(os.getenv("MAX_PDF_PAGES"), default=12))
    )

    # Runtime flags
    demo_cache_mode: bool = Field(
        default_factory=lambda: _as_bool(os.getenv("DEMO_CACHE_MODE"), default=False)
    )
    strict_msgpack: bool = Field(
        default_factory=lambda: _as_bool(
            os.getenv("LANGGRAPH_STRICT_MSGPACK"), default=True
        )
    )

    # Artwork processing parameters
    pdf_render_dpi: int = 200
    crop_padding_px: int = 16
    max_crop_width_px: int = 420

    # Deterministic CPG ripple thresholds
    dieline_weight_delta_ratio: float = 0.15  # >= 15% weight shift flags dieline check
    copy_length_delta_ratio: float = 0.20     # >= 20% char shift flags layout fit warning
    servings_rounding_tolerance: float = 0.05

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.data_dir,
            self.sample_inputs_dir,
            self.stress_tests_dir,
            self.storage_dir,
            self.crops_dir,
            self.exports_dir,
            self.uploads_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def provider_label(self) -> str:
        return "Google Gemini" if self.llm_provider == "google" else "OpenAI"

    def has_api_key(self) -> bool:
        """True when a non-placeholder key is configured for the active provider (not a connectivity check)."""
        try:
            self.validate_api_key()
        except ValueError:
            return False
        return True

    def validate_api_key(self) -> str:
        """Return the active provider API key or raise a clear configuration error."""
        if self.llm_provider == "google":
            key = self.google_api_key
            env_name = "GOOGLE_API_KEY"
        else:
            key = self.openai_api_key
            env_name = "OPENAI_API_KEY"

        if not key or key.startswith("your_"):
            raise ValueError(
                f"Missing valid {env_name} in .env for LLM_PROVIDER='{self.llm_provider}'."
            )
        return key


settings = Settings()
settings.ensure_directories()