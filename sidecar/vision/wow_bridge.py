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
) -> int:
    """Decode exact 0..100% from a Retail 12.0 Secret-Value compliant pure-black-backdrop StatusBar."""
    h, w = raw_bgr.shape[:2]
    px_scale_x = cell_w / 4.0
    px_scale_y = cell_h / 4.0
    bar_w = max(20, int(round(100.0 * px_scale_x)))
    bar_y_center = int(round(oy + (8.0 + bar_index * 2.0 + 1.0) * px_scale_y))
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


def decode_wow_bridge(raw_bgr: np.ndarray | None) -> dict[str, Any] | None:
    """Detect and decode GeminiPetBridge pixel telemetry from the top-left corner of a lossless frame (~0.05ms).

    Returns a verified telemetry dict if the Magic Header + XOR Checksum match, otherwise None.
    """
    if raw_bgr is None or raw_bgr.ndim != 3:
        return None
    h, w = raw_bgr.shape[:2]
    if w < 200 or h < 24:
        return None

    # 1. Scan top-left corner (96x96 handles fullscreen AND windowed mode with title bar)
    scan_h = min(h, 96)
    scan_w = min(w, 96)
    roi = raw_bgr[:scan_h, :scan_w]
    b_ch = roi[:, :, 0]
    g_ch = roi[:, :, 1]
    r_ch = roi[:, :, 2]

    # Magic A: Magenta (R>=235, G<=20, B>=235)
    mag_mask = (r_ch >= 235) & (g_ch <= 20) & (b_ch >= 235)
    mag_ys, mag_xs = np.where(mag_mask)
    if mag_ys.size < 4:
        return None

    # Find the top-leftmost Magenta block that is immediately followed on the right by Cyan (R<=20, G>=235, B>=235)
    ox_i = int(np.min(mag_xs))
    # Restrict to rows where ox_i is Magenta
    col_mag_ys = np.where(mag_mask[:, ox_i])[0]
    if col_mag_ys.size < 2:
        return None
    oy_i = int(col_mag_ys[0])

    # Measure exact Magenta run width & height to auto-calibrate physical cell size (DPI/scale immune!)
    row_slice = mag_mask[oy_i, ox_i:]
    non_mag = np.where(~row_slice)[0]
    if non_mag.size == 0:
        return None
    mag_w = int(non_mag[0])
    if mag_w < 2 or mag_w > 16:
        return None

    col_slice = mag_mask[oy_i:, ox_i]
    non_mag_y = np.where(~col_slice)[0]
    mag_h = int(non_mag_y[0]) if non_mag_y.size > 0 else mag_w
    if mag_h < 2 or mag_h > 16:
        return None

    # Verify Magic B (Cyan) immediately right of Magic A
    cy_mid = min(scan_h - 1, oy_i + mag_h // 2)
    cyan_x0 = ox_i + mag_w
    if cyan_x0 + 2 >= w:
        return None
    full_row = raw_bgr[oy_i + mag_h // 2, cyan_x0 : min(w, cyan_x0 + 24)]
    cyan_mask = (full_row[:, 2] <= 20) & (full_row[:, 1] >= 235) & (full_row[:, 0] >= 235)
    if not np.any(cyan_mask[:3]):
        return None
    first_cyan = int(np.where(cyan_mask)[0][0])
    after_cyan = np.where(~cyan_mask[first_cyan:])[0]
    cyan_w = int(after_cyan[0]) if after_cyan.size > 0 else mag_w
    if cyan_w < 2 or cyan_w > 16:
        return None

    # Average Magic A + B width for subpixel-accurate cell stride
    cell_w = 0.5 * (float(mag_w) + float(cyan_w))
    cell_h = float(mag_h)
    ox = float(ox_i)
    oy = float(oy_i)

    # 2. Read Row 0 cells 2..7 and validate XOR Checksum
    cells_0: list[tuple[int, int, int]] = []
    for ci in range(2, 8):
        rgb = _sample_cell_rgb(raw_bgr, ox, oy, ci, 0, cell_w, cell_h)
        if rgb is None:
            return None
        cells_0.append(rgb)

    (c2r, c2g, c2b) = cells_0[0]
    (c3r, c3g, c3b) = cells_0[1]
    (c4r, c4g, c4b) = cells_0[2]
    (c5r, c5g, c5b) = cells_0[3]
    (c6r, c6g, c6b) = cells_0[4]
    (c7r, c7g, c7b) = cells_0[5]

    if c2r != 1:
        return None  # Unsupported protocol version

    header_bytes = [
        c2r, c2g, c2b,
        c3r, c3g, c3b,
        c4r, c4g, c4b,
        c5r, c5g, c5b,
        c6r, c6g, c6b,
        c7r, c7g,
    ]
    crc_calc = 0
    for val in header_bytes:
        crc_calc ^= val
    if crc_calc != c7b:
        return None  # Checksum mismatch -> reject!

    # 3. Unpack Row 0 flags & numeric telemetry
    flags1 = c2g
    in_combat = bool(flags1 & 1)
    is_dead = bool(flags1 & 2)
    is_mounted = bool(flags1 & 4)
    is_afk = bool(flags1 & 8)
    is_casting = bool(flags1 & 16)
    pet_exists = bool(flags1 & 32)
    target_exists = bool(flags1 & 64)
    target_is_ot = bool(flags1 & 128)

    flags2 = c2b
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

    # Secret-value aware percentages: if 255, seamlessly read Row 2 native Blizzard StatusBars!
    used_statusbar_fallback = False
    player_hp_pct = c3g
    if player_hp_pct == 255:
        player_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 0, cell_w, cell_h)
        used_statusbar_fallback = True
    elif player_hp_pct > 100:
        player_hp_pct = -1

    player_res_pct = c3b
    if player_res_pct == 255:
        player_res_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 1, cell_w, cell_h)
        used_statusbar_fallback = True
    elif player_res_pct > 100:
        player_res_pct = -1

    pet_hp_pct = c4r
    if not pet_exists or pet_hp_pct == 254:
        pet_hp_pct = -1
    elif pet_hp_pct == 255:
        pet_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 3, cell_w, cell_h)
        used_statusbar_fallback = True
    elif pet_hp_pct > 100:
        pet_hp_pct = -1

    target_hp_pct = c4g
    if not target_exists or target_hp_pct == 254:
        target_hp_pct = -1
    elif target_hp_pct == 255:
        target_hp_pct = _read_native_status_bar_pct(raw_bgr, ox, oy, 2, cell_w, cell_h)
        used_statusbar_fallback = True
    elif target_hp_pct > 100:
        target_hp_pct = -1

    party_dead_count = -1 if c4b == 255 else min(40, c4b)
    party_low_hp_count = -1 if c5r == 255 else min(40, c5r)
    player_level = c5g
    loot_quality = c5b if c5b in _LOOT_QUALITY_MAP else 0

    res_value_int = -1
    if c6r < 255 and not (c6r == 255 and c6g == 255):
        res_value_int = c6r * 256 + c6g

    utf8_len = min(144, c6b)
    wow_flavor = _FLAVOR_MAP.get(c7r, "forever")
    heartbeat = c7g

    # 4. Decode Row 1 UTF-8 payload (zone\tplayer\ttarget\ttot) with XOR + SUM checksum
    zone_name = ""
    player_name = ""
    target_name = ""
    tot_name = ""
    utf8_ok = False
    if utf8_len > 0:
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

    return {
        "ok": True,
        "source": "addon_bridge",
        "protocol_version": 1,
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
        "player": {
            "name": player_name,
            "level": player_level,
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
        },
    }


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
    lines.append(
        f"  - Player: name='{p.get('name', '')}', lv={p.get('level', 0)}, hp={p.get('hp_pct', -1)}%, "
        f"{p.get('resource_label_zh', '資源')}={p.get('resource_pct', -1)}% ({p.get('resource_value', '')}), "
        f"in_combat={bridge.get('in_combat', False)}, status={p.get('status', 'normal')}"
    )
    if pet.get("present"):
        lines.append(f"  - Pet: present=true, hp={pet.get('hp_pct', -1)}%, status={pet.get('status', 'normal')}")
    else:
        lines.append("  - Pet: present=false")
    if t.get("exists"):
        lines.append(
            f"  - Target: name='{t.get('name', '')}', kind={t.get('kind', 'mob')}, hp={t.get('hp_pct', -1)}%, "
            f"target_of_target='{t.get('target_of_target', '')}', targeting_player_OT={t.get('targeting_player', False)}"
        )
    else:
        lines.append("  - Target: none")
    if bridge.get("loot_quality", 0) >= 3:
        lines.append(f"  - Recent Loot Event: {bridge.get('loot_label_zh', '')} dropped!")
    return "\n".join(lines)


