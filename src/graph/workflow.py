from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterator

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from src.config import settings
from src.graph.nodes import (
    align_and_ripple,
    extract_email_intents,
    finalize_and_export,
    hitl_brief_review,
    human_qa_interrupt,
    ingest_artwork,
    synthesize_brief_and_locks,
)
from src.graph.state import (
    BriefGraphState,
    create_initial_state,
)

# Explicit allowlist so LANGGRAPH_STRICT_MSGPACK=true safely reconstructs our Pydantic models
ALLOWED_MSGPACK_MODULES: list[tuple[str, str]] = [
    ("src.schemas", "BoundingBox"),
    ("src.schemas", "ArtworkElement"),
    ("src.schemas", "ArtworkInventory"),
    ("src.schemas", "EmailChangeIntent"),
    ("src.schemas", "EmailExtractionResult"),
    ("src.schemas", "AlignmentMatch"),
    ("src.schemas", "OpenQuestion"),
    ("src.schemas", "UserResolution"),
    ("src.schemas", "RevisionBriefRow"),
    ("src.schemas", "BriefSynthesisResult"),
    ("src.schemas", "RowReviewDecision"),
    ("src.schemas", "DoNotChangeItem"),
    ("src.schemas", "ExportBundle"),
    ("src.graph.state", "QAInterruptPayload"),
    ("src.graph.state", "QAResumeInput"),
    ("src.graph.state", "ReviewInterruptPayload"),
    ("src.graph.state", "ReviewResumeInput"),
]


# ---------------------------------------------------------------------------
# Conditional Edge Routers
# ---------------------------------------------------------------------------


def route_after_ripple(state: BriefGraphState) -> str:
    """Pause for Q&A if any conflicts, missing specs, or derived confirmations exist."""
    return (
        "human_qa_interrupt"
        if state.get("open_questions")
        else "synthesize_brief_and_locks"
    )


def route_after_review(state: BriefGraphState) -> str:
    """Loop back to HITL review until all rows are decided and finalize_now=True."""
    return "finalize_and_export" if state.get("finalized") else "hitl_brief_review"


# ---------------------------------------------------------------------------
# Graph Compilation & Checkpointer Setup
# ---------------------------------------------------------------------------


def build_checkpointer(
    use_sqlite: bool = True,
    db_path: str | Path | None = None,
):
    """
    Create a LangGraph checkpointer configured with our Pydantic msgpack allowlist.
    Uses a persistent SQLite connection (check_same_thread=False) for Streamlit/FastAPI compatibility.
    """
    serde = JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_MSGPACK_MODULES)

    if not use_sqlite:
        return InMemorySaver(serde=serde)

    settings.ensure_directories()
    target_db = Path(db_path) if db_path else settings.sqlite_db_path
    conn = sqlite3.connect(str(target_db), check_same_thread=False)
    saver = SqliteSaver(conn, serde=serde)
    saver.setup()
    return saver


def compile_brief_graph(
    use_sqlite: bool = True,
    db_path: str | Path | None = None,
):
    """Build and compile the 6-stage Packaging Revision Brief StateGraph."""
    builder = StateGraph(BriefGraphState)

    # Register nodes
    builder.add_node("ingest_artwork", ingest_artwork)
    builder.add_node("extract_email_intents", extract_email_intents)
    builder.add_node("align_and_ripple", align_and_ripple)
    builder.add_node("human_qa_interrupt", human_qa_interrupt)
    builder.add_node("synthesize_brief_and_locks", synthesize_brief_and_locks)
    builder.add_node("hitl_brief_review", hitl_brief_review)
    builder.add_node("finalize_and_export", finalize_and_export)

    # Parallel fan-out from START -> join at align_and_ripple
    builder.add_edge(START, "ingest_artwork")
    builder.add_edge(START, "extract_email_intents")
    builder.add_edge("ingest_artwork", "align_and_ripple")
    builder.add_edge("extract_email_intents", "align_and_ripple")

    # Conditional branch into Interrupt 1 or direct synthesis
    builder.add_conditional_edges(
        "align_and_ripple",
        route_after_ripple,
        {
            "human_qa_interrupt": "human_qa_interrupt",
            "synthesize_brief_and_locks": "synthesize_brief_and_locks",
        },
    )
    builder.add_edge("human_qa_interrupt", "synthesize_brief_and_locks")
    builder.add_edge("synthesize_brief_and_locks", "hitl_brief_review")

    # Conditional loop at Interrupt 2 until finalized
    builder.add_conditional_edges(
        "hitl_brief_review",
        route_after_review,
        {
            "finalize_and_export": "finalize_and_export",
            "hitl_brief_review": "hitl_brief_review",
        },
    )
    builder.add_edge("finalize_and_export", END)

    checkpointer = build_checkpointer(use_sqlite=use_sqlite, db_path=db_path)
    return builder.compile(checkpointer=checkpointer)


