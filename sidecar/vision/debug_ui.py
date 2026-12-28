from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "debug_ui_assets"
CSS_PLACEHOLDER = "/*__DEBUG_CSS__*/"
JS_PLACEHOLDER = "/*__DEBUG_JS__*/"


def load_debug_html() -> str:
    """Assemble the /debug workbench HTML from static asset files."""
    template = (ASSETS_DIR / "template.html").read_text(encoding="utf-8")
    styles = (ASSETS_DIR / "styles.css").read_text(encoding="utf-8")
    script = (ASSETS_DIR / "app.js").read_text(encoding="utf-8")
    return (
        template
        .replace(CSS_PLACEHOLDER, styles, 1)
        .replace(JS_PLACEHOLDER, script, 1)
    )


DEBUG_HTML = load_debug_html()
