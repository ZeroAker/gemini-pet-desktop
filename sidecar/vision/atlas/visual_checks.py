"""Normalized ROI cropping, Boss OCR parsing, and fast visual cues (pink ring, Boss HP bar).

Public API: crop_normalized_box, parse_boss_names_from_ocr, has_meaningful_boss_text,
            _PINK_RING_GRID_SIZE, _build_pink_ring_arc_masks, _PINK_RING_ARC_MASKS,
            score_active_squad_pink_ring, has_boss_hp_bar_visual.
Invariant: Pure OpenCV/NumPy image checks; zero disk or network I/O.
"""
from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np

def crop_normalized_box(bgr: np.ndarray, box: list[int]) -> np.ndarray | None:
    if bgr is None or bgr.size == 0 or len(box) != 4:
        return None
    h, w = bgr.shape[:2]
    if w < 4 or h < 4:
        return None
    x1 = max(0, min(w - 2, int(round(box[0] * w / 1000.0))))
    y1 = max(0, min(h - 2, int(round(box[1] * h / 1000.0))))
    x2 = max(x1 + 2, min(w, int(round(box[2] * w / 1000.0))))
    y2 = max(y1 + 2, min(h, int(round(box[3] * h / 1000.0))))
    crop = bgr[y1:y2, x1:x2]
    return crop if crop.size > 0 else None


def parse_boss_names_from_ocr(ocr_text: str) -> list[str]:
    """Parse 1..4 Boss names from a single or multi-boss HUD OCR string (e.g. 'Lv.80 斑蝶  Lv.80 囿巢鳥')."""
    raw = str(ocr_text or "").strip()
    if not raw:
        return []
    # Strip HP counters like '12345/50000', percentages like '78%', and standalone numeric blocks
    cleaned = re.sub(r"\b\d+(?:[.,]\d+)?\s*/\s*\d+(?:[.,]\d+)?\b", "\n", raw)
    cleaned = re.sub(r"\b\d+(?:[.,]\d+)?%", "\n", cleaned)
    # Split on level markers ('Lv.80', 'Lv 80', '等級80'), newlines, pipes, bullets, or wide gaps
    cleaned = re.sub(r"(?:lv\.?|level|等級)\s*\d+", "\n", cleaned, flags=re.IGNORECASE)
    parts = re.split(r"[\r\n|｜/／•·]+|\s{2,}", cleaned)

    names: list[str] = []
    seen_low: set[str] = set()
    for part in parts:
        seg = re.sub(r"^[\s\-_:：,，.。()（）\[\]【】!！?？~～0-9]+", "", part)
        seg = re.sub(r"[\s\-_:：,，.。()（）\[\]【】!！?？~～0-9]+$", "", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        if not seg:
            continue
        # Require at least 2 CJK/Latin letters (filters out lone digits/noise like '80' or 'Lv')
        letters_only = re.sub(r"[^a-zA-Z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+", "", seg)
        if len(letters_only) < 2 or letters_only.lower() in ("lv", "hp", "mp", "boss"):
            continue
        key = seg.lower()
        if key not in seen_low:
            seen_low.add(key)
            names.append(seg[:40])
        if len(names) >= 4:
            break
    return names


def has_meaningful_boss_text(ocr_text: str) -> bool:
    """Require at least 1 valid Boss name token in BOSS ROI OCR to avoid scanning empty sky/scenery."""
    return len(parse_boss_names_from_ocr(ocr_text)) >= 1


_PINK_RING_GRID_SIZE = 64


def _build_pink_ring_arc_masks() -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray], ...]:
    """Precompute lower-arc annular masks across slight portrait-center offsets for 64x64 crops."""
    size = _PINK_RING_GRID_SIZE
    yy, xx = np.mgrid[0:size, 0:size]
    xn = xx / float(size - 1)
    yn = yy / float(size - 1)
    masks: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    for cx in (0.44, 0.47, 0.50):
        for cy in (0.51, 0.54):
            dx = xn - cx
            dy = yn - cy
            dist = np.sqrt(dx * dx + dy * dy)
            ang = np.arctan2(dy, dx)  # pi/2 is straight down (6 o'clock)
            band = (
                (dist >= 0.25)
                & (dist <= 0.39)
                & (yn >= cy + 0.05)
                & (xn <= cx + 0.34)
                & (ang >= 0.20)
                & (ang <= np.pi - 0.15)
            )
            sec_l = band & (ang >= 2.05)
            sec_c = band & (ang >= 1.05) & (ang < 2.05)
            sec_r = band & (ang < 1.05)
            inner = (dist <= 0.20) & (yn <= cy + 0.12)
            masks.append((band, sec_l, sec_c, sec_r, inner))
    return tuple(masks)


