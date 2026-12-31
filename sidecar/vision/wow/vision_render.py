"""WoW resource-bar reader and debug/composite ROI canvas builders.

Public API: _RESOURCE_NUM_RE, _RESOURCE_FRAC_RE, detect_wow_resource_bar, build_party_debug_image, build_wow_composite_image.
Invariant: Pure OpenCV/NumPy image transforms; no disk persistence or VLM calls.
"""
from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np

from vision.wow.vision_constants import WOW_ROI_SLOTS

_RESOURCE_NUM_RE = re.compile(r"\d[\d,\.]*\s*[kKmM]?")
_RESOURCE_FRAC_RE = re.compile(r"(\d[\d,]*)\s*/\s*(\d[\d,]*)")


def detect_wow_resource_bar(
    raw_bgr: np.ndarray,
    resource_box: list[int] | None,
    ocr_text: str = "",
) -> dict[str, Any]:
    """Read horizontal WeakAuras/HUD resource bar fill %, type (by hue), and OCR numeric value (~0.5ms).

    Pure local CV+OCR sensor — never added to the VLM HUD zoom strip (zero VLM vision token overhead).
    Distinguishes vivid filled bars from dimmed-tinted empty WeakAuras backdrops (e.g. 0-rage dark maroon)
    using BGR chroma + brightness/saturation separation, and anchors exact 0 / Rage(0..100) / A/B OCR values.
    """
    if raw_bgr is None or not resource_box or len(resource_box) != 4:
        return {"pct": -1, "type": "unknown", "label_zh": "資源", "value_text": "", "display": ""}

    raw_h, raw_w = raw_bgr.shape[:2]
    rx1 = max(0, min(raw_w - 2, int(round(resource_box[0] * raw_w / 1000.0))))
    ry1 = max(0, min(raw_h - 2, int(round(resource_box[1] * raw_h / 1000.0))))
    rx2 = max(rx1 + 2, min(raw_w, int(round(resource_box[2] * raw_w / 1000.0))))
    ry2 = max(ry1 + 2, min(raw_h, int(round(resource_box[3] * raw_h / 1000.0))))
    crop = raw_bgr[ry1:ry2, rx1:rx2]
    ch, cw = crop.shape[:2]
    if cw < 12 or ch < 4:
        return {"pct": -1, "type": "unknown", "label_zh": "資源", "value_text": "", "display": ""}

    # Trim outer border to avoid WeakAuras frame borders (keep middle core vertically)
    pad_y = max(1, int(round(ch * 0.16))) if ch >= 8 else (1 if ch >= 5 else 0)
    pad_x = max(2, int(round(cw * 0.015))) if cw >= 24 else (1 if cw >= 12 else 0)
    inner = crop[pad_y : max(pad_y + 2, ch - pad_y), pad_x : max(pad_x + 4, cw - pad_x)] if (pad_x or pad_y) else crop
    ih, iw = inner.shape[:2]
    if iw < 8 or ih < 2:
        return {"pct": -1, "type": "unknown", "label_zh": "資源", "value_text": "", "display": ""}

    hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
    h_ch, s_ch, v_ch = cv2.split(hsv)
    # BGR chroma = max(B,G,R) - min(B,G,R):
    # Vivid filled WoW bars have chroma ~ 90..220, S ~ 130..245, V ~ 125..245;
    # Dimmed-tinted empty WeakAuras backdrops (e.g. Warrior 0 rage) have chroma ~ 20..35, S ~ 60..85, V ~ 60..90!
    chroma = np.max(inner, axis=2).astype(np.int16) - np.min(inner, axis=2).astype(np.int16)

    vivid = (v_ch >= 102) & (s_ch >= 102) & (chroma >= 52)
    tinted = (v_ch >= 45) & (s_ch >= 38) & (chroma >= 14)

    col_vivid = np.mean(vivid, axis=0)
    filled_cols = col_vivid >= 0.40

    # Bridge centered overlaid numeric text (e.g. "4,225" / "8,911" with black drop-shadow in the middle
    # of the bar) by allowing a gap up to 22% width ONLY if followed by a solid vivid run of the SAME hue
    # (prevents stray spell glow/icons peeking into the empty right half from stretching the bar!).
    min_vivid_run = max(3, int(round(iw * 0.04)))
    max_text_gap = max(6, int(round(iw * 0.22)))
    vivid_runs = _find_1d_runs(filled_cols)
    solid_runs = [(r0, r1) for (r0, r1) in vivid_runs if (r1 - r0 + 1) >= min_vivid_run]
    pct = 0
    if solid_runs:
        first_x = solid_runs[0][0]
        if first_x <= max(4, int(round(iw * 0.15))):
            last_x = solid_runs[0][1]
            # Anchor dominant fill hue from the left-anchored starting run
            ref_mask = vivid[:, first_x : last_x + 1]
            ref_h = float(np.median(h_ch[:, first_x : last_x + 1][ref_mask])) if np.any(ref_mask) else -1.0
            for r0, r1 in solid_runs[1:]:
                gap = r0 - last_x - 1
                if gap > max_text_gap:
                    break
                if ref_h >= 0.0:
                    nxt_mask = vivid[:, r0 : r1 + 1]
                    if np.any(nxt_mask):
                        nxt_h = float(np.median(h_ch[:, r0 : r1 + 1][nxt_mask]))
                        h_dist = min(abs(nxt_h - ref_h), 180.0 - abs(nxt_h - ref_h))
                        if h_dist > 22.0:
                            break
                last_x = r1
            eff_w = max(1, iw - (2 * first_x if first_x <= max(3, int(round(iw * 0.08))) else 0))
            span = last_x - first_x + 1
            pct = max(0, min(100, int(round(100.0 * span / float(eff_w)))))
            if pct >= 96:
                pct = 100

    # Classify resource type from vivid bar hue first; fall back to dimmed backdrop tint (works even at 0%!)
    def _hue_to_resource(h_vals: np.ndarray) -> tuple[str, str]:
        if h_vals.size == 0:
            return "unknown", "資源"
        red_ratio = float(np.mean((h_vals <= 11) | (h_vals >= 162)))
        if red_ratio >= 0.48:
            return "rage", "怒氣"
        med_h = float(np.median(h_vals))
        if 98.0 <= med_h <= 135.0:
            return "mana", "法力"
        if 19.0 <= med_h <= 38.0:
            return "energy", "能量"
        if 12.0 <= med_h < 19.0:
            return "focus", "集中值"
        if 78.0 <= med_h < 98.0:
            return "runic_power", "符能"
        if 135.0 < med_h < 162.0:
            return "astral", "能量"
        return "resource", "資源"

    res_type = "unknown"
    label_zh = "資源"
    min_px = max(8, int(iw * ih * 0.015))
    if int(np.sum(vivid)) >= min_px:
        res_type, label_zh = _hue_to_resource(h_ch[vivid])
    elif int(np.sum(tinted)) >= min_px:
        res_type, label_zh = _hue_to_resource(h_ch[tinted])

    # Parse clean numeric readout from WinRT OCR (e.g. "0", "8911", "4,225", "8911 / 12000")
    value_text = ""
    raw_ocr = str(ocr_text or "").strip()
    if raw_ocr:
        m_frac = _RESOURCE_FRAC_RE.search(raw_ocr)
        if m_frac:
            cur_s, max_s = m_frac.group(1), m_frac.group(2)
            value_text = f"{cur_s}/{max_s}"
            try:
                cur_n = int(cur_s.replace(",", ""))
                max_n = int(max_s.replace(",", ""))
                if max_n > 0 and 0 <= cur_n <= max_n:
                    pct = max(0, min(100, int(round(100.0 * cur_n / float(max_n)))))
            except ValueError:
                pass
        else:
            nums = [m.group(0).replace(" ", "") for m in _RESOURCE_NUM_RE.finditer(raw_ocr)]
            if nums:
                value_text = max(nums, key=lambda s: len(s.replace(",", "")))
                # Ground-truth OCR cross-checks:
                # 1) Exact "0" means empty (0%) — never report 100% when the bar literally displays 0!
                # 2) Warrior/Bear Rage is always 0..100, so an exact OCR integer in 0..100 IS the exact %!
                clean_digits = value_text.replace(",", "")
                if clean_digits.isdigit():
                    num_val = int(clean_digits)
                    if num_val == 0:
                        pct = 0
                    elif res_type == "rage" and 0 <= num_val <= 100:
                        pct = num_val
                    elif res_type in ("energy", "runic_power", "focus") and 0 <= num_val <= 100 and abs(pct - num_val) >= 15:
                        pct = num_val

    val_part = f" ({value_text})" if value_text else ""
    display = f"{label_zh} {pct}%{val_part}" if pct >= 0 else (f"{label_zh}{val_part}" if value_text else "")
    return {
        "pct": pct,
        "type": res_type,
        "label_zh": label_zh,
        "value_text": value_text,
        "display": display,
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
    hud_strip_slots = [k for k in active_slots if WOW_ROI_SLOTS[k].get("in_hud_strip", True)]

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
    # (CV/OCR-only slots like [RESOURCE] are intentionally excluded to keep the 3x2 strip zero-overhead!)
    if use_hud_strip and hud_strip_slots:
        cols = min(3, len(hud_strip_slots))
        gap = 6
        header_h = 22
        cell_inner_h = 132
        cell_w = max(160, (ov_w - gap * (cols + 1)) // cols)
        rows = (len(hud_strip_slots) + cols - 1) // cols
        strip_h = rows * (header_h + cell_inner_h) + gap * (rows + 1) + 4
        strip = np.full((strip_h, ov_w, 3), (16, 18, 28), dtype=np.uint8)

        for idx, slot in enumerate(hud_strip_slots):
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
