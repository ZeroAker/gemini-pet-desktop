"""On-demand capture and proactive screen check orchestration methods for VisionServiceContext.

Public API: _ContextAnalysisMixin (composed into VisionServiceContext by server.py).
Invariant: Runs 5-layer privacy guard before every capture and logs outcomes via self.record_log.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from vision.config import AppHintRule, match_app_hint, parse_app_hints_list
from vision.game_atlas import summarize_atlas_for_log
from vision.privacy import evaluate_privacy
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline
from vision.wow_vision import detect_wow_version

logger = logging.getLogger("vision.server")


class _ContextAnalysisMixin:
    def _parse_override_hints(raw_hints: Any, fallback: list[AppHintRule]) -> list[AppHintRule]:
        if not isinstance(raw_hints, list):
            return fallback
        return parse_app_hints_list(raw_hints)

    def handle_capture(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        t0 = time.perf_counter()
        mode = str(body.get("mode") or "local_vlm").strip()
        user_prompt = str(body.get("userPrompt") or body.get("user_prompt") or "")
        detail = bool(body.get("detail", True))
        crop_mode = body.get("crop_mode")
        max_w = body.get("max_width")
        max_h = body.get("max_height")
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        active_hints = self._parse_override_hints(body.get("app_hints"), self.get_default_hints())

        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            res = {
                "ok": False,
                "blocked": True,
                "reason": decision.reason,
                "app_title": decision.foreground_title,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "capture", "status": "blocked", "app_title": decision.foreground_title, "reason": decision.reason, "elapsed_ms": res["elapsed_ms"]})
            return res

        wow_version = detect_wow_version(
            decision.foreground_process,
            decision.foreground_exe_path,
            decision.foreground_title,
        )
        wow_profile = self.wow_profile.load() if wow_version else None
        use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
        atlas_profile = (
            None
            if use_wow
            else self.game_atlas.match_profile(
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
        )

        img = self.capturer.capture(
            decision,
            detail=detail,
            max_width_override=int(max_w) if isinstance(max_w, (int, float)) and max_w > 0 else None,
            max_height_override=int(max_h) if isinstance(max_h, (int, float)) and max_h > 0 else None,
            crop_mode_override=str(crop_mode) if crop_mode else None,
            check_diff=False,
            include_raw_bgr=use_wow or bool(atlas_profile),
        )

        # If caller explicitly requests cloud_vision, return the privacy-cropped JPEG without running local VLM
        if mode == "cloud_vision":
            return {
                "ok": True,
                "source": "cloud_vision",
                "app_title": decision.foreground_title,
                "image_base64": img.jpeg_b64,
                "image_mime": "image/jpeg",
                "resolution": f"{img.width}x{img.height}",
                "crop_applied": img.crop_applied,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }

        app_hint = match_app_hint(
            active_hints,
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        effective_identity = (
            f"{app_hint.display_name} ({decision.foreground_process})"
            if app_hint and app_hint.display_name and decision.foreground_process
            else (app_hint.display_name if app_hint and app_hint.display_name else decision.foreground_app_identity)
        )

        if use_wow and wow_version and wow_profile is not None:
            pipe = run_wow_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                wow_version=wow_version,
                wow_profile=wow_profile,
                foreground_title=decision.foreground_title,
                effective_identity=effective_identity,
                proactive=False,
                user_prompt=user_prompt,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
            )
        else:
            pipe = run_generic_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                process_name=decision.foreground_process,
                foreground_title=decision.foreground_title,
                exe_path=decision.foreground_exe_path,
                effective_identity=effective_identity,
                wow_version=wow_version,
                focus_prompt=app_hint.focus_prompt if app_hint else "",
                extra_tags=app_hint.tags if app_hint else None,
                proactive=False,
                user_prompt=user_prompt,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
                atlas_profile=atlas_profile,
            )

        parsed = pipe["parsed"]
        vlm_ms = pipe["vlm_ms"]
        frame_id = pipe["frame_id"]
        vlm_w, vlm_h = pipe["vlm_w"], pipe["vlm_h"]
        wow_roi_slots = pipe["wow_roi_slots"]
        wow_few_shot_count = pipe["few_shot_count"]
        ocr_texts = pipe["ocr_texts"]
        ocr_ms = pipe["ocr_ms"]
        wow_party_info = pipe["wow_party_info"]
        atlas_res = pipe["atlas_res"]

        total_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "capture [%dms | cap=%.1fms vlm=%.0fms | %dx%d crop=%s wow=%s] app=%r",
            int(total_ms),
            img.capture_ms,
            vlm_ms,
            vlm_w,
            vlm_h,
            img.crop_applied,
            wow_version if use_wow else "-",
            effective_identity[:40],
        )
        result: dict[str, Any] = {
            "ok": True,
            "source": "local_vlm",
            "app_title": decision.foreground_title,
            "app_identity": effective_identity,
            "process_name": decision.foreground_process,
            "visible_evidence": parsed.get("visible_evidence", []),
            "summary": parsed.get("summary", ""),
            "mood_hint": parsed.get("mood_hint", "thinking"),
            "resolution": f"{vlm_w}x{vlm_h}",
            "crop_applied": img.crop_applied,
            "elapsed_ms": round(total_ms, 1),
        }
        if use_wow and wow_version:
            result["wow_version"] = wow_version
            result["wow_state"] = parsed.get("wow_state")
        atlas_log = summarize_atlas_for_log(atlas_res)
        if atlas_log:
            result["game_atlas"] = atlas_log
        self.record_log(
            {
                "kind": "capture",
                "status": "ok",
                "frame_id": frame_id,
                "wow_version": wow_version if use_wow else None,
                "wow_state": parsed.get("wow_state") if use_wow else None,
                "wow_roi_slots": wow_roi_slots,
                "wow_few_shot_count": wow_few_shot_count,
                "ocr_texts": ocr_texts,
                "ocr_ms": ocr_ms,
                "wow_ocr_texts": ocr_texts if use_wow else {},
                "wow_ocr_ms": ocr_ms if use_wow else 0.0,
                "wow_party_count": int(wow_party_info["count"]) if wow_party_info else -1,
                "game_atlas": atlas_log,
                "app_title": effective_identity or decision.foreground_title,
                "exe_path": decision.foreground_exe_path,
                "hint_matched": app_hint.display_name if app_hint else "",
                "visible_evidence": parsed.get("visible_evidence", []),
                "summary": result["summary"],
                "mood_hint": result["mood_hint"],
                "keywords": parsed.get("keywords", []),
                "resolution": result["resolution"],
                "crop_applied": img.crop_applied,
                "elapsed_ms": result["elapsed_ms"],
            }
        )
        return result

    def handle_proactive_check(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        t0 = time.perf_counter()
        sensitivity = str(body.get("sensitivity") or "balanced").strip()
        force = bool(body.get("force", False))
        crop_mode = body.get("crop_mode")
        max_w = body.get("max_width")
        max_h = body.get("max_height")
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        active_hints = self._parse_override_hints(body.get("app_hints"), self.get_default_hints())

        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            res = {
                "ok": True,
                "blocked": True,
                "should_react": False,
                "reason": decision.reason,
                "app_title": decision.foreground_title,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "proactive", "status": "blocked", "app_title": decision.foreground_title, "reason": decision.reason, "elapsed_ms": res["elapsed_ms"]})
            return res

        wow_version = detect_wow_version(
            decision.foreground_process,
            decision.foreground_exe_path,
            decision.foreground_title,
        )
        wow_profile = self.wow_profile.load() if wow_version else None
        use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
        atlas_profile = (
            None
            if use_wow
            else self.game_atlas.match_profile(
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
        )

        img = self.capturer.capture(
            decision,
            detail=False,
            max_width_override=int(max_w) if isinstance(max_w, (int, float)) and max_w > 0 else None,
            max_height_override=int(max_h) if isinstance(max_h, (int, float)) and max_h > 0 else None,
            crop_mode_override=str(crop_mode) if crop_mode else None,
            check_diff=True,
            include_raw_bgr=use_wow or bool(atlas_profile),
        )

        # Skip Ollama completely if the screen has not meaningfully changed (0 GPU waste)
        if not force and img.frame_diff < self.settings.capture.frame_diff_threshold:
            res = {
                "ok": True,
                "skipped_static": True,
                "should_react": False,
                "app_title": decision.foreground_title,
                "frame_diff": round(img.frame_diff, 2),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "proactive", "status": "skipped_static", "app_title": decision.foreground_title, "frame_diff": res["frame_diff"], "elapsed_ms": res["elapsed_ms"]})
            return res

        app_hint = match_app_hint(
            active_hints,
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        effective_identity = (
            f"{app_hint.display_name} ({decision.foreground_process})"
            if app_hint and app_hint.display_name and decision.foreground_process
            else (app_hint.display_name if app_hint and app_hint.display_name else decision.foreground_app_identity)
        )

        if use_wow and wow_version and wow_profile is not None:
            pipe = run_wow_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                wow_version=wow_version,
                wow_profile=wow_profile,
                foreground_title=decision.foreground_title,
                effective_identity=effective_identity,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
            )
        else:
            pipe = run_generic_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                process_name=decision.foreground_process,
                foreground_title=decision.foreground_title,
                exe_path=decision.foreground_exe_path,
                effective_identity=effective_identity,
                wow_version=wow_version,
                focus_prompt=app_hint.focus_prompt if app_hint else "",
                extra_tags=app_hint.tags if app_hint else None,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
                atlas_profile=atlas_profile,
            )

        parsed = pipe["parsed"]
        vlm_ms = pipe["vlm_ms"]
        frame_id = pipe["frame_id"]
        vlm_w, vlm_h = pipe["vlm_w"], pipe["vlm_h"]
        wow_roi_slots = pipe["wow_roi_slots"]
        wow_few_shot_count = pipe["few_shot_count"]
        ocr_texts = pipe["ocr_texts"]
        ocr_ms = pipe["ocr_ms"]
        wow_party_info = pipe["wow_party_info"]
        atlas_res = pipe["atlas_res"]

        total_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "proactive [%dms | cap=%.1fms vlm=%.0fms | %dx%d diff=%.1f wow=%s] react=%s app=%r",
            int(total_ms),
            img.capture_ms,
            vlm_ms,
            vlm_w,
            vlm_h,
            img.frame_diff,
            wow_version if use_wow else "-",
            parsed.get("should_react"),
            effective_identity[:40],
        )
        result: dict[str, Any] = {
            "ok": True,
            "should_react": bool(parsed.get("should_react", False)),
            "app_title": decision.foreground_title,
            "app_identity": effective_identity,
            "process_name": decision.foreground_process,
            "visible_evidence": parsed.get("visible_evidence", []),
            "summary": parsed.get("summary", ""),
            "keywords": parsed.get("keywords", []),
            "mood_hint": parsed.get("mood_hint", "caring"),
            "resolution": f"{vlm_w}x{vlm_h}",
            "crop_applied": img.crop_applied,
            "elapsed_ms": round(total_ms, 1),
        }
        if use_wow and wow_version:
            result["wow_version"] = wow_version
            result["wow_state"] = parsed.get("wow_state")
        atlas_log = summarize_atlas_for_log(atlas_res)
        if atlas_log:
            result["game_atlas"] = atlas_log
        log_id = f"lg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        result["log_id"] = log_id
        result["frame_id"] = frame_id
        self.record_log(
            {
                "log_id": log_id,
                "kind": "proactive",
                "status": "react" if result["should_react"] else "quiet",
                "bubble_status": "pending" if (result["should_react"] and result["summary"]) else None,
                "bubble_shown": False if (result["should_react"] and result["summary"]) else None,
                "frame_id": frame_id,
                "wow_version": wow_version if use_wow else None,
                "wow_state": parsed.get("wow_state") if use_wow else None,
                "wow_roi_slots": wow_roi_slots,
                "wow_few_shot_count": wow_few_shot_count,
                "ocr_texts": ocr_texts,
                "ocr_ms": ocr_ms,
                "wow_ocr_texts": ocr_texts if use_wow else {},
                "wow_ocr_ms": ocr_ms if use_wow else 0.0,
                "wow_party_count": int(wow_party_info["count"]) if wow_party_info else -1,
                "game_atlas": atlas_log,
                "sensitivity": sensitivity,
                "app_title": effective_identity or decision.foreground_title,
                "exe_path": decision.foreground_exe_path,
                "hint_matched": app_hint.display_name if app_hint else "",
                "visible_evidence": parsed.get("visible_evidence", []),
                "summary": result["summary"],
                "keywords": result["keywords"],
                "mood_hint": result["mood_hint"],
                "resolution": result["resolution"],
                "crop_applied": img.crop_applied,
                "frame_diff": round(img.frame_diff, 2),
                "elapsed_ms": result["elapsed_ms"],
            }
        )
        return result
