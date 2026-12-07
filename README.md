# Revision Brief — Packaging Artwork Revision Brief Assistant

An audit-grade AI workspace for CPG brand managers. It turns a product team's change-request email plus the current packaging artwork into a zero-ambiguity, six-column design-agency revision brief. It catches hidden regulatory ripple effects, flags email-vs-artwork conflicts, refuses to invent lab data, and enforces row-by-row human approval before anything is exported.

> **Stack:** Python 3.11+ · Streamlit 1.67 · LangGraph (`StateGraph` + `SqliteSaver`) · Pydantic v2 · Gemini 2.5 Pro/Flash (optional OpenAI) · PyMuPDF · Pillow · ReportLab · Pytest (70 offline tests)

---

## What it does

| Stage | What happens | Where |
| :--- | :--- | :--- |
| 1. Artwork ingestion | PDF vector text + vision extraction, bbox snapping, per-element crops | `src/ingestion/artwork_parser.py`, `cropper.py` |
| 2. Email intent extraction | Atomic, typed change intents with verbatim line provenance | `src/ingestion/email_parser.py` |
| 3. Cross-modal alignment | Maps each intent to every matching element; flags premise conflicts | `src/engine/aligner.py` |
| 4. Regulatory ripple analysis | 8 deterministic rules `CPG_01`–`CPG_08` (no LLM memory involved) | `src/engine/cpg_rules.py` |
| 5. Human clarification | **Interrupt 1** — blocking questions need explicit answers | `src/graph/nodes.py::human_qa_interrupt` |
| 6. Brief review & export | **Interrupt 2** — Accept / Edit / Reject per row, then PDF · CSV · Markdown | `nodes.py::hitl_brief_review`, `src/export/brief_exporter.py` |

Stages 1 and 2 run in parallel. Every step is checkpointed to SQLite per `thread_id`, so sessions survive refreshes and restarts.

Deterministic rules flag items that need human or regulatory review. **Passing an internal rule is never a statement of legal or regulatory compliance**, and the UI says so.

---

## The redesigned workspace

The Streamlit app (`app/streamlit_app.py`) is now a full workspace rather than a single form:

- **Sidebar** — product identity, *New revision*, current-session card (status, mode, session ID), workflow navigation with prerequisite gating (locked items explain why), session history, settings, theme switch and AI-provider status.
- **Top bar** — breadcrumbs (workspace / session / page), real checkpoint timestamp from LangGraph, contextual help, theme toggle.
- **Overview** — welcome dashboard with *Start new revision*, one-click *Run sample demo*, recent sessions and the six-stage workflow map. With a session open: live pipeline status, real statistics, requested-change cards with email provenance, and a timestamped activity timeline.
- **New revision** — validated drag-and-drop upload (type, size, signature, page count, resolution warnings, preview, remove), email editor with sample presets, `.txt`/`.eml` import, word/char/line counts, and a gated *Analyze artwork & email* button.
- **Live processing** — the pipeline is rendered from real LangGraph `updates` stream events. Parallel branches show as parallel. Nothing is simulated; there are no fake percentages.
- **Artwork analysis** — interactive canvas (zoom, Ctrl/Cmd+wheel, drag/arrow-key pan, fit, 1:1, reset, fullscreen, page thumbnails, labels toggle) with colour-coded boxes (red conflict, amber regulatory review, violet proposed, green approved, grey unchanged/protected) and a legend. Clicking a box or picking a change request opens an inspector with the original text, proposed change, crop, email evidence, rule references and approval status.
- **Regulatory findings** — CPG rule coverage cards plus searchable findings grouped by severity, with evidence, affected elements, recommended action, resolution and linked brief rows.
- **Conflict resolution (Interrupt 1)** — evidence cards (artwork vs email side by side, crop, regulatory implication). No option is pre-selected, and *Continue analysis* stays disabled until every blocking question is answered.
- **Brief review (Interrupt 2)** — per-row compare view, search and filters, expandable provenance with crops, staged Accept / Edit / Reject (a rationale is required to reject), an approval summary, and a confirmation dialog. *Finalize* stays locked while any row is pending.
- **Protected elements** — the Do-Not-Change manifest, which separates explicit exclusions (rejected in review, or kept unchanged in Q&A) from untouched elements, with crops and filters.
- **Export center** — completion summary, open agency holds, real download cards (size and file name), PDF page preview, CSV table and Markdown source, plus regeneration when files are missing.
- **Session history & settings** — workspace-scoped session list, open by ID, rename, delete (with confirmation), an explicit *Test connection* for the AI provider, and theme.

