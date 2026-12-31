"""Atlas and WoW ROI calibration capture, upsert, test-match, and composite preview methods.

Public API: _ContextCalibrationMixin (composed into VisionServiceContext by server.py).
Invariant: Preserves exact calibration payloads, JPEG previews, and privacy checks.
"""
from __future__ import annotations

import base64
import logging
import time
import uuid
from typing import Any

import cv2

from vision.game_atlas import crop_normalized_box
from vision.privacy import evaluate_privacy
from vision.wow_bridge import bridge_to_party_info, bridge_to_resource_info, decode_wow_bridge
from vision.wow_vision import (
    build_party_debug_image,
    build_wow_composite_image,
    detect_wow_party_blocks,
    detect_wow_resource_bar,
    detect_wow_version,
    sanitize_wow_profile,
)

logger = logging.getLogger("vision.server")


class _ContextCalibrationMixin:
    def handle_atlas_capture_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        delay_sec = 0.0
        try:
            delay_sec = max(0.0, min(10.0, float(body.get("delay_sec") or 0.0)))
        except (TypeError, ValueError):
            delay_sec = 0.0
        if delay_sec > 0:
            time.sleep(delay_sec)

        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            return {"ok": False, "blocked": True, "reason": decision.reason, "app_title": decision.foreground_title}

        img = self.capturer.capture(
            decision,
            detail=True,
            max_width_override=1920,
            max_height_override=1080,
            crop_mode_override=self.settings.capture.crop_mode,
            check_diff=False,
            include_raw_bgr=True,
        )
        matched_prof = self.game_atlas.match_profile(
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        game_id_override = str(body.get("game_id") or "").strip()
        effective_gid = game_id_override or (matched_prof["id"] if matched_prof else "")
        atlas_res = (
            self.game_atlas.analyze_frame(
                img.raw_bgr,
                game_id_override=effective_gid,
                ocr_worker=self.ocr_engine,
                allow_auto_learn=False,
            )
            if (effective_gid and img.raw_bgr is not None)
            else None
        )
        frame_id = self.store_cached_frame(
            composite_b64=img.jpeg_b64,
            raw_b64=img.jpeg_b64,
            raw_bgr=img.raw_bgr,
            wow_version=None,
            app_title=decision.foreground_title,
            width=img.width,
            height=img.height,
        )
        return {
            "ok": True,
            "frame_id": frame_id,
            "app_title": decision.foreground_title,
            "process_name": decision.foreground_process,
            "matched_game_id": matched_prof["id"] if matched_prof else "",
            "width": img.width,
            "height": img.height,
            "atlas_result": atlas_res,
        }

    def handle_atlas_upsert_entry(self, body: dict[str, Any]) -> dict[str, Any]:
        game_id = str(body.get("game_id") or "").strip()
        if not game_id:
            return {"ok": False, "error": "缺少 game_id"}
        name = str(body.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "請填寫角色／物件名稱"}

        crop_bgr = None
        frame_id = str(body.get("frame_id") or "").strip()
        box = body.get("box")
        roi_slot = str(body.get("roi_slot") or "").strip().upper()
        if frame_id:
            cached = self.get_cached_frame(frame_id)
            if not cached:
                return {"ok": False, "error": "找不到該快取截圖，請重新擷取畫面"}
            raw_bgr = self._decode_cached_raw_bgr(cached)
            if raw_bgr is None:
                return {"ok": False, "error": "無法解碼快取截圖"}
            target_box = None
            if isinstance(box, list) and len(box) == 4:
                target_box = [int(round(float(v))) for v in box]
            elif roi_slot:
                prof = self.game_atlas.get_profile(game_id)
                if prof and roi_slot in (prof.get("rois") or {}):
                    target_box = prof["rois"][roi_slot]
            if target_box:
                crop_bgr = crop_normalized_box(raw_bgr, target_box)
                if crop_bgr is None:
                    return {"ok": False, "error": "裁切範圍無效，請重新框選"}

        saved = self.game_atlas.upsert_entity(
            game_id=game_id,
            name=name,
            category=str(body.get("category") or "character"),
            aliases=body.get("aliases"),
            lore=str(body.get("lore") or ""),
            tags=body.get("tags"),
            crop_bgr=crop_bgr,
            entity_id=str(body.get("entity_id") or ""),
        )
        return {"ok": True, "entity": saved}

    def handle_atlas_test_match(self, body: dict[str, Any]) -> dict[str, Any]:
        frame_id = str(body.get("frame_id") or "").strip()
        game_id = str(body.get("game_id") or "").strip()
        if not frame_id or not game_id:
            return {"ok": False, "error": "缺少 frame_id 或 game_id"}
        cached = self.get_cached_frame(frame_id)
        if not cached:
            return {"ok": False, "error": "找不到快取畫面，請先擷取遊戲畫面"}
        raw_bgr = self._decode_cached_raw_bgr(cached)
        if raw_bgr is None:
            return {"ok": False, "error": "無法解碼快取畫面"}
        res = self.game_atlas.analyze_frame(
            raw_bgr,
            game_id_override=game_id,
            ocr_worker=self.ocr_engine,
            allow_auto_learn=False,
        )
        if not res:
            return {"ok": False, "error": f"找不到遊戲設定檔：{game_id}"}
        return res

    def handle_atlas_trigger_auto_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        game_id = str(body.get("game_id") or "").strip()
        frame_id = str(body.get("frame_id") or "").strip()
        prof = self.game_atlas.get_profile(game_id)
        if not prof:
            return {"ok": False, "error": f"找不到遊戲設定檔：{game_id}"}
        raw_bgr = None
        if frame_id:
            cached = self.get_cached_frame(frame_id)
            if cached:
                raw_bgr = self._decode_cached_raw_bgr(cached)
        if raw_bgr is None:
            return {"ok": False, "error": "請先擷取一張遊戲畫面（點「3 秒後擷取」或「立即擷取」）"}
        queued = self.game_atlas.enqueue_auto_calibrate(
            prof,
            raw_bgr,
            process_name=(prof.get("match_process") or [""])[0],
            force=True,
        )
        if not queued:
            return {"ok": False, "error": "畫面過暗／空白，無法執行自動框選"}
        return {"ok": True, "queued": queued}

    def handle_wow_capture_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            return {"ok": False, "blocked": True, "reason": decision.reason, "app_title": decision.foreground_title}

        img = self.capturer.capture(
            decision,
            detail=True,
            max_width_override=1920,
            max_height_override=1080,
            crop_mode_override=self.settings.capture.crop_mode,
            check_diff=False,
            include_raw_bgr=True,
        )
        wow_ver = detect_wow_version(decision.foreground_process, decision.foreground_exe_path, decision.foreground_title)
        bridge_info, bridge_diag = decode_wow_bridge_with_diag(img.raw_bgr) if img.raw_bgr is not None else (None, {"stage_failed": "no_raw_bgr"})
        if bridge_info:
            self.update_wow_bridge(bridge_info)
        frame_id = self.store_cached_frame(
            composite_b64=img.jpeg_b64,
            raw_b64=img.jpeg_b64,
            raw_bgr=img.raw_bgr,
            wow_version=wow_ver,
            app_title=decision.foreground_title,
            width=img.width,
            height=img.height,
        )
        return {
            "ok": True,
            "frame_id": frame_id,
            "wow_version": wow_ver,
            "app_title": decision.foreground_title,
            "process_name": decision.foreground_process,
            "width": img.width,
            "height": img.height,
            "bridge_info": bridge_info,
            "bridge_diag": bridge_diag,
        }

    def handle_wow_preview_composite(self, body: dict[str, Any]) -> dict[str, Any]:
        frame_id = str(body.get("frame_id") or "").strip()
        cached = self.get_cached_frame(frame_id)
        if not cached:
            return {"ok": False, "error": "找不到快取畫面（可能已被清除）"}
        raw_bgr = cached.get("raw_bgr")
        if raw_bgr is None:
            import cv2
            import numpy as np

            arr = np.frombuffer(cached["raw_jpeg"], dtype=np.uint8)
            raw_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if raw_bgr is None:
            return {"ok": False, "error": "無法解碼快取畫面"}

        tmp_profile = sanitize_wow_profile({"rois": {"forever": body.get("rois") or {}}})
        rois = tmp_profile["rois"]["forever"]
        use_strip = bool(body.get("use_hud_strip", True))
        bridge_info, bridge_diag = decode_wow_bridge_with_diag(raw_bgr)
        if bridge_info:
            self.update_wow_bridge(bridge_info)
            party_info = bridge_to_party_info(bridge_info)
            ocr_texts, ocr_ms = read_wow_rois(self.ocr_engine, raw_bgr, rois) if rois else ({}, 0.0)
            ocr_texts = merge_bridge_into_ocr_texts(bridge_info, ocr_texts)
            resource_info = bridge_to_resource_info(bridge_info)
        else:
            party_info = None
            ocr_texts, ocr_ms = read_wow_rois(self.ocr_engine, raw_bgr, rois) if rois else ({}, 0.0)
            resource_info = None
        b64, w, h, slots = build_wow_composite_image(
            raw_bgr,
            rois,
            overview_max_width=1440,
            overview_max_height=810,
            jpeg_quality=90,
            use_hud_strip=use_strip,
            party_info=party_info,
        )
        party_debug_b64 = build_party_debug_image(raw_bgr, rois.get("PARTY"), party_info) if (party_info and not bridge_info) else ""
        return {
            "ok": True,
            "image_base64": b64,
            "width": w,
            "height": h,
            "active_slots": slots,
            "ocr_texts": ocr_texts,
            "ocr_ms": ocr_ms,
            "party_count": int(party_info["count"]) if party_info else -1,
            "party_group_mode": party_info.get("group_mode") if party_info else "unknown",
            "party_cols": int(party_info.get("cols", 0)) if party_info else 0,
            "party_rows": int(party_info.get("rows", 0)) if party_info else 0,
            "party_confidence": party_info.get("confidence") if party_info else "none",
            "party_debug_base64": party_debug_b64,
            "resource_info": resource_info,
            "bridge_info": bridge_info,
            "bridge_diag": bridge_diag,
        }
