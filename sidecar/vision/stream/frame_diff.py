"""Low-resolution scout JPEG builders and ROI frame-diff helpers for stream watching.

Public API: build_single_lowres_jpeg, build_3frame_strip_jpeg, extract_roi_grays,
            compute_roi_max_diff_from_grays, compute_roi_max_diff.
Invariant: Pure OpenCV/NumPy image ops; zero disk, capture, or VLM I/O.
"""
from __future__ import annotations

import base64
from typing import Any

import cv2
import numpy as np

def build_single_lowres_jpeg(
    raw_bgr: np.ndarray,
    *,
    max_w: int = 480,
    max_h: int = 270,
    jpeg_quality: int = 70,
) -> tuple[str, bytes, int, int]:
    h, w = raw_bgr.shape[:2]
    scale = min(1.0, max_w / max(1, w), max_h / max(1, h))
    nw = max(160, int(round(w * scale)))
    nh = max(90, int(round(h * scale)))
    small = cv2.resize(raw_bgr, (nw, nh), interpolation=cv2.INTER_AREA) if scale < 0.999 else raw_bgr
    ok, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        raise RuntimeError("Failed to encode single low-res scout JPEG")
    raw_bytes = buf.tobytes()
    return base64.b64encode(raw_bytes).decode("ascii"), raw_bytes, nw, nh


def build_3frame_strip_jpeg(
    buffered_frames: list[tuple[float, np.ndarray]],
    *,
    cell_w: int = 320,
    cell_h: int = 180,
    jpeg_quality: int = 72,
) -> tuple[str, bytes, int, int]:
    """Stitch up to 3 recent frames left-to-right ([T-6s] | [T-3s] | [NOW]) into one temporal strip."""
    frames = buffered_frames[-3:]
    if not frames:
        raise ValueError("No frames available to build 3-frame strip")

    now_ts = frames[-1][0]
    gap = 6
    header_h = 24
    count = len(frames)
    total_w = count * cell_w + gap * (count + 1)
    total_h = header_h + cell_h + gap * 2
    canvas = np.full((total_h, total_w, 3), (14, 16, 24), dtype=np.uint8)

    for idx, (ts, bgr) in enumerate(frames):
        cx = gap + idx * (cell_w + gap)
        cy = gap
        is_latest = idx == count - 1
        bar_color = (90, 225, 130) if is_latest else (120, 145, 195)
        age = max(0, int(round(now_ts - ts)))
        label = "[NOW]" if is_latest else f"[T-{age}s]"

        cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + header_h), bar_color, -1)
        cv2.putText(
            canvas,
            label,
            (cx + 8, cy + header_h - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (12, 14, 20),
            2,
            cv2.LINE_AA,
        )

        fh, fw = bgr.shape[:2]
        if fw != cell_w or fh != cell_h:
            resized = cv2.resize(bgr, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
        else:
            resized = bgr
        canvas[cy + header_h : cy + header_h + cell_h, cx : cx + cell_w] = resized
        cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + header_h + cell_h), bar_color, 1)

    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        raise RuntimeError("Failed to encode 3-frame strip JPEG")
    raw_bytes = buf.tobytes()
    return base64.b64encode(raw_bytes).decode("ascii"), raw_bytes, total_w, total_h


def extract_roi_grays(
    curr_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> dict[str, np.ndarray]:
    """Extract tiny 64x32 grayscale patches for WoW ROIs (avoids keeping a 33MB 4K frame in RAM)."""
    if curr_bgr is None or not rois:
        return {}
    h, w = curr_bgr.shape[:2]
    patches: dict[str, np.ndarray] = {}
    for slot in ("PLAYER", "TARGET", "ALERT", "ZONE", "DPS"):
        box = rois.get(slot)
        if not box or len(box) != 4:
            continue
        x1 = max(0, min(w - 2, int(round(box[0] * w / 1000.0))))
        y1 = max(0, min(h - 2, int(round(box[1] * h / 1000.0))))
        x2 = max(x1 + 2, min(w, int(round(box[2] * w / 1000.0))))
        y2 = max(y1 + 2, min(h, int(round(box[3] * h / 1000.0))))
        c = cv2.resize(curr_bgr[y1:y2, x1:x2], (64, 32), interpolation=cv2.INTER_AREA)
        patches[slot] = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
    return patches


def compute_roi_max_diff_from_grays(
    prev_grays: dict[str, np.ndarray],
    curr_grays: dict[str, np.ndarray],
) -> float:
    if not prev_grays or not curr_grays:
        return 0.0
    max_diff = 0.0
    for slot, g2 in curr_grays.items():
        g1 = prev_grays.get(slot)
        if g1 is None or g1.shape != g2.shape:
            continue
        d = float(np.mean(cv2.absdiff(g1, g2)))
        if d > max_diff:
            max_diff = d
    return max_diff


def compute_roi_max_diff(
    prev_bgr: np.ndarray | None,
    curr_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> float:
    if prev_bgr is None or not rois:
        return 0.0
    if prev_bgr.shape[:2] != curr_bgr.shape[:2]:
        return 99.0
    return compute_roi_max_diff_from_grays(
        extract_roi_grays(prev_bgr, rois),
        extract_roi_grays(curr_bgr, rois),
    )
