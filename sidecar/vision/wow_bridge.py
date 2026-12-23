from __future__ import annotations

import logging
from typing import Any

import numpy as np

logger = logging.getLogger("vision.wow_bridge")

_GROUP_MODE_MAP = {0: "solo", 1: "party_5", 2: "raid"}
_RESOURCE_TYPE_MAP = {
    0: ("mana", "法力"),
    1: ("rage", "怒氣"),
    2: ("focus", "集中值"),
    3: ("energy", "能量"),
    4: ("runic_power", "符能"),
    5: ("resource", "資源"),
}
_TARGET_KIND_MAP = {
    0: "none",
    1: "boss",
    2: "elite",
    3: "rare",
    4: "mob",
    5: "friendly_npc",
    6: "player",
}
_FLAVOR_MAP = {1: "forever", 2: "retail", 3: "classic"}
_LOOT_QUALITY_MAP = {3: "藍裝(精良)", 4: "紫裝(史詩)", 5: "橙裝(傳說)"}
_ROLE_MAP = {
    0: ("unknown", ""),
    1: ("tank", "坦克"),
    2: ("healer", "治療"),
    3: ("damager", "輸出"),
}
_CLASS_MAP = {
    1: ("WARRIOR", "戰士"),
    2: ("PALADIN", "聖騎士"),
    3: ("HUNTER", "獵人"),
    4: ("ROGUE", "盜賊"),
    5: ("PRIEST", "牧師"),
    6: ("DEATHKNIGHT", "死亡騎士"),
    7: ("SHAMAN", "薩滿"),
    8: ("MAGE", "法師"),
    9: ("WARLOCK", "術士"),
    10: ("MONK", "武僧"),
    11: ("DRUID", "德魯伊"),
    12: ("DEMONHUNTER", "惡魔獵人"),
    13: ("EVOKER", "喚能師"),
}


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


