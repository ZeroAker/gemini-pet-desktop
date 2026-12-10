from __future__ import annotations

import base64
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text

logger = logging.getLogger("vision.wow")

WOW_VERSIONS = ("forever", "retail")

WOW_ROI_SLOTS: dict[str, dict[str, Any]] = {
    "PLAYER": {
        "label": "PLAYER",
        "zh": "操作角色 (自己血條/名)",
        "color_bgr": (120, 230, 80),
        "color_hex": "#50e678",
    },
    "TARGET": {
        "label": "TARGET",
        "zh": "目標 (敵人/Boss/NPC)",
        "color_bgr": (95, 95, 255),
        "color_hex": "#ff5f5f",
    },
    "ZONE": {
        "label": "ZONE",
        "zh": "區域/小地圖標題",
        "color_bgr": (245, 215, 75),
        "color_hex": "#4bd7f5",
    },
    "DPS": {
        "label": "DPS",
        "zh": "輸出/治療統計 (Details)",
        "color_bgr": (70, 175, 255),
        "color_hex": "#ffaf46",
    },
    "PARTY": {
        "label": "PARTY",
        "zh": "隊伍/團隊框架",
        "color_bgr": (235, 130, 200),
        "color_hex": "#c882eb",
    },
    "ALERT": {
        "label": "ALERT",
        "zh": "拾取/警報/對話區",
        "color_bgr": (70, 235, 245),
        "color_hex": "#f5eb46",
    },
}

WOW_SCENE_MODES = [
    "combat",
    "dungeon_raid",
    "city_idle",
    "open_world_travel",
    "auction_house",
    "dead_ghost",
    "loot_roll",
    "menu_bag",
    "loading_or_charselect",
    "other",
]

WOW_SCENE_MODE_LABELS: dict[str, str] = {
    "combat": "戰鬥中",
    "dungeon_raid": "副本／團本",
    "city_idle": "主城掛機／整備",
    "open_world_travel": "野外探索／趕路",
    "auction_house": "拍賣場",
    "dead_ghost": "陣亡／靈魂跑屍",
    "loot_roll": "拾取／需求貪婪",
    "menu_bag": "介面／背包天賦",
    "loading_or_charselect": "載入／選角畫面",
    "other": "其他",
}

WOW_PLAYER_STATUSES = [
    "normal",
    "low_hp",
    "casting",
    "dead_ghost",
    "drinking_eating",
    "mounted",
    "afk_idle",
    "unknown",
]

WOW_TARGET_KINDS = [
    "boss",
    "elite",
    "rare",
    "mob",
    "friendly_npc",
    "player",
    "none",
]

WOW_GROUP_MODES = ["solo", "party_5", "raid", "unknown"]

WOW_MOOD_HINTS = ["idle", "happy", "caring", "thinking", "excited", "surprised", "teasing"]


def detect_wow_version(process_name: str, exe_path: str = "", window_title: str = "") -> str | None:
    proc = (process_name or "").strip().lower()
    path_low = (exe_path or "").strip().lower().replace("/", "\\")
    title_low = (window_title or "").strip().lower()
    if proc not in ("wow.exe", "wowclassic.exe", "wowb.exe", "wowt.exe"):
        return None
    if proc == "wowclassic.exe" or "_forever_" in path_low or "_classic" in path_low or "classic" in title_low:
        return "forever"
    return "retail"


def _clamp_roi_box(raw: Any) -> list[int] | None:
    if isinstance(raw, dict):
        vals = [raw.get("x1"), raw.get("y1"), raw.get("x2"), raw.get("y2")]
    elif isinstance(raw, (list, tuple)) and len(raw) == 4:
        vals = list(raw)
    else:
        return None
    try:
        x1, y1, x2, y2 = [int(round(float(v))) for v in vals]
    except (TypeError, ValueError):
        return None
    x1 = max(0, min(999, x1))
    y1 = max(0, min(999, y1))
    x2 = max(1, min(1000, x2))
    y2 = max(1, min(1000, y2))
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    if (x2 - x1) < 8 or (y2 - y1) < 8:
        return None
    return [x1, y1, x2, y2]


def get_default_wow_profile() -> dict[str, Any]:
    return {
        "enabled": True,
        "use_hud_strip": True,
        "use_few_shot": True,
        "max_few_shot": 2,
        "characters": [],
        "rois": {
            "forever": {},
            "retail": {},
        },
    }


def sanitize_wow_profile(raw: Any) -> dict[str, Any]:
    base = get_default_wow_profile()
    if not isinstance(raw, dict):
        return base

    enabled = bool(raw.get("enabled", True))
    use_hud_strip = bool(raw.get("use_hud_strip", True))
    use_few_shot = bool(raw.get("use_few_shot", True))
    try:
        max_few_shot = max(0, min(3, int(raw.get("max_few_shot", 2))))
    except (TypeError, ValueError):
        max_few_shot = 2

    characters: list[dict[str, str]] = []
    seen_chars: set[tuple[str, str]] = set()
    raw_chars = raw.get("characters")
    if isinstance(raw_chars, list):
        for item in raw_chars[:30]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:40]
            if not name:
                continue
            char_class = str(item.get("class") or item.get("char_class") or "").strip()[:24]
            role = str(item.get("role") or "").strip()[:16]
            version = str(item.get("version") or "all").strip().lower()
            if version not in ("forever", "retail", "all"):
                version = "all"
            key = (name.lower(), version)
            if key in seen_chars:
                continue
            seen_chars.add(key)
            characters.append(
                {
                    "name": name,
                    "class": char_class,
                    "role": role,
                    "version": version,
                }
            )

    rois: dict[str, dict[str, list[int]]] = {"forever": {}, "retail": {}}
    raw_rois = raw.get("rois")
    if isinstance(raw_rois, dict):
        for ver in WOW_VERSIONS:
            ver_map = raw_rois.get(ver)
            if not isinstance(ver_map, dict):
                continue
            cleaned_ver: dict[str, list[int]] = {}
            for slot_key in WOW_ROI_SLOTS:
                box = _clamp_roi_box(ver_map.get(slot_key))
                if box is not None:
                    cleaned_ver[slot_key] = box
            rois[ver] = cleaned_ver

    return {
        "enabled": enabled,
        "use_hud_strip": use_hud_strip,
        "use_few_shot": use_few_shot,
        "max_few_shot": max_few_shot,
        "characters": characters,
        "rois": rois,
    }


