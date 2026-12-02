"""Reusable, escaped HTML building blocks.

Every value that may come from users, uploaded artwork, email text or an LLM
is passed through `esc()` before being placed in markup. Only static strings
written in this repository are emitted unescaped.
"""

from __future__ import annotations

import html
from typing import Any, Iterable

import streamlit as st

# Icons use the Material Symbols font that ships inside Streamlit (no external request,
# and survives st.html sanitizing, which strips inline <svg>).
_ICONS: dict[str, str] = {
    "check": "check",
    "x": "close",
    "alert": "warning",
    "info": "info",
    "lock": "lock",
    "pause": "pause",
    "dot": "radio_button_unchecked",
    "skip": "redo",
    "file": "description",
    "layers": "layers",
    "shield": "verified_user",
    "sparkle": "auto_awesome",
    "inbox": "inbox",
    "clock": "schedule",
    "box": "package_2",
    "spin": "progress_activity",
}


def esc(value: Any) -> str:
    """HTML-escape any value (None -> empty string)."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def icon(name: str, size: int = 14, stroke: float = 2.0) -> str:  # noqa: ARG001 - stroke kept for API stability
    glyph = _ICONS.get(name, name)
    return f'<span class="msr" style="font-size:{int(size)}px" aria-hidden="true">{esc(glyph)}</span>'


def render(markup: str) -> None:
    """Render trusted-template markup (dynamic parts must already be escaped)."""
    st.html(markup)


def badge(text: str, tone: str = "neutral", dot: bool = False, mono: bool = False, title: str | None = None) -> str:
    cls = f"ui-badge {tone}{' mono' if mono else ''}"
    t = f' title="{esc(title)}"' if title else ""
    d = '<span class="dot"></span>' if dot else ""
    return f'<span class="{cls}"{t}>{d}{esc(text)}</span>'


def page_header(eyebrow: str, title: str, subtitle: str | None = None, right_html: str = "") -> None:
    sub = f'<p class="ui-sub">{esc(subtitle)}</p>' if subtitle else ""
    render(
        f'<div class="ui-page-head"><div class="ui-section" style="margin:0"><div>'
        f'<p class="ui-eyebrow">{esc(eyebrow)}</p><h1 class="ui-h1">{esc(title)}</h1>{sub}</div>'
        f'<div>{right_html}</div></div></div>'
    )


def section(title: str, hint: str | None = None, right_html: str = "") -> None:
    h = f'<p class="ui-sub" style="margin-top:2px;font-size:.82rem">{esc(hint)}</p>' if hint else ""
    render(f'<div class="ui-section"><div><h2 class="ui-h2">{esc(title)}</h2>{h}</div><div>{right_html}</div></div>')


def stat_grid(items: Iterable[tuple[str, Any, str | None, str | None]]) -> None:
    """items: (label, value, hint, tone) — tone in error|warning|success|accent|violet|None."""
    cells = []
    for label, value, hint, tone in items:
        tcls = f" tone-{tone}" if tone else ""
        h = f'<div class="hint">{esc(hint)}</div>' if hint else ""
        cells.append(
            f'<div class="ui-stat{tcls}" role="group" aria-label="{esc(label)}"><div class="lbl" title="{esc(label)}">{esc(label)}</div><div class="val">{esc(value)}</div>{h}</div>'
        )
    render(f'<div class="ui-stats ui-stagger">{"".join(cells)}</div>')


def empty_state(title: str, body: str, ico: str = "inbox") -> None:
    render(
        f'<div class="ui-empty ui-enter"><div class="ico">{icon(ico, 18)}</div>'
        f"<h4>{esc(title)}</h4><p>{esc(body)}</p></div>"
    )


def callout(body_html: str, tone: str = "info", ico: str | None = None) -> str:
    ic = icon(ico or {"warning": "alert", "error": "alert", "success": "check"}.get(tone, "info"), 16)
    role = ' role="alert"' if tone in ("error", "warning") else ""
    return f'<div class="ui-callout {tone}"{role}><span class="ico">{ic}</span><div>{body_html}</div></div>'


def show_callout(body_html: str, tone: str = "info", ico: str | None = None) -> None:
    render(callout(body_html, tone, ico))


def kv(pairs: Iterable[tuple[str, Any]], mono_keys: Iterable[str] = ()) -> str:
    mono = set(mono_keys)
    rows = []
    for k, v in pairs:
        val = esc(v) if v not in (None, "") else '<span class="ui-muted">—</span>'
        cls = ' class="ui-mono"' if k in mono else ""
        rows.append(f"<dt>{esc(k)}</dt><dd{cls}>{val}</dd>")
    return f'<dl class="ui-kv">{"".join(rows)}</dl>'


def table(columns: list[str], rows: list[list[Any]], mono_cols: Iterable[int] = (), caption: str | None = None) -> None:
    mono = set(mono_cols)
    head = "".join(f'<th scope="col">{esc(c)}</th>' for c in columns)
    body = []
    for r in rows:
        tds = "".join(
            f'<td class="mono">{esc(v)}</td>' if i in mono else f"<td>{esc(v)}</td>" for i, v in enumerate(r)
        )
        body.append(f"<tr>{tds}</tr>")
    cap = f'<caption class="ui-muted" style="caption-side:bottom;padding:8px;font-size:.75rem">{esc(caption)}</caption>' if caption else ""
    render(f'<div class="ui-table-wrap"><table class="ui-table">{cap}<thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def progress_bar(done: int, total: int, label: str) -> None:
    pct = 0 if total <= 0 else round(100 * done / total)
    render(
        f'<div style="display:flex;justify-content:space-between;font-size:.78rem;color:var(--text-2);margin-bottom:5px">'
        f"<span>{esc(label)}</span><span class=\"ui-mono\">{done}/{total}</span></div>"
        f'<div class="ui-progress" role="progressbar" aria-valuemin="0" aria-valuemax="{total}" aria-valuenow="{done}" '
        f'aria-label="{esc(label)}"><i style="width:{pct}%"></i></div>'
    )


def legend(items: Iterable[tuple[str, str]]) -> str:
    """items: (css colour var name, label)."""
    spans = "".join(
        f'<span><i style="border-color:var(--{c});background:color-mix(in srgb, var(--{c}) 22%, transparent)"></i>{esc(t)}</span>'
        for c, t in items
    )
    return f'<div class="ui-legend" aria-label="Colour legend">{spans}</div>'


def skeleton(lines: int = 3) -> None:
    widths = [92, 78, 64, 85, 70]
    bars = "".join(
        f'<div class="ui-skel" style="width:{widths[i % len(widths)]}%;margin:8px 0"></div>' for i in range(lines)
    )
    render(f'<div class="ui-card" aria-busy="true" aria-label="Loading">{bars}</div>')


def human_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def to_dict(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return dict(obj)


def pretty(value: str | None) -> str:
    return (value or "").replace("_", " ").strip().title()
