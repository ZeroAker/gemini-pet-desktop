from __future__ import annotations

import base64
import json
import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from vision.game_atlas import merge_atlas_into_parsed, summarize_atlas_for_log
from vision.privacy import evaluate_privacy
from vision.wow_bridge import (
    bridge_to_party_info,
    bridge_to_prompt_block,
    bridge_to_resource_info,
    build_bridge_instant_raw_state,
    decode_wow_bridge,
    detect_bridge_fast_trigger,
    merge_bridge_into_ocr_texts,
)
from vision.wow_vision import (
    build_wow_composite_image,
    detect_wow_party_blocks,
    detect_wow_resource_bar,
    detect_wow_version,
    reconcile_wow_output,
)

logger = logging.getLogger("vision.stream")

STAGE1_MODES = ("single_lowres", "strip_3frame")
HIRES_SOURCES = ("trigger_frame", "fresh_capture")
# Only life-or-death / urgent aggro alerts skip VLM (<5ms); scenic/boss/loot Bridge triggers run Dual-Track VLM!
BRIDGE_URGENT_INSTANT_EVENTS = frozenset(
    {"player_death", "ot_aggro", "tank_lost_aggro", "low_hp", "party_death"}
)


def get_default_stream_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "interval_sec": 3.0,
        "stage1_mode": "strip_3frame",  # single_lowres | strip_3frame
        "react_cooldown_sec": 60,
        "diff_threshold": 1.6,
        "roi_diff_threshold": 2.4,
        "scout_max_width": 480,
        "scout_max_height": 270,
        "hires_source": "trigger_frame",  # trigger_frame | fresh_capture
        "wow_only": False,
        "sensitivity": "balanced",
    }


def sanitize_stream_config(raw: Any) -> dict[str, Any]:
    base = get_default_stream_config()
    if not isinstance(raw, dict):
        return base

    def _num(key: str, default: float, lo: float, hi: float) -> float:
        try:
            val = float(raw.get(key, default))
            if np.isfinite(val):
                return max(lo, min(hi, val))
        except (TypeError, ValueError):
            pass
        return default

    stage1_mode = str(raw.get("stage1_mode") or base["stage1_mode"]).strip().lower()
    if stage1_mode not in STAGE1_MODES:
        stage1_mode = base["stage1_mode"]

    hires_source = str(raw.get("hires_source") or base["hires_source"]).strip().lower()
    if hires_source not in HIRES_SOURCES:
        hires_source = base["hires_source"]

    sensitivity = str(raw.get("sensitivity") or base["sensitivity"]).strip().lower()
    if sensitivity not in ("quiet", "balanced", "chatty"):
        sensitivity = "balanced"

    return {
        "enabled": bool(raw.get("enabled", base["enabled"])),
        "interval_sec": round(_num("interval_sec", base["interval_sec"], 1.5, 15.0), 1),
        "stage1_mode": stage1_mode,
        "react_cooldown_sec": int(round(_num("react_cooldown_sec", base["react_cooldown_sec"], 15.0, 600.0))),
        "diff_threshold": round(_num("diff_threshold", base["diff_threshold"], 0.3, 20.0), 2),
        "roi_diff_threshold": round(_num("roi_diff_threshold", base["roi_diff_threshold"], 0.5, 25.0), 2),
        "scout_max_width": int(round(_num("scout_max_width", base["scout_max_width"], 426, 960))),
        "scout_max_height": int(round(_num("scout_max_height", base["scout_max_height"], 240, 540))),
        "hires_source": hires_source,
        "wow_only": bool(raw.get("wow_only", False)),
        "sensitivity": sensitivity,
    }


def build_single_lowres_jpeg(
    raw_bgr: np.ndarray,
    *,
    max_w: int = 480,
    max_h: int = 270,
    jpeg_quality: int = 70,
) -> tuple[str, bytes, int, int]:
    h, w = raw_bgr.shape[:2]
    scale = min(1.0, max_w / max(1, w), max_h / max(1, h))
    nw = max(160, int(round(w * scale)))
    nh = max(90, int(round(h * scale)))
    small = cv2.resize(raw_bgr, (nw, nh), interpolation=cv2.INTER_AREA) if scale < 0.999 else raw_bgr
    ok, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        raise RuntimeError("Failed to encode single low-res scout JPEG")
    raw_bytes = buf.tobytes()
    return base64.b64encode(raw_bytes).decode("ascii"), raw_bytes, nw, nh


