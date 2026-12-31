"""Game Atlas ROI slot constants, thresholds, geometry helpers, and profile/entity sanitizers.

Public API: GAME_ROI_SLOTS, ENTITY_CATEGORIES, thresholds, get_default_game_profiles,
            sanitize_game_profile, sanitize_atlas_entity, and box/slug helpers.
Invariant: Pure deterministic helpers; zero filesystem, ONNX, or OCR I/O.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from vision.privacy import redact_sensitive_text

logger = logging.getLogger("vision.game_atlas")

GAME_ROI_SLOTS: tuple[str, ...] = (
    "ACTIVE_CHAR",
    "SQUAD_1",
    "SQUAD_2",
    "SQUAD_3",
    "SQUAD_4",
    "BOSS",
    "BOSS_2",
    "BOSS_3",
    "BOSS_4",
    "ZONE",
    "DIALOG",
)

PORTRAIT_SLOT_NAMES: frozenset[str] = frozenset(
    {"ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4"}
)

BOSS_SLOT_NAMES: frozenset[str] = frozenset(
    {"BOSS", "BOSS_2", "BOSS_3", "BOSS_4"}
)

GAME_ROI_DEFAULT_MODES: dict[str, str] = {
    "ACTIVE_CHAR": "atlas",
    "SQUAD_1": "atlas",
    "SQUAD_2": "atlas",
    "SQUAD_3": "atlas",
    "SQUAD_4": "atlas",
    "BOSS": "atlas+ocr",
    "BOSS_2": "atlas+ocr",
    "BOSS_3": "atlas+ocr",
    "BOSS_4": "atlas+ocr",
    "ZONE": "ocr",
    "DIALOG": "ocr",
}

ENTITY_CATEGORIES: tuple[str, ...] = (
    "character",
    "boss",
    "enemy",
    "npc",
    "item",
    "vehicle",
    "location",
    "ui",
)

ENTITY_CATEGORY_ZH: dict[str, str] = {
    "character": "角色",
    "boss": "Boss",
    "enemy": "敵人",
    "npc": "NPC",
    "item": "道具/裝備",
    "vehicle": "載具",
    "location": "地點/地標",
    "ui": "介面狀態",
}

MAX_AUTO_IMAGES_PER_ENTITY = 8
SKIN_DEDUPE_SIM_THRESHOLD = 0.76
STABILITY_MATCH_SIM_THRESHOLD = 0.90
STABILITY_MATCH_NCC_THRESHOLD = 0.85


def _slugify_game_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", str(raw or "").strip().lower()).strip("_-")
    return cleaned[:32] or f"game_{uuid.uuid4().hex[:6]}"


def _normalize_proc(proc: str) -> str:
    p = str(proc or "").strip().lower()
    return p[:-4] if p.endswith(".exe") else p


def _box_iou(a: list[int], b: list[int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return inter / float(area_a + area_b - inter)


def _ordered_atlas_slots(rois: dict[str, list[int]]) -> list[str]:
    """Always scan character/squad slots before BOSS so party portraits are learned immediately."""
    priority = (
        "ACTIVE_CHAR",
        "SQUAD_1",
        "SQUAD_2",
        "SQUAD_3",
        "SQUAD_4",
        "BOSS",
        "BOSS_2",
        "BOSS_3",
        "BOSS_4",
        "ZONE",
        "DIALOG",
    )
    ordered = [s for s in priority if s in rois]
    for s in rois:
        if s not in ordered:
            ordered.append(s)
    return ordered


def _sanitize_box(raw_box: Any) -> list[int] | None:
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return None
    try:
        x1, y1, x2, y2 = [int(round(float(v))) for v in raw_box]
    except (TypeError, ValueError):
        return None
    x1 = max(0, min(999, x1))
    y1 = max(0, min(999, y1))
    x2 = max(1, min(1000, x2))
    y2 = max(1, min(1000, y2))
    if x2 - x1 < 6 or y2 - y1 < 6:
        return None
    return [x1, y1, x2, y2]


def get_default_game_profiles() -> list[dict[str, Any]]:
    return [
        {
            "id": "nte",
            "display_name": "異環 (Neverness to Everness)",
            "enabled": True,
            "match_process": ["nteglobalgame.exe", "htgame.exe"],
            "match_title": ["異環", "neverness"],
            "match_threshold": 0.68,
            "auto_learn": True,
            "auto_enroll_threshold": 0.85,
            "daily_cloud_cap": 150,
            "rois": {},
            "roi_modes": dict(GAME_ROI_DEFAULT_MODES),
        }
    ]


def sanitize_game_profile(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    gid = _slugify_game_id(str(raw.get("id") or raw.get("display_name") or ""))
    display_name = redact_sensitive_text(str(raw.get("display_name") or gid)).strip()[:80] or gid
    enabled = bool(raw.get("enabled", True))

    raw_procs = raw.get("match_process")
    match_process: list[str] = []
    if isinstance(raw_procs, list):
        for p in raw_procs[:12]:
            if isinstance(p, str) and p.strip():
                clean_p = p.strip().lower()[:64]
                if clean_p not in match_process:
                    match_process.append(clean_p)
    elif isinstance(raw_procs, str) and raw_procs.strip():
        for p in raw_procs.split(","):
            clean_p = p.strip().lower()[:64]
            if clean_p and clean_p not in match_process:
                match_process.append(clean_p)

    raw_titles = raw.get("match_title")
    match_title: list[str] = []
    if isinstance(raw_titles, list):
        for t in raw_titles[:12]:
            if isinstance(t, str) and t.strip():
                clean_t = t.strip().lower()[:64]
                if clean_t not in match_title:
                    match_title.append(clean_t)
    elif isinstance(raw_titles, str) and raw_titles.strip():
        for t in raw_titles.split(","):
            clean_t = t.strip().lower()[:64]
            if clean_t and clean_t not in match_title:
                match_title.append(clean_t)

    try:
        threshold = float(raw.get("match_threshold", 0.68))
        if not np.isfinite(threshold):
            threshold = 0.68
    except (TypeError, ValueError):
        threshold = 0.68
    threshold = round(max(0.45, min(0.95, threshold)), 2)

    auto_learn = bool(raw.get("auto_learn", True))
    try:
        auto_enroll_threshold = float(raw.get("auto_enroll_threshold", 0.85))
        if not np.isfinite(auto_enroll_threshold):
            auto_enroll_threshold = 0.85
    except (TypeError, ValueError):
        auto_enroll_threshold = 0.85
    auto_enroll_threshold = round(max(0.55, min(0.98, auto_enroll_threshold)), 2)

    try:
        daily_cloud_cap = int(round(float(raw.get("daily_cloud_cap", 150))))
    except (TypeError, ValueError):
        daily_cloud_cap = 150
    # 0 = unlimited; otherwise clamp to 1..2000
    daily_cloud_cap = 0 if daily_cloud_cap <= 0 else min(2000, daily_cloud_cap)

    rois: dict[str, list[int]] = {}
    raw_rois = raw.get("rois")
    if isinstance(raw_rois, dict):
        for k, v in raw_rois.items():
            slot = str(k or "").strip().upper()[:24]
            if not slot:
                continue
            box = _sanitize_box(v)
            if box is not None:
                rois[slot] = box

    roi_modes: dict[str, str] = dict(GAME_ROI_DEFAULT_MODES)
    raw_modes = raw.get("roi_modes")
    if isinstance(raw_modes, dict):
        for k, v in raw_modes.items():
            slot = str(k or "").strip().upper()[:24]
            mode = str(v or "").strip().lower()
            if slot and mode in ("atlas", "ocr", "atlas+ocr"):
                roi_modes[slot] = mode

    return {
        "id": gid,
        "display_name": display_name,
        "enabled": enabled,
        "match_process": match_process,
        "match_title": match_title,
        "match_threshold": threshold,
        "auto_learn": auto_learn,
        "auto_enroll_threshold": auto_enroll_threshold,
        "daily_cloud_cap": daily_cloud_cap,
        "rois": rois,
        "roi_modes": roi_modes,
    }


def sanitize_atlas_entity(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = redact_sensitive_text(str(raw.get("name") or "")).strip()[:60]
    if not name:
        return None
    eid = re.sub(r"[^a-zA-Z0-9_-]+", "", str(raw.get("id") or "").strip())[:40]
    if not eid:
        eid = f"ent_{uuid.uuid4().hex[:8]}"
    category = str(raw.get("category") or "character").strip().lower()
    if category not in ENTITY_CATEGORIES:
        category = "character"

    raw_aliases = raw.get("aliases")
    aliases: list[str] = []
    if isinstance(raw_aliases, list):
        for a in raw_aliases[:10]:
            if isinstance(a, str) and a.strip():
                ca = redact_sensitive_text(a).strip()[:40]
                if ca and ca.lower() != name.lower() and ca not in aliases:
                    aliases.append(ca)
    elif isinstance(raw_aliases, str) and raw_aliases.strip():
        for a in re.split(r"[,，、/]+", raw_aliases):
            ca = redact_sensitive_text(a).strip()[:40]
            if ca and ca.lower() != name.lower() and ca not in aliases:
                aliases.append(ca)

    lore = redact_sensitive_text(str(raw.get("lore") or "")).strip()[:240]

    raw_tags = raw.get("tags")
    tags: list[str] = []
    if isinstance(raw_tags, list):
        for t in raw_tags[:8]:
            if isinstance(t, str) and t.strip():
                ct = redact_sensitive_text(t).strip().lower()[:32]
                if ct and ct not in tags:
                    tags.append(ct)
    elif isinstance(raw_tags, str) and raw_tags.strip():
        for t in re.split(r"[,，、]+", raw_tags):
            ct = redact_sensitive_text(t).strip().lower()[:32]
            if ct and ct not in tags:
                tags.append(ct)

    raw_imgs = raw.get("images")
    images: list[str] = []
    if isinstance(raw_imgs, list):
        for img in raw_imgs[:12]:
            if isinstance(img, str) and img.strip():
                # Keep basename only to prevent directory traversal
                fname = Path(img.strip()).name
                if fname and fname not in images:
                    images.append(fname)

    return {
        "id": eid,
        "name": name,
        "category": category,
        "aliases": aliases,
        "lore": lore,
        "tags": tags,
        "images": images,
        "created_at": str(raw.get("created_at") or time.strftime("%Y-%m-%d %H:%M:%S")),
    }