def decode_wow_bridge_with_diag(raw_bgr: np.ndarray | None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Detect and decode GeminiPetBridge pixel telemetry, returning (result_or_None, diagnostic_dict)."""
    if raw_bgr is None or raw_bgr.ndim != 3:
        return None, {"stage_failed": "no_frame"}
    h, w = raw_bgr.shape[:2]
    if w < 200 or h < 24:
        return None, {"stage_failed": "frame_too_small", "frame_shape": [int(h), int(w)]}

    geom, diag = _find_bridge_header(raw_bgr)
    if geom is None:
        return None, diag

    # 2. Try primary + fallback geometry candidates: Protocol v2 (pure 0/255 binary, Gamma/HDR immune) first, then v1
    candidates = geom.get("alt_geoms") or [(float(geom["ox"]), float(geom["oy"]), float(geom["cell_w"]), float(geom["cell_h"]))]
    matched_geom: tuple[float, float, float, float] | None = None
    protocol_version = 0
    header_bytes_18: list[int] = []
    first_fail_diag: dict[str, Any] = {}

    for cand_ox, cand_oy, cand_cw, cand_ch in candidates:
        if cand_cw < 2.0 or cand_cw > 20.0:
            continue

        # 2A. Try Protocol v2/v3 (pure 0/255 binary across Row 0 cells 2..49 = 18 bytes)
        v2_bytes = _read_binary_bytes_row(
            raw_bgr, cand_ox, cand_oy, start_col=2, start_row=0, row_stride_cols=0, byte_count=18, cell_w=cand_cw, cell_h=cand_ch
        )
        if v2_bytes is not None and len(v2_bytes) == 18:
            if v2_bytes[0] in (2, 3):
                crc_calc = 0
                for val in v2_bytes[:17]:
                    crc_calc ^= val
                if crc_calc == v2_bytes[17]:
                    matched_geom = (cand_ox, cand_oy, cand_cw, cand_ch)
                    protocol_version = int(v2_bytes[0])
                    header_bytes_18 = v2_bytes
                    diag["protocol_version"] = protocol_version
                    diag["header_bytes"] = v2_bytes
                    diag["ox"], diag["oy"], diag["cell_w"], diag["cell_h"] = cand_ox, cand_oy, cand_cw, cand_ch
                    break
                elif not first_fail_diag:
                    first_fail_diag = {
                        "stage_failed": "v2_crc_mismatch",
                        "crc_calc": crc_calc,
                        "crc_read": v2_bytes[17],
                        "v2_bytes": v2_bytes,
                    }

        # 2B. Fallback to Protocol v1 (raw 8-bit cells 2..7)
        cells_all: list[tuple[int, int, int]] = []
        oob = False
        for ci in range(0, 8):
            rgb = _sample_cell_rgb(raw_bgr, cand_ox, cand_oy, ci, 0, cand_cw, cand_ch)
            if rgb is None:
                oob = True
                break
            cells_all.append(rgb)
        if oob:
            if not first_fail_diag:
                first_fail_diag = {"stage_failed": "cell_oob"}
            continue
        v1_flat = [ch for cell in cells_all[2:] for ch in cell]
        if v1_flat[0] == 1:
            crc_calc = 0
            for val in v1_flat[:17]:
                crc_calc ^= val
            if crc_calc == v1_flat[17]:
                matched_geom = (cand_ox, cand_oy, cand_cw, cand_ch)
                protocol_version = 1
                header_bytes_18 = v1_flat
                diag["protocol_version"] = 1
                diag["cells_0_rgb"] = [list(c) for c in cells_all]
                diag["ox"], diag["oy"], diag["cell_w"], diag["cell_h"] = cand_ox, cand_oy, cand_cw, cand_ch
                break
        if not first_fail_diag:
            first_fail_diag = {
                "stage_failed": "bad_protocol_version",
                "v2_ver": v2_bytes[0] if v2_bytes else -1,
                "v1_ver": v1_flat[0],
                "cells_0_rgb": [list(c) for c in cells_all],
            }

    if matched_geom is None:
        diag.update(first_fail_diag)
        return None, diag

    ox, oy, cell_w, cell_h = matched_geom
    bar_start_rows = 6 if protocol_version == 3 else (5 if protocol_version == 2 else 2)
    (
        _ver,
        flags1,
        flags2,
        c3r,
        c3g,
        c3b,
        c4r,
        c4g,
        c4b,
        c5r,
        c5g,
        c5b,
        c6r,
        c6g,
        c6b,
        c7r,
        c7g,
        _crc0,
    ) = header_bytes_18

    # 3. Unpack Row 0 flags & numeric telemetry
    in_combat = bool(flags1 & 1)
    is_dead = bool(flags1 & 2)
    is_mounted = bool(flags1 & 4)
    is_afk = bool(flags1 & 8)
    is_casting = bool(flags1 & 16)
    pet_exists = bool(flags1 & 32)
    target_exists = bool(flags1 & 64)
    target_is_ot = bool(flags1 & 128)

    group_mode_code = flags2 & 0x03
    res_type_code = (flags2 >> 2) & 0x07
    tgt_kind_code = (flags2 >> 5) & 0x07

    group_count = min(40, c3r)
    # Enforce user's strict group rule: <=1 solo, 2..5 party_5, >5 raid
    if group_count <= 1:
        group_mode = "solo"
    elif group_count <= 5:
        group_mode = "party_5"
    else:
        group_mode = "raid"
    if group_count == 0 and group_mode_code in _GROUP_MODE_MAP:
        group_mode = _GROUP_MODE_MAP[group_mode_code]

    res_type, res_label_zh = _RESOURCE_TYPE_MAP.get(res_type_code, ("resource", "資源"))
    target_kind = _TARGET_KIND_MAP.get(tgt_kind_code, "none") if target_exists else "none"

    # Secret-value aware percentages: if 255, seamlessly read native Blizzard StatusBars!
    used_statusbar_fallback = False
    player_hp_pct = c3g
    if player_hp_pct == 255:
        player_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 0, cell_w, cell_h, bar_start_rows=bar_start_rows)
        used_statusbar_fallback = True
    elif player_hp_pct > 100:
        player_hp_pct = -1

    player_res_pct = c3b
    if player_res_pct == 255:
        player_res_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 1, cell_w, cell_h, bar_start_rows=bar_start_rows)
        used_statusbar_fallback = True
    elif player_res_pct > 100:
        player_res_pct = -1

    pet_hp_pct = c4r
    if not pet_exists or pet_hp_pct == 254:
        pet_hp_pct = -1
    elif pet_hp_pct == 255:
        pet_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 3, cell_w, cell_h, bar_start_rows=bar_start_rows)
        used_statusbar_fallback = True
    elif pet_hp_pct > 100:
        pet_hp_pct = -1

    target_hp_pct = c4g
    if not target_exists or target_hp_pct == 254:
        target_hp_pct = -1
    elif target_hp_pct == 255:
        target_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 2, cell_w, cell_h, bar_start_rows=bar_start_rows)
        used_statusbar_fallback = True
    elif target_hp_pct > 100:
        target_hp_pct = -1

    party_dead_count = -1 if c4b == 255 else min(40, c4b)
    party_low_hp_count = -1 if c5r == 255 else min(40, c5r)
    player_level = c5g
    raw_loot_code = c5b & 0x07
    tank_lost_aggro = bool(c5b & 0x08)
    loot_quality = raw_loot_code if raw_loot_code in _LOOT_QUALITY_MAP else 0

    res_value_int = -1
    if c6r < 255 and not (c6r == 255 and c6g == 255):
        res_value_int = c6r * 256 + c6g

    max_utf8 = 84 if protocol_version == 3 else (72 if protocol_version == 2 else 144)
    utf8_len = min(max_utf8, c6b)
    flavor_code = c7r & 0x03
    role_code = (c7r >> 2) & 0x03
    class_code = (c7r >> 4) & 0x0F
    wow_flavor = _FLAVOR_MAP.get(flavor_code, "forever")
    player_role, player_role_zh = _ROLE_MAP.get(role_code, ("unknown", ""))
    player_class_key, player_class_zh = _CLASS_MAP.get(class_code, ("", ""))
    heartbeat = c7g

    # 4. Decode UTF-8 payload (zone\tplayer\ttarget\ttot\tspec) + Protocol v3 Mythic+ binary block
    zone_name = ""
    player_name = ""
    target_name = ""
    tot_name = ""
    spec_name = ""
    utf8_ok = False
    mplus_active = False
    mplus_level = 0
    mplus_overtime = False
    mplus_sec_abs = 0
    mplus_deaths = 0
    if protocol_version == 3:
        v3_all = _read_binary_bytes_row(
            raw_bgr, ox, oy, start_col=0, start_row=1, row_stride_cols=50, byte_count=91, cell_w=cell_w, cell_h=cell_h
        )
        if v3_all is not None and len(v3_all) == 91 and v3_all[90] == utf8_len:
            payload_bytes = bytes(v3_all[:utf8_len])
            mplus_bytes = v3_all[84:88]
            u_xor = 0
            u_sum = 0
            for bv in payload_bytes:
                u_xor ^= bv
                u_sum = (u_sum + bv) & 0xFF
            for bv in mplus_bytes:
                u_xor ^= bv
                u_sum = (u_sum + bv) & 0xFF
            if u_xor == v3_all[88] and u_sum == v3_all[89]:
                if utf8_len > 0:
                    try:
                        decoded = payload_bytes.decode("utf-8", errors="ignore")
                        parts = decoded.split("\t")
                        zone_name = (parts[0] if len(parts) > 0 else "").strip()[:60]
                        player_name = (parts[1] if len(parts) > 1 else "").strip()[:40]
                        target_name = (parts[2] if len(parts) > 2 else "").strip()[:50]
                        tot_name = (parts[3] if len(parts) > 3 else "").strip()[:40]
                        spec_name = (parts[4] if len(parts) > 4 else "").strip()[:30]
                        utf8_ok = True
                    except Exception:
                        pass
                mplus_level = int(mplus_bytes[0])
                mplus_flags = int(mplus_bytes[1])
                mplus_active = bool(mplus_flags & 1)
                mplus_overtime = bool(mplus_flags & 2)
                mplus_deaths = (mplus_flags >> 2) & 0x3F
                mplus_sec_abs = int(mplus_bytes[2]) * 256 + int(mplus_bytes[3])
    elif utf8_len > 0:
        if protocol_version == 2:
            utf8_all = _read_binary_bytes_row(
                raw_bgr, ox, oy, start_col=0, start_row=1, row_stride_cols=50, byte_count=75, cell_w=cell_w, cell_h=cell_h
            )
            if utf8_all is not None and len(utf8_all) == 75 and utf8_all[74] == utf8_len:
                payload_bytes = bytes(utf8_all[:utf8_len])
                u_xor = 0
                u_sum = 0
                for bv in payload_bytes:
                    u_xor ^= bv
                    u_sum = (u_sum + bv) & 0xFF
                if u_xor == utf8_all[72] and u_sum == utf8_all[73]:
                    try:
                        decoded = payload_bytes.decode("utf-8", errors="ignore")
                        parts = decoded.split("\t")
                        zone_name = (parts[0] if len(parts) > 0 else "").strip()[:60]
                        player_name = (parts[1] if len(parts) > 1 else "").strip()[:40]
                        target_name = (parts[2] if len(parts) > 2 else "").strip()[:50]
                        tot_name = (parts[3] if len(parts) > 3 else "").strip()[:40]
                        spec_name = (parts[4] if len(parts) > 4 else "").strip()[:30]
                        utf8_ok = True
                    except Exception:
                        pass
        else:
            chk_cell = _sample_cell_rgb(raw_bgr, ox, oy, 48, 1, cell_w, cell_h)
            if chk_cell is not None and chk_cell[2] == utf8_len:
                raw_bytes = bytearray()
                num_cells = (utf8_len + 2) // 3
                valid_read = True
                for ci in range(num_cells):
                    rgb = _sample_cell_rgb(raw_bgr, ox, oy, ci, 1, cell_w, cell_h)
                    if rgb is None:
                        valid_read = False
                        break
                    raw_bytes.extend(rgb)
                if valid_read and len(raw_bytes) >= utf8_len:
                    payload_bytes = bytes(raw_bytes[:utf8_len])
                    u_xor = 0
                    u_sum = 0
                    for bv in payload_bytes:
                        u_xor ^= bv
                        u_sum = (u_sum + bv) & 0xFF
                    if u_xor == chk_cell[0] and u_sum == chk_cell[1]:
                        try:
                            decoded = payload_bytes.decode("utf-8", errors="ignore")
                            parts = decoded.split("\t")
                            zone_name = (parts[0] if len(parts) > 0 else "").strip()[:60]
                            player_name = (parts[1] if len(parts) > 1 else "").strip()[:40]
                            target_name = (parts[2] if len(parts) > 2 else "").strip()[:50]
                            tot_name = (parts[3] if len(parts) > 3 else "").strip()[:40]
                            spec_name = (parts[4] if len(parts) > 4 else "").strip()[:30]
                            utf8_ok = True
                        except Exception:
                            pass

    # Derive clean player status
    if is_dead:
        player_status = "dead_ghost"
    elif 0 <= player_hp_pct <= 30:
        player_status = "low_hp"
    elif is_casting:
        player_status = "casting"
    elif is_mounted:
        player_status = "mounted"
    elif is_afk:
        player_status = "afk_idle"
    else:
        player_status = "normal"

    # Derive pet status
    if not pet_exists:
        pet_status = "none"
    elif pet_hp_pct == 0:
        pet_status = "dead"
    elif 0 < pet_hp_pct <= 35:
        pet_status = "low_hp"
    else:
        pet_status = "normal"

    mplus_timer_display = ""
    if mplus_active:
        mm, ss = divmod(mplus_sec_abs, 60)
        mplus_timer_display = f"超時 +{mm:02d}:{ss:02d}" if mplus_overtime else f"剩餘 {mm:02d}:{ss:02d}"

    diag["stage_failed"] = "ok"
    return {
        "ok": True,
        "source": "addon_bridge",
        "protocol_version": protocol_version,
        "wow_flavor": wow_flavor,
        "heartbeat": heartbeat,
        "used_statusbar_fallback": used_statusbar_fallback,
        "utf8_ok": utf8_ok,
        "zone_name": zone_name,
        "in_combat": in_combat,
        "group_count": group_count,
        "group_mode": group_mode,
        "party_dead_count": party_dead_count,
        "party_low_hp_count": party_low_hp_count,
        "loot_quality": loot_quality,
        "loot_label_zh": _LOOT_QUALITY_MAP.get(loot_quality, ""),
        "mplus": {
            "active": mplus_active,
            "level": mplus_level,
            "overtime": mplus_overtime,
            "remaining_sec": -mplus_sec_abs if mplus_overtime else mplus_sec_abs,
            "timer_display": mplus_timer_display,
            "deaths": mplus_deaths,
        },
        "player": {
            "name": player_name,
            "level": player_level,
            "class_key": player_class_key,
            "class_zh": player_class_zh,
            "spec_name": spec_name,
            "role": player_role,
            "role_zh": player_role_zh,
            "hp_pct": player_hp_pct,
            "resource_pct": player_res_pct,
            "resource_type": res_type,
            "resource_label_zh": res_label_zh,
            "resource_value": str(res_value_int) if res_value_int >= 0 else "",
            "status": player_status,
            "is_dead": is_dead,
            "is_mounted": is_mounted,
            "is_afk": is_afk,
            "is_casting": is_casting,
        },
        "pet": {
            "present": pet_exists,
            "hp_pct": pet_hp_pct,
            "status": pet_status,
        },
        "target": {
            "exists": target_exists,
            "name": target_name,
            "kind": target_kind,
            "hp_pct": target_hp_pct,
            "target_of_target": tot_name,
            "targeting_player": target_is_ot,
            "tank_lost_aggro": tank_lost_aggro,
        },
    }, diag


def decode_wow_bridge(raw_bgr: np.ndarray | None) -> dict[str, Any] | None:
    """Detect and decode GeminiPetBridge pixel telemetry from the top-left corner of a lossless frame (~0.05ms).

    Returns a verified telemetry dict if the Magic Header + XOR Checksum match, otherwise None.
    """
    res, _ = decode_wow_bridge_with_diag(raw_bgr)
    return res


def bridge_to_party_info(bridge: dict[str, Any] | None) -> dict[str, Any] | None:
    if not bridge or not bridge.get("ok"):
        return None
    return {
        "count": int(bridge.get("group_count", 0)),
        "group_mode": str(bridge.get("group_mode") or "solo"),
        "blocks": [],
        "cols": 0,
        "rows": 0,
        "confidence": "bridge",
        "source": "addon_bridge",
        "dead_count": int(bridge.get("party_dead_count", -1)),
        "low_hp_count": int(bridge.get("party_low_hp_count", -1)),
    }


def bridge_to_resource_info(bridge: dict[str, Any] | None) -> dict[str, Any] | None:
    if not bridge or not bridge.get("ok"):
        return None
    p = bridge.get("player") or {}
    pct = int(p.get("resource_pct", -1))
    if pct < 0:
        return None
    label_zh = str(p.get("resource_label_zh") or "資源")
    val_txt = str(p.get("resource_value") or "")
    val_suf = f" ({val_txt})" if val_txt else ""
    return {
        "pct": pct,
        "type": str(p.get("resource_type") or "unknown"),
        "label_zh": label_zh,
        "value_text": val_txt,
        "display": f"{label_zh} {pct}%{val_suf}",
        "source": "addon_bridge",
    }


def merge_bridge_into_ocr_texts(bridge: dict[str, Any] | None, ocr_texts: dict[str, str] | None) -> dict[str, str]:
    merged = dict(ocr_texts or {})
    if not bridge or not bridge.get("ok"):
        return merged
    if bridge.get("zone_name"):
        merged["ZONE"] = str(bridge["zone_name"])
    p = bridge.get("player") or {}
    if p.get("name"):
        merged["PLAYER"] = f"{p['name']} Lv{p.get('level', '')} HP{p.get('hp_pct', '')}%"
    t = bridge.get("target") or {}
    if t.get("exists") and t.get("name"):
        merged["TARGET"] = f"{t['name']} HP{t.get('hp_pct', '')}%"
    if t.get("target_of_target"):
        merged["TARGET_TOT"] = str(t["target_of_target"])
    mp = bridge.get("mplus") or {}
    if mp.get("active") and int(mp.get("level", 0)) > 0:
        d_part = f" 死亡{mp['deaths']}" if int(mp.get("deaths", 0)) > 0 else ""
        merged["MPLUS"] = f"M+{mp['level']} {mp.get('timer_display', '')}{d_part}".strip()
    return merged


def bridge_to_prompt_block(bridge: dict[str, Any] | None) -> str:
    """Format verified Addon Bridge telemetry as absolute ground truth for the VLM prompt."""
    if not bridge or not bridge.get("ok"):
        return ""
    p = bridge.get("player") or {}
    pet = bridge.get("pet") or {}
    t = bridge.get("target") or {}
    lines = [
        "GEMINIPETBRIDGE OFFICIAL IN-GAME API TELEMETRY (100% EXACT GROUND TRUTH — NEVER CONTRADICT THESE NUMBERS OR NAMES):"
    ]
    if bridge.get("zone_name"):
        lines.append(f"  - Zone: {bridge['zone_name']}")
    g_cnt = int(bridge.get("group_count", 0))
    g_mode = str(bridge.get("group_mode") or "solo")
    p_dead = int(bridge.get("party_dead_count", -1))
    p_low = int(bridge.get("party_low_hp_count", -1))
    extra_g = ""
    if p_dead > 0:
        extra_g += f", {p_dead} dead"
    if p_low > 0:
        extra_g += f", {p_low} low_hp(<35%)"
    lines.append(f"  - Group: {g_cnt} member(s), group_mode={g_mode}{extra_g}")
    role = str(p.get("role") or "unknown")
    role_zh = str(p.get("role_zh") or "")
    class_zh = str(p.get("class_zh") or "")
    spec_name = str(p.get("spec_name") or "")
    spec_tag = "·".join([x for x in (class_zh, spec_name) if x])
    role_tag = f" ({spec_tag}/{role_zh})" if (spec_tag and role_zh) else (f" ({spec_tag or role_zh})" if (spec_tag or role_zh) else "")
    lines.append(
        f"  - Player: name='{p.get('name', '')}'{role_tag}, role={role}, lv={p.get('level', 0)}, hp={p.get('hp_pct', -1)}%, "
        f"{p.get('resource_label_zh', '資源')}={p.get('resource_pct', -1)}% ({p.get('resource_value', '')}), "
        f"in_combat={bridge.get('in_combat', False)}, status={p.get('status', 'normal')}"
    )
    if pet.get("present"):
        lines.append(f"  - Pet: present=true, hp={pet.get('hp_pct', -1)}%, status={pet.get('status', 'normal')}")
    else:
        lines.append("  - Pet: present=false")
    if t.get("exists"):
        aggro_note = ""
        if g_cnt >= 2 and bridge.get("in_combat") and t.get("kind") in ("boss", "elite", "rare", "mob"):
            if role == "tank":
                if t.get("tank_lost_aggro"):
                    aggro_note = f", AGGRO_STATUS='TANK_LOST_AGGRO (teammate {t.get('target_of_target', '')} pulled aggro — Tank needs to taunt back!)'"
                elif t.get("targeting_player"):
                    aggro_note = ", AGGRO_STATUS='TANK_HOLDING_AGGRO_NORMAL (Player is TANK; holding boss aggro is GOOD and NORMAL — NEVER warn about OT!)'"
            else:
                if t.get("targeting_player"):
                    aggro_note = ", AGGRO_STATUS='DPS_OR_HEALER_OT_WARNING (Player is non-tank and enemy is attacking player!)'"
        lines.append(
            f"  - Target: name='{t.get('name', '')}', kind={t.get('kind', 'mob')}, hp={t.get('hp_pct', -1)}%, "
            f"target_of_target='{t.get('target_of_target', '')}', targeting_player={t.get('targeting_player', False)}{aggro_note}"
        )
    else:
        lines.append("  - Target: none")
    if bridge.get("loot_quality", 0) >= 3:
        lines.append(f"  - Recent Loot Event: {bridge.get('loot_label_zh', '')} dropped!")
    mp = bridge.get("mplus") or {}
    if mp.get("active") and int(mp.get("level", 0)) > 0:
        d_note = f", deaths={mp['deaths']}" if int(mp.get("deaths", 0)) > 0 else ""
        lines.append(
            f"  - Mythic+ Keystone (M+): +{mp['level']}, {mp.get('timer_display', '')}{d_note} "
            "(100% EXACT M+ level & timer from WoW ChallengeMode API)"
        )
    return "\n".join(lines)


def build_bridge_state_delta(
    prev_bridge: dict[str, Any] | None,
    curr_bridge: dict[str, Any] | None,
) -> str:
    """Build a concise deterministic Traditional Chinese delta string from prev -> curr WoW Bridge telemetry."""
    if not curr_bridge or not curr_bridge.get("ok") or not prev_bridge or not prev_bridge.get("ok"):
        return ""

    changes: list[str] = []
    cp = curr_bridge.get("player") or {}
    pp = prev_bridge.get("player") or {}
    ct = curr_bridge.get("target") or {}
    pt = prev_bridge.get("target") or {}

    old_zone = str(prev_bridge.get("zone_name") or "").strip()
    new_zone = str(curr_bridge.get("zone_name") or "").strip()
    if old_zone and new_zone and old_zone != new_zone:
        changes.append(f"地區切換：{old_zone} → {new_zone}")

    if cp.get("is_dead") and not pp.get("is_dead"):
        changes.append("主人剛剛陣亡")
    elif not cp.get("is_dead") and pp.get("is_dead"):
        changes.append("主人已復活")
    else:
        old_hp = int(pp.get("hp_pct", -1))
        new_hp = int(cp.get("hp_pct", -1))
        if old_hp >= 0 and new_hp >= 0 and abs(new_hp - old_hp) >= 25:
            if new_hp > old_hp and old_hp <= 45 and new_hp >= 75:
                changes.append(f"主人血量 {old_hp}% → {new_hp}%（已拉返穩）")
            elif new_hp < old_hp and new_hp <= 40:
                changes.append(f"主人血量驟降 {old_hp}% → {new_hp}%")
            else:
                changes.append(f"主人血量 {old_hp}% → {new_hp}%")

    old_tname = str(pt.get("name") or "").strip()
    new_tname = str(ct.get("name") or "").strip()
    new_tkind = str(ct.get("kind") or "")
    old_thp = int(pt.get("hp_pct", -1))
    new_thp = int(ct.get("hp_pct", -1))
    if ct.get("exists") and new_tname and new_tkind in ("boss", "elite", "rare"):
        if new_tname != old_tname:
            hp_note = f" ({new_thp}%)" if new_thp >= 0 else ""
            changes.append(f"新目標：{new_tname}{hp_note}")
        elif old_thp >= 0 and new_thp >= 0:
            if old_thp >= 20 and 0 < new_thp < 20:
                changes.append(f"{new_tname} 血量 {old_thp}% → {new_thp}%（進入斬殺期）")
            elif abs(old_thp - new_thp) >= 30:
                changes.append(f"{new_tname} 血量 {old_thp}% → {new_thp}%")

    old_combat = bool(prev_bridge.get("in_combat", False))
    new_combat = bool(curr_bridge.get("in_combat", False))
    if old_combat and not new_combat and not cp.get("is_dead"):
        changes.append("剛脫離戰鬥")

    old_pdead = int(prev_bridge.get("party_dead_count", 0) or 0)
    new_pdead = int(curr_bridge.get("party_dead_count", 0) or 0)
    if new_pdead > old_pdead and new_pdead > 0:
        changes.append(f"隊友陣亡增至 {new_pdead} 人")

    old_grp = int(prev_bridge.get("group_count", 0) or 0)
    new_grp = int(curr_bridge.get("group_count", 0) or 0)
    if old_grp <= 1 and new_grp >= 2:
        changes.append(f"加入 {new_grp} 人隊伍")

    old_loot = int(prev_bridge.get("loot_quality", 0) or 0)
    new_loot = int(curr_bridge.get("loot_quality", 0) or 0)
    if new_loot >= 3 and new_loot != old_loot and curr_bridge.get("loot_label_zh"):
        changes.append(f"剛剛掉落 {curr_bridge['loot_label_zh']}")

    if not changes:
        return ""
    return "；".join(changes)[:180]


def detect_bridge_fast_trigger(
    prev_bridge: dict[str, Any] | None,
    curr_bridge: dict[str, Any] | None,
    *,
    ot_min_group: int = 3,
) -> tuple[str, str, bool] | None:
    """Detect high-value real-time WoW events in 0.05ms from bridge state deltas for Stage 1 fast-path.

    Returns (event_type, reason, bypass_cooldown) or None.
    """
    if not curr_bridge or not curr_bridge.get("ok"):
        return None
    cp = curr_bridge.get("player") or {}
    ct = curr_bridge.get("target") or {}
    pp = (prev_bridge or {}).get("player") or {}
    pt = (prev_bridge or {}).get("target") or {}
    g_cnt = int(curr_bridge.get("group_count", 0))
    role = str(cp.get("role") or "unknown")

    # 1. Player died / ghost -> HIGHEST PRIORITY: BYPASSES COOLDOWN IMMEDIATELY!
    if cp.get("is_dead") and not pp.get("is_dead"):
        return ("player_death", "主人剛剛角色陣亡／靈魂狀態！", True)

    # 2. Role-aware Aggro / OT detection (strict anti-spam: requires known role, party >= ot_min_group, meaningful mob, and real threat!)
    t_kind = str(ct.get("kind") or "")
    cur_hp = int(cp.get("hp_pct", -1))
    min_grp = max(2, min(40, int(ot_min_group)))
    if g_cnt >= min_grp and curr_bridge.get("in_combat") and ct.get("exists") and t_kind in ("boss", "elite", "rare"):
        tname = ct.get("name") or "目標"
        if role == "tank":
            # Tank inverted logic: losing aggro on a boss/elite/rare to a teammate IS the emergency!
            if ct.get("tank_lost_aggro") and not pt.get("tank_lost_aggro"):
                tot_n = ct.get("target_of_target") or "隊友"
                return ("tank_lost_aggro", f"甩仇恨／隊友 OT：{tname} 轉頭打 {tot_n}，坦克快拉返住！", False)
        elif role == "healer":
            # Healer getting targeted by a boss/elite/rare is genuinely dangerous
            if ct.get("targeting_player") and not pt.get("targeting_player"):
                return ("ot_aggro", f"補師 OT 警告：{tname} 轉頭攻擊主人！", False)
        elif role == "dps":
            # DPS only warns on bosses or when HP has actually dropped (<= 75%) on elite/rare
            if ct.get("targeting_player") and not pt.get("targeting_player"):
                if t_kind == "boss" or (0 < cur_hp <= 75):
                    return ("ot_aggro", f"OT 警告：{tname} 轉頭攻擊主人！", False)

    # 3. Player dropped into low HP danger (<= 30%)
    prev_hp = int(pp.get("hp_pct", 100)) if prev_bridge else 100
    if 0 < cur_hp <= 30 and prev_hp > 35:
        return ("low_hp", f"殘血警告（血量 {cur_hp}%）", False)

    # 4. Engaged a new Boss or Rare mob
    if (
        ct.get("exists")
        and ct.get("kind") in ("boss", "rare")
        and curr_bridge.get("in_combat")
        and (ct.get("name") != pt.get("name") or not (prev_bridge or {}).get("in_combat"))
    ):
        tname = ct.get("name") or ("Boss" if ct.get("kind") == "boss" else "稀有怪")
        return ("boss_engage", f"開戰 {tname}", False)

    # 5. Epic / Legendary loot drop
    cur_loot = int(curr_bridge.get("loot_quality", 0))
    prev_loot = int((prev_bridge or {}).get("loot_quality", 0))
    if cur_loot >= 4 and cur_loot != prev_loot:
        return ("loot_roll", f"獲得{curr_bridge.get('loot_label_zh', '高品裝備')}", False)

    # 6. Teammate died in party/raid
    cur_dead = int(curr_bridge.get("party_dead_count", -1))
    prev_dead = int((prev_bridge or {}).get("party_dead_count", -1))
    if cur_dead > 0 and prev_dead >= 0 and cur_dead > prev_dead:
        return ("party_death", f"隊友陣亡（累計 {cur_dead} 人倒地）", False)

    # 7. Zone transition
    cur_zone = str(curr_bridge.get("zone_name") or "").strip()
    prev_zone = str((prev_bridge or {}).get("zone_name") or "").strip()
    if cur_zone and prev_zone and cur_zone != prev_zone:
        return ("zone_change", f"切換區域：{cur_zone}", False)

    return None


def build_bridge_instant_raw_state(
    bridge: dict[str, Any],
    event_type: str,
    reason: str,
) -> dict[str, Any]:
    """Synthesize a high-signal WoW state + summary directly from Bridge telemetry in <1ms (0 VLM latency!)."""
    p = bridge.get("player") or {}
    t = bridge.get("target") or {}
    zone = str(bridge.get("zone_name") or "").strip()
    g_cnt = int(bridge.get("group_count", 0))
    in_combat = bool(bridge.get("in_combat", False))
    p_name = str(p.get("name") or "主人").strip()
    class_zh = str(p.get("class_zh") or "").strip()
    spec_name = str(p.get("spec_name") or "").strip()
    role_zh = str(p.get("role_zh") or "").strip()
    hp_pct = int(p.get("hp_pct", -1))
    res_pct = int(p.get("resource_pct", -1))
    res_zh = str(p.get("resource_label_zh") or "資源").strip()
    t_name = str(t.get("name") or "").strip()
    t_hp = int(t.get("hp_pct", -1))
    tot_name = str(t.get("target_of_target") or "").strip()

    spec_join = "·".join([x for x in (class_zh, spec_name) if x])
    role_tag = f"（{spec_join}/{role_zh}）" if (spec_join and role_zh) else (f"（{spec_join or role_zh}）" if (spec_join or role_zh) else "")
    zone_tag = f"喺【{zone}】" if zone else ""
    group_tag = f"{g_cnt}人團隊" if g_cnt > 5 else (f"{g_cnt}人隊伍" if g_cnt >= 2 else "單人")
    tgt_tag = f"，目標【{t_name}】" + (f"({t_hp}%)" if t_hp >= 0 else "") if (t.get("exists") and t_name) else ""

    scene_mode = "dead_ghost" if p.get("is_dead") else ("dungeon_raid" if (in_combat and g_cnt >= 2) else ("combat" if in_combat else "open_world_travel"))
    mood_hint = "caring"
    summary = reason
    highlight = reason

    if event_type == "player_death":
        scene_mode = "dead_ghost"
        mood_hint = "caring"
        highlight = "主人角色陣亡"
        summary = f"主人「{p_name}」{role_tag}{zone_tag}（{group_tag}）啱啱角色陣亡變咗靈魂{tgt_tag}！"
    elif event_type == "tank_lost_aggro":
        mood_hint = "excited"
        tot_label = f"隊友「{tot_name}」" if (tot_name and tot_name != "隊友") else "隊友"
        highlight = f"甩仇恨／隊友OT（{tot_name or '隊友'}）"
        summary = f"甩仇恨／隊友OT！主人係坦克{role_tag}{zone_tag}（{group_tag}），但敵人【{t_name or 'Boss'}】轉頭打緊{tot_label}，要快啲嘲諷拉返住！"
    elif event_type == "ot_aggro":
        mood_hint = "excited"
        highlight = f"輸出/治療 OT 警告（{t_name or '敵人'}）"
        hp_part = f"（現時血量 {hp_pct}%）" if hp_pct >= 0 else ""
        summary = f"OT 警告！主人{role_tag}{zone_tag}（{group_tag}）戰鬥中，敵人【{t_name or '目標'}】轉頭攻擊主人{hp_part}！"
    elif event_type == "low_hp":
        mood_hint = "caring"
        highlight = f"主人殘血警告（{hp_pct}%）"
        res_part = f"、{res_zh} {res_pct}%" if res_pct >= 0 else ""
        summary = f"殘血警告！主人「{p_name}」{role_tag}{zone_tag}（{group_tag}）血量跌到 {hp_pct}%{res_part}{tgt_tag}！"
    elif event_type == "boss_engage":
        mood_hint = "excited"
        highlight = f"開戰 {t_name or 'Boss'}"
        summary = f"開戰啦！主人{role_tag}同{group_tag}{zone_tag}正式開打【{t_name or 'Boss'}】！"
    elif event_type == "loot_roll":
        mood_hint = "happy"
        loot_zh = str(bridge.get("loot_label_zh") or "高品裝備")
        highlight = f"掉落{loot_zh}"
        summary = f"出好嘢啦！主人{zone_tag}（{group_tag}）掉落咗{loot_zh}！"
    elif event_type == "party_death":
        mood_hint = "caring"
        p_dead = int(bridge.get("party_dead_count", 1))
        highlight = f"隊友陣亡（累計 {p_dead} 人）"
        summary = f"隊友倒地！主人{zone_tag}（{group_tag}）戰鬥中已經有 {p_dead} 位隊友陣亡{tgt_tag}！"
    elif event_type == "zone_change":
        scene_mode = "open_world_travel"
        mood_hint = "curious"
        highlight = f"前往 {zone}"
        summary = f"主人「{p_name}」{role_tag}啱啱切換去咗新區域【{zone}】（{group_tag}）！"

    return {
        "scene_mode": scene_mode,
        "zone_name": zone,
        "group_mode": str(bridge.get("group_mode") or "solo"),
        "highlight_event": highlight,
        "summary": summary[:220],
        "mood_hint": mood_hint,
        "should_react": True,
        "keywords": [event_type],
    }
