"""1D signal utilities, row splitting, and cell-grid validation helpers for WoW party detection.

Public API: _find_1d_runs, _cluster_1d_peaks, _detect_party_rows_in_strip, _validate_party_cells.
Invariant: Pure NumPy grid geometry checks extracted verbatim from detect_wow_party_blocks.
"""
from __future__ import annotations

import numpy as np

def _find_1d_runs(mask_1d: np.ndarray) -> list[tuple[int, int]]:
    """Return inclusive (start, end) runs of True values in a 1D boolean array."""
    runs: list[tuple[int, int]] = []
    in_run = False
    r0 = 0
    n = len(mask_1d)
    for i in range(n):
        if mask_1d[i] and not in_run:
            r0 = i
            in_run = True
        elif not mask_1d[i] and in_run:
            runs.append((r0, i - 1))
            in_run = False
    if in_run:
        runs.append((r0, n - 1))
    return runs


def _cluster_1d_peaks(scores: np.ndarray, min_val: float, min_dist: int) -> list[tuple[int, float]]:
    """Return local maxima (pos, val) >= min_val separated by at least min_dist, greedy by val."""
    n = len(scores)
    cands: list[tuple[int, float]] = []
    for i in range(n):
        v = float(scores[i])
        if v < min_val:
            continue
        lo = max(0, i - 2)
        hi = min(n, i + 3)
        if v >= float(np.max(scores[lo:hi])):
            cands.append((i, v))
    cands.sort(key=lambda t: t[1], reverse=True)
    kept: list[tuple[int, float]] = []
    for pos, val in cands:
        if all(abs(pos - kp) >= min_dist for kp, _ in kept):
            kept.append((pos, val))
    kept.sort(key=lambda t: t[0])
    return kept


