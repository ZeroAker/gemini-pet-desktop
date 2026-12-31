"""Unified multi-game Stage B sample flywheel facade.

Public API: GameSampleStore plus config/sanitizer re-exports for backward compatibility.
Invariant: Implementation lives under vision.samples.*; this facade preserves all original module exports.
"""
from __future__ import annotations

import base64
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

from vision.privacy import redact_sensitive_text
from vision.samples.config import (
    VALID_MOOD_HINTS,
    VALID_SCENE_TYPES,
    VALID_THINKING_LEVELS,
    _NOISE_EVIDENCE_RE,
    _NOISE_KEYWORDS,
    _ensure_wow_sample_keywords,
    _extract_scene_embedding,
    _slug_game,
    get_default_flywheel_config,
    sanitize_flywheel_config,
    sanitize_generic_label,
)
from vision.samples.flywheel_harvest import _FlywheelHarvestMixin
from vision.samples.flywheel_jobs import _FlywheelJobsMixin
from vision.samples.store_core import _SamplesCoreMixin
from vision.samples.store_crud import _SamplesCrudMixin
from vision.visual_embedder import DinoV2OnnxEmbedder, is_informative_crop
from vision.wow_vision import sanitize_wow_structured_state

logger = logging.getLogger("vision.game_samples")


class GameSampleStore(_SamplesCoreMixin, _SamplesCrudMixin, _FlywheelHarvestMixin, _FlywheelJobsMixin):
    """Stores labeled samples & teacher-model drafts for ALL games in one unified flywheel.

    Layout under <workspace_dir>/game_samples/:
      flywheel_config.json        (auto-harvest & teacher budget config)
      samples.json                (approved multi-game samples)
      images/<id>.jpg
      drafts.json                 (pending teacher-labeled drafts awaiting human review)
      draft_images/<id>.jpg
      lora_dataset.jsonl          (auto-exported Stage C training file)
    """
