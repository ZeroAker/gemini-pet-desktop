from __future__ import annotations

from collections import deque
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text
from vision.visual_embedder import (
    MIN_PORTRAIT_BRIGHTNESS,
    MIN_PORTRAIT_SATURATION,
    MIN_PORTRAIT_SHARPNESS,
    DinoV2OnnxEmbedder,
    compare_visual_features,
    compute_crop_quality,
    encode_bgr_jpeg_b64 as _encode_bgr_jpeg_b64,
    extract_visual_features,
    is_clean_portrait_for_auto_learn,
    is_informative_crop,
)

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


def crop_normalized_box(bgr: np.ndarray, box: list[int]) -> np.ndarray | None:
    if bgr is None or bgr.size == 0 or len(box) != 4:
        return None
    h, w = bgr.shape[:2]
    if w < 4 or h < 4:
        return None
    x1 = max(0, min(w - 2, int(round(box[0] * w / 1000.0))))
    y1 = max(0, min(h - 2, int(round(box[1] * h / 1000.0))))
    x2 = max(x1 + 2, min(w, int(round(box[2] * w / 1000.0))))
    y2 = max(y1 + 2, min(h, int(round(box[3] * h / 1000.0))))
    crop = bgr[y1:y2, x1:x2]
    return crop if crop.size > 0 else None


def parse_boss_names_from_ocr(ocr_text: str) -> list[str]:
    """Parse 1..4 Boss names from a single or multi-boss HUD OCR string (e.g. 'Lv.80 斑蝶  Lv.80 囿巢鳥')."""
    raw = str(ocr_text or "").strip()
    if not raw:
        return []
    # Strip HP counters like '12345/50000', percentages like '78%', and standalone numeric blocks
    cleaned = re.sub(r"\b\d+(?:[.,]\d+)?\s*/\s*\d+(?:[.,]\d+)?\b", "\n", raw)
    cleaned = re.sub(r"\b\d+(?:[.,]\d+)?%", "\n", cleaned)
    # Split on level markers ('Lv.80', 'Lv 80', '等級80'), newlines, pipes, bullets, or wide gaps
    cleaned = re.sub(r"(?:lv\.?|level|等級)\s*\d+", "\n", cleaned, flags=re.IGNORECASE)
    parts = re.split(r"[\r\n|｜/／•·]+|\s{2,}", cleaned)

    names: list[str] = []
    seen_low: set[str] = set()
    for part in parts:
        seg = re.sub(r"^[\s\-_:：,，.。()（）\[\]【】!！?？~～0-9]+", "", part)
        seg = re.sub(r"[\s\-_:：,，.。()（）\[\]【】!！?？~～0-9]+$", "", seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        if not seg:
            continue
        # Require at least 2 CJK/Latin letters (filters out lone digits/noise like '80' or 'Lv')
        letters_only = re.sub(r"[^a-zA-Z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+", "", seg)
        if len(letters_only) < 2 or letters_only.lower() in ("lv", "hp", "mp", "boss"):
            continue
        key = seg.lower()
        if key not in seen_low:
            seen_low.add(key)
            names.append(seg[:40])
        if len(names) >= 4:
            break
    return names


def has_meaningful_boss_text(ocr_text: str) -> bool:
    """Require at least 1 valid Boss name token in BOSS ROI OCR to avoid scanning empty sky/scenery."""
    return len(parse_boss_names_from_ocr(ocr_text)) >= 1


_PINK_RING_GRID_SIZE = 64


def _build_pink_ring_arc_masks() -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray], ...]:
    """Precompute lower-arc annular masks across slight portrait-center offsets for 64x64 crops."""
    size = _PINK_RING_GRID_SIZE
    yy, xx = np.mgrid[0:size, 0:size]
    xn = xx / float(size - 1)
    yn = yy / float(size - 1)
    masks: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    for cx in (0.44, 0.47, 0.50):
        for cy in (0.51, 0.54):
            dx = xn - cx
            dy = yn - cy
            dist = np.sqrt(dx * dx + dy * dy)
            ang = np.arctan2(dy, dx)  # pi/2 is straight down (6 o'clock)
            band = (
                (dist >= 0.25)
                & (dist <= 0.39)
                & (yn >= cy + 0.05)
                & (xn <= cx + 0.34)
                & (ang >= 0.20)
                & (ang <= np.pi - 0.15)
            )
            sec_l = band & (ang >= 2.05)
            sec_c = band & (ang >= 1.05) & (ang < 2.05)
            sec_r = band & (ang < 1.05)
            inner = (dist <= 0.20) & (yn <= cy + 0.12)
            masks.append((band, sec_l, sec_c, sec_r, inner))
    return tuple(masks)


_PINK_RING_ARC_MASKS = _build_pink_ring_arc_masks()


