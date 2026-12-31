"""StreamWatcher tick phase 3: Stage-2 / single-pass pipeline analysis, freshness check, and event emission.

Public API: _StreamTickAnalyzeMixin._tick_analyze_and_emit.
Invariant: Purely extracted from StreamWatcher.run_single_tick with identical event payload and log schema.
"""
from __future__ import annotations

import base64
import logging
import time
import uuid
from typing import Any

import cv2

from vision.game_atlas import summarize_atlas_for_log
from vision.stream.config import (
    BRIDGE_OT_EVENTS,
    BRIDGE_URGENT_INSTANT_EVENTS,
    NON_GAME_QUIET_TTL_SEC,
    resolve_proactive_dims,
)
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline

logger = logging.getLogger("vision.stream")


class _StreamTickAnalyzeMixin:
    def _tick_analyze_and_emit(self, st: dict[str, Any], *, force_stage2: bool = False) -> dict[str, Any]:
        ctx, cfg, overrides, decision = st["ctx"], st["cfg"], st["overrides"], st["decision"]
        wow_version, is_game_foreground, scene_policy = st["wow_version"], st["is_game_foreground"], st["scene_policy"]
        captured_at_ms, img, global_diff, wow_profile, roi_diff = st["captured_at_ms"], st["img"], st["global_diff"], st["wow_profile"], st["roi_diff"]
        prev_bridge_snapshot, curr_bridge, bypass_cooldown = st["prev_bridge_snapshot"], st["curr_bridge"], st["bypass_cooldown"]
        scene_ocr_excerpt, error_bypass, active_scene_fp = st["scene_ocr_excerpt"], st["error_bypass"], st["active_scene_fp"]
        sensitivity, app_hint, effective_identity = st["sensitivity"], st["app_hint"], st["effective_identity"]
        ollama_url, model_name, use_single_pass, used_mode = st["ollama_url"], st["model_name"], st["use_single_pass"], st["used_mode"]
        scout_res, scout_ms, hires_raw_bgr, hires_base_b64 = st["scout_res"], st["scout_ms"], st["hires_raw_bgr"], st["hires_base_b64"]
        hires_w, hires_h, fast_proactive_flag = st["hires_w"], st["hires_h"], st["fast_proactive_flag"]
        # Stage 2 (or single-pass compact analysis)
        t_hi = time.perf_counter()

        target_w, target_h = resolve_proactive_dims(cfg, overrides, ctx.settings.capture, fast_mode=fast_proactive_flag)
        if not is_game_foreground and (error_bypass or scene_policy.scene_type in ("terminal", "coding_ide", "reading_docs", "shopping_compare")):
            target_w = max(target_w, scene_policy.vlm_max_width)
            target_h = max(target_h, scene_policy.vlm_max_height)
        target_q = max(85, ctx.settings.capture.jpeg_quality) if target_w >= 1280 else (80 if fast_proactive_flag else ctx.settings.capture.jpeg_quality)

        use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
        if use_wow and wow_version and wow_profile is not None:
            if not hires_base_b64 and hires_raw_bgr is not None:
                hires_base_b64, hires_w, hires_h, _, _ = ctx.capturer.encode_jpeg_b64(
                    hires_raw_bgr,
                    max_w=target_w,
                    max_h=target_h,
                    jpeg_quality=target_q,
                )
            scout_evt_type = str(scout_res.get("event_type") or "").strip().lower()
            is_bridge_instant = (
                used_mode in ("bridge_fast", "bridge_death_instant")
                and scout_evt_type in BRIDGE_URGENT_INSTANT_EVENTS
                and not force_stage2
            )
            pipe = run_wow_analysis_pipeline(
                ctx,
                raw_bgr=hires_raw_bgr,
                base_jpeg_b64=hires_base_b64,
                width=hires_w,
                height=hires_h,
                wow_version=wow_version,
                wow_profile=wow_profile,
                foreground_title=decision.foreground_title,
                effective_identity=effective_identity,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=ctx.get_active_vlm_prompts(overrides.get("vlm_prompts")),
                ollama_url=ollama_url,
                model=model_name,
                pre_bridge_info=curr_bridge,
                is_bridge_instant=is_bridge_instant,
                instant_event_type=str(scout_res.get("event_type") or ""),
                instant_reason=str(scout_res.get("reason") or ""),
                harvest_stage_b=True,
                fast_proactive=fast_proactive_flag,
                overview_max_width=target_w,
                overview_max_height=target_h,
            )
        else:
            scale = min(1.0, target_w / max(1, hires_raw_bgr.shape[1]), target_h / max(1, hires_raw_bgr.shape[0]))
            hi_img = (
                cv2.resize(
                    hires_raw_bgr,
                    (max(320, int(round(hires_raw_bgr.shape[1] * scale))), max(180, int(round(hires_raw_bgr.shape[0] * scale)))),
                    interpolation=cv2.INTER_AREA,
                )
                if scale < 0.999
                else hires_raw_bgr
            )
            ok_enc, enc_buf = cv2.imencode(".jpg", hi_img, [int(cv2.IMWRITE_JPEG_QUALITY), target_q])
            hi_bytes = enc_buf.tobytes() if ok_enc else b""
            hi_b64 = base64.b64encode(hi_bytes).decode("ascii") if hi_bytes else hires_base_b64
            if use_single_pass and hi_bytes:
                with self._lock:
                    self._last_scout_jpeg = hi_bytes
            hires_w, hires_h = int(hi_img.shape[1]), int(hi_img.shape[0])
            pipe = run_generic_analysis_pipeline(
                ctx,
                raw_bgr=hires_raw_bgr,
                base_jpeg_b64=hi_b64,
                width=hires_w,
                height=hires_h,
                process_name=decision.foreground_process,
                foreground_title=decision.foreground_title,
                exe_path=decision.foreground_exe_path,
                effective_identity=effective_identity,
                wow_version=wow_version,
                focus_prompt=app_hint.focus_prompt if app_hint else "",
                extra_tags=app_hint.tags if app_hint else None,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=ctx.get_active_vlm_prompts(overrides.get("vlm_prompts")),
                ollama_url=ollama_url,
                model=model_name,
                harvest_stage_b=True,
                fast_proactive=fast_proactive_flag,
                scene_type=scene_policy.scene_type,
                ocr_excerpt=scene_ocr_excerpt,
                vlm_num_predict=scene_policy.vlm_num_predict if not is_game_foreground else None,
                summary_max_chars=scene_policy.summary_max_chars,
            )

        parsed = pipe["parsed"]
        hires_vlm_ms = pipe["vlm_ms"]
        frame_id = pipe["frame_id"]
        hires_w, hires_h = pipe["vlm_w"], pipe["vlm_h"]
        wow_roi_slots = pipe["wow_roi_slots"]
        wow_few_shot_count = pipe["few_shot_count"]
        ocr_texts = pipe["ocr_texts"]
        ocr_ms = pipe["ocr_ms"]
        wow_party_info = pipe["wow_party_info"]
        atlas_res = pipe["atlas_res"]

        hires_total_ms = (time.perf_counter() - t_hi) * 1000.0
        final_summary = str(parsed.get("summary") or "").strip()
        if bypass_cooldown and not final_summary:
            final_summary = "主人剛剛在魔獸世界中角色陣亡／變成靈魂狀態！"

        # Freshness check: drop event if analysis took too long or user switched away (unless force/urgent!)
        age_ms = max(0, int(time.time() * 1000) - captured_at_ms)
        max_stale_ms = int(round(float(cfg.get("max_stale_sec", 12.0)) * 1000.0))
        is_stale = (not force_stage2 and not bypass_cooldown and age_ms > max_stale_ms)
        should_react = True if (force_stage2 or bypass_cooldown) else bool(parsed.get("should_react", True))
        if is_stale:
            should_react = False
            with self._lock:
                self._stats["skipped_stale"] += 1
                self._stats["last_skip_reason"] = f"stale:{age_ms}ms"

        log_id = f"lg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        if should_react and final_summary:
            now_done = time.time()
            self._last_trigger_at = now_done
            self._last_trigger_log_id = log_id
            self._last_trigger_scene_type = scene_policy.scene_type
            self._last_trigger_scene_ts = now_done
            self._last_trigger_by_scene[scene_policy.scene_type] = now_done
            if active_scene_fp and not is_game_foreground:
                self._scene_fingerprints[active_scene_fp] = now_done + float(scene_policy.fingerprint_ttl_sec)
            if error_bypass:
                self._last_error_bypass_at = now_done
            if str(scout_res.get("event_type") or "").strip().lower() == "player_death":
                self._last_death_react_at = self._last_trigger_at
            if str(scout_res.get("event_type") or "").strip().lower() in BRIDGE_OT_EVENTS:
                self._last_ot_react_at = self._last_trigger_at
        elif (not should_react) and (not is_stale) and active_scene_fp and (not is_game_foreground):
            quiet_ttl = float(cfg.get("non_game_quiet_ttl_sec", NON_GAME_QUIET_TTL_SEC))
            if quiet_ttl > 0:
                self._scene_fingerprints[active_scene_fp] = time.time() + quiet_ttl

        state_delta_text = ""
        if use_wow and curr_bridge:
            try:
                from vision.wow_bridge import build_bridge_state_delta
                state_delta_text = build_bridge_state_delta(prev_bridge_snapshot, curr_bridge)
            except Exception:
                state_delta_text = ""
        elif atlas_res and atlas_res.get("ok"):
            try:
                from vision.game_atlas import build_atlas_state_delta
                state_delta_text = build_atlas_state_delta(self._prev_atlas_summary, atlas_res)
                self._prev_atlas_summary = {
                    "game_id": atlas_res.get("game_id", ""),
                    "active_character": atlas_res.get("active_character"),
                    "other_entities": atlas_res.get("other_entities") or [],
                    "ocr_texts": atlas_res.get("ocr_texts") or {},
                }
            except Exception:
                state_delta_text = ""

        event_payload: dict[str, Any] = {
            "ok": True,
            "log_id": log_id,
            "frame_id": frame_id,
            "source": "stream_single_pass" if use_single_pass else "stream_2stage",
            "should_react": should_react,
            "bypass_cooldown": bypass_cooldown,
            "captured_at_ms": captured_at_ms,
            "frame_age_ms": age_ms,
            "scene_type": scene_policy.scene_type,
            "scene_fingerprint": active_scene_fp,
            "ocr_excerpt": scene_ocr_excerpt[:600] if scene_ocr_excerpt else "",
            "state_delta": state_delta_text[:200] if state_delta_text else "",
            "game_scene_mode": str(parsed.get("game_scene_mode") or ""),
            "tension": str(parsed.get("tension") or ""),
            "scout_event": scout_res.get("event_type", "interesting_moment"),
            "scout_reason": scout_res.get("reason", ""),
            "scout_mode": used_mode,
            "scout_ms": round(scout_ms, 1),
            "app_title": decision.foreground_title,
            "app_identity": effective_identity,
            "process_name": decision.foreground_process,
            "visible_evidence": parsed.get("visible_evidence", []),
            "summary": final_summary,
            "keywords": parsed.get("keywords", []),
            "mood_hint": parsed.get("mood_hint") or ("caring" if bypass_cooldown else "excited"),
            "resolution": f"{hires_w}x{hires_h}",
            "crop_applied": img.crop_applied,
            "elapsed_ms": round(scout_ms + hires_total_ms, 1),
        }
        if use_wow and wow_version:
            event_payload["wow_version"] = wow_version
            event_payload["wow_state"] = parsed.get("wow_state")
        atlas_log = summarize_atlas_for_log(atlas_res)
        if atlas_log:
            event_payload["game_atlas"] = atlas_log

        with self._event_cond:
            if should_react and final_summary:
                self._stats["triggers"] += 1
                self._pending_events.append(event_payload)
                self._event_cond.notify_all()
            self._stats["last_hires_ms"] = round(hires_vlm_ms, 1)
            if use_single_pass:
                self._stats["last_scout_result"] = {
                    "trigger": should_react,
                    "event_type": event_payload["scout_event"],
                    "reason": ("逾時略過" if is_stale else ("已觸發" if should_react else "略過"))[:20],
                    "mode": used_mode,
                    "resolution": f"{hires_w}x{hires_h}",
                    "ts": time.strftime("%H:%M:%S"),
                }

        will_emit_event = bool(event_payload["should_react"] and final_summary)
        ctx.record_log(
            {
                "log_id": log_id,
                "kind": "proactive",
                "source": "stream_2stage",
                "status": "react" if event_payload["should_react"] else "quiet",
                "bubble_status": "pending" if will_emit_event else None,
                "bubble_shown": False if will_emit_event else None,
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
                "scout_event": scout_res.get("event_type"),
                "scout_reason": scout_res.get("reason"),
                "scout_mode": used_mode,
                "scout_ms": round(scout_ms, 1),
                "sensitivity": sensitivity,
                "app_title": effective_identity or decision.foreground_title,
                "exe_path": decision.foreground_exe_path,
                "hint_matched": app_hint.display_name if app_hint else "",
                "visible_evidence": event_payload["visible_evidence"],
                "summary": event_payload["summary"],
                "keywords": event_payload["keywords"],
                "mood_hint": event_payload["mood_hint"],
                "resolution": event_payload["resolution"],
                "crop_applied": img.crop_applied,
                "frame_diff": round(max(global_diff, roi_diff), 2),
                "elapsed_ms": event_payload["elapsed_ms"],
            }
        )
        logger.info(
            "stream-2stage [scout=%.0fms (%s:%s) -> hires=%.0fms | %dx%d] react=%s app=%r",
            scout_ms,
            used_mode,
            scout_res.get("event_type"),
            hires_vlm_ms,
            hires_w,
            hires_h,
            event_payload["should_react"],
            effective_identity[:40],
        )
        return {"ok": True, "stage": "stage2_triggered", "event": event_payload}