def sanitize_wow_structured_state(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    scene_mode = str(src.get("scene_mode") or "other").strip().lower()
    if scene_mode not in WOW_SCENE_MODES:
        scene_mode = "other"

    zone_name = redact_sensitive_text(str(src.get("zone_name") or "")).strip()[:60]
    if zone_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        zone_name = ""

    ps = src.get("player_self") if isinstance(src.get("player_self"), dict) else {}
    ps_name = redact_sensitive_text(str(ps.get("name") or "")).strip()[:40]
    if ps_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        ps_name = ""

    def _safe_pct(val: Any) -> int:
        try:
            n = int(round(float(val)))
            if 0 <= n <= 100:
                return n
        except (TypeError, ValueError):
            pass
        return -1

    ps_hp = _safe_pct(ps.get("hp_pct"))
    ps_res = _safe_pct(ps.get("resource_pct"))
    ps_status = str(ps.get("status") or "unknown").strip().lower()
    if ps_status not in WOW_PLAYER_STATUSES:
        ps_status = "unknown"

    te = src.get("target_entity") if isinstance(src.get("target_entity"), dict) else {}
    te_name = redact_sensitive_text(str(te.get("name") or "")).strip()[:50]
    if te_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        te_name = ""
    te_kind = str(te.get("kind") or ("none" if not te_name else "mob")).strip().lower()
    if te_kind not in WOW_TARGET_KINDS:
        te_kind = "none" if not te_name else "mob"
    if not te_name:
        te_kind = "none"
    te_hp = _safe_pct(te.get("hp_pct")) if te_name else -1

    group_mode = str(src.get("group_mode") or "unknown").strip().lower()
    if group_mode not in WOW_GROUP_MODES:
        group_mode = "unknown"

    party_count = -1
    try:
        pc_raw = src.get("party_count")
        if pc_raw is not None:
            pc_int = int(round(float(pc_raw)))
            if 0 <= pc_int <= 40:
                party_count = pc_int
    except (TypeError, ValueError):
        party_count = -1

    highlight_event = redact_sensitive_text(str(src.get("highlight_event") or "")).strip()[:120]
    summary = redact_sensitive_text(str(src.get("summary") or "")).strip()[:220]
    mood_hint = str(src.get("mood_hint") or "thinking").strip().lower()
    if mood_hint not in WOW_MOOD_HINTS:
        mood_hint = "thinking"

    raw_kw = src.get("keywords")
    keywords: list[str] = []
    if isinstance(raw_kw, list):
        for k in raw_kw[:6]:
            if isinstance(k, str) and k.strip():
                clean_k = redact_sensitive_text(k).strip().lower()[:32]
                if clean_k and clean_k not in keywords:
                    keywords.append(clean_k)

    result: dict[str, Any] = {
        "scene_mode": scene_mode,
        "zone_name": zone_name,
        "player_self": {
            "name": ps_name,
            "hp_pct": ps_hp,
            "resource_pct": ps_res,
            "status": ps_status,
        },
        "target_entity": {
            "name": te_name,
            "kind": te_kind,
            "hp_pct": te_hp,
        },
        "group_mode": group_mode,
        "party_count": party_count,
        "highlight_event": highlight_event,
        "summary": summary,
        "mood_hint": mood_hint,
        "keywords": keywords,
    }
    if "should_react" in src:
        result["should_react"] = bool(src.get("should_react"))
    return result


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


def detect_wow_party_blocks(
    raw_bgr: np.ndarray,
    party_box: list[int] | None,
) -> dict[str, Any]:
    """Count colored unit-frame blocks in [PARTY] via scale-invariant 2D projection grid analysis (~2-5ms).

    Handles 720p..4K identically by normalizing the ROI crop to max_side<=240px, separating rows even over
    bright AoE spells, splitting aggro-fused party rows, finding 1px column dividers for 10/20/40-man raids,
    recovering partial trailing rows (e.g. 6-man / 11-man), and rejecting dark/irregular 3D terrain when solo.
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

    # Flat bright / class-colored UI pixels (rejects dark Felwood/dungeon terrain v ~ 25..48)
    ui_mask = ((s_ch >= 28) & (v_ch >= 56)) | ((s_ch < 28) & (v_ch >= 145))
    ui_clean = cv2.morphologyEx(ui_mask.astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((3, 3), dtype=np.uint8)) > 0

    # 2. Locate dominant active X-band containing party/raid frame column(s)
    col_cov = np.mean(ui_clean, axis=0)
    active_xs = np.where(col_cov >= 0.06)[0]
    if active_xs.size < 18:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}

    x_spans: list[tuple[int, int]] = []
    s0 = prev = int(active_xs[0])
    for x in active_xs[1:]:
        xi = int(x)
        if xi - prev <= 12:
            prev = xi
        else:
            x_spans.append((s0, prev))
            s0 = prev = xi
    x_spans.append((s0, prev))
    best_x = max(x_spans, key=lambda sp: int(np.sum(ui_clean[:, sp[0] : sp[1] + 1])))
    ax1, ax2 = best_x[0], best_x[1] + 1
    sw = ax2 - ax1
    if sw < 20:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}

    sub = work[:, ax1:ax2]
    sub_v = v_ch[:, ax1:ax2]
    sub_ui = ui_clean[:, ax1:ax2]

    # 3. Primary Y-axis row detection (separates rows cleanly even over bright AoE spell glow)
    row_dark = np.mean(sub_v < 55, axis=1)
    row_ui = np.mean(sub_ui, axis=1)
    raw_rows = _find_1d_runs((row_dark < 0.42) & (row_ui >= 0.50))

    # Drop genuine tiny edge slivers (e.g. 5-6px floating nameplate peeking at the top edge)
    min_row_h = max(10, int(round(ch * 0.048)))
    rows = [(y0, y1) for (y0, y1) in raw_rows if (y1 - y0 + 1) >= min_row_h]
    if not rows:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}

    work_i16 = work.astype(np.int16)
    full_dx = np.zeros((ch, cw), dtype=np.int16)
    full_dx[:, 1:] = np.max(np.abs(work_i16[:, 1:, :] - work_i16[:, :-1, :]), axis=2)

    bgr_i16 = work_i16[:, ax1:ax2, :]
    dy_diff = np.zeros((ch, sw), dtype=np.int16)
    dy_diff[1:, :] = np.max(np.abs(bgr_i16[1:, :, :] - bgr_i16[:-1, :, :]), axis=2)
    row_dy = np.mean(dy_diff >= 26, axis=1)
    row_gap_score = row_dark + 0.55 * row_dy + 0.50 * (1.0 - row_ui)

    # Split vertically-fused bands (e.g. orange aggro border bridging adjacent party bars)
    base_h = float(min(y1 - y0 + 1 for (y0, y1) in rows))
    split_rows: list[tuple[int, int]] = []
    for y0, y1 in rows:
        rh = y1 - y0 + 1
        mult = int(round(rh / max(10.0, base_h)))
        # Fallback when ALL rows in a 1-column stack fused into a single tall block
        if mult < 2 and len(rows) == 1 and sw > 0 and (rh / float(sw)) > 0.72:
            best_k_cuts: list[int] | None = None
            best_k_score = 0.0
            for k_try in range(2, 6):
                est_h = rh / float(k_try)
                if est_h < min_row_h or (sw / est_h) > 5.5:
                    continue
                cuts = [y0]
                scores_k: list[float] = []
                ok_k = True
                for m in range(1, k_try):
                    ty = y0 + int(round(rh * m / float(k_try)))
                    lo = max(cuts[-1] + 8, ty - max(4, int(round(est_h * 0.25))))
                    hi = min(y1 - 8, ty + max(4, int(round(est_h * 0.25))))
                    if lo > hi:
                        ok_k = False
                        break
                    win = row_gap_score[lo : hi + 1]
                    by = lo + int(np.argmax(win))
                    pk = float(win[by - lo])
                    if pk < 0.35:
                        ok_k = False
                        break
                    scores_k.append(pk)
                    cuts.append(by)
                cuts.append(y1)
                if ok_k and scores_k:
                    sc = float(np.mean(scores_k))
                    if sc > best_k_score:
                        best_k_score = sc
                        best_k_cuts = cuts
            if best_k_cuts is not None:
                for i in range(len(best_k_cuts) - 1):
                    sy0 = best_k_cuts[i] + (1 if i > 0 else 0)
                    sy1 = best_k_cuts[i + 1] - (1 if i < len(best_k_cuts) - 2 else 0)
                    if sy1 - sy0 + 1 >= min_row_h:
                        split_rows.append((sy0, sy1))
                continue

        if mult >= 2 and rh >= base_h * 1.72:
            cuts = [y0]
            valid_cuts = True
            for k in range(1, mult):
                ty = y0 + int(round(rh * k / float(mult)))
                lo = max(cuts[-1] + 8, ty - max(4, int(round(base_h * 0.28))))
                hi = min(y1 - 8, ty + max(4, int(round(base_h * 0.28))))
                if lo > hi:
                    valid_cuts = False
                    break
                win = row_gap_score[lo : hi + 1]
                by = lo + int(np.argmax(win))
                if float(win[by - lo]) < 0.30:
                    valid_cuts = False
                    break
                cuts.append(by)
            cuts.append(y1)
            if valid_cuts:
                for i in range(len(cuts) - 1):
                    sy0 = cuts[i] + (1 if i > 0 else 0)
                    sy1 = cuts[i + 1] - (1 if i < len(cuts) - 2 else 0)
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
    if not rows:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}

    med_rh = float(np.median([y1 - y0 + 1 for (y0, y1) in rows]))

    # 4. X-axis uniform column divider detection across row interiors
    row_mask_y = np.zeros(ch, dtype=bool)
    for y0, y1 in rows:
        t0 = min(y1, y0 + 2)
        t1 = max(t0 + 1, y1 - 2)
        row_mask_y[t0 : t1 + 1] = True

    dx_diff = full_dx[:, ax1:ax2]
    col_edge = np.mean(dx_diff[row_mask_y, :] >= 24, axis=0)
    col_dark = np.mean(sub_v[row_mask_y, :] < 45, axis=0)
    col_sep_score = col_edge + 0.50 * col_dark

    best_cols: list[tuple[int, int]] = [(0, sw - 1)]
    best_c_score = 0.0
    for c_cand in range(2, 9):
        col_w = sw / float(c_cand)
        if col_w < 18.0:
            break
        aspect = col_w / max(8.0, med_rh)
        if aspect < 0.95 or aspect > 6.5:
            continue
        div_scores: list[float] = []
        cuts = [0]
        ok = True
        tol = max(2, int(round(col_w * 0.12)))
        for k in range(1, c_cand):
            ideal_x = int(round(k * col_w))
            lo = max(cuts[-1] + 10, ideal_x - tol)
            hi = min(sw - 10, ideal_x + tol)
            if lo > hi:
                ok = False
                break
            win = col_sep_score[lo : hi + 1]
            pk_idx = int(np.argmax(win))
            pk_x = lo + pk_idx
            pk_val = float(win[pk_idx])
            left_bg = float(np.median(col_sep_score[max(0, pk_x - 6) : max(1, pk_x - 2)]))
            right_bg = float(np.median(col_sep_score[min(sw - 1, pk_x + 3) : min(sw, pk_x + 7)]))
            prominence = pk_val - 0.5 * (left_bg + right_bg)
            if pk_val < 0.36 or prominence < 0.15:
                ok = False
                break
            div_scores.append(prominence)
            cuts.append(pk_x)
        cuts.append(sw - 1)
        if ok and div_scores:
            score = float(np.mean(div_scores)) * 0.6 + float(np.min(div_scores)) * 0.4
            if score > best_c_score:
                best_c_score = score
                best_cols = [(cuts[i], cuts[i + 1]) for i in range(c_cand)]

    # 4b. For 1-column stacks (party 2..5), verify crisp straight rectangular frame borders
    # (kills 3D spell clouds, glowing AoE circles, and irregular terrain patches when solo)
    if len(best_cols) == 1:
        rows = [(y0, y1) for (y0, y1) in rows if 1.25 <= (sw / max(1.0, float(y1 - y0 + 1))) <= 6.5]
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

        if rows:
            act_y = np.zeros(ch, dtype=bool)
            for y0, y1 in rows:
                act_y[y0 : y1 + 1] = True
            l_edge = float(np.max(np.mean(full_dx[act_y, max(1, ax1 - 2) : min(cw, ax1 + 3)] >= 26, axis=0))) if ax1 > 0 else 0.0
            r_edge = float(np.max(np.mean(full_dx[act_y, max(1, ax2 - 3) : min(cw, ax2 + 2)] >= 26, axis=0))) if ax2 < cw else 0.0
            if r_edge == 0.0 and ax2 >= cw - 1 and cw >= 4:
                r_edge = float(np.max(np.mean(full_dx[act_y, cw - 3 : cw] >= 26, axis=0)))
            lefts: list[int] = []
            rights: list[int] = []
            for y in np.where(act_y)[0]:
                rx = np.where(sub_ui[y])[0]
                if rx.size > 0:
                    lefts.append(int(rx[0]))
                    rights.append(int(rx[-1]))
            std_l = float(np.std(lefts)) if lefts else 99.0
            std_r = float(np.std(rights)) if rights else 99.0
            mean_act_ui = float(np.mean(row_ui[act_y]))
            if max(l_edge, r_edge) < 0.45 or min(std_l, std_r) > 5.0 or mean_act_ui < 0.70:
                return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}

    # 5. Partial-row recovery for multi-column raids (e.g. 6-man = 5+1, 11-man = 5+5+1)
    if len(best_cols) >= 2 and rows:
        covered_y = np.zeros(ch, dtype=bool)
        for y0, y1 in rows:
            covered_y[max(0, y0 - 2) : min(ch, y1 + 3)] = True
        any_col_line = np.zeros(ch, dtype=bool)
        for cx0, cx1 in best_cols:
            ix0 = min(cx1, cx0 + 2)
            ix1 = max(ix0 + 1, cx1 - 1)
            any_col_line |= (
                (~covered_y)
                & (np.mean(sub_v[:, ix0 : ix1 + 1] < 55, axis=1) < 0.38)
                & (np.mean(sub_ui[:, ix0 : ix1 + 1], axis=1) >= 0.55)
            )
        for ey0, ey1 in _find_1d_runs(any_col_line):
            eh = ey1 - ey0 + 1
            if 0.65 * med_rh <= eh <= 1.45 * med_rh:
                rows.append((ey0, ey1))
        rows.sort(key=lambda r: r[0])

    # 6. Per-cell occupancy classification (occupied unit frame vs empty slot / 3D terrain)
    blocks_orig: list[tuple[int, int, int, int]] = []
    occupied_coords: list[tuple[int, int]] = []
    for ri, (y0, y1) in enumerate(rows):
        for ci, (x0, x1) in enumerate(best_cols):
            ix0 = min(x1, x0 + 2)
            ix1 = max(ix0 + 1, x1 - 1)
            iy0 = min(y1, y0 + 1)
            iy1 = max(iy0 + 1, y1 - 1)
            cell_v = sub_v[iy0 : iy1 + 1, ix0 : ix1 + 1]
            cell_ui = sub_ui[iy0 : iy1 + 1, ix0 : ix1 + 1]
            cell_bgr = sub[iy0 : iy1 + 1, ix0 : ix1 + 1]
            if cell_v.size == 0:
                continue

            if float(np.mean(cell_ui)) < 0.30 or float(np.mean(cell_v)) < 52.0 or float(np.percentile(cell_v, 75)) < 68.0:
                continue

            # Real WoW HP bars have flat horizontal color uniformity inside their upper body
            hp_h = max(3, int(round(cell_bgr.shape[0] * 0.65)))
            hp_bgr = cell_bgr[:hp_h, :].astype(np.int16)
            if hp_bgr.shape[1] >= 4:
                h_diff = np.max(np.abs(hp_bgr[:, 1:, :] - hp_bgr[:, :-1, :]), axis=2)
                if float(np.mean(h_diff <= 16)) < 0.40:
                    continue

            mean_v = float(np.mean(cell_v))
            edge_ok = False
            if y0 >= 2 and abs(mean_v - float(np.mean(sub_v[max(0, y0 - 2) : y0, ix0 : ix1 + 1]))) >= 16.0:
                edge_ok = True
            if not edge_ok and y1 + 2 < ch and abs(mean_v - float(np.mean(sub_v[y1 + 1 : min(ch, y1 + 3), ix0 : ix1 + 1]))) >= 16.0:
                edge_ok = True
            if not edge_ok:
                top_dy = float(np.mean(dy_diff[max(1, y0) : min(ch, y0 + 2), ix0 : ix1 + 1] >= 22))
                bot_dy = float(np.mean(dy_diff[max(1, y1) : min(ch, y1 + 2), ix0 : ix1 + 1] >= 22))
                if max(top_dy, bot_dy) >= 0.28:
                    edge_ok = True
            if not edge_ok:
                continue

            ox = int(round((ax1 + x0) / scale))
            oy = int(round(y0 / scale))
            ow = max(4, int(round((x1 - x0 + 1) / scale)))
            oh = max(4, int(round((y1 - y0 + 1) / scale)))
            blocks_orig.append((ox, oy, ow, oh))
            occupied_coords.append((ci, ri))

    # Strict Party vs Raid rule: <=1 solo, 1 < count <= 5 party_5 (隊伍), count > 5 raid (團隊)
    count = len(blocks_orig)
    if count <= 0:
        return {"count": 0, "group_mode": "solo", "blocks": [], "cols": 0, "rows": 0, "confidence": "low"}
    if count == 1:
        return {"count": 1, "group_mode": "solo", "blocks": blocks_orig, "cols": 1, "rows": 1, "confidence": "medium"}

    used_cols = len({c for c, _ in occupied_coords})
    used_rows = len({r for _, r in occupied_coords})
    mode = "party_5" if count <= 5 else "raid"
    return {
        "count": count,
        "group_mode": mode,
        "blocks": blocks_orig[:40],
        "cols": used_cols,
        "rows": used_rows,
        "confidence": "high",
    }


def build_party_debug_image(
    raw_bgr: np.ndarray,
    party_box: list[int] | None,
    party_info: dict[str, Any] | None,
) -> str:
    """Build a crisp zoomed debug image of [PARTY] with numbered #1..#N blocks for visual inspection."""
    if raw_bgr is None or not party_box or len(party_box) != 4 or not party_info:
        return ""
    raw_h, raw_w = raw_bgr.shape[:2]
    rx1 = max(0, min(raw_w - 2, int(round(party_box[0] * raw_w / 1000.0))))
    ry1 = max(0, min(raw_h - 2, int(round(party_box[1] * raw_h / 1000.0))))
    rx2 = max(rx1 + 2, min(raw_w, int(round(party_box[2] * raw_w / 1000.0))))
    ry2 = max(ry1 + 2, min(raw_h, int(round(party_box[3] * raw_h / 1000.0))))
    crop = raw_bgr[ry1:ry2, rx1:rx2].copy()
    ch, cw = crop.shape[:2]
    if cw < 16 or ch < 16:
        return ""
    scale = min(2.0, max(1.0, 720.0 / max(1, cw)))
    if scale > 1.05:
        vis = cv2.resize(crop, (int(round(cw * scale)), int(round(ch * scale))), interpolation=cv2.INTER_NEAREST)
    else:
        vis = crop
        scale = 1.0
    for idx, (bx, by, bw, bh) in enumerate(party_info.get("blocks") or [], start=1):
        x1 = int(round(bx * scale))
        y1 = int(round(by * scale))
        x2 = int(round((bx + bw) * scale))
        y2 = int(round((by + bh) * scale))
        cv2.rectangle(vis, (x1, y1), (x2, y2), (80, 255, 160), 2)
        cv2.putText(
            vis,
            str(idx),
            (x1 + 4, min(vis.shape[0] - 3, y1 + max(14, (y2 - y1) // 2 + 5))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (10, 12, 16),
            3,
            cv2.LINE_AA,
        )
        cv2.putText(
            vis,
            str(idx),
            (x1 + 4, min(vis.shape[0] - 3, y1 + max(14, (y2 - y1) // 2 + 5))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


def build_wow_composite_image(
    raw_bgr: np.ndarray,
    rois: dict[str, list[int]],
    *,
    overview_max_width: int = 1600,
    overview_max_height: int = 900,
    jpeg_quality: int = 90,
    use_hud_strip: bool = True,
    party_info: dict[str, Any] | None = None,
) -> tuple[str, int, int, list[str]]:
    """Build a single composite JPEG: top 4K-cropped zoomed HUD strip + bottom ROI-annotated overview."""
    raw_h, raw_w = raw_bgr.shape[:2]
    active_slots = [k for k in WOW_ROI_SLOTS if k in rois and rois[k]]

    # 1. Build resized overview with crisp colored ROI boxes & labels
    scale = min(1.0, overview_max_width / max(1, raw_w), overview_max_height / max(1, raw_h))
    ov_w = max(320, int(round(raw_w * scale)))
    ov_h = max(180, int(round(raw_h * scale)))
    overview = cv2.resize(raw_bgr, (ov_w, ov_h), interpolation=cv2.INTER_AREA) if scale < 0.999 else raw_bgr.copy()

    for slot in active_slots:
        x1n, y1n, x2n, y2n = rois[slot]
        ox1 = max(0, min(ov_w - 1, int(round(x1n * ov_w / 1000.0))))
        oy1 = max(0, min(ov_h - 1, int(round(y1n * ov_h / 1000.0))))
        ox2 = max(ox1 + 2, min(ov_w - 1, int(round(x2n * ov_w / 1000.0))))
        oy2 = max(oy1 + 2, min(ov_h - 1, int(round(y2n * ov_h / 1000.0))))
        color = WOW_ROI_SLOTS[slot]["color_bgr"]
        cv2.rectangle(overview, (ox1, oy1), (ox2, oy2), color, 2)
        tag = f"[{slot}]"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        ly = max(th + 6, oy1)
        cv2.rectangle(overview, (ox1, ly - th - 6), (min(ov_w - 1, ox1 + tw + 8), ly), color, -1)
        cv2.putText(overview, tag, (ox1 + 4, ly - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (12, 14, 20), 2, cv2.LINE_AA)

    final_img = overview

    # 2. Build 4K native-resolution zoomed HUD strip at the top so tiny text is ultra sharp
    if use_hud_strip and active_slots:
        cols = min(3, len(active_slots))
        gap = 6
        header_h = 22
        cell_inner_h = 132
        cell_w = max(160, (ov_w - gap * (cols + 1)) // cols)
        rows = (len(active_slots) + cols - 1) // cols
        strip_h = rows * (header_h + cell_inner_h) + gap * (rows + 1) + 4
        strip = np.full((strip_h, ov_w, 3), (16, 18, 28), dtype=np.uint8)

        for idx, slot in enumerate(active_slots):
            r = idx // cols
            c = idx % cols
            cx = gap + c * (cell_w + gap)
            cy = gap + r * (header_h + cell_inner_h + gap)
            color = WOW_ROI_SLOTS[slot]["color_bgr"]

            x1n, y1n, x2n, y2n = rois[slot]
            rx1 = max(0, min(raw_w - 2, int(round(x1n * raw_w / 1000.0))))
            ry1 = max(0, min(raw_h - 2, int(round(y1n * raw_h / 1000.0))))
            rx2 = max(rx1 + 2, min(raw_w, int(round(x2n * raw_w / 1000.0))))
            ry2 = max(ry1 + 2, min(raw_h, int(round(y2n * raw_h / 1000.0))))
            crop = raw_bgr[ry1:ry2, rx1:rx2].copy()

            header_label = f"[{slot}] 4K ZOOM"
            if slot == "PARTY" and party_info and int(party_info.get("count", -1)) >= 0:
                p_cnt = int(party_info["count"])
                p_mode = str(party_info.get("group_mode") or "").upper()
                header_label = f"[PARTY] CV COUNT: {p_cnt}P ({p_mode})"
                for b_idx, (bx, by, bw, bh) in enumerate(party_info.get("blocks") or [], start=1):
                    cv2.rectangle(crop, (bx, by), (bx + bw, by + bh), (80, 255, 160), 2)
                    cv2.putText(
                        crop,
                        str(b_idx),
                        (bx + 3, min(crop.shape[0] - 2, by + max(12, bh // 2 + 4))),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.45,
                        (255, 255, 255),
                        2,
                        cv2.LINE_AA,
                    )

            # Header bar
            cv2.rectangle(strip, (cx, cy), (cx + cell_w, cy + header_h), color, -1)
            cv2.putText(
                strip,
                header_label,
                (cx + 8, cy + header_h - 6),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (12, 14, 20),
                2,
                cv2.LINE_AA,
            )

            # Crop container background
            body_y = cy + header_h
            cv2.rectangle(strip, (cx, body_y), (cx + cell_w, body_y + cell_inner_h), (26, 30, 44), -1)

            ch, cw = crop.shape[:2]
            if cw > 0 and ch > 0:
                fit = min(cell_w / cw, cell_inner_h / ch, 2.4)
                nw = max(4, min(cell_w, int(round(cw * fit))))
                nh = max(4, min(cell_inner_h, int(round(ch * fit))))
                interp = cv2.INTER_CUBIC if fit > 1.0 else cv2.INTER_AREA
                resized_crop = cv2.resize(crop, (nw, nh), interpolation=interp)
                # Subtle unsharp mask for crisp Chinese characters on HUD text crops
                if slot != "PARTY":
                    blur_c = cv2.GaussianBlur(resized_crop, (0, 0), 0.9)
                    resized_crop = cv2.addWeighted(resized_crop, 1.35, blur_c, -0.35, 0)
                px = cx + (cell_w - nw) // 2
                py = body_y + (cell_inner_h - nh) // 2
                strip[py : py + nh, px : px + nw] = resized_crop

            cv2.rectangle(strip, (cx, cy), (cx + cell_w, body_y + cell_inner_h), color, 2)

        # Thin separator bar between strip and overview
        sep = np.full((4, ov_w, 3), (70, 82, 110), dtype=np.uint8)
        final_img = np.vstack([strip, sep, overview])

    ok, buf = cv2.imencode(".jpg", final_img, [int(cv2.IMWRITE_JPEG_QUALITY), max(86, jpeg_quality)])
    if not ok:
        raise RuntimeError("Failed to encode WoW composite image")
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return b64, int(final_img.shape[1]), int(final_img.shape[0]), active_slots


def reconcile_wow_output(
    raw_parsed: dict[str, Any],
    wow_version: str,
    profile: dict[str, Any],
    *,
    party_info: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], str, list[str]]:
    """Apply character roster grounding, CV party count anchoring, anti-confusion guard, and evidence synthesis."""
    state = sanitize_wow_structured_state(raw_parsed)
    roster = [
        c
        for c in (profile.get("characters") or [])
        if isinstance(c, dict) and c.get("version") in ("all", wow_version)
    ]

    # Anchor party_count & group_mode when OpenCV confidently counted color blocks in [PARTY]
    if party_info and int(party_info.get("count", -1)) >= 0:
        cv_count = int(party_info["count"])
        cv_mode = str(party_info.get("group_mode") or "unknown")
        cv_conf = str(party_info.get("confidence") or "none")
        state["party_count"] = cv_count
        if cv_conf == "high" and cv_mode in ("party_5", "raid"):
            state["group_mode"] = cv_mode
        elif cv_count == 0 and state["group_mode"] == "unknown":
            state["group_mode"] = "solo"

    ps = state["player_self"]
    te = state["target_entity"]

    # Match player name against user's known character roster
    matched_char: dict[str, str] | None = None
    ps_name_low = ps["name"].lower()
    if ps_name_low:
        for ch in roster:
            cname = str(ch.get("name") or "").strip()
            if cname and (cname.lower() == ps_name_low or cname.lower() in ps_name_low or ps_name_low in cname.lower()):
                matched_char = ch
                ps["name"] = cname
                break

    # Anti-confusion guard: never allow a hostile target/boss name to overwrite player_self.name
    if (
        ps["name"]
        and te["name"]
        and ps["name"].lower() == te["name"].lower()
        and te["kind"] in ("boss", "elite", "rare", "mob")
        and matched_char is None
    ):
        ps["name"] = ""

    # If roster has only 1 character for this version and player name wasn't readable, annotate softly
    if not ps["name"] and len(roster) == 1 and state["scene_mode"] != "loading_or_charselect":
        matched_char = roster[0]
        ps["name"] = str(roster[0].get("name") or "")

    # Build high-signal structured visible_evidence for downstream Gemini reaction
    # Party vs Raid rule: <=1 solo (單人), 1 < count <= 5 party_5 (隊伍), count > 5 raid (團隊)
    evidence: list[str] = []
    scene_zh = WOW_SCENE_MODE_LABELS.get(state["scene_mode"], state["scene_mode"])
    zone_part = f"（{state['zone_name']}）" if state["zone_name"] else ""
    group_map = {"solo": "單人", "party_5": "隊伍", "raid": "團隊"}
    p_cnt = int(state.get("party_count", -1))
    if p_cnt >= 2:
        derived_label = "隊伍" if p_cnt <= 5 else "團隊"
        group_part = f" · {derived_label}({p_cnt}人)"
    elif state["group_mode"] in group_map:
        group_part = f" · {group_map[state['group_mode']]}"
    else:
        group_part = ""
    evidence.append(f"場景：{scene_zh}{zone_part}{group_part}")

    player_bits: list[str] = []
    if ps["name"]:
        if matched_char and matched_char.get("class"):
            role_txt = f"/{matched_char['role']}" if matched_char.get("role") else ""
            player_bits.append(f"{ps['name']}({matched_char['class']}{role_txt})")
        else:
            player_bits.append(ps["name"])
    if ps["hp_pct"] >= 0:
        player_bits.append(f"血量{ps['hp_pct']}%")
    if ps["resource_pct"] >= 0:
        player_bits.append(f"資源{ps['resource_pct']}%")
    status_zh = {
        "low_hp": "殘血警告",
        "casting": "施法中",
        "dead_ghost": "靈魂／已陣亡",
        "drinking_eating": "飲水回復",
        "mounted": "騎乘中",
        "afk_idle": "掛機待命",
    }.get(ps["status"], "")
    if status_zh:
        player_bits.append(status_zh)
    if player_bits:
        evidence.append("操作角色(主人)：" + " ".join(player_bits))

    if te["name"] and te["kind"] != "none":
        kind_zh = {
            "boss": "Boss",
            "elite": "精英",
            "rare": "稀有",
            "mob": "小怪",
            "friendly_npc": "友善NPC",
            "player": "其他玩家",
        }.get(te["kind"], "")
        hp_str = f" 血量{te['hp_pct']}%" if te["hp_pct"] >= 0 else ""
        label_k = f"({kind_zh})" if kind_zh else ""
        evidence.append(f"目標{label_k}：{te['name']}{hp_str}")

    if state["highlight_event"]:
        evidence.append(f"重點：{state['highlight_event']}")

    summary = state["summary"]
    if not summary:
        summary = "；".join(evidence)[:180]
    state["summary"] = summary

    # Build clean keywords
    kw_list: list[str] = ["wow", f"wow-{wow_version}"]
    if state["zone_name"]:
        kw_list.append(state["zone_name"].lower()[:32])
    if te["name"] and te["kind"] in ("boss", "elite", "rare"):
        kw_list.append(te["name"].lower()[:32])
    for k in state.get("keywords", []):
        if k not in kw_list:
            kw_list.append(k)
    kw_list = kw_list[:5]
    state["keywords"] = kw_list

    return state, evidence[:4], summary, kw_list


class WowProfileStore:
    """Manages local wow_vision_profile.json in Documents\\GeminiPetWorkspace with mtime hot-reload."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.profile_path = workspace_dir / "wow_vision_profile.json"
        self._mtime: float = -1.0
        self._cache: dict[str, Any] = get_default_wow_profile()
        self.load(force=True)

    def load(self, force: bool = False) -> dict[str, Any]:
        try:
            if not self.profile_path.exists():
                self.workspace_dir.mkdir(parents=True, exist_ok=True)
                default_data = get_default_wow_profile()
                self.profile_path.write_text(
                    json.dumps(default_data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                self._cache = default_data
                self._mtime = self.profile_path.stat().st_mtime
                return dict(self._cache)

            mtime = self.profile_path.stat().st_mtime
            if not force and mtime == self._mtime:
                return dict(self._cache)

            parsed = json.loads(self.profile_path.read_text(encoding="utf-8"))
            self._cache = sanitize_wow_profile(parsed)
            self._mtime = mtime
            return dict(self._cache)
        except Exception as exc:
            logger.warning("Failed to load WoW profile %s: %s", self.profile_path, exc)
            return dict(self._cache)

    def save(self, raw_data: Any) -> dict[str, Any]:
        cleaned = sanitize_wow_profile(raw_data)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.profile_path.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._cache = cleaned
        try:
            self._mtime = self.profile_path.stat().st_mtime
        except OSError:
            self._mtime = time.time()
        return dict(cleaned)


class WowGoldenSampleStore:
    """Manages corrected WoW golden examples (few-shot injection + LoRA JSONL export) locally."""

    def __init__(self, workspace_dir: Path) -> None:
        self.samples_dir = workspace_dir / "wow_golden_samples"
        self.index_path = self.samples_dir / "samples.json"
        self.dataset_path = self.samples_dir / "wow_dataset.jsonl"
        self._samples: list[dict[str, Any]] = []
        self._load_index()

    def _load_index(self) -> None:
        if not self.index_path.exists():
            self._samples = []
            return
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            self._samples = [s for s in raw if isinstance(s, dict) and s.get("id")] if isinstance(raw, list) else []
        except Exception as exc:
            logger.warning("Failed to read WoW golden samples index: %s", exc)
            self._samples = []

    def _persist(self) -> None:
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps(self._samples, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._export_lora_jsonl()

    def _export_lora_jsonl(self) -> None:
        lines: list[str] = []
        for s in self._samples:
            img_file = str(s.get("image_file") or "")
            img_path = self.samples_dir / img_file
            if not img_file or not img_path.exists():
                continue
            ver = str(s.get("wow_version") or "forever")
            gt = sanitize_wow_structured_state(s.get("ground_truth"))
            record = {
                "id": s["id"],
                "wow_version": ver,
                "images": [str(img_path)],
                "messages": [
                    {
                        "role": "user",
                        "content": f"<image>\nAnalyze this World of Warcraft ({ver}) frame using the [PLAYER], [TARGET], [ZONE], [DPS] labels and output strict JSON.",
                    },
                    {
                        "role": "assistant",
                        "content": json.dumps(gt, ensure_ascii=False),
                    },
                ],
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        self.dataset_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    def list_samples(self) -> list[dict[str, Any]]:
        self._load_index()
        return list(reversed(self._samples))

    def get_sample_image_bytes(self, sample_id: str) -> bytes | None:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "")
        if not safe_id:
            return None
        for s in self._samples:
            if s.get("id") == safe_id:
                p = self.samples_dir / str(s.get("image_file") or "")
                if p.exists():
                    return p.read_bytes()
        return None

    def save_sample(
        self,
        *,
        jpeg_bytes: bytes,
        wow_version: str,
        ground_truth: dict[str, Any],
        pinned: bool = True,
        note: str = "",
        sample_id: str | None = None,
    ) -> dict[str, Any]:
        self._load_index()
        ver = "retail" if wow_version == "retail" else "forever"
        gt = sanitize_wow_structured_state(ground_truth)
        self.samples_dir.mkdir(parents=True, exist_ok=True)

        # Compress image cleanly for fast few-shot injection (max 1024px wide)
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Invalid JPEG bytes for golden sample")
        h, w = img.shape[:2]
        if w > 1024:
            nh = max(64, int(round(h * (1024.0 / w))))
            img = cv2.resize(img, (1024, nh), interpolation=cv2.INTER_AREA)
        ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            raise ValueError("Failed to encode golden sample JPEG")

        sid = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "") or f"wow_{ver}_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        img_name = f"{sid}.jpg"
        (self.samples_dir / img_name).write_bytes(enc.tobytes())

        entry = {
            "id": sid,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "wow_version": ver,
            "pinned": bool(pinned),
            "note": str(note or "").strip()[:120],
            "image_file": img_name,
            "ground_truth": gt,
        }

        replaced = False
        for idx, existing in enumerate(self._samples):
            if existing.get("id") == sid:
                self._samples[idx] = entry
                replaced = True
                break
        if not replaced:
            self._samples.append(entry)
        self._persist()
        return entry

    def toggle_pin(self, sample_id: str, pinned: bool) -> dict[str, Any] | None:
        self._load_index()
        for s in self._samples:
            if s.get("id") == sample_id:
                s["pinned"] = bool(pinned)
                self._persist()
                return s
        return None

    def delete_sample(self, sample_id: str) -> bool:
        self._load_index()
        target = None
        remaining: list[dict[str, Any]] = []
        for s in self._samples:
            if s.get("id") == sample_id:
                target = s
            else:
                remaining.append(s)
        if target is None:
            return False
        img_path = self.samples_dir / str(target.get("image_file") or "")
        try:
            if img_path.exists():
                img_path.unlink()
        except OSError:
            pass
        self._samples = remaining
        self._persist()
        return True

    def select_few_shot(self, wow_version: str, max_count: int = 2) -> list[dict[str, Any]]:
        if max_count <= 0:
            return []
        self._load_index()
        same_ver = [s for s in self._samples if s.get("wow_version") == wow_version]
        pool = same_ver if same_ver else list(self._samples)
        if not pool:
            return []

        pinned = [s for s in reversed(pool) if s.get("pinned")]
        unpinned = [s for s in reversed(pool) if not s.get("pinned")]
        ordered = (pinned + unpinned)[:max_count]

        results: list[dict[str, Any]] = []
        for s in ordered:
            img_path = self.samples_dir / str(s.get("image_file") or "")
            if not img_path.exists():
                continue
            try:
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                results.append(
                    {
                        "id": s["id"],
                        "wow_version": s.get("wow_version", wow_version),
                        "image_b64": b64,
                        "ground_truth": sanitize_wow_structured_state(s.get("ground_truth")),
                    }
                )
            except OSError:
                continue
        return results
