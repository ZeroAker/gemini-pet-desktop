from __future__ import annotations

import numpy as np

from vision.ocr_engine import (
    WinRtOcrWorker,
    clean_ocr_cjk_text,
    crop_normalized_roi,
    preprocess_crop_for_ocr,
)

# Active WoW OCR ROI slots (Player/Target/Zone/Party/Resource/M+ are provided natively by GeminiPetBridge).
WOW_OCR_ROI_SLOTS: tuple[str, ...] = ("DPS", "ALERT")
OCR_ROI_SLOTS = WOW_OCR_ROI_SLOTS


def read_wow_rois(
    ocr_engine: WinRtOcrWorker,
    raw_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> tuple[dict[str, str], float]:
    """Run WoW-specific ROI cropping (DPS / ALERT) via the shared WinRT OCR engine."""
    if ocr_engine is None or raw_bgr is None or not rois:
        return {}, 0.0

    crops_bgr: dict[str, np.ndarray] = {}
    for slot in WOW_OCR_ROI_SLOTS:
        box = rois.get(slot)
        crop = crop_normalized_roi(raw_bgr, box) if box else None
        if crop is not None:
            crops_bgr[slot] = crop

    return ocr_engine.recognize_crops(crops_bgr)


__all__ = [
    "OCR_ROI_SLOTS",
    "WOW_OCR_ROI_SLOTS",
    "WinRtOcrWorker",
    "clean_ocr_cjk_text",
    "preprocess_crop_for_ocr",
    "read_wow_rois",
]
