from __future__ import annotations

import base64
import json
import logging
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from vision.error_detector import detect_error_signal, extract_scene_ocr
from vision.game_atlas import summarize_atlas_for_log
from vision.privacy import evaluate_noise_window, evaluate_privacy
from vision.scene_classifier import build_scene_fingerprint, classify_scene
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline
from vision.wow_bridge import decode_wow_bridge, detect_bridge_fast_trigger
from vision.wow_vision import detect_wow_version

logger = logging.getLogger("vision.stream")

STAGE1_MODES = ("single_lowres", "strip_3frame")
PIPELINE_MODES = ("single_pass", "two_stage")
HIRES_SOURCES = ("trigger_frame", "fresh_capture")
# Only life-or-death / urgent aggro alerts skip VLM (<5ms); scenic/boss/loot Bridge triggers run Dual-Track VLM!
BRIDGE_URGENT_INSTANT_EVENTS = frozenset(
    {"player_death", "ot_aggro", "tank_lost_aggro", "low_hp", "party_death"}
)
BRIDGE_OT_EVENTS = frozenset({"ot_aggro", "tank_lost_aggro"})
BRIDGE_DEATH_COOLDOWN_SEC = 300.0  # Default 5-min anti-spam cooldown for player_death / corpse run
BRIDGE_OT_COOLDOWN_SEC = 600.0     # Default 10-min anti-spam cooldown for OT / tank_lost_aggro alerts
BRIDGE_OT_MIN_GROUP = 3            # Default minimum group size for OT alerts
AI_QUIET_COOLDOWN_SEC = 60.0       # Short cooldown when Gemini/local model stays quiet (no bubble shown)
VIDEO_COOLDOWN_SEC = 300           # Default cooldown between YouTube/video reactions (0 = follow react_cooldown_sec)
VIDEO_DWELL_SEC = 20.0             # Default dwell seconds before reacting to a new video/Short
NON_GAME_QUIET_TTL_SEC = 120       # Default dedup TTL when local VLM returns quiet on non-game scenes (0 = disable)