def build_3frame_strip_jpeg(
    buffered_frames: list[tuple[float, np.ndarray]],
    *,
    cell_w: int = 320,
    cell_h: int = 180,
    jpeg_quality: int = 72,
) -> tuple[str, bytes, int, int]:
    """Stitch up to 3 recent frames left-to-right ([T-6s] | [T-3s] | [NOW]) into one temporal strip."""
    frames = buffered_frames[-3:]
    if not frames:
        raise ValueError("No frames available to build 3-frame strip")

    now_ts = frames[-1][0]
    gap = 6
    header_h = 24
    count = len(frames)
    total_w = count * cell_w + gap * (count + 1)
    total_h = header_h + cell_h + gap * 2
    canvas = np.full((total_h, total_w, 3), (14, 16, 24), dtype=np.uint8)

    for idx, (ts, bgr) in enumerate(frames):
        cx = gap + idx * (cell_w + gap)
        cy = gap
        is_latest = idx == count - 1
        bar_color = (90, 225, 130) if is_latest else (120, 145, 195)
        age = max(0, int(round(now_ts - ts)))
        label = "[NOW]" if is_latest else f"[T-{age}s]"

        cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + header_h), bar_color, -1)
        cv2.putText(
            canvas,
            label,
            (cx + 8, cy + header_h - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (12, 14, 20),
            2,
            cv2.LINE_AA,
        )

        fh, fw = bgr.shape[:2]
        if fw != cell_w or fh != cell_h:
            resized = cv2.resize(bgr, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
        else:
            resized = bgr
        canvas[cy + header_h : cy + header_h + cell_h, cx : cx + cell_w] = resized
        cv2.rectangle(canvas, (cx, cy), (cx + cell_w, cy + header_h + cell_h), bar_color, 1)

    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        raise RuntimeError("Failed to encode 3-frame strip JPEG")
    raw_bytes = buf.tobytes()
    return base64.b64encode(raw_bytes).decode("ascii"), raw_bytes, total_w, total_h


def compute_roi_max_diff(
    prev_bgr: np.ndarray | None,
    curr_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> float:
    if prev_bgr is None or not rois:
        return 0.0
    if prev_bgr.shape[:2] != curr_bgr.shape[:2]:
        return 99.0
    h, w = curr_bgr.shape[:2]
    max_diff = 0.0
    watch_slots = ("PLAYER", "TARGET", "ALERT", "ZONE", "DPS")
    for slot in watch_slots:
        box = rois.get(slot)
        if not box or len(box) != 4:
            continue
        x1 = max(0, min(w - 2, int(round(box[0] * w / 1000.0))))
        y1 = max(0, min(h - 2, int(round(box[1] * h / 1000.0))))
        x2 = max(x1 + 2, min(w, int(round(box[2] * w / 1000.0))))
        y2 = max(y1 + 2, min(h, int(round(box[3] * h / 1000.0))))
        c1 = cv2.resize(prev_bgr[y1:y2, x1:x2], (64, 32), interpolation=cv2.INTER_AREA)
        c2 = cv2.resize(curr_bgr[y1:y2, x1:x2], (64, 32), interpolation=cv2.INTER_AREA)
        g1 = cv2.cvtColor(c1, cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(c2, cv2.COLOR_BGR2GRAY)
        d = float(np.mean(cv2.absdiff(g1, g2)))
        if d > max_diff:
            max_diff = d
    return max_diff


class StreamConfigStore:
    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.config_path = workspace_dir / "stream_watcher_config.json"
        self._mtime: float = -1.0
        self._cache: dict[str, Any] = get_default_stream_config()
        self.load(force=True)

    def load(self, force: bool = False) -> dict[str, Any]:
        try:
            if not self.config_path.exists():
                self.workspace_dir.mkdir(parents=True, exist_ok=True)
                default_cfg = get_default_stream_config()
                self.config_path.write_text(
                    json.dumps(default_cfg, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                self._cache = default_cfg
                self._mtime = self.config_path.stat().st_mtime
                return dict(self._cache)
            mtime = self.config_path.stat().st_mtime
            if not force and mtime == self._mtime:
                return dict(self._cache)
            parsed = json.loads(self.config_path.read_text(encoding="utf-8"))
            self._cache = sanitize_stream_config(parsed)
            self._mtime = mtime
            return dict(self._cache)
        except Exception as exc:
            logger.warning("Failed to load stream watcher config: %s", exc)
            return dict(self._cache)

    def save(self, raw_data: Any) -> dict[str, Any]:
        merged = {**self.load(), **(raw_data if isinstance(raw_data, dict) else {})}
        cleaned = sanitize_stream_config(merged)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._cache = cleaned
        try:
            self._mtime = self.config_path.stat().st_mtime
        except OSError:
            self._mtime = time.time()
        return dict(cleaned)


class StreamWatcher:
    """
    Two-Stage Local Visual Stream Watcher (Plan A):
    - Stage 0 (~3ms): DXGI grab + global & WoW ROI diff gate + 3-frame rolling RAM buffer.
    - Stage 1 (~150-250ms): Low-res single snapshot OR 3-frame temporal strip -> qwen3.5:9b tiny trigger JSON.
    - Stage 2 (on trigger): Instant 4K Hi-Res analysis (Zero-Miss trigger_frame + WoW 4K ROI HUD + Few-Shot).
    """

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
        self._runtime_overrides: dict[str, Any] = {}
        self._pending_events: deque[dict[str, Any]] = deque(maxlen=5)
        self._rolling_buffer: deque[tuple[float, np.ndarray]] = deque(maxlen=3)
        self._prev_thumb_gray: np.ndarray | None = None
        self._prev_raw_bgr: np.ndarray | None = None
        self._prev_wow_bridge: dict[str, Any] | None = None
        self._last_window_key: str = ""
        self._last_scout_at: float = 0.0
        self._last_trigger_at: float = 0.0
        self._last_death_react_at: float = 0.0
        self._last_atlas_scan_at: float = 0.0
        self._last_scout_jpeg: bytes | None = None

        self._stats: dict[str, Any] = {
            "ticks": 0,
            "skipped_static": 0,
            "skipped_cooldown": 0,
            "skipped_blocked": 0,
            "scout_calls": 0,
            "triggers": 0,
            "last_tick_ts": "",
            "last_scout_ms": 0.0,
            "last_hires_ms": 0.0,
            "last_global_diff": 0.0,
            "last_roi_diff": 0.0,
            "last_app": "",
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
            if not self._runtime_active:
                self._rolling_buffer.clear()
                self._prev_thumb_gray = None
                self._prev_raw_bgr = None
                self._event_cond.notify_all()
        if active:
            self.start()
        return self.get_status()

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

    def wait_for_event(self, timeout_sec: float = 15.0) -> tuple[bool, dict[str, Any] | None]:
        """Long-poll until a Stage-2 Hi-Res event arrives (<5ms delivery latency)."""
        cfg = self.config_store.load()
        clamped = max(0.5, min(25.0, float(timeout_sec)))
        deadline = time.time() + clamped
        with self._event_cond:
            while not self._pending_events:
                active = bool(self._runtime_active and cfg.get("enabled", True))
                if not active or self._stop_event.is_set():
                    return active, None
                rem = deadline - time.time()
                if rem <= 0:
                    return active, None
                self._event_cond.wait(timeout=rem)
            active = bool(self._runtime_active and cfg.get("enabled", True))
            return active, self._pending_events.popleft()

    def get_status(self) -> dict[str, Any]:
        cfg = self.config_store.load()
        with self._lock:
            now = time.time()
            cooldown_rem = max(0.0, cfg["react_cooldown_sec"] - (now - self._last_trigger_at)) if self._last_trigger_at > 0 else 0.0
            active = bool(self._runtime_active and cfg.get("enabled", True))
            return {
                "ok": True,
                "active": active,
                "runtime_active": self._runtime_active,
                "config": cfg,
                "config_path": str(self.config_store.config_path),
                "pending_count": len(self._pending_events),
                "buffer_frames": len(self._rolling_buffer),
                "cooldown_remaining_sec": round(cooldown_rem, 1),
                "stats": dict(self._stats),
            }

    def _run_loop(self) -> None:
        # Stage 0 lightweight DXGI pixel-diff runs every 1.0s (~3ms, 0 LLM) so sudden ROI spikes trigger immediately!
        while not self._stop_event.is_set():
            cfg = self.config_store.load()
            if self._runtime_active and cfg.get("enabled", True):
                try:
                    self.run_single_tick(force_scout=False, force_stage2=False)
                except Exception as exc:
                    logger.warning("StreamWatcher tick error: %s", exc)
                    with self._lock:
                        self._stats["last_error"] = str(exc)[:180]
            self._stop_event.wait(timeout=1.0)

    def run_single_tick(self, *, force_scout: bool = False, force_stage2: bool = False) -> dict[str, Any]:
        if not self._tick_lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "error": "上一輪快篩仍在執行中"}
        try:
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
            if decision.blocked:
                with self._lock:
                    self._stats["skipped_blocked"] += 1
                    self._rolling_buffer.clear()
                    self._prev_thumb_gray = None
                    self._prev_raw_bgr = None
                return {"ok": True, "stage": "privacy_blocked", "reason": decision.reason}

            wow_version = detect_wow_version(
                decision.foreground_process,
                decision.foreground_exe_path,
                decision.foreground_title,
            )
            if cfg.get("wow_only") and not wow_version and not force_scout:
                return {"ok": True, "stage": "skipped_non_wow", "app": decision.foreground_title}

            # Stage 0: 4K DXGI grab in RAM (~3ms)
            crop_mode = overrides.get("crop_mode") or ctx.settings.capture.crop_mode
            img = ctx.capturer.capture(
                decision,
                detail=False,
                max_width_override=int(overrides.get("max_width") or 1600),
                max_height_override=int(overrides.get("max_height") or 900),
                crop_mode_override=str(crop_mode),
                check_diff=False,
                include_raw_bgr=True,
            )
            raw_bgr = img.raw_bgr
            if raw_bgr is None:
                return {"ok": False, "error": "No raw BGR frame captured"}

            win_key = f"{decision.foreground_process}|{decision.foreground_title}"
            window_switched = bool(self._last_window_key and win_key != self._last_window_key)
            if window_switched:
                self._rolling_buffer.clear()
                self._prev_thumb_gray = None
                self._prev_raw_bgr = None
            self._last_window_key = win_key

            # Compute global diff + WoW ROI diff
            thumb = cv2.resize(raw_bgr, (160, 90), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
            global_diff = 99.0 if self._prev_thumb_gray is None else float(np.mean(cv2.absdiff(gray, self._prev_thumb_gray)))

            wow_profile = ctx.wow_profile.load() if wow_version else None
            ver_rois = ((wow_profile or {}).get("rois") or {}).get(wow_version or "") or {}
            roi_diff = compute_roi_max_diff(self._prev_raw_bgr, raw_bgr, ver_rois) if ver_rois else 0.0

            # 0.05ms GeminiPetBridge decode & instant event fast-trigger (death/OT/tank-lost-aggro/boss/loot/zone!)
            curr_bridge = decode_wow_bridge(raw_bgr) if wow_version else None
            bridge_fast_evt: tuple[str, str, bool] | None = None
            if curr_bridge:
                ctx.update_wow_bridge(curr_bridge)
                bridge_fast_evt = detect_bridge_fast_trigger(self._prev_wow_bridge, curr_bridge)
                self._prev_wow_bridge = curr_bridge
            elif window_switched:
                self._prev_wow_bridge = None

            bypass_cooldown = bool(bridge_fast_evt and bridge_fast_evt[2])
            if bypass_cooldown and (time.time() - self._last_death_react_at) < 6.0:
                bypass_cooldown = False
                bridge_fast_evt = None

            self._prev_thumb_gray = gray
            self._prev_raw_bgr = raw_bgr

            # Update 3-frame rolling temporal buffer (small 320x180 BGR in RAM)
            buf_small = cv2.resize(raw_bgr, (320, 180), interpolation=cv2.INTER_AREA)
            now_ts = time.time()
            # Append to temporal strip at most once every ~1.5s so 3 frames span ~3-5s
            if not self._rolling_buffer or (now_ts - self._rolling_buffer[-1][0]) >= 1.5 or window_switched:
                self._rolling_buffer.append((now_ts, buf_small))

            with self._lock:
                self._stats["last_global_diff"] = round(global_diff, 2)
                self._stats["last_roi_diff"] = round(roi_diff, 2)
                self._stats["last_app"] = decision.foreground_title[:80]

            # Stage 0 Background Game Visual Atlas Auto-Discovery (<2ms OpenCV, 0 VLM cost!):
            # Runs every 4s for registered non-WoW games regardless of static-screen skip or react cooldown,
            # so new games auto-calibrate and all 4 party characters auto-learn immediately while playing!
            if not wow_version and (now_ts - self._last_atlas_scan_at) >= 4.0:
                self._last_atlas_scan_at = now_ts
                try:
                    ctx.game_atlas.background_discover_frame(
                        raw_bgr,
                        process_name=decision.foreground_process,
                        window_title=decision.foreground_title,
                        exe_path=decision.foreground_exe_path,
                        ocr_worker=ctx.wow_ocr,
                    )
                except Exception as exc:
                    logger.warning("Background GameAtlas discovery error: %s", exc)

            # Gate 1: Static screen skip (0 GPU LLM cost — unless Bridge detected a critical instant event!)
            if (
                not force_scout
                and not window_switched
                and bridge_fast_evt is None
                and global_diff < float(cfg["diff_threshold"])
                and roi_diff < float(cfg["roi_diff_threshold"])
            ):
                with self._lock:
                    self._stats["skipped_static"] += 1
                return {"ok": True, "stage": "skipped_static", "global_diff": round(global_diff, 2), "roi_diff": round(roi_diff, 2)}

            # Gate 1.5: Respect normal scout interval (e.g. 3s), UNLESS a big ROI/window spike OR Bridge event occurs!
            interval_sec = float(cfg.get("interval_sec", 3.0))
            is_spike = (
                window_switched
                or bridge_fast_evt is not None
                or roi_diff >= max(8.0, float(cfg["roi_diff_threshold"]) * 3.0)
                or global_diff >= max(14.0, float(cfg["diff_threshold"]) * 6.0)
            )
            if not force_scout and not is_spike and self._last_scout_at > 0 and (now_ts - self._last_scout_at) < interval_sec:
                return {"ok": True, "stage": "interval_wait"}

            # Gate 2: Cooldown check (Player Death event BYPASSES cooldown immediately!)
            if (
                not force_scout
                and not bypass_cooldown
                and self._last_trigger_at > 0
                and (now_ts - self._last_trigger_at) < int(cfg["react_cooldown_sec"])
            ):
                with self._lock:
                    self._stats["skipped_cooldown"] += 1
                return {"ok": True, "stage": "skipped_cooldown"}

            self._last_scout_at = now_ts

            # Stage 1: Build low-res single frame OR 3-frame temporal strip
            stage1_mode = str(cfg.get("stage1_mode") or "strip_3frame")
            if stage1_mode == "strip_3frame" and len(self._rolling_buffer) >= 2:
                scout_b64, scout_bytes, sw, sh = build_3frame_strip_jpeg(list(self._rolling_buffer))
                used_mode = "strip_3frame"
            else:
                scout_b64, scout_bytes, sw, sh = build_single_lowres_jpeg(
                    raw_bgr,
                    max_w=int(cfg.get("scout_max_width", 640)),
                    max_h=int(cfg.get("scout_max_height", 360)),
                )
                used_mode = "single_lowres"

            with self._lock:
                self._last_scout_jpeg = scout_bytes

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

            sensitivity = str(overrides.get("sensitivity") or cfg.get("sensitivity") or "balanced")
            ollama_url = str(overrides.get("ollama_url") or "") or None
            model_name = str(overrides.get("model") or "") or None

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
                        f"⚡ 命中事件 [{scout_res.get('event_type')}]：{scout_res.get('reason') or '交由 Stage 2 4K 精讀'}"
                        if triggered
                        else f"略過（{scout_res.get('reason') or '一般畫面無明顯亮點'}）"
                    ),
                }
            )
            if not triggered:
                return {
                    "ok": True,
                    "stage": "stage1_pass",
                    "scout": scout_res,
                    "scout_ms": round(scout_ms, 1),
                    "mode": used_mode,
                }

            # Stage 2: Triggered! Run full 4K Hi-Res Summary on the exact trigger frame (or fresh 4K capture)
            t_hi = time.perf_counter()
            hires_raw_bgr = raw_bgr
            hires_base_b64 = img.jpeg_b64
            hires_w, hires_h = img.width, img.height

            if cfg.get("hires_source") == "fresh_capture":
                fresh = ctx.capturer.capture(
                    decision,
                    detail=True,
                    max_width_override=int(overrides.get("max_width") or 2560),
                    max_height_override=int(overrides.get("max_height") or 1440),
                    crop_mode_override=str(crop_mode),
                    check_diff=False,
                    include_raw_bgr=True,
                )
                if fresh.raw_bgr is not None:
                    hires_raw_bgr = fresh.raw_bgr
                hires_base_b64 = fresh.jpeg_b64
                hires_w, hires_h = fresh.width, fresh.height

            use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
            wow_roi_slots: list[str] = []
            wow_few_shot_count = 0
            wow_ocr_texts: dict[str, str] = {}
            wow_ocr_ms = 0.0
            wow_party_info: dict[str, Any] | None = None
            wow_resource_info: dict[str, Any] | None = None
            wow_bridge_info: dict[str, Any] | None = None
            atlas_res: dict[str, Any] | None = None

            if use_wow and wow_version and wow_profile is not None:
                vlm_img_b64 = hires_base_b64
                scout_evt_type = str(scout_res.get("event_type") or "").strip().lower()
                is_bridge_instant = (
                    used_mode in ("bridge_fast", "bridge_death_instant")
                    and scout_evt_type in BRIDGE_URGENT_INSTANT_EVENTS
                    and not force_stage2
                )
                if hires_raw_bgr is not None:
                    wow_bridge_info = decode_wow_bridge(hires_raw_bgr) or curr_bridge
                    if wow_bridge_info:
                        ctx.update_wow_bridge(wow_bridge_info)
                        wow_party_info = bridge_to_party_info(wow_bridge_info)
                        wow_resource_info = bridge_to_resource_info(wow_bridge_info)
                        # Urgent Bridge survival/aggro alerts skip slow OCR & VLM completely (<5ms Stage 2!)
                        if not is_bridge_instant:
                            ocr_rois = {k: v for k, v in ver_rois.items() if k in ("DPS", "ALERT")}
                            if ocr_rois:
                                wow_ocr_texts, wow_ocr_ms = ctx.wow_ocr.read_wow_rois(hires_raw_bgr, ocr_rois)
                        wow_ocr_texts = merge_bridge_into_ocr_texts(wow_bridge_info, wow_ocr_texts)
                    elif ver_rois:
                        wow_party_info = detect_wow_party_blocks(hires_raw_bgr, ver_rois.get("PARTY")) if "PARTY" in ver_rois else None
                        wow_ocr_texts, wow_ocr_ms = ctx.wow_ocr.read_wow_rois(hires_raw_bgr, ver_rois)
                        wow_resource_info = (
                            detect_wow_resource_bar(hires_raw_bgr, ver_rois.get("RESOURCE"), wow_ocr_texts.get("RESOURCE", ""))
                            if "RESOURCE" in ver_rois
                            else None
                        )
                    if ver_rois and not is_bridge_instant:
                        # When Bridge already provides exact ZONE/PLAYER/TARGET/PARTY/RESOURCE, only zoom DPS/ALERT
                        # and keep a crisp 1280x720 world overview so VLM clearly sees mounts/AoE/UI/scenery!
                        active_comp_rois = (
                            {k: v for k, v in ver_rois.items() if k in ("DPS", "ALERT")}
                            if wow_bridge_info
                            else ver_rois
                        )
                        vlm_img_b64, hires_w, hires_h, wow_roi_slots = build_wow_composite_image(
                            hires_raw_bgr,
                            active_comp_rois,
                            overview_max_width=min(1280 if wow_bridge_info else 1152, hires_w),
                            overview_max_height=min(720 if wow_bridge_info else 648, hires_h),
                            jpeg_quality=max(88, ctx.settings.capture.jpeg_quality),
                            use_hud_strip=bool(wow_profile.get("use_hud_strip", True)) and bool(active_comp_rois),
                            party_info=wow_party_info,
                        )
                    elif wow_bridge_info and not is_bridge_instant:
                        # Even without calibrated DPS/ALERT ROIs, re-encode crisp 720p overview for Dual-Track VLM
                        scale_w = min(1.0, 1280 / max(1, hires_raw_bgr.shape[1]), 720 / max(1, hires_raw_bgr.shape[0]))
                        ov_img = (
                            cv2.resize(
                                hires_raw_bgr,
                                (max(320, int(round(hires_raw_bgr.shape[1] * scale_w))), max(180, int(round(hires_raw_bgr.shape[0] * scale_w)))),
                                interpolation=cv2.INTER_AREA,
                            )
                            if scale_w < 0.999
                            else hires_raw_bgr
                        )
                        ok_ov, ov_buf = cv2.imencode(".jpg", ov_img, [int(cv2.IMWRITE_JPEG_QUALITY), max(88, ctx.settings.capture.jpeg_quality)])
                        if ok_ov:
                            vlm_img_b64 = base64.b64encode(ov_buf.tobytes()).decode("ascii")
                            hires_w, hires_h = int(ov_img.shape[1]), int(ov_img.shape[0])

                if is_bridge_instant and wow_bridge_info:
                    # ZERO-VLM INSTANT FAST-PATH (<2ms instead of 14,000ms!):
                    # Bridge already gave 100% exact ground truth — synthesize structured state directly!
                    frame_id = ctx.store_cached_frame(
                        composite_b64=hires_base_b64,
                        raw_b64=hires_base_b64,
                        raw_bgr=hires_raw_bgr,
                        wow_version=wow_version,
                        app_title=effective_identity or decision.foreground_title,
                        width=hires_w,
                        height=hires_h,
                    )
                    raw_inst = build_bridge_instant_raw_state(
                        wow_bridge_info,
                        str(scout_res.get("event_type") or ""),
                        str(scout_res.get("reason") or ""),
                    )
                    wow_state, ev_list, inst_summary, inst_kw = reconcile_wow_output(
                        raw_inst,
                        wow_version,
                        wow_profile,
                        party_info=wow_party_info,
                        resource_info=wow_resource_info,
                        bridge_info=wow_bridge_info,
                    )
                    parsed = {
                        "wow_version": wow_version,
                        "wow_state": wow_state,
                        "visible_evidence": ev_list,
                        "summary": inst_summary,
                        "keywords": inst_kw,
                        "mood_hint": wow_state.get("mood_hint") or raw_inst["mood_hint"],
                        "should_react": True,
                    }
                    hires_vlm_ms = 0.2
                else:
                    # Skip heavy multi-image Few-Shot turns when Bridge already supplies exact ground truth!
                    few_shots = (
                        []
                        if wow_bridge_info
                        else (
                            ctx.wow_samples.select_few_shot(wow_version, int(wow_profile.get("max_few_shot", 2)))
                            if wow_profile.get("use_few_shot", True)
                            else []
                        )
                    )
                    wow_few_shot_count = len(few_shots)
                    frame_id = ctx.store_cached_frame(
                        composite_b64=vlm_img_b64,
                        raw_b64=hires_base_b64,
                        raw_bgr=hires_raw_bgr,
                        wow_version=wow_version,
                        app_title=effective_identity or decision.foreground_title,
                        width=hires_w,
                        height=hires_h,
                    )
                    parsed, hires_vlm_ms = ctx.vlm.analyze_wow(
                        vlm_img_b64,
                        wow_version=wow_version,
                        profile=wow_profile,
                        active_roi_slots=wow_roi_slots,
                        ocr_texts=wow_ocr_texts,
                        party_info=wow_party_info,
                        resource_info=wow_resource_info,
                        bridge_info=wow_bridge_info,
                        few_shot_samples=few_shots,
                        proactive=True,
                        sensitivity=sensitivity,
                        vlm_prompts=ctx.get_active_vlm_prompts(overrides.get("vlm_prompts")),
                        ollama_url=ollama_url,
                        model=model_name,
                    )
                    # Stage B Data Flywheel: diversity-filtered harvest for WoW visual_scene training
                    try:
                        ctx.game_samples.maybe_harvest_frame(
                            game_id=f"wow-{wow_version}",
                            game_name=f"魔獸世界 ({wow_version})",
                            raw_bgr=hires_raw_bgr,
                            ground_truth_hints=bridge_to_prompt_block(wow_bridge_info) if wow_bridge_info else "",
                            student_draft=str(parsed.get("summary") or ""),
                        )
                    except Exception:
                        pass
            else:
                # Re-encode crisp 720p overview for non-WoW Stage 2 (fast vision token budget)
                scale = min(1.0, 1280 / max(1, hires_raw_bgr.shape[1]), 720 / max(1, hires_raw_bgr.shape[0]))
                hi_img = (
                    cv2.resize(
                        hires_raw_bgr,
                        (max(320, int(round(hires_raw_bgr.shape[1] * scale))), max(180, int(round(hires_raw_bgr.shape[0] * scale)))),
                        interpolation=cv2.INTER_AREA,
                    )
                    if scale < 0.999
                    else hires_raw_bgr
                )
                ok_enc, enc_buf = cv2.imencode(".jpg", hi_img, [int(cv2.IMWRITE_JPEG_QUALITY), ctx.settings.capture.jpeg_quality])
                hi_b64 = base64.b64encode(enc_buf.tobytes()).decode("ascii") if ok_enc else hires_base_b64
                hires_w, hires_h = int(hi_img.shape[1]), int(hi_img.shape[0])
                frame_id = ctx.store_cached_frame(
                    composite_b64=hi_b64,
                    raw_b64=hi_b64,
                    raw_bgr=hires_raw_bgr,
                    wow_version=wow_version,
                    app_title=effective_identity or decision.foreground_title,
                    width=hires_w,
                    height=hires_h,
                )
                atlas_res = ctx.game_atlas.analyze_frame(
                    hires_raw_bgr,
                    process_name=decision.foreground_process,
                    window_title=decision.foreground_title,
                    exe_path=decision.foreground_exe_path,
                    ocr_worker=ctx.wow_ocr,
                )
                dyn_few_shots = (
                    ctx.game_samples.select_dynamic_few_shot(atlas_res["game_id"], hires_raw_bgr)
                    if (atlas_res and atlas_res.get("game_id"))
                    else []
                )
                wow_few_shot_count = len(dyn_few_shots)
                parsed, hires_vlm_ms = ctx.vlm.analyze_proactive(
                    hi_b64,
                    decision.foreground_title,
                    sensitivity,
                    app_identity=effective_identity,
                    process_name=decision.foreground_process,
                    focus_prompt=app_hint.focus_prompt if app_hint else "",
                    atlas_prompt_block=str(atlas_res.get("prompt_block") or "") if atlas_res else "",
                    few_shot_samples=dyn_few_shots,
                    extra_tags=app_hint.tags if app_hint else None,
                    vlm_prompts=ctx.get_active_vlm_prompts(overrides.get("vlm_prompts")),
                    ollama_url=ollama_url,
                    model=model_name,
                )
                merge_atlas_into_parsed(parsed, atlas_res)
                # Stage B Data Flywheel: auto-harvest diverse gameplay frames for Teacher distillation
                if atlas_res and atlas_res.get("game_id"):
                    try:
                        ctx.game_samples.maybe_harvest_frame(
                            game_id=str(atlas_res["game_id"]),
                            game_name=str(atlas_res.get("display_name") or effective_identity),
                            raw_bgr=hires_raw_bgr,
                            ground_truth_hints=str(atlas_res.get("prompt_block") or ""),
                            student_draft=str(parsed.get("summary") or ""),
                        )
                    except Exception:
                        pass

            hires_total_ms = (time.perf_counter() - t_hi) * 1000.0
            self._last_trigger_at = time.time()
            if bypass_cooldown:
                self._last_death_react_at = self._last_trigger_at

            final_summary = str(parsed.get("summary") or "").strip()
            if bypass_cooldown and not final_summary:
                final_summary = "主人剛剛在魔獸世界中角色陣亡／變成靈魂狀態！"

            event_payload: dict[str, Any] = {
                "ok": True,
                "source": "stream_2stage",
                "should_react": True if (force_stage2 or bypass_cooldown) else bool(parsed.get("should_react", True)),
                "bypass_cooldown": bypass_cooldown,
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
                self._stats["triggers"] += 1
                self._stats["last_hires_ms"] = round(hires_vlm_ms, 1)
                if event_payload["should_react"] and event_payload["summary"]:
                    self._pending_events.append(event_payload)
                    self._event_cond.notify_all()

            ctx.record_log(
                {
                    "kind": "proactive",
                    "source": "stream_2stage",
                    "status": "react" if event_payload["should_react"] else "quiet",
                    "frame_id": frame_id,
                    "wow_version": wow_version if use_wow else None,
                    "wow_state": parsed.get("wow_state") if use_wow else None,
                    "wow_roi_slots": wow_roi_slots,
                    "wow_few_shot_count": wow_few_shot_count,
                    "wow_ocr_texts": wow_ocr_texts,
                    "wow_ocr_ms": wow_ocr_ms,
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
        finally:
            self._tick_lock.release()
