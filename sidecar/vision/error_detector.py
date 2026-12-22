from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

import numpy as np

from vision.privacy import redact_sensitive_text

logger = logging.getLogger("vision.error_detector")

_SCENE_OCR_ROIS: dict[str, dict[str, list[int]]] = {
    "terminal": {
        "MAIN": [0, 80, 1000, 980],
    },
    "coding_ide": {
        "BOTTOM_PANEL": [120, 620, 980, 970],
        "CENTER_ALERT": [180, 180, 850, 560],
    },
    "reading_docs": {
        "HEADER": [40, 60, 920, 320],
    },
    "shopping_compare": {
        "PRODUCT_HEAD": [40, 80, 960, 420],
    },
}

_EXTRA_SECRET_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{10,}")

_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("traceback", re.compile(r"traceback\s*\(most recent call last\)", re.IGNORECASE)),
    (
        "exception_class",
        re.compile(
            r"\b(?:SyntaxError|TypeError|ReferenceError|RangeError|KeyError|ValueError|"
            r"AttributeError|ImportError|ModuleNotFoundError|NameError|IndexError|"
            r"RuntimeError|ZeroDivisionError|FileNotFoundError|PermissionError|"
            r"TimeoutError|NullReferenceException|UnhandledPromiseRejection)\b\s*[:\r\n]",
        ),
    ),
    (
        "sys_err_code",
        re.compile(r"\b(?:EPERM|ENOENT|EACCES|EADDRINUSE|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|ERR_[A-Z0-9_]{3,})\b"),
    ),
    ("ts_error", re.compile(r"\berror\s+TS\d{4}\b", re.IGNORECASE)),
    ("exit_code", re.compile(r"\b(?:exit\s+code|exited\s+with\s+code)\s+[1-9]\d*\b", re.IGNORECASE)),
    (
        "build_or_test_fail",
        re.compile(
            r"\b(?:BUILD\s+FAILED|Tests?\s+failed|Command\s+failed|Cannot\s+find\s+module|"
            r"FATAL\s+ERROR|Uncaught\s+(?:Error|Exception))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "http_error",
        re.compile(
            r"(?:\bHTTP(?:/[0-9.]+)?\s+[45]\d\d\b|\bstatus(?:\s*code)?[\"']?\s*[:=]\s*[45]\d\d\b|->\s*[45]\d\d\])",
            re.IGNORECASE,
        ),
    ),
)

_NORM_DATE_RE = re.compile(r"\b\d{4}[-/]\d{2}[-/]\d{2}(?:[tT ]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?\b")
_NORM_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:\.\d+)?\b")
_NORM_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_NORM_HEX_RE = re.compile(r"\b0x[0-9a-f]+\b", re.IGNORECASE)
_NORM_WIN_PATH_RE = re.compile(r"[a-zA-Z]:\\[^\s:\"']+\\")
_NORM_UNIX_PATH_RE = re.compile(r"/(?:Users|home|var|tmp|opt)/[^\s:\"']+/")
_NORM_LINE_COL_RE = re.compile(r"(?::\d+(?::\d+)?|\bline\s+\d+\b|\bpid\s*[:=]?\s*\d+\b)", re.IGNORECASE)
_NORM_LONG_NUM_RE = re.compile(r"\b\d{4,}\b")


def get_scene_ocr_rois(scene_type: str) -> dict[str, list[int]]:
    """Return normalized 0-1000 OCR ROIs for supported non-game scenes."""
    rois = _SCENE_OCR_ROIS.get((scene_type or "").strip().lower())
    return {k: list(v) for k, v in rois.items()} if rois else {}


def extract_scene_ocr(
    ocr_worker: Any,
    raw_bgr: np.ndarray | None,
    scene_type: str,
    *,
    max_chars: int = 600,
) -> tuple[str, float]:
    """Run zero-VRAM WinRT OCR on targeted non-game ROIs and strictly redact sensitive tokens."""
    if ocr_worker is None or raw_bgr is None:
        return "", 0.0
    rois = get_scene_ocr_rois(scene_type)
    if not rois:
        return "", 0.0
    try:
        texts, elapsed_ms = ocr_worker.read_rois(raw_bgr, rois)
    except Exception as exc:
        logger.debug("Scene OCR failed for %s: %s", scene_type, exc)
        return "", 0.0

    if not isinstance(texts, dict) or not texts:
        return "", float(elapsed_ms or 0.0)

    parts: list[str] = []
    for slot in rois:
        val = str(texts.get(slot) or "").strip()
        if not val:
            continue
        collapsed = re.sub(r"\s+", " ", val).strip()
        if collapsed:
            parts.append(collapsed)

    if not parts:
        return "", float(elapsed_ms or 0.0)

    combined = " | ".join(parts)
    redacted = _EXTRA_SECRET_RE.sub("[REDACTED_TOKEN]", redact_sensitive_text(combined))
    redacted = re.sub(r"\s+", " ", redacted).strip()
    return redacted[: max(80, int(max_chars))], float(elapsed_ms or 0.0)


def normalize_error_signature(text: str) -> str:
    """Normalize an error snippet into a stable 12-char SHA-1 signature independent of timestamps/line numbers."""
    s = (text or "").strip().lower()
    if not s:
        return ""
    s = _NORM_DATE_RE.sub(" ", s)
    s = _NORM_TIME_RE.sub(" ", s)
    s = _NORM_UUID_RE.sub(" ", s)
    s = _NORM_HEX_RE.sub(" ", s)
    s = _NORM_WIN_PATH_RE.sub("", s)
    s = _NORM_UNIX_PATH_RE.sub("", s)
    s = _NORM_LINE_COL_RE.sub(" ", s)
    s = _NORM_LONG_NUM_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()[:160]
    if not s:
        return ""
    return hashlib.sha1(s.encode("utf-8", errors="ignore")).hexdigest()[:12]


def detect_error_signal(ocr_text: str) -> dict[str, Any] | None:
    """Detect high-confidence terminal/IDE error signals from redacted OCR text."""
    text = (ocr_text or "").strip()
    if len(text) < 5:
        return None

    for kind, pattern in _ERROR_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        start = max(0, m.start() - 32)
        end = min(len(text), m.end() + 128)
        snippet = re.sub(r"\s+", " ", text[start:end]).strip()[:180]
        sig = normalize_error_signature(snippet)
        if not sig:
            continue
        return {
            "event_type": "error_crash",
            "kind": kind,
            "matched_token": m.group(0).strip()[:48],
            "snippet": snippet,
            "signature": sig,
        }
    return None
