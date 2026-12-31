"""Pixel sampling, native status-bar reading, and GeminiPetBridge header finder.

Public API: _sample_cell_rgb, _read_native_status_bar_pct, _read_binary_bytes_row, _find_bridge_header.
Invariant: Pure NumPy pixel extraction; 1:1 synced with GeminiPetBridge.lua cell layout.
"""
from __future__ import annotations

from typing import Any

import numpy as np

def _sample_cell_rgb(
    raw_bgr: np.ndarray,
    ox: float,
    oy: float,
    col: int,
    row: int,
    cell_w: float,
    cell_h: float,
) -> tuple[int, int, int] | None:
    """Sample exact (R, G, B) from the center pixel(s) of a 4x4 physical-pixel bridge cell."""
    h, w = raw_bgr.shape[:2]
    cx = int(round(ox + (col + 0.5) * cell_w))
    cy = int(round(oy + (row + 0.5) * cell_h))
    if cx < 0 or cy < 0 or cx >= w or cy >= h:
        return None
    # Sample center 2x2 when cell >= 3px to reject single-pixel subpixel edge artifacts
    if cell_w >= 3.0 and cell_h >= 3.0 and cx + 1 < w and cy + 1 < h and cx - 1 >= 0 and cy - 1 >= 0:
        x0 = max(0, int(round(ox + (col + 0.25) * cell_w)))
        x1 = min(w, max(x0 + 1, int(round(ox + (col + 0.75) * cell_w))))
        y0 = max(0, int(round(oy + (row + 0.25) * cell_h)))
        y1 = min(h, max(y0 + 1, int(round(oy + (row + 0.75) * cell_h))))
        patch = raw_bgr[y0:y1, x0:x1]
        if patch.size > 0:
            med = np.median(patch.reshape(-1, 3), axis=0)
            return int(round(med[2])), int(round(med[1])), int(round(med[0]))
    b, g, r = raw_bgr[cy, cx]
    return int(r), int(g), int(b)


def _read_native_status_bar_pct(
    raw_bgr: np.ndarray,
    ox: float,
    oy: float,
    bar_index: int,
    cell_w: float,
    cell_h: float,
    bar_start_rows: int = 5,
) -> int:
    """Decode exact 0..100% from a Retail 12.0 / Forever 16001 Secret-Value compliant pure-black-backdrop StatusBar."""
    h, w = raw_bgr.shape[:2]
    px_scale_x = cell_w / 4.0
    px_scale_y = cell_h / 4.0
    bar_w = max(20, int(round(100.0 * px_scale_x)))
    bar_y_center = int(round(oy + (bar_start_rows * 4.0 + bar_index * 2.0 + 1.0) * px_scale_y))
    x0 = max(0, int(round(ox)))
    x1 = min(w, x0 + bar_w)
    if bar_y_center < 0 or bar_y_center >= h or x1 <= x0 + 4:
        return -1
    y0 = max(0, bar_y_center)
    y1 = min(h, bar_y_center + 1)
    line = raw_bgr[y0:y1, x0:x1]
    if line.size == 0:
        return -1
    # Pure black (0,0,0) backdrop vs bright saturated StatusBar fill (G=255 / B=255 / R=255 / Y=255)
    bright = np.max(line[0], axis=1) >= 85
    filled_xs = np.where(bright)[0]
    if filled_xs.size == 0:
        return 0
    pct = int(round(100.0 * (int(filled_xs[-1]) + 1) / float(x1 - x0)))
    return max(0, min(100, pct))


