"""UI logic tests: human-approval gates and a headless end-to-end run of the Streamlit app."""

from __future__ import annotations

from pathlib import Path

import pytest

import src.config as config_module
import src.demo as demo_module
import src.graph.nodes as nodes_module
import src.graph.workflow as workflow_module
import src.ingestion.cropper as cropper_module
import src.ingestion.upload_validation as upload_module
from app.components.qa_panel import CUSTOM_OPTION, build_resolutions, default_apply_change
from app.components.review_table import build_review_decisions, build_six_column_dataframe
from app.ui.insights import element_insights
from app.ui.primitives import esc

QS = [
    {"question_id": "Q1", "blocking": True, "suggested_options": ["Yes", "No"]},
    {"question_id": "Q2", "blocking": False, "suggested_options": ["Keep existing badge", "Add Vegan"]},
]


# ---------------------------------------------------------------- Interrupt 1 gate


def test_qa_blocking_question_cannot_be_skipped():
    payload, problems = build_resolutions(QS, {})
    assert payload is None
    assert problems == ["Q1 needs a decision"]


def test_qa_custom_answer_requires_text():
    payload, problems = build_resolutions(QS, {"Q1": {"choice": CUSTOM_OPTION, "custom": "  ", "apply": True}})
    assert payload is None and "Q1 custom answer is empty" in problems


def test_qa_payload_matches_resume_schema_and_keeps_provenance_fields():
    payload, problems = build_resolutions(
        QS,
        {
            "Q1": {"choice": "Yes", "custom": "per lab report 42", "apply": True},
            "Q2": {"choice": "Keep existing badge", "custom": "", "apply": False},
        },
    )
    assert not problems
    r1, r2 = payload.resolutions
    assert r1.answer == "Yes — per lab report 42" and r1.selected_option == "Yes"
    assert r2.apply_change is False
    # optional question may be skipped explicitly
    payload2, problems2 = build_resolutions(QS, {"Q1": {"choice": "No", "custom": "", "apply": True}})
    assert not problems2 and [r.question_id for r in payload2.resolutions] == ["Q1"]


def test_qa_default_apply_matches_original_behaviour():
    assert default_apply_change(QS[0]) is True
    assert default_apply_change(QS[1]) is False


# ---------------------------------------------------------------- Interrupt 2 gate

ROWS = [
    {"row_id": "row_01", "review_status": "pending", "new_value": "600 g"},
    {"row_id": "row_02", "review_status": "accepted", "new_value": "15 servings"},
    {"row_id": "row_03", "review_status": "pending", "new_value": "HOLD"},
]


def test_review_pending_rows_are_never_auto_approved():
    decisions, problems, all_decided = build_review_decisions(ROWS, {})
    assert decisions == [] and not problems
    assert all_decided is False  # row_01 and row_03 are still pending


def test_review_reject_requires_rationale_and_edit_requires_fields():
    staged = {
        "row_01": {"action": "reject", "note": ""},
        "row_03": {"action": "edit", "new_value": " ", "location": "", "reason": ""},
    }
    decisions, problems, all_decided = build_review_decisions(ROWS, staged)
    assert any("rationale" in p for p in problems)
    assert any("edited fields" in p for p in problems)
    assert all_decided is False


def test_review_all_decided_builds_contract_objects():
    staged = {
        "row_01": {"action": "accept"},
        "row_03": {"action": "reject", "note": "Deferred to Q2 refresh"},
    }
    decisions, problems, all_decided = build_review_decisions(ROWS, staged)
    assert not problems and all_decided
    assert [(d.row_id, d.action) for d in decisions] == [("row_01", "accept"), ("row_03", "reject")]
    assert decisions[1].note == "Deferred to Q2 refresh"


def test_six_column_contract_unchanged():
    df = build_six_column_dataframe([{"element": "E", "current_value": "a", "new_value": "b", "location_on_artwork": "l", "reason_for_change": "r", "source": "s"}])
    assert list(df.columns) == ["Element", "Current value on artwork", "New value", "Location on artwork", "Reason for change", "Source"]


