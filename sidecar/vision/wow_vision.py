"""World of Warcraft dual-track vision analysis facade.

Public API: Re-exports all constants, sanitizers, detectors, stores, schemas, and analyze_wow_frame
            from vision.wow.vision_* for backward compatibility (including vlm_client.py and stage_c/).
Invariant: Pure re-export layer; zero duplicate logic.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text
from vision.wow.vision_constants import (
    WOW_GROUP_MODES,
    WOW_MOOD_HINTS,
    WOW_PET_STATUSES,
    WOW_PLAYER_STATUSES,
    WOW_RESOURCE_MECHANICS_PROMPT,
    WOW_ROI_SLOTS,
    WOW_SCENE_MODES,
    WOW_SCENE_MODE_LABELS,
    WOW_TARGET_KINDS,
    WOW_VERSIONS,
)
from vision.wow.vision_party_detect import detect_wow_party_blocks
from vision.wow.vision_party_grid import _cluster_1d_peaks, _find_1d_runs
from vision.wow.vision_profile import (
    _DUP_TEAMMATE_RE,
    _PLAIN_BG_VISUAL_RE,
    _clamp_roi_box,
    _extract_bigrams,
    _sanitize_wow_role_text,
    _should_fuse_visual_scene,
    derive_wow_pacing,
    detect_wow_version,
    get_default_wow_profile,
    sanitize_wow_profile,
    sanitize_wow_structured_state,
)
from vision.wow.vision_prompts import (
    WOW_CAPTURE_SCHEMA,
    WOW_DUAL_TRACK_SYSTEM_PROMPT,
    WOW_PROACTIVE_SCHEMA,
    WOW_SYSTEM_PROMPT_BASE,
    _WOW_BASE_PROPERTIES,
    analyze_wow_frame,
)
from vision.wow.vision_reconcile import reconcile_wow_output
from vision.wow.vision_render import (
    _RESOURCE_FRAC_RE,
    _RESOURCE_NUM_RE,
    build_party_debug_image,
    build_wow_composite_image,
    detect_wow_resource_bar,
)
from vision.wow.vision_stores import WowGoldenSampleStore, WowProfileStore

logger = logging.getLogger("vision.wow")
