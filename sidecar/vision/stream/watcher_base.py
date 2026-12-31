"""StreamWatcher lifecycle, runtime config, event queue/long-poll, cooldown, and loop mixin.

Public API: _StreamWatcherBaseMixin (composed into StreamWatcher by vision.stream_watcher).
Invariant: Manages daemon worker thread and condition-variable wakeup cleanly on stop().
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any, Callable

from vision.stream.config import (
    AI_QUIET_COOLDOWN_SEC,
    BRIDGE_DEATH_COOLDOWN_SEC,
    BRIDGE_OT_COOLDOWN_SEC,
    BRIDGE_OT_MIN_GROUP,
    VIDEO_COOLDOWN_SEC,
    VIDEO_DWELL_SEC,
    StreamConfigStore,
)

logger = logging.getLogger("vision.stream")


class _StreamWatcherBaseMixin:
    def __init__(
        self,
        *,
        config_store: StreamConfigStore,
        ctx_getter: Callable[[], Any],
    ) -> None:
        self.config_store = config_store
        self._ctx_getter = ctx_getter
        self._lock = threading.Lock()
        self._event_cond = threading.Condition(self._lock)
        self._tick_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._runtime_active: bool = False
        self._paused: bool = False
        self._runtime_overrides: dict[str, Any] = {}
        self._pending_events: deque[dict[str, Any]] = deque(maxlen=3)
        self._rolling_buffer: deque[tuple[float, np.ndarray]] = deque(maxlen=3)
        self._prev_thumb_gray: np.ndarray | None = None
        self._prev_roi_grays: dict[str, np.ndarray] = {}
        self._prev_wow_bridge: dict[str, Any] | None = None
        self._last_window_key: str = ""
        self._pending_switch_key: str = ""
        self._pending_switch_since: float = 0.0
        self._last_evaluated_win_key: str = ""
        self._last_scout_at: float = 0.0
        self._last_trigger_at: float = 0.0
        self._last_trigger_log_id: str = ""
        self._last_trigger_scene_type: str = ""
        self._last_trigger_scene_ts: float = 0.0
        self._last_death_react_at: float = 0.0
        self._death_episode_active: bool = False
        self._last_ot_react_at: float = 0.0
        self._last_atlas_scan_at: float = 0.0
        self._last_was_non_wow_game: bool = False
        self._last_in_cooldown: bool = False
        self._last_is_game_fg: bool = False
        self._last_fg_process: str = ""
        self._last_was_settling: bool = False
        self._last_scout_jpeg: bytes | None = None
        self._last_trigger_by_scene: dict[str, float] = {}
        self._scene_fingerprints: dict[str, float] = {}
        self._scene_dwell_key: str = ""
        self._scene_dwell_since: float = 0.0
        self._scene_session_key: str = ""
        self._scene_session_since: float = 0.0
        self._scene_scroll_seen: bool = False
        self._last_ocr_scan_at: float = 0.0
        self._last_error_bypass_at: float = 0.0
        self._last_error_log_at: float = 0.0
        self._prev_atlas_summary: dict[str, Any] | None = None

        self._stats: dict[str, Any] = {
            "ticks": 0,
            "skipped_static": 0,
            "skipped_cooldown": 0,
            "skipped_noise": 0,
            "skipped_settling": 0,
            "skipped_stale": 0,
            "skipped_blocked": 0,
            "scout_calls": 0,
            "triggers": 0,
            "last_tick_ts": "",
            "last_scout_ms": 0.0,
            "last_hires_ms": 0.0,
            "last_global_diff": 0.0,
            "last_roi_diff": 0.0,
            "last_app": "",
            "last_skip_reason": "",
            "last_scout_result": None,
            "last_error": "",
        }

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="stream-watcher", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._event_cond:
            self._event_cond.notify_all()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def set_runtime_active(self, active: bool, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._event_cond:
            self._runtime_active = bool(active)
            if isinstance(overrides, dict):
                self._runtime_overrides.update({k: v for k, v in overrides.items() if v is not None})
                if "paused" in overrides:
                    self._paused = bool(overrides.get("paused"))
            if not self._runtime_active:
                self._paused = False
                self._rolling_buffer.clear()
                self._pending_events.clear()
                self._prev_thumb_gray = None
                self._prev_roi_grays = {}
                self._event_cond.notify_all()
        if active:
            self.start()
        return self.get_status()

    def set_paused(self, paused: bool) -> None:
        with self._event_cond:
            self._paused = bool(paused)
            if self._paused:
                self._pending_events.clear()
                self._event_cond.notify_all()

    def _effective_cooldown_sec(self, cfg: dict[str, Any], overrides: dict[str, Any]) -> int:
        raw_ov = overrides.get("react_cooldown_sec")
        if raw_ov is not None:
            try:
                return max(15, min(600, int(round(float(raw_ov)))))
            except (TypeError, ValueError):
                pass
        return int(cfg.get("react_cooldown_sec", 120))

    def update_config(self, raw_cfg: dict[str, Any]) -> dict[str, Any]:
        runtime_toggle = raw_cfg.pop("runtime_active", None) if isinstance(raw_cfg, dict) else None
        saved = self.config_store.save(raw_cfg)
        if runtime_toggle is not None:
            self.set_runtime_active(bool(runtime_toggle))
        elif saved.get("enabled") and self._runtime_active:
            self.start()
        return saved

    def get_last_scout_jpeg(self) -> bytes | None:
        with self._lock:
            return self._last_scout_jpeg

    def pop_pending_event(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._pending_events:
                return None
            return self._pending_events.popleft()

    def _is_event_fresh(self, ev: dict[str, Any], cfg: dict[str, Any]) -> bool:
        if ev.get("bypass_cooldown"):
            return True
        cap_ms = int(ev.get("captured_at_ms") or 0)
        max_stale_ms = int(round(float(cfg.get("max_stale_sec", 12.0)) * 1000.0))
        if cap_ms > 0 and (int(time.time() * 1000) - cap_ms) > max_stale_ms:
            return False
        return True

    def wait_for_event(self, timeout_sec: float = 15.0) -> tuple[bool, dict[str, Any] | None]:
        """Long-poll until a fresh proactive event arrives (<5ms delivery latency)."""
        cfg = self.config_store.load()
        clamped = max(0.5, min(25.0, float(timeout_sec)))
        deadline = time.time() + clamped
        with self._event_cond:
            while True:
                active = bool(self._runtime_active and not self._paused and cfg.get("enabled", True))
                if not active or self._stop_event.is_set():
                    return bool(self._runtime_active and cfg.get("enabled", True)), None
                while self._pending_events:
                    ev = self._pending_events.popleft()
                    if self._is_event_fresh(ev, cfg):
                        return active, ev
                    self._stats["skipped_stale"] += 1
                rem = deadline - time.time()
                if rem <= 0:
                    return active, None
                self._event_cond.wait(timeout=rem)

    @staticmethod
    def _resolve_scene_timing(scene_policy: Any, cfg: dict[str, Any], eff_cooldown: float) -> tuple[float, float]:
        """Return effective (cooldown_sec, dwell_sec) for a scene policy with user overrides applied."""
        st = str(getattr(scene_policy, "scene_type", "") or "")
        base_cd = float(getattr(scene_policy, "cooldown_sec", 120))
        base_dwell = float(getattr(scene_policy, "dwell_sec", 12.0))
        if st == "video":
            vc = float(cfg.get("video_cooldown_sec", VIDEO_COOLDOWN_SEC))
            eff_cd = float(eff_cooldown) if vc <= 0 else vc
            eff_dwell = float(cfg.get("video_dwell_sec", VIDEO_DWELL_SEC))
            return eff_cd, eff_dwell
        if st in ("shopping_compare", "reading_docs", "general_other", "chat_social"):
            ng_cd = float(cfg.get("non_game_cooldown_sec", 0))
            eff_cd = ng_cd if ng_cd > 0 else base_cd
            return eff_cd, base_dwell
        return base_cd, base_dwell

    def _effective_scene_cooldown_by_name(self, scene_type: str, cfg: dict[str, Any], eff_cooldown: float) -> float:
        from vision.scene_classifier import SCENE_POLICIES

        pol = SCENE_POLICIES.get(scene_type)
        if pol is None:
            return float(eff_cooldown)
        eff_cd, _ = self._resolve_scene_timing(pol, cfg, eff_cooldown)
        return eff_cd

    def on_bubble_outcome(self, *, log_id: str = "", status: str = "") -> bool:
        """Shorten cooldown when cloud/local reaction stayed quiet so no-bubble guesses do not lock out reactions."""
        clean_id = str(log_id or "").strip()
        norm_status = str(status or "").strip().lower()
        if not clean_id or norm_status != "ai_quiet":
            return False
        cfg = self.config_store.load()
        with self._lock:
            if not self._last_trigger_log_id or clean_id != self._last_trigger_log_id:
                return False
            eff_cd = float(self._effective_cooldown_sec(cfg, self._runtime_overrides))
            quiet_cd_cfg = float(cfg.get("ai_quiet_cooldown_sec", AI_QUIET_COOLDOWN_SEC))
            now_ts = time.time()
            adjusted = False
            short_cd = min(eff_cd, max(0.0, quiet_cd_cfg))
            if self._last_trigger_at > 0 and eff_cd > short_cd:
                new_anchor = now_ts - (eff_cd - short_cd)
                if new_anchor < self._last_trigger_at:
                    self._last_trigger_at = new_anchor
                    adjusted = True
            sc_type = self._last_trigger_scene_type
            sc_ts = self._last_trigger_scene_ts
            if sc_type and sc_ts > 0 and self._last_trigger_by_scene.get(sc_type) == sc_ts:
                sc_eff_cd = self._effective_scene_cooldown_by_name(sc_type, cfg, eff_cd)
                sc_short_cd = min(sc_eff_cd, max(0.0, quiet_cd_cfg))
                if sc_eff_cd > sc_short_cd:
                    new_sc_anchor = now_ts - (sc_eff_cd - sc_short_cd)
                    if new_sc_anchor < sc_ts:
                        self._last_trigger_by_scene[sc_type] = new_sc_anchor
                        adjusted = True
            self._last_trigger_log_id = ""
            self._last_trigger_scene_type = ""
            self._last_trigger_scene_ts = 0.0
            if adjusted:
                logger.info(
                    "bubble outcome ai_quiet for %s: shortened remaining cooldown to <= %.0fs",
                    clean_id,
                    max(0.0, quiet_cd_cfg),
                )
            return adjusted

    def get_game_foreground_state(self) -> tuple[bool, str]:
        with self._lock:
            if not self._runtime_active or self._paused:
                return False, ""
            return bool(self._last_is_game_fg), str(self._last_fg_process)

    def get_status(self) -> dict[str, Any]:
        cfg = self.config_store.load()
        with self._lock:
            now = time.time()
            eff_cd = self._effective_cooldown_sec(cfg, self._runtime_overrides)
            cooldown_rem = max(0.0, eff_cd - (now - self._last_trigger_at)) if self._last_trigger_at > 0 else 0.0
            active = bool(self._runtime_active and cfg.get("enabled", True))
            effective_cfg = {**cfg, "react_cooldown_sec": eff_cd}
            scene_cooldowns_rem: dict[str, float] = {}
            for st_key, st_ts in self._last_trigger_by_scene.items():
                if st_ts <= 0:
                    continue
                st_eff = self._effective_scene_cooldown_by_name(st_key, cfg, float(eff_cd))
                rem = max(0.0, st_eff - (now - st_ts))
                if rem > 0.2:
                    scene_cooldowns_rem[st_key] = round(rem, 1)
            ov_active: dict[str, Any] = {}
            if self._runtime_overrides.get("react_cooldown_sec") is not None:
                ov_active["react_cooldown_sec"] = eff_cd
            if self._runtime_overrides.get("sensitivity") is not None:
                ov_active["sensitivity"] = str(self._runtime_overrides.get("sensitivity"))
            return {
                "ok": True,
                "active": active,
                "paused": self._paused,
                "runtime_active": self._runtime_active,
                "is_game_foreground": bool(self._last_is_game_fg) if active else False,
                "foreground_process": str(self._last_fg_process) if active else "",
                "config": effective_cfg,
                "config_path": str(self.config_store.config_path),
                "pending_count": len(self._pending_events),
                "buffer_frames": len(self._rolling_buffer),
                "cooldown_remaining_sec": round(cooldown_rem, 1),
                "scene_cooldowns_remaining": scene_cooldowns_rem,
                "runtime_overrides_active": ov_active,
                "stats": dict(self._stats),
            }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self.config_store.load()
            if self._runtime_active and not self._paused and cfg.get("enabled", True):
                try:
                    self.run_single_tick(force_scout=False, force_stage2=False)
                except Exception as exc:
                    logger.warning("StreamWatcher tick error: %s", exc)
                    err_msg = str(exc)[:220]
                    now_err = time.time()
                    should_log_err = (now_err - self._last_error_log_at) >= 30.0
                    with self._lock:
                        self._stats["last_error"] = err_msg
                        self._stats["last_skip_reason"] = "error"
                        last_app_title = str(self._stats.get("last_app") or "")
                    if should_log_err:
                        self._last_error_log_at = now_err
                        try:
                            ctx = self._ctx_getter()
                            ctx.record_stream_log(
                                {
                                    "kind": "stream",
                                    "status": "error",
                                    "app_title": last_app_title,
                                    "summary": f"串流推論錯誤：{err_msg}",
                                }
                            )
                        except Exception:
                            pass
                if self._last_was_settling:
                    wait_sec = 0.65
                elif self._last_was_non_wow_game and self._last_in_cooldown:
                    wait_sec = 5.0
                elif self._last_was_non_wow_game:
                    wait_sec = 3.0
                else:
                    wait_sec = 2.0
            else:
                wait_sec = 1.5
            self._stop_event.wait(timeout=wait_sec)