_PINK_RING_ARC_MASKS = _build_pink_ring_arc_masks()


def score_active_squad_pink_ring(crop_bgr: np.ndarray) -> float:
    """Score the deep pink/magenta bottom circular gradient ring wrapping active NTE squad portraits."""
    if crop_bgr is None or crop_bgr.size == 0 or crop_bgr.shape[0] < 8 or crop_bgr.shape[1] < 8:
        return 0.0
    resized = cv2.resize(crop_bgr, (_PINK_RING_GRID_SIZE, _PINK_RING_GRID_SIZE), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    b, g, r = cv2.split(resized.astype(np.int16))
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    pink = (
        (H >= 144)
        & (H <= 179)
        & (S >= 90)
        & (V >= 80)
        & ((r - g) >= 40)
        & (b >= (g + 8))
    )
    if not np.any(pink):
        return 0.0

    best_score = 0.0
    for band, sec_l, sec_c, sec_r, inner in _PINK_RING_ARC_MASKS:
        if not np.any(band):
            continue
        d_l = float(np.mean(pink[sec_l])) if np.any(sec_l) else 0.0
        d_c = float(np.mean(pink[sec_c])) if np.any(sec_c) else 0.0
        d_r = float(np.mean(pink[sec_r])) if np.any(sec_r) else 0.0

        # Active crescent always spans the bottom-center rim under chin/collar; pink hair mainly hits side flanks
        center_gate = min(1.0, d_c / 0.22)
        sectors_hit = int(d_l >= 0.14) + int(d_c >= 0.16) + int(d_r >= 0.14)
        continuity = 0.35 + 0.20 * sectors_hit + (0.05 if sectors_hit == 3 else 0.0)
        arc_weighted = 0.25 * d_l + 0.50 * d_c + 0.25 * d_r

        inner_pink = float(np.mean(pink[inner])) if np.any(inner) else 0.0
        # Keep penalty mild so crimson/red-haired characters (e.g. 殘虹) are not suppressed when active
        eff = max(0.0, arc_weighted * center_gate * continuity - 0.18 * max(0.0, inner_pink - 0.32))
        if eff > best_score:
            best_score = eff
    return round(best_score, 4)


def has_boss_hp_bar_visual(bgr: np.ndarray) -> bool:
    """Horizontal-bar heuristic tuned for single & multi-boss (1..4) HUD bars, including low-HP (~10%) states."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    if w < 40 or h < 12:
        return False
    resized = cv2.resize(bgr, (200, 48), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gy = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    # Crisp horizontal HUD bar(s) produce rows with continuous horizontal edges spanning >= 28% width
    strong_rows = np.mean(gy >= 30.0, axis=1)
    if float(np.max(strong_rows)) < 0.28:
        return False
    # Check saturated HP fill (red/orange/purple/gold) OR dark empty HP bar track (low-HP boss!)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    bar_band = (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 75)
    dark_track = hsv[:, :, 2] <= 75
    max_row_sat = float(np.max(np.mean(bar_band, axis=1)))
    max_row_dark = float(np.max(np.mean(dark_track, axis=1)))
    return max_row_sat >= 0.08 and (max_row_sat >= 0.15 or max_row_dark >= 0.25)
