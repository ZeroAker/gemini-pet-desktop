"""StreamWatcher tick phase 1: privacy, noise gate, scene timing, capture, diff, Bridge, and OCR error bypass.

Public API: _StreamTickPrecheckMixin._tick_precheck.
Invariant: Purely extracted from StreamWatcher.run_single_tick with identical control flow and stats updates.
"""
from __future__ import annotations

import logging
import time
from typing import Any

import cv2
import numpy as np

from vision.error_detector import detect_error_signal, extract_scene_ocr
from vision.privacy import evaluate_noise_window, evaluate_privacy
from vision.scene_classifier import build_scene_fingerprint, classify_scene
from vision.stream.config import (
    BRIDGE_DEATH_COOLDOWN_SEC,
    BRIDGE_OT_COOLDOWN_SEC,
    BRIDGE_OT_EVENTS,
    BRIDGE_OT_MIN_GROUP,
)
from vision.stream.frame_diff import compute_roi_max_diff_from_grays, extract_roi_grays
from vision.wow_bridge import decode_wow_bridge, detect_bridge_fast_trigger
from vision.wow_vision import detect_wow_version

logger = logging.getLogger("vision.stream")


class _StreamTickPrecheckMixin:
    def _tick_precheck(self, *, force_scout: bool = False, force_stage2: bool = False) -> tuple[str, dict[str, Any]]:
        ctx = self._ctx_getter()
        ctx.reload_settings_if_changed()
        cfg = self.config_store.load()
        with self._lock:
            overrides = dict(self._runtime_overrides)
            self._stats["ticks"] += 1
            self._stats["last_tick_ts"] = time.strftime("%H:%M:%S")
            self._stats["last_error"] = ""

        extra_kw = overrides.get("privacy_keywords") if isinstance(overrides.get("privacy_keywords"), list) else None
        decision = evaluate_privacy(ctx.settings.privacy, extra_keywords=extra_kw)
        self._last_was_settling = False
        if decision.blocked:
            with self._lock:
                self._stats["skipped_blocked"] += 1
                self._stats["last_skip_reason"] = decision.reason
                self._rolling_buffer.clear()
                self._prev_thumb_gray = None
                self._prev_roi_grays = {}
            return ("stop", {"ok": True, "stage": "privacy_blocked", "reason": decision.reason})

        # Gate 0: Ignore OS shell overlays (Alt-Tab 工作切換, 系統盤溢位視窗, Start Menu, tiny popups) with 0 DXGI cost!
        if not force_scout and not force_stage2:
            noise_reason = evaluate_noise_window(decision)
            if noise_reason:
                with self._lock:
                    self._stats["skipped_noise"] += 1
                    self._stats["last_skip_reason"] = noise_reason
                return ("stop", {"ok": True, "stage": "skipped_noise", "reason": noise_reason})

        wow_version = detect_wow_version(
            decision.foreground_process,
            decision.foreground_exe_path,
            decision.foreground_title,
        )
        if cfg.get("wow_only") and not wow_version and not force_scout:
            return ("stop", {"ok": True, "stage": "skipped_non_wow", "app": decision.foreground_title})

        atlas_matched = (not wow_version) and (
            ctx.game_atlas.match_profile(
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
            is not None
        )
        self._last_was_non_wow_game = bool(atlas_matched)
        is_game_foreground = bool(wow_version or atlas_matched)
        with self._lock:
            self._last_is_game_fg = is_game_foreground
            self._last_fg_process = str(decision.foreground_process or "") if is_game_foreground else ""
        win_key = f"{decision.foreground_process}|{decision.foreground_title}"
        now_ts = time.time()

        # Prune expired dedup fingerprints
        if self._scene_fingerprints:
            self._scene_fingerprints = {
                fp: exp for fp, exp in self._scene_fingerprints.items() if exp > now_ts
            }

        scene_policy = classify_scene(
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
            wow_version=wow_version,
            atlas_matched=atlas_matched,
        )
        scene_dwell_fp = build_scene_fingerprint(
            scene_policy.scene_type,
            decision.foreground_process,
            decision.foreground_title,
        )
        if not is_game_foreground:
            session_key = f"{scene_policy.scene_type}|{(decision.foreground_process or '').lower()}"
            if session_key != self._scene_session_key:
                self._scene_session_key = session_key
                self._scene_session_since = now_ts
            if scene_dwell_fp != self._scene_dwell_key:
                self._scene_dwell_key = scene_dwell_fp
                self._scene_dwell_since = now_ts
                self._scene_scroll_seen = False
        else:
            self._scene_dwell_key = ""
            self._scene_dwell_since = 0.0
            self._scene_session_key = ""
            self._scene_session_since = 0.0
            self._scene_scroll_seen = False

        # Window-switch settle/debounce: wait settle_sec after Alt-Tab/focus switch before capturing!
        settle_sec = float(cfg.get("settle_sec", 1.8))
        if win_key != self._last_window_key:
            if not force_scout and not force_stage2:
                if win_key != self._pending_switch_key:
                    self._pending_switch_key = win_key
                    self._pending_switch_since = now_ts
                    self._last_was_settling = True
                    with self._lock:
                        self._stats["skipped_settling"] += 1
                        self._stats["last_skip_reason"] = "window_settling"
                    return ("stop", {"ok": True, "stage": "skipped_settling", "app": decision.foreground_title})
                if (now_ts - self._pending_switch_since) < settle_sec:
                    self._last_was_settling = True
                    with self._lock:
                        self._stats["skipped_settling"] += 1
                    return ("stop", {"ok": True, "stage": "skipped_settling", "app": decision.foreground_title})
            window_switched = bool(self._last_window_key)
            self._pending_switch_key = ""
            self._pending_switch_since = 0.0
        else:
            window_switched = False
            self._pending_switch_key = ""

        # Pre-capture fast cooldown / dedup skip:
        # - Non-WoW games keep global cooldown protection (0 DXGI/DINOv2 during cooldown).
        # - Non-game apps use scene-level cooldown & dedup, while terminal/IDE allow OCR error fast-path even during cooldown!
        eff_cooldown = self._effective_cooldown_sec(cfg, overrides)
        in_cooldown = self._last_trigger_at > 0 and (now_ts - self._last_trigger_at) < eff_cooldown
        self._last_in_cooldown = bool(in_cooldown)
        non_game_ocr_enabled = bool(cfg.get("non_game_ocr_enabled", True))
        min_cross_scene_gap = float(cfg.get("min_cross_scene_gap_sec", 25))
        eff_scene_cooldown, eff_scene_dwell = self._resolve_scene_timing(scene_policy, cfg, float(eff_cooldown))
        last_scene_trigger = self._last_trigger_by_scene.get(scene_policy.scene_type, 0.0)
        scene_in_cooldown = last_scene_trigger > 0 and (now_ts - last_scene_trigger) < eff_scene_cooldown
        cross_scene_blocked = self._last_trigger_at > 0 and (now_ts - self._last_trigger_at) < min_cross_scene_gap
        dwell_elapsed = max(0.0, now_ts - self._scene_dwell_since) if self._scene_dwell_since > 0 else 0.0
        can_check_error_bypass = (
            (not is_game_foreground)
            and scene_policy.allow_error_bypass
            and scene_policy.enable_ocr
            and non_game_ocr_enabled
        )

        if (
            not wow_version
            and not force_scout
            and not force_stage2
        ):
            if atlas_matched and in_cooldown:
                with self._lock:
                    self._stats["skipped_cooldown"] += 1
                    self._stats["last_app"] = decision.foreground_title[:80]
                    self._stats["last_skip_reason"] = "cooldown"
                return ("stop", {"ok": True, "stage": "skipped_cooldown"})
            if not is_game_foreground and not can_check_error_bypass:
                if scene_dwell_fp in self._scene_fingerprints:
                    with self._lock:
                        self._stats["skipped_static"] += 1
                        self._stats["last_app"] = decision.foreground_title[:80]
                        self._stats["last_skip_reason"] = f"dup_scene:{scene_policy.scene_type}"
                    return ("stop", {"ok": True, "stage": "skipped_duplicate_scene", "scene_type": scene_policy.scene_type})
                if scene_in_cooldown or cross_scene_blocked:
                    with self._lock:
                        self._stats["skipped_cooldown"] += 1
                        self._stats["last_app"] = decision.foreground_title[:80]
                        self._stats["last_skip_reason"] = f"cooldown:{scene_policy.scene_type}"
                    return ("stop", {"ok": True, "stage": "skipped_cooldown", "scene_type": scene_policy.scene_type})
                if (not scene_policy.require_change_after_dwell) and dwell_elapsed < eff_scene_dwell:
                    with self._lock:
                        self._stats["last_app"] = decision.foreground_title[:80]
                        self._stats["last_skip_reason"] = f"dwell:{scene_policy.scene_type}"
                    return ("stop", {"ok": True, "stage": "skipped_dwell", "scene_type": scene_policy.scene_type})

        # Stage 0: Zero-copy DXGI view in RAM (~1-3ms, no 33MB full-frame copy!)
        captured_at_ms = int(now_ts * 1000)
        crop_mode = overrides.get("crop_mode") or ctx.settings.capture.crop_mode
        img = ctx.capturer.capture(
            decision,
            detail=False,
            crop_mode_override=str(crop_mode),
            check_diff=False,
            include_raw_bgr=True,
            encode_jpeg=False,
            copy_crop=False,
        )
        raw_bgr = img.raw_bgr
        if raw_bgr is None:
            return ("stop", {"ok": False, "error": "No raw BGR frame captured"})

        if window_switched:
            self._rolling_buffer.clear()
            self._prev_thumb_gray = None
            self._prev_roi_grays = {}
        self._last_window_key = win_key

        # Compute global diff + tiny WoW ROI diff (NO 4K frame retained in RAM!)
        thumb = cv2.resize(raw_bgr, (160, 90), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
        global_diff = 99.0 if self._prev_thumb_gray is None else float(np.mean(cv2.absdiff(gray, self._prev_thumb_gray)))

        wow_profile = ctx.wow_profile.load() if wow_version else None
        ver_rois = ((wow_profile or {}).get("rois") or {}).get(wow_version or "") or {}
        curr_roi_grays = extract_roi_grays(raw_bgr, ver_rois) if ver_rois else {}
        roi_diff = compute_roi_max_diff_from_grays(self._prev_roi_grays, curr_roi_grays) if curr_roi_grays else 0.0

        # 0.05ms GeminiPetBridge decode & instant event fast-trigger (death/OT/tank-lost-aggro/boss/loot/zone!)
        death_cooldown_sec = float(cfg.get("wow_death_cooldown_sec", BRIDGE_DEATH_COOLDOWN_SEC))
        ot_cooldown_sec = float(cfg.get("wow_ot_cooldown_sec", BRIDGE_OT_COOLDOWN_SEC))
        ot_min_group = int(cfg.get("wow_ot_min_group", BRIDGE_OT_MIN_GROUP))
        prev_bridge_snapshot = self._prev_wow_bridge
        curr_bridge = decode_wow_bridge(raw_bgr) if wow_version else None
        bridge_fast_evt: tuple[str, str, bool] | None = None
        curr_is_dead = False
        if curr_bridge:
            ctx.update_wow_bridge(curr_bridge)
            curr_is_dead = bool((curr_bridge.get("player") or {}).get("is_dead"))
            bridge_fast_evt = detect_bridge_fast_trigger(
                self._prev_wow_bridge,
                curr_bridge,
                ot_min_group=ot_min_group,
            )
            self._prev_wow_bridge = curr_bridge
            if not curr_is_dead:
                self._death_episode_active = False
        elif window_switched:
            self._prev_wow_bridge = None

        if bridge_fast_evt is not None and bridge_fast_evt[0] == "player_death":
            in_same_death_episode = self._death_episode_active
            in_death_cooldown = (
                death_cooldown_sec <= 0
                or (self._last_death_react_at > 0 and (now_ts - self._last_death_react_at) < death_cooldown_sec)
            )
            self._death_episode_active = True
            if in_same_death_episode or in_death_cooldown:
                bridge_fast_evt = None
        elif curr_bridge and curr_is_dead:
            self._death_episode_active = True

        bypass_cooldown = bool(bridge_fast_evt and bridge_fast_evt[2])
        if bridge_fast_evt is not None and bridge_fast_evt[0] in BRIDGE_OT_EVENTS:
            if ot_cooldown_sec <= 0:
                bridge_fast_evt = None
            elif self._last_ot_react_at > 0 and (now_ts - self._last_ot_react_at) < ot_cooldown_sec:
                bridge_fast_evt = None

        self._prev_thumb_gray = gray
        self._prev_roi_grays = curr_roi_grays

        # Track scrolling / content progress for reading_docs dwell gate
        if (not is_game_foreground) and (not window_switched) and global_diff >= 1.2:
            self._scene_scroll_seen = True

        # Non-game WinRT OCR error fast-path (terminal / coding_ide only, zero VRAM, throttled)
        scene_ocr_excerpt = ""
        error_signal: dict[str, Any] | None = None
        error_bypass = False
        active_scene_fp = "" if is_game_foreground else scene_dwell_fp
        ocr_min_interval = float(cfg.get("non_game_ocr_min_interval_sec", 4.0))
        if (
            can_check_error_bypass
            and (force_scout or force_stage2 or window_switched or global_diff >= 0.8)
            and (force_scout or force_stage2 or (now_ts - self._last_ocr_scan_at) >= ocr_min_interval)
        ):
            self._last_ocr_scan_at = now_ts
            scene_ocr_excerpt, _ = extract_scene_ocr(
                ctx.ocr_engine,
                raw_bgr,
                scene_policy.scene_type,
                max_chars=600,
            )
            if scene_ocr_excerpt:
                error_signal = detect_error_signal(scene_ocr_excerpt)
                if error_signal:
                    err_fp = build_scene_fingerprint(
                        scene_policy.scene_type,
                        decision.foreground_process,
                        decision.foreground_title,
                        error_sig=str(error_signal.get("signature") or ""),
                    )
                    if err_fp not in self._scene_fingerprints and (now_ts - self._last_error_bypass_at) >= 8.0:
                        error_bypass = True
                        active_scene_fp = err_fp
                        bypass_cooldown = True
                    else:
                        error_signal = None

        pipeline_mode = str(cfg.get("pipeline_mode") or "single_pass")
        # Keep 3-frame rolling temporal buffer only when two_stage strip mode is active
        if pipeline_mode == "two_stage" and str(cfg.get("stage1_mode")) == "strip_3frame":
            if not self._rolling_buffer or (now_ts - self._rolling_buffer[-1][0]) >= 1.5 or window_switched:
                buf_small = cv2.resize(raw_bgr, (320, 180), interpolation=cv2.INTER_AREA)
                self._rolling_buffer.append((now_ts, buf_small))

        with self._lock:
            self._stats["last_global_diff"] = round(global_diff, 2)
            self._stats["last_roi_diff"] = round(roi_diff, 2)
            self._stats["last_app"] = decision.foreground_title[:80]

        # Stage 0 Background Game Visual Atlas Auto-Discovery (0 VLM cost; skipped during cooldown to protect game FPS):
        if not wow_version and atlas_matched and not in_cooldown and (now_ts - self._last_atlas_scan_at) >= 12.0:
            self._last_atlas_scan_at = now_ts
            try:
                ctx.game_atlas.background_discover_frame(
                    raw_bgr,
                    process_name=decision.foreground_process,
                    window_title=decision.foreground_title,
                    exe_path=decision.foreground_exe_path,
                    ocr_worker=ctx.ocr_engine,
                )
            except Exception as exc:
                logger.warning("Background GameAtlas discovery error: %s", exc)

        return (
            "continue",
            {
                "ctx": ctx, "cfg": cfg, "overrides": overrides, "decision": decision,
                "wow_version": wow_version, "atlas_matched": atlas_matched,
                "is_game_foreground": is_game_foreground, "win_key": win_key, "now_ts": now_ts,
                "scene_policy": scene_policy, "scene_dwell_fp": scene_dwell_fp,
                "window_switched": window_switched, "eff_cooldown": eff_cooldown,
                "in_cooldown": in_cooldown, "non_game_ocr_enabled": non_game_ocr_enabled,
                "eff_scene_cooldown": eff_scene_cooldown, "eff_scene_dwell": eff_scene_dwell,
                "scene_in_cooldown": scene_in_cooldown, "cross_scene_blocked": cross_scene_blocked,
                "dwell_elapsed": dwell_elapsed, "captured_at_ms": captured_at_ms,
                "crop_mode": crop_mode, "img": img, "raw_bgr": raw_bgr, "global_diff": global_diff,
                "wow_profile": wow_profile, "ver_rois": ver_rois, "roi_diff": roi_diff,
                "prev_bridge_snapshot": prev_bridge_snapshot, "curr_bridge": curr_bridge,
                "bridge_fast_evt": bridge_fast_evt, "bypass_cooldown": bypass_cooldown,
                "scene_ocr_excerpt": scene_ocr_excerpt, "error_signal": error_signal,
                "error_bypass": error_bypass, "active_scene_fp": active_scene_fp,
                "pipeline_mode": pipeline_mode,
            },
        )