def get_default_stream_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "pipeline_mode": "single_pass",  # single_pass (low-resource fast) | two_stage (legacy Stage 1 -> Stage 2)
        "interval_sec": 4.0,
        "settle_sec": 1.8,               # Wait for newly switched window to settle (blocks Alt-Tab flicker!)
        "max_stale_sec": 12.0,           # Drop events older than this before sending to Gemini
        "stage1_mode": "single_lowres",  # single_lowres | strip_3frame
        "react_cooldown_sec": 120,
        "ai_quiet_cooldown_sec": int(AI_QUIET_COOLDOWN_SEC),  # 0 = immediate retry; 1-600 = seconds after ai_quiet
        "video_cooldown_sec": VIDEO_COOLDOWN_SEC,             # 0 = follow react_cooldown_sec; 30-3600 = seconds
        "video_dwell_sec": VIDEO_DWELL_SEC,                   # 5-120 seconds before reacting to a new video/Short
        "non_game_cooldown_sec": 0,                           # 0 = use built-in scene default; 30-3600 = override seconds
        "non_game_quiet_ttl_sec": NON_GAME_QUIET_TTL_SEC,     # 0 = disable; 15-1800 = suppress re-scanning quiet page
        "diff_threshold": 2.2,
        "roi_diff_threshold": 2.6,
        "scout_max_width": 640,
        "scout_max_height": 360,
        "proactive_max_width": 0,   # 0 = follow desktop UI / vision_settings.yaml
        "proactive_max_height": 0,  # 0 = follow desktop UI / vision_settings.yaml
        "wow_death_cooldown_sec": int(BRIDGE_DEATH_COOLDOWN_SEC),  # 0 = disable death alerts; 30-3600 = seconds
        "wow_ot_cooldown_sec": int(BRIDGE_OT_COOLDOWN_SEC),        # 0 = disable OT alerts; 30-3600 = seconds
        "wow_ot_min_group": BRIDGE_OT_MIN_GROUP,                   # Minimum party/raid size for OT alerts (2-40)
        "hires_source": "trigger_frame",  # trigger_frame | fresh_capture
        "wow_only": False,
        "sensitivity": "balanced",
        "non_game_ocr_enabled": True,
        "non_game_ocr_min_interval_sec": 4.0,
        "min_cross_scene_gap_sec": 25,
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

    pipeline_mode = str(raw.get("pipeline_mode") or base["pipeline_mode"]).strip().lower()
    if pipeline_mode not in PIPELINE_MODES:
        pipeline_mode = base["pipeline_mode"]

    hires_source = str(raw.get("hires_source") or base["hires_source"]).strip().lower()
    if hires_source not in HIRES_SOURCES:
        hires_source = base["hires_source"]

    sensitivity = str(raw.get("sensitivity") or base["sensitivity"]).strip().lower()
    if sensitivity not in ("quiet", "balanced", "chatty"):
        sensitivity = "balanced"

    raw_pw = int(round(_num("proactive_max_width", base["proactive_max_width"], 0.0, 3840.0)))
    raw_ph = int(round(_num("proactive_max_height", base["proactive_max_height"], 0.0, 2160.0)))
    if raw_pw < 640 or raw_ph < 360:
        raw_pw, raw_ph = 0, 0

    return {
        "enabled": bool(raw.get("enabled", base["enabled"])),
        "pipeline_mode": pipeline_mode,
        "interval_sec": round(_num("interval_sec", base["interval_sec"], 1.5, 30.0), 1),
        "settle_sec": round(_num("settle_sec", base["settle_sec"], 0.4, 5.0), 1),
        "max_stale_sec": round(_num("max_stale_sec", base["max_stale_sec"], 4.0, 30.0), 1),
        "stage1_mode": stage1_mode,
        "react_cooldown_sec": int(round(_num("react_cooldown_sec", base["react_cooldown_sec"], 15.0, 600.0))),
        "ai_quiet_cooldown_sec": int(round(_num("ai_quiet_cooldown_sec", base["ai_quiet_cooldown_sec"], 0.0, 600.0))),
        "video_cooldown_sec": (
            0
            if int(round(_num("video_cooldown_sec", base["video_cooldown_sec"], 0.0, 3600.0))) <= 0
            else int(round(_num("video_cooldown_sec", base["video_cooldown_sec"], 30.0, 3600.0)))
        ),
        "video_dwell_sec": round(_num("video_dwell_sec", base["video_dwell_sec"], 5.0, 120.0), 1),
        "non_game_cooldown_sec": (
            0
            if int(round(_num("non_game_cooldown_sec", base["non_game_cooldown_sec"], 0.0, 3600.0))) <= 0
            else int(round(_num("non_game_cooldown_sec", base["non_game_cooldown_sec"], 30.0, 3600.0)))
        ),
        "non_game_quiet_ttl_sec": (
            0
            if int(round(_num("non_game_quiet_ttl_sec", base["non_game_quiet_ttl_sec"], 0.0, 1800.0))) <= 0
            else int(round(_num("non_game_quiet_ttl_sec", base["non_game_quiet_ttl_sec"], 15.0, 1800.0)))
        ),
        "diff_threshold": round(_num("diff_threshold", base["diff_threshold"], 0.3, 20.0), 2),
        "roi_diff_threshold": round(_num("roi_diff_threshold", base["roi_diff_threshold"], 0.5, 25.0), 2),
        "scout_max_width": int(round(_num("scout_max_width", base["scout_max_width"], 426, 960))),
        "scout_max_height": int(round(_num("scout_max_height", base["scout_max_height"], 240, 540))),
        "proactive_max_width": raw_pw,
        "proactive_max_height": raw_ph,
        "wow_death_cooldown_sec": int(round(_num("wow_death_cooldown_sec", base["wow_death_cooldown_sec"], 0.0, 3600.0))),
        "wow_ot_cooldown_sec": int(round(_num("wow_ot_cooldown_sec", base["wow_ot_cooldown_sec"], 0.0, 3600.0))),
        "wow_ot_min_group": int(round(_num("wow_ot_min_group", base["wow_ot_min_group"], 2.0, 40.0))),
        "hires_source": hires_source,
        "wow_only": bool(raw.get("wow_only", False)),
        "sensitivity": sensitivity,
        "non_game_ocr_enabled": bool(raw.get("non_game_ocr_enabled", base["non_game_ocr_enabled"])),
        "non_game_ocr_min_interval_sec": round(
            _num("non_game_ocr_min_interval_sec", base["non_game_ocr_min_interval_sec"], 1.5, 30.0), 1
        ),
        "min_cross_scene_gap_sec": int(
            round(_num("min_cross_scene_gap_sec", base["min_cross_scene_gap_sec"], 5.0, 180.0))
        ),
    }