# Cached singleton for Streamlit / FastAPI entry points
_CACHED_GRAPH = None


def get_brief_graph():
    global _CACHED_GRAPH
    if _CACHED_GRAPH is None:
        _CACHED_GRAPH = compile_brief_graph(use_sqlite=True)
    return _CACHED_GRAPH


# ---------------------------------------------------------------------------
# Thread Execution & Interrupt Inspection Helpers
# ---------------------------------------------------------------------------


def thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def extract_interrupt_payload(graph, thread_id: str) -> dict[str, Any] | None:
    """
    Inspect the persisted checkpoint for `thread_id` and return the active
    interrupt payload dict if execution is currently paused, else None.
    """
    snapshot = graph.get_state(thread_config(thread_id))
    for task in getattr(snapshot, "tasks", ()) or ():
        interrupts = getattr(task, "interrupts", ()) or ()
        if interrupts:
            return interrupts[0].value
    return None


def start_brief_run(
    graph,
    thread_id: str,
    artwork_path: str,
    email_text: str,
    initial_overrides: dict[str, Any] | None = None,
    offline_mode: bool = False,
) -> dict[str, Any]:
    """Start a new graph execution thread until it hits Interrupt 1, Interrupt 2, or END."""
    state = _initial_state(thread_id, artwork_path, email_text, initial_overrides, offline_mode)
    return graph.invoke(state, config=thread_config(thread_id))


def _initial_state(
    thread_id: str,
    artwork_path: str,
    email_text: str,
    initial_overrides: dict[str, Any] | None,
    offline_mode: bool,
) -> BriefGraphState:
    state = create_initial_state(
        run_id=thread_id,
        artwork_path=artwork_path,
        email_text=email_text,
        offline_mode=offline_mode,
    )
    if initial_overrides:
        state.update(initial_overrides)
    return state


def _stream_updates(graph, graph_input: Any, thread_id: str) -> Iterator[tuple[str, Any]]:
    """
    Yield (node_name, update) pairs as each graph node finishes, using LangGraph's
    real `updates` stream. Interrupts are surfaced as ("__interrupt__", payload).
    """
    for chunk in graph.stream(graph_input, config=thread_config(thread_id), stream_mode="updates"):
        if not isinstance(chunk, dict):
            continue
        for node_name, update in chunk.items():
            yield node_name, update


def stream_brief_run(
    graph,
    thread_id: str,
    artwork_path: str,
    email_text: str,
    initial_overrides: dict[str, Any] | None = None,
    offline_mode: bool = False,
) -> Iterator[tuple[str, Any]]:
    """Streaming variant of `start_brief_run` for live progress reporting."""
    state = _initial_state(thread_id, artwork_path, email_text, initial_overrides, offline_mode)
    yield from _stream_updates(graph, state, thread_id)


def stream_resume_run(graph, thread_id: str, resume_payload: Any) -> Iterator[tuple[str, Any]]:
    """Streaming variant of `resume_brief_run`."""
    yield from _stream_updates(graph, Command(resume=resume_payload), thread_id)


def stream_retry_run(graph, thread_id: str) -> Iterator[tuple[str, Any]]:
    """
    Continue a thread from its last saved checkpoint after a failure or interruption
    (re-executes only the nodes listed in `snapshot.next`; completed nodes are not repeated).
    """
    yield from _stream_updates(graph, None, thread_id)


def pending_nodes(graph, thread_id: str) -> tuple[str, ...]:
    """Nodes scheduled to run next for this thread (empty when finished or never started)."""
    snapshot = graph.get_state(thread_config(thread_id))
    return tuple(getattr(snapshot, "next", ()) or ())


def resume_brief_run(
    graph,
    thread_id: str,
    resume_payload: Any,
) -> dict[str, Any]:
    """Resume a paused graph thread from its active interrupt() checkpoint."""
    return graph.invoke(
        Command(resume=resume_payload),
        config=thread_config(thread_id),
    )