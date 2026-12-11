from __future__ import annotations

import numpy as np

from vision.ocr_engine import (
    WinRtOcrWorker,
    clean_ocr_cjk_text,
    crop_normalized_roi,
    preprocess_crop_for_ocr,
)

# WoW-specific text-bearing ROI slots (PARTY uses pixel bar detection instead of OCR).
WOW_OCR_ROI_SLOTS: tuple[str, ...] = ("PLAYER", "TARGET", "ZONE", "DPS", "ALERT", "RESOURCE")
OCR_ROI_SLOTS = WOW_OCR_ROI_SLOTS


def read_wow_rois(
    ocr_engine: WinRtOcrWorker,
    raw_bgr: np.ndarray,
    rois: dict[str, list[int]],
) -> tuple[dict[str, str], float]:
    """Run WoW-specific ROI cropping (splitting TARGET into TARGET + TARGET_TOT) via the shared OCR engine."""
    if ocr_engine is None or raw_bgr is None or not rois:
        return {}, 0.0

    crops_bgr: dict[str, np.ndarray] = {}
    for slot in WOW_OCR_ROI_SLOTS:
        box = rois.get(slot)
        crop = crop_normalized_roi(raw_bgr, box) if box else None
        if crop is None:
            continue
        if slot == "TARGET" and crop.shape[0] >= 32 and crop.shape[1] >= 48:
            # Split [TARGET] into upper main frame (TARGET) + lower-right sub-frame (TARGET_TOT)
            # so debuff icons & ToT text never pollute Main Target OCR and VLM never mixes them up.
            th, tw = crop.shape[:2]
            main_crop = crop[: max(12, int(round(th * 0.58))), :]
            tot_crop = crop[int(round(th * 0.48)) :, int(round(tw * 0.42)) :]
            if main_crop.size > 0:
                crops_bgr["TARGET"] = main_crop
            if tot_crop.size > 0:
                crops_bgr["TARGET_TOT"] = tot_crop
        else:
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
