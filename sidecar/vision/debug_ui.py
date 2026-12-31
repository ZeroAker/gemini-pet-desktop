"""Assembler for the /debug 5-tab workbench HTML served at http://127.0.0.1:8766/debug.

Public API: ASSETS_DIR, JS_PARTS, load_debug_html(), DEBUG_HTML.
Invariant: Uses str.replace(..., 1) (never .format()) to inject styles.css and ordered js/*.js parts.
"""
from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "debug_ui_assets"
CSS_PLACEHOLDER = "/*__DEBUG_CSS__*/"
JS_PLACEHOLDER = "/*__DEBUG_JS__*/"
JS_PARTS: tuple[str, ...] = (
    "01_core_state.js",
    "02_logs_quickbar.js",
    "03_logs_render.js",
    "04_stream_watcher.js",
    "05_wow_calibration.js",
    "06_samples_modal.js",
    "07_samples_flywheel.js",
    "08_wow_bridge.js",
    "09_atlas_canvas.js",
    "10_atlas_data.js",
    "11_modals_delegation_init.js",
)


def load_debug_html() -> str:
    """Assemble the /debug workbench HTML from static asset files."""
    template = (ASSETS_DIR / "template.html").read_text(encoding="utf-8")
    styles = (ASSETS_DIR / "styles.css").read_text(encoding="utf-8")
    script = "\n".join((ASSETS_DIR / "js" / name).read_text(encoding="utf-8") for name in JS_PARTS)
    return template.replace(CSS_PLACEHOLDER, styles, 1).replace(JS_PLACEHOLDER, script, 1)


DEBUG_HTML = load_debug_html()
