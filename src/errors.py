"""User-safe error classification and application logging.

Technical details (exception type, traceback) go to the server log only.
The UI receives a short, actionable message plus an opaque reference ID that
can be matched against the log entry.
"""

from __future__ import annotations

import logging
import sys
import uuid
from dataclasses import dataclass

_LOGGER_NAME = "brief_assistant"


def get_logger(name: str | None = None) -> logging.Logger:
    """Return an app logger that writes to stderr once (idempotent configuration)."""
    root = logging.getLogger(_LOGGER_NAME)
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        root.propagate = False
    return root.getChild(name) if name else root


@dataclass(frozen=True)
class UserFacingError:
    """Safe-to-display description of a failure."""

    title: str
    message: str
    retryable: bool
    reference: str
    category: str


def _contains(text: str, *needles: str) -> bool:
    return any(n in text for n in needles)


def classify_exception(exc: BaseException) -> tuple[str, str, str, bool]:
    """Map an exception to (category, title, message, retryable) without leaking internals."""
    raw = f"{type(exc).__name__}: {exc}".lower()

    if isinstance(exc, ValueError) and _contains(raw, "missing valid", "api_key"):
        return (
            "config",
            "AI provider key not configured",
            "Live analysis needs an API key in the environment (GOOGLE_API_KEY or OPENAI_API_KEY). "
            "You can still run the offline Berry Crunch demo.",
            False,
        )
    if isinstance(exc, ModuleNotFoundError) or _contains(raw, "no module named"):
        return (
            "config",
            "AI provider package missing",
            "The configured AI provider's Python package is not installed. Install it or switch LLM_PROVIDER.",
            False,
        )
    if _contains(raw, "429", "rate limit", "resource_exhausted", "resourceexhausted", "quota"):
        return (
            "rate_limit",
            "AI provider rate limit reached",
            "The AI provider is throttling requests. Wait a minute, then retry from the last checkpoint.",
            True,
        )
    if _contains(raw, "timeout", "timed out", "deadline"):
        return (
            "timeout",
            "AI request timed out",
            "The AI provider did not respond in time. Retry from the last checkpoint.",
            True,
        )
    if _contains(raw, "404", "not found", "not_found") and _contains(raw, "model"):
        return (
            "model",
            "AI model unavailable",
            "The configured model name was not found for this API key. Check VISION_MODEL / FAST_MODEL.",
            False,
        )
    if _contains(raw, "401", "403", "permission", "unauthenticated", "api key not valid", "invalid api key"):
        return (
            "auth",
            "AI provider rejected the credentials",
            "The API key was refused. Check that it is valid and enabled for this model.",
            False,
        )
    if _contains(raw, "validationerror", "outputparserexception", "json"):
        return (
            "invalid_response",
            "AI returned an unusable response",
            "The model response did not match the expected structure. Retrying usually resolves this.",
            True,
        )
    if isinstance(exc, FileNotFoundError):
        return (
            "file",
            "Artwork file not found",
            "The artwork file for this session is no longer on disk. Start a new revision with the file re-uploaded.",
            False,
        )
    if _contains(raw, "connection", "network", "unreachable", "ssl", "dns"):
        return (
            "network",
            "AI provider unreachable",
            "A network error prevented the request. Check connectivity, then retry from the last checkpoint.",
            True,
        )
    return (
        "unexpected",
        "Processing failed",
        "An unexpected error stopped this step. Completed steps are saved; you can retry from the last checkpoint.",
        True,
    )


def to_user_error(exc: BaseException, context: str) -> UserFacingError:
    """Log the full exception server-side and return a safe description for the UI."""
    reference = uuid.uuid4().hex[:8]
    category, title, message, retryable = classify_exception(exc)
    get_logger("errors").error(
        "ref=%s context=%s category=%s exc_type=%s",
        reference,
        context,
        category,
        type(exc).__name__,
        exc_info=exc,
    )
    return UserFacingError(
        title=title,
        message=message,
        retryable=retryable,
        reference=reference,
        category=category,
    )
