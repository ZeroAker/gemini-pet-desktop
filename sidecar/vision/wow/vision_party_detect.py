"""Straight-border 2D grid party/raid unit-frame detector for World of Warcraft frames.

Public API: detect_wow_party_blocks.
Invariant: Delegates row extraction and cell validation to vision.wow.vision_party_grid.
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from vision.wow.vision_party_grid import (
    _cluster_1d_peaks,
    _detect_party_rows_in_strip,
    _validate_party_cells,
)

def detect_wow_party_blocks(
    raw_bgr: np.ndarray,
    party_box: list[int] | None,
) -> dict[str, Any]:
    """Count colored unit-frame blocks in [PARTY] via straight-border 2D grid detection (~8-16ms).

    Key invariants vs global brightness projections:
    - Anchors candidate columns to crisp straight vertical UI border lines (v_lines), so bright
      3D terrain/daylight/grass/AoE in the empty part of [PARTY] never corrupts 5-man or partial raids.
    - Probes left-anchored HP slices so damaged teammates (15%..100% HP) still register cleanly.
    - Bounds single-column stacks by crisp straight horizontal borders (h_lines) so bright sand/snow
      above or below 2..5-man frames never merges into the party bars.
    - Enforces vertical divider spike prominence + flat cell interiors to reject pure 3D AoE spells.
    """
    if raw_bgr is None or not party_box or len(party_box) != 4:
        return {"count": -1, "group_mode": "unknown", "blocks": [], "cols": 0, "rows": 0, "confidence": "none"}

    raw_h, raw_w = raw_bgr.shape[:2]
    rx1 = max(0, min(raw_w - 2, int(round(party_box[0] * raw_w / 1000.0))))
    ry1 = max(0, min(raw_h - 2, int(round(party_box[1] * raw_h / 1000.0))))
    rx2 = max(rx1 + 2, min(raw_w, int(round(party_box[2] * raw_w / 1000.0))))
    ry2 = max(ry1 + 2, min(raw_h, int(round(party_box[3] * raw_h / 1000.0))))
    crop_orig = raw_bgr[ry1:ry2, rx1:rx2]
    orig_h, orig_w = crop_orig.shape[:2]
    if orig_w < 24 or orig_h < 16:
        return {"count": -1, "group_mode": "unknown", "blocks": [], "cols": 0, "rows": 0, "confidence": "none"}

    # 1. Resolution-invariant normalization to max_side <= 240px
    max_side = max(orig_w, orig_h)
    scale = min(1.0, 240.0 / float(max_side))
    if scale < 0.999:
        work = cv2.resize(
            crop_orig,
            (max(24, int(round(orig_w * scale))), max(16, int(round(orig_h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = crop_orig
        scale = 1.0

    ch, cw = work.shape[:2]
    hsv = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)
    _, s_ch, v_ch = cv2.split(hsv)

    # Class-colored OR bright neutral (Priest/white) UI pixels
    ui_mask = ((s_ch >= 26) & (v_ch >= 52)) | ((s_ch < 26) & (v_ch >= 145))
    ui_clean = cv2.morphologyEx(ui_mask.astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((2, 2), dtype=np.uint8)) > 0

    b16 = work.astype(np.int16)
    dx = np.zeros((ch, cw), dtype=np.int16)
    dy = np.zeros((ch, cw), dtype=np.int16)
    dx[:, 1:] = np.max(np.abs(b16[:, 1:] - b16[:, :-1]), axis=2)
    dy[1:, :] = np.max(np.abs(b16[1:, :] - b16[:-1, :]), axis=2)
    dx2 = np.zeros((ch, cw), dtype=np.int16)
    dy2 = np.zeros((ch, cw), dtype=np.int16)
    dx2[:, 2:] = np.max(np.abs(b16[:, 2:] - b16[:, :-2]), axis=2)
    dy2[2:, :] = np.max(np.abs(b16[2:, :] - b16[:-2, :]), axis=2)

    # Straight vertical (>=14px) and straight horizontal (>=14px) HUD border lines
    v_edge = ((dx >= 20) | (dx2 >= 24)).astype(np.uint8) * 255
    v_lines = cv2.morphologyEx(
        cv2.morphologyEx(v_edge, cv2.MORPH_CLOSE, np.ones((3, 1), dtype=np.uint8)),
        cv2.MORPH_OPEN,
        np.ones((14, 1), dtype=np.uint8),
    ) > 0
    v_proj = np.sum(v_lines, axis=0).astype(np.float32)

    h_edge = ((dy >= 18) | (dy2 >= 22)).astype(np.uint8) * 255
    h_lines = cv2.morphologyEx(
        cv2.morphologyEx(h_edge, cv2.MORPH_CLOSE, np.ones((1, 3), dtype=np.uint8)),
        cv2.MORPH_OPEN,
        np.ones((1, 14), dtype=np.uint8),
    ) > 0

    min_row_h = max(10, int(round(ch * 0.048)))


    best_blocks: list[tuple[int, int, int, int]] = []
    best_occ: list[tuple[int, int]] = []
    best_score = 0.0

    # Discover candidate column layouts anchored to crisp vertical border spikes
    v_peaks = _cluster_1d_peaks(v_proj, min_val=max(16.0, ch * 0.09), min_dist=6)
    peak_xs = [p for p, _ in v_peaks]

    candidate_col_layouts: list[list[tuple[int, int]]] = []
    seen_layouts: set[tuple[tuple[int, int], ...]] = set()

    def _try_add_layout(cols: list[tuple[int, int]]) -> None:
        key = tuple((c[0] // 2, c[1] // 2) for c in cols)
        if key not in seen_layouts:
            seen_layouts.add(key)
            candidate_col_layouts.append(cols)

    # A1: Equal-step arithmetic progressions among v_peaks (left/right/partial-width raids)
    if len(peak_xs) >= 2:
        for i in range(len(peak_xs)):
            for j in range(i + 1, len(peak_xs)):
                step = peak_xs[j] - peak_xs[i]
                if step < 20 or step > 95:
                    continue
                cuts = [peak_xs[i], peak_xs[j]]
                while len(cuts) <= 8:
                    nxt_ideal = cuts[-1] + step
                    if nxt_ideal >= cw - 6:
                        if abs((cw - 1) - nxt_ideal) <= max(5, int(step * 0.16)):
                            cuts.append(cw - 1)
                        break
                    tol = max(3, int(round(step * 0.13)))
                    matches = [px for px in peak_xs if abs(px - nxt_ideal) <= tol]
                    if matches:
                        cuts.append(min(matches, key=lambda px: abs(px - nxt_ideal)))
                    else:
                        break
                if len(cuts) >= 3:
                    _try_add_layout([(cuts[k], cuts[k + 1]) for k in range(len(cuts) - 1)])

    # A2: Full-width C=2..8 probe
    for c_cand in range(2, 9):
        col_w = cw / float(c_cand)
        if col_w < 20.0:
            break
        cuts = [0]
        ok = True
        tol = max(3, int(round(col_w * 0.12)))
        for k in range(1, c_cand):
            ideal_x = int(round(k * col_w))
            lo = max(cuts[-1] + 12, ideal_x - tol)
            hi = min(cw - 12, ideal_x + tol)
            if lo > hi:
                ok = False
                break
            win = v_proj[lo : hi + 1]
            pk_x = lo + int(np.argmax(win))
            if float(win[pk_x - lo]) < max(16.0, ch * 0.09):
                ok = False
                break
            cuts.append(pk_x)
        cuts.append(cw - 1)
        if ok:
            _try_add_layout([(cuts[k], cuts[k + 1]) for k in range(c_cand)])

    # B: Single-column party stacks anchored to strong straight V-lines (ignores background on other side!)
    top_v_peaks = sorted(v_peaks, key=lambda t: t[1], reverse=True)[:14]
    top_v_xs = sorted({p for p, _ in top_v_peaks})
    for xl in top_v_xs:
        right_cands = [xr for xr in top_v_xs if 20 <= (xr - xl) <= 145]
        if 20 <= (cw - 1 - xl) <= 145:
            right_cands.append(cw - 1)
        for xr in right_cands:
            _try_add_layout([(xl, xr)])
    for xr in top_v_xs:
        if 20 <= xr <= 145:
            _try_add_layout([(0, xr)])

    for cols in candidate_col_layouts:
        gx0, gx1 = cols[0][0], cols[-1][1]
        rows = _detect_party_rows_in_strip(
            gx0,
            gx1,
            ui_clean=ui_clean,
            v_ch=v_ch,
            dy=dy,
            h_lines=h_lines,
            ch=ch,
            min_row_h=min_row_h,
            multi_col_list=cols if len(cols) >= 2 else None,
        )
        if not rows:
            continue
        blocks, occ, score = _validate_party_cells(
            cols,
            rows,
            work=work,
            ui_clean=ui_clean,
            v_ch=v_ch,
            dx=dx,
            dx2=dx2,
            dy=dy,
            v_lines=v_lines,
            h_lines=h_lines,
            ch=ch,
            cw=cw,
            scale=scale,
        )
        if score > best_score:
            best_score = score
            best_blocks = blocks
            best_occ = occ

    # Strict Party vs Raid rule: <=1 solo, 1 < count <= 5 party_5 (隊伍), count > 5 raid (團隊)
    count = len(best_blocks)
    if count <= 0:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}
    if count == 1:
        return {"count": 1, "group_mode": "solo", "blocks": best_blocks, "cols": 1, "rows": 1, "confidence": "medium"}

    used_cols = len({c for c, _ in best_occ})
    used_rows = len({r for _, r in best_occ})
    mode = "party_5" if count <= 5 else "raid"
    return {
        "count": count,
        "group_mode": mode,
        "blocks": best_blocks[:40],
        "cols": used_cols,
        "rows": used_rows,
        "confidence": "high",
    }