def score_active_squad_pink_ring(crop_bgr: np.ndarray) -> float:
    """Score the deep pink/magenta bottom circular gradient ring wrapping active NTE squad portraits."""
    if crop_bgr is None or crop_bgr.size == 0 or crop_bgr.shape[0] < 8 or crop_bgr.shape[1] < 8:
        return 0.0
    resized = cv2.resize(crop_bgr, (_PINK_RING_GRID_SIZE, _PINK_RING_GRID_SIZE), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    b, g, r = cv2.split(resized.astype(np.int16))
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    pink = (
        (H >= 144)
        & (H <= 179)
        & (S >= 90)
        & (V >= 80)
        & ((r - g) >= 40)
        & (b >= (g + 8))
    )
    if not np.any(pink):
        return 0.0

    best_score = 0.0
    for band, sec_l, sec_c, sec_r, inner in _PINK_RING_ARC_MASKS:
        if not np.any(band):
            continue
        d_l = float(np.mean(pink[sec_l])) if np.any(sec_l) else 0.0
        d_c = float(np.mean(pink[sec_c])) if np.any(sec_c) else 0.0
        d_r = float(np.mean(pink[sec_r])) if np.any(sec_r) else 0.0

        # Active crescent always spans the bottom-center rim under chin/collar; pink hair mainly hits side flanks
        center_gate = min(1.0, d_c / 0.22)
        sectors_hit = int(d_l >= 0.14) + int(d_c >= 0.16) + int(d_r >= 0.14)
        continuity = 0.35 + 0.20 * sectors_hit + (0.05 if sectors_hit == 3 else 0.0)
        arc_weighted = 0.25 * d_l + 0.50 * d_c + 0.25 * d_r

        inner_pink = float(np.mean(pink[inner])) if np.any(inner) else 0.0
        # Keep penalty mild so crimson/red-haired characters (e.g. 殘虹) are not suppressed when active
        eff = max(0.0, arc_weighted * center_gate * continuity - 0.18 * max(0.0, inner_pink - 0.32))
        if eff > best_score:
            best_score = eff
    return round(best_score, 4)


def has_boss_hp_bar_visual(bgr: np.ndarray) -> bool:
    """Horizontal-bar heuristic tuned for single & multi-boss (1..4) HUD bars, including low-HP (~10%) states."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    if w < 40 or h < 12:
        return False
    resized = cv2.resize(bgr, (200, 48), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gy = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    # Crisp horizontal HUD bar(s) produce rows with continuous horizontal edges spanning >= 28% width
    strong_rows = np.mean(gy >= 30.0, axis=1)
    if float(np.max(strong_rows)) < 0.28:
        return False
    # Check saturated HP fill (red/orange/purple/gold) OR dark empty HP bar track (low-HP boss!)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    bar_band = (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 75)
    dark_track = hsv[:, :, 2] <= 75
    max_row_sat = float(np.max(np.mean(bar_band, axis=1)))
    max_row_dark = float(np.max(np.mean(dark_track, axis=1)))
    return max_row_sat >= 0.08 and (max_row_sat >= 0.15 or max_row_dark >= 0.25)


class GameAtlasStore:
    """Local per-game visual object/character atlas & ROI cognition engine.

    Stored under Documents\\GeminiPetWorkspace\\game_atlas\\ with automatic mtime hot-reload.
    """

    def __init__(self, workspace_dir: Path, *, neural_embedder: DinoV2OnnxEmbedder | None = None) -> None:
        self.workspace_dir = workspace_dir
        self.atlas_root = workspace_dir / "game_atlas"
        self.profiles_path = self.atlas_root / "profiles.json"
        self._lock = threading.RLock()
        self._profiles_mtime: float = -1.0
        self._profiles_cache: list[dict[str, Any]] = get_default_game_profiles()
        self._entities_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._feat_cache: dict[str, tuple[float, dict[str, np.ndarray]]] = {}
        self.neural_embedder = (
            neural_embedder
            if neural_embedder is not None
            else DinoV2OnnxEmbedder(workspace_dir / "models" / "dinov2_small.onnx")
        )
        # Automation queues & safeguards (Auto-ROI + Auto-Discovery + 1A/2A Auto-Enroll)
        self._pending_jobs: deque[dict[str, Any]] = deque(maxlen=12)
        self._inflight_jobs: dict[str, dict[str, Any]] = {}
        self._seen_unknowns: dict[str, deque[dict[str, np.ndarray]]] = {}
        self._seen_boss_texts: dict[str, set[str]] = {}
        self._slot_stability: dict[tuple[str, str], dict[str, Any]] = {}
        self._bg_roi_thumbs: dict[tuple[str, str], tuple[np.ndarray, dict[str, Any]]] = {}
        self._last_auto_cal_at: dict[str, float] = {}
        self._last_auto_id_at: dict[str, float] = {}
        self._daily_cloud_counts: dict[str, tuple[str, int]] = {}
        self._auto_events: deque[dict[str, Any]] = deque(maxlen=30)
        self.load_profiles(force=True)

    def _game_dir(self, game_id: str) -> Path:
        return self.atlas_root / _slugify_game_id(game_id)

    def _entities_path(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "atlas.json"

    def _images_dir(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "images"

    def _pending_path(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "pending.json"

    def _pending_images_dir(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "pending_images"

    def load_profiles(self, force: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            try:
                if not self.profiles_path.exists():
                    self.atlas_root.mkdir(parents=True, exist_ok=True)
                    defaults = get_default_game_profiles()
                    self.profiles_path.write_text(
                        json.dumps({"profiles": defaults}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    self._profiles_cache = defaults
                    self._profiles_mtime = self.profiles_path.stat().st_mtime
                    return [dict(p) for p in self._profiles_cache]

                mtime = self.profiles_path.stat().st_mtime
                if not force and mtime == self._profiles_mtime:
                    return [dict(p) for p in self._profiles_cache]

                raw = json.loads(self.profiles_path.read_text(encoding="utf-8"))
                items = raw.get("profiles") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                cleaned: list[dict[str, Any]] = []
                seen: set[str] = set()
                for item in items:
                    p = sanitize_game_profile(item)
                    if p and p["id"] not in seen:
                        seen.add(p["id"])
                        cleaned.append(p)
                if not cleaned:
                    cleaned = get_default_game_profiles()
                self._profiles_cache = cleaned
                self._profiles_mtime = mtime
                return [dict(p) for p in self._profiles_cache]
            except Exception as exc:
                logger.warning("Failed to load game atlas profiles: %s", exc)
                return [dict(p) for p in self._profiles_cache]

    def save_profile(self, raw_profile: dict[str, Any]) -> dict[str, Any]:
        cleaned = sanitize_game_profile(raw_profile)
        if cleaned is None:
            raise ValueError("Invalid game profile payload")
        profiles = self.load_profiles()
        replaced = False
        for i, p in enumerate(profiles):
            if p["id"] == cleaned["id"]:
                profiles[i] = cleaned
                replaced = True
                break
        if not replaced:
            profiles.append(cleaned)
        with self._lock:
            self.atlas_root.mkdir(parents=True, exist_ok=True)
            self.profiles_path.write_text(
                json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            self._profiles_cache = profiles
            try:
                self._profiles_mtime = self.profiles_path.stat().st_mtime
            except OSError:
                self._profiles_mtime = time.time()
        return dict(cleaned)

    def get_profile(self, game_id: str) -> dict[str, Any] | None:
        gid = _slugify_game_id(game_id)
        for p in self.load_profiles():
            if p["id"] == gid:
                return p
        return None

    def match_profile(
        self,
        process_name: str,
        window_title: str = "",
        exe_path: str = "",
    ) -> dict[str, Any] | None:
        proc_raw = str(process_name or "").strip().lower()
        proc_norm = _normalize_proc(proc_raw)
        title_low = str(window_title or "").strip().lower()
        path_low = str(exe_path or "").strip().lower().replace("/", "\\")

        for prof in self.load_profiles():
            if not prof.get("enabled", True):
                continue
            procs = prof.get("match_process") or []
            titles = prof.get("match_title") or []
            if not procs and not titles:
                continue
            proc_hit = any(
                (p == proc_raw or _normalize_proc(p) == proc_norm or (p and p in path_low))
                for p in procs
                if p
            ) if proc_raw else False
            title_hit = any(t in title_low for t in titles if t) if title_low else False
            if proc_hit or (not procs and title_hit) or (procs and title_hit and not proc_raw):
                return prof
        return None

    def load_entities(self, game_id: str, force: bool = False) -> list[dict[str, Any]]:
        gid = _slugify_game_id(game_id)
        path = self._entities_path(gid)
        with self._lock:
            try:
                if not path.exists():
                    return []
                mtime = path.stat().st_mtime
                cached = self._entities_cache.get(gid)
                if not force and cached is not None and cached[0] == mtime:
                    return [dict(e) for e in cached[1]]
                raw = json.loads(path.read_text(encoding="utf-8"))
                items = raw.get("entities") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                cleaned: list[dict[str, Any]] = []
                for item in items:
                    ent = sanitize_atlas_entity(item)
                    if ent:
                        cleaned.append(ent)
                self._entities_cache[gid] = (mtime, cleaned)
                return [dict(e) for e in cleaned]
            except Exception as exc:
                logger.warning("Failed to load atlas entities for %s: %s", gid, exc)
                cached = self._entities_cache.get(gid)
                return [dict(e) for e in cached[1]] if cached else []

    def _write_entities(self, game_id: str, entities: list[dict[str, Any]]) -> None:
        gid = _slugify_game_id(game_id)
        path = self._entities_path(gid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"game_id": gid, "entities": entities}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = time.time()
        self._entities_cache[gid] = (mtime, [dict(e) for e in entities])

    def upsert_entity(
        self,
        *,
        game_id: str,
        name: str,
        category: str = "character",
        aliases: list[str] | str | None = None,
        lore: str = "",
        tags: list[str] | str | None = None,
        crop_bgr: np.ndarray | None = None,
        entity_id: str = "",
        auto_learned: bool = False,
    ) -> dict[str, Any]:
        gid = _slugify_game_id(game_id)
        clean_name = redact_sensitive_text(str(name or "")).strip()[:60]
        if not clean_name:
            raise ValueError("角色／物件名稱不能為空")

        # Hold re-entrant lock across full read-modify-write so concurrent auto-enrolls never clobber each other
        with self._lock:
            entities = self.load_entities(gid, force=True)

            existing_idx = -1
            for idx, ent in enumerate(entities):
                if (entity_id and ent["id"] == entity_id) or ent["name"].lower() == clean_name.lower():
                    existing_idx = idx
                    break

            base = dict(entities[existing_idx]) if existing_idx >= 0 else {
                "id": f"ent_{uuid.uuid4().hex[:8]}",
                "name": clean_name,
                "category": category,
                "aliases": [],
                "lore": "",
                "tags": [],
                "images": [],
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            base["name"] = clean_name
            if category:
                base["category"] = category
            if aliases is not None:
                base["aliases"] = aliases
            if lore is not None and (not auto_learned or not base.get("lore")):
                base["lore"] = lore
            if tags is not None:
                base["tags"] = tags

            sanitized = sanitize_atlas_entity(base)
            if sanitized is None:
                raise ValueError("無效的圖鑑物件資料")

            if crop_bgr is not None and crop_bgr.size > 0:
                imgs_dir = self._images_dir(gid)
                imgs_dir.mkdir(parents=True, exist_ok=True)
                imgs_list = list(sanitized.get("images") or [])
                should_save_crop = True
                replace_fname = ""

                if auto_learned and imgs_list:
                    new_q = compute_crop_quality(crop_bgr)
                    new_feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
                    # Per-Skin Deduplication:
                    # - Same skin (best_sim >= 0.76): keep 1 crispest image per skin (replace in-place only if >1.25x sharper)
                    # - Distinct new skin (best_sim < 0.76): auto-append up to MAX_AUTO_IMAGES_PER_ENTITY (8 distinct skins!)
                    best_sim = 0.0
                    best_im = ""
                    if new_feats is not None:
                        for ex_im in imgs_list:
                            ex_f = self._get_cached_ref_features(imgs_dir / Path(ex_im).name)
                            if ex_f is None:
                                continue
                            sim = compare_visual_features(new_feats, ex_f)
                            if sim > best_sim:
                                best_sim = sim
                                best_im = ex_im

                    if best_im and best_sim >= SKIN_DEDUPE_SIM_THRESHOLD:
                        p_ex = imgs_dir / Path(best_im).name
                        ex_bgr = cv2.imdecode(np.fromfile(str(p_ex), dtype=np.uint8), cv2.IMREAD_COLOR) if p_ex.exists() else None
                        ex_q = compute_crop_quality(ex_bgr) if ex_bgr is not None else {"sharpness": 0.0}
                        if new_q["sharpness"] > ex_q["sharpness"] * 1.25:
                            replace_fname = best_im
                        else:
                            should_save_crop = False
                    elif len(imgs_list) >= MAX_AUTO_IMAGES_PER_ENTITY:
                        worst_sharp = float("inf")
                        worst_im = ""
                        for ex_im in imgs_list:
                            p_ex = imgs_dir / Path(ex_im).name
                            if p_ex.exists():
                                ex_bgr = cv2.imdecode(np.fromfile(str(p_ex), dtype=np.uint8), cv2.IMREAD_COLOR)
                                ex_q = compute_crop_quality(ex_bgr) if ex_bgr is not None else {"sharpness": 0.0}
                                if ex_q["sharpness"] < worst_sharp:
                                    worst_sharp = ex_q["sharpness"]
                                    worst_im = ex_im
                        if worst_im and new_q["sharpness"] > worst_sharp * 1.25:
                            replace_fname = worst_im
                        else:
                            should_save_crop = False

                if should_save_crop:
                    ch, cw = crop_bgr.shape[:2]
                    max_dim = 640.0 if (cw >= ch * 2.5) else 256.0
                    scale = min(1.0, max_dim / max(1, cw, ch))
                    save_img = (
                        cv2.resize(crop_bgr, (max(16, int(round(cw * scale))), max(16, int(round(ch * scale)))), interpolation=cv2.INTER_AREA)
                        if scale < 0.999
                        else crop_bgr
                    )
                    ok_enc, buf = cv2.imencode(".jpg", save_img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                    if not ok_enc:
                        raise RuntimeError("無法編碼參考圖 JPEG")
                    fname = f"{sanitized['id']}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.jpg"
                    img_path = imgs_dir / fname
                    img_path.write_bytes(buf.tobytes())
                    if replace_fname:
                        imgs_list = [im for im in imgs_list if im != replace_fname]
                        try:
                            old_p = imgs_dir / Path(replace_fname).name
                            if old_p.exists():
                                old_p.unlink()
                        except OSError:
                            pass
                    imgs_list.append(fname)
                    sanitized["images"] = imgs_list[-12:]

            if existing_idx >= 0:
                entities[existing_idx] = sanitized
            else:
                entities.append(sanitized)
            self._write_entities(gid, entities)
            for key in [k for k in self._bg_roi_thumbs if k[0] == gid]:
                self._bg_roi_thumbs.pop(key, None)
            return dict(sanitized)

    def delete_entity(self, game_id: str, entity_id: str, image_name: str = "") -> bool:
        gid = _slugify_game_id(game_id)
        with self._lock:
            entities = self.load_entities(gid, force=True)
            imgs_dir = self._images_dir(gid)
            changed = False
            deleted_full = False
            new_entities: list[dict[str, Any]] = []
            for ent in entities:
                if ent["id"] != entity_id:
                    new_entities.append(ent)
                    continue
                if image_name:
                    target_img = Path(image_name).name
                    kept_imgs = [im for im in ent.get("images", []) if im != target_img]
                    if len(kept_imgs) != len(ent.get("images", [])):
                        changed = True
                        ent = {**ent, "images": kept_imgs}
                        try:
                            p = imgs_dir / target_img
                            if p.exists():
                                p.unlink()
                        except OSError:
                            pass
                    new_entities.append(ent)
                else:
                    changed = True
                    deleted_full = True
                    for im in ent.get("images", []):
                        try:
                            p = imgs_dir / Path(im).name
                            if p.exists():
                                p.unlink()
                        except OSError:
                            pass
            if changed:
                self._write_entities(gid, new_entities)
                for key in [k for k in self._bg_roi_thumbs if k[0] == gid]:
                    self._bg_roi_thumbs.pop(key, None)
                if deleted_full:
                    # Reset session dedupe caches so manually deleted entities (e.g. re-testing Boss auto-learn)
                    # can be re-learned immediately without restarting the Sidecar!
                    self._seen_unknowns.pop(gid, None)
                    self._seen_boss_texts.pop(gid, None)
                    for key in [k for k in self._slot_stability if k[0] == gid]:
                        self._slot_stability.pop(key, None)
            return changed

    def get_image_bytes(self, game_id: str, filename: str) -> bytes | None:
        gid = _slugify_game_id(game_id)
        fname = Path(str(filename or "")).name
        if not fname:
            return None
        path = self._images_dir(gid) / fname
        if not path.exists() or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def list_profiles_summary(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for prof in self.load_profiles():
            ents = self.load_entities(prof["id"])
            img_count = sum(len(e.get("images") or []) for e in ents)
            cand_count = len(self.load_pending_candidates(prof["id"]))
            out.append(
                {
                    **prof,
                    "entity_count": len(ents),
                    "image_count": img_count,
                    "pending_count": cand_count,
                }
            )
        return out

    # ==================== AUTOMATION (1A + 2A): AUTO-ROI, DISCOVERY & PENDING QUEUE ====================

    def _today_key(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _get_daily_count(self, game_id: str) -> int:
        day, cnt = self._daily_cloud_counts.get(game_id, ("", 0))
        return cnt if day == self._today_key() else 0

    def _bump_daily_count(self, game_id: str) -> int:
        today = self._today_key()
        day, cnt = self._daily_cloud_counts.get(game_id, ("", 0))
        nxt = (cnt + 1) if day == today else 1
        self._daily_cloud_counts[game_id] = (today, nxt)
        return nxt

    def _record_auto_event(self, payload: dict[str, Any]) -> None:
        item = {"ts": time.strftime("%H:%M:%S"), **payload}
        with self._lock:
            self._auto_events.appendleft(item)

    def _is_seen_unknown(self, game_id: str, feats: dict[str, np.ndarray]) -> bool:
        bucket = self._seen_unknowns.get(game_id)
        if not bucket:
            return False
        for prev in bucket:
            if compare_visual_features(feats, prev) >= 0.84:
                return True
        return False

    def _remember_unknown(self, game_id: str, feats: dict[str, np.ndarray]) -> None:
        bucket = self._seen_unknowns.get(game_id)
        if bucket is None:
            bucket = deque(maxlen=80)
            self._seen_unknowns[game_id] = bucket
        bucket.append(feats)

    def load_pending_candidates(self, game_id: str) -> list[dict[str, Any]]:
        gid = _slugify_game_id(game_id)
        path = self._pending_path(gid)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("candidates") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            return [dict(c) for c in items if isinstance(c, dict) and c.get("id")]
        except Exception:
            return []

    def _save_pending_candidates(self, game_id: str, items: list[dict[str, Any]]) -> None:
        gid = _slugify_game_id(game_id)
        path = self._pending_path(gid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"game_id": gid, "candidates": items[-40:]}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def get_pending_image_bytes(self, game_id: str, filename: str) -> bytes | None:
        gid = _slugify_game_id(game_id)
        fname = Path(str(filename or "")).name
        if not fname:
            return None
        path = self._pending_images_dir(gid) / fname
        if not path.exists() or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def enqueue_auto_calibrate(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        force: bool = False,
    ) -> dict[str, Any] | None:
        gid = profile["id"]
        now = time.time()
        with self._lock:
            if not force:
                if not profile.get("auto_learn", True):
                    return None
                if profile.get("rois"):
                    return None
                if (now - self._last_auto_cal_at.get(gid, 0.0)) < 180.0:
                    return None
                cap = int(profile.get("daily_cloud_cap", 150))
                if cap > 0 and self._get_daily_count(gid) >= cap:
                    return None
                # Avoid duplicate queued/inflight auto_calibrate for same game
                if any(j.get("type") == "auto_calibrate" and j.get("game_id") == gid for j in self._pending_jobs):
                    return None
                if any(j.get("type") == "auto_calibrate" and j.get("game_id") == gid for j in self._inflight_jobs.values()):
                    return None
            if not is_informative_crop(raw_bgr):
                return None
            img_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=1280, max_h=720, quality=84)
            if not img_b64:
                return None
            job_id = f"job_cal_{uuid.uuid4().hex[:8]}"
            job_payload = {
                "job_id": job_id,
                "type": "auto_calibrate",
                "game_id": gid,
                "game_name": profile["display_name"],
                "process_name": process_name,
                "image_base64": img_b64,
                "image_mime": "image/jpeg",
            }
            self._pending_jobs.append(job_payload)
            self._last_auto_cal_at[gid] = now
            self._bump_daily_count(gid)
        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_calibrate",
                "status": "queued",
                "detail": f"已排入雲端自動框選 HUD（{profile['display_name']}）",
            }
        )
        return {"job_id": job_id, "type": "auto_calibrate", "game_id": gid}

    def _maybe_enqueue_auto_identify(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        *,
        slot: str,
        crop_bgr: np.ndarray,
        ocr_hint: str = "",
        bypass_throttle: bool = False,
    ) -> dict[str, Any] | None:
        gid = profile["id"]
        if not profile.get("auto_learn", True):
            return None
        is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
        is_boss_slot = slot in BOSS_SLOT_NAMES
        if is_portrait_slot:
            if not is_clean_portrait_for_auto_learn(crop_bgr):
                return None
        elif not is_informative_crop(crop_bgr):
            return None
        feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
        if feats is None:
            return None

        boss_names = parse_boss_names_from_ocr(ocr_hint) if is_boss_slot else []
        boss_text_key = "|".join(sorted(n.lower() for n in boss_names)) if boss_names else ""

        now = time.time()
        with self._lock:
            if not bypass_throttle and (now - self._last_auto_id_at.get(gid, 0.0)) < 3.0:
                return None
            cap = int(profile.get("daily_cloud_cap", 150))
            if cap > 0 and self._get_daily_count(gid) >= cap:
                return None
            if is_boss_slot and boss_text_key:
                # Dedupe Bosses by parsed OCR names rather than red HP bar color so different Bosses never collide!
                seen_texts = self._seen_boss_texts.get(gid)
                if seen_texts and boss_text_key in seen_texts:
                    return None
            elif self._is_seen_unknown(gid, feats):
                return None
            if len(self._pending_jobs) >= 10:
                return None

            if is_boss_slot:
                crop_b64 = _encode_bgr_jpeg_b64(crop_bgr, max_w=720, max_h=260, quality=92)
            else:
                crop_b64 = _encode_bgr_jpeg_b64(crop_bgr, max_w=256, max_h=256, quality=90)
            ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
            if not crop_b64:
                return None

            existing_names = [e["name"] for e in self.load_entities(gid)]
            job_id = f"job_id_{uuid.uuid4().hex[:8]}"
            job_payload = {
                "job_id": job_id,
                "type": "auto_identify",
                "game_id": gid,
                "game_name": profile["display_name"],
                "slot": slot,
                "crop_base64": crop_b64,
                "context_base64": ctx_b64,
                "ocr_hint": ocr_hint[:200],
                "existing_names": existing_names[:40],
                "_crop_bgr": crop_bgr.copy(),
                "_feats": feats,
            }
            if is_boss_slot and boss_text_key:
                self._seen_boss_texts.setdefault(gid, set()).add(boss_text_key)
            else:
                self._remember_unknown(gid, feats)
            self._pending_jobs.append(job_payload)
            self._last_auto_id_at[gid] = now
            self._bump_daily_count(gid)

        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_identify",
                "status": "queued",
                "slot": slot,
                "detail": f"偵測到 [{slot}] 未知{'Boss' if is_boss_slot else '角色／物件'}{('（' + ' / '.join(boss_names) + '）') if boss_names else ''}，排入雲端聯網辨識...",
            }
        )
        return {"job_id": job_id, "type": "auto_identify", "game_id": gid, "slot": slot}

    def _enqueue_auto_identify_batch(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        items: list[dict[str, Any]],
        *,
        bypass_throttle: bool = False,
    ) -> int:
        """Queue 1 single auto_identify job (if 1 slot) or 1 shared-context auto_identify_batch job (if 2..6 slots)."""
        if not items or not profile.get("auto_learn", True):
            return 0
        if len(items) == 1:
            one = items[0]
            q = self._maybe_enqueue_auto_identify(
                profile,
                raw_bgr,
                slot=str(one["slot"]),
                crop_bgr=one["crop_bgr"],
                ocr_hint=str(one.get("ocr_hint") or ""),
                bypass_throttle=bypass_throttle,
            )
            return 1 if q is not None else 0

        gid = profile["id"]
        prepared: list[dict[str, Any]] = []
        for raw_item in items[:6]:
            slot = str(raw_item["slot"])
            crop_bgr = raw_item["crop_bgr"]
            ocr_hint = str(raw_item.get("ocr_hint") or "")
            is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
            is_boss_slot = slot in BOSS_SLOT_NAMES
            if is_portrait_slot:
                if not is_clean_portrait_for_auto_learn(crop_bgr):
                    continue
            elif not is_informative_crop(crop_bgr):
                continue
            feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
            if feats is None:
                continue
            boss_names = parse_boss_names_from_ocr(ocr_hint) if is_boss_slot else []
            boss_text_key = "|".join(sorted(n.lower() for n in boss_names)) if boss_names else ""
            prepared.append(
                {
                    "slot": slot,
                    "crop_bgr": crop_bgr,
                    "ocr_hint": ocr_hint,
                    "feats": feats,
                    "is_boss_slot": is_boss_slot,
                    "boss_names": boss_names,
                    "boss_text_key": boss_text_key,
                }
            )

        if not prepared:
            return 0
        if len(prepared) == 1:
            one = prepared[0]
            q = self._maybe_enqueue_auto_identify(
                profile,
                raw_bgr,
                slot=one["slot"],
                crop_bgr=one["crop_bgr"],
                ocr_hint=one["ocr_hint"],
                bypass_throttle=bypass_throttle,
            )
            return 1 if q is not None else 0

        now = time.time()
        accepted: list[dict[str, Any]] = []
        with self._lock:
            if not bypass_throttle and (now - self._last_auto_id_at.get(gid, 0.0)) < 3.0:
                return 0
            cap = int(profile.get("daily_cloud_cap", 150))
            if cap > 0 and self._get_daily_count(gid) >= cap:
                return 0
            if len(self._pending_jobs) >= 10:
                return 0

            seen_batch_boss_keys: set[str] = set()
            seen_batch_feats: list[dict[str, np.ndarray]] = []
            for p in prepared:
                if p["is_boss_slot"] and p["boss_text_key"]:
                    seen_texts = self._seen_boss_texts.get(gid)
                    if (seen_texts and p["boss_text_key"] in seen_texts) or p["boss_text_key"] in seen_batch_boss_keys:
                        continue
                    seen_batch_boss_keys.add(p["boss_text_key"])
                else:
                    if self._is_seen_unknown(gid, p["feats"]):
                        continue
                    if any(compare_visual_features(p["feats"], prev) >= 0.84 for prev in seen_batch_feats):
                        continue
                    seen_batch_feats.append(p["feats"])

                if p["is_boss_slot"]:
                    crop_b64 = _encode_bgr_jpeg_b64(p["crop_bgr"], max_w=720, max_h=260, quality=92)
                else:
                    crop_b64 = _encode_bgr_jpeg_b64(p["crop_bgr"], max_w=256, max_h=256, quality=90)
                if not crop_b64:
                    continue
                accepted.append({**p, "crop_b64": crop_b64})

            if not accepted:
                return 0
            if len(accepted) == 1:
                one = accepted[0]
                ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
                existing_names = [e["name"] for e in self.load_entities(gid)]
                job_id = f"job_id_{uuid.uuid4().hex[:8]}"
                job_payload = {
                    "job_id": job_id,
                    "type": "auto_identify",
                    "game_id": gid,
                    "game_name": profile["display_name"],
                    "slot": one["slot"],
                    "crop_base64": one["crop_b64"],
                    "context_base64": ctx_b64,
                    "ocr_hint": one["ocr_hint"][:200],
                    "existing_names": existing_names[:40],
                    "_crop_bgr": one["crop_bgr"].copy(),
                    "_feats": one["feats"],
                }
                if one["is_boss_slot"] and one["boss_text_key"]:
                    self._seen_boss_texts.setdefault(gid, set()).add(one["boss_text_key"])
                else:
                    self._remember_unknown(gid, one["feats"])
                self._pending_jobs.append(job_payload)
                self._last_auto_id_at[gid] = now
                self._bump_daily_count(gid)
                single_event_slot = one["slot"]
                single_is_boss = one["is_boss_slot"]
                single_boss_names = one["boss_names"]
                batch_slot_labels: list[str] = []
            else:
                ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
                existing_names = [e["name"] for e in self.load_entities(gid)]
                job_id = f"job_idb_{uuid.uuid4().hex[:8]}"
                job_payload = {
                    "job_id": job_id,
                    "type": "auto_identify_batch",
                    "game_id": gid,
                    "game_name": profile["display_name"],
                    "context_base64": ctx_b64,
                    "existing_names": existing_names[:40],
                    "crops": [
                        {
                            "slot": item["slot"],
                            "crop_base64": item["crop_b64"],
                            "ocr_hint": item["ocr_hint"][:200],
                        }
                        for item in accepted
                    ],
                    "_slots_meta": [
                        {
                            "slot": item["slot"],
                            "crop_bgr": item["crop_bgr"].copy(),
                            "feats": item["feats"],
                        }
                        for item in accepted
                    ],
                }
                for item in accepted:
                    if item["is_boss_slot"] and item["boss_text_key"]:
                        self._seen_boss_texts.setdefault(gid, set()).add(item["boss_text_key"])
                    else:
                        self._remember_unknown(gid, item["feats"])
                self._pending_jobs.append(job_payload)
                self._last_auto_id_at[gid] = now
                self._bump_daily_count(gid)
                single_event_slot = ""
                single_is_boss = False
                single_boss_names = []
                batch_slot_labels = [item["slot"] for item in accepted]

        if single_event_slot:
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_identify",
                    "status": "queued",
                    "slot": single_event_slot,
                    "detail": f"偵測到 [{single_event_slot}] 未知{'Boss' if single_is_boss else '角色／物件'}{('（' + ' / '.join(single_boss_names) + '）') if single_boss_names else ''}，排入雲端聯網辨識...",
                }
            )
            return 1

        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_identify",
                "status": "queued",
                "slot": ",".join(batch_slot_labels),
                "detail": f"打包 {len(batch_slot_labels)} 個未知欄位（{', '.join(batch_slot_labels)}），共用 1 張全圖排入批次聯網辨識...",
            }
        )
        return len(batch_slot_labels)

    def _check_slot_temporal_stability(
        self,
        game_id: str,
        slot: str,
        feats: dict[str, np.ndarray],
        *,
        required_hits: int = 2,
    ) -> bool:
        """Require an unknown crop in a slot to stay visually steady across consecutive Stage-0 scans
        (prevents half-cropped character-select menus, scrolling lists, and transition animations from
        being sent to the cloud!)."""
        key = (game_id, slot)
        now = time.time()
        with self._lock:
            prev = self._slot_stability.get(key)
            if prev is not None and (now - float(prev.get("ts", 0.0))) <= 16.0:
                sim = compare_visual_features(feats, prev["feats"])
                ncc = float(np.dot(feats["gray"], prev["feats"]["gray"]))
                if sim >= STABILITY_MATCH_SIM_THRESHOLD and ncc >= STABILITY_MATCH_NCC_THRESHOLD:
                    hits = int(prev.get("hits", 1)) + 1
                    self._slot_stability[key] = {"feats": feats, "ts": now, "hits": hits}
                    if hits >= required_hits:
                        self._slot_stability.pop(key, None)
                        return True
                    return False
            self._slot_stability[key] = {"feats": feats, "ts": now, "hits": 1}
            return required_hits <= 1

    def _clear_slot_stability(self, game_id: str, slot: str) -> None:
        with self._lock:
            self._slot_stability.pop((game_id, slot), None)

    def background_discover_frame(
        self,
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        window_title: str = "",
        exe_path: str = "",
        ocr_worker: Any = None,
        require_stability: bool = True,
    ) -> int:
        """Ultra-fast (<2ms, 0 LLM) Stage-0 background scanner: auto-calibrates uncalibrated games
        and queues ALL unknown party/boss portraits once visually stable (ignoring menus/half-crops)."""
        profile = self.match_profile(process_name, window_title, exe_path)
        if profile is None or not profile.get("enabled", True) or not profile.get("auto_learn", True):
            return 0

        gid = profile["id"]
        rois = profile.get("rois") or {}
        if not rois:
            cal = self.enqueue_auto_calibrate(profile, raw_bgr, process_name=process_name)
            return 1 if cal else 0

        roi_modes = profile.get("roi_modes") or GAME_ROI_DEFAULT_MODES
        threshold = float(profile.get("match_threshold", 0.68))

        # Ignore duplicate ACTIVE_CHAR if it overlaps one of SQUAD_1..4 (e.g. NTE/Genshin style HUD)
        squad_slots = [s for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") if s in rois]
        squad_boxes = [rois[s] for s in squad_slots]

        # Pre-check how many known squad members are visible on screen right now:
        # If the atlas already knows >=2 characters yet 0 squad slots match right now, the player is very likely
        # on a full-screen menu/character-select UI -> require 3 steady scans (~8-12s) instead of 2!
        known_char_count = sum(1 for e in self.load_entities(gid) if e.get("category") == "character")
        matched_squad_now = 0
        slot_match_cache: dict[str, tuple[np.ndarray | None, dict[str, Any] | None]] = {}
        for slot in _ordered_atlas_slots(rois):
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            if "atlas" not in mode:
                continue
            box = rois[slot]
            if slot == "ACTIVE_CHAR" and any(_box_iou(box, sb) >= 0.65 for sb in squad_boxes):
                continue
            crop = crop_normalized_box(raw_bgr, box)
            if crop is None:
                slot_match_cache[slot] = (None, None)
                continue
            if slot in BOSS_SLOT_NAMES:
                # BOSS slots are evaluated via HP-bar check + Multi-Boss OCR (never skip at loose 0.68 bar similarity!)
                slot_match_cache[slot] = (crop, None)
                continue
            cats = ("character",) if slot in PORTRAIT_SLOT_NAMES else None
            # 24x24 grayscale ROI cache: skip DINOv2-small CPU ONNX inference when a matched slot is visually unchanged
            gray_crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
            thumb24 = cv2.resize(gray_crop, (24, 24), interpolation=cv2.INTER_AREA)
            cache_key = (gid, slot)
            cached_entry = self._bg_roi_thumbs.get(cache_key)
            if cached_entry is not None:
                prev_thumb, prev_match = cached_entry
                if prev_match.get("matched") and float(np.mean(cv2.absdiff(thumb24, prev_thumb))) < 2.5:
                    m = prev_match
                    slot_match_cache[slot] = (crop, m)
                    if slot in squad_slots and m.get("matched"):
                        matched_squad_now += 1
                    continue
            m = self.match_crop(gid, crop, threshold=threshold, categories=cats)
            if m.get("matched"):
                self._bg_roi_thumbs[cache_key] = (thumb24, m)
            else:
                self._bg_roi_thumbs.pop(cache_key, None)
            slot_match_cache[slot] = (crop, m)
            if slot in squad_slots and m.get("matched"):
                matched_squad_now += 1

        # Stricter stability requirement when 0 known squad portraits are visible (possible menu/char-select screen)
        portrait_req_hits = 3 if (known_char_count >= 2 and len(squad_slots) >= 2 and matched_squad_now == 0) else 2

        pending_id_items: list[dict[str, Any]] = []
        for slot in _ordered_atlas_slots(rois):
            if len(pending_id_items) >= 4:
                break
            if slot not in slot_match_cache:
                continue
            crop, m = slot_match_cache[slot]
            if crop is None:
                self._clear_slot_stability(gid, slot)
                continue
            if m and m.get("matched"):
                self._clear_slot_stability(gid, slot)
                continue

            is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
            is_boss_slot = slot in BOSS_SLOT_NAMES
            if is_portrait_slot:
                if not is_clean_portrait_for_auto_learn(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
            elif not is_informative_crop(crop):
                self._clear_slot_stability(gid, slot)
                continue

            ocr_hint = ""
            boss_ocr_confirmed = False
            # BOSS slot gate: handle 1..4 Bosses per fight & never drop Bosses just because WinRT OCR missed stylized italic text!
            if is_boss_slot:
                if not has_boss_hp_bar_visual(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
                if ocr_worker is not None:
                    try:
                        b_ocr, _ = ocr_worker.read_rois(raw_bgr, {slot: rois[slot]})
                        ocr_hint = redact_sensitive_text(str(b_ocr.get(slot) or "")).strip()[:200]
                    except Exception:
                        ocr_hint = ""
                parsed_bosses = parse_boss_names_from_ocr(ocr_hint)
                if parsed_bosses:
                    unknown_bosses = [nm for nm in parsed_bosses if self.resolve_entity_by_text(gid, nm) is None]
                    if not unknown_bosses:
                        self._clear_slot_stability(gid, slot)
                        continue
                    ocr_hint = " / ".join(parsed_bosses)
                    boss_ocr_confirmed = True
                else:
                    # OCR unreadable (e.g. stylized italic CJK like '囿巢鳥') -> only skip if strict visual Boss match (>=0.85) hits!
                    strict_m = self.match_crop(
                        gid,
                        crop,
                        threshold=max(threshold + 0.16, 0.85),
                        categories=("boss", "enemy"),
                    )
                    if strict_m.get("matched"):
                        self._clear_slot_stability(gid, slot)
                        continue

            if require_stability:
                if is_boss_slot and boss_ocr_confirmed:
                    # Visual HP bar + WinRT OCR already confirmed an unknown Boss name -> queue immediately!
                    pass
                elif is_boss_slot:
                    # Boss HP bar shrinks during combat so pixel NCC drops; just require 2 consecutive visual-bar scans (~4s)
                    now_s = time.time()
                    key = (gid, slot)
                    with self._lock:
                        prev_b = self._slot_stability.get(key)
                        if prev_b is not None and (now_s - float(prev_b.get("ts", 0.0))) <= 16.0:
                            hits = int(prev_b.get("hits", 1)) + 1
                            if hits >= 2:
                                self._slot_stability.pop(key, None)
                            else:
                                self._slot_stability[key] = {"ts": now_s, "hits": hits}
                                continue
                        else:
                            self._slot_stability[key] = {"ts": now_s, "hits": 1}
                            continue
                else:
                    feats = extract_visual_features(crop, trim_border=True, neural_embedder=self.neural_embedder)
                    if feats is None:
                        continue
                    req_hits = portrait_req_hits if is_portrait_slot else 2
                    if not self._check_slot_temporal_stability(gid, slot, feats, required_hits=req_hits):
                        continue

            pending_id_items.append({"slot": slot, "crop_bgr": crop, "ocr_hint": ocr_hint})

        return self._enqueue_auto_identify_batch(
            profile,
            raw_bgr,
            pending_id_items,
            bypass_throttle=True,
        )

    def pop_next_job(self) -> dict[str, Any] | None:
        with self._lock:
            # Prune stale inflight jobs older than 90s
            now = time.time()
            stale = [jid for jid, item in self._inflight_jobs.items() if (now - float(item.get("_popped_at", now))) > 90.0]
            for jid in stale:
                self._inflight_jobs.pop(jid, None)
            if not self._pending_jobs:
                return None
            job = self._pending_jobs.popleft()
            job["_popped_at"] = now
            self._inflight_jobs[job["job_id"]] = job
            # Strip internal numpy objects before returning JSON over HTTP
            return {k: v for k, v in job.items() if not k.startswith("_")}

    def _process_identify_result(
        self,
        gid: str,
        prof: dict[str, Any],
        slot: str,
        crop_bgr: Any,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        raw_list = result.get("entities")
        items_to_process: list[dict[str, Any]] = (
            [it for it in raw_list[:4] if isinstance(it, dict)]
            if isinstance(raw_list, list) and len(raw_list) > 0
            else [result]
        )
        enroll_th = float(prof.get("auto_enroll_threshold", 0.85))
        enrolled_entities: list[dict[str, Any]] = []
        pending_candidates: list[dict[str, Any]] = []
        seen_item_names: set[str] = set()
        best_conf = 0.0
        last_ignored_action = "ignored"
        cached_tag = " · 快取命中" if result.get("cached") else ""

        for item in items_to_process:
            name = redact_sensitive_text(str(item.get("name") or "")).strip()[:60]
            try:
                conf = float(item.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.0
            best_conf = max(best_conf, conf)
            category = str(item.get("category") or ("boss" if slot in BOSS_SLOT_NAMES else "character")).strip().lower()
            if category not in ENTITY_CATEGORIES:
                category = "boss" if slot in BOSS_SLOT_NAMES else "character"
            aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
            lore = redact_sensitive_text(str(item.get("lore") or "")).strip()[:240]
            tags = item.get("tags") if isinstance(item.get("tags"), list) else []
            reason = redact_sensitive_text(str(item.get("reason") or result.get("reason") or "")).strip()[:140]

            if not name or conf < 0.40:
                continue
            nkey = name.lower()
            if nkey in seen_item_names:
                continue
            seen_item_names.add(nkey)

            # Slot-category guard: prevent BOSS slots from mis-enrolling playable party characters or vice versa
            if slot in BOSS_SLOT_NAMES and category == "character":
                last_ignored_action = "ignored_category_mismatch"
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 略過誤判為玩家角色「{name}」的結果{cached_tag}",
                    }
                )
                continue
            if slot in PORTRAIT_SLOT_NAMES and category in ("location", "ui"):
                last_ignored_action = "ignored_category_mismatch"
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 略過非角色介面／場景結果（{name}）{cached_tag}",
                    }
                )
                continue

            if conf >= enroll_th:
                saved_ent = self.upsert_entity(
                    game_id=gid,
                    name=name,
                    category=category,
                    aliases=aliases,
                    lore=lore,
                    tags=tags,
                    crop_bgr=crop_bgr,
                    auto_learned=True,
                )
                enrolled_entities.append(saved_ent)
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "auto_enrolled",
                        "slot": slot,
                        "name": saved_ent["name"],
                        "confidence": round(conf, 3),
                        "detail": f"✅ 自動入庫「{saved_ent['name']}」（信心 {int(round(conf * 100))}%{cached_tag}）｜ {lore[:48]}",
                    }
                )
            else:
                # 0.40 <= conf < enroll_th -> save to pending candidates for 1-click user review in /debug
                cand_id = f"cand_{uuid.uuid4().hex[:8]}"
                img_fname = ""
                if crop_bgr is not None and crop_bgr.size > 0:
                    pdir = self._pending_images_dir(gid)
                    pdir.mkdir(parents=True, exist_ok=True)
                    ok_enc, buf = cv2.imencode(".jpg", crop_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                    if ok_enc:
                        img_fname = f"{cand_id}.jpg"
                        (pdir / img_fname).write_bytes(buf.tobytes())
                cand = {
                    "id": cand_id,
                    "game_id": gid,
                    "slot": slot,
                    "name": name,
                    "category": category,
                    "aliases": aliases[:8],
                    "lore": lore,
                    "tags": tags[:6],
                    "confidence": round(conf, 3),
                    "reason": reason,
                    "image": img_fname,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                with self._lock:
                    cands = self.load_pending_candidates(gid)
                    cands.append(cand)
                    self._save_pending_candidates(gid, cands)
                pending_candidates.append(cand)
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "pending_review",
                        "slot": slot,
                        "name": name,
                        "confidence": round(conf, 3),
                        "detail": f"🟡 待確認候選「{name}」（信心 {int(round(conf * 100))}% < {int(round(enroll_th * 100))}%{cached_tag}）",
                    }
                )

        if enrolled_entities:
            return {
                "ok": True,
                "action": "auto_enrolled",
                "entity": enrolled_entities[0],
                "entities": enrolled_entities,
                "pending_candidates": pending_candidates,
                "confidence": best_conf,
            }
        if pending_candidates:
            return {
                "ok": True,
                "action": "pending_review",
                "candidate": pending_candidates[0],
                "candidates": pending_candidates,
                "confidence": best_conf,
            }
        if last_ignored_action == "ignored":
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_identify",
                    "status": "ignored",
                    "slot": slot,
                    "detail": f"[{slot}] 非有效角色／信心過低（{int(round(best_conf * 100))}%{cached_tag}），已略過",
                }
            )
        return {"ok": True, "action": last_ignored_action, "confidence": best_conf}

    def complete_job(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            job = self._inflight_jobs.pop(str(job_id or "").strip(), None)
        if not job:
            return {"ok": False, "error": "找不到對應的自動化任務（可能已逾時或完成）"}

        jtype = job.get("type")
        gid = str(job.get("game_id") or "")
        prof = self.get_profile(gid)
        if not prof:
            return {"ok": False, "error": f"找不到遊戲設定檔 {gid}"}

        has_partial_batch_results = (
            jtype == "auto_identify_batch"
            and isinstance(result, dict)
            and isinstance(result.get("results"), list)
            and len(result["results"]) > 0
        )
        if not isinstance(result, dict) or (not result.get("ok") and not has_partial_batch_results):
            err_msg = str((result or {}).get("error") or "雲端識別失敗")[:160]
            self._record_auto_event({"game_id": gid, "type": jtype, "status": "error", "detail": err_msg})
            return {"ok": False, "error": err_msg}

        if jtype == "auto_calibrate":
            raw_rois = result.get("rois") if isinstance(result.get("rois"), dict) else {}
            merged_rois = dict(prof.get("rois") or {})
            added = 0
            for k, v in raw_rois.items():
                slot = str(k or "").strip().upper()
                box = _sanitize_box(v)
                if slot in GAME_ROI_SLOTS and box is not None:
                    merged_rois[slot] = box
                    added += 1
            # Remove duplicate ACTIVE_CHAR if it overlaps one of SQUAD_1..4 so switching characters stays dynamic
            if "ACTIVE_CHAR" in merged_rois:
                ac_box = merged_rois["ACTIVE_CHAR"]
                if any(
                    s in merged_rois and _box_iou(ac_box, merged_rois[s]) >= 0.65
                    for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4")
                ):
                    merged_rois.pop("ACTIVE_CHAR", None)
            if added > 0:
                saved = self.save_profile({**prof, "rois": merged_rois})
                notes = str(result.get("notes") or "")
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_calibrate",
                        "status": "done",
                        "detail": f"自動框選完成（{added} 個 ROI：{', '.join(sorted(merged_rois.keys()))}）{(' · ' + notes) if notes else ''}",
                    }
                )
                return {"ok": True, "action": "calibrated", "added_rois": added, "profile": saved}
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_calibrate",
                    "status": "empty",
                    "detail": "此畫面未偵測到明確 HUD 角色欄，稍後進入遊戲主畫面會再嘗試",
                }
            )
            return {"ok": True, "action": "no_rois_found", "added_rois": 0}

        if jtype == "auto_identify":
            return self._process_identify_result(
                gid,
                prof,
                str(job.get("slot") or ""),
                job.get("_crop_bgr"),
                result,
            )

        if jtype == "auto_identify_batch":
            slots_meta = list(job.get("_slots_meta") or [])
            raw_results = result.get("results") if isinstance(result.get("results"), list) else []
            by_slot: dict[str, dict[str, Any]] = {}
            for entry in raw_results:
                if isinstance(entry, dict):
                    skey = str(entry.get("slot") or "").strip().upper()
                    if skey and skey not in by_slot:
                        by_slot[skey] = entry

            outcomes: list[dict[str, Any]] = []
            enrolled_total = 0
            pending_total = 0
            errors_total = 0
            for meta in slots_meta:
                slot = str(meta.get("slot") or "")
                slot_res = by_slot.get(slot.strip().upper())
                if not slot_res or not slot_res.get("ok"):
                    errors_total += 1
                    err_msg = str((slot_res or {}).get("error") or result.get("error") or "批次未回傳此欄位結果")[:140]
                    self._record_auto_event(
                        {
                            "game_id": gid,
                            "type": "auto_identify",
                            "status": "error",
                            "slot": slot,
                            "detail": f"[{slot}] {err_msg}",
                        }
                    )
                    outcomes.append({"slot": slot, "ok": False, "error": err_msg})
                    continue
                out = self._process_identify_result(gid, prof, slot, meta.get("crop_bgr"), slot_res)
                if out.get("action") == "auto_enrolled":
                    enrolled_total += len(out.get("entities") or [])
                elif out.get("action") == "pending_review":
                    pending_total += len(out.get("candidates") or [])
                outcomes.append({"slot": slot, **out})

            return {
                "ok": enrolled_total > 0 or pending_total > 0 or errors_total < len(slots_meta),
                "action": "batch_completed",
                "cache_hits": int(result.get("cache_hits") or 0),
                "misses_processed": int(result.get("misses_processed") or 0),
                "enrolled_count": enrolled_total,
                "pending_count": pending_total,
                "error_count": errors_total,
                "results": outcomes,
            }

        return {"ok": False, "error": f"未知任務類型：{jtype}"}

    def approve_candidate(
        self,
        game_id: str,
        cand_id: str,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        gid = _slugify_game_id(game_id)
        cands = self.load_pending_candidates(gid)
        target = None
        kept: list[dict[str, Any]] = []
        for c in cands:
            if c.get("id") == cand_id:
                target = c
            else:
                kept.append(c)
        if not target:
            return {"ok": False, "error": "找不到該待確認候選"}

        ov = overrides if isinstance(overrides, dict) else {}
        crop_bgr = None
        img_name = str(target.get("image") or "")
        if img_name:
            img_path = self._pending_images_dir(gid) / Path(img_name).name
            if img_path.exists():
                crop_bgr = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                try:
                    img_path.unlink()
                except OSError:
                    pass

        saved_ent = self.upsert_entity(
            game_id=gid,
            name=str(ov.get("name") or target.get("name") or ""),
            category=str(ov.get("category") or target.get("category") or "character"),
            aliases=ov.get("aliases") if "aliases" in ov else target.get("aliases"),
            lore=str(ov.get("lore") if "lore" in ov else target.get("lore") or ""),
            tags=ov.get("tags") if "tags" in ov else target.get("tags"),
            crop_bgr=crop_bgr,
        )
        with self._lock:
            self._save_pending_candidates(gid, kept)
        self._record_auto_event(
            {
                "game_id": gid,
                "type": "review",
                "status": "approved",
                "name": saved_ent["name"],
                "detail": f"✅ 已人工確認入庫「{saved_ent['name']}」",
            }
        )
        return {"ok": True, "entity": saved_ent}

    def dismiss_candidate(self, game_id: str, cand_id: str) -> bool:
        gid = _slugify_game_id(game_id)
        cands = self.load_pending_candidates(gid)
        target = None
        kept: list[dict[str, Any]] = []
        for c in cands:
            if c.get("id") == cand_id:
                target = c
            else:
                kept.append(c)
        if not target:
            return False
        img_name = str(target.get("image") or "")
        if img_name:
            img_path = self._pending_images_dir(gid) / Path(img_name).name
            if img_path.exists():
                raw = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if raw is not None:
                    feats = extract_visual_features(raw, trim_border=True, neural_embedder=self.neural_embedder)
                    if feats is not None:
                        with self._lock:
                            self._remember_unknown(gid, feats)
                try:
                    img_path.unlink()
                except OSError:
                    pass
        with self._lock:
            self._save_pending_candidates(gid, kept)
        return True

    def get_automation_status(self, game_id: str = "") -> dict[str, Any]:
        gid = _slugify_game_id(game_id) if game_id else ""
        cands = self.load_pending_candidates(gid) if gid else []
        with self._lock:
            events = [e for e in self._auto_events if not gid or e.get("game_id") == gid]
            queued_cnt = len(self._pending_jobs)
            inflight_cnt = len(self._inflight_jobs)
            daily_used = self._get_daily_count(gid) if gid else sum(self._get_daily_count(p["id"]) for p in self.load_profiles())
        return {
            "ok": True,
            "game_id": gid,
            "backend": self.neural_embedder.backend_name,
            "pending_candidates": cands,
            "pending_jobs": queued_cnt,
            "inflight_jobs": inflight_cnt,
            "daily_cloud_used": daily_used,
            "recent_events": events[:15],
        }

    def _get_cached_ref_features(self, img_path: Path) -> dict[str, np.ndarray] | None:
        key = str(img_path)
        try:
            mtime = img_path.stat().st_mtime
        except OSError:
            return None
        with self._lock:
            cached = self._feat_cache.get(key)
            if cached is not None and cached[0] == mtime:
                return cached[1]
        raw = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if raw is None:
            return None
        feats = extract_visual_features(raw, trim_border=True, neural_embedder=self.neural_embedder)
        if feats is None:
            return None
        with self._lock:
            self._feat_cache[key] = (mtime, feats)
        return feats

    def match_crop(
        self,
        game_id: str,
        crop_bgr: np.ndarray,
        *,
        threshold: float = 0.68,
        categories: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        entities = self.load_entities(game_id)
        if not entities:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        query_feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
        if query_feats is None:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        imgs_dir = self._images_dir(game_id)
        scored: list[tuple[float, dict[str, Any]]] = []
        for ent in entities:
            if categories and ent.get("category") not in categories:
                continue
            best_for_ent = 0.0
            for fname in ent.get("images") or []:
                ref_feats = self._get_cached_ref_features(imgs_dir / Path(fname).name)
                if ref_feats is None:
                    continue
                sim = compare_visual_features(query_feats, ref_feats)
                if sim > best_for_ent:
                    best_for_ent = sim
            if best_for_ent > 0.0:
                scored.append((best_for_ent, ent))

        if not scored:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best_ent = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else 0.0
        # Require meeting threshold; if multiple entities exist and score is borderline, require tiny margin
        is_hit = best_score >= threshold and (best_score >= threshold + 0.06 or (best_score - second_score) >= 0.02 or len(scored) == 1)
        return {
            "matched": is_hit,
            "score": round(best_score, 4),
            "second_score": round(second_score, 4),
            "entity": best_ent if is_hit else None,
            "best_candidate": best_ent["name"],
        }

    def resolve_entity_by_text(self, game_id: str, text: str) -> dict[str, Any] | None:
        clean = str(text or "").strip().lower()
        if len(clean) < 2:
            return None
        entities = self.load_entities(game_id)
        # Prefer exact name/alias matches before substring matches
        for ent in entities:
            names = [ent["name"]] + list(ent.get("aliases") or [])
            for nm in names:
                nlow = str(nm or "").strip().lower()
                if len(nlow) >= 2 and nlow == clean:
                    return ent
        for ent in entities:
            names = [ent["name"]] + list(ent.get("aliases") or [])
            for nm in names:
                nlow = str(nm or "").strip().lower()
                if len(nlow) >= 2 and (nlow in clean or clean in nlow):
                    return ent
        return None

    def analyze_frame(
        self,
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        window_title: str = "",
        exe_path: str = "",
        game_id_override: str = "",
        ocr_worker: Any = None,
        allow_auto_learn: bool = True,
    ) -> dict[str, Any] | None:
        """Run <5ms local Visual Atlas + optional WinRT OCR recognition on calibrated game ROIs."""
        t0 = time.perf_counter()
        profile = self.get_profile(game_id_override) if game_id_override else self.match_profile(process_name, window_title, exe_path)
        if profile is None or not profile.get("enabled", True):
            return None

        gid = profile["id"]
        rois = profile.get("rois") or {}
        roi_modes = profile.get("roi_modes") or GAME_ROI_DEFAULT_MODES
        threshold = float(profile.get("match_threshold", 0.68))

        if not rois:
            auto_cal_job = (
                self.enqueue_auto_calibrate(profile, raw_bgr, process_name=process_name)
                if allow_auto_learn
                else None
            )
            return {
                "ok": True,
                "game_id": gid,
                "display_name": profile["display_name"],
                "calibrated": False,
                "auto_calibrate_queued": bool(auto_cal_job),
                "roi_matches": [],
                "active_character": None,
                "squad_members": [],
                "other_entities": [],
                "ocr_texts": {},
                "prompt_block": "",
                "evidence_lines": [],
                "keywords": [gid],
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        # Batch WinRT OCR for any slot whose mode uses OCR
        ocr_rois: dict[str, list[int]] = {}
        for slot, box in rois.items():
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            if "ocr" in mode:
                ocr_rois[slot] = box

        ocr_texts: dict[str, str] = {}
        ocr_ms = 0.0
        if ocr_rois and ocr_worker is not None:
            try:
                ocr_texts, ocr_ms = ocr_worker.read_rois(raw_bgr, ocr_rois)
            except Exception as exc:
                logger.warning("GameAtlas OCR failed for %s: %s", gid, exc)

        roi_matches: list[dict[str, Any]] = []
        active_char: dict[str, Any] | None = None
        squad_members: list[dict[str, Any]] = []
        seen_squad_ids: set[str] = set()
        other_entities: list[dict[str, Any]] = []
        seen_other_ids: set[str] = set()
        pending_id_items: list[dict[str, Any]] = []
        squad_boxes = [rois[s] for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") if s in rois]
        squad_ring_scores: list[tuple[float, str, dict[str, Any] | None]] = []

        for slot in _ordered_atlas_slots(rois):
            box = rois[slot]
            # Skip redundant ACTIVE_CHAR if it was locked onto one of SQUAD_1..4
            if slot == "ACTIVE_CHAR" and any(_box_iou(box, sb) >= 0.65 for sb in squad_boxes):
                continue
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            crop = crop_normalized_box(raw_bgr, box)
            ocr_txt = redact_sensitive_text(str(ocr_texts.get(slot) or "")).strip()[:200]
            is_boss_slot = slot in BOSS_SLOT_NAMES

            matched_ent: dict[str, Any] | None = None
            extra_boss_ents: list[dict[str, Any]] = []
            match_score = 0.0
            second_score = 0.0
            best_cand = ""
            match_source = ""

            if is_boss_slot:
                parsed_boss_names = parse_boss_names_from_ocr(ocr_txt)
                resolved_bosses: list[dict[str, Any]] = []
                unknown_boss_names: list[str] = []
                seen_local_ids: set[str] = set()
                for b_nm in parsed_boss_names:
                    ent_b = self.resolve_entity_by_text(gid, b_nm)
                    if ent_b is not None:
                        if ent_b["id"] not in seen_local_ids:
                            seen_local_ids.add(ent_b["id"])
                            resolved_bosses.append(ent_b)
                    else:
                        unknown_boss_names.append(b_nm)
                if not resolved_bosses and ocr_txt:
                    ent_fb = self.resolve_entity_by_text(gid, ocr_txt)
                    if ent_fb is not None:
                        resolved_bosses.append(ent_fb)

                if resolved_bosses:
                    matched_ent = resolved_bosses[0]
                    extra_boss_ents = resolved_bosses[1:]
                    match_score = 0.99
                    match_source = "ocr_atlas"
                elif crop is not None and "atlas" in mode and has_boss_hp_bar_visual(crop):
                    # Strict visual fallback only when OCR couldn't read stylized Boss text
                    m = self.match_crop(
                        gid,
                        crop,
                        threshold=max(threshold + 0.16, 0.85),
                        categories=("boss", "enemy"),
                    )
                    match_score = float(m.get("score") or 0.0)
                    second_score = float(m.get("second_score") or 0.0)
                    best_cand = str(m.get("best_candidate") or "")
                    if m.get("matched") and m.get("entity"):
                        matched_ent = m["entity"]
                        match_source = "visual_atlas"

                if (
                    allow_auto_learn
                    and len(pending_id_items) < 4
                    and crop is not None
                    and "atlas" in mode
                    and has_boss_hp_bar_visual(crop)
                    and (bool(unknown_boss_names) or (not parsed_boss_names and matched_ent is None))
                ):
                    pending_id_items.append(
                        {
                            "slot": slot,
                            "crop_bgr": crop,
                            "ocr_hint": " / ".join(parsed_boss_names) if parsed_boss_names else ocr_txt,
                        }
                    )
            else:
                if crop is not None and "atlas" in mode:
                    cats = ("character",) if slot in PORTRAIT_SLOT_NAMES else None
                    m = self.match_crop(gid, crop, threshold=threshold, categories=cats)
                    match_score = float(m.get("score") or 0.0)
                    second_score = float(m.get("second_score") or 0.0)
                    best_cand = str(m.get("best_candidate") or "")
                    if m.get("matched") and m.get("entity"):
                        matched_ent = m["entity"]
                        match_source = "visual_atlas"

                if matched_ent is None and ocr_txt:
                    resolved = self.resolve_entity_by_text(gid, ocr_txt)
                    if resolved is not None:
                        matched_ent = resolved
                        match_score = max(match_score, 0.99)
                        match_source = "ocr_atlas"

                if (
                    matched_ent is None
                    and allow_auto_learn
                    and len(pending_id_items) < 4
                    and crop is not None
                    and "atlas" in mode
                ):
                    pending_id_items.append(
                        {
                            "slot": slot,
                            "crop_bgr": crop,
                            "ocr_hint": ocr_txt,
                        }
                    )

            item: dict[str, Any] = {
                "slot": slot,
                "mode": mode,
                "matched": matched_ent is not None,
                "source": match_source,
                "score": round(match_score, 3),
                "second_score": round(second_score, 3),
                "best_candidate": best_cand,
                "ocr_text": ocr_txt,
                "entity_id": matched_ent["id"] if matched_ent else "",
                "name": matched_ent["name"] if matched_ent else "",
                "category": matched_ent["category"] if matched_ent else "",
                "lore": matched_ent.get("lore", "") if matched_ent else "",
            }
            roi_matches.append(item)

            if slot.startswith("SQUAD_"):
                ring_score = score_active_squad_pink_ring(crop) if crop is not None else 0.0
                if matched_ent is not None:
                    if matched_ent["id"] not in seen_squad_ids:
                        seen_squad_ids.add(matched_ent["id"])
                        squad_members.append(item)
                        squad_ring_scores.append((ring_score, slot, item))
                else:
                    # Include unmatched SQUAD_* slots so an unmatched active slot blocks teammate misattribution
                    squad_ring_scores.append((ring_score, slot, None))
            elif matched_ent is not None:
                if slot == "ACTIVE_CHAR":
                    active_char = item
                else:
                    if matched_ent["id"] not in seen_other_ids:
                        seen_other_ids.add(matched_ent["id"])
                        other_entities.append(item)
                    for extra_ent in extra_boss_ents:
                        if extra_ent["id"] not in seen_other_ids:
                            seen_other_ids.add(extra_ent["id"])
                            extra_item: dict[str, Any] = {
                                "slot": slot,
                                "mode": mode,
                                "matched": True,
                                "source": "ocr_atlas",
                                "score": 0.99,
                                "second_score": 0.0,
                                "best_candidate": extra_ent["name"],
                                "ocr_text": ocr_txt,
                                "entity_id": extra_ent["id"],
                                "name": extra_ent["name"],
                                "category": extra_ent["category"],
                                "lore": extra_ent.get("lore", ""),
                            }
                            roi_matches.append(extra_item)
                            other_entities.append(extra_item)

        if pending_id_items:
            self._enqueue_auto_identify_batch(
                profile,
                raw_bgr,
                pending_id_items,
                bypass_throttle=True,
            )

        # If no separate ACTIVE_CHAR box exists, infer active character from the deep pink/magenta bottom gradient ring on SQUAD_* portraits
        if active_char is None and squad_ring_scores:
            squad_ring_scores.sort(key=lambda entry: entry[0], reverse=True)
            top_ring, _top_slot, top_item = squad_ring_scores[0]
            sec_ring = squad_ring_scores[1][0] if len(squad_ring_scores) > 1 else 0.0
            if (
                top_item is not None
                and top_ring >= 0.14
                and (
                    len(squad_ring_scores) == 1
                    or (top_ring - sec_ring) >= 0.05
                    or (sec_ring > 0.0 and top_ring >= sec_ring * 1.45)
                )
            ):
                active_char = top_item

        prompt_block = format_atlas_prompt_block(
            display_name=profile["display_name"],
            active_char=active_char,
            squad_members=squad_members,
            other_entities=other_entities,
            ocr_texts=ocr_texts,
        )
        evidence_lines, keywords = build_atlas_evidence_and_keywords(
            game_id=gid,
            active_char=active_char,
            squad_members=squad_members,
            other_entities=other_entities,
            ocr_texts=ocr_texts,
        )

        return {
            "ok": True,
            "game_id": gid,
            "display_name": profile["display_name"],
            "calibrated": True,
            "roi_matches": roi_matches,
            "active_character": active_char,
            "squad_members": squad_members,
            "other_entities": other_entities,
            "ocr_texts": ocr_texts,
            "ocr_ms": round(ocr_ms, 1),
            "prompt_block": prompt_block,
            "evidence_lines": evidence_lines,
            "keywords": keywords,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }


def format_atlas_prompt_block(
    *,
    display_name: str,
    active_char: dict[str, Any] | None,
    squad_members: list[dict[str, Any]],
    other_entities: list[dict[str, Any]],
    ocr_texts: dict[str, str],
) -> str:
    lines: list[str] = []
    if active_char:
        lore_part = f" ｜ {active_char['lore']}" if active_char.get("lore") else ""
        lines.append(
            f"  - [ACTIVE_CHAR] 目前操作角色（背景參考）：{active_char['name']} ({int(round(active_char['score'] * 100))}%){lore_part}"
        )
    if squad_members:
        names = [
            f"{m['name']}({int(round(m['score'] * 100))}%)"
            for m in squad_members
            if not active_char or m["entity_id"] != active_char["entity_id"]
        ]
        if names:
            lines.append(f"  - [SQUAD] 隊伍成員：{', '.join(names)}")
        if not active_char:
            # Surface concise lore for all recognized squad members (up to 4) so VLM/Teacher can match the 3D character on screen
            lore_bits = [f"{m['name']}：{str(m['lore'])[:36]}" for m in squad_members[:4] if m.get("lore")]
            if lore_bits:
                lines.append("  - [SQUAD_LORE] " + " ｜ ".join(lore_bits))
    boss_ents = [
        e for e in other_entities
        if e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES
    ]
    if len(boss_ents) >= 2:
        boss_names_joined = " ＋ ".join(b["name"] for b in boss_ents[:4])
        lines.append(f"  - [MULTI_BOSS] 目前為多 Boss 同時戰鬥（共 {len(boss_ents)} 隻）：{boss_names_joined}")
    for ent in other_entities:
        cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "物件")
        lore_part = f" ｜ {ent['lore']}" if ent.get("lore") else ""
        lines.append(f"  - [{ent['slot']}] 已辨識{cat_zh}：{ent['name']} ({int(round(ent['score'] * 100))}%){lore_part}")
    for slot in ("ZONE", "BOSS", "BOSS_2", "BOSS_3", "BOSS_4", "DIALOG"):
        txt = str(ocr_texts.get(slot) or "").strip()
        if txt:
            lines.append(f"  - [{slot}] HUD文字 OCR：{txt}")

    if not lines:
        return ""

    header = (
        f"GAME VISUAL ATLAS BACKGROUND REFERENCE FOR '{display_name}' "
        "(VERIFIED GROUND TRUTH — use exact official names when describing the controlled character/boss; "
        "NEVER use generic appearance labels like '紅髮貓耳少女'):"
    )
    return header + "\n" + "\n".join(lines)


def build_atlas_evidence_and_keywords(
    *,
    game_id: str,
    active_char: dict[str, Any] | None,
    squad_members: list[dict[str, Any]],
    other_entities: list[dict[str, Any]],
    ocr_texts: dict[str, str],
) -> tuple[list[str], list[str]]:
    evidence: list[str] = []
    keywords: list[str] = [game_id]

    if active_char:
        name = active_char["name"]
        lore = str(active_char.get("lore") or "").strip()
        lore_short = f"（{lore[:42]}）" if lore else ""
        evidence.append(f"操作角色：{name}{lore_short}")
        keywords.append(name.lower()[:32])

    if squad_members:
        other_squad = [m["name"] for m in squad_members if not active_char or m["entity_id"] != active_char["entity_id"]]
        if other_squad:
            label = "隊友" if active_char else "隊伍角色"
            evidence.append(f"{label}：{'、'.join(other_squad[:4])}")
            for nm in other_squad[:2]:
                kw = nm.lower()[:32]
                if kw not in keywords:
                    keywords.append(kw)

    boss_ents = [
        e for e in other_entities
        if e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES
    ]
    non_boss_ents = [e for e in other_entities if e not in boss_ents]

    if len(boss_ents) >= 2:
        boss_joined = " ＋ ".join(b["name"] for b in boss_ents[:4])
        evidence.append(f"同時面對 {len(boss_ents)} 隻 Boss：{boss_joined}")
        for b in boss_ents[:4]:
            kw = b["name"].lower()[:32]
            if kw not in keywords:
                keywords.append(kw)
    else:
        for ent in boss_ents[:1]:
            cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "Boss")
            lore = str(ent.get("lore") or "").strip()
            lore_short = f"（{lore[:32]}）" if lore else ""
            evidence.append(f"辨識{cat_zh}：{ent['name']}{lore_short}")
            kw = ent["name"].lower()[:32]
            if kw not in keywords:
                keywords.append(kw)

    for ent in non_boss_ents[:2]:
        cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "目標")
        lore = str(ent.get("lore") or "").strip()
        lore_short = f"（{lore[:32]}）" if lore else ""
        evidence.append(f"辨識{cat_zh}：{ent['name']}{lore_short}")
        kw = ent["name"].lower()[:32]
        if kw not in keywords:
            keywords.append(kw)

    zone_txt = str(ocr_texts.get("ZONE") or "").strip()
    if zone_txt:
        evidence.append(f"區域/任務：{zone_txt[:48]}")

    return evidence[:4], keywords[:6]


_GENERIC_CHAR_ALIAS_RE = re.compile(
    r"(?:紅髮貓耳少女|紅髮少女|貓耳少女|白髮少女|藍髮少女|金髮少女|黑髮少女|粉髮少女|未知角色|不明角色)"
)
_GENERIC_BOSS_ALIAS_RE = re.compile(r"(?:未知\s*boss|不明\s*boss|未知首領|不明首領)", re.IGNORECASE)


def build_atlas_state_delta(
    prev_atlas: dict[str, Any] | None,
    curr_atlas: dict[str, Any] | None,
) -> str:
    """Build a concise deterministic Traditional Chinese delta string between consecutive GameAtlas frames."""
    if not curr_atlas or not prev_atlas:
        return ""
    if str(prev_atlas.get("game_id") or "") != str(curr_atlas.get("game_id") or ""):
        return ""

    changes: list[str] = []

    prev_char = (prev_atlas.get("active_character") or {}).get("name", "") if isinstance(prev_atlas.get("active_character"), dict) else ""
    curr_char = (curr_atlas.get("active_character") or {}).get("name", "") if isinstance(curr_atlas.get("active_character"), dict) else ""
    if prev_char and curr_char and prev_char != curr_char:
        changes.append(f"切換角色：{prev_char} → {curr_char}")

    def _boss_names(atlas_obj: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for ent in atlas_obj.get("other_entities") or []:
            if not isinstance(ent, dict):
                continue
            if ent.get("category") == "boss" or str(ent.get("slot") or "") in BOSS_SLOT_NAMES:
                nm = str(ent.get("name") or "").strip()
                if nm and nm not in out:
                    out.append(nm)
        return out

    prev_bosses = _boss_names(prev_atlas)
    curr_bosses = _boss_names(curr_atlas)
    added_bosses = [b for b in curr_bosses if b not in prev_bosses]
    removed_bosses = [b for b in prev_bosses if b not in curr_bosses]
    if added_bosses:
        if len(curr_bosses) >= 2:
            changes.append(f"多 Boss 同場：{' ＋ '.join(curr_bosses[:4])}")
        else:
            changes.append(f"新登場 Boss：{'、'.join(added_bosses[:3])}")
    elif removed_bosses and not curr_bosses:
        changes.append(f"Boss 已離場：{'、'.join(removed_bosses[:3])}")

    prev_zone = str((prev_atlas.get("ocr_texts") or {}).get("ZONE") or "").strip()
    curr_zone = str((curr_atlas.get("ocr_texts") or {}).get("ZONE") or "").strip()
    if prev_zone and curr_zone and prev_zone != curr_zone:
        changes.append(f"場景變化：{prev_zone[:24]} → {curr_zone[:24]}")

    if not changes:
        return ""
    return "；".join(changes)[:180]


def merge_atlas_into_parsed(parsed: dict[str, Any], atlas_res: dict[str, Any] | None) -> dict[str, Any]:
    """Merge verified Visual Atlas facts into VLM output and protect summary from generic alias leakage."""
    if not atlas_res or not atlas_res.get("ok"):
        return parsed

    atlas_ev = [str(e).strip() for e in (atlas_res.get("evidence_lines") or []) if str(e).strip()]
    vlm_ev = [str(e).strip() for e in (parsed.get("visible_evidence") or []) if str(e).strip()]
    # Prioritize Boss / Zone / non-character atlas facts + concrete VLM scene facts first,
    # keeping active/squad character lines as background fallback so they don't crowd out scene actions.
    high_pri_atlas = [line for line in atlas_ev if not line.startswith(("操作角色：", "隊友：", "隊伍角色："))]
    bg_char_atlas = [line for line in atlas_ev if line.startswith(("操作角色：", "隊友：", "隊伍角色："))]

    merged_ev: list[str] = []
    for line in high_pri_atlas + vlm_ev + bg_char_atlas:
        if line not in merged_ev:
            merged_ev.append(line)
        if len(merged_ev) >= 4:
            break
    parsed["visible_evidence"] = merged_ev

    atlas_kw = [str(k).strip().lower() for k in (atlas_res.get("keywords") or []) if str(k).strip()]
    vlm_kw = [str(k).strip().lower() for k in (parsed.get("keywords") or []) if str(k).strip()]
    merged_kw: list[str] = []
    for kw in atlas_kw + vlm_kw:
        if kw not in merged_kw:
            merged_kw.append(kw)
        if len(merged_kw) >= 5:
            break
    parsed["keywords"] = merged_kw

    # Protect summary from generic appearance aliases and ensure high-confidence Boss names aren't dropped
    summary = str(parsed.get("summary") or "").strip()
    if summary:
        active_char = atlas_res.get("active_character")
        if isinstance(active_char, dict) and active_char.get("name") and float(active_char.get("score") or 0.0) >= 0.72:
            char_name = str(active_char["name"]).strip()
            if char_name and _GENERIC_CHAR_ALIAS_RE.search(summary) and char_name not in summary:
                summary = _GENERIC_CHAR_ALIAS_RE.sub(char_name, summary)

        boss_ents = [
            e
            for e in (atlas_res.get("other_entities") or [])
            if isinstance(e, dict)
            and (e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES)
            and str(e.get("name") or "").strip()
            and float(e.get("score") or 0.0) >= 0.72
        ]
        if boss_ents:
            boss_names = [str(b["name"]).strip() for b in boss_ents[:4]]
            joined_bosses = " ＋ ".join(boss_names)
            if _GENERIC_BOSS_ALIAS_RE.search(summary):
                summary = _GENERIC_BOSS_ALIAS_RE.sub(joined_bosses, summary)
            missing_bosses = [nm for nm in boss_names if nm not in summary]
            if missing_bosses and len(summary) + len(joined_bosses) + 4 <= 220:
                prefix = f"[{joined_bosses}] " if len(boss_names) >= 2 else f"[{missing_bosses[0]}] "
                summary = prefix + summary
        parsed["summary"] = summary

    return parsed


def summarize_atlas_for_log(atlas_res: dict[str, Any] | None) -> dict[str, Any] | None:
    if not atlas_res or not atlas_res.get("ok"):
        return None
    active = atlas_res.get("active_character")
    squad = [m.get("name") for m in (atlas_res.get("squad_members") or []) if m.get("name")]
    others = [m.get("name") for m in (atlas_res.get("other_entities") or []) if m.get("name")]
    if not active and not squad and not others and not atlas_res.get("ocr_texts"):
        return None
    return {
        "game_id": atlas_res.get("game_id", ""),
        "display_name": atlas_res.get("display_name", ""),
        "active_char": active.get("name", "") if isinstance(active, dict) else "",
        "active_score": active.get("score", 0.0) if isinstance(active, dict) else 0.0,
        "squad": squad,
        "others": others,
        "elapsed_ms": atlas_res.get("elapsed_ms", 0.0),
    }

