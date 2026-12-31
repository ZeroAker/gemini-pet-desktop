"""World of Warcraft GeminiPetBridge pixel telemetry facade.

Public API: Re-exports all bridge decoder, formatter, trigger, and lookup symbols from vision.wow.bridge_*.
Invariant: 1:1 protocol sync with wow-addon/GeminiPetBridge/GeminiPetBridge.lua.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np

from vision.wow.bridge_constants import (
    _CLASS_MAP,
    _FLAVOR_MAP,
    _GROUP_MODE_MAP,
    _LOOT_QUALITY_MAP,
    _RESOURCE_TYPE_MAP,
    _ROLE_MAP,
    _TARGET_KIND_MAP,
)
from vision.wow.bridge_decoder import decode_wow_bridge, decode_wow_bridge_with_diag
from vision.wow.bridge_format import (
    bridge_to_party_info,
    bridge_to_prompt_block,
    bridge_to_resource_info,
    build_bridge_instant_raw_state,
    build_bridge_state_delta,
    detect_bridge_fast_trigger,
    merge_bridge_into_ocr_texts,
)
from vision.wow.bridge_pixels import (
    _find_bridge_header,
    _read_binary_bytes_row,
    _read_native_status_bar_pct,
    _sample_cell_rgb,
)

logger = logging.getLogger("vision.wow_bridge")