def _detect_party_rows_in_strip(
    x0: int,
    x1: int,
    *,
    ui_clean: np.ndarray,
    v_ch: np.ndarray,
    dy: np.ndarray,
    h_lines: np.ndarray,
    ch: int,
    min_row_h: int,
    multi_col_list: list[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    sw = x1 - x0 + 1
    if sw < 16:
        return []
    cols_to_probe = multi_col_list if multi_col_list else [(x0, x1)]

    # Left-anchored HP slice per column (handles damaged 15%..100% HP teammates!)
    anchor_ui_cols: list[np.ndarray] = []
    anchor_dark_cols: list[np.ndarray] = []
    for cx0, cx1 in cols_to_probe:
        col_w = cx1 - cx0 + 1
        ax_lo = min(cx1, cx0 + 2)
        ax_hi = min(cx1, cx0 + max(6, min(16, int(round(col_w * 0.45)))))
        if ax_hi <= ax_lo:
            continue
        anchor_ui_cols.append(np.mean(ui_clean[:, ax_lo : ax_hi + 1], axis=1))
        anchor_dark_cols.append(np.mean(v_ch[:, ax_lo : ax_hi + 1] < 52, axis=1))
    if not anchor_ui_cols:
        return []

    row_dy = np.mean(dy[:, x0 : x1 + 1] >= 22, axis=1)
    row_hl = np.mean(h_lines[:, x0 : x1 + 1], axis=1)

    if len(cols_to_probe) == 1:
        row_ui = anchor_ui_cols[0]
        row_dark = anchor_dark_cols[0]
        # Bound single-column stacks vertically by crisp straight horizontal borders
        hl_ys = np.where(row_hl >= 0.42)[0]
        if hl_ys.size < 2:
            return []
        y_lo_bound = int(hl_ys[0])
        y_hi_bound = int(hl_ys[-1])
        if (y_hi_bound - y_lo_bound + 1) < min_row_h:
            return []
        is_row_line = (row_dark < 0.45) & (row_ui >= 0.48)
        is_row_line[:y_lo_bound] = False
        is_row_line[y_hi_bound + 1 :] = False
    else:
        mean_ui = np.mean(anchor_ui_cols, axis=0)
        mean_dark = np.mean(anchor_dark_cols, axis=0)
        full_dark = np.mean(v_ch[:, x0 : x1 + 1] < 55, axis=1)
        full_ui = np.mean(ui_clean[:, x0 : x1 + 1], axis=1)
        row_ui = mean_ui
        row_dark = mean_dark
        is_row_line = (full_dark < 0.44) & (full_ui >= 0.48) & (mean_ui >= 0.42)
        if int(np.sum(is_row_line)) < min_row_h:
            is_row_line = (mean_dark < 0.50) & (mean_ui >= 0.42)

    raw_rows = _find_1d_runs(is_row_line)
    rows = [(y0, y1) for (y0, y1) in raw_rows if (y1 - y0 + 1) >= min_row_h]
    # For 1-column stacks, drop irregular non-HUD flame/spell blobs BEFORE computing base_h / splitting
    if len(cols_to_probe) == 1 and rows:
        rows = [
            (y0, y1)
            for (y0, y1) in rows
            if max(
                float(np.max(row_hl[max(0, y0 - 1) : min(ch, y0 + 2)])),
                float(np.max(row_hl[max(0, y1 - 1) : min(ch, y1 + 2)])),
            ) >= 0.35
        ]
    if not rows:
        return []

    row_gap_score = row_dark + 0.55 * row_dy + 0.65 * row_hl + 0.45 * (1.0 - row_ui)
    base_h = float(min(y1 - y0 + 1 for (y0, y1) in rows))
    split_rows: list[tuple[int, int]] = []
    for y0, y1 in rows:
        rh = y1 - y0 + 1
        # Candidate split counts k for any vertically-fused band:
        # - For 1-col tall bands (rh/sw > 0.62) or bands >= 1.65 * base_h, test both floor & ceil
        #   multiples (handles e.g. 4 fused bars of 31px vs 1 aggro-glow bar of 36px where 125/36=3.47!).
        k_cands: list[int] = []
        if len(cols_to_probe) == 1 and (rh / float(sw)) > 0.62:
            k_lo = max(2, int(rh // max(12.0, base_h * 1.15))) if base_h / float(sw) <= 0.58 else 2
            k_hi = min(5, max(k_lo, int(np.ceil(rh / max(10.0, min(base_h, sw * 0.48) * 0.80)))))
            k_cands = list(range(k_lo, k_hi + 1))
        elif rh >= base_h * 1.78:
            k_cands = [max(2, int(round(rh / max(10.0, base_h))))]

        if k_cands:
            best_k_cuts: list[int] | None = None
            best_k_score = 0.0
            min_asp = 1.35 if sw >= 38 else 0.78
            for k_try in k_cands:
                est_h = rh / float(k_try)
                if est_h < min_row_h:
                    continue
                if len(cols_to_probe) == 1 and ((sw / est_h) < min_asp or (sw / est_h) > 5.8):
                    continue
                cuts = [y0]
                scores_k: list[float] = []
                ok_k = True
                tol_y = max(4, int(round(est_h * 0.25)))
                for m in range(1, k_try):
                    ty = y0 + int(round(rh * m / float(k_try)))
                    lo = max(cuts[-1] + 8, ty - tol_y)
                    hi = min(y1 - 8, ty + tol_y)
                    if lo > hi:
                        ok_k = False
                        break
                    win = row_gap_score[lo : hi + 1]
                    by = lo + int(np.argmax(win))
                    pk = float(win[by - lo])
                    if pk < (0.45 if len(cols_to_probe) == 1 else 0.35):
                        ok_k = False
                        break
                    scores_k.append(pk)
                    cuts.append(by)
                cuts.append(y1)
                if ok_k and scores_k:
                    # Reward strong uniform cuts and prefer matching the real single-bar pitch
                    sc = (0.50 * float(np.mean(scores_k)) + 0.50 * float(np.min(scores_k))) * (1.0 + 0.18 * (k_try - 2))
                    if sc > best_k_score:
                        best_k_score = sc
                        best_k_cuts = cuts
            if best_k_cuts is not None:
                for i in range(len(best_k_cuts) - 1):
                    sy0 = best_k_cuts[i] + (1 if i > 0 else 0)
                    sy1 = best_k_cuts[i + 1] - (1 if i < len(best_k_cuts) - 2 else 0)
                    if sy1 - sy0 + 1 >= min_row_h:
                        split_rows.append((sy0, sy1))
            else:
                split_rows.append((y0, y1))
        else:
            split_rows.append((y0, y1))
    rows = split_rows

    if len(rows) >= 3:
        med_rh = float(np.median([y1 - y0 + 1 for (y0, y1) in rows]))
        rows = [(y0, y1) for (y0, y1) in rows if 0.55 * med_rh <= (y1 - y0 + 1) <= 1.55 * med_rh]

    # Partial-row recovery for multi-column raids (e.g. 6-man = 5+1, 11-man = 5+5+1)
    if len(cols_to_probe) >= 2 and rows:
        med_rh = float(np.median([y1 - y0 + 1 for (y0, y1) in rows]))
        covered_y = np.zeros(ch, dtype=bool)
        for y0, y1 in rows:
            covered_y[max(0, y0 - 2) : min(ch, y1 + 3)] = True
        any_col_line = np.zeros(ch, dtype=bool)
        for idx_c, (_cx0, _cx1) in enumerate(cols_to_probe):
            any_col_line |= (~covered_y) & (anchor_dark_cols[idx_c] < 0.38) & (anchor_ui_cols[idx_c] >= 0.58)
        for ey0, ey1 in _find_1d_runs(any_col_line):
            eh = ey1 - ey0 + 1
            if 0.65 * med_rh <= eh <= 1.45 * med_rh:
                rows.append((ey0, ey1))
        rows.sort(key=lambda r: r[0])

    return rows



def _validate_party_cells(
    cols: list[tuple[int, int]],
    rows: list[tuple[int, int]],
    *,
    work: np.ndarray,
    ui_clean: np.ndarray,
    v_ch: np.ndarray,
    dx: np.ndarray,
    dx2: np.ndarray,
    dy: np.ndarray,
    v_lines: np.ndarray,
    h_lines: np.ndarray,
    ch: int,
    cw: int,
    scale: float,
) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int]], float]:
    if not cols or not rows:
        return [], [], 0.0
    col_w = float(np.median([x1 - x0 + 1 for (x0, x1) in cols]))
    med_rh = float(np.median([y1 - y0 + 1 for (y0, y1) in rows]))
    aspect = col_w / max(8.0, med_rh)
    if aspect < 0.78 or aspect > 6.5:
        return [], [], 0.0

    row_y_mask = np.zeros(ch, dtype=bool)
    for y0, y1 in rows:
        t0 = min(y1, y0 + 2)
        t1 = max(t0 + 1, y1 - 2)
        row_y_mask[t0 : t1 + 1] = True

    # Multi-column guard: crisp vertical dividers + flat interiors + crisp horizontal borders
    if len(cols) >= 2:
        row_col_edge = np.mean(dx[row_y_mask, :] >= 22, axis=0) + 0.45 * np.mean(v_ch[row_y_mask, :] < 45, axis=0)
        for k in range(len(cols) - 1):
            div_x = cols[k][1]
            lo_d = max(0, div_x - 2)
            hi_d = min(cw, div_x + 3)
            pk_val = float(np.max(row_col_edge[lo_d:hi_d]))
            left_bg = float(np.median(row_col_edge[max(0, div_x - 8) : max(1, div_x - 3)]))
            right_bg = float(np.median(row_col_edge[min(cw - 1, div_x + 4) : min(cw, div_x + 9)]))
            bg = 0.5 * (left_bg + right_bg)
            if pk_val < 0.40 or (pk_val - bg) < 0.22:
                return [], [], 0.0
            c_left = cols[k]
            c_right = cols[k + 1]
            div_vl = float(np.max(np.mean(v_lines[row_y_mask, lo_d:hi_d], axis=0)))
            int_l = float(np.median(np.mean(v_lines[row_y_mask, min(c_left[1], c_left[0] + 4) : max(c_left[0] + 5, c_left[1] - 3)], axis=0)))
            int_r = float(np.median(np.mean(v_lines[row_y_mask, min(c_right[1], c_right[0] + 4) : max(c_right[0] + 5, c_right[1] - 3)], axis=0)))
            if div_vl < 0.42 or max(int_l, int_r) > 0.25:
                return [], [], 0.0
        gx0, gx1 = cols[0][0], cols[-1][1]
        h_bound: list[float] = []
        for y0, y1 in rows:
            t_hl = float(np.max(np.mean(h_lines[max(0, y0 - 1) : min(ch, y0 + 2), gx0 : gx1 + 1], axis=1)))
            b_hl = float(np.max(np.mean(h_lines[max(0, y1 - 1) : min(ch, y1 + 2), gx0 : gx1 + 1], axis=1)))
            h_bound.append(max(t_hl, b_hl))
        if float(np.mean(h_bound)) < 0.40:
            return [], [], 0.0

    # Single-column guard: tightly spaced run + crisp left & right borders + flat interior + per-row crisp h_lines
    if len(cols) == 1:
        x0, x1 = cols[0]
        # Filter out non-HUD flame/spell blobs riding above/below real bars: EVERY row must have
        # its own crisp straight horizontal border (prevents fire/AoE from piggybacking on real bars!)
        valid_h_rows: list[tuple[int, int]] = []
        for y0, y1 in rows:
            t_hl = float(np.max(np.mean(h_lines[max(0, y0 - 1) : min(ch, y0 + 2), x0 : x1 + 1], axis=1)))
            b_hl = float(np.max(np.mean(h_lines[max(0, y1 - 1) : min(ch, y1 + 2), x0 : x1 + 1], axis=1)))
            if max(t_hl, b_hl) >= 0.35:
                valid_h_rows.append((y0, y1))
        rows = valid_h_rows
        if not rows:
            return [], [], 0.0
        if len(rows) >= 2:
            med_rh = float(np.median([y1 - y0 + 1 for (y0, y1) in rows]))
            best_run = [rows[0]]
            curr_run = [rows[0]]
            for r in rows[1:]:
                gap = r[0] - curr_run[-1][1] - 1
                if gap <= max(14.0, med_rh * 1.15):
                    curr_run.append(r)
                else:
                    curr_run = [r]
                if len(curr_run) > len(best_run):
                    best_run = list(curr_run)
            rows = best_run
        if not rows:
            return [], [], 0.0
        act_y = np.zeros(ch, dtype=bool)
        for y0, y1 in rows:
            act_y[y0 : y1 + 1] = True
        both_dx = (dx >= 20) | (dx2 >= 24)
        l_edge = float(np.max(np.mean(both_dx[act_y, max(1, x0 - 2) : min(cw, x0 + 3)], axis=0))) if x0 > 0 else 0.0
        r_edge = float(np.max(np.mean(both_dx[act_y, max(1, x1 - 2) : min(cw, x1 + 3)], axis=0))) if x1 < cw - 1 else 0.0
        if max(l_edge, r_edge) < 0.55:
            return [], [], 0.0
        # Every interior vertical edge (not touching ROI boundary) MUST be a real border — forbids
        # slicing a wide 5-man bar in half so flames/spells above one half can add fake extra rows!
        if x0 > 2 and l_edge < 0.42:
            return [], [], 0.0
        if x1 < cw - 3 and r_edge < 0.42:
            return [], [], 0.0
        # Per-row crisp vertical border check: every bar in a 1-col stack must share the real
        # straight left/right UI border (kills curved flames/AoE sitting directly above Bar 1!)
        if x0 > 2 or x1 < cw - 3:
            edged_rows: list[tuple[int, int]] = []
            for y0, y1 in rows:
                rl = float(np.max(np.mean(both_dx[y0 : y1 + 1, max(1, x0 - 2) : min(cw, x0 + 3)], axis=0))) if x0 > 2 else 1.0
                rr = float(np.max(np.mean(both_dx[y0 : y1 + 1, max(1, x1 - 2) : min(cw, x1 + 3)], axis=0))) if x1 < cw - 3 else 1.0
                if rl >= 0.40 and rr >= 0.40:
                    edged_rows.append((y0, y1))
            rows = edged_rows
            if not rows:
                return [], [], 0.0
        int_vl = float(np.median(np.mean(v_lines[act_y, min(x1, x0 + 4) : max(x0 + 5, x1 - 3)], axis=0)))
        if int_vl > 0.25:
            return [], [], 0.0
        h_bound = []
        for y0, y1 in rows:
            t_hl = float(np.max(np.mean(h_lines[max(0, y0 - 1) : min(ch, y0 + 2), x0 : x1 + 1], axis=1)))
            b_hl = float(np.max(np.mean(h_lines[max(0, y1 - 1) : min(ch, y1 + 2), x0 : x1 + 1], axis=1)))
            h_bound.append(max(t_hl, b_hl))
        min_hb = 0.45 if len(rows) <= 2 else 0.40
        if float(np.mean(h_bound)) < min_hb:
            return [], [], 0.0

    blocks_orig: list[tuple[int, int, int, int]] = []
    occ_coords: list[tuple[int, int]] = []
    flat_sum = 0.0
    for ri, (y0, y1) in enumerate(rows):
        for ci, (x0, x1) in enumerate(cols):
            ix0 = min(x1, x0 + 2)
            ix1 = max(ix0 + 1, x1 - 1)
            iy0 = min(y1, y0 + 1)
            iy1 = max(iy0 + 1, y1 - 1)
            ax1_hp = min(ix1, ix0 + max(5, int(round((ix1 - ix0 + 1) * 0.42))))
            hp_v = v_ch[iy0 : iy1 + 1, ix0 : ax1_hp + 1]
            hp_ui = ui_clean[iy0 : iy1 + 1, ix0 : ax1_hp + 1]
            cell_v = v_ch[iy0 : iy1 + 1, ix0 : ix1 + 1]
            cell_ui = ui_clean[iy0 : iy1 + 1, ix0 : ix1 + 1]
            cell_bgr = work[iy0 : iy1 + 1, ix0 : ix1 + 1]
            if cell_v.size == 0 or hp_v.size == 0:
                continue

            full_ok = float(np.mean(cell_ui)) >= 0.30 and float(np.mean(cell_v)) >= 52.0 and float(np.percentile(cell_v, 75)) >= 68.0
            # Inside verified multi-column raid grids, allow dimmed out-of-range/low-HP/dead-gray frames
            min_hp_ui = 0.14 if len(cols) >= 2 else 0.42
            min_hp_v = 48.0 if len(cols) >= 2 else 56.0
            min_hp_p75 = 65.0 if len(cols) >= 2 else 74.0
            left_hp_ok = float(np.mean(hp_ui)) >= min_hp_ui and float(np.mean(hp_v)) >= min_hp_v and float(np.percentile(hp_v, 75)) >= min_hp_p75
            dead_gray_ok = len(cols) >= 2 and float(np.mean(cell_v)) >= 42.0 and float(np.percentile(cell_v, 90)) >= 78.0
            if not (full_ok or left_hp_ok or dead_gray_ok):
                continue

            hp_h = max(3, int(round(cell_bgr.shape[0] * 0.65)))
            hp_bgr = cell_bgr[:hp_h, :].astype(np.int16)
            if hp_bgr.shape[1] >= 4:
                h_diff = np.max(np.abs(hp_bgr[:, 1:, :] - hp_bgr[:, :-1, :]), axis=2)
                flat_r = float(np.mean(h_diff <= 16))
                if flat_r < 0.44:
                    continue
                flat_sum += flat_r

            mean_ref_v = float(np.mean(hp_v)) if left_hp_ok else float(np.mean(cell_v))
            min_v_jump = 12.0 if len(cols) >= 2 else 16.0
            edge_ok = False
            if y0 >= 2 and abs(mean_ref_v - float(np.mean(v_ch[max(0, y0 - 2) : y0, ix0 : ax1_hp + 1]))) >= min_v_jump:
                edge_ok = True
            if not edge_ok and y1 + 2 < ch and abs(mean_ref_v - float(np.mean(v_ch[y1 + 1 : min(ch, y1 + 3), ix0 : ax1_hp + 1]))) >= min_v_jump:
                edge_ok = True
            if not edge_ok:
                top_dy = float(np.mean(dy[max(1, y0) : min(ch, y0 + 2), ix0 : ix1 + 1] >= 20))
                bot_dy = float(np.mean(dy[max(1, y1) : min(ch, y1 + 2), ix0 : ix1 + 1] >= 20))
                if max(top_dy, bot_dy) >= 0.25:
                    edge_ok = True
            if not edge_ok:
                continue

            ox = int(round(x0 / scale))
            oy = int(round(y0 / scale))
            ow = max(4, int(round((x1 - x0 + 1) / scale)))
            oh = max(4, int(round((y1 - y0 + 1) / scale)))
            blocks_orig.append((ox, oy, ow, oh))
            occ_coords.append((ci, ri))

    n = len(blocks_orig)
    if n < 2:
        return blocks_orig, occ_coords, float(n) * 0.5
    grid_slots = max(1, len(cols) * len(rows))
    occ_ratio = n / float(grid_slots)
    avg_flat = flat_sum / float(n)
    score = float(n) * (0.75 + 0.50 * occ_ratio) * (0.65 + 0.35 * avg_flat)
    if len(cols) >= 2:
        score *= 1.15
    return blocks_orig, occ_coords, score

