"""GeminiPetBridge v3 binary telemetry decoder with diagnostics.

Public API: decode_wow_bridge_with_diag, decode_wow_bridge.
Invariant: Exact byte packing, checksum validation, and Lua 1:1 field mapping preserved verbatim.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np

from vision.wow.bridge_constants import (
    _CLASS_MAP,
    _FLAVOR_MAP,
    _GROUP_MODE_MAP,
    _LOOT_QUALITY_MAP,
    _RESOURCE_TYPE_MAP,
    _ROLE_MAP,
    _TARGET_KIND_MAP,
)
from vision.wow.bridge_pixels import (
    _find_bridge_header,
    _read_binary_bytes_row,
    _read_native_status_bar_pct,
    _sample_cell_rgb,
)

logger = logging.getLogger("vision.wow_bridge")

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