**Design system** (`app/ui/theme.py`, `app/ui/primitives.py`): dark and light token sets (zinc neutrals, indigo/violet accents, semantic colours) drive both the custom HTML and the native-widget overrides. Typography is Inter (UI), Manrope (headings) and JetBrains Mono (IDs and rule codes). Motion uses 150 ms buttons, 220 ms cards, 300 ms panels and 50 ms staggers, with transform/opacity only, and is disabled under `prefers-reduced-motion`.

**URL state:** `?ws=<workspace>&s=<session>&view=<page>&theme=<dark|light>`. Refreshing the page restores the same session, page and theme. The workspace token scopes the session list, so bookmark it.

### Screenshots

| Dashboard | Artwork analysis (light) |
| :---: | :---: |
| ![Dashboard](docs/screenshots/dashboard.jpg) | ![Artwork analysis](docs/screenshots/artwork_analysis_light.jpg) |
| **Conflict resolution (Interrupt 1)** | **Brief review (Interrupt 2)** |
| ![Conflict resolution](docs/screenshots/conflict_resolution.jpg) | ![Brief review](docs/screenshots/brief_review_finalize.jpg) |
| **Regulatory findings** | **Export center** |
| ![Regulatory findings](docs/screenshots/regulatory_findings.jpg) | ![Export center](docs/screenshots/export_center.jpg) |

### Architecture decision

The app stays on **Streamlit**, now with a CSS design system and one bidirectional `st.components.v2` component (the artwork canvas). Streamlit 1.67 provides dialogs, fragments, toasts, keyed CSS hooks and bidirectional components, which covers the required interactions. The LangGraph interrupts map naturally onto Streamlit reruns. A React/FastAPI rewrite would duplicate stable, tested Python workflows for mostly cosmetic gain.

---

## Repository structure

```text
app/
  streamlit_app.py            # entry point: page config, routing, shell
  ui/
    theme.py                  # design tokens (dark/light) + global CSS
    primitives.py             # escaped HTML building blocks (badges, stats, tables…)
    shell.py                  # sidebar navigation (gated) + top bar
    context.py                # URL-backed navigation, session loading
    runner.py                 # queued graph execution with live progress & retry
    pipeline.py               # workflow stepper + activity timeline
    artwork_canvas.py         # bidirectional artwork viewer component
    insights.py               # pure derivations (element status, stats, holds)
  components/
    dashboard.py              # welcome + session overview
    intake.py                 # upload + email editor
    artwork_viewer.py         # artwork analysis workspace
    regulatory_panel.py       # rule coverage + findings
    qa_panel.py               # Interrupt 1 (builds QAResumeInput)
    review_table.py           # Interrupt 2 (builds ReviewResumeInput)
    locked_panel.py           # Do-Not-Change manifest
    export_center.py          # downloads, previews, regeneration
    history.py, settings_panel.py
src/
  config.py                   # settings (env), limits, provider normalisation
  schemas.py                  # Pydantic v2 contracts
  prompts.py                  # prompts (+ untrusted-input policy)
  errors.py                   # safe user-facing errors + server logging
  sessions.py                 # session registry & processing events (SQLite)
  demo.py                     # offline Berry Crunch fixtures & email presets
  ingestion/                  # artwork parser, cropper, email parser, upload validation
  engine/                     # aligner, CPG rules, rule catalog (display metadata)
  graph/                      # state, nodes, workflow (streaming/retry), progress derivation
  export/brief_exporter.py    # PDF (crops), CSV, Markdown
data/                         # sample email + stress-test emails
storage/                      # runtime: checkpoints, sessions, crops, exports, uploads (git-ignored)
scripts/run_cli_smoke.py      # headless dual-interrupt runner
tests/                        # 70 offline tests
```

