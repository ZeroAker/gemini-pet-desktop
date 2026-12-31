"""Local GPU Vision Sidecar HTTP server entrypoint and route dispatch facade (127.0.0.1:8766).

Public contract: Preserves all "/v1/..." route literals directly in server.py for scripts/check-contracts.mjs.
Invariant: Delegates VisionServiceContext internals and heavy handlers to server_handlers.* (one-way deps).
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import logging
import os
import sys
import threading
import time
import uuid

# Keep BLAS / OpenCV thread pools small so background vision never steals all CPU cores from games.
os.environ.setdefault("OPENCV_OPENCL_DEVICE", "disabled")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from server_handlers.context_analysis import _ContextAnalysisMixin
from server_handlers.context_calibration import _ContextCalibrationMixin
from server_handlers.context_core import _ContextCoreMixin
from server_handlers.http_dispatch import dispatch_get_route, dispatch_post_route
from vision.capture import GpuScreenCapturer
from vision.config import (
    AppHintRule, VisionSettings, ensure_and_load_app_hints_json,
    ensure_and_load_vision_settings, load_vision_settings, match_app_hint, parse_app_hints_list,
)
from vision.debug_ui import DEBUG_HTML
from vision.game_atlas import GameAtlasStore, crop_normalized_box, merge_atlas_into_parsed, summarize_atlas_for_log
from vision.game_samples import GameSampleStore
from vision.job_broker import VisionJobBroker
from vision.ocr_engine import WinRtOcrWorker
from vision.privacy import evaluate_privacy
from vision.stream_watcher import StreamConfigStore, StreamWatcher
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline
from vision.visual_embedder import DinoV2OnnxEmbedder
from vision.vlm_client import LocalVlmClient, get_default_vlm_prompts_dict, normalize_vlm_prompts
from vision.wow_bridge import (
    bridge_to_party_info, bridge_to_resource_info, decode_wow_bridge,
    decode_wow_bridge_with_diag, merge_bridge_into_ocr_texts,
)
from vision.wow_ocr import read_wow_rois
from vision.wow_vision import (
    WowProfileStore, build_party_debug_image, build_wow_composite_image,
    detect_wow_party_blocks, detect_wow_resource_bar, detect_wow_version, sanitize_wow_profile,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("vision.server")


class VisionServiceContext(_ContextCoreMixin, _ContextCalibrationMixin, _ContextAnalysisMixin):
    """Shared runtime service context for the local GPU Vision Sidecar."""



def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if sys.platform == "win32":
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            WAIT_TIMEOUT = 0x00000102
            res = ctypes.windll.kernel32.WaitForSingleObject(handle, 0)
            return res == WAIT_TIMEOUT
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _start_parent_watchdog(parent_pid: int, server: ThreadingHTTPServer) -> None:
    if parent_pid <= 0:
        return

    def _watch() -> None:
        while True:
            time.sleep(2.0)
            if not _is_pid_alive(parent_pid):
                logger.info("Parent process (pid=%d) exited; shutting down sidecar...", parent_pid)
                server.shutdown()
                return

    threading.Thread(target=_watch, name="parent-watchdog", daemon=True).start()




GET_EXACT_ROUTES: dict[str, str] = {
    "/debug": "debug",
    "/": "debug",
    "/health": "status",
    "/v1/vision/status": "status",
    "/v1/vision/latest-frame": "latest_frame",
    "/v1/vision/wow/telemetry": "wow_telemetry",
    "/v1/vision/atlas/profiles": "atlas_profiles",
    "/v1/vision/atlas/entries": "atlas_entries",
    "/v1/vision/atlas/candidates": "atlas_candidates",
    "/v1/vision/samples": "samples",
    "/v1/vision/samples/compare-status": "samples_compare_status",
    "/v1/vision/wow/profile": "wow_profile",
    "/v1/vision/wow/samples": "wow_samples",
    "/v1/vision/logs": "logs",
    "/v1/vision/stream/status": "stream_status",
    "/v1/vision/stream/last-scout": "stream_last_scout",
}

GET_PREFIX_ROUTES: tuple[tuple[str, str], ...] = (
    ("/v1/vision/frame/", "frame"),
    ("/v1/vision/atlas/image/", "atlas_image"),
    ("/v1/vision/atlas/pending-image/", "atlas_pending_image"),
    ("/v1/vision/samples/image/", "samples_image"),
    ("/v1/vision/samples/draft-image/", "samples_draft_image"),
    ("/v1/vision/wow/sample-image/", "wow_sample_image"),
)

POST_ROUTES: dict[str, str] = {
    "/v1/vision/capture": "capture",
    "/v1/vision/proactive-check": "proactive_check",
    "/v1/vision/atlas/profile": "atlas_profile",
    "/v1/vision/atlas/capture-cal": "atlas_capture_cal",
    "/v1/vision/atlas/entries": "atlas_entries",
    "/v1/vision/atlas/entries/delete": "atlas_entries_delete",
    "/v1/vision/atlas/test-match": "atlas_test_match",
    "/v1/vision/atlas/trigger-auto-cal": "atlas_trigger_auto_cal",
    "/v1/vision/jobs/pop": "jobs_pop",
    "/v1/vision/atlas/jobs/pop": "jobs_pop",
    "/v1/vision/jobs/complete": "jobs_complete",
    "/v1/vision/atlas/jobs/complete": "jobs_complete",
    "/v1/vision/samples/config": "samples_config",
    "/v1/vision/samples/compare-thinking": "samples_compare_thinking",
    "/v1/vision/samples/save": "samples_save",
    "/v1/vision/samples/teacher-now": "samples_teacher_now",
    "/v1/vision/samples/relabel": "samples_relabel",
    "/v1/vision/samples/pin": "samples_pin",
    "/v1/vision/samples/delete": "samples_delete",
    "/v1/vision/samples/drafts/approve": "samples_drafts_approve",
    "/v1/vision/samples/drafts/dismiss": "samples_drafts_dismiss",
    "/v1/vision/atlas/candidates/approve": "atlas_candidates_approve",
    "/v1/vision/atlas/candidates/dismiss": "atlas_candidates_dismiss",
    "/v1/vision/wow/profile": "wow_profile",
    "/v1/vision/wow/capture-cal": "wow_capture_cal",
    "/v1/vision/wow/preview-composite": "wow_preview_composite",
    "/v1/vision/wow/samples": "wow_samples",
    "/v1/vision/wow/samples/pin": "wow_samples_pin",
    "/v1/vision/wow/samples/delete": "wow_samples_delete",
    "/v1/vision/stream/config": "stream_config",
    "/v1/vision/stream/sync": "stream_sync",
    "/v1/vision/stream/pause": "stream_pause",
    "/v1/vision/stream/poll": "stream_poll",
    "/v1/vision/stream/wait": "stream_wait",
    "/v1/vision/logs/outcome": "logs_outcome",
    "/v1/vision/stream/test-once": "stream_test_once",
}


def make_handler(ctx: VisionServiceContext, server_ref: list[ThreadingHTTPServer]):
    class VisionHttpHandler(BaseHTTPRequestHandler):
        def _send_html(self, code: int, html: str) -> None:
            raw = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_jpeg(self, raw: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self._send_json(200, {"ok": True})

        def do_GET(self) -> None:
            path_only, _, query_str = self.path.partition("?")
            key = GET_EXACT_ROUTES.get(path_only)
            if key is not None:
                dispatch_get_route(key, ctx, path_only, query_str, "", self._send_html, self._send_jpeg, self._send_json)
                return
            for prefix, pkey in GET_PREFIX_ROUTES:
                if path_only.startswith(prefix):
                    dispatch_get_route(pkey, ctx, path_only, query_str, prefix, self._send_html, self._send_jpeg, self._send_json)
                    return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            path_only = self.path.split("?", 1)[0]
            if path_only == "/v1/vision/logs/clear":
                ctx.clear_logs()
                self._send_json(200, {"ok": True})
                return
            if path_only == "/v1/vision/shutdown":
                self._send_json(200, {"ok": True, "shutting_down": True})
                if server_ref:
                    threading.Thread(target=server_ref[0].shutdown, daemon=True).start()
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length) if length > 0 else b"{}"
                body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                if not isinstance(body, dict):
                    body = {}
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return
            key = POST_ROUTES.get(path_only)
            if key is None:
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            try:
                dispatch_post_route(key, ctx, body, self._send_json)
            except Exception as exc:
                logger.exception("Error handling %s", path_only)
                self._send_json(500, {"ok": False, "error": str(exc)})

        def log_message(self, format: str, *args) -> None:
            return

    return VisionHttpHandler


def _apply_low_impact_runtime_limits() -> tuple[int, bool, str]:
    """Lower sidecar process priority and cap OpenCV CPU/OpenCL usage to protect foreground game FPS."""
    priority_label = "default"
    if sys.platform == "win32":
        try:
            BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            kernel32.SetPriorityClass.restype = ctypes.c_int
            handle = kernel32.GetCurrentProcess()
            if kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS):
                priority_label = "BELOW_NORMAL"
        except Exception as exc:
            logger.warning("Failed to set BELOW_NORMAL priority: %s", exc)

    cv_threads = -1
    cv_opencl = False
    try:
        import cv2

        cv2.ocl.setUseOpenCL(False)
        cv2.setNumThreads(2)
        cv_threads = int(cv2.getNumThreads())
        cv_opencl = bool(cv2.ocl.useOpenCL())
    except Exception as exc:
        logger.warning("Failed to configure OpenCV runtime limits: %s", exc)
    return cv_threads, cv_opencl, priority_label


def main() -> None:
    cv_threads, cv_opencl, priority_label = _apply_low_impact_runtime_limits()
    parser = argparse.ArgumentParser(description="Local GPU Screen Vision Sidecar")
    parser.add_argument("--parent-pid", type=int, default=0, help="Auto-exit when this parent PID terminates")
    parser.add_argument("--port", type=int, default=0, help="Override HTTP port")
    parser.add_argument(
        "--app-hints-file",
        type=str,
        default="",
        help="Optional path to local JSON file storing app_hints rules (auto-created if missing)",
    )
    parser.add_argument(
        "--vlm-prompts-file",
        type=str,
        default="",
        help="Optional path to local JSON file storing VLM base prompts (auto-created if missing)",
    )
    parser.add_argument(
        "--workspace-dir",
        type=str,
        default="",
        help="Optional local workspace directory storing vision_settings.yaml, wow_vision_profile.json, and wow_golden_samples/",
    )
    parser.add_argument(
        "--settings-file",
        type=str,
        default="",
        help="Optional path to local vision_settings.yaml outside the repo (defaults to <workspace-dir>/vision_settings.yaml)",
    )
    args = parser.parse_args()

    hints_path_raw = (args.app_hints_file or os.environ.get("VISION_APP_HINTS_FILE") or "").strip()
    app_hints_file = Path(hints_path_raw).expanduser() if hints_path_raw else None
    vlm_prompts_raw = (args.vlm_prompts_file or os.environ.get("VISION_VLM_PROMPTS_FILE") or "").strip()
    vlm_prompts_file = Path(vlm_prompts_raw).expanduser() if vlm_prompts_raw else None
    workspace_raw = (args.workspace_dir or os.environ.get("VISION_WORKSPACE_DIR") or "").strip()
    workspace_dir = Path(workspace_raw).expanduser() if workspace_raw else None
    settings_raw = (args.settings_file or os.environ.get("VISION_SETTINGS_FILE") or "").strip()
    settings_file = Path(settings_raw).expanduser() if settings_raw else None

    root = Path(__file__).resolve().parent
    ctx = VisionServiceContext(
        root,
        app_hints_file=app_hints_file,
        vlm_prompts_file=vlm_prompts_file,
        workspace_dir=workspace_dir,
        settings_file=settings_file,
    )
    host = ctx.settings.server.host
    port = args.port or ctx.settings.server.port
    server_ref: list[ThreadingHTTPServer] = []
    server = ThreadingHTTPServer((host, port), make_handler(ctx, server_ref))
    server_ref.append(server)
    _start_parent_watchdog(args.parent_pid, server)

    logger.info(
        "Local GPU Vision Sidecar listening on http://%s:%d (backend=%s, model=%s, crop=%s, parent_pid=%d, priority=%s, cv_threads=%d, opencl=%s)",
        host,
        port,
        ctx.capturer.backend_name,
        ctx.settings.vlm.model,
        ctx.settings.capture.crop_mode,
        args.parent_pid,
        priority_label,
        cv_threads,
        cv_opencl,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down GPU Vision Sidecar...")
    finally:
        server.server_close()
        ctx.close()


if __name__ == "__main__":
    main()
