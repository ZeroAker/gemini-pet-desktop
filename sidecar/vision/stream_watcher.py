"""2-Stage / single-pass proactive screen stream watcher facade.

Public API: StreamConfigStore, StreamWatcher, and all original constants/helpers.
Invariant: Implementation lives under vision.stream.*; preserves 100% of original module exports.
"""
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
from vision.stream.config import (
    AI_QUIET_COOLDOWN_SEC,
    BRIDGE_DEATH_COOLDOWN_SEC,
    BRIDGE_OT_COOLDOWN_SEC,
    BRIDGE_OT_EVENTS,
    BRIDGE_OT_MIN_GROUP,
    BRIDGE_URGENT_INSTANT_EVENTS,
    HIRES_SOURCES,
    NON_GAME_QUIET_TTL_SEC,
    PIPELINE_MODES,
    STAGE1_MODES,
    VIDEO_COOLDOWN_SEC,
    VIDEO_DWELL_SEC,
    StreamConfigStore,
    get_default_stream_config,
    resolve_proactive_dims,
    sanitize_stream_config,
)
from vision.stream.frame_diff import (
    build_3frame_strip_jpeg,
    build_single_lowres_jpeg,
    compute_roi_max_diff,
    compute_roi_max_diff_from_grays,
    extract_roi_grays,
)
from vision.stream.tick_analyze import _StreamTickAnalyzeMixin
from vision.stream.tick_precheck import _StreamTickPrecheckMixin
from vision.stream.tick_scout import _StreamTickScoutMixin
from vision.stream.watcher_base import _StreamWatcherBaseMixin
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline
from vision.wow_bridge import decode_wow_bridge, detect_bridge_fast_trigger
from vision.wow_vision import detect_wow_version

logger = logging.getLogger("vision.stream")


class StreamWatcher(
    _StreamWatcherBaseMixin,
    _StreamTickPrecheckMixin,
    _StreamTickScoutMixin,
    _StreamTickAnalyzeMixin,
):
    """Low-impact continuous watcher with two pipeline modes:

    - single_pass (default, faster & lighter): Gate 1 (diff) -> 1 compact VLM inference
    - two_stage (legacy): Gate 1 (diff) -> Stage 1 fast scout -> Stage 2 high-res analysis
    """

    def run_single_tick(self, *, force_scout: bool = False, force_stage2: bool = False) -> dict[str, Any]:
        if not self._tick_lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "error": "上一輪快篩仍在執行中"}
        try:
            action, payload = self._tick_precheck(force_scout=force_scout, force_stage2=force_stage2)
            if action == "stop":
                return payload
            action, payload = self._tick_scout_and_gates(payload, force_scout=force_scout, force_stage2=force_stage2)
            if action == "stop":
                return payload
            return self._tick_analyze_and_emit(payload, force_stage2=force_stage2)
        finally:
            self._tick_lock.release()
