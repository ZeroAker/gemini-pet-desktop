from __future__ import annotations

import base64
import logging
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger("vision.visual_embedder")

MIN_PORTRAIT_SHARPNESS = 1850.0
MIN_PORTRAIT_BRIGHTNESS = 65.0
MIN_PORTRAIT_SATURATION = 26.0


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


def encode_bgr_jpeg_b64(bgr: np.ndarray, *, max_w: int, max_h: int, quality: int = 86) -> str:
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
    outer 3D background corners, bottom HP arcs, and bottom-right element icons.
    """
    yy96, xx96 = np.mgrid[0:96, 0:96].astype(np.float32)
    ell96 = ((xx96 - 46.0) / 33.0) ** 2 + ((yy96 - 42.0) / 35.0) ** 2
    bin_mask96 = (ell96 <= 1.0).astype(np.uint8) * 255
    gauss96 = np.exp(-0.5 * (ell96 / 0.55)).astype(np.float32)
    gauss96[ell96 > 1.0] = 0.0
    cell_w36 = gauss96.reshape(6, 16, 6, 16).mean(axis=(1, 3)).ravel().astype(np.float32)
    gauss64 = cv2.resize(gauss96, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    gauss64[gauss64 < 0.05] = 0.0

    # Pre-mask alpha for DINOv2 224x224 input (blends outer 3D background into neutral ImageNet mean BEFORE ViT)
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
        rgb = cv2.cvtColor(cv2.resize(patch, (224, 224), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB).astype(
            np.float32
        )
        # Blend outer 3D background smoothly into neutral ImageNet mean BEFORE ViT self-attention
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
    """Fast (<0.6ms), zero-dependency OpenCV+NumPy visual descriptor with Elliptical Foreground Masking."""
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

    # 1. Foreground-weighted Spatial CIELAB 6x6 grid
    lab = cv2.cvtColor(img96, cv2.COLOR_BGR2LAB).astype(np.float32)
    w_sum96 = float(_PORTRAIT_GAUSS_96.sum()) + 1e-6
    fg_l_mean = float((lab[:, :, 0] * _PORTRAIT_GAUSS_96).sum() / w_sum96)
    lab[:, :, 0] = (lab[:, :, 0] - fg_l_mean) * 0.65
    lab[:, :, 1] = lab[:, :, 1] - 128.0
    lab[:, :, 2] = lab[:, :, 2] - 128.0
    cells = lab.reshape(6, 16, 6, 16, 3).transpose(0, 2, 1, 3, 4).reshape(36, 256, 3)
    w_cells = _PORTRAIT_GAUSS_96.reshape(6, 16, 6, 16).transpose(0, 2, 1, 3).reshape(36, 256, 1)
    w_cell_sums = np.maximum(w_cells.sum(axis=1), 1e-5)
    c_mean = (cells * w_cells).sum(axis=1) / w_cell_sums
    c_var = (((cells - c_mean[:, None, :]) ** 2) * w_cells).sum(axis=1) / w_cell_sums
    c_std = np.sqrt(np.maximum(c_var, 0.0))
    c_std[:, 0] *= 0.65
    cw_col = _PORTRAIT_CELL_W_36[:, None]
    c_mean *= cw_col
    c_std *= cw_col
    lab_vec = np.concatenate([c_mean.ravel(), c_std.ravel()]).astype(np.float32)
    lab_norm = float(np.linalg.norm(lab_vec))
    if lab_norm > 1e-6:
        lab_vec /= lab_norm

    # 2. Elliptical-masked 2D HSV histogram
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

    # 3. Foreground-weighted 6x6x8 spatial gradient orientation histogram (HOG)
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