# ---------------------------------------------------------------- rendering safety & insights


def test_html_escaping_of_untrusted_text():
    assert esc('<img src=x onerror=alert(1)>"') == "&lt;img src=x onerror=alert(1)&gt;&quot;"
    assert esc(None) == ""


def test_element_insights_colour_states():
    values = {
        "inventory": {"elements": [
            {"element_id": "a"}, {"element_id": "b"}, {"element_id": "c"}, {"element_id": "d"}, {"element_id": "e"},
        ]},
        "open_questions": [
            {"question_id": "Q1", "issue_type": "conflict", "related_element_ids": ["a"]},
            {"question_id": "Q2", "issue_type": "missing_data", "related_element_ids": ["b"]},
        ],
        "user_resolutions": [],
        "draft_rows": [
            {"row_id": "r1", "linked_element_id": "c", "review_status": "accepted", "risk_level": "copy_low"},
            {"row_id": "r2", "linked_element_id": "d", "review_status": "pending", "risk_level": "copy_low"},
        ],
        "do_not_change": [{"element_id": "e", "lock_reason": "Explicitly rejected during HITL review: x"}],
        "affected_element_ids": [],
    }
    ins = element_insights(values, None)
    assert ins["a"].status == "conflict"
    assert ins["b"].status == "review"
    assert ins["c"].status == "approved"
    assert ins["d"].status == "proposed"
    assert ins["e"].status == "protected" and "Rejected" in ins["e"].reasons[0]


# ---------------------------------------------------------------- headless app run (AppTest)


@pytest.fixture()
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    s = config_module.settings.model_copy(
        update={
            "storage_dir": tmp_path / "storage",
            "crops_dir": tmp_path / "storage" / "crops",
            "exports_dir": tmp_path / "storage" / "exports",
            "uploads_dir": tmp_path / "storage" / "uploads",
            "sqlite_db_path": tmp_path / "storage" / "app.sqlite",
            "google_api_key": None,
        }
    )
    s.ensure_directories()
    import app.components.export_center as export_module
    import app.components.intake as intake_module
    import app.ui.shell as shell_module

    for mod in (config_module, nodes_module, workflow_module, demo_module, cropper_module, upload_module, export_module, intake_module, shell_module):
        monkeypatch.setattr(mod, "settings", s)
    monkeypatch.setattr(workflow_module, "_CACHED_GRAPH", None)

    def _boom(*_a, **_k):
        raise AssertionError("AI client constructed during offline UI test")

    monkeypatch.setattr(nodes_module, "build_chat_model", _boom)
    import streamlit as st

    st.cache_resource.clear()
    yield s
    st.cache_resource.clear()
    g = workflow_module._CACHED_GRAPH
    if g is not None:
        g.checkpointer.conn.close()


def _assert_clean(at):
    assert not at.exception, [e.value for e in at.exception]


def test_app_offline_demo_end_to_end(app_env):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py"), default_timeout=90)
    at.run()
    _assert_clean(at)

    # 1. Launch the zero-API demo from the dashboard
    at.button(key="cta_demo").click().run()
    _assert_clean(at)
    if "pending_action" in at.session_state and at.session_state["pending_action"]:
        at.run()
    assert at.session_state["view"] == "clarify"

    # 2. Continue must be disabled until every blocking question is answered
    tid = at.session_state["active_thread_id"]
    submit = at.button(key=f"cta_qa_submit_{tid}")
    assert submit.disabled
    for radio in at.radio:
        radio.set_value(radio.options[0])
    at.run()
    _assert_clean(at)
    at.button(key=f"cta_qa_submit_{tid}").click().run()
    _assert_clean(at)
    if "pending_action" in at.session_state and at.session_state["pending_action"]:
        at.run()
    assert at.session_state["view"] == "review"

    # 3. Finalize is locked while rows are pending
    fin = at.button(key=f"cta_rv_finalize_{tid}")
    assert fin.disabled
