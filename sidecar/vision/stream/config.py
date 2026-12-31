"""Stream watcher constants, config defaults/sanitizers, proactive dims, and StreamConfigStore.

Public API: STAGE1_MODES, PIPELINE_MODES, HIRES_SOURCES, BRIDGE_* constants,
            get_default_stream_config, sanitize_stream_config, resolve_proactive_dims, StreamConfigStore.
Invariant: StreamConfigStore persists only to the external workspace path passed at init time.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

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
