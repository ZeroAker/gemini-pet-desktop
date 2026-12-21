from __future__ import annotations

import base64
import importlib.util
import logging
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np

from vision.config import CaptureConfig
from vision.privacy import PrivacyDecision

logger = logging.getLogger("vision.capture")


@dataclass
class CapturedImage:
    jpeg_b64: str
    width: int
    height: int
    byte_size: int
    capture_ms: float
    encode_ms: float
    frame_diff: float
    crop_applied: bool
    raw_bgr: np.ndarray | None = None


class GpuScreenCapturer:
    """Persistent DXGI (bettercam) GPU-direct capturer with privacy cropping, masking, and Frame Diff."""

    def __init__(self, config: CaptureConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._cam = None
        self._use_bettercam_ondemand = False
        self._backend_name = "uninitialized"
        self._prev_proactive_thumb: np.ndarray | None = None
        self._init_backend()

    def _init_backend(self) -> None:
        backend = (self.config.backend or "auto").strip().lower()
        if backend == "mss":
            self._backend_name = "mss (GDI on-demand)"
            logger.info("Initialized on-demand GDI capture: %s (monitor=%d)", self._backend_name, self.config.monitor_index)
            return
        if backend == "bettercam":
            try:
                import bettercam  # type: ignore

                self._cam = bettercam.create(output_idx=self.config.monitor_index, output_color="BGR")
                self._backend_name = "bettercam (DXGI persistent)"
                logger.info("Initialized persistent GPU-direct capture: %s (monitor=%d)", self._backend_name, self.config.monitor_index)
                return
            except Exception as exc:
                raise RuntimeError(f"bettercam requested but failed: {exc}") from exc

        # Default "auto": use DXGI on-demand (create -> grab -> release) so no persistent IDXGIOutputDuplication
        # handle stays attached during 3D gameplay (prevents breaking Direct Flip / MPO / Frame Generation).
        if importlib.util.find_spec("bettercam") is not None:
            self._use_bettercam_ondemand = True
            self._backend_name = "bettercam (DXGI on-demand)"
            logger.info("Configured on-demand DXGI capture: %s (monitor=%d)", self._backend_name, self.config.monitor_index)
            return
        self._backend_name = "mss (GDI on-demand)"

    @property
    def backend_name(self) -> str:
        return self._backend_name

    def _grab_with_mss(self) -> np.ndarray:
        import mss  # type: ignore

        cls = getattr(mss, "MSS", None) or mss.mss
        with cls() as sct:
            idx = min(self.config.monitor_index + 1, len(sct.monitors) - 1)
            raw = np.asarray(sct.grab(sct.monitors[idx]))
            return raw[:, :, :3].copy()

    def _grab_with_bettercam_ondemand(self) -> np.ndarray | None:
        import bettercam  # type: ignore

        cam = None
        try:
            cam = bettercam.create(output_idx=self.config.monitor_index, output_color="BGR")
            for _ in range(4):
                frame = cam.grab()
                if frame is not None:
                    return frame
            return None
        except Exception as exc:
            logger.warning("on-demand bettercam grab failed (%s); falling back to mss", exc)
            return None
        finally:
            if cam is not None:
                try:
                    cam.release()
                except Exception:
                    pass
                del cam

    def close(self) -> None:
        with self._lock:
            if self._cam is not None:
                try:
                    self._cam.release()
                except Exception:
                    pass
                self._cam = None

    def _grab_raw_bgr(self) -> np.ndarray:
        if self._cam is not None:
            for _ in range(5):
                frame = self._cam.grab()
                if frame is not None:
                    return frame
            # If DXGI returned None (no desktop update since last grab), fallback once to mss
        elif self._use_bettercam_ondemand:
            frame = self._grab_with_bettercam_ondemand()
            if frame is not None:
                return frame
        return self._grab_with_mss()

    @staticmethod
    def _apply_privacy_crop_and_mask(
        frame_bgr: np.ndarray,
        decision: PrivacyDecision,
        crop_mode: str,
        *,
        copy_crop: bool = True,
    ) -> tuple[np.ndarray, bool]:
        h, w = frame_bgr.shape[:2]

        # Mode A (recommended): Crop strictly to the active foreground window
        if crop_mode == "active_window" and decision.foreground_rect is not None:
            left, top, right, bottom = decision.foreground_rect
            x1 = max(0, min(w - 1, left))
            y1 = max(0, min(h - 1, top))
            x2 = max(x1 + 1, min(w, right))
            y2 = max(y1 + 1, min(h, bottom))
            if (x2 - x1) >= 240 and (y2 - y1) >= 160:
                view = frame_bgr[y1:y2, x1:x2]
                return (view.copy() if copy_crop else view), True

        # Mode B: Full monitor with black-box masking over private background apps
        if not decision.mask_rects:
            return frame_bgr, False
        out = frame_bgr.copy()
        for left, top, right, bottom in decision.mask_rects:
            x1 = max(0, min(w, left))
            y1 = max(0, min(h, top))
            x2 = max(0, min(w, right))
            y2 = max(0, min(h, bottom))
            if x2 > x1 and y2 > y1:
                cv2.rectangle(out, (x1, y1), (x2, y2), (12, 12, 16), -1)
        return out, False

    def _compute_proactive_diff(self, frame_bgr: np.ndarray, update_baseline: bool) -> float:
        thumb = cv2.resize(frame_bgr, (160, 90), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
        if self._prev_proactive_thumb is None:
            if update_baseline:
                self._prev_proactive_thumb = gray
            return 99.0
        diff = float(np.mean(cv2.absdiff(gray, self._prev_proactive_thumb)))
        if update_baseline:
            self._prev_proactive_thumb = gray
        return diff

    @staticmethod
    def _resize_fit(frame_bgr: np.ndarray, max_w: int, max_h: int) -> np.ndarray:
        h, w = frame_bgr.shape[:2]
        scale = min(1.0, max_w / max(1, w), max_h / max(1, h))
        if scale >= 0.999:
            return frame_bgr
        new_w = max(64, int(round(w * scale)))
        new_h = max(64, int(round(h * scale)))
        return cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)

    def encode_jpeg_b64(
        self,
        frame_bgr: np.ndarray,
        *,
        max_w: int,
        max_h: int,
        jpeg_quality: int | None = None,
    ) -> tuple[str, int, int, int, float]:
        t1 = time.perf_counter()
        resized = self._resize_fit(frame_bgr, max_w, max_h)
        q = int(jpeg_quality if jpeg_quality is not None else self.config.jpeg_quality)
        ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), q])
        if not ok:
            raise RuntimeError("Failed to JPEG-encode captured frame")
        raw_bytes = buf.tobytes()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        encode_ms = (time.perf_counter() - t1) * 1000.0
        return b64, resized.shape[1], resized.shape[0], len(raw_bytes), encode_ms

    def capture(
        self,
        decision: PrivacyDecision,
        *,
        detail: bool = False,
        max_width_override: int | None = None,
        max_height_override: int | None = None,
        crop_mode_override: str | None = None,
        check_diff: bool = False,
        include_raw_bgr: bool = False,
        encode_jpeg: bool = True,
        copy_crop: bool = True,
    ) -> CapturedImage:
        with self._lock:
            t0 = time.perf_counter()
            raw = self._grab_raw_bgr()
            capture_ms = (time.perf_counter() - t0) * 1000.0

            crop_mode = crop_mode_override or self.config.crop_mode
            processed, cropped = self._apply_privacy_crop_and_mask(
                raw,
                decision,
                crop_mode,
                copy_crop=copy_crop,
            )

            diff = self._compute_proactive_diff(processed, update_baseline=check_diff) if check_diff else 0.0

            if not encode_jpeg:
                return CapturedImage(
                    jpeg_b64="",
                    width=int(processed.shape[1]),
                    height=int(processed.shape[0]),
                    byte_size=0,
                    capture_ms=capture_ms,
                    encode_ms=0.0,
                    frame_diff=diff,
                    crop_applied=cropped,
                    raw_bgr=processed if include_raw_bgr else None,
                )

            default_w = self.config.detail_max_width if detail else self.config.proactive_max_width
            default_h = self.config.detail_max_height if detail else self.config.proactive_max_height
            max_w = max(320, min(3840, int(max_width_override))) if max_width_override else default_w
            max_h = max(180, min(2160, int(max_height_override))) if max_height_override else default_h
            b64, enc_w, enc_h, byte_len, encode_ms = self.encode_jpeg_b64(processed, max_w=max_w, max_h=max_h)

            return CapturedImage(
                jpeg_b64=b64,
                width=enc_w,
                height=enc_h,
                byte_size=byte_len,
                capture_ms=capture_ms,
                encode_ms=encode_ms,
                frame_diff=diff,
                crop_applied=cropped,
                raw_bgr=processed if include_raw_bgr else None,
            )