---

## Setup

```bash
python3.11 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

Windows PowerShell uses `.venv\Scripts\` instead of `.venv/bin/`.

### Environment (`.env` or Streamlit secrets)

```dotenv
LLM_PROVIDER=google            # google | openai (openai also needs: pip install langchain-openai)
GOOGLE_API_KEY=your_key
VISION_MODEL=gemini-2.5-pro
FAST_MODEL=gemini-2.5-flash
LANGGRAPH_STRICT_MSGPACK=true
DEMO_CACHE_MODE=false
# Optional limits
LLM_TIMEOUT_S=120
LLM_MAX_RETRIES=2
MAX_UPLOAD_MB=25
MAX_PDF_PAGES=12
```

Without a key, the app still runs. Live upload analysis is disabled with an explanation, and the offline demo is fully available.

## Run

```bash
.venv/bin/streamlit run app/streamlit_app.py
```

**Offline demo:** click **Run sample demo** on the dashboard, or choose **New revision → Offline demo** and pick a sample email:

1. *480 → 600 g* — servings 12 → 15, nutrition lock, QUID, honey claim / vegan, copy change, GS1 hold.
2. *Conflicting premises* — `ALIGN_WEIGHT_CONFLICT` (500 g vs 480 g), sweetener conflict, copy mismatch, fractional servings.
3. *Omitted GS1* — `CPG_04_GTIN_HOLD` escalated because a weight change omits a new barcode.

Offline mode never contacts an AI provider. The graph nodes refuse to call one even if a key is configured, and a test enforces this.

## Test

```bash
.venv/bin/python -m pytest -q
```

```bash
.venv/bin/python scripts/run_cli_smoke.py --mock-ingest --auto
```

The suite has 70 tests: the original 27, 32 regression and service tests, and 11 UI-logic tests, including a headless `AppTest` run of the offline demo through both interrupts. All of them run offline.

---

## Contributors

- [Shivam](https://github.com/Shivam6035)
## Deploy (Streamlit Community Cloud or any container)

- Entry point: `app/streamlit_app.py`. Runtime config: `.streamlit/config.toml`. It hides stack traces from users (`showErrorDetails = "none"`), caps uploads at 25 MB and disables usage stats.
- Provide keys as secrets (`GOOGLE_API_KEY`, …). They are copied into the environment at startup and never rendered.
- `storage/` must be writable. On ephemeral hosts, checkpoints and sessions last only as long as the container.
- The workspace link is a capability URL. Anyone holding it can list that workspace's sessions, so do not share it publicly.

## Security notes

- Uploads are checked against an extension allowlist, a size limit and a magic-byte signature, must decode, and are subject to page and pixel-bomb limits. File names are sanitised and stored only inside `storage/uploads`.
- All dynamic text rendered as HTML is escaped. The artwork canvas writes text with `textContent` only.
- Email and artwork content are treated as untrusted data. Prompts carry an explicit policy that instructions inside the data are ignored.
- The session registry uses bound SQL parameters only.
- AI failures are classified into user-safe messages with a reference ID. Full tracebacks go to the server log, never to the UI.

## Known limitations

- Live Gemini/OpenAI extraction was **not** verified in this environment because no API key was available. The offline path, the deterministic engine, both interrupts, the exports and the UI were verified end to end.
- The sidebar collapses fully (native Streamlit behaviour) rather than to an icon rail.
- Navigating away while a run is executing stops it after the current node. The session then shows *Interrupted — resume available*, and resuming continues from the last checkpoint.
- Files removed from git tracking in `storage/uploads/` remain in earlier git history. Rewrite history if that data must be purged.
