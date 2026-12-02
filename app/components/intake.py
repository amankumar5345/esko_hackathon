"""New revision intake: artwork upload + change-request email editor."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pymupdf
import streamlit as st
from PIL import Image

from app.ui import context as ctx
from app.ui import runner
from app.ui.primitives import badge, callout, esc, human_bytes, page_header, render, section, show_callout
from src import sessions
from src.config import settings
from src.demo import create_offline_demo_pack_image, load_email_presets
from src.ingestion.upload_validation import (
    UploadValidationError,
    save_validated_upload,
    validate_upload,
)

MIN_EMAIL_CHARS = 20
MAX_EMAIL_CHARS = 20_000

_SAMPLE_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}


def _discover_sample_artwork() -> Path | None:
    if not settings.sample_inputs_dir.exists():
        return None
    for f in sorted(settings.sample_inputs_dir.iterdir()):
        if f.is_file() and f.suffix.lower() in _SAMPLE_SUFFIXES:
            return f
    return None


@st.cache_data(show_spinner=False, max_entries=16)
def _preview_png(digest: str, data: bytes, kind: str) -> bytes | None:
    """Small first-page preview for the upload card (cached by content hash)."""
    try:
        if kind == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                pix = doc[0].get_pixmap(dpi=60, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        else:
            with Image.open(io.BytesIO(data)) as raw:
                img = raw.convert("RGB")
        img.thumbnail((520, 360))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


@st.cache_data(show_spinner=False, max_entries=16)
def _validate_cached(digest: str, name: str, data: bytes):
    try:
        return validate_upload(name, data), None
    except UploadValidationError as exc:
        return None, str(exc)


def _demo_preview() -> Path:
    return create_offline_demo_pack_image(settings.uploads_dir / "demo_berry_crunch_480g.png")


def _set_email(text: str) -> None:
    st.session_state["email_text_input"] = text


def render_intake(workspace_id: str) -> None:
    page_header(
        "New revision",
        "Artwork & change request",
        "Provide the current packaging artwork and the product team's email. Inputs are treated as data, never as instructions.",
    )

    presets = load_email_presets()
    preset_by_key = {p["key"]: (label, p) for label, p in presets.items()}
    st.session_state.setdefault("email_text_input", presets[next(iter(presets))]["text"])
    st.session_state.setdefault("upload_nonce", 0)
    st.session_state.setdefault("preset_key", "default")

    sample = _discover_sample_artwork()
    options = ["upload"] + (["sample"] if sample else []) + ["offline"]
    labels = {"upload": "Upload artwork", "sample": "Sample file", "offline": "Offline demo"}
    default_mode = st.session_state.get("intake_mode", "upload" if settings.has_api_key() else "offline")
    mode = st.segmented_control(
        "Artwork source",
        options=options,
        format_func=lambda v: labels[v],
        default=default_mode if default_mode in options else "offline",
        key="intake_mode_ctl",
    ) or default_mode
    st.session_state["intake_mode"] = mode
    offline = mode == "offline"

    if not offline and not settings.has_api_key():
        show_callout(
            "<b>No AI provider key is configured.</b> Live analysis of uploaded artwork needs "
            "<span class='ui-mono'>GOOGLE_API_KEY</span> (or OpenAI) in the environment. "
            "Switch to <b>Offline demo</b> to run the full workflow without any API calls.",
            tone="warning",
        )

    col_art, col_mail = st.columns([1, 1.1], gap="large")

    upload_ok = False
    artwork_label = ""
    validated = None
    data: bytes | None = None

    # ------------------------------------------------------------------ artwork
    with col_art:
        section("Current artwork", f"PDF, PNG or JPG · up to {settings.max_upload_mb:g} MB · PDF up to {settings.max_pdf_pages} pages")
        if mode == "upload":
            uploaded = st.file_uploader(
                "Drop packaging artwork here",
                type=["pdf", "png", "jpg", "jpeg"],
                key=f"artwork_upl_{st.session_state['upload_nonce']}",
                help="Vector PDFs give the most exact fine-print text. Raster files are read with vision OCR.",
            )
            if uploaded is not None:
                data = uploaded.getvalue()
                digest = hashlib.sha256(data).hexdigest()
                validated, error = _validate_cached(digest, uploaded.name, data)
                if error:
                    show_callout(f"<b>File rejected.</b> {esc(error)}", tone="error")
                elif validated is not None:
                    upload_ok = True
                    artwork_label = validated.original_name
                    meta = [
                        badge(validated.kind.upper(), "accent", mono=True),
                        badge(human_bytes(validated.size_bytes), "neutral", mono=True),
                        badge(f"{validated.page_count} page(s)", "neutral"),
                    ]
                    if validated.pixel_size:
                        unit = "pt" if validated.kind == "pdf" else "px"
                        meta.append(badge(f"{validated.pixel_size[0]}×{validated.pixel_size[1]} {unit}", "neutral", mono=True))
                    render(
                        f'<div class="ui-card tight ui-enter" style="margin:6px 0"><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">'
                        f'{badge("Validated", "success", dot=True)}{"".join(meta)}</div>'
                        f'<div style="margin-top:6px;color:var(--text);font-size:.85rem;word-break:break-all">{esc(validated.original_name)}</div></div>'
                    )
                    for w in validated.warnings:
                        show_callout(esc(w), tone="warning")
                    prev = _preview_png(digest, data, validated.kind)
                    if prev:
                        st.image(prev, caption="Page 1 preview", width="stretch")
                    if st.button("Remove file", icon=":material/delete:", key="upl_remove", type="tertiary"):
                        st.session_state["upload_nonce"] += 1
                        st.rerun()
        elif mode == "sample" and sample:
            upload_ok = True
            artwork_label = sample.name
            render(
                f'<div class="ui-card tight">{badge("Sample input", "accent")} '
                f'<span class="ui-mono" style="margin-left:6px">{esc(sample.name)}</span>'
                f'<p class="ui-sub" style="font-size:.8rem">From <span class="ui-mono">data/sample_inputs/</span>. Analyzed live with the configured AI provider.</p></div>'
            )
        else:
            upload_ok = True
            artwork_label = "demo_berry_crunch_480g.png"
            render(
                callout(
                    "<b>Offline Berry Crunch demo.</b> A 2-panel 480 g mockup is drawn locally; artwork elements and email "
                    "intents are pre-extracted fixtures. Every deterministic rule, both human checkpoints and all exports run "
                    "for real — with <b>zero external AI requests</b>.",
                    tone="info",
                    ico="shield",
                )
            )
            st.image(str(_demo_preview()), caption="Demo artwork (generated locally)", width="stretch")

    # ------------------------------------------------------------------ email
    with col_mail:
        section("Change-request email", "Paste the email exactly as received; line numbers are used for provenance.")
        preset_keys = [p["key"] for p in presets.values()]
        pill_labels = {"default": "480 → 600 g", "stress_01": "Conflicting premises", "stress_02": "Omitted GS1"}
        chosen = st.pills(
            "Sample emails",
            options=preset_keys,
            format_func=lambda k: pill_labels.get(k, k),
            default=st.session_state["preset_key"],
            key="preset_pills",
        )
        if chosen and chosen != st.session_state["preset_key"]:
            st.session_state["preset_key"] = chosen
            _set_email(preset_by_key[chosen][1]["text"])
            st.rerun()
        active_preset = preset_by_key.get(st.session_state["preset_key"], next(iter(preset_by_key.values())))[1]
        st.caption(active_preset["caption"])

        if offline:
            # Offline intents are fixtures tied to the preset, so the text must match the preset exactly.
            _set_email(active_preset["text"])

        email_text = st.text_area(
            "Email body",
            key="email_text_input",
            height=270,
            placeholder="Hi team, we are moving <product> from 480 g to 600 g from the next production run…",
            disabled=offline,
            help="Offline demo emails are fixed to the selected sample because their intents are pre-extracted." if offline else None,
        )
        text = email_text or ""
        words = len(text.split())
        chars = len(text)
        lines = len([ln for ln in text.splitlines() if ln.strip()])
        tone = "error" if chars > MAX_EMAIL_CHARS or (0 < chars < MIN_EMAIL_CHARS) else "neutral"
        render(
            f'<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:-4px">{badge(f"{words} words", "neutral", mono=True)}'
            f'{badge(f"{chars:,} / {MAX_EMAIL_CHARS:,} chars", tone, mono=True)}{badge(f"{lines} line(s)", "neutral", mono=True)}</div>'
        )
        if not offline:
            b1, b2, _ = st.columns([1, 1, 2])
            with b1:
                with st.popover("Import file", icon=":material/upload_file:"):
                    f = st.file_uploader("Load email from .txt or .eml", type=["txt", "eml"], key="email_file")
                    if f is not None:
                        raw = f.getvalue()[:200_000]
                        try:
                            decoded = raw.decode("utf-8")
                        except UnicodeDecodeError:
                            decoded = raw.decode("latin-1")
                        st.button(
                            "Replace email text",
                            key="email_import_apply",
                            type="primary",
                            on_click=_set_email,
                            args=(decoded.strip()[:MAX_EMAIL_CHARS],),
                        )
            with b2:
                st.button("Clear", icon=":material/backspace:", key="email_clear", type="tertiary", on_click=_set_email, args=("",))

    # ------------------------------------------------------------------ validation + submit
    problems: list[str] = []
    if not upload_ok:
        problems.append("Add an artwork file.")
    if chars < MIN_EMAIL_CHARS:
        problems.append(f"Email needs at least {MIN_EMAIL_CHARS} characters.")
    if chars > MAX_EMAIL_CHARS:
        problems.append(f"Email exceeds {MAX_EMAIL_CHARS:,} characters.")
    if not offline and not settings.has_api_key():
        problems.append("Live analysis requires an AI provider key (or use the offline demo).")

    render('<div style="height:10px"></div>')
    c1, c2 = st.columns([1.3, 3], vertical_alignment="center")
    with c1:
        go = st.button(
            "Analyze artwork & email",
            type="primary",
            icon=":material/auto_awesome:",
            key="cta_analyze",
            width="stretch",
            disabled=bool(problems) or runner.has_pending_action(),
        )
    with c2:
        if problems:
            render(f'<div class="ui-muted" role="status" style="font-size:.82rem">{esc(" ".join(problems))}</div>')
        else:
            render(
                '<div class="ui-muted" role="status" style="font-size:.82rem">Ready. '
                + ("Runs offline — no data leaves this machine." if offline else f"Artwork and email will be sent to {esc(settings.provider_label)} for extraction.")
                + "</div>"
            )

    if not go or problems:
        return

    if offline:
        from app.components.dashboard import start_offline_demo

        start_offline_demo(workspace_id, st.session_state["preset_key"])
        st.rerun()

    tid = sessions.new_thread_id()
    if mode == "upload":
        assert validated is not None and data is not None
        try:
            path = save_validated_upload(validated, data, tid)
        except UploadValidationError as exc:
            show_callout(esc(str(exc)), tone="error")
            return
        artwork_path = str(path)
    else:
        assert sample is not None
        artwork_path = str(sample)

    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Revision")
    title = (Path(artwork_label).stem.replace("_", " ")[:40] or "Revision") + " · " + first_line[:40]
    sessions.register_session(tid, workspace_id, title, artwork_label, "live", "")
    ctx.set_active_thread(tid)
    runner.queue_action("start", tid, artwork_path=artwork_path, email_text=text.strip(), offline_mode=False)
    st.rerun()