def _read_binary_bytes_row(
    raw_bgr: np.ndarray,
    ox: float,
    oy: float,
    start_col: int,
    start_row: int,
    row_stride_cols: int,
    byte_count: int,
    cell_w: float,
    cell_h: float,
    threshold: int = 127,
) -> list[int] | None:
    """Read pure 0/255 binary RGB cells (3 bits per cell, LSB first) across one or more rows."""
    total_bits = byte_count * 8
    num_cells = (total_bits + 2) // 3
    bits: list[int] = []
    for ci in range(num_cells):
        col = start_col + (ci % row_stride_cols) if row_stride_cols > 0 else (start_col + ci)
        row = start_row + (ci // row_stride_cols) if row_stride_cols > 0 else start_row
        rgb = _sample_cell_rgb(raw_bgr, ox, oy, col, row, cell_w, cell_h)
        if rgb is None:
            return None
        bits.append(1 if rgb[0] > threshold else 0)
        bits.append(1 if rgb[1] > threshold else 0)
        bits.append(1 if rgb[2] > threshold else 0)
    out: list[int] = []
    for b_idx in range(byte_count):
        base = b_idx * 8
        val = 0
        for bp in range(8):
            if bits[base + bp]:
                val |= (1 << bp)
        out.append(val)
    return out


def _find_bridge_header(raw_bgr: np.ndarray) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Locate the Magenta (Magic A) + Cyan (Magic B) header in the top-left corner.

    Returns (geometry_dict_or_None, diag_dict).
    """
    h, w = raw_bgr.shape[:2]
    diag: dict[str, Any] = {"frame_shape": [int(h), int(w)]}
    scan_h = min(h, 160)
    scan_w = min(w, 160)
    roi = raw_bgr[:scan_h, :scan_w].astype(np.int16)
    b_ch = roi[:, :, 0]
    g_ch = roi[:, :, 1]
    r_ch = roi[:, :, 2]

    # Sample a few top-left pixels for diagnostics even if Magic header isn't found
    diag["top_left_px_rgb"] = [
        [
            int(raw_bgr[min(h - 1, y), min(w - 1, x), 2]),
            int(raw_bgr[min(h - 1, y), min(w - 1, x), 1]),
            int(raw_bgr[min(h - 1, y), min(w - 1, x), 0]),
        ]
        for (x, y) in [(1, 1), (2, 2), (6, 2), (10, 2), (14, 2)]
    ]

    # Chroma-tolerant Magic A (Magenta) + Magic B (Cyan) — survives Night Light / mild gamma / HDR
    mag_mask = (r_ch >= 170) & (b_ch >= 140) & (g_ch <= 80) & ((r_ch - g_ch) >= 110) & ((b_ch - g_ch) >= 90)
    cyan_mask_2d = (g_ch >= 160) & (b_ch >= 140) & (r_ch <= 80) & ((g_ch - r_ch) >= 100) & ((b_ch - r_ch) >= 90)

    mag_ys, mag_xs = np.where(mag_mask)
    diag["mag_pixel_count"] = int(mag_ys.size)
    if mag_ys.size < 4:
        diag["stage_failed"] = "no_magenta"
        return None, diag

    best_geom: dict[str, Any] | None = None
    checked_starts: set[tuple[int, int]] = set()
    unique_ys = np.unique(mag_ys)
    for y_i in unique_ys:
        row_mag = mag_mask[y_i]
        xs = np.where(row_mag)[0]
        if xs.size < 2:
            continue
        splits = np.where(np.diff(xs) > 1)[0] + 1
        runs = np.split(xs, splits)
        for run in runs:
            if run.size < 2 or run.size > 20:
                continue
            m_x0 = int(run[0])
            m_x1 = int(run[-1]) + 1
            mag_w = m_x1 - m_x0

            # Check Cyan immediately right of Magenta ON THIS EXACT ROW y_i (immune to Row 1 binary cells below!)
            c_search_start = m_x1
            c_search_end = min(w, m_x1 + 26)
            if c_search_end <= c_search_start + 1:
                continue
            row_tail = raw_bgr[int(y_i), c_search_start:c_search_end].astype(np.int16)
            c_mask = (
                (row_tail[:, 1] >= 160)
                & (row_tail[:, 0] >= 140)
                & (row_tail[:, 2] <= 80)
                & ((row_tail[:, 1] - row_tail[:, 2]) >= 100)
                & ((row_tail[:, 0] - row_tail[:, 2]) >= 90)
            )
            c_rel = np.where(c_mask)[0]
            if c_rel.size < 2 or int(c_rel[0]) > 3:
                continue
            c_splits = np.where(np.diff(c_rel) > 1)[0] + 1
            c_run = np.split(c_rel, c_splits)[0]
            if c_run.size < 2 or c_run.size > 20:
                continue
            c_x0 = c_search_start + int(c_run[0])
            c_x1 = c_search_start + int(c_run[-1]) + 1

            # Find top-most & bottom-most row of this (Magenta + Cyan) pair
            m_mid_x = (m_x0 + m_x1 - 1) // 2
            c_mid_x = (c_x0 + c_x1 - 1) // 2
            y0 = int(y_i)
            while y0 > 0 and mag_mask[y0 - 1, m_mid_x] and (c_mid_x < scan_w and cyan_mask_2d[y0 - 1, c_mid_x]):
                y0 -= 1
            y1 = int(y_i) + 1
            while y1 < scan_h and mag_mask[y1, m_mid_x] and (c_mid_x < scan_w and cyan_mask_2d[y1, c_mid_x]):
                y1 += 1
            pair_h = y1 - y0
            if pair_h < 2:
                continue
            key = (m_x0, y0)
            if key in checked_starts:
                continue
            checked_starts.add(key)

            # Re-measure Magenta & Cyan at vertical midpoint of Row 0 (clamped by mag_w in case Row 1 also matched!)
            eff_h = min(pair_h, max(2, int(round(0.5 * float(c_x1 - m_x0))) + 1))
            ymid = min(scan_h - 1, y0 + eff_h // 2)
            mid_mag = mag_mask[ymid, max(0, m_x0 - 2) : min(scan_w, m_x1 + 2)]
            mid_mag_xs = np.where(mid_mag)[0] + max(0, m_x0 - 2)
            if mid_mag_xs.size >= 2:
                m_x0 = int(mid_mag_xs[0])
                m_x1 = int(mid_mag_xs[-1]) + 1
                c_search_start = m_x1
                c_search_end = min(w, m_x1 + 26)
                row_tail2 = raw_bgr[ymid, c_search_start:c_search_end].astype(np.int16)
                c_mask2 = (
                    (row_tail2[:, 1] >= 160)
                    & (row_tail2[:, 0] >= 140)
                    & (row_tail2[:, 2] <= 80)
                    & ((row_tail2[:, 1] - row_tail2[:, 2]) >= 100)
                    & ((row_tail2[:, 0] - row_tail2[:, 2]) >= 90)
                )
                c_rel2 = np.where(c_mask2)[0]
                if c_rel2.size >= 2 and int(c_rel2[0]) <= 3:
                    c_run2 = np.split(c_rel2, np.where(np.diff(c_rel2) > 1)[0] + 1)[0]
                    if c_run2.size >= 2:
                        c_x0 = c_search_start + int(c_run2[0])
                        c_x1 = c_search_start + int(c_run2[-1]) + 1

            outer_cell_w = 0.5 * float(c_x1 - m_x0)
            mag_center_x = 0.5 * (float(m_x0) + float(m_x1 - 1))
            cyan_center_x = 0.5 * (float(c_x0) + float(c_x1 - 1))
            center_cell_w = cyan_center_x - mag_center_x
            if outer_cell_w < 2.0 or outer_cell_w > 20.0:
                continue
            # Square cells: prefer outer_cell_w as cell_h if pair_h got extended by matching Row 1 bits
            cell_h = float(pair_h) if abs(float(pair_h) - outer_cell_w) <= 1.5 else outer_cell_w
            best_geom = {
                "ox": float(m_x0),
                "oy": float(y0),
                "cell_w": outer_cell_w,
                "cell_h": cell_h,
                "alt_geoms": [
                    (float(m_x0), float(y0), outer_cell_w, cell_h),
                    (float(m_x0), float(y0), outer_cell_w, outer_cell_w),
                    (float(m_x0), float(y0), float(pair_h), float(pair_h)) if pair_h <= 20 else (float(m_x0), float(y0), outer_cell_w, outer_cell_w),
                    (mag_center_x - 0.5 * center_cell_w, float(y0), center_cell_w, cell_h),
                ],
                "mag_box": [m_x0, y0, m_x1, y0 + int(round(cell_h))],
                "cyan_x": [c_x0, c_x1],
            }
            break
        if best_geom is not None:
            break

    if best_geom is None:
        diag["stage_failed"] = "no_cyan_after_magenta"
        diag["cyan_pixel_count"] = int(np.sum(cyan_mask_2d))
        return None, diag

    diag.update({k: v for k, v in best_geom.items() if k != "alt_geoms"})
    return best_geom, diag
