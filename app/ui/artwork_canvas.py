"""Interactive artwork canvas built on `st.components.v2` (bidirectional).

Boxes are positioned in percentages of the rendered page inside a single
transformed layer, so zoom/pan/resize never shift them relative to the image.
All element text reaches the DOM through `textContent` / attributes set from
JavaScript, never through innerHTML, so untrusted artwork/LLM text cannot inject
markup.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import streamlit as st

from app.ui.theme import TOKENS
from src.ingestion.cropper import load_artwork_pages

MAX_VIEW_WIDTH = 1500

STATUS_META: dict[str, tuple[str, str]] = {
    "conflict": ("#EF4444", "Conflict / critical"),
    "review": ("#F59E0B", "Regulatory review required"),
    "proposed": ("#8B5CF6", "Proposed modification"),
    "approved": ("#22C55E", "Approved revision"),
    "protected": ("#71717A", "Unchanged / protected"),
}

_CSS = r"""
:host { display: block; }
.cv { --b: #27272A; --s: #18181B; --c: #141417; --t: #FAFAFA; --t2: #A1A1AA; --m: #71717A; --a: #6366F1;
  font-family: Inter, ui-sans-serif, system-ui, sans-serif; color: var(--t); border: 1px solid var(--b); border-radius: 10px;
  background: var(--c); overflow: hidden; display: flex; flex-direction: column; }
.cv:fullscreen { border-radius: 0; }
.bar { display: flex; align-items: center; gap: 4px; padding: 6px 8px; border-bottom: 1px solid var(--b); background: var(--s); flex-wrap: wrap; }
.bar button { all: unset; box-sizing: border-box; height: 28px; min-width: 28px; padding: 0 8px; border-radius: 6px; display: inline-flex;
  align-items: center; justify-content: center; gap: 6px; font-size: 12px; color: var(--t2); cursor: pointer; border: 1px solid transparent;
  transition: background .15s, color .15s, border-color .15s; }
.bar button:hover { background: var(--c); color: var(--t); border-color: var(--b); }
.bar button:focus-visible { outline: 2px solid var(--a); outline-offset: 1px; }
.bar button[aria-pressed="true"] { color: var(--t); background: var(--c); border-color: var(--b); }
.bar .z { font: 500 11px 'JetBrains Mono', ui-monospace, monospace; color: var(--t2); min-width: 46px; text-align: center; }
.bar .sp { flex: 1; }
.bar .pg { font-size: 12px; color: var(--t2); }
.stage { position: relative; overflow: hidden; height: var(--h, 560px); cursor: grab; touch-action: none; outline: none;
  background-image: radial-gradient(var(--b) 1px, transparent 1px); background-size: 16px 16px; }
.cv:fullscreen .stage { height: calc(100vh - 41px); }
.stage.drag { cursor: grabbing; }
.stage:focus-visible { box-shadow: inset 0 0 0 2px var(--a); }
.world { position: absolute; left: 0; top: 0; transform-origin: 0 0; will-change: transform; transition: transform .25s cubic-bezier(.2,.8,.2,1); }
.world.nofx { transition: none; }
.world img { display: block; user-select: none; -webkit-user-drag: none; box-shadow: 0 10px 40px -10px rgba(0,0,0,.6); }
.box { position: absolute; box-sizing: border-box; border: 2px solid var(--col); background: color-mix(in srgb, var(--col) 12%, transparent);
  border-radius: 3px; cursor: pointer; padding: 0; transition: background .18s, box-shadow .18s, opacity .18s; }
