"""Workflow stepper and activity timeline (rendered from real stage/event data)."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from app.ui.primitives import esc, icon
from src.graph.progress import NODE_LABELS, Stage
from src.sessions import EventRecord

_STATUS_LABEL = {
    "pending": "Pending",
    "running": "Running",
    "completed": "Completed",
    "awaiting": "Awaiting input",
    "failed": "Failed",
    "skipped": "Skipped",
}
_STATUS_ICON = {
    "pending": "dot",
    "running": "spin",
    "completed": "check",
    "awaiting": "pause",
    "failed": "x",
    "skipped": "skip",
}


def _node(stage: Stage) -> str:
    return (
        f'<div class="pl-node {stage.status}" role="listitem" aria-label="Stage {stage.index}: {esc(stage.title)} — '
        f'{_STATUS_LABEL[stage.status]}">'
        f'<div class="top"><span class="pl-ico">{icon(_STATUS_ICON[stage.status], 12, 2.6)}</span>'
        f'<span class="num">0{stage.index}</span></div>'
        f'<div class="ttl" style="margin-top:7px">{esc(stage.title)}</div>'
        f'<div class="sub">{esc(stage.subtitle)} · <b style="font-weight:600">{_STATUS_LABEL[stage.status]}</b></div>'
        f'<div class="det">{esc(stage.detail)}</div></div>'
    )


def _link(left: Stage, right: Stage) -> str:
    if right.status == "running":
        cls = "live"
    elif left.status == "completed" and right.status in ("completed", "awaiting", "skipped"):
        cls = "done"
    else:
        cls = ""
    return f'<div class="pl-link {cls}" aria-hidden="true"></div>'


def pipeline_html(stages: list[Stage]) -> str:
    """Six-stage stepper; stages 1 & 2 are drawn as the parallel fan-out they really are."""
    by = {s.key: s for s in stages}
    ingest, email = by["ingest"], by["email"]
    # A combined "branch" stage for link colouring into alignment
    joined_status = (
        "completed"
        if ingest.status == "completed" and email.status == "completed"
        else ("running" if "running" in (ingest.status, email.status) else ingest.status)
    )
    joined = Stage("join", 0, "", "", joined_status, "")  # type: ignore[arg-type]
    parts = [
        f'<div class="pl-par">{_node(ingest)}{_node(email)}</div>',
        _link(joined, by["align"]),
        _node(by["align"]),
        _link(by["align"], by["ripple"]),
        _node(by["ripple"]),
        _link(by["ripple"], by["clarify"]),
        _node(by["clarify"]),
        _link(by["clarify"], by["brief"]),
        _node(by["brief"]),
    ]
    return f'<div class="pl" role="list" aria-label="AI workflow progress">{"".join(parts)}</div>'


def _fmt_ts(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).strftime("%H:%M:%S")
    except ValueError:
        return ts


def timeline_html(events: Iterable[EventRecord], fallback_audit: Iterable[str] = ()) -> str:
    items = []
    for ev in events:
        label = NODE_LABELS.get(ev.node, ev.node.replace("_", " ").title())
        ref = f' <span class="ts">ref {esc(ev.reference)}</span>' if ev.reference else ""
        msg = f'<div class="m">{esc(ev.message)}</div>' if ev.message else ""
        items.append(
            f'<li><span class="d {esc(ev.kind)}"></span><div class="h"><span class="n">{esc(label)}</span>'
            f'<span class="ts">{esc(ev.kind)} · {_fmt_ts(ev.ts)}</span>{ref}</div>{msg}</li>'
        )
    if not items:
        for entry in fallback_audit:
            items.append(f'<li><span class="d completed"></span><div class="m">{esc(entry)}</div></li>')
    if not items:
        return '<p class="ui-muted" style="font-size:.84rem">No processing events recorded yet.</p>'
    return f'<ol class="tl" aria-label="Activity timeline">{"".join(items)}</ol>'