def resolve_proactive_dims(
    cfg: dict[str, Any],
    overrides: dict[str, Any],
    settings_capture: Any,
    *,
    fast_mode: bool,
) -> tuple[int, int]:
    """Resolve effective proactive VLM resolution: stream_watcher_config -> desktop override -> vision_settings.yaml -> default."""
    cw = int(cfg.get("proactive_max_width") or 0)
    ch = int(cfg.get("proactive_max_height") or 0)
    if cw >= 640 and ch >= 360:
        return max(640, min(3840, cw)), max(360, min(2160, ch))
    ow = int(overrides.get("max_width") or 0)
    oh = int(overrides.get("max_height") or 0)
    if ow >= 640 and oh >= 360:
        return max(640, min(3840, ow)), max(360, min(2160, oh))
    sw = int(getattr(settings_capture, "proactive_max_width", 0) or 0)
    sh = int(getattr(settings_capture, "proactive_max_height", 0) or 0)
    if sw >= 640 and sh >= 360:
        return max(640, min(3840, sw)), max(360, min(2160, sh))
    return (1280, 720) if not fast_mode else (960, 540)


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


def extract_roi_grays(
    curr_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> dict[str, np.ndarray]:
    """Extract tiny 64x32 grayscale patches for WoW ROIs (avoids keeping a 33MB 4K frame in RAM)."""
    if curr_bgr is None or not rois:
        return {}
    h, w = curr_bgr.shape[:2]
    patches: dict[str, np.ndarray] = {}
    for slot in ("PLAYER", "TARGET", "ALERT", "ZONE", "DPS"):
        box = rois.get(slot)
        if not box or len(box) != 4:
            continue
        x1 = max(0, min(w - 2, int(round(box[0] * w / 1000.0))))
        y1 = max(0, min(h - 2, int(round(box[1] * h / 1000.0))))
        x2 = max(x1 + 2, min(w, int(round(box[2] * w / 1000.0))))
        y2 = max(y1 + 2, min(h, int(round(box[3] * h / 1000.0))))
        c = cv2.resize(curr_bgr[y1:y2, x1:x2], (64, 32), interpolation=cv2.INTER_AREA)
        patches[slot] = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
    return patches


def compute_roi_max_diff_from_grays(
    prev_grays: dict[str, np.ndarray],
    curr_grays: dict[str, np.ndarray],
) -> float:
    if not prev_grays or not curr_grays:
        return 0.0
    max_diff = 0.0
    for slot, g2 in curr_grays.items():
        g1 = prev_grays.get(slot)
        if g1 is None or g1.shape != g2.shape:
            continue
        d = float(np.mean(cv2.absdiff(g1, g2)))
        if d > max_diff:
            max_diff = d
    return max_diff


def compute_roi_max_diff(
    prev_bgr: np.ndarray | None,
    curr_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> float:
    if prev_bgr is None or not rois:
        return 0.0
    if prev_bgr.shape[:2] != curr_bgr.shape[:2]:
        return 99.0
    return compute_roi_max_diff_from_grays(
        extract_roi_grays(prev_bgr, rois),
        extract_roi_grays(curr_bgr, rois),
    )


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
            self._last_was_settling = False
            if decision.blocked:
                with self._lock:
                    self._stats["skipped_blocked"] += 1
                    self._stats["last_skip_reason"] = decision.reason
                    self._rolling_buffer.clear()
                    self._prev_thumb_gray = None
                    self._prev_roi_grays = {}
                return {"ok": True, "stage": "privacy_blocked", "reason": decision.reason}

            # Gate 0: Ignore OS shell overlays (Alt-Tab 工作切換, 系統盤溢位視窗, Start Menu, tiny popups) with 0 DXGI cost!
            if not force_scout and not force_stage2:
                noise_reason = evaluate_noise_window(decision)
                if noise_reason:
                    with self._lock:
                        self._stats["skipped_noise"] += 1
                        self._stats["last_skip_reason"] = noise_reason
                    return {"ok": True, "stage": "skipped_noise", "reason": noise_reason}

            wow_version = detect_wow_version(
                decision.foreground_process,
                decision.foreground_exe_path,
                decision.foreground_title,
            )
            if cfg.get("wow_only") and not wow_version and not force_scout:
                return {"ok": True, "stage": "skipped_non_wow", "app": decision.foreground_title}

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
                        return {"ok": True, "stage": "skipped_settling", "app": decision.foreground_title}
                    if (now_ts - self._pending_switch_since) < settle_sec:
                        self._last_was_settling = True
                        with self._lock:
                            self._stats["skipped_settling"] += 1
                        return {"ok": True, "stage": "skipped_settling", "app": decision.foreground_title}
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
                    return {"ok": True, "stage": "skipped_cooldown"}
                if not is_game_foreground and not can_check_error_bypass:
                    if scene_dwell_fp in self._scene_fingerprints:
                        with self._lock:
                            self._stats["skipped_static"] += 1
                            self._stats["last_app"] = decision.foreground_title[:80]
                            self._stats["last_skip_reason"] = f"dup_scene:{scene_policy.scene_type}"
                        return {"ok": True, "stage": "skipped_duplicate_scene", "scene_type": scene_policy.scene_type}
                    if scene_in_cooldown or cross_scene_blocked:
                        with self._lock:
                            self._stats["skipped_cooldown"] += 1
                            self._stats["last_app"] = decision.foreground_title[:80]
                            self._stats["last_skip_reason"] = f"cooldown:{scene_policy.scene_type}"
                        return {"ok": True, "stage": "skipped_cooldown", "scene_type": scene_policy.scene_type}
                    if (not scene_policy.require_change_after_dwell) and dwell_elapsed < eff_scene_dwell:
                        with self._lock:
                            self._stats["last_app"] = decision.foreground_title[:80]
                            self._stats["last_skip_reason"] = f"dwell:{scene_policy.scene_type}"
                        return {"ok": True, "stage": "skipped_dwell", "scene_type": scene_policy.scene_type}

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
                return {"ok": False, "error": "No raw BGR frame captured"}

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

            # Non-game scene-policy gates (quiet-by-default, dwell, scroll, dedup, cooldown)
            sensitivity = str(overrides.get("sensitivity") or cfg.get("sensitivity") or "balanced")
            if not is_game_foreground and not force_scout and not force_stage2 and not error_bypass:
                if active_scene_fp and active_scene_fp in self._scene_fingerprints:
                    with self._lock:
                        self._stats["skipped_static"] += 1
                        self._stats["last_skip_reason"] = f"dup_scene:{scene_policy.scene_type}"
                    return {"ok": True, "stage": "skipped_duplicate_scene", "scene_type": scene_policy.scene_type}
                if scene_in_cooldown or cross_scene_blocked:
                    with self._lock:
                        self._stats["skipped_cooldown"] += 1
                        self._stats["last_skip_reason"] = f"cooldown:{scene_policy.scene_type}"
                    return {"ok": True, "stage": "skipped_cooldown", "scene_type": scene_policy.scene_type}
                if scene_policy.quiet_by_default and sensitivity != "chatty":
                    # Terminal/IDE/Chat stay quiet during routine work (coding_ide allows a gentle check-in after >=20 real mins in the IDE, even across file tab switches)
                    session_elapsed = max(0.0, now_ts - self._scene_session_since) if self._scene_session_since > 0 else 0.0
                    allow_long_session_checkin = scene_policy.scene_type == "coding_ide" and session_elapsed >= 1200.0
                    if not allow_long_session_checkin:
                        with self._lock:
                            self._stats["skipped_static"] += 1
                            self._stats["last_skip_reason"] = f"quiet_scene:{scene_policy.scene_type}"
                        return {"ok": True, "stage": "skipped_quiet_scene", "scene_type": scene_policy.scene_type}
                if dwell_elapsed < eff_scene_dwell:
                    with self._lock:
                        self._stats["last_skip_reason"] = f"dwell:{scene_policy.scene_type}"
                    return {"ok": True, "stage": "skipped_dwell", "scene_type": scene_policy.scene_type}
                if scene_policy.require_change_after_dwell and not self._scene_scroll_seen:
                    with self._lock:
                        self._stats["skipped_static"] += 1
                        self._stats["last_skip_reason"] = f"await_scroll:{scene_policy.scene_type}"
                    return {"ok": True, "stage": "skipped_await_scroll", "scene_type": scene_policy.scene_type}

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
                return {"ok": True, "stage": "skipped_static", "global_diff": round(global_diff, 2), "roi_diff": round(roi_diff, 2)}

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
                return {"ok": True, "stage": "interval_wait"}

            # Gate 2: Cooldown check (Player Death / OT / non-game error_crash BYPASSES cooldown immediately!)
            if is_game_foreground and not force_scout and not bypass_cooldown and in_cooldown:
                with self._lock:
                    self._stats["skipped_cooldown"] += 1
                    self._stats["last_skip_reason"] = "cooldown"
                return {"ok": True, "stage": "skipped_cooldown"}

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
                    return {
                        "ok": True,
                        "stage": "stage1_pass",
                        "scout": scout_res,
                        "scout_ms": round(scout_ms, 1),
                        "mode": used_mode,
                    }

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
        finally:
            self._tick_lock.release()
