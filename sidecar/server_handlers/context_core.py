"""Core VisionServiceContext state initialization, WoW bridge cache, settings reload, frame cache, and log helpers.

Public API: _ContextCoreMixin (composed into VisionServiceContext by server.py).
Invariant: Keeps all external workspace paths and RAM-only frame caches isolated from the repo.
"""
from __future__ import annotations

import base64
import logging
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.capture import GpuScreenCapturer
from vision.config import (
    VisionSettings,
    ensure_and_load_app_hints_json,
    load_vision_settings,
)
from vision.game_atlas import GameAtlasStore
from vision.game_samples import GameSampleStore
from vision.job_broker import VisionJobBroker
from vision.ocr_engine import WinRtOcrWorker
from vision.privacy import evaluate_privacy
from vision.stream_watcher import StreamConfigStore, StreamWatcher
from vision.visual_embedder import DinoV2OnnxEmbedder
from vision.vlm_client import LocalVlmClient, get_default_vlm_prompts_dict, normalize_vlm_prompts
from vision.wow_bridge import decode_wow_bridge_with_diag
from vision.wow_vision import WowProfileStore, detect_wow_version

logger = logging.getLogger("vision.server")


class _ContextCoreMixin:
    def __init__(
        self,
        root: Path,
        app_hints_file: Path | None = None,
        vlm_prompts_file: Path | None = None,
        workspace_dir: Path | None = None,
        settings_file: Path | None = None,
    ) -> None:
        self.root = root
        if workspace_dir is not None:
            self.workspace_dir = workspace_dir
        elif app_hints_file is not None:
            self.workspace_dir = app_hints_file.parent
        else:
            self.workspace_dir = Path.home() / "Documents" / "GeminiPetWorkspace"
        self._settings_path = settings_file if settings_file is not None else (self.workspace_dir / "vision_settings.yaml")
        self.settings: VisionSettings = ensure_and_load_vision_settings(root, self._settings_path)
        self._settings_mtime: float = self._get_settings_mtime()
        self._external_hints_path: Path | None = app_hints_file
        self._external_hints_mtime: float = 0.0
        self._external_hints: list[AppHintRule] | None = None
        if self._external_hints_path is not None:
            self._load_external_hints_if_needed(force=True)
        self._external_vlm_prompts_path: Path | None = vlm_prompts_file
        self._external_vlm_prompts_mtime: float = 0.0
        self._external_vlm_prompts: dict[str, Any] | None = None
        if self._external_vlm_prompts_path is not None:
            self._load_external_vlm_prompts_if_needed(force=True)
        self.wow_profile = WowProfileStore(self.workspace_dir)
        self.ocr_engine = WinRtOcrWorker()
        self.visual_embedder = DinoV2OnnxEmbedder(self.workspace_dir / "models" / "dinov2_small.onnx")
        self.game_atlas = GameAtlasStore(self.workspace_dir, neural_embedder=self.visual_embedder)
        self.game_samples = GameSampleStore(self.workspace_dir, neural_embedder=self.visual_embedder)
        self.job_broker = VisionJobBroker(game_atlas=self.game_atlas, game_samples=self.game_samples)
        self.stream_config = StreamConfigStore(self.workspace_dir)
        self.capturer = GpuScreenCapturer(self.settings.capture)
        self.vlm = LocalVlmClient(self.settings.vlm)
        self._logs_lock = threading.Lock()
        self._logs: deque[dict[str, Any]] = deque(maxlen=40)
        self._stream_logs: deque[dict[str, Any]] = deque(maxlen=60)
        self._latest_frame_jpeg: bytes | None = None
        self._frame_order: deque[str] = deque()
        self._frame_cache: dict[str, dict[str, Any]] = {}
        self._max_cached_frames = 20
        self._bridge_lock = threading.Lock()
        self._latest_wow_bridge: dict[str, Any] | None = None
        self._latest_wow_bridge_ts: float = 0.0
        self.stream_watcher = StreamWatcher(config_store=self.stream_config, ctx_getter=lambda: self)

    def update_wow_bridge(self, bridge: dict[str, Any] | None) -> None:
        if not bridge or not bridge.get("ok"):
            return
        with self._bridge_lock:
            self._latest_wow_bridge = dict(bridge)
            self._latest_wow_bridge_ts = time.time()

    def get_live_wow_telemetry(self, *, max_age_sec: float = 1.5, force_refresh: bool = False) -> dict[str, Any]:
        """Return latest GeminiPetBridge live telemetry (refreshes via 3ms DXGI capture if stale)."""
        with self._bridge_lock:
            cached = dict(self._latest_wow_bridge) if self._latest_wow_bridge else None
            age = (time.time() - self._latest_wow_bridge_ts) if self._latest_wow_bridge_ts > 0 else 9999.0
        if not force_refresh and cached is not None and age <= max_age_sec:
            return {"ok": True, "bridge_active": True, "age_sec": round(age, 2), "telemetry": cached}

        decision = evaluate_privacy(self.settings.privacy)
        if decision.blocked:
            return {"ok": False, "bridge_active": False, "blocked": True, "reason": decision.reason}
        wow_ver = detect_wow_version(decision.foreground_process, decision.foreground_exe_path, decision.foreground_title)
        if not wow_ver:
            if cached is not None:
                return {"ok": True, "bridge_active": False, "stale": True, "age_sec": round(age, 2), "telemetry": cached, "note": "WoW is not currently the foreground window"}
            return {"ok": True, "bridge_active": False, "telemetry": None, "note": "WoW is not currently the foreground window"}

        try:
            img = self.capturer.capture(
                decision,
                detail=False,
                crop_mode_override=self.settings.capture.crop_mode,
                check_diff=False,
                include_raw_bgr=True,
            )
            bridge, diag = decode_wow_bridge_with_diag(img.raw_bgr)
            if bridge:
                self.update_wow_bridge(bridge)
                return {"ok": True, "bridge_active": True, "age_sec": 0.0, "telemetry": bridge, "diag": diag}
            return {
                "ok": True,
                "bridge_active": False,
                "telemetry": cached,
                "age_sec": round(age, 2) if cached else -1,
                "note": "GeminiPetBridge addon not detected in top-left corner",
                "diag": diag,
            }
        except Exception as exc:
            logger.warning("On-demand telemetry refresh failed: %s", exc)
        return {"ok": True, "bridge_active": False, "telemetry": cached, "age_sec": round(age, 2) if cached else -1, "note": "GeminiPetBridge addon not detected in top-left corner"}

    def _get_settings_mtime(self) -> float:
        try:
            return self._settings_path.stat().st_mtime
        except OSError:
            return 0.0

    def _load_external_hints_if_needed(self, force: bool = False) -> None:
        path = self._external_hints_path
        if path is None:
            return
        try:
            exists = path.exists()
            mtime = path.stat().st_mtime if exists else -1.0
            if not force and exists and mtime == self._external_hints_mtime:
                return
            self._external_hints = ensure_and_load_app_hints_json(path, self.settings.app_hints)
            self._external_hints_mtime = path.stat().st_mtime
            logger.info("Loaded local app_hints file %s (%d rules)", path, len(self._external_hints))
        except Exception as exc:
            logger.warning("Failed to load local app_hints file %s (keeping previous): %s", path, exc)

    def _load_external_vlm_prompts_if_needed(self, force: bool = False) -> None:
        path = self._external_vlm_prompts_path
        if path is None:
            return
        try:
            exists = path.exists()
            mtime = path.stat().st_mtime if exists else -1.0
            if not force and exists and mtime == self._external_vlm_prompts_mtime:
                return
            if not exists:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(get_default_vlm_prompts_dict(), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("vlm_prompts JSON must be an object")
            self._external_vlm_prompts = normalize_vlm_prompts(raw)
            self._external_vlm_prompts_mtime = path.stat().st_mtime
            logger.info("Loaded local vlm_prompts file %s", path)
        except Exception as exc:
            logger.warning("Failed to load local vlm_prompts file %s (keeping previous): %s", path, exc)

    def get_default_hints(self) -> list[AppHintRule]:
        if self._external_hints is not None:
            return self._external_hints
        return self.settings.app_hints

    def get_active_vlm_prompts(self, body_override: Any) -> dict[str, Any] | None:
        if isinstance(body_override, dict):
            return normalize_vlm_prompts(body_override)
        return self._external_vlm_prompts

    def reload_settings_if_changed(self) -> None:
        mtime = self._get_settings_mtime()
        if mtime > self._settings_mtime:
            try:
                self.settings = load_vision_settings(self.root, self._settings_path)
                self.capturer.config = self.settings.capture
                self.vlm.config = self.settings.vlm
                self._settings_mtime = mtime
                logger.info("Hot-reloaded %s (%d app_hints)", self._settings_path, len(self.settings.app_hints))
            except Exception as exc:
                logger.warning("Failed to hot-reload %s: %s", self._settings_path, exc)
        self._load_external_hints_if_needed()
        self._load_external_vlm_prompts_if_needed()

    def set_latest_frame_b64(self, jpeg_b64: str) -> None:
        try:
            raw = base64.b64decode(jpeg_b64)
            with self._logs_lock:
                self._latest_frame_jpeg = raw
        except Exception:
            pass

    def get_latest_frame_jpeg(self) -> bytes | None:
        with self._logs_lock:
            return self._latest_frame_jpeg

    def clear_logs(self) -> None:
        with self._logs_lock:
            self._logs.clear()
            self._stream_logs.clear()
            self._latest_frame_jpeg = None
            self._frame_order.clear()
            self._frame_cache.clear()

    def store_cached_frame(
        self,
        *,
        composite_b64: str,
        raw_b64: str | None = None,
        raw_bgr: Any = None,
        wow_version: str | None = None,
        app_title: str = "",
        width: int = 0,
        height: int = 0,
    ) -> str:
        frame_id = f"f_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        comp_bytes = base64.b64decode(composite_b64)
        raw_bytes = base64.b64decode(raw_b64) if raw_b64 else comp_bytes
        with self._logs_lock:
            self._latest_frame_jpeg = comp_bytes
            self._frame_cache[frame_id] = {
                "composite_jpeg": comp_bytes,
                "raw_jpeg": raw_bytes,
                "raw_bgr": raw_bgr,
                "wow_version": wow_version,
                "app_title": app_title,
                "width": width,
                "height": height,
            }
            self._frame_order.append(frame_id)
            # Keep raw 4K BGR numpy arrays only for the 3 most recent frames to save ~400MB RAM
            if len(self._frame_order) > 3:
                for old_bgr_id in list(self._frame_order)[:-3]:
                    item = self._frame_cache.get(old_bgr_id)
                    if item is not None and item.get("raw_bgr") is not None:
                        item["raw_bgr"] = None
            while len(self._frame_order) > self._max_cached_frames:
                old_id = self._frame_order.popleft()
                self._frame_cache.pop(old_id, None)
        return frame_id

    def get_cached_frame(self, frame_id: str) -> dict[str, Any] | None:
        with self._logs_lock:
            return self._frame_cache.get(frame_id)

    def _decode_cached_raw_bgr(self, cached: dict[str, Any]):
        raw_bgr = cached.get("raw_bgr")
        if raw_bgr is not None:
            return raw_bgr
        import cv2
        import numpy as np

        arr = np.frombuffer(cached["raw_jpeg"], dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)

    def record_log(self, entry: dict[str, Any]) -> str:
        ts_ms = int(time.time() * 1000)
        log_id = str(entry.get("log_id") or "").strip() or f"lg_{ts_ms}_{uuid.uuid4().hex[:6]}"
        with self._logs_lock:
            self._logs.appendleft(
                {
                    "ts": time.strftime("%H:%M:%S"),
                    "ts_ms": ts_ms,
                    **entry,
                    "log_id": log_id,
                }
            )
        return log_id

    def update_log_bubble_outcome(
        self,
        *,
        log_id: str = "",
        frame_id: str = "",
        status: str = "",
        reason: str = "",
        reply: str = "",
        model_used: str = "",
        latency_ms: float | None = None,
        reaction_id: str = "",
    ) -> bool:
        clean_log_id = str(log_id or "").strip()
        clean_frame_id = str(frame_id or "").strip()
        if not clean_log_id and not clean_frame_id:
            return False
        norm_status = str(status or "").strip().lower()
        if norm_status not in ("shown", "ai_quiet", "skipped", "error", "pending"):
            norm_status = "skipped"
        with self._logs_lock:
            target: dict[str, Any] | None = None
            if clean_log_id:
                for item in self._logs:
                    if str(item.get("log_id") or "") == clean_log_id:
                        target = item
                        break
            if target is None and clean_frame_id:
                for item in self._logs:
                    if str(item.get("frame_id") or "") == clean_frame_id:
                        target = item
                        break
            if target is None:
                return False
            target["bubble_status"] = norm_status
            target["bubble_shown"] = norm_status == "shown"
            target["bubble_reason"] = str(reason or "").strip()[:160]
            if reply:
                target["bubble_reply"] = str(reply).strip()[:200]
            if model_used:
                target["bubble_model"] = str(model_used).strip()[:64]
            if latency_ms is not None:
                try:
                    target["bubble_latency_ms"] = round(float(latency_ms), 1)
                except (TypeError, ValueError):
                    pass
            if reaction_id:
                target["bubble_reaction_id"] = str(reaction_id).strip()[:64]
            target["bubble_updated_ts"] = time.strftime("%H:%M:%S")
        return True

    def record_stream_log(self, entry: dict[str, Any]) -> None:
        with self._logs_lock:
            self._stream_logs.appendleft(
                {
                    "ts": time.strftime("%H:%M:%S"),
                    "ts_ms": int(time.time() * 1000),
                    **entry,
                }
            )

    def get_logs(self) -> list[dict[str, Any]]:
        with self._logs_lock:
            merged = list(self._logs) + list(self._stream_logs)
        merged.sort(key=lambda x: int(x.get("ts_ms") or 0), reverse=True)
        return merged

    def get_log_counts(self) -> dict[str, int]:
        with self._logs_lock:
            proactive_cnt = sum(1 for x in self._logs if x.get("kind") == "proactive")
            capture_cnt = sum(1 for x in self._logs if x.get("kind") == "capture")
            stream_cnt = len(self._stream_logs)
        return {
            "all": proactive_cnt + capture_cnt + stream_cnt,
            "proactive": proactive_cnt,
            "stream": stream_cnt,
            "capture": capture_cnt,
        }

    def close(self) -> None:
        self.stream_watcher.stop()
        self.ocr_engine.close()
        self.capturer.close()
        self.vlm.close()
