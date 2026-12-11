from __future__ import annotations

import base64
from collections import deque
import json
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text

logger = logging.getLogger("vision.game_atlas")

GAME_ROI_SLOTS: tuple[str, ...] = (
    "ACTIVE_CHAR",
    "SQUAD_1",
    "SQUAD_2",
    "SQUAD_3",
    "SQUAD_4",
    "BOSS",
    "ZONE",
    "DIALOG",
)

GAME_ROI_DEFAULT_MODES: dict[str, str] = {
    "ACTIVE_CHAR": "atlas",
    "SQUAD_1": "atlas",
    "SQUAD_2": "atlas",
    "SQUAD_3": "atlas",
    "SQUAD_4": "atlas",
    "BOSS": "atlas+ocr",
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
MIN_PORTRAIT_SHARPNESS = 1850.0
MIN_PORTRAIT_BRIGHTNESS = 65.0
MIN_PORTRAIT_SATURATION = 26.0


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
    priority = ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4", "BOSS", "ZONE", "DIALOG")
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


def is_informative_crop(bgr: np.ndarray) -> bool:
    """Reject solid black/white/blank loading frames or near-empty crops before cloud discovery."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    if w < 16 or h < 16:
        return False
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mean_val = float(gray.mean())
    std_val = float(gray.std())
    return 12.0 <= mean_val <= 246.0 and std_val >= 16.0


def compute_crop_quality(bgr: np.ndarray) -> dict[str, float]:
    """Compute resolution-normalized sharpness (Laplacian var), saturation, and brightness on a 96x96 patch."""
    if bgr is None or bgr.size == 0:
        return {"sharpness": 0.0, "sat": 0.0, "val": 0.0}
    interp = cv2.INTER_AREA if (bgr.shape[1] > 96 or bgr.shape[0] > 96) else cv2.INTER_CUBIC
    r96 = cv2.resize(bgr, (96, 96), interpolation=interp)
    gray = cv2.cvtColor(r96, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(r96, cv2.COLOR_BGR2HSV)
    return {
        "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "sat": float(hsv[:, :, 1].mean()),
        "val": float(hsv[:, :, 2].mean()),
    }


def is_clean_portrait_for_auto_learn(bgr: np.ndarray) -> bool:
    """Filter out character-switch motion blur, grayscale CD states, and dimmed menu overlays."""
    if not is_informative_crop(bgr):
        return False
    q = compute_crop_quality(bgr)
    return (
        q["sharpness"] >= MIN_PORTRAIT_SHARPNESS
        and q["val"] >= MIN_PORTRAIT_BRIGHTNESS
        and q["sat"] >= MIN_PORTRAIT_SATURATION
    )


def has_meaningful_boss_text(ocr_text: str) -> bool:
    """Require at least 2 CJK/alphanumeric characters in BOSS ROI OCR to avoid scanning empty sky/scenery."""
    cleaned = re.sub(r"[\s\-_|:：,，.。/\\()（）\[\]【】!！?？~～·•]+", "", str(ocr_text or ""))
    return len(cleaned) >= 2


def has_boss_hp_bar_visual(bgr: np.ndarray) -> bool:
    """Lightweight horizontal-bar heuristic: Boss HP bars exhibit strong horizontal edge/fill continuity."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    if w < 40 or h < 12:
        return False
    resized = cv2.resize(bgr, (160, 40), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gy = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    # A crisp horizontal HUD bar produces rows with strong continuous horizontal edges spanning >= 35% width
    strong_rows = np.mean(gy >= 35.0, axis=1)
    if float(np.max(strong_rows)) < 0.35:
        return False
    # Also check for a saturated or high-contrast bar band (red/purple/gold/white HP fill)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    bar_band = (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 80)
    max_row_sat = float(np.max(np.mean(bar_band, axis=1)))
    return max_row_sat >= 0.25


def _encode_bgr_jpeg_b64(bgr: np.ndarray, *, max_w: int, max_h: int, quality: int = 86) -> str:
    h, w = bgr.shape[:2]
    scale = min(1.0, max_w / max(1, w), max_h / max(1, h))
    resized = (
        cv2.resize(bgr, (max(16, int(round(w * scale))), max(16, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
        if scale < 0.999
        else bgr
    )
    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _build_portrait_masks() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Precompute upper-center elliptical foreground masks (96x96, 64x64, 224x224 & 16x16 patches).

    Shifted slightly upward (cy ~0.44) to lock tightly onto the character's face & hair while excluding
    outer 3D background corners, bottom HP arcs, and bottom-right element icons!
    """
    yy96, xx96 = np.mgrid[0:96, 0:96].astype(np.float32)
    ell96 = ((xx96 - 46.0) / 33.0) ** 2 + ((yy96 - 42.0) / 35.0) ** 2
    bin_mask96 = (ell96 <= 1.0).astype(np.uint8) * 255
    gauss96 = np.exp(-0.5 * (ell96 / 0.55)).astype(np.float32)
    gauss96[ell96 > 1.0] = 0.0
    cell_w36 = gauss96.reshape(6, 16, 6, 16).mean(axis=(1, 3)).ravel().astype(np.float32)
    gauss64 = cv2.resize(gauss96, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    gauss64[gauss64 < 0.05] = 0.0

    # Pre-mask alpha for DINOv2 224x224 input (blends outer 3D background into neutral ImageNet mean BEFORE ViT!)
    yy224, xx224 = np.mgrid[0:224, 0:224].astype(np.float32)
    ell224 = ((xx224 - 108.0) / 76.0) ** 2 + ((yy224 - 98.0) / 80.0) ** 2
    alpha224 = np.clip(1.0 - (ell224 - 0.75) / 0.30, 0.0, 1.0).astype(np.float32)[:, :, None]

    # Spatial patch pooling weights for DINOv2 16x16 patch token grid
    yy16, xx16 = np.mgrid[0:16, 0:16].astype(np.float32)
    ell16 = ((xx16 - 7.3) / 5.4) ** 2 + ((yy16 - 6.8) / 5.7) ** 2
    pw16 = np.exp(-0.5 * (ell16 / 0.60)).astype(np.float32)
    pw16[ell16 > 1.0] = 0.0
    pw16 /= float(pw16.sum()) + 1e-6

    return bin_mask96, gauss96, cell_w36, gauss64, alpha224, pw16


(
    _PORTRAIT_BIN_MASK_96,
    _PORTRAIT_GAUSS_96,
    _PORTRAIT_CELL_W_36,
    _PORTRAIT_GAUSS_64,
    _DINO_ALPHA_224,
    _DINO_PATCH_W_16,
) = _build_portrait_masks()

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_IMAGENET_BG_RGB = (_IMAGENET_MEAN * 255.0).astype(np.float32)


class DinoV2OnnxEmbedder:
    """Thread-safe local DINOv2-small neural vision embedder via OpenCV DNN (0 extra pip packages, 0 VRAM)."""

    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self._lock = threading.Lock()
        self._net: Any = None
        self.ready: bool = False
        self.backend_name: str = "cv_elliptical"
        self._try_load()

    def _try_load(self) -> None:
        if not self.model_path.exists() or self.model_path.stat().st_size < 1_000_000:
            return
        try:
            # OpenCV C++ ONNX reader cannot open non-ASCII Windows paths (e.g. OneDrive\文件);
            # cache an ASCII copy in %TEMP% once when needed.
            load_path = self.model_path
            try:
                str(load_path).encode("ascii")
            except UnicodeEncodeError:
                ascii_cache = Path(tempfile.gettempdir()) / f"gemini_pet_{self.model_path.name}"
                if not ascii_cache.exists() or ascii_cache.stat().st_size != self.model_path.stat().st_size:
                    shutil.copyfile(self.model_path, ascii_cache)
                load_path = ascii_cache
            net = cv2.dnn.readNetFromONNX(str(load_path))
            # Quick warmup pass to validate opset compatibility
            dummy = np.zeros((1, 3, 224, 224), dtype=np.float32)
            net.setInput(dummy)
            out = net.forward()
            if out is None or out.ndim != 3 or out.shape[1] < 257:
                raise RuntimeError(f"Unexpected DINOv2 output shape: {getattr(out, 'shape', None)}")
            self._net = net
            self.ready = True
            self.backend_name = "dinov2_small+cv_elliptical"
            logger.info("Loaded local DINOv2-small ONNX embedder (%s)", self.model_path.name)
        except Exception as exc:
            logger.warning("DINOv2-small ONNX unavailable (falling back to OpenCV elliptical): %s", exc)
            self._net = None
            self.ready = False
            self.backend_name = "cv_elliptical"

    def embed(self, bgr: np.ndarray, *, trim_border: bool = True) -> np.ndarray | None:
        if not self.ready or self._net is None or bgr is None or bgr.size == 0:
            return None
        h, w = bgr.shape[:2]
        if w < 8 or h < 8:
            return None
        patch = bgr
        if trim_border and w >= 24 and h >= 24:
            mx = max(1, int(round(w * 0.04)))
            my = max(1, int(round(h * 0.04)))
            inner = bgr[my : h - my, mx : w - mx]
            if inner.size > 0 and inner.shape[0] >= 8 and inner.shape[1] >= 8:
                patch = inner
        rgb = cv2.cvtColor(cv2.resize(patch, (224, 224), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB).astype(np.float32)
        # Blend outer 3D background smoothly into neutral ImageNet mean BEFORE ViT self-attention!
        masked_rgb = rgb * _DINO_ALPHA_224 + _IMAGENET_BG_RGB * (1.0 - _DINO_ALPHA_224)
        arr = (masked_rgb / 255.0 - _IMAGENET_MEAN) / _IMAGENET_STD
        blob = np.transpose(arr, (2, 0, 1))[None, ...].astype(np.float32)
        with self._lock:
            self._net.setInput(blob)
            out = self._net.forward()
        cls_tok = out[0, 0, :].astype(np.float32)
        cls_tok /= float(np.linalg.norm(cls_tok)) + 1e-6
        patches = out[0, 1:257, :].reshape(16, 16, -1).astype(np.float32)
        fg_tok = (patches * _DINO_PATCH_W_16[:, :, None]).sum(axis=(0, 1))
        fg_tok /= float(np.linalg.norm(fg_tok)) + 1e-6
        emb = np.concatenate([cls_tok * 0.5, fg_tok * 0.866]).astype(np.float32)
        emb /= float(np.linalg.norm(emb)) + 1e-6
        return emb


def extract_visual_features(
    bgr: np.ndarray,
    *,
    trim_border: bool = True,
    neural_embedder: DinoV2OnnxEmbedder | None = None,
) -> dict[str, np.ndarray] | None:
    """Fast (<0.6ms), zero-dependency OpenCV+NumPy visual descriptor with Elliptical Foreground Masking.

    All 4 complementary signals apply an elliptical Gaussian foreground mask centered on the character's
    face/hair core so transparent 3D game backgrounds at the top/sides/corners contribute ZERO drift:
    1. Foreground-weighted 6x6 Spatial CIELAB mean+std vector
    2. Elliptical-masked 18x8 2D HSV histogram
    3. Foreground-weighted 6x6x8 Spatial gradient-orientation histogram (HOG)
    4. Foreground-weighted 64x64 Normalized Cross-Correlation patch (Weighted NCC)
    """
    if bgr is None or bgr.size == 0:
        return None
    h, w = bgr.shape[:2]
    if w < 8 or h < 8:
        return None

    patch = bgr
    if trim_border and w >= 24 and h >= 24:
        mx = max(1, int(round(w * 0.04)))
        my = max(1, int(round(h * 0.04)))
        inner = bgr[my : h - my, mx : w - mx]
        if inner.size > 0 and inner.shape[0] >= 8 and inner.shape[1] >= 8:
            patch = inner

    interp = cv2.INTER_AREA if (patch.shape[1] > 96 or patch.shape[0] > 96) else cv2.INTER_CUBIC
    img96 = cv2.resize(patch, (96, 96), interpolation=interp)

    # 1. Foreground-weighted Spatial CIELAB 6x6 grid (zeroes out outer 3D background corners & top strip)
    lab = cv2.cvtColor(img96, cv2.COLOR_BGR2LAB).astype(np.float32)
    w_sum96 = float(_PORTRAIT_GAUSS_96.sum()) + 1e-6
    fg_l_mean = float((lab[:, :, 0] * _PORTRAIT_GAUSS_96).sum() / w_sum96)
    lab[:, :, 0] = (lab[:, :, 0] - fg_l_mean) * 0.65
    lab[:, :, 1] = lab[:, :, 1] - 128.0
    lab[:, :, 2] = lab[:, :, 2] - 128.0
    cells = lab.reshape(6, 16, 6, 16, 3).transpose(0, 2, 1, 3, 4).reshape(36, 256, 3)
    w_cells = _PORTRAIT_GAUSS_96.reshape(6, 16, 6, 16).transpose(0, 2, 1, 3).reshape(36, 256, 1)
    w_cell_sums = np.maximum(w_cells.sum(axis=1), 1e-5)  # (36, 1)
    c_mean = (cells * w_cells).sum(axis=1) / w_cell_sums  # (36, 3)
    c_var = (((cells - c_mean[:, None, :]) ** 2) * w_cells).sum(axis=1) / w_cell_sums
    c_std = np.sqrt(np.maximum(c_var, 0.0))
    c_std[:, 0] *= 0.65
    # Scale each cell by its foreground mask weight so corner/outer background cells have zero impact
    cw_col = _PORTRAIT_CELL_W_36[:, None]
    c_mean *= cw_col
    c_std *= cw_col
    lab_vec = np.concatenate([c_mean.ravel(), c_std.ravel()]).astype(np.float32)
    lab_norm = float(np.linalg.norm(lab_vec))
    if lab_norm > 1e-6:
        lab_vec /= lab_norm

    # 2. Elliptical-masked 2D HSV histogram (only pixels inside foreground ellipse count!)
    hsv = cv2.cvtColor(img96, cv2.COLOR_BGR2HSV)
    fg_sat_mask = _PORTRAIT_BIN_MASK_96 > 0
    mean_sat = float(hsv[:, :, 1][fg_sat_mask].mean()) if np.any(fg_sat_mask) else float(hsv[:, :, 1].mean())
    bright_ok = (hsv[:, :, 2] >= 25).astype(np.uint8) * 255
    hsv_mask = cv2.bitwise_and(_PORTRAIT_BIN_MASK_96, bright_ok)
    if int(np.count_nonzero(hsv_mask)) < 64:
        hsv_mask = _PORTRAIT_BIN_MASK_96
    hsv_hist = cv2.calcHist([hsv], [0, 1], hsv_mask, [18, 8], [0, 180, 0, 256]).astype(np.float32)
    hsv_hist = cv2.GaussianBlur(hsv_hist, (3, 3), 0.6)
    cv2.normalize(hsv_hist, hsv_hist, alpha=1.0, norm_type=cv2.NORM_L1)

    # 3. Foreground-weighted 6x6x8 spatial gradient orientation histogram (3D background edges zeroed out!)
    gray96 = cv2.cvtColor(img96, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray96, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray96, cv2.CV_32F, 0, 1, ksize=3)
    mag, ang = cv2.cartToPolar(gx, gy, angleInDegrees=True)
    mag_w = mag * _PORTRAIT_GAUSS_96
    bins = (np.floor((ang % 180.0) / 22.5).astype(np.int32)) % 8
    hog_cells = np.zeros((6, 6, 8), dtype=np.float32)
    for r in range(6):
        r0, r1 = r * 16, (r + 1) * 16
        for c in range(6):
            c0, c1 = c * 16, (c + 1) * 16
            b_cell = bins[r0:r1, c0:c1].ravel()
            m_cell = mag_w[r0:r1, c0:c1].ravel()
            hog_cells[r, c] = np.bincount(b_cell, weights=m_cell, minlength=8)
    hog_vec = hog_cells.ravel()
    hog_norm = float(np.linalg.norm(hog_vec))
    if hog_norm > 1e-6:
        hog_vec /= hog_norm

    # 4. Foreground-weighted zero-mean unit-norm 64x64 grayscale patch (Weighted NCC)
    gray64 = cv2.resize(gray96, (64, 64), interpolation=cv2.INTER_AREA).ravel()
    w64 = _PORTRAIT_GAUSS_64.ravel()
    w64_sum = float(w64.sum()) + 1e-6
    g_mean = float((gray64 * w64).sum() / w64_sum)
    gray64_w = (gray64 - g_mean) * np.sqrt(w64)
    g_norm = float(np.linalg.norm(gray64_w))
    if g_norm > 1e-6:
        gray64_w /= g_norm

    result: dict[str, np.ndarray] = {
        "lab": lab_vec,
        "hsv": hsv_hist,
        "hog": hog_vec,
        "gray": gray64_w,
        "sat": np.array([mean_sat], dtype=np.float32),
    }
    if neural_embedder is not None and neural_embedder.ready:
        dino_emb = neural_embedder.embed(bgr, trim_border=trim_border)
        if dino_emb is not None:
            result["dino"] = dino_emb
    return result


def compare_visual_features(f1: dict[str, np.ndarray], f2: dict[str, np.ndarray]) -> float:
    """Compute fused visual similarity in [0.0, 1.0]: DINOv2-small neural embedding + Elliptical OpenCV."""
    s_lab = max(0.0, min(1.0, float(np.dot(f1["lab"], f2["lab"]))))
    raw_hsv = float(cv2.compareHist(f1["hsv"], f2["hsv"], cv2.HISTCMP_CORREL))
    s_hsv = max(0.0, min(1.0, raw_hsv)) if np.isfinite(raw_hsv) else 0.0
    s_hog = max(0.0, min(1.0, float(np.dot(f1["hog"], f2["hog"]))))
    s_ncc = max(0.0, min(1.0, float(np.dot(f1["gray"], f2["gray"]))))

    base_cv = 0.34 * s_lab + 0.21 * s_hsv + 0.27 * s_hog + 0.18 * s_ncc

    # Grayscale / CD-dimmed structural fallback on CV branch
    sat1 = float(f1["sat"][0]) if "sat" in f1 else 80.0
    sat2 = float(f2["sat"][0]) if "sat" in f2 else 80.0
    if s_hog >= 0.89 and s_ncc >= 0.55 and (min(sat1, sat2) < 42.0 or abs(sat1 - sat2) >= 35.0):
        cv_score = max(base_cv, 0.45 * s_hog + 0.35 * s_ncc + 0.15 * s_lab + 0.05 * s_hsv)
    else:
        cv_score = base_cv

    if "dino" in f1 and "dino" in f2:
        raw_dino = float(np.dot(f1["dino"], f2["dino"]))
        # Calibrate DINOv2 cosine [0.55..1.0] -> [0.0..1.0] to align cleanly with OpenCV similarity scale
        s_dino = max(0.0, min(1.0, (raw_dino - 0.55) / 0.45))
        score = 0.55 * s_dino + 0.45 * cv_score
    else:
        score = cv_score
    return round(max(0.0, min(1.0, score)), 4)


class GameAtlasStore:
    """Local per-game visual object/character atlas & ROI cognition engine.

    Stored under Documents\\GeminiPetWorkspace\\game_atlas\\ with automatic mtime hot-reload.
    """

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.atlas_root = workspace_dir / "game_atlas"
        self.profiles_path = self.atlas_root / "profiles.json"
        self._lock = threading.RLock()
        self._profiles_mtime: float = -1.0
        self._profiles_cache: list[dict[str, Any]] = get_default_game_profiles()
        self._entities_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._feat_cache: dict[str, tuple[float, dict[str, np.ndarray]]] = {}
        self.neural_embedder = DinoV2OnnxEmbedder(workspace_dir / "models" / "dinov2_small.onnx")
        # Automation queues & safeguards (Auto-ROI + Auto-Discovery + 1A/2A Auto-Enroll)
        self._pending_jobs: deque[dict[str, Any]] = deque(maxlen=12)
        self._inflight_jobs: dict[str, dict[str, Any]] = {}
        self._seen_unknowns: dict[str, deque[dict[str, np.ndarray]]] = {}
        self._slot_stability: dict[tuple[str, str], dict[str, Any]] = {}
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
                    scale = min(1.0, 256.0 / max(1, cw, ch))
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
            return dict(sanitized)

    def delete_entity(self, game_id: str, entity_id: str, image_name: str = "") -> bool:
        gid = _slugify_game_id(game_id)
        entities = self.load_entities(gid, force=True)
        imgs_dir = self._images_dir(gid)
        changed = False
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
                for im in ent.get("images", []):
                    try:
                        p = imgs_dir / Path(im).name
                        if p.exists():
                            p.unlink()
                    except OSError:
                        pass
        if changed:
            with self._lock:
                self._write_entities(gid, new_entities)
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
        if slot in ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4"):
            if not is_clean_portrait_for_auto_learn(crop_bgr):
                return None
        elif not is_informative_crop(crop_bgr):
            return None
        feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
        if feats is None:
            return None

        now = time.time()
        with self._lock:
            if not bypass_throttle and (now - self._last_auto_id_at.get(gid, 0.0)) < 3.0:
                return None
            cap = int(profile.get("daily_cloud_cap", 150))
            if cap > 0 and self._get_daily_count(gid) >= cap:
                return None
            if self._is_seen_unknown(gid, feats):
                return None
            if len(self._pending_jobs) >= 10:
                return None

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
                "ocr_hint": ocr_hint[:120],
                "existing_names": existing_names[:30],
                "_crop_bgr": crop_bgr.copy(),
                "_feats": feats,
            }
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
                "detail": f"偵測到 [{slot}] 未知角色／物件，排入雲端聯網辨識...",
            }
        )
        return {"job_id": job_id, "type": "auto_identify", "game_id": gid, "slot": slot}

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
            cats = ("character",) if slot in ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") else None
            m = self.match_crop(gid, crop, threshold=threshold, categories=cats)
            slot_match_cache[slot] = (crop, m)
            if slot in squad_slots and m.get("matched"):
                matched_squad_now += 1

        # Stricter stability requirement when 0 known squad portraits are visible (possible menu/char-select screen)
        portrait_req_hits = 3 if (known_char_count >= 2 and len(squad_slots) >= 2 and matched_squad_now == 0) else 2

        queued_count = 0
        for slot in _ordered_atlas_slots(rois):
            if queued_count >= 4:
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

            is_portrait_slot = slot in ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4")
            if is_portrait_slot:
                if not is_clean_portrait_for_auto_learn(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
            elif not is_informative_crop(crop):
                self._clear_slot_stability(gid, slot)
                continue

            ocr_hint = ""
            # BOSS slot gate: prevent burning cloud quota on moving sky/buildings when no Boss bar is on screen!
            if slot == "BOSS":
                if not has_boss_hp_bar_visual(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
                if ocr_worker is not None:
                    try:
                        b_ocr, _ = ocr_worker.read_wow_rois(raw_bgr, {"BOSS": rois[slot]})
                        ocr_hint = redact_sensitive_text(str(b_ocr.get("BOSS") or "")).strip()[:120]
                    except Exception:
                        ocr_hint = ""
                    if not has_meaningful_boss_text(ocr_hint):
                        self._clear_slot_stability(gid, slot)
                        continue
                    if self.resolve_entity_by_text(gid, ocr_hint) is not None:
                        self._clear_slot_stability(gid, slot)
                        continue

            if require_stability:
                feats = extract_visual_features(crop, trim_border=True, neural_embedder=self.neural_embedder)
                if feats is None:
                    continue
                req_hits = portrait_req_hits if is_portrait_slot else 2
                if not self._check_slot_temporal_stability(gid, slot, feats, required_hits=req_hits):
                    continue

            queued = self._maybe_enqueue_auto_identify(
                profile,
                raw_bgr,
                slot=slot,
                crop_bgr=crop,
                ocr_hint=ocr_hint,
                bypass_throttle=True,
            )
            if queued is not None:
                queued_count += 1
        return queued_count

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

        if not isinstance(result, dict) or not result.get("ok"):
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
            name = redact_sensitive_text(str(result.get("name") or "")).strip()[:60]
            try:
                conf = float(result.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.0
            category = str(result.get("category") or "character").strip().lower()
            if category not in ENTITY_CATEGORIES:
                category = "character"
            aliases = result.get("aliases") if isinstance(result.get("aliases"), list) else []
            lore = redact_sensitive_text(str(result.get("lore") or "")).strip()[:240]
            tags = result.get("tags") if isinstance(result.get("tags"), list) else []
            reason = redact_sensitive_text(str(result.get("reason") or "")).strip()[:140]
            crop_bgr = job.get("_crop_bgr")
            slot = str(job.get("slot") or "")

            if not name or conf < 0.40:
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 非有效角色／信心過低（{int(round(conf * 100))}%），已略過",
                    }
                )
                return {"ok": True, "action": "ignored", "confidence": conf}

            # Slot-category guard: prevent BOSS slot from mis-enrolling playable party characters or vice versa
            if slot == "BOSS" and category == "character":
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[BOSS] 略過誤判為玩家角色「{name}」的結果",
                    }
                )
                return {"ok": True, "action": "ignored_category_mismatch", "confidence": conf}
            if slot in ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") and category in ("location", "ui"):
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 略過非角色介面／場景結果（{name}）",
                    }
                )
                return {"ok": True, "action": "ignored_category_mismatch", "confidence": conf}

            enroll_th = float(prof.get("auto_enroll_threshold", 0.85))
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
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "auto_enrolled",
                        "slot": slot,
                        "name": saved_ent["name"],
                        "confidence": round(conf, 3),
                        "detail": f"✅ 自動入庫「{saved_ent['name']}」（信心 {int(round(conf * 100))}%）｜ {lore[:48]}",
                    }
                )
                return {
                    "ok": True,
                    "action": "auto_enrolled",
                    "entity": saved_ent,
                    "confidence": conf,
                }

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
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_identify",
                    "status": "pending_review",
                    "slot": slot,
                    "name": name,
                    "confidence": round(conf, 3),
                    "detail": f"🟡 待確認候選「{name}」（信心 {int(round(conf * 100))}% < {int(round(enroll_th * 100))}%）",
                }
            )
            return {"ok": True, "action": "pending_review", "candidate": cand, "confidence": conf}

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
        for ent in self.load_entities(game_id):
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
                ocr_texts, ocr_ms = ocr_worker.read_wow_rois(raw_bgr, ocr_rois)
            except Exception as exc:
                logger.warning("GameAtlas OCR failed for %s: %s", gid, exc)

        roi_matches: list[dict[str, Any]] = []
        active_char: dict[str, Any] | None = None
        squad_members: list[dict[str, Any]] = []
        seen_squad_ids: set[str] = set()
        other_entities: list[dict[str, Any]] = []
        seen_other_ids: set[str] = set()
        enqueued_count = 0
        squad_boxes = [rois[s] for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") if s in rois]
        squad_highlight_scores: list[tuple[float, dict[str, Any]]] = []

        for slot in _ordered_atlas_slots(rois):
            box = rois[slot]
            # Skip redundant ACTIVE_CHAR if it was locked onto one of SQUAD_1..4
            if slot == "ACTIVE_CHAR" and any(_box_iou(box, sb) >= 0.65 for sb in squad_boxes):
                continue
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            crop = crop_normalized_box(raw_bgr, box)
            ocr_txt = redact_sensitive_text(str(ocr_texts.get(slot) or "")).strip()[:120]

            matched_ent: dict[str, Any] | None = None
            match_score = 0.0
            second_score = 0.0
            best_cand = ""
            match_source = ""

            if crop is not None and "atlas" in mode:
                cats = ("character",) if slot in ("ACTIVE_CHAR", "SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") else None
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
                and enqueued_count < 4
                and crop is not None
                and "atlas" in mode
            ):
                if slot == "BOSS" and (not has_boss_hp_bar_visual(crop) or (ocr_worker is not None and not has_meaningful_boss_text(ocr_txt))):
                    pass
                else:
                    queued = self._maybe_enqueue_auto_identify(
                        profile,
                        raw_bgr,
                        slot=slot,
                        crop_bgr=crop,
                        ocr_hint=ocr_txt,
                        bypass_throttle=True,
                    )
                    if queued is not None:
                        enqueued_count += 1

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

            if matched_ent is not None:
                if slot == "ACTIVE_CHAR":
                    active_char = item
                elif slot.startswith("SQUAD_"):
                    if matched_ent["id"] not in seen_squad_ids:
                        seen_squad_ids.add(matched_ent["id"])
                        squad_members.append(item)
                        # Measure subtle outer-border highlight brightness around squad portrait to infer active slot
                        exp_box = [
                            max(0, box[0] - 12),
                            max(0, box[1] - 8),
                            min(1000, box[2] + 12),
                            min(1000, box[3] + 8),
                        ]
                        exp_crop = crop_normalized_box(raw_bgr, exp_box)
                        if exp_crop is not None and exp_crop.size > 0:
                            hsv_e = cv2.cvtColor(exp_crop, cv2.COLOR_BGR2HSV)
                            bright_ratio = float(np.mean(hsv_e[:, :, 2] >= 215))
                            squad_highlight_scores.append((bright_ratio, item))
                else:
                    if matched_ent["id"] not in seen_other_ids:
                        seen_other_ids.add(matched_ent["id"])
                        other_entities.append(item)

        # If no separate ACTIVE_CHAR box exists, infer active character when one SQUAD slot clearly glows brighter
        if active_char is None and len(squad_highlight_scores) >= 2:
            squad_highlight_scores.sort(key=lambda pair: pair[0], reverse=True)
            top_b, top_item = squad_highlight_scores[0]
            sec_b = squad_highlight_scores[1][0]
            if top_b >= 0.14 and (top_b - sec_b) >= 0.06:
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
        lore_part = f" ｜ 角色資料：{active_char['lore']}" if active_char.get("lore") else ""
        lines.append(
            f"  - [ACTIVE_CHAR] 目前操作角色：{active_char['name']} (視覺比對可信度 {int(round(active_char['score'] * 100))}%){lore_part}"
        )
    if squad_members:
        names = [
            f"{m['name']}({int(round(m['score'] * 100))}%)"
            for m in squad_members
            if not active_char or m["entity_id"] != active_char["entity_id"]
        ]
        if names:
            lines.append(f"  - [SQUAD] 隊伍其他成員：{', '.join(names)}")
        if not active_char:
            # Surface lore of first recognized squad member if ACTIVE_CHAR wasn't separately calibrated
            lore_bits = [f"{m['name']}：{m['lore']}" for m in squad_members[:2] if m.get("lore")]
            if lore_bits:
                lines.append("  - [SQUAD_LORE] " + " ｜ ".join(lore_bits))
    for ent in other_entities:
        cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "物件")
        lore_part = f" ｜ 資料：{ent['lore']}" if ent.get("lore") else ""
        lines.append(f"  - [{ent['slot']}] 已辨識{cat_zh}：{ent['name']} ({int(round(ent['score'] * 100))}%){lore_part}")
    for slot in ("ZONE", "BOSS", "DIALOG"):
        txt = str(ocr_texts.get(slot) or "").strip()
        if txt:
            lines.append(f"  - [{slot}] HUD文字 OCR：{txt}")

    if not lines:
        return ""

    header = (
        f"LOCAL GAME VISUAL ATLAS & HUD RECOGNITION FOR '{display_name}' "
        "(VERIFIED GROUND TRUTH — ALWAYS USE THESE EXACT CHARACTER/OBJECT NAMES; "
        "NEVER DESCRIBE A RECOGNIZED CHARACTER BY GENERIC APPEARANCE SUCH AS '紅髮貓耳少女' OR '某女高中生'):"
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

    for ent in other_entities[:2]:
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

    return evidence[:3], keywords[:5]


def merge_atlas_into_parsed(parsed: dict[str, Any], atlas_res: dict[str, Any] | None) -> dict[str, Any]:
    """Prepend verified Visual Atlas entity evidence & keywords into VLM output."""
    if not atlas_res or not atlas_res.get("ok"):
        return parsed

    atlas_ev = [str(e).strip() for e in (atlas_res.get("evidence_lines") or []) if str(e).strip()]
    vlm_ev = [str(e).strip() for e in (parsed.get("visible_evidence") or []) if str(e).strip()]
    merged_ev: list[str] = []
    for line in atlas_ev + vlm_ev:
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

