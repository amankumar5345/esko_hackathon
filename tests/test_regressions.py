"""Regression tests for bugs fixed during the UI/UX overhaul and for the new service layer.

All tests run offline (no AI provider calls) against tmp_path-isolated storage.
"""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

import src.config as config_module
import src.demo as demo_module
import src.graph.nodes as nodes_module
import src.graph.workflow as workflow_module
import src.ingestion.cropper as cropper_module
import src.ingestion.upload_validation as upload_module
from src import sessions
from src.config import _normalize_provider
from src.errors import classify_exception, to_user_error
from src.graph.progress import derive_stages, session_status
from src.graph.state import QAResumeInput, ReviewResumeInput
from src.graph.workflow import (
    compile_brief_graph,
    extract_interrupt_payload,
    pending_nodes,
    stream_brief_run,
    stream_resume_run,
    stream_retry_run,
    thread_config,
)
from src.ingestion.upload_validation import (
    UploadValidationError,
    sanitize_filename,
    save_validated_upload,
    validate_upload,
)
from src.schemas import RowReviewDecision, UserResolution


@pytest.fixture()
def iso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated settings (tmp storage, deterministic offline synthesis) patched everywhere."""
    s = config_module.settings.model_copy(
        update={
            "storage_dir": tmp_path / "storage",
            "crops_dir": tmp_path / "storage" / "crops",
            "exports_dir": tmp_path / "storage" / "exports",
            "uploads_dir": tmp_path / "storage" / "uploads",
            "sqlite_db_path": tmp_path / "storage" / "t.sqlite",
            "google_api_key": "fake-key-that-must-never-be-used",
            "demo_cache_mode": False,
        }
    )
    s.ensure_directories()
    for mod in (config_module, nodes_module, workflow_module, demo_module, cropper_module, upload_module):
        monkeypatch.setattr(mod, "settings", s)
    return s


@pytest.fixture()
def no_llm(monkeypatch: pytest.MonkeyPatch):
    """Fail loudly if any node tries to build an AI client."""

    def _boom(*_a, **_k):
        raise AssertionError("AI client constructed in offline mode")

    monkeypatch.setattr(nodes_module, "build_chat_model", _boom)
    monkeypatch.setattr(nodes_module, "parse_artwork", _boom)
    monkeypatch.setattr(nodes_module, "parse_email_intents", _boom)


@pytest.fixture()
def graph(iso):
    g = compile_brief_graph(use_sqlite=True, db_path=iso.sqlite_db_path)
    yield g
    g.checkpointer.conn.close()


def _start_demo(graph, tid: str, preset: str = "default"):
    path, overrides = demo_module.build_offline_demo_overrides(tid, preset)
    events = [n for n, _ in stream_brief_run(graph, tid, path, "email", overrides, offline_mode=True)]
    return events


def _answer_all(payload: dict) -> dict:
    res = []
    for q in payload["questions"]:
        opts = q.get("suggested_options") or []
        res.append(UserResolution(question_id=q["question_id"], answer=opts[0] if opts else "ok", selected_option=opts[0] if opts else None))
    return QAResumeInput(resolutions=res).model_dump()


# ---------------------------------------------------------------------------
# Offline mode must never reach an AI provider (bug: synthesis called Gemini
# whenever a key was configured, even for the "zero API call" demo)
# ---------------------------------------------------------------------------


def test_offline_demo_makes_no_ai_calls_even_with_key(graph, no_llm):
    events = _start_demo(graph, "t_off")
    assert "__interrupt__" in events
    payload = extract_interrupt_payload(graph, "t_off")
    assert payload["stage"] == "qa_resolution"
    list(stream_resume_run(graph, "t_off", _answer_all(payload)))
    review = extract_interrupt_payload(graph, "t_off")
    assert review["stage"] == "brief_review"
    log = graph.get_state(thread_config("t_off")).values["audit_log"]
    assert any("offline mode: no AI calls" in line for line in log)


def test_offline_nodes_refuse_to_parse_without_fixtures(graph, no_llm):
    with pytest.raises(RuntimeError, match="Offline mode"):
        list(stream_brief_run(graph, "t_off2", "missing.png", "email text here", None, offline_mode=True))


def test_llm_fallback_is_recorded_not_silent(graph, monkeypatch):
    """A failing live synthesis falls back deterministically AND says so in the audit trail."""

    def _fail(*_a, **_k):
        raise TimeoutError("deadline exceeded")

    monkeypatch.setattr(nodes_module, "build_chat_model", _fail)
    path, overrides = demo_module.build_offline_demo_overrides("t_fb", "default")
    list(stream_brief_run(graph, "t_fb", path, "email", overrides, offline_mode=False))
    payload = extract_interrupt_payload(graph, "t_fb")
    list(stream_resume_run(graph, "t_fb", _answer_all(payload)))
    log = graph.get_state(thread_config("t_fb")).values["audit_log"]
    assert any("LLM unavailable: TimeoutError" in line for line in log)


# ---------------------------------------------------------------------------
# Reject -> Do-Not-Change synchronisation fixes
# ---------------------------------------------------------------------------


def _to_review(graph, tid: str):
    _start_demo(graph, tid)
    list(stream_resume_run(graph, tid, _answer_all(extract_interrupt_payload(graph, tid))))
    return extract_interrupt_payload(graph, tid)


def test_reject_uses_inventory_panel_and_category(graph, no_llm):
    payload = _to_review(graph, "t_rej")
    row = next(r for r in payload["rows"] if r["linked_element_id"] == "el_fop_copy_01")
    decision = RowReviewDecision(row_id=row["row_id"], action="reject", note="Marketing withdrew new copy")
    list(stream_resume_run(graph, "t_rej", ReviewResumeInput(decisions=[decision]).model_dump()))
    values = graph.get_state(thread_config("t_rej")).values
    lock = next(d for d in values["do_not_change"] if d.element_id == "el_fop_copy_01")
    assert lock.panel == "front"  # was the free-text location string before the fix
    assert lock.category == "marketing_copy"
    assert "Marketing withdrew new copy" in lock.lock_reason
    assert all(r.row_id != row["row_id"] for r in values["draft_rows"])


def test_rejecting_one_of_two_changes_to_same_element_does_not_freeze_element(graph, no_llm):
    payload = _to_review(graph, "t_shared")
    by_el: dict[str, list[dict]] = {}
    for r in payload["rows"]:
        if r.get("linked_element_id"):
            by_el.setdefault(r["linked_element_id"], []).append(r)
    shared = next((rows for rows in by_el.values() if len(rows) >= 2), None)
    assert shared, "demo brief should contain an element edited by two rows (ingredients)"
    rejected, kept = shared[0], shared[1]
    decision = RowReviewDecision(row_id=rejected["row_id"], action="reject", note="Not this one")
    list(stream_resume_run(graph, "t_shared", ReviewResumeInput(decisions=[decision]).model_dump()))
    values = graph.get_state(thread_config("t_shared")).values
    lock_ids = {d.element_id for d in values["do_not_change"]}
    el_id = rejected["linked_element_id"]
    assert el_id not in lock_ids, "element still edited by another row must not be fully locked"
    assert f"{el_id}::{rejected['row_id']}" in lock_ids
    assert any(r.row_id == kept["row_id"] for r in values["draft_rows"])


def test_finalize_requires_every_row_decided(graph, no_llm):
    payload = _to_review(graph, "t_fin")
    first = payload["rows"][0]["row_id"]
    list(stream_resume_run(graph, "t_fin", ReviewResumeInput(decisions=[RowReviewDecision(row_id=first, action="accept")], finalize_now=True).model_dump()))
    values = graph.get_state(thread_config("t_fin")).values
    assert values["finalized"] is False
    assert extract_interrupt_payload(graph, "t_fin")["stage"] == "brief_review"


# ---------------------------------------------------------------------------
# Retry from checkpoint after a failure
# ---------------------------------------------------------------------------


def test_retry_resumes_only_failed_step(iso, monkeypatch):
    path, overrides = demo_module.build_offline_demo_overrides("t_retry", "default")
    calls = {"n": 0}
    real = nodes_module.align_and_ripple

    def flaky(state):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("network unreachable")
        return real(state)

    monkeypatch.setattr(workflow_module, "align_and_ripple", flaky)
    g = compile_brief_graph(use_sqlite=True, db_path=iso.storage_dir / "retry.sqlite")
    try:
        with pytest.raises(ConnectionError):
            list(stream_brief_run(g, "t_retry", path, "email", overrides, offline_mode=True))
        assert "align_and_ripple" in pending_nodes(g, "t_retry")
        list(stream_retry_run(g, "t_retry"))
        assert extract_interrupt_payload(g, "t_retry")["stage"] == "qa_resolution"
        assert calls["n"] == 2
    finally:
        g.checkpointer.conn.close()


# ---------------------------------------------------------------------------
# Upload validation & path safety
# ---------------------------------------------------------------------------


def _png_bytes(size=(800, 700)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _pdf_bytes(pages: int = 1, text: str = "Net Weight 480 g") -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_accepts_valid_png_and_pdf(iso):
    png = validate_upload("pack.png", _png_bytes())
    assert png.kind == "png" and png.page_count == 1 and not png.warnings
    pdf = validate_upload("pack.pdf", _pdf_bytes(2))
    assert pdf.kind == "pdf" and pdf.page_count == 2


@pytest.mark.parametrize(
    "name,data,match",
    [
        ("pack.exe", b"MZ....", "Unsupported file type"),
        ("pack.png", b"%PDF-1.7 fake", "do not match"),
        ("pack.pdf", b"", "empty"),
        ("pack.jpg", b"\xff\xd8\xff\xe0 truncated", "could not be decoded"),
    ],
)
def test_upload_rejects_bad_files(iso, name, data, match):
    with pytest.raises(UploadValidationError, match=match):
        validate_upload(name, data)


def test_upload_rejects_oversize_and_too_many_pages(iso, monkeypatch):
    small = iso.model_copy(update={"max_upload_mb": 0.0001, "max_pdf_pages": 1})
    monkeypatch.setattr(upload_module, "settings", small)
    with pytest.raises(UploadValidationError, match="limit"):
        validate_upload("pack.png", _png_bytes())
    big_ok = iso.model_copy(update={"max_pdf_pages": 1})
    monkeypatch.setattr(upload_module, "settings", big_ok)
    with pytest.raises(UploadValidationError, match="pages"):
        validate_upload("pack.pdf", _pdf_bytes(3))


def test_filename_sanitizing_blocks_traversal(iso):
    assert sanitize_filename("../../etc/passwd.png") == "passwd.png"
    assert sanitize_filename("..\\..\\win\\evil name<script>.pdf") == "evil_name_script.pdf"
    up = validate_upload("../../x y.png", _png_bytes())
    path = save_validated_upload(up, _png_bytes(), "../t/../id")
    assert iso.uploads_dir.resolve() in path.parents
    assert ".." not in path.name


# ---------------------------------------------------------------------------
# Session registry: workspace isolation & safe SQL
# ---------------------------------------------------------------------------


def test_sessions_are_isolated_per_workspace(iso):
    db = iso.storage_dir / "s.sqlite"
    sessions.register_session("ui_a", "wsAAAAAA", "A'); DROP TABLE brief_sessions;--", "a.png", "live", db_path=db)
    sessions.register_session("ui_b", "wsBBBBBB", "B", "b.png", "offline", db_path=db)
    a = sessions.list_sessions("wsAAAAAA", db_path=db)
    assert [r.thread_id for r in a] == ["ui_a"]
    assert a[0].title.startswith("A');")  # stored as data, not executed
    assert [r.thread_id for r in sessions.list_sessions("wsBBBBBB", db_path=db)] == ["ui_b"]
    sessions.delete_session("ui_a", db_path=db)
    assert sessions.get_session("ui_a", db_path=db) is None


def test_latest_failure_clears_after_success(iso):
    db = iso.storage_dir / "e.sqlite"
    sessions.log_event("t", "align_and_ripple", "failed", "boom", "ref1", db_path=db)
    assert sessions.latest_failure("t", db_path=db).reference == "ref1"
    sessions.log_event("t", "align_and_ripple", "completed", "", db_path=db)
    assert sessions.latest_failure("t", db_path=db) is None


def test_token_validation():
    assert sessions.is_valid_token(sessions.new_thread_id())
    assert sessions.is_valid_token(sessions.new_workspace_id())
    assert not sessions.is_valid_token("../../x")
    assert not sessions.is_valid_token("a")


# ---------------------------------------------------------------------------
# Progress derivation (no simulated progress)
# ---------------------------------------------------------------------------


def test_stage_derivation_from_real_state(graph, no_llm):
    assert {s.status for s in derive_stages({})} == {"pending"}
    _start_demo(graph, "t_stage")
    values = graph.get_state(thread_config("t_stage")).values
    stages = {s.key: s.status for s in derive_stages(values, "qa_resolution")}
    assert stages["ingest"] == stages["email"] == stages["align"] == stages["ripple"] == "completed"
    assert stages["clarify"] == "awaiting"
    assert stages["brief"] == "pending"
    assert session_status(values, "qa_resolution")[0] == "qa"
    failed = {s.key: s.status for s in derive_stages({}, None, (), "align_and_ripple")}
    assert failed["align"] == "failed" and failed["ripple"] == "failed"


def test_clarify_stage_marked_skipped_when_no_questions():
    values = {"phase": "awaiting_review", "inventory": {"elements": []}, "draft_rows": [{"review_status": "pending"}]}
    stages = {s.key: s.status for s in derive_stages(values, "brief_review")}
    assert stages["clarify"] == "skipped"
    assert stages["brief"] == "awaiting"


# ---------------------------------------------------------------------------
# Error classification never leaks internals and is actionable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc,category,retry",
    [
        (ValueError("Missing valid GOOGLE_API_KEY in .env"), "config", False),
        (RuntimeError("429 RESOURCE_EXHAUSTED quota"), "rate_limit", True),
        (TimeoutError("deadline exceeded"), "timeout", True),
        (RuntimeError("404 models/gemini-9 not found"), "model", False),
        (RuntimeError("something odd"), "unexpected", True),
    ],
)
def test_error_classification(exc, category, retry):
    cat, title, message, retryable = classify_exception(exc)
    assert cat == category and retryable is retry
    assert "Traceback" not in message and str(exc) not in message


def test_user_error_has_reference():
    err = to_user_error(RuntimeError("secret internal detail"), "test")
    assert len(err.reference) == 8 and "secret" not in err.message


def test_provider_normalization_does_not_crash_on_aliases():
    assert _normalize_provider("Gemini") == "google"
    assert _normalize_provider("openai") == "openai"
    assert _normalize_provider("typo") == "google"
    assert _normalize_provider(None) == "google"


# ---------------------------------------------------------------------------
# Stress-test presets & regulated-data safeguards through the offline graph
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "preset,expected_rule,expected_issue",
    [
        ("stress_01", "ALIGN_WEIGHT_CONFLICT", "conflict"),
        ("stress_01", "ALIGN_SWEETENER_CONFLICT", "conflict"),
        ("stress_02", "CPG_04_GTIN_HOLD", "conflict"),
        ("default", "CPG_05_NUTRITION_LOCK", "missing_data"),
    ],
)
def test_stress_presets_surface_expected_findings(graph, no_llm, preset, expected_rule, expected_issue):
    tid = f"t_{preset}_{expected_rule[:8]}"
    _start_demo(graph, tid, preset)
    qs = extract_interrupt_payload(graph, tid)["questions"]
    assert any(q["rule_id"] == expected_rule and q["issue_type"] == expected_issue for q in qs)


def test_nutrition_values_are_never_invented(graph, no_llm):
    payload = _to_review(graph, "t_nutri")
    nut = [r for r in payload["rows"] if r.get("rule_id") == "CPG_05_NUTRITION_LOCK"]
    assert nut, "nutrition lock must produce a brief row"
    for r in nut:
        new_value = r["new_value"].lower()
        assert "kcal" not in new_value and ("tbd" in new_value or "hold" in new_value)


def test_ripple_answers_do_not_overwrite_unrelated_change_rows(graph, no_llm):
    """Bug: the dieline (CPG_03) answer replaced the front net-weight row's '600 g', and the
    QUID (CPG_06) answer replaced the oil instruction on the ingredients row."""
    payload = _to_review(graph, "t_overwrite")  # every question answered with apply_change=True
    rows = payload["rows"]
    weights = [r for r in rows if r.get("linked_element_id") in ("el_fop_weight_01", "el_bop_weight_02")]
    assert weights and all("600" in r["new_value"] and "dieline" not in r["new_value"].lower() for r in weights)
    dieline = [r for r in rows if r.get("rule_id") == "CPG_03_PACK_DIELINE"]
    assert len(dieline) == 1 and dieline[0]["linked_element_id"] is None
    ingredient_values = " ".join(r["new_value"] for r in rows if r.get("linked_element_id") == "el_bop_ingredients_01")
    assert "sunflower" in ingredient_values.lower()
