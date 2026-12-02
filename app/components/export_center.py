"""Export center: finalized summary, real downloads, previews and regeneration."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pymupdf
import streamlit as st
from PIL import Image

from app.ui.context import SessionView
from app.ui.insights import is_explicit_lock, is_hold, locks, rows
from app.ui.primitives import badge, esc, human_bytes, icon, page_header, render, section, show_callout, stat_grid, table, to_dict
from src.config import settings
from src.errors import to_user_error
from src.export.brief_exporter import export_agency_brief
from src.schemas import ArtworkInventory, DoNotChangeItem, RevisionBriefRow


def _safe_export_path(raw: str | None) -> Path | None:
    """Only serve files that live inside the configured exports directory."""
    if not raw:
        return None
    p = Path(raw).resolve()
    root = settings.exports_dir.resolve()
    if root not in p.parents:
        return None
    return p


@st.cache_data(show_spinner=False, max_entries=8)
def _pdf_preview(path: str, mtime: float, page: int) -> tuple[bytes, int] | None:
    try:
        with pymupdf.open(path) as doc:
            n = doc.page_count
            pix = doc[min(page, n - 1)].get_pixmap(dpi=80, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue(), n
    except Exception:
        return None


def _regenerate(sv: SessionView) -> None:
    v = sv.values
    try:
        export_agency_brief(
            run_id=v["run_id"],
            inventory=ArtworkInventory.model_validate(to_dict(v["inventory"])),
            rows=[RevisionBriefRow.model_validate(to_dict(r)) for r in v.get("draft_rows") or []],
            do_not_change=[DoNotChangeItem.model_validate(to_dict(d)) for d in v.get("do_not_change") or []],
        )
        st.toast("Deliverables regenerated from the finalized checkpoint", icon=":material/check_circle:")
    except Exception as exc:  # noqa: BLE001
        err = to_user_error(exc, "export:regenerate")
        st.session_state["export_error"] = f"{err.title}. {err.message} (ref {err.reference})"


def render_export_center(sv: SessionView) -> None:
    v = sv.values
    brief = rows(v, None)
    lk = locks(v, None)
    bundle = to_dict(v.get("export_bundle"))
    holds = [r for r in brief if is_hold(r)]
    explicit = [d for d in lk if is_explicit_lock(d.get("lock_reason"))]

    render(
        '<div class="ui-hero" style="padding:20px 22px"><div style="display:flex;gap:14px;align-items:center">'
        '<div style="width:42px;height:42px;border-radius:50%;display:grid;place-items:center;background:var(--success);color:#fff;flex:none" class="pl-node completed">'
        + icon("check", 22, 3)
        + '</div><div><p class="ui-eyebrow" style="margin:0">Workflow complete</p>'
        f'<h1 style="font-size:1.4rem !important;margin:2px 0 0">Agency brief approved & exported</h1>'
        f'<p style="font-size:.86rem">Every row was reviewed by a human. Generated {esc(bundle.get("generated_at") or "")}.</p></div></div></div>'
    )
    render('<div style="height:12px"></div>')
    stat_grid(
        [
            ("Approved changes", len(brief), f"{sum(1 for r in brief if r.get('review_status') == 'edited')} edited inline", "success"),
            ("High-risk regulatory", sum(1 for r in brief if r.get("risk_level") == "regulatory_high"), "Rows needing care at prepress", "error"),
            ("Agency holds", len(holds), "Placeholders — no invented data", "info" if holds else None),
            ("Protected elements", len(lk), f"{len(explicit)} explicit exclusion(s)", None),
        ]
    )
    if holds:
        show_callout(
            "<b>Open agency holds remain.</b> "
            + "; ".join(f"{esc(r.get('element'))}: {esc(str(r.get('new_value'))[:90])}" for r in holds)
            + ". These must be completed with lab or GS1 data before print.",
            tone="warning",
        )
        render('<div style="height:10px"></div>')

    err = st.session_state.pop("export_error", None)
    if err:
        show_callout(esc(err), tone="error")

    section("Deliverables", "Real files generated from the finalized LangGraph checkpoint.")
    files = [
        ("PDF revision brief", "PDF", "#DC2626", _safe_export_path(bundle.get("pdf_path")), "application/pdf", "Landscape A4 · crops embedded · Do-Not-Change manifest"),
        ("CSV revision brief", "CSV", "#16A34A", _safe_export_path(bundle.get("csv_path")), "text/csv", "Exact six-column agency schema"),
        ("Markdown brief", "MD", "#4F46E5", _safe_export_path(bundle.get("markdown_path")), "text/markdown", "Brief + manifest for docs & tickets"),
    ]
    missing = False
    cols = st.columns(3, gap="medium")
    for col, (title, ext, color, path, mime, desc) in zip(cols, files):
        with col:
            with st.container(border=True):
                exists = path is not None and path.is_file()
                meta = f"{human_bytes(path.stat().st_size)} · {path.name}" if exists else "File not found on disk"
                render(
                    f'<div class="ui-dl"><div class="fi" style="background:{color}">{ext}</div><div style="min-width:0">'
                    f'<div style="color:var(--text);font-weight:600;font-size:.9rem">{esc(title)}</div>'
                    f'<div class="ui-muted" style="font-size:.74rem;margin-top:2px">{esc(desc)}</div>'
                    f'<div class="ui-mono" style="font-size:.7rem;margin-top:6px;word-break:break-all">{esc(meta)}</div></div></div>'
                )
                render('<div style="height:8px"></div>')
                if exists:
                    st.download_button(
                        f"Download {ext}",
                        data=path.read_bytes(),
                        file_name=path.name,
                        mime=mime,
                        key=f"dl_{ext}",
                        icon=":material/download:",
                        width="stretch",
                        type="primary" if ext == "PDF" else "secondary",
                        on_click="ignore",
                    )
                else:
                    missing = True
                    st.button(f"{ext} unavailable", disabled=True, key=f"dl_na_{ext}", width="stretch")
    if missing:
        show_callout("Some deliverables are missing on disk (for example after a storage cleanup).", tone="warning")
        if st.button("Regenerate missing files", icon=":material/refresh:", key="regen_missing", type="primary"):
            _regenerate(sv)
            st.rerun()
    elif st.button("Regenerate deliverables", icon=":material/refresh:", key="regen", type="tertiary"):
        _regenerate(sv)
        st.rerun()

    render('<div style="height:14px"></div>')
    section("Preview")
    t_pdf, t_csv, t_md = st.tabs(["PDF", "CSV", "Markdown"])
    pdf_path, csv_path, md_path = files[0][3], files[1][3], files[2][3]
    with t_pdf:
        if pdf_path and pdf_path.is_file():
            first = _pdf_preview(str(pdf_path), pdf_path.stat().st_mtime, 0)
            n = first[1] if first else 1
            page = st.number_input("Page", 1, max(1, n), 1, key="pdf_page") - 1 if n > 1 else 0
            prev = _pdf_preview(str(pdf_path), pdf_path.stat().st_mtime, page)
            if prev:
                st.image(prev[0], caption=f"Page {page + 1} of {n}", width="stretch")
        else:
            st.caption("PDF not available.")
    with t_csv:
        if csv_path and csv_path.is_file():
            with csv_path.open(encoding="utf-8") as fh:
                data = list(csv.reader(fh))
            if data:
                table(data[0], data[1:])
        else:
            st.caption("CSV not available.")
    with t_md:
        if md_path and md_path.is_file():
            st.code(md_path.read_text(encoding="utf-8"), language="markdown", wrap_lines=True)
        else:
            st.caption("Markdown not available.")

    render('<div style="height:10px"></div>')
    render(
        f'<div style="display:flex;gap:6px;flex-wrap:wrap">{badge(f"Session {sv.thread_id}", "neutral", mono=True)}'
        f'{badge("Offline demo" if sv.offline else "Live AI", "info" if sv.offline else "accent")}</div>'
    )