.box:hover, .box:focus-visible { background: color-mix(in srgb, var(--col) 26%, transparent); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--col) 35%, transparent); z-index: 3; }
.box.sel { border-width: 3px; background: color-mix(in srgb, var(--col) 20%, transparent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--col) 45%, transparent), 0 0 24px color-mix(in srgb, var(--col) 60%, transparent); z-index: 4; }
.cv.hassel .box:not(.sel) { opacity: .45; }
.box .lab { position: absolute; left: -2px; bottom: 100%; margin-bottom: 2px; background: var(--col); color: #fff; font: 600 10px Inter, sans-serif;
  padding: 2px 5px; border-radius: 3px; white-space: nowrap; pointer-events: none; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
.cv.nolabels .box .lab { display: none; }
.cv.nolabels .box.sel .lab { display: block; }
.tip { position: absolute; pointer-events: none; z-index: 10; background: var(--s); color: var(--t); border: 1px solid var(--b); border-radius: 8px;
  padding: 8px 10px; font-size: 12px; max-width: 300px; box-shadow: 0 10px 30px -10px rgba(0,0,0,.6); opacity: 0; transform: translateY(4px); transition: opacity .12s, transform .12s; }
.tip.on { opacity: 1; transform: none; }
.tip .k { color: var(--m); font-size: 10px; text-transform: uppercase; letter-spacing: .06em; }
.tip .v { margin-top: 3px; color: var(--t2); line-height: 1.4; word-break: break-word; }
.thumbs { display: flex; gap: 8px; padding: 8px; border-top: 1px solid var(--b); overflow-x: auto; background: var(--s); }
.thumbs button { all: unset; cursor: pointer; border: 2px solid transparent; border-radius: 6px; overflow: hidden; flex: none; position: relative; }
.thumbs button[aria-current="true"] { border-color: var(--a); }
.thumbs button:focus-visible { outline: 2px solid var(--a); }
.thumbs img { display: block; height: 64px; }
.thumbs span { position: absolute; right: 3px; bottom: 3px; background: rgba(0,0,0,.65); color: #fff; font-size: 10px; padding: 1px 4px; border-radius: 3px; }
.empty { padding: 40px; text-align: center; color: var(--t2); font-size: 13px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (prefers-reduced-motion: reduce) { .world, .box, .tip { transition: none !important; } }
"""

_JS = r"""
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  if (!data) return;
  let root = parentElement.querySelector('.cv');
  const el = (tag, cls, attrs) => { const n = document.createElement(tag); if (cls) n.className = cls;
    if (attrs) for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };

  if (!root) {
    root = el('div', 'cv');
    root.state = { page: 0, z: 1, x: 0, y: 0, fitted: false, labels: true };
    const bar = el('div', 'bar', { role: 'toolbar', 'aria-label': 'Artwork viewer controls' });
    const mk = (label, txt, fn) => { const b = el('button', '', { type: 'button', 'aria-label': label, title: label }); b.textContent = txt; b.onclick = fn; bar.appendChild(b); return b; };
    root.pageLabel = el('span', 'pg'); bar.appendChild(root.pageLabel);
    root.prevBtn = mk('Previous page', '‹', () => go(root.state.page - 1));
    root.nextBtn = mk('Next page', '›', () => go(root.state.page + 1));
    bar.appendChild(el('span', 'sp'));
    mk('Zoom out', '−', () => zoomBy(1 / 1.25));
    root.zLabel = el('span', 'z', { 'aria-live': 'polite' }); bar.appendChild(root.zLabel);
    mk('Zoom in', '+', () => zoomBy(1.25));
    mk('Fit to screen', 'Fit', () => fit(true));
    mk('Actual size (100%)', '1:1', () => setZoom(1, true));
    root.labelBtn = mk('Toggle element labels', 'Labels', () => { root.state.labels = !root.state.labels; applyLabels(); });
    mk('Reset view', 'Reset', () => { root.state.fitted = false; fit(true); });
    mk('Fullscreen', '⤢', () => { if (document.fullscreenElement) document.exitFullscreen(); else root.requestFullscreen && root.requestFullscreen().then(() => setTimeout(() => fit(true), 80)); });
    root.appendChild(bar);

    const stage = el('div', 'stage', { tabindex: '0', role: 'application', 'aria-label': 'Artwork canvas. Drag or use arrow keys to pan, plus and minus to zoom, 0 to fit.' });
    const world = el('div', 'world');
    const img = el('img', '', { alt: '' });
    world.appendChild(img); stage.appendChild(world); root.appendChild(stage);
    const tip = el('div', 'tip', { role: 'tooltip' }); stage.appendChild(tip);
    root.live = el('div', 'sr', { 'aria-live': 'polite' }); root.appendChild(root.live);
    root.thumbs = el('div', 'thumbs', { role: 'tablist', 'aria-label': 'Pages' }); root.appendChild(root.thumbs);
    Object.assign(root, { stage, world, img, tip });
    parentElement.appendChild(root);

    // Pan with pointer drag
    let drag = null;
    stage.addEventListener('pointerdown', (e) => { if (e.target.closest('.box')) return; drag = { x: e.clientX, y: e.clientY, sx: root.state.x, sy: root.state.y };
      stage.setPointerCapture(e.pointerId); stage.classList.add('drag'); world.classList.add('nofx'); });
    stage.addEventListener('pointermove', (e) => { if (!drag) return; root.state.x = drag.sx + e.clientX - drag.x; root.state.y = drag.sy + e.clientY - drag.y; apply(); });
    const end = () => { drag = null; stage.classList.remove('drag'); world.classList.remove('nofx'); };
    stage.addEventListener('pointerup', end); stage.addEventListener('pointercancel', end);
    // Ctrl/Cmd + wheel zooms around the cursor; plain wheel keeps page scrolling
    stage.addEventListener('wheel', (e) => { if (!(e.ctrlKey || e.metaKey)) return; e.preventDefault();
      const r = stage.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    stage.addEventListener('keydown', (e) => {
      const step = 60; let used = true;
      if (e.key === '+' || e.key === '=') zoomBy(1.25); else if (e.key === '-') zoomBy(1 / 1.25); else if (e.key === '0') fit(true);
      else if (e.key === 'ArrowLeft') { root.state.x += step; apply(); } else if (e.key === 'ArrowRight') { root.state.x -= step; apply(); }
      else if (e.key === 'ArrowUp') { root.state.y += step; apply(); } else if (e.key === 'ArrowDown') { root.state.y -= step; apply(); }
      else used = false; if (used) e.preventDefault(); });
    new ResizeObserver(() => { if (!root.state.userMoved) fit(false); }).observe(stage);
  }

  const S = root.state;
  function apply() { root.world.style.transform = `translate(${S.x}px, ${S.y}px) scale(${S.z})`; root.zLabel.textContent = Math.round(S.z * 100) + '%'; }
  function setZoom(z) { const r = root.stage.getBoundingClientRect(); zoomAt(z / S.z, r.width / 2, r.height / 2); }
  function zoomAt(f, cx, cy) { const nz = Math.min(Math.max(S.z * f, (root.base || 1) * 0.25), Math.max(4, (root.base || 1) * 8));
    const k = nz / S.z; S.x = cx - (cx - S.x) * k; S.y = cy - (cy - S.y) * k; S.z = nz; S.userMoved = true; apply(); }
  function zoomBy(f) { const r = root.stage.getBoundingClientRect(); zoomAt(f, r.width / 2, r.height / 2); }
  function fit(force) { const pg = root.pages && root.pages[S.page]; if (!pg) return; const r = root.stage.getBoundingClientRect();
    if (!r.width || !r.height) return; const z = Math.min((r.width - 32) / pg.w, (r.height - 32) / pg.h);
    root.base = z; S.z = z; S.x = (r.width - pg.w * z) / 2; S.y = (r.height - pg.h * z) / 2; if (force) S.userMoved = false; apply(); }
  function applyLabels() { root.classList.toggle('nolabels', !S.labels); root.labelBtn.setAttribute('aria-pressed', String(S.labels)); }
  function go(p) { if (!root.pages || p < 0 || p >= root.pages.length) return; S.page = p; S.userMoved = false; renderPage(); setTimeout(() => fit(true), 0); }

  function showTip(b, box, ev) { const t = root.tip; t.replaceChildren();
    const k = document.createElement('div'); k.className = 'k'; k.textContent = box.statusLabel + ' · ' + box.category;
    const h = document.createElement('div'); h.style.fontWeight = '600'; h.style.marginTop = '2px'; h.textContent = box.label;
    const v = document.createElement('div'); v.className = 'v'; v.textContent = box.text || '';
    t.append(k, h, v); const r = root.stage.getBoundingClientRect(); const br = b.getBoundingClientRect();
    t.style.left = Math.min(br.left - r.left, r.width - 310) + 'px'; t.style.top = Math.max(br.bottom - r.top + 8, 8) + 'px'; t.classList.add('on'); }

  function renderPage() {
    const pg = root.pages[S.page]; root.img.src = pg.src; root.img.width = pg.w; root.img.height = pg.h;
    root.world.style.width = pg.w + 'px'; root.world.style.height = pg.h + 'px';
    root.world.querySelectorAll('.box').forEach((n) => n.remove());
    const sel = root.selected;
    (root.boxes || []).filter((b) => b.page === S.page + 1).forEach((b) => {
      const n = document.createElement('button'); n.type = 'button'; n.className = 'box' + (b.id === sel ? ' sel' : '');
      n.style.setProperty('--col', b.color); n.style.left = (b.x0 * 100) + '%'; n.style.top = (b.y0 * 100) + '%';
      n.style.width = ((b.x1 - b.x0) * 100) + '%'; n.style.height = ((b.y1 - b.y0) * 100) + '%';
      n.setAttribute('aria-label', b.label + ', ' + b.statusLabel); n.setAttribute('aria-pressed', String(b.id === sel));
      const lab = document.createElement('span'); lab.className = 'lab'; lab.textContent = b.short; n.appendChild(lab);
      n.addEventListener('mouseenter', (e) => showTip(n, b, e)); n.addEventListener('focus', (e) => showTip(n, b, e));
      n.addEventListener('mouseleave', () => root.tip.classList.remove('on')); n.addEventListener('blur', () => root.tip.classList.remove('on'));
      n.addEventListener('click', (e) => { e.stopPropagation(); root.live.textContent = 'Selected ' + b.label; setTriggerValue('select', b.id); });
      root.world.appendChild(n);
    });
    root.classList.toggle('hassel', !!sel && (root.boxes || []).some((b) => b.id === sel));
    root.pageLabel.textContent = 'Page ' + (S.page + 1) + ' / ' + root.pages.length;
    root.prevBtn.disabled = S.page === 0; root.nextBtn.disabled = S.page >= root.pages.length - 1;
    root.prevBtn.style.display = root.nextBtn.style.display = root.pages.length > 1 ? '' : 'none';
    root.thumbs.querySelectorAll('button').forEach((t, i) => t.setAttribute('aria-current', String(i === S.page)));
  }

  // ---- data update ----
  for (const [k, v] of Object.entries(data.theme || {})) root.style.setProperty(k, v);
  root.style.setProperty('--h', (data.height || 560) + 'px');
  const pagesChanged = root.sig !== data.sig;
  root.pages = data.pages || []; root.boxes = data.boxes || []; root.selected = data.selected || null;
  if (!root.pages.length) { root.stage.replaceChildren(); const m = document.createElement('div'); m.className = 'empty'; m.textContent = 'Artwork preview unavailable.'; root.stage.appendChild(m); return; }
  if (pagesChanged) {
    root.sig = data.sig; root.thumbs.replaceChildren();
    if (root.pages.length > 1) root.pages.forEach((p, i) => { const b = document.createElement('button'); b.setAttribute('role', 'tab'); b.setAttribute('aria-label', 'Page ' + (i + 1));
      const im = document.createElement('img'); im.src = p.src; im.alt = ''; im.loading = 'lazy'; const s = document.createElement('span'); s.textContent = String(i + 1);
      b.append(im, s); b.onclick = () => go(i); root.thumbs.appendChild(b); });
    root.thumbs.style.display = root.pages.length > 1 ? '' : 'none';
    S.page = Math.min(S.page, root.pages.length - 1);
  }
  // Jump to the page of an externally selected element
  const selBox = root.boxes.find((b) => b.id === root.selected);
  if (selBox && selBox.page - 1 !== S.page && root.lastSel !== root.selected) { S.page = selBox.page - 1; S.userMoved = false; }
  root.lastSel = root.selected;
  renderPage(); applyLabels();
  if (pagesChanged || !S.userMoved) setTimeout(() => fit(false), 0); else apply();
}
"""

_component = None


def _get_component():
    global _component
    if _component is None:
        _component = st.components.v2.component("artwork_canvas", css=_CSS, js=_JS)
    return _component


@st.cache_data(show_spinner=False, max_entries=24)
def page_images(artwork_path: str, mtime: float) -> list[dict[str, Any]]:
    """Render artwork pages to compressed JPEG data URIs for the viewer (cached per file version)."""
    pages = load_artwork_pages(artwork_path, dpi=110)
    out = []
    for img in pages:
        view = img
        if view.width > MAX_VIEW_WIDTH:
            scale = MAX_VIEW_WIDTH / float(view.width)
            view = view.resize((MAX_VIEW_WIDTH, max(1, int(view.height * scale))))
        buf = io.BytesIO()
        view.convert("RGB").save(buf, format="JPEG", quality=84, optimize=True)
        out.append(
            {
                "src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
                "w": view.width,
                "h": view.height,
            }
        )
    return out


def artwork_pages_for(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return []
    p = Path(path)
    if not p.exists() or not p.is_file():
        return []
    return page_images(str(p), p.stat().st_mtime)


def render_canvas(
    pages: list[dict[str, Any]],
    boxes: list[dict[str, Any]],
    selected: str | None,
    theme: str,
    key: str,
    height: int = 560,
) -> str | None:
    """Mount the canvas; returns the element_id the user clicked during this run (or None)."""
    t = TOKENS["light" if theme == "light" else "dark"]
    theme_vars = {
        "--b": t["border"], "--s": t["surface"], "--c": t["card"], "--t": t["text"],
        "--t2": t["text-2"], "--m": t["muted"], "--a": t["accent"],
    }
    sig = f"{len(pages)}:" + ",".join(str(p['w']) + 'x' + str(p['h']) + ':' + str(len(p['src'])) for p in pages)
    result = _get_component()(
        data={
            "pages": pages,
            "boxes": boxes,
            "selected": selected,
            "theme": theme_vars,
            "height": height,
            "sig": sig,
        },
        key=key,
        on_select_change=lambda: None,
    )
    return getattr(result, "select", None)
