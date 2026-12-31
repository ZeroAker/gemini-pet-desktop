"""Generic multi-game Visual Atlas facade (DINOv2 ONNX + OCR + cloud auto-discovery).

Public API: GameAtlasStore plus all original constants, visual checks, and formatter re-exports.
Invariant: Implementation lives under vision.atlas.*; preserves 100% of original module exports.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.atlas.config import (
    BOSS_SLOT_NAMES,
    ENTITY_CATEGORIES,
    ENTITY_CATEGORY_ZH,
    GAME_ROI_DEFAULT_MODES,
    GAME_ROI_SLOTS,
    MAX_AUTO_IMAGES_PER_ENTITY,
    PORTRAIT_SLOT_NAMES,
    SKIN_DEDUPE_SIM_THRESHOLD,
    STABILITY_MATCH_NCC_THRESHOLD,
    STABILITY_MATCH_SIM_THRESHOLD,
    _box_iou,
    _normalize_proc,
    _ordered_atlas_slots,
    _sanitize_box,
    _slugify_game_id,
    get_default_game_profiles,
    sanitize_atlas_entity,
    sanitize_game_profile,
)
from vision.atlas.formatters import (
    _GENERIC_BOSS_ALIAS_RE,
    _GENERIC_CHAR_ALIAS_RE,
    build_atlas_evidence_and_keywords,
    build_atlas_state_delta,
    format_atlas_prompt_block,
    merge_atlas_into_parsed,
    summarize_atlas_for_log,
)
from vision.atlas.store_crud import _AtlasCrudMixin
from vision.atlas.store_discovery import _AtlasDiscoveryMixin
from vision.atlas.store_match import _AtlasMatchMixin
from vision.atlas.store_queue import _AtlasQueueMixin
from vision.atlas.store_results import _AtlasResultsMixin
from vision.atlas.visual_checks import (
    _PINK_RING_ARC_MASKS,
    _PINK_RING_GRID_SIZE,
    _build_pink_ring_arc_masks,
    crop_normalized_box,
    has_boss_hp_bar_visual,
    has_meaningful_boss_text,
    parse_boss_names_from_ocr,
    score_active_squad_pink_ring,
)
from vision.privacy import redact_sensitive_text
from vision.visual_embedder import (
    DinoV2OnnxEmbedder,
    MIN_PORTRAIT_BRIGHTNESS,
    MIN_PORTRAIT_SATURATION,
    MIN_PORTRAIT_SHARPNESS,
    compare_visual_features,
    compute_crop_quality,
    encode_bgr_jpeg_b64 as _encode_bgr_jpeg_b64,
    extract_visual_features,
    is_clean_portrait_for_auto_learn,
    is_informative_crop,
)

logger = logging.getLogger("vision.game_atlas")


class GameAtlasStore(
    _AtlasCrudMixin,
    _AtlasQueueMixin,
    _AtlasDiscoveryMixin,
    _AtlasResultsMixin,
    _AtlasMatchMixin,
):
    """Stores per-game visual ROI profiles, reference crops, and DINOv2 embeddings outside the repo.

    Layout under <workspace_dir>/game_atlas/:
      profiles.json
      <game_id>/entities.json
      <game_id>/images/<entity_id>_<idx>.jpg
    """
