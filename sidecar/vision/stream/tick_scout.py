"""StreamWatcher tick phase 2: scene/static/cooldown gates and single-pass vs Stage-1 scout execution.

Public API: _StreamTickScoutMixin._tick_scout_and_gates.
Invariant: Purely extracted from StreamWatcher.run_single_tick with identical control flow and stats updates.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from vision.error_detector import extract_scene_ocr
from vision.stream.config import resolve_proactive_dims
from vision.stream.frame_diff import build_3frame_strip_jpeg, build_single_lowres_jpeg

logger = logging.getLogger("vision.stream")


class _StreamTickScoutMixin:
    def _tick_scout_and_gates(self, st: dict[str, Any], *, force_scout: bool = False, force_stage2: bool = False) -> tuple[str, dict[str, Any]]:
        ctx, cfg, overrides, decision = st["ctx"], st["cfg"], st["overrides"], st["decision"]
        wow_version, is_game_foreground, win_key, now_ts = st["wow_version"], st["is_game_foreground"], st["win_key"], st["now_ts"]
        scene_policy, window_switched, in_cooldown = st["scene_policy"], st["window_switched"], st["in_cooldown"]
        non_game_ocr_enabled, eff_scene_dwell = st["non_game_ocr_enabled"], st["eff_scene_dwell"]
        scene_in_cooldown, cross_scene_blocked, dwell_elapsed = st["scene_in_cooldown"], st["cross_scene_blocked"], st["dwell_elapsed"]
        crop_mode, img, raw_bgr, global_diff = st["crop_mode"], st["img"], st["raw_bgr"], st["global_diff"]
        ver_rois, roi_diff, bridge_fast_evt, bypass_cooldown = st["ver_rois"], st["roi_diff"], st["bridge_fast_evt"], st["bypass_cooldown"]
        scene_ocr_excerpt, error_signal, error_bypass = st["scene_ocr_excerpt"], st["error_signal"], st["error_bypass"]
        active_scene_fp, pipeline_mode = st["active_scene_fp"], st["pipeline_mode"]
        # Non-game scene-policy gates (quiet-by-default, dwell, scroll, dedup, cooldown)
        sensitivity = str(overrides.get("sensitivity") or cfg.get("sensitivity") or "balanced")
        if not is_game_foreground and not force_scout and not force_stage2 and not error_bypass:
            if active_scene_fp and active_scene_fp in self._scene_fingerprints:
                with self._lock:
                    self._stats["skipped_static"] += 1
                    self._stats["last_skip_reason"] = f"dup_scene:{scene_policy.scene_type}"
                return ("stop", {"ok": True, "stage": "skipped_duplicate_scene", "scene_type": scene_policy.scene_type})
            if scene_in_cooldown or cross_scene_blocked:
                with self._lock:
                    self._stats["skipped_cooldown"] += 1
                    self._stats["last_skip_reason"] = f"cooldown:{scene_policy.scene_type}"
                return ("stop", {"ok": True, "stage": "skipped_cooldown", "scene_type": scene_policy.scene_type})
            if scene_policy.quiet_by_default and sensitivity != "chatty":
                # Terminal/IDE/Chat stay quiet during routine work (coding_ide allows a gentle check-in after >=20 real mins in the IDE, even across file tab switches)
                session_elapsed = max(0.0, now_ts - self._scene_session_since) if self._scene_session_since > 0 else 0.0
                allow_long_session_checkin = scene_policy.scene_type == "coding_ide" and session_elapsed >= 1200.0
                if not allow_long_session_checkin:
                    with self._lock:
                        self._stats["skipped_static"] += 1
                        self._stats["last_skip_reason"] = f"quiet_scene:{scene_policy.scene_type}"
                    return ("stop", {"ok": True, "stage": "skipped_quiet_scene", "scene_type": scene_policy.scene_type})
            if dwell_elapsed < eff_scene_dwell:
                with self._lock:
                    self._stats["last_skip_reason"] = f"dwell:{scene_policy.scene_type}"
                return ("stop", {"ok": True, "stage": "skipped_dwell", "scene_type": scene_policy.scene_type})
            if scene_policy.require_change_after_dwell and not self._scene_scroll_seen:
                with self._lock:
                    self._stats["skipped_static"] += 1
                    self._stats["last_skip_reason"] = f"await_scroll:{scene_policy.scene_type}"
                return ("stop", {"ok": True, "stage": "skipped_await_scroll", "scene_type": scene_policy.scene_type})

        # Gate 1: Static screen skip (0 GPU LLM cost — unless Bridge/error detected or non-game dwell just matured!)
        session_elapsed_g1 = max(0.0, now_ts - self._scene_session_since) if self._scene_session_since > 0 else 0.0
        non_game_dwell_ready = (
            (not is_game_foreground)
            and (not scene_policy.quiet_by_default or (scene_policy.scene_type == "coding_ide" and session_elapsed_g1 >= 1200.0))
            and dwell_elapsed >= eff_scene_dwell
            and (not scene_policy.require_change_after_dwell or self._scene_scroll_seen)
            and (active_scene_fp not in self._scene_fingerprints)
        )
        if (
            not force_scout
            and not window_switched
            and bridge_fast_evt is None
            and not error_bypass
            and not non_game_dwell_ready
            and global_diff < float(cfg["diff_threshold"])
            and roi_diff < float(cfg["roi_diff_threshold"])
        ):
            with self._lock:
                self._stats["skipped_static"] += 1
                self._stats["last_skip_reason"] = "static"
            return ("stop", {"ok": True, "stage": "skipped_static", "global_diff": round(global_diff, 2), "roi_diff": round(roi_diff, 2)})

        # Gate 1.5: Respect scout interval!
        interval_sec = float(cfg.get("interval_sec", 4.0))
        effective_interval = max(interval_sec, 12.0) if is_game_foreground else max(interval_sec, 3.0)
        is_spike = (
            (window_switched and win_key != self._last_evaluated_win_key)
            or bridge_fast_evt is not None
            or error_bypass
            or non_game_dwell_ready
            or (bool(ver_rois) and roi_diff >= max(8.0, float(cfg["roi_diff_threshold"]) * 3.0))
            or (not is_game_foreground and global_diff >= max(16.0, float(cfg["diff_threshold"]) * 7.0))
        )
        if not force_scout and not is_spike and self._last_scout_at > 0 and (now_ts - self._last_scout_at) < effective_interval:
            return ("stop", {"ok": True, "stage": "interval_wait"})

        # Gate 2: Cooldown check (Player Death / OT / non-game error_crash BYPASSES cooldown immediately!)
        if is_game_foreground and not force_scout and not bypass_cooldown and in_cooldown:
            with self._lock:
                self._stats["skipped_cooldown"] += 1
                self._stats["last_skip_reason"] = "cooldown"
            return ("stop", {"ok": True, "stage": "skipped_cooldown"})

        # On-demand OCR for reading_docs / shopping_compare right before VLM (saves CPU while waiting for dwell)
        if (
            not is_game_foreground
            and not scene_ocr_excerpt
            and scene_policy.enable_ocr
            and non_game_ocr_enabled
        ):
            scene_ocr_excerpt, _ = extract_scene_ocr(
                ctx.ocr_engine,
                raw_bgr,
                scene_policy.scene_type,
                max_chars=600,
            )

        # Copy frame only now that we're actually going to run VLM inference
        raw_bgr_copy = raw_bgr.copy()
        self._last_scout_at = now_ts
        self._last_evaluated_win_key = win_key

        active_hints = ctx._parse_override_hints(overrides.get("app_hints"), ctx.get_default_hints())
        from vision.config import match_app_hint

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
        ollama_url = str(overrides.get("ollama_url") or "") or None
        model_name = str(overrides.get("model") or "") or None

        # SINGLE-PASS FAST PATH (default): skip Stage-1 scout and run 1 compact VLM inference directly!
        use_single_pass = (pipeline_mode == "single_pass") and not force_stage2
        if use_single_pass:
            if bridge_fast_evt is not None:
                used_mode = "bridge_death_instant" if bypass_cooldown else "bridge_fast"
                scout_res = {
                    "trigger": True,
                    "event_type": bridge_fast_evt[0],
                    "reason": bridge_fast_evt[1],
                    "bypass_cooldown": bypass_cooldown,
                }
            elif error_bypass and error_signal is not None:
                used_mode = "ocr_error_fast"
                scout_res = {
                    "trigger": True,
                    "event_type": "error_crash",
                    "reason": f"偵測報錯：{str(error_signal.get('matched_token') or 'error')[:16]}",
                    "bypass_cooldown": True,
                }
            else:
                used_mode = "single_pass"
                scout_res = {
                    "trigger": True,
                    "event_type": "window_switch" if window_switched else "screen_change",
                    "reason": "視窗穩定切換" if window_switched else "畫面變化直讀",
                    "bypass_cooldown": False,
                }
            scout_ms = 0.0
            triggered = True
            hires_raw_bgr = raw_bgr_copy
            hires_base_b64 = ""
            hires_w, hires_h = int(raw_bgr_copy.shape[1]), int(raw_bgr_copy.shape[0])
            sw, sh = resolve_proactive_dims(cfg, overrides, ctx.settings.capture, fast_mode=True)
            fast_proactive_flag = not (error_bypass or scene_policy.scene_type in ("reading_docs", "shopping_compare"))
        else:
            fast_proactive_flag = False
            # Legacy Stage 1: Build low-res single frame OR 3-frame temporal strip
            stage1_mode = str(cfg.get("stage1_mode") or "single_lowres")
            if stage1_mode == "strip_3frame" and len(self._rolling_buffer) >= 2:
                scout_b64, scout_bytes, sw, sh = build_3frame_strip_jpeg(list(self._rolling_buffer))
                used_mode = "strip_3frame"
            else:
                scout_b64, scout_bytes, sw, sh = build_single_lowres_jpeg(
                    raw_bgr_copy,
                    max_w=int(cfg.get("scout_max_width", 640)),
                    max_h=int(cfg.get("scout_max_height", 360)),
                )
                used_mode = "single_lowres"

            with self._lock:
                self._last_scout_jpeg = scout_bytes

            if bridge_fast_evt is not None and not force_stage2:
                used_mode = "bridge_death_instant" if bypass_cooldown else "bridge_fast"
                scout_res = {
                    "trigger": True,
                    "event_type": bridge_fast_evt[0],
                    "reason": bridge_fast_evt[1],
                    "bypass_cooldown": bypass_cooldown,
                }
                scout_ms = 0.1
            else:
                scout_res, scout_ms = ctx.vlm.scout_frame(
                    scout_b64,
                    stage1_mode=used_mode,
                    app_identity=effective_identity,
                    wow_version=wow_version,
                    sensitivity=sensitivity,
                    ollama_url=ollama_url,
                    model=model_name,
                )
            with self._lock:
                self._stats["scout_calls"] += 1
                self._stats["last_scout_ms"] = round(scout_ms, 1)
                self._stats["last_scout_result"] = {
                    **scout_res,
                    "mode": used_mode,
                    "resolution": f"{sw}x{sh}",
                    "ts": time.strftime("%H:%M:%S"),
                }

            triggered = bool(scout_res.get("trigger")) or force_stage2
            ctx.record_stream_log(
                {
                    "kind": "stream",
                    "status": "trigger" if triggered else "pass",
                    "wow_version": wow_version,
                    "scout_event": scout_res.get("event_type", "none"),
                    "scout_reason": scout_res.get("reason", ""),
                    "scout_mode": used_mode,
                    "scout_ms": round(scout_ms, 1),
                    "sensitivity": sensitivity,
                    "app_title": effective_identity or decision.foreground_title,
                    "hint_matched": app_hint.display_name if app_hint else "",
                    "resolution": f"{sw}x{sh}",
                    "frame_diff": round(max(global_diff, roi_diff), 2),
                    "elapsed_ms": round(scout_ms, 1),
                    "summary": (
                        f"⚡ 命中事件 [{scout_res.get('event_type')}]：{scout_res.get('reason') or '交由 Stage 2 精讀'}"
                        if triggered
                        else f"略過（{scout_res.get('reason') or '一般畫面無明顯亮點'}）"
                    ),
                }
            )
            if not triggered:
                return (
                    "stop",
                    {
                        "ok": True,
                        "stage": "stage1_pass",
                        "scout": scout_res,
                        "scout_ms": round(scout_ms, 1),
                        "mode": used_mode,
                    },
                )

            hires_raw_bgr = raw_bgr_copy
            hires_base_b64 = img.jpeg_b64
            hires_w, hires_h = int(raw_bgr_copy.shape[1]), int(raw_bgr_copy.shape[0])

            if cfg.get("hires_source") == "fresh_capture":
                fresh = ctx.capturer.capture(
                    decision,
                    detail=True,
                    max_width_override=int(overrides.get("max_width") or 1920),
                    max_height_override=int(overrides.get("max_height") or 1080),
                    crop_mode_override=str(crop_mode),
                    check_diff=False,
                    include_raw_bgr=True,
                    copy_crop=True,
                )
                if fresh.raw_bgr is not None:
                    hires_raw_bgr = fresh.raw_bgr
                hires_base_b64 = fresh.jpeg_b64
                hires_w, hires_h = fresh.width, fresh.height

        return (
            "continue",
            {
                **st, "sensitivity": sensitivity, "scene_ocr_excerpt": scene_ocr_excerpt,
                "app_hint": app_hint, "effective_identity": effective_identity,
                "ollama_url": ollama_url, "model_name": model_name, "use_single_pass": use_single_pass,
                "used_mode": used_mode, "scout_res": scout_res, "scout_ms": scout_ms,
                "hires_raw_bgr": hires_raw_bgr, "hires_base_b64": hires_base_b64,
                "hires_w": hires_w, "hires_h": hires_h, "fast_proactive_flag": fast_proactive_flag,
            },
        )