def detect_bridge_fast_trigger(
    prev_bridge: dict[str, Any] | None,
    curr_bridge: dict[str, Any] | None,
) -> tuple[str, str] | None:
    """Detect high-value real-time WoW events in 0.05ms from bridge state deltas for Stage 1 fast-path."""
    if not curr_bridge or not curr_bridge.get("ok"):
        return None
    cp = curr_bridge.get("player") or {}
    ct = curr_bridge.get("target") or {}
    pp = (prev_bridge or {}).get("player") or {}
    pt = (prev_bridge or {}).get("target") or {}

    # 1. Player died / ghost
    if cp.get("is_dead") and not pp.get("is_dead"):
        return ("dead_ghost", "角色陣亡／靈魂狀態")

    # 2. Sudden OT aggro on hostile boss/elite/mob
    if ct.get("targeting_player") and not pt.get("targeting_player") and int(curr_bridge.get("group_count", 0)) >= 2:
        tname = ct.get("name") or "目標"
        return ("low_hp", f"OT 警告：{tname} 轉頭攻擊主人")

    # 3. Player dropped into low HP danger (<= 30%)
    cur_hp = int(cp.get("hp_pct", -1))
    prev_hp = int(pp.get("hp_pct", 100)) if prev_bridge else 100
    if 0 < cur_hp <= 30 and prev_hp > 35:
        return ("low_hp", f"殘血警告（血量 {cur_hp}%）")

    # 4. Engaged a new Boss or Rare mob
    if (
        ct.get("exists")
        and ct.get("kind") in ("boss", "rare")
        and curr_bridge.get("in_combat")
        and (ct.get("name") != pt.get("name") or not (prev_bridge or {}).get("in_combat"))
    ):
        tname = ct.get("name") or ("Boss" if ct.get("kind") == "boss" else "稀有怪")
        return ("boss_engage", f"開戰 {tname}")

    # 5. Rare / Epic / Legendary loot drop
    cur_loot = int(curr_bridge.get("loot_quality", 0))
    prev_loot = int((prev_bridge or {}).get("loot_quality", 0))
    if cur_loot >= 4 and cur_loot != prev_loot:
        return ("loot_roll", f"獲得{curr_bridge.get('loot_label_zh', '高品裝備')}")

    # 6. Teammate died in party/raid
    cur_dead = int(curr_bridge.get("party_dead_count", -1))
    prev_dead = int((prev_bridge or {}).get("party_dead_count", -1))
    if cur_dead > 0 and prev_dead >= 0 and cur_dead > prev_dead:
        return ("dead_ghost", f"隊友陣亡（累計 {cur_dead} 人倒地）")

    # 7. Zone transition
    cur_zone = str(curr_bridge.get("zone_name") or "").strip()
    prev_zone = str((prev_bridge or {}).get("zone_name") or "").strip()
    if cur_zone and prev_zone and cur_zone != prev_zone:
        return ("zone_change", f"切換區域：{cur_zone}")

    return None
