from __future__ import annotations

import json
import time
from pathlib import Path

from vision.capture import GpuScreenCapturer
from vision.config import load_vision_settings
from vision.privacy import evaluate_privacy
from vision.vlm_client import LocalVlmClient


def main() -> None:
    root = Path(__file__).resolve().parent
    settings = load_vision_settings(root)
    capturer = GpuScreenCapturer(settings.capture)
    vlm = LocalVlmClient(settings.vlm)

    try:
        print("=== 1. Privacy Guard Scan (All Visible Windows) ===")
        t0 = time.perf_counter()
        decision = evaluate_privacy(settings.privacy)
        priv_ms = (time.perf_counter() - t0) * 1000.0
        print(
            f"Scan time: {priv_ms:.2f} ms | Blocked: {decision.blocked} ({decision.reason or 'clear'}) | "
            f"Foreground: {decision.foreground_title!r} | Masked bg windows: {len(decision.mask_rects)}\n"
        )
        if decision.blocked:
            print("Privacy guard blocked capture (as expected when a sensitive window is visible). Exiting safely.")
            return

        for label, is_detail in [("Proactive 720p", False), ("On-Demand Detail 900p", True)]:
            print(f"=== 2. GPU Capture + Local VLM ({label}, crop={settings.capture.crop_mode}) ===")
            img = capturer.capture(decision, detail=is_detail, check_diff=False)
            parsed, vlm_ms = vlm.analyze_capture(img.jpeg_b64, decision.foreground_title)
            total_ms = img.capture_ms + img.encode_ms + vlm_ms
            print(
                f"Resolution: {img.width}x{img.height} ({img.byte_size/1024:.1f} KB, cropped={img.crop_applied})\n"
                f"Timing: capture={img.capture_ms:.2f} ms | encode={img.encode_ms:.2f} ms | "
                f"vlm={vlm_ms:.1f} ms | TOTAL={total_ms:.1f} ms\n"
                f"Output: {json.dumps(parsed, ensure_ascii=False)}\n"
            )
    finally:
        capturer.close()
        vlm.close()


if __name__ == "__main__":
    main()
