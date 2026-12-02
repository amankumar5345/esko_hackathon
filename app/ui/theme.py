"""Design tokens and global stylesheet for the Streamlit workspace.

Every colour used by custom HTML *and* by the native Streamlit widget overrides
is a CSS custom property, so switching theme only swaps the token values.
"""

from __future__ import annotations

from typing import Literal

import streamlit as st

ThemeName = Literal["dark", "light"]

TOKENS: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#09090B",
        "bg-2": "#111113",
        "surface": "#18181B",
        "card": "#141417",
        "card-hover": "#1A1A1E",
        "border": "#27272A",
        "border-strong": "#3F3F46",
        "text": "#FAFAFA",
        "text-2": "#A1A1AA",
        "muted": "#8B8B94",
        "accent": "#6366F1",
        "accent-2": "#8B5CF6",
        "accent-text": "#A5B4FC",
        "accent-soft": "rgba(99,102,241,0.14)",
        "success": "#22C55E",
        "success-text": "#4ADE80",
        "success-soft": "rgba(34,197,94,0.12)",
        "warning": "#F59E0B",
        "warning-text": "#FBBF24",
        "warning-soft": "rgba(245,158,11,0.12)",
        "error": "#EF4444",
        "error-text": "#F87171",
        "error-soft": "rgba(239,68,68,0.12)",
        "info": "#38BDF8",
        "info-text": "#7DD3FC",
        "info-soft": "rgba(56,189,248,0.12)",
        "violet": "#8B5CF6",
        "violet-text": "#C4B5FD",
        "violet-soft": "rgba(139,92,246,0.14)",
        "neutral": "#71717A",
        "neutral-soft": "rgba(113,113,122,0.16)",
        "shadow": "0 1px 2px rgba(0,0,0,.5), 0 8px 24px -12px rgba(0,0,0,.6)",
        "shadow-lg": "0 12px 40px -12px rgba(0,0,0,.75)",
        "glow": "0 0 0 1px rgba(99,102,241,.35), 0 8px 32px -8px rgba(99,102,241,.45)",
        "scheme": "dark",
    },
    "light": {
        "bg": "#F8F8F7",
        "bg-2": "#F1F1EF",
        "surface": "#FFFFFF",
        "card": "#FFFFFF",
        "card-hover": "#FCFCFB",
        "border": "#E4E4E7",
        "border-strong": "#D4D4D8",
        "text": "#18181B",
        "text-2": "#52525B",
        "muted": "#6B6B74",
        "accent": "#4F46E5",
        "accent-2": "#7C3AED",
        "accent-text": "#4338CA",
        "accent-soft": "rgba(79,70,229,0.09)",
        "success": "#16A34A",
        "success-text": "#15803D",
        "success-soft": "rgba(22,163,74,0.10)",
        "warning": "#D97706",
        "warning-text": "#B45309",
        "warning-soft": "rgba(217,119,6,0.11)",
        "error": "#DC2626",
        "error-text": "#B91C1C",
        "error-soft": "rgba(220,38,38,0.09)",
        "info": "#0284C7",
        "info-text": "#0369A1",
        "info-soft": "rgba(2,132,199,0.09)",
        "violet": "#7C3AED",
        "violet-text": "#6D28D9",
        "violet-soft": "rgba(124,58,237,0.10)",
        "neutral": "#71717A",
        "neutral-soft": "rgba(113,113,122,0.12)",
        "shadow": "0 1px 2px rgba(24,24,27,.06), 0 8px 24px -14px rgba(24,24,27,.18)",
        "shadow-lg": "0 16px 40px -16px rgba(24,24,27,.28)",
        "glow": "0 0 0 1px rgba(79,70,229,.25), 0 8px 28px -10px rgba(79,70,229,.35)",
        "scheme": "light",
    },
}

FONT_IMPORT = (
    "https://fonts.googleapis.com/css2?"
    "family=Inter:wght@400;500;600;700&family=Manrope:wght@600;700;800"
    "&family=JetBrains+Mono:wght@400;500&display=swap"
)


def _vars(theme: ThemeName) -> str:
    t = TOKENS[theme]
    lines = [f"--{k}: {v};" for k, v in t.items() if k != "scheme"]
    return "\n".join(lines) + f"\ncolor-scheme: {t['scheme']};"


_BASE_CSS = r"""
@import url('__FONT__');

:root, .stApp {
__VARS__
  --font-sans: 'Inter', ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif;
  --font-head: 'Manrope', 'Inter', ui-sans-serif, system-ui, sans-serif;
  --font-mono: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace;
  --r-sm: 6px; --r-md: 8px; --r-lg: 10px;
  --ease: cubic-bezier(.2,.8,.2,1);
  --t-fast: 150ms; --t-card: 220ms; --t-panel: 300ms;
}

/* ---------- App frame ---------- */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
  background: var(--bg) !important; color: var(--text); font-family: var(--font-sans);
}
.stApp { -webkit-font-smoothing: antialiased; }
[data-testid="stHeader"] { background: transparent !important; pointer-events: none; }
[data-testid="stHeader"] button, [data-testid="stHeader"] a, [data-testid="stExpandSidebarButton"] { pointer-events: auto; }
[data-testid="stExpandSidebarButton"] { background: var(--surface) !important; border: 1px solid var(--border) !important; border-radius: var(--r-md) !important; }
[data-testid="stToolbarActions"], [data-testid="stMainMenu"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] { display: none !important; }
[data-testid="stToolbar"] { background: transparent !important; }
.block-container, [data-testid="stMainBlockContainer"] {
  padding-top: 1.1rem !important; padding-bottom: 4rem !important; max-width: 1480px;
  padding-left: 2rem !important; padding-right: 2rem !important;
}
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding-left: 1rem !important; padding-right: 1rem !important; }
}
p, li, label, span, div { font-family: var(--font-sans); }
h1, h2, h3, h4 { font-family: var(--font-head) !important; color: var(--text) !important; letter-spacing: -0.02em; }
.stMarkdown p, .stMarkdown li { color: var(--text-2); }
code, pre, kbd { font-family: var(--font-mono) !important; }
[data-testid="stMarkdownContainer"] code { background: var(--surface); color: var(--accent-text); border: 1px solid var(--border); border-radius: 4px; padding: 0 4px; font-size: .82em; }
a { color: var(--accent-text); }
hr { border-color: var(--border) !important; }
::selection { background: var(--accent-soft); }
*:focus-visible { outline: 2px solid var(--accent) !important; outline-offset: 2px !important; border-radius: 6px; }

/* ---------- Sidebar ---------- */
[data-testid="stSidebar"] { background: var(--bg-2) !important; border-right: 1px solid var(--border); }
[data-testid="stSidebar"] > div:first-child { background: var(--bg-2) !important; }
[data-testid="stSidebarContent"] { padding-top: .25rem; }
[data-testid="stSidebarUserContent"] { padding: .5rem .85rem 1.5rem !important; }
[data-testid="stSidebarHeader"] { padding: .6rem .85rem 0 !important; }
[data-testid="stSidebarCollapseButton"] button, [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] svg, [data-testid="stExpandSidebarButton"] svg { color: var(--text-2) !important; fill: currentColor; }
[data-testid="stSidebarCollapseButton"] span, [data-testid="stExpandSidebarButton"] span { color: var(--text-2) !important; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: .3rem; }

/* nav buttons: keyed st.button -> .st-key-nav_* */
[class*="st-key-nav_"] .stButton button {
  justify-content: flex-start !important; background: transparent !important; border: 1px solid transparent !important;
  color: var(--text-2) !important; font-weight: 500 !important; font-size: .86rem !important; min-height: 34px !important;
  padding: 4px 10px !important; border-radius: var(--r-md) !important; position: relative;
  transition: background var(--t-fast) var(--ease), color var(--t-fast) var(--ease);
}
[class*="st-key-nav_"] .stButton button p { font-size: .86rem !important; }
[class*="st-key-nav_"] .stButton button > div { justify-content: flex-start !important; width: 100%; gap: 8px; }
[class*="st-key-nav_"] .stButton button:hover:not(:disabled) { background: var(--surface) !important; color: var(--text) !important; }
[class*="st-key-nav_"] .stButton button:disabled { opacity: .45; cursor: not-allowed; }
[class*="st-key-nav_"][class*="__on"] .stButton button { background: var(--surface) !important; color: var(--text) !important; border-color: var(--border) !important; }
[class*="st-key-nav_"][class*="__on"] .stButton button::before {
  content: ""; position: absolute; left: -1px; top: 8px; bottom: 8px; width: 2px; border-radius: 2px;
  background: var(--accent); animation: navIn var(--t-panel) var(--ease);
}
@keyframes navIn { from { transform: scaleY(0); } to { transform: scaleY(1); } }

/* ---------- Buttons ---------- */
.stButton button, .stDownloadButton button, .stFormSubmitButton button, [data-testid="stPopover"] button {
  border-radius: var(--r-md) !important; font-weight: 500 !important; font-size: .875rem !important;
  border: 1px solid var(--border-strong) !important; background: var(--surface) !important; color: var(--text) !important;
  box-shadow: none !important; min-height: 36px;
  transition: background var(--t-fast) var(--ease), border-color var(--t-fast) var(--ease), transform var(--t-fast) var(--ease), box-shadow var(--t-fast) var(--ease);
}
.stButton button:hover:not(:disabled), .stDownloadButton button:hover:not(:disabled), [data-testid="stPopover"] button:hover {
  border-color: var(--muted) !important; background: var(--card-hover) !important;
}
.stButton button:active:not(:disabled) { transform: translateY(1px); }
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"], .stFormSubmitButton button[kind="primary"],
[data-testid="stBaseButton-primary"] {
  background: var(--accent) !important; border-color: transparent !important; color: #fff !important;
}
.stButton button[kind="primary"]:hover:not(:disabled), [data-testid="stBaseButton-primary"]:hover:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 88%, white) !important; box-shadow: var(--glow) !important;
}
.stButton button:disabled, .stDownloadButton button:disabled { opacity: .5 !important; cursor: not-allowed !important; }
.stButton button[kind="tertiary"] { border: none !important; background: transparent !important; color: var(--text-2) !important; }
.stButton button[kind="tertiary"]:hover { color: var(--text) !important; }
[class*="st-key-cta_"] button { min-height: 42px !important; font-weight: 600 !important; }

/* ---------- Inputs ---------- */
.stSelectbox [role="group"], .stMultiSelect [role="group"], .stDateInput [role="group"] {
  background: var(--surface) !important; border-color: var(--border) !important; color: var(--text) !important; border-radius: var(--r-md) !important;
}
.stSelectbox [role="group"]:focus-within, .stMultiSelect [role="group"]:focus-within { border-color: var(--accent) !important; box-shadow: 0 0 0 3px var(--accent-soft) !important; }
.stSelectbox input, .stMultiSelect input { color: var(--text) !important; }
.stSelectbox button, .stMultiSelect button { color: var(--text-2) !important; background: transparent !important; }
[role="listbox"] { background: var(--surface) !important; color: var(--text) !important; border-color: var(--border) !important; }
[role="option"] { color: var(--text) !important; }
[role="option"][data-focused="true"], [role="option"][data-hovered="true"], [role="option"][aria-selected="true"] { background: var(--accent-soft) !important; }
.react-aria-Popover, [data-testid="stSelectboxVirtualDropdown"] { background: var(--surface) !important; border: 1px solid var(--border) !important; border-radius: var(--r-md) !important; box-shadow: var(--shadow-lg) !important; }
[data-baseweb="select"] div { background-color: transparent !important; }
[data-baseweb="select"] *, [data-baseweb="select"] input { color: var(--text) !important; }
[data-baseweb="select"] [aria-hidden="true"] + div, [data-baseweb="select"] input::placeholder { color: var(--muted) !important; }
[data-testid="stNumberInputContainer"], [data-testid="stNumberInput"] button { background: var(--surface) !important; color: var(--text) !important; border-color: var(--border) !important; }
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div, [data-baseweb="base-input"] {
  background: var(--surface) !important; border-color: var(--border) !important; border-radius: var(--r-md) !important;
}
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within, [data-baseweb="select"] > div:focus-within {
  border-color: var(--accent) !important; box-shadow: 0 0 0 3px var(--accent-soft) !important;
}
input, textarea { color: var(--text) !important; background: transparent !important; font-family: var(--font-sans) !important; caret-color: var(--accent); }
textarea { font-size: .9rem !important; line-height: 1.55 !important; }
textarea:disabled, input:disabled { color: var(--text-2) !important; -webkit-text-fill-color: var(--text-2) !important; cursor: not-allowed; }
input::placeholder, textarea::placeholder { color: var(--muted) !important; opacity: 1; }
[data-baseweb="select"] span, [data-baseweb="select"] div { color: var(--text); }
[data-baseweb="select"] svg { color: var(--text-2); }
[data-baseweb="popover"] > div, [data-baseweb="popover"] ul, [data-baseweb="menu"] {
  background: var(--surface) !important; border: 1px solid var(--border) !important; border-radius: var(--r-md) !important; box-shadow: var(--shadow-lg) !important;
}
[data-baseweb="popover"] li { color: var(--text) !important; background: transparent !important; }
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] li[aria-selected="true"] { background: var(--accent-soft) !important; }
[data-testid="stWidgetLabel"] p, .stRadio label p, .stCheckbox label p, .stToggle label p { color: var(--text-2) !important; font-size: .82rem !important; font-weight: 500; }
[data-testid="stWidgetLabel"] p { color: var(--text) !important; }
.stRadio [role="radiogroup"] label p { color: var(--text) !important; font-size: .875rem !important; font-weight: 400; }
[data-baseweb="radio"] > div:first-child, [data-baseweb="checkbox"] > span { border-color: var(--border-strong) !important; }
[data-testid="stTooltipIcon"] svg { color: var(--muted) !important; }
[data-baseweb="tooltip"] > div { background: var(--surface) !important; color: var(--text) !important; border: 1px solid var(--border); border-radius: var(--r-sm) !important; }

/* segmented control / pills */
[data-testid="stButtonGroup"] button { background: var(--surface) !important; border-color: var(--border) !important; color: var(--text-2) !important; font-size: .82rem !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[kind*="Active"] {
  background: var(--accent-soft) !important; color: var(--accent-text) !important; border-color: color-mix(in srgb, var(--accent) 45%, transparent) !important;
}

/* file uploader as dropzone */
[data-testid="stFileUploaderDropzone"] {
  background: var(--surface) !important; border: 1.5px dashed var(--border-strong) !important; border-radius: var(--r-lg) !important;
  padding: 1.4rem 1rem !important; transition: border-color var(--t-card) var(--ease), background var(--t-card) var(--ease);
}
[data-testid="stFileUploaderDropzone"]:hover { border-color: var(--accent) !important; background: var(--accent-soft) !important; }
[data-testid="stFileUploaderDropzoneInstructions"] span, [data-testid="stFileUploaderDropzoneInstructions"] small { color: var(--text-2) !important; }
[data-testid="stFileUploaderFile"] { background: var(--card); border: 1px solid var(--border); border-radius: var(--r-md); padding: 6px 8px; }
[data-testid="stFileUploaderFileName"] { color: var(--text) !important; }

/* expander */
[data-testid="stExpander"] details { background: var(--card) !important; border: 1px solid var(--border) !important; border-radius: var(--r-lg) !important; }
[data-testid="stExpander"] summary { color: var(--text) !important; font-weight: 500; }
[data-testid="stExpander"] summary:hover { color: var(--accent-text) !important; }
[data-testid="stExpanderDetails"] { animation: fadeUp var(--t-card) var(--ease); }

/* tabs */
[data-baseweb="tab-list"] { gap: 2px; border-bottom: 1px solid var(--border); }
[data-baseweb="tab"] { color: var(--text-2) !important; font-weight: 500; background: transparent !important; }
[data-baseweb="tab"][aria-selected="true"] { color: var(--text) !important; }
[data-baseweb="tab-highlight"] { background: var(--accent) !important; }
[data-baseweb="tab-border"] { display: none; }

/* bordered containers, popover, dialog, toast, alerts, code */
[data-testid="stVerticalBlockBorderWrapper"][class*="st-emotion"]:has(> div > [data-testid="stVerticalBlock"]) { border-color: var(--border); }
div[data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][style*="border"], [data-testid="stVerticalBlockBorderWrapper"] { border-color: var(--border) !important; border-radius: var(--r-lg) !important; }
[data-testid="stPopoverBody"] { background: var(--surface) !important; border: 1px solid var(--border) !important; border-radius: var(--r-lg) !important; color: var(--text); }
[role="dialog"] { background: var(--surface) !important; color: var(--text) !important; border: 1px solid var(--border) !important; border-radius: 12px !important; animation: dialogIn var(--t-panel) var(--ease); }
[role="dialog"] h2 { font-size: 1.1rem !important; }
@keyframes dialogIn { from { opacity: 0; transform: translateY(8px) scale(.98); } to { opacity: 1; transform: none; } }
[data-testid="stToast"] { background: var(--surface) !important; color: var(--text) !important; border: 1px solid var(--border) !important; border-radius: var(--r-lg) !important; box-shadow: var(--shadow-lg) !important; }
[data-testid="stToast"] p { color: var(--text) !important; }
[data-testid="stAlert"] > div { border-radius: var(--r-md) !important; }
[data-testid="stAlertContentInfo"] { background: var(--info-soft) !important; color: var(--text) !important; }
[data-testid="stAlertContentWarning"] { background: var(--warning-soft) !important; color: var(--text) !important; }
[data-testid="stAlertContentError"] { background: var(--error-soft) !important; color: var(--text) !important; }
[data-testid="stAlertContentSuccess"] { background: var(--success-soft) !important; color: var(--text) !important; }
[data-testid="stAlert"] p { color: var(--text) !important; }
[data-testid="stCode"] pre, .stCode pre { background: var(--surface) !important; border: 1px solid var(--border); border-radius: var(--r-md) !important; }
[data-testid="stCode"] code { color: var(--text) !important; }
[data-testid="stCaptionContainer"], .stCaption, [data-testid="stCaptionContainer"] p { color: var(--muted) !important; }
[data-testid="stImage"] img { border-radius: var(--r-md); }
[data-testid="stSkeleton"] { background: var(--surface) !important; }

/* ---------- Custom components ---------- */
.msr { font-family: 'Material Symbols Rounded'; font-weight: 400; font-style: normal; line-height: 1; letter-spacing: normal;
  text-transform: none; display: inline-block; white-space: nowrap; direction: ltr; font-feature-settings: 'liga';
  -webkit-font-smoothing: antialiased; vertical-align: middle; user-select: none; }
@keyframes pop { 0% { transform: scale(.4); opacity: 0; } 70% { transform: scale(1.15); opacity: 1; } 100% { transform: scale(1); } }
@keyframes spin { to { transform: rotate(360deg); } }
@keyframes fadeUp { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes pulse { 0%,100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 55%, transparent); } 50% { box-shadow: 0 0 0 6px transparent; } }
@keyframes dash { to { stroke-dashoffset: -16; } }
@keyframes draw { from { stroke-dashoffset: 24; } to { stroke-dashoffset: 0; } }
@keyframes shimmer { 0% { background-position: -400px 0; } 100% { background-position: 400px 0; } }
@keyframes flow { from { background-position: 0 0; } to { background-position: 24px 0; } }

.ui-enter { animation: fadeUp var(--t-panel) var(--ease) both; }
.ui-stagger > * { animation: fadeUp var(--t-panel) var(--ease) both; }
.ui-stagger > *:nth-child(2) { animation-delay: 50ms; } .ui-stagger > *:nth-child(3) { animation-delay: 100ms; }
.ui-stagger > *:nth-child(4) { animation-delay: 150ms; } .ui-stagger > *:nth-child(5) { animation-delay: 200ms; }
.ui-stagger > *:nth-child(6) { animation-delay: 250ms; } .ui-stagger > *:nth-child(n+7) { animation-delay: 300ms; }

.ui-mono { font-family: var(--font-mono) !important; font-size: .78rem; color: var(--text-2); }
.ui-muted { color: var(--muted) !important; }
.ui-eyebrow { font-size: .7rem; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); font-weight: 600; margin: 0 0 6px; }
.ui-h1 { font-family: var(--font-head); font-size: 1.55rem; font-weight: 700; letter-spacing: -.025em; color: var(--text); margin: 0; line-height: 1.2; }
.ui-h2 { font-family: var(--font-head); font-size: 1.05rem; font-weight: 700; letter-spacing: -.015em; color: var(--text); margin: 0; }
.ui-sub { color: var(--text-2); font-size: .9rem; margin: 6px 0 0; line-height: 1.55; max-width: 72ch; }
.ui-section { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; margin: 6px 0 10px; }
.ui-page-head { margin: 2px 0 14px; animation: fadeUp var(--t-panel) var(--ease) both; }

.ui-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--r-lg); padding: 14px 16px; box-shadow: var(--shadow);
  transition: border-color var(--t-card) var(--ease), transform var(--t-card) var(--ease), background var(--t-card) var(--ease); }
.ui-card.hover:hover { border-color: var(--border-strong); transform: translateY(-1px); background: var(--card-hover); }
.ui-card.tight { padding: 10px 12px; }

.ui-badge { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 8px; border-radius: 999px; font-size: .72rem; font-weight: 600;
  border: 1px solid transparent; white-space: nowrap; line-height: 1; transition: background var(--t-card) var(--ease), color var(--t-card) var(--ease); }
.ui-badge .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.ui-badge.neutral { background: var(--neutral-soft); color: var(--text-2); border-color: var(--border); }
.ui-badge.accent { background: var(--accent-soft); color: var(--accent-text); }
.ui-badge.success { background: var(--success-soft); color: var(--success-text); }
.ui-badge.warning { background: var(--warning-soft); color: var(--warning-text); }
.ui-badge.error { background: var(--error-soft); color: var(--error-text); }
.ui-badge.info { background: var(--info-soft); color: var(--info-text); }
.ui-badge.violet { background: var(--violet-soft); color: var(--violet-text); }
.ui-badge.mono { font-family: var(--font-mono); font-weight: 500; letter-spacing: 0; }

.ui-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin: 4px 0 14px; }
.ui-stat { background: var(--card); border: 1px solid var(--border); border-radius: var(--r-lg); padding: 12px 14px; position: relative; overflow: hidden; }
.ui-stat .lbl { font-size: .7rem; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ui-stat .val { font-family: var(--font-head); font-size: 1.55rem; font-weight: 700; color: var(--text); margin-top: 4px; letter-spacing: -.02em; }
.ui-stat .hint { font-size: .75rem; color: var(--text-2); margin-top: 2px; }
.ui-stat.tone-error .val { color: var(--error-text); } .ui-stat.tone-warning .val { color: var(--warning-text); }
.ui-stat.tone-success .val { color: var(--success-text); } .ui-stat.tone-accent .val { color: var(--accent-text); }
.ui-stat.tone-violet .val { color: var(--violet-text); }

.ui-empty { text-align: center; padding: 34px 20px; border: 1px dashed var(--border-strong); border-radius: var(--r-lg); background: var(--card); }
.ui-empty .ico { width: 40px; height: 40px; border-radius: 10px; display: inline-grid; place-items: center; background: var(--surface); border: 1px solid var(--border); color: var(--text-2); margin-bottom: 10px; }
.ui-empty h4 { margin: 0 0 4px; font-size: .98rem; } .ui-empty p { margin: 0 auto; color: var(--text-2); font-size: .86rem; max-width: 46ch; }

.ui-callout { display: flex; gap: 10px; align-items: flex-start; border: 1px solid var(--border); border-left-width: 3px; border-radius: var(--r-md); padding: 10px 12px; background: var(--card); font-size: .86rem; color: var(--text-2); }
.ui-callout b { color: var(--text); }
.ui-callout.warning { border-left-color: var(--warning); background: var(--warning-soft); }
.ui-callout.error { border-left-color: var(--error); background: var(--error-soft); }
.ui-callout.info { border-left-color: var(--info); background: var(--info-soft); }
.ui-callout.success { border-left-color: var(--success); background: var(--success-soft); }
.ui-callout .ico { flex: none; margin-top: 1px; }

.ui-kv { margin: 0; padding: 0; display: grid; grid-template-columns: minmax(90px, 140px) 1fr; gap: 6px 12px; font-size: .84rem; }
.ui-kv dt { color: var(--muted); } .ui-kv dd { margin: 0; color: var(--text); word-break: break-word; }

.ui-quote { border-left: 2px solid var(--border-strong); padding: 6px 10px; color: var(--text-2); font-size: .85rem; background: var(--surface); border-radius: 0 var(--r-sm) var(--r-sm) 0; white-space: pre-wrap; word-break: break-word; }
.ui-value { font-family: var(--font-mono); font-size: .8rem; color: var(--text); background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-sm); padding: 8px 10px; white-space: pre-wrap; word-break: break-word; line-height: 1.5; }
.ui-value.new { border-color: color-mix(in srgb, var(--violet) 45%, transparent); background: var(--violet-soft); }
.ui-value.ok { border-color: color-mix(in srgb, var(--success) 45%, transparent); background: var(--success-soft); }
.ui-value.del { text-decoration: line-through; text-decoration-color: var(--error); color: var(--text-2); }
.ui-compare { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 760px) { .ui-compare { grid-template-columns: 1fr; } }
.ui-lbl { font-size: .7rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); margin: 0 0 5px; display: flex; gap: 6px; align-items: center; }

.ui-legend { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: .76rem; color: var(--text-2); }
.ui-legend span { display: inline-flex; align-items: center; gap: 6px; }
.ui-legend i { width: 10px; height: 10px; border-radius: 3px; border: 2px solid; display: inline-block; }

.ui-table-wrap { border: 1px solid var(--border); border-radius: var(--r-lg); overflow: auto; max-height: 560px; background: var(--card); }
table.ui-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: .82rem; }
table.ui-table th { position: sticky; top: 0; z-index: 1; background: var(--surface); color: var(--text-2); font-weight: 600; font-size: .72rem; text-transform: uppercase; letter-spacing: .05em; text-align: left; padding: 9px 12px; border-bottom: 1px solid var(--border); white-space: nowrap; }
table.ui-table td { padding: 10px 12px; border-bottom: 1px solid var(--border); color: var(--text); vertical-align: top; line-height: 1.45; min-width: 120px; }
table.ui-table tr:last-child td { border-bottom: none; }
table.ui-table tr:hover td { background: var(--card-hover); }
table.ui-table td.mono { font-family: var(--font-mono); font-size: .76rem; color: var(--text-2); }

.ui-skel { height: 14px; border-radius: 6px; background: linear-gradient(90deg, var(--surface) 0, var(--card-hover) 50%, var(--surface) 100%); background-size: 800px 100%; animation: shimmer 1.4s linear infinite; }

/* ---------- Brand / sidebar blocks ---------- */
.ui-brand { display: flex; align-items: center; gap: 10px; padding: 2px 2px 10px; }
.ui-brand .mark { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; color: #fff;
  background: linear-gradient(135deg, var(--accent), var(--accent-2)); box-shadow: 0 4px 14px -4px color-mix(in srgb, var(--accent) 70%, transparent); }
.ui-brand .name { font-family: var(--font-head); font-weight: 800; font-size: .98rem; color: var(--text); letter-spacing: -.02em; line-height: 1.1; }
.ui-brand .tag { font-size: .7rem; color: var(--muted); }
.ui-navlabel { font-size: .66rem; font-weight: 600; text-transform: uppercase; letter-spacing: .09em; color: var(--muted); margin: 12px 4px 2px; }
.ui-session { border: 1px solid var(--border); background: var(--card); border-radius: var(--r-lg); padding: 10px 11px; margin: 4px 0 2px; }
.ui-session .t { color: var(--text); font-weight: 600; font-size: .84rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ui-session .s { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.ui-sidefoot { font-size: .72rem; color: var(--muted); line-height: 1.6; margin-top: 6px; }
.ui-sidefoot .row { display: flex; align-items: center; gap: 6px; }

/* ---------- Top bar ---------- */
.ui-crumbs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: .84rem; color: var(--muted); min-height: 36px; }
.ui-crumbs .sep { color: var(--border-strong); }
.ui-crumbs .cur { color: var(--text); font-weight: 600; }
.ui-crumbs .sess { color: var(--text-2); max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ui-chips { display: flex; gap: 6px; justify-content: flex-end; flex-wrap: wrap; align-items: center; min-height: 36px; }
[class*="st-key-topbar"] { border-bottom: 1px solid var(--border); padding-bottom: 8px; margin-bottom: 14px; }
@media (max-width: 640px) {
  [class*="st-key-topbar"] { padding-top: 2.6rem; }
  [class*="st-key-topbar"] [data-testid="stHorizontalBlock"] { flex-direction: row !important; flex-wrap: wrap !important; gap: 6px !important; }
  [class*="st-key-topbar"] [data-testid="stColumn"] { width: auto !important; flex: 1 1 auto !important; min-width: 0 !important; }
  [class*="st-key-topbar"] [data-testid="stColumn"] [data-testid="stColumn"] { flex: 0 0 auto !important; }
  [class*="st-key-topbar"] .ui-chips { justify-content: flex-start; }
  .ui-hero { padding: 18px 16px; }
}

/* ---------- Pipeline ---------- */
.pl { display: grid; grid-template-columns: 1.05fr 18px 1fr 18px 1fr 18px 1fr 18px 1fr; align-items: stretch; gap: 0; }
.pl-par { display: grid; grid-template-rows: 1fr 1fr; gap: 8px; }
.pl-node { position: relative; background: var(--card); border: 1px solid var(--border); border-radius: var(--r-lg); padding: 10px 11px; min-width: 0;
  transition: border-color var(--t-card) var(--ease), background var(--t-card) var(--ease); animation: fadeUp var(--t-panel) var(--ease) both; }
.pl-node .top { display: flex; align-items: center; gap: 8px; }
.pl-node .num { font-family: var(--font-mono); font-size: .68rem; color: var(--muted); }
.pl-node .ttl { font-weight: 600; font-size: .82rem; color: var(--text); line-height: 1.25; }
.pl-node .sub { font-size: .7rem; color: var(--muted); margin-top: 2px; }
.pl-node .det { font-size: .74rem; color: var(--text-2); margin-top: 6px; line-height: 1.35; }
.pl-node .st { margin-left: auto; flex: none; }
.pl-ico { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; flex: none; border: 1.5px solid var(--border-strong); color: var(--muted); background: var(--surface); }
.pl-node.completed { border-color: color-mix(in srgb, var(--success) 40%, var(--border)); }
.pl-node.completed .pl-ico { background: var(--success); border-color: var(--success); color: #fff; }
.pl-node.completed .pl-ico .msr { animation: pop 420ms var(--ease) both; }
.pl-node.running .pl-ico .msr { animation: spin 1.1s linear infinite; }
.pl-node.running { border-color: var(--accent); background: linear-gradient(180deg, var(--accent-soft), transparent 70%), var(--card); }
.pl-node.running .pl-ico { border-color: var(--accent); background: var(--accent); color: #fff; animation: pulse 1.6s ease-in-out infinite; }
.pl-node.awaiting { border-color: var(--warning); background: linear-gradient(180deg, var(--warning-soft), transparent 70%), var(--card); }
.pl-node.awaiting .pl-ico { border-color: var(--warning); background: var(--warning); color: #111; }
.pl-node.failed { border-color: var(--error); background: linear-gradient(180deg, var(--error-soft), transparent 70%), var(--card); }
.pl-node.failed .pl-ico { border-color: var(--error); background: var(--error); color: #fff; }
.pl-node.skipped { opacity: .7; border-style: dashed; }
.pl-link { position: relative; align-self: center; height: 2px; background: var(--border-strong); margin: 0 2px; }
.pl-link.done { background: color-mix(in srgb, var(--success) 60%, var(--border)); }
.pl-link.live { background-image: linear-gradient(90deg, var(--accent) 50%, transparent 0); background-size: 8px 2px; background-color: transparent; animation: flow .6s linear infinite; }
@media (max-width: 1100px) {
  .pl { grid-template-columns: 1fr; gap: 6px; }
  .pl-link { width: 2px; height: 10px; justify-self: center; margin: 0; }
  .pl-par { grid-template-rows: none; grid-template-columns: 1fr 1fr; }
}
@media (max-width: 520px) { .pl-par { grid-template-columns: 1fr; } }

/* ---------- Timeline ---------- */
.tl { list-style: none; margin: 0 !important; padding: 0 !important; position: relative; }
.tl li { margin: 0 !important; }
.tl li { position: relative; padding: 0 0 12px 22px; font-size: .82rem; animation: fadeUp var(--t-card) var(--ease) both; }
.tl li::before { content: ""; position: absolute; left: 5px; top: 14px; bottom: -2px; width: 1px; background: var(--border); }
.tl li:last-child::before { display: none; }
.tl .d { position: absolute; left: 0; top: 4px; width: 11px; height: 11px; border-radius: 50%; border: 2px solid var(--bg); background: var(--neutral); }
.tl .d.completed { background: var(--success); } .tl .d.failed { background: var(--error); } .tl .d.interrupted { background: var(--warning); }
.tl .d.started, .tl .d.resumed { background: var(--accent); }
.tl .h { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; } .tl .n { color: var(--text); font-weight: 500; }
.tl .ts { font-family: var(--font-mono); font-size: .7rem; color: var(--muted); }
.tl .m { color: var(--text-2); margin-top: 2px; word-break: break-word; }

/* ---------- Hero ---------- */
.ui-hero { position: relative; border: 1px solid var(--border); border-radius: 14px; padding: 26px 26px 22px; background:
  radial-gradient(600px 180px at 0% 0%, var(--accent-soft), transparent 70%), var(--card); overflow: hidden; animation: fadeUp var(--t-panel) var(--ease) both; }
.ui-hero h1 { font-size: clamp(1.5rem, 2.6vw, 2.1rem) !important; line-height: 1.12; margin: 0 0 8px; font-weight: 800; }
.ui-hero p { color: var(--text-2); font-size: .95rem; max-width: 64ch; margin: 0; line-height: 1.6; }
.ui-hero .meta { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
[class*="st-key-cta_start"] button { box-shadow: var(--glow) !important; }

/* ---------- Review rows ---------- */
.rv-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.rv-title { font-weight: 600; color: var(--text); font-size: .92rem; }
.rv-arrow { color: var(--muted); }
[class*="st-key-rv_row_"] { border: 1px solid var(--border); border-radius: var(--r-lg); background: var(--card); padding: 12px 14px; transition: border-color var(--t-card) var(--ease), background var(--t-card) var(--ease); animation: fadeUp var(--t-card) var(--ease) both; }
[class*="st-key-rv_row_"]:hover { border-color: var(--border-strong); }
[class*="st-key-rv_row_"][class*="__accept"] { border-color: color-mix(in srgb, var(--success) 45%, var(--border)); background: linear-gradient(90deg, var(--success-soft), transparent 40%), var(--card); }
[class*="st-key-rv_row_"][class*="__edit"] { border-color: color-mix(in srgb, var(--violet) 45%, var(--border)); background: linear-gradient(90deg, var(--violet-soft), transparent 40%), var(--card); }
[class*="st-key-rv_row_"][class*="__reject"] { border-color: color-mix(in srgb, var(--warning) 45%, var(--border)); background: linear-gradient(90deg, var(--warning-soft), transparent 40%), var(--card); }
[class*="st-key-qa_card_"] { border: 1px solid var(--border); border-radius: var(--r-lg); background: var(--card); padding: 14px 16px; transition: border-color var(--t-card) var(--ease); animation: fadeUp var(--t-card) var(--ease) both; }
[class*="st-key-qa_card_"][class*="__done"] { border-color: color-mix(in srgb, var(--success) 40%, var(--border)); }
[class*="st-key-qa_card_"][class*="__conflict"]:not([class*="__done"]) { border-left: 3px solid var(--error); }
[class*="st-key-panel_"] { border: 1px solid var(--border); border-radius: var(--r-lg); background: var(--card); padding: 14px 16px; }
[class*="st-key-sticky_"] { position: sticky; top: 8px; z-index: 5; }

.ui-progress { height: 6px; border-radius: 999px; background: var(--surface); border: 1px solid var(--border); overflow: hidden; }
.ui-progress > i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent-2)); border-radius: 999px; transition: width var(--t-panel) var(--ease); }

.ui-dl { display: flex; gap: 12px; align-items: flex-start; }
.ui-dl .fi { width: 40px; height: 48px; border-radius: 6px; display: grid; place-items: center; font-family: var(--font-mono); font-size: .66rem; font-weight: 600; color: #fff; flex: none; }

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: 1ms !important; animation-iteration-count: 1 !important; transition-duration: 1ms !important; scroll-behavior: auto !important; }
}
"""


def build_css(theme: ThemeName) -> str:
    return _BASE_CSS.replace("__FONT__", FONT_IMPORT).replace("__VARS__", _vars(theme))


def inject_theme(theme: ThemeName) -> None:
    """Inject the global stylesheet (style-only st.html takes no layout space)."""
    st.html(f"<style>{build_css(theme)}</style>")


def status_color(theme: ThemeName, key: str) -> str:
    return TOKENS[theme].get(key, TOKENS[theme]["neutral"])
