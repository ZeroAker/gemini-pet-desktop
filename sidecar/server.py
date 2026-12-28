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

from vision.capture import GpuScreenCapturer
from vision.config import (
    AppHintRule,
    VisionSettings,
    ensure_and_load_app_hints_json,
    ensure_and_load_vision_settings,
    load_vision_settings,
    match_app_hint,
    parse_app_hints_list,
)
from vision.debug_ui import DEBUG_HTML
from vision.game_atlas import (
    GameAtlasStore,
    crop_normalized_box,
    merge_atlas_into_parsed,
    summarize_atlas_for_log,
)
from vision.game_samples import GameSampleStore
from vision.privacy import evaluate_privacy
from vision.stream_watcher import StreamConfigStore, StreamWatcher
from vision.vlm_client import LocalVlmClient, get_default_vlm_prompts_dict, normalize_vlm_prompts
from vision.job_broker import VisionJobBroker
from vision.ocr_engine import WinRtOcrWorker
from vision.vision_pipeline import run_generic_analysis_pipeline, run_wow_analysis_pipeline
from vision.visual_embedder import DinoV2OnnxEmbedder
from vision.wow_bridge import (
    bridge_to_party_info,
    bridge_to_resource_info,
    decode_wow_bridge,
    decode_wow_bridge_with_diag,
    merge_bridge_into_ocr_texts,
)
from vision.wow_ocr import read_wow_rois
from vision.wow_vision import (
    WowProfileStore,
    build_party_debug_image,
    build_wow_composite_image,
    detect_wow_party_blocks,
    detect_wow_resource_bar,
    detect_wow_version,
    sanitize_wow_profile,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("vision.server")


class VisionServiceContext:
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

    def handle_atlas_capture_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        delay_sec = 0.0
        try:
            delay_sec = max(0.0, min(10.0, float(body.get("delay_sec") or 0.0)))
        except (TypeError, ValueError):
            delay_sec = 0.0
        if delay_sec > 0:
            time.sleep(delay_sec)

        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            return {"ok": False, "blocked": True, "reason": decision.reason, "app_title": decision.foreground_title}

        img = self.capturer.capture(
            decision,
            detail=True,
            max_width_override=1920,
            max_height_override=1080,
            crop_mode_override=self.settings.capture.crop_mode,
            check_diff=False,
            include_raw_bgr=True,
        )
        matched_prof = self.game_atlas.match_profile(
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        game_id_override = str(body.get("game_id") or "").strip()
        effective_gid = game_id_override or (matched_prof["id"] if matched_prof else "")
        atlas_res = (
            self.game_atlas.analyze_frame(
                img.raw_bgr,
                game_id_override=effective_gid,
                ocr_worker=self.ocr_engine,
                allow_auto_learn=False,
            )
            if (effective_gid and img.raw_bgr is not None)
            else None
        )
        frame_id = self.store_cached_frame(
            composite_b64=img.jpeg_b64,
            raw_b64=img.jpeg_b64,
            raw_bgr=img.raw_bgr,
            wow_version=None,
            app_title=decision.foreground_title,
            width=img.width,
            height=img.height,
        )
        return {
            "ok": True,
            "frame_id": frame_id,
            "app_title": decision.foreground_title,
            "process_name": decision.foreground_process,
            "matched_game_id": matched_prof["id"] if matched_prof else "",
            "width": img.width,
            "height": img.height,
            "atlas_result": atlas_res,
        }

    def handle_atlas_upsert_entry(self, body: dict[str, Any]) -> dict[str, Any]:
        game_id = str(body.get("game_id") or "").strip()
        if not game_id:
            return {"ok": False, "error": "缺少 game_id"}
        name = str(body.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "請填寫角色／物件名稱"}

        crop_bgr = None
        frame_id = str(body.get("frame_id") or "").strip()
        box = body.get("box")
        roi_slot = str(body.get("roi_slot") or "").strip().upper()
        if frame_id:
            cached = self.get_cached_frame(frame_id)
            if not cached:
                return {"ok": False, "error": "找不到該快取截圖，請重新擷取畫面"}
            raw_bgr = self._decode_cached_raw_bgr(cached)
            if raw_bgr is None:
                return {"ok": False, "error": "無法解碼快取截圖"}
            target_box = None
            if isinstance(box, list) and len(box) == 4:
                target_box = [int(round(float(v))) for v in box]
            elif roi_slot:
                prof = self.game_atlas.get_profile(game_id)
                if prof and roi_slot in (prof.get("rois") or {}):
                    target_box = prof["rois"][roi_slot]
            if target_box:
                crop_bgr = crop_normalized_box(raw_bgr, target_box)
                if crop_bgr is None:
                    return {"ok": False, "error": "裁切範圍無效，請重新框選"}

        saved = self.game_atlas.upsert_entity(
            game_id=game_id,
            name=name,
            category=str(body.get("category") or "character"),
            aliases=body.get("aliases"),
            lore=str(body.get("lore") or ""),
            tags=body.get("tags"),
            crop_bgr=crop_bgr,
            entity_id=str(body.get("entity_id") or ""),
        )
        return {"ok": True, "entity": saved}

    def handle_atlas_test_match(self, body: dict[str, Any]) -> dict[str, Any]:
        frame_id = str(body.get("frame_id") or "").strip()
        game_id = str(body.get("game_id") or "").strip()
        if not frame_id or not game_id:
            return {"ok": False, "error": "缺少 frame_id 或 game_id"}
        cached = self.get_cached_frame(frame_id)
        if not cached:
            return {"ok": False, "error": "找不到快取畫面，請先擷取遊戲畫面"}
        raw_bgr = self._decode_cached_raw_bgr(cached)
        if raw_bgr is None:
            return {"ok": False, "error": "無法解碼快取畫面"}
        res = self.game_atlas.analyze_frame(
            raw_bgr,
            game_id_override=game_id,
            ocr_worker=self.ocr_engine,
            allow_auto_learn=False,
        )
        if not res:
            return {"ok": False, "error": f"找不到遊戲設定檔：{game_id}"}
        return res

    def handle_atlas_trigger_auto_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        game_id = str(body.get("game_id") or "").strip()
        frame_id = str(body.get("frame_id") or "").strip()
        prof = self.game_atlas.get_profile(game_id)
        if not prof:
            return {"ok": False, "error": f"找不到遊戲設定檔：{game_id}"}
        raw_bgr = None
        if frame_id:
            cached = self.get_cached_frame(frame_id)
            if cached:
                raw_bgr = self._decode_cached_raw_bgr(cached)
        if raw_bgr is None:
            return {"ok": False, "error": "請先擷取一張遊戲畫面（點「3 秒後擷取」或「立即擷取」）"}
        queued = self.game_atlas.enqueue_auto_calibrate(
            prof,
            raw_bgr,
            process_name=(prof.get("match_process") or [""])[0],
            force=True,
        )
        if not queued:
            return {"ok": False, "error": "畫面過暗／空白，無法執行自動框選"}
        return {"ok": True, "queued": queued}

    def handle_wow_capture_cal(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            return {"ok": False, "blocked": True, "reason": decision.reason, "app_title": decision.foreground_title}

        img = self.capturer.capture(
            decision,
            detail=True,
            max_width_override=1920,
            max_height_override=1080,
            crop_mode_override=self.settings.capture.crop_mode,
            check_diff=False,
            include_raw_bgr=True,
        )
        wow_ver = detect_wow_version(decision.foreground_process, decision.foreground_exe_path, decision.foreground_title)
        bridge_info, bridge_diag = decode_wow_bridge_with_diag(img.raw_bgr) if img.raw_bgr is not None else (None, {"stage_failed": "no_raw_bgr"})
        if bridge_info:
            self.update_wow_bridge(bridge_info)
        frame_id = self.store_cached_frame(
            composite_b64=img.jpeg_b64,
            raw_b64=img.jpeg_b64,
            raw_bgr=img.raw_bgr,
            wow_version=wow_ver,
            app_title=decision.foreground_title,
            width=img.width,
            height=img.height,
        )
        return {
            "ok": True,
            "frame_id": frame_id,
            "wow_version": wow_ver,
            "app_title": decision.foreground_title,
            "process_name": decision.foreground_process,
            "width": img.width,
            "height": img.height,
            "bridge_info": bridge_info,
            "bridge_diag": bridge_diag,
        }

    def handle_wow_preview_composite(self, body: dict[str, Any]) -> dict[str, Any]:
        frame_id = str(body.get("frame_id") or "").strip()
        cached = self.get_cached_frame(frame_id)
        if not cached:
            return {"ok": False, "error": "找不到快取畫面（可能已被清除）"}
        raw_bgr = cached.get("raw_bgr")
        if raw_bgr is None:
            import cv2
            import numpy as np

            arr = np.frombuffer(cached["raw_jpeg"], dtype=np.uint8)
            raw_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if raw_bgr is None:
            return {"ok": False, "error": "無法解碼快取畫面"}

        tmp_profile = sanitize_wow_profile({"rois": {"forever": body.get("rois") or {}}})
        rois = tmp_profile["rois"]["forever"]
        use_strip = bool(body.get("use_hud_strip", True))
        bridge_info, bridge_diag = decode_wow_bridge_with_diag(raw_bgr)
        if bridge_info:
            self.update_wow_bridge(bridge_info)
            party_info = bridge_to_party_info(bridge_info)
            ocr_texts, ocr_ms = read_wow_rois(self.ocr_engine, raw_bgr, rois) if rois else ({}, 0.0)
            ocr_texts = merge_bridge_into_ocr_texts(bridge_info, ocr_texts)
            resource_info = bridge_to_resource_info(bridge_info)
        else:
            party_info = None
            ocr_texts, ocr_ms = read_wow_rois(self.ocr_engine, raw_bgr, rois) if rois else ({}, 0.0)
            resource_info = None
        b64, w, h, slots = build_wow_composite_image(
            raw_bgr,
            rois,
            overview_max_width=1440,
            overview_max_height=810,
            jpeg_quality=90,
            use_hud_strip=use_strip,
            party_info=party_info,
        )
        party_debug_b64 = build_party_debug_image(raw_bgr, rois.get("PARTY"), party_info) if (party_info and not bridge_info) else ""
        return {
            "ok": True,
            "image_base64": b64,
            "width": w,
            "height": h,
            "active_slots": slots,
            "ocr_texts": ocr_texts,
            "ocr_ms": ocr_ms,
            "party_count": int(party_info["count"]) if party_info else -1,
            "party_group_mode": party_info.get("group_mode") if party_info else "unknown",
            "party_cols": int(party_info.get("cols", 0)) if party_info else 0,
            "party_rows": int(party_info.get("rows", 0)) if party_info else 0,
            "party_confidence": party_info.get("confidence") if party_info else "none",
            "party_debug_base64": party_debug_b64,
            "resource_info": resource_info,
            "bridge_info": bridge_info,
            "bridge_diag": bridge_diag,
        }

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

    @staticmethod
    def _parse_override_hints(raw_hints: Any, fallback: list[AppHintRule]) -> list[AppHintRule]:
        if not isinstance(raw_hints, list):
            return fallback
        return parse_app_hints_list(raw_hints)

    def handle_capture(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        t0 = time.perf_counter()
        mode = str(body.get("mode") or "local_vlm").strip()
        user_prompt = str(body.get("userPrompt") or body.get("user_prompt") or "")
        detail = bool(body.get("detail", True))
        crop_mode = body.get("crop_mode")
        max_w = body.get("max_width")
        max_h = body.get("max_height")
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        active_hints = self._parse_override_hints(body.get("app_hints"), self.get_default_hints())

        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            res = {
                "ok": False,
                "blocked": True,
                "reason": decision.reason,
                "app_title": decision.foreground_title,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "capture", "status": "blocked", "app_title": decision.foreground_title, "reason": decision.reason, "elapsed_ms": res["elapsed_ms"]})
            return res

        wow_version = detect_wow_version(
            decision.foreground_process,
            decision.foreground_exe_path,
            decision.foreground_title,
        )
        wow_profile = self.wow_profile.load() if wow_version else None
        use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
        atlas_profile = (
            None
            if use_wow
            else self.game_atlas.match_profile(
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
        )

        img = self.capturer.capture(
            decision,
            detail=detail,
            max_width_override=int(max_w) if isinstance(max_w, (int, float)) and max_w > 0 else None,
            max_height_override=int(max_h) if isinstance(max_h, (int, float)) and max_h > 0 else None,
            crop_mode_override=str(crop_mode) if crop_mode else None,
            check_diff=False,
            include_raw_bgr=use_wow or bool(atlas_profile),
        )

        # If caller explicitly requests cloud_vision, return the privacy-cropped JPEG without running local VLM
        if mode == "cloud_vision":
            return {
                "ok": True,
                "source": "cloud_vision",
                "app_title": decision.foreground_title,
                "image_base64": img.jpeg_b64,
                "image_mime": "image/jpeg",
                "resolution": f"{img.width}x{img.height}",
                "crop_applied": img.crop_applied,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }

        app_hint = match_app_hint(
            active_hints,
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        effective_identity = (
            f"{app_hint.display_name} ({decision.foreground_process})"
            if app_hint and app_hint.display_name and decision.foreground_process
            else (app_hint.display_name if app_hint and app_hint.display_name else decision.foreground_app_identity)
        )

        if use_wow and wow_version and wow_profile is not None:
            pipe = run_wow_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                wow_version=wow_version,
                wow_profile=wow_profile,
                foreground_title=decision.foreground_title,
                effective_identity=effective_identity,
                proactive=False,
                user_prompt=user_prompt,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
            )
        else:
            pipe = run_generic_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                process_name=decision.foreground_process,
                foreground_title=decision.foreground_title,
                exe_path=decision.foreground_exe_path,
                effective_identity=effective_identity,
                wow_version=wow_version,
                focus_prompt=app_hint.focus_prompt if app_hint else "",
                extra_tags=app_hint.tags if app_hint else None,
                proactive=False,
                user_prompt=user_prompt,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
                atlas_profile=atlas_profile,
            )

        parsed = pipe["parsed"]
        vlm_ms = pipe["vlm_ms"]
        frame_id = pipe["frame_id"]
        vlm_w, vlm_h = pipe["vlm_w"], pipe["vlm_h"]
        wow_roi_slots = pipe["wow_roi_slots"]
        wow_few_shot_count = pipe["few_shot_count"]
        ocr_texts = pipe["ocr_texts"]
        ocr_ms = pipe["ocr_ms"]
        wow_party_info = pipe["wow_party_info"]
        atlas_res = pipe["atlas_res"]

        total_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "capture [%dms | cap=%.1fms vlm=%.0fms | %dx%d crop=%s wow=%s] app=%r",
            int(total_ms),
            img.capture_ms,
            vlm_ms,
            vlm_w,
            vlm_h,
            img.crop_applied,
            wow_version if use_wow else "-",
            effective_identity[:40],
        )
        result: dict[str, Any] = {
            "ok": True,
            "source": "local_vlm",
            "app_title": decision.foreground_title,
            "app_identity": effective_identity,
            "process_name": decision.foreground_process,
            "visible_evidence": parsed.get("visible_evidence", []),
            "summary": parsed.get("summary", ""),
            "mood_hint": parsed.get("mood_hint", "thinking"),
            "resolution": f"{vlm_w}x{vlm_h}",
            "crop_applied": img.crop_applied,
            "elapsed_ms": round(total_ms, 1),
        }
        if use_wow and wow_version:
            result["wow_version"] = wow_version
            result["wow_state"] = parsed.get("wow_state")
        atlas_log = summarize_atlas_for_log(atlas_res)
        if atlas_log:
            result["game_atlas"] = atlas_log
        self.record_log(
            {
                "kind": "capture",
                "status": "ok",
                "frame_id": frame_id,
                "wow_version": wow_version if use_wow else None,
                "wow_state": parsed.get("wow_state") if use_wow else None,
                "wow_roi_slots": wow_roi_slots,
                "wow_few_shot_count": wow_few_shot_count,
                "ocr_texts": ocr_texts,
                "ocr_ms": ocr_ms,
                "wow_ocr_texts": ocr_texts if use_wow else {},
                "wow_ocr_ms": ocr_ms if use_wow else 0.0,
                "wow_party_count": int(wow_party_info["count"]) if wow_party_info else -1,
                "game_atlas": atlas_log,
                "app_title": effective_identity or decision.foreground_title,
                "exe_path": decision.foreground_exe_path,
                "hint_matched": app_hint.display_name if app_hint else "",
                "visible_evidence": parsed.get("visible_evidence", []),
                "summary": result["summary"],
                "mood_hint": result["mood_hint"],
                "keywords": parsed.get("keywords", []),
                "resolution": result["resolution"],
                "crop_applied": img.crop_applied,
                "elapsed_ms": result["elapsed_ms"],
            }
        )
        return result

    def handle_proactive_check(self, body: dict[str, Any]) -> dict[str, Any]:
        self.reload_settings_if_changed()
        t0 = time.perf_counter()
        sensitivity = str(body.get("sensitivity") or "balanced").strip()
        force = bool(body.get("force", False))
        crop_mode = body.get("crop_mode")
        max_w = body.get("max_width")
        max_h = body.get("max_height")
        extra_kw = body.get("privacy_keywords") if isinstance(body.get("privacy_keywords"), list) else None
        active_hints = self._parse_override_hints(body.get("app_hints"), self.get_default_hints())

        decision = evaluate_privacy(self.settings.privacy, extra_keywords=extra_kw)
        if decision.blocked:
            res = {
                "ok": True,
                "blocked": True,
                "should_react": False,
                "reason": decision.reason,
                "app_title": decision.foreground_title,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "proactive", "status": "blocked", "app_title": decision.foreground_title, "reason": decision.reason, "elapsed_ms": res["elapsed_ms"]})
            return res

        wow_version = detect_wow_version(
            decision.foreground_process,
            decision.foreground_exe_path,
            decision.foreground_title,
        )
        wow_profile = self.wow_profile.load() if wow_version else None
        use_wow = bool(wow_version and wow_profile and wow_profile.get("enabled", True))
        atlas_profile = (
            None
            if use_wow
            else self.game_atlas.match_profile(
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
        )

        img = self.capturer.capture(
            decision,
            detail=False,
            max_width_override=int(max_w) if isinstance(max_w, (int, float)) and max_w > 0 else None,
            max_height_override=int(max_h) if isinstance(max_h, (int, float)) and max_h > 0 else None,
            crop_mode_override=str(crop_mode) if crop_mode else None,
            check_diff=True,
            include_raw_bgr=use_wow or bool(atlas_profile),
        )

        # Skip Ollama completely if the screen has not meaningfully changed (0 GPU waste)
        if not force and img.frame_diff < self.settings.capture.frame_diff_threshold:
            res = {
                "ok": True,
                "skipped_static": True,
                "should_react": False,
                "app_title": decision.foreground_title,
                "frame_diff": round(img.frame_diff, 2),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            self.record_log({"kind": "proactive", "status": "skipped_static", "app_title": decision.foreground_title, "frame_diff": res["frame_diff"], "elapsed_ms": res["elapsed_ms"]})
            return res

        app_hint = match_app_hint(
            active_hints,
            decision.foreground_process,
            decision.foreground_title,
            decision.foreground_exe_path,
        )
        effective_identity = (
            f"{app_hint.display_name} ({decision.foreground_process})"
            if app_hint and app_hint.display_name and decision.foreground_process
            else (app_hint.display_name if app_hint and app_hint.display_name else decision.foreground_app_identity)
        )

        if use_wow and wow_version and wow_profile is not None:
            pipe = run_wow_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                wow_version=wow_version,
                wow_profile=wow_profile,
                foreground_title=decision.foreground_title,
                effective_identity=effective_identity,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
            )
        else:
            pipe = run_generic_analysis_pipeline(
                self,
                raw_bgr=img.raw_bgr,
                base_jpeg_b64=img.jpeg_b64,
                width=img.width,
                height=img.height,
                process_name=decision.foreground_process,
                foreground_title=decision.foreground_title,
                exe_path=decision.foreground_exe_path,
                effective_identity=effective_identity,
                wow_version=wow_version,
                focus_prompt=app_hint.focus_prompt if app_hint else "",
                extra_tags=app_hint.tags if app_hint else None,
                proactive=True,
                sensitivity=sensitivity,
                vlm_prompts=self.get_active_vlm_prompts(body.get("vlm_prompts")),
                ollama_url=str(body.get("ollama_url") or "") or None,
                model=str(body.get("model") or "") or None,
                atlas_profile=atlas_profile,
            )

        parsed = pipe["parsed"]
        vlm_ms = pipe["vlm_ms"]
        frame_id = pipe["frame_id"]
        vlm_w, vlm_h = pipe["vlm_w"], pipe["vlm_h"]
        wow_roi_slots = pipe["wow_roi_slots"]
        wow_few_shot_count = pipe["few_shot_count"]
        ocr_texts = pipe["ocr_texts"]
        ocr_ms = pipe["ocr_ms"]
        wow_party_info = pipe["wow_party_info"]
        atlas_res = pipe["atlas_res"]

        total_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "proactive [%dms | cap=%.1fms vlm=%.0fms | %dx%d diff=%.1f wow=%s] react=%s app=%r",
            int(total_ms),
            img.capture_ms,
            vlm_ms,
            vlm_w,
            vlm_h,
            img.frame_diff,
            wow_version if use_wow else "-",
            parsed.get("should_react"),
            effective_identity[:40],
        )
        result: dict[str, Any] = {
            "ok": True,
            "should_react": bool(parsed.get("should_react", False)),
            "app_title": decision.foreground_title,
            "app_identity": effective_identity,
            "process_name": decision.foreground_process,
            "visible_evidence": parsed.get("visible_evidence", []),
            "summary": parsed.get("summary", ""),
            "keywords": parsed.get("keywords", []),
            "mood_hint": parsed.get("mood_hint", "caring"),
            "resolution": f"{vlm_w}x{vlm_h}",
            "crop_applied": img.crop_applied,
            "elapsed_ms": round(total_ms, 1),
        }
        if use_wow and wow_version:
            result["wow_version"] = wow_version
            result["wow_state"] = parsed.get("wow_state")
        atlas_log = summarize_atlas_for_log(atlas_res)
        if atlas_log:
            result["game_atlas"] = atlas_log
        log_id = f"lg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        result["log_id"] = log_id
        result["frame_id"] = frame_id
        self.record_log(
            {
                "log_id": log_id,
                "kind": "proactive",
                "status": "react" if result["should_react"] else "quiet",
                "bubble_status": "pending" if (result["should_react"] and result["summary"]) else None,
                "bubble_shown": False if (result["should_react"] and result["summary"]) else None,
                "frame_id": frame_id,
                "wow_version": wow_version if use_wow else None,
                "wow_state": parsed.get("wow_state") if use_wow else None,
                "wow_roi_slots": wow_roi_slots,
                "wow_few_shot_count": wow_few_shot_count,
                "ocr_texts": ocr_texts,
                "ocr_ms": ocr_ms,
                "wow_ocr_texts": ocr_texts if use_wow else {},
                "wow_ocr_ms": ocr_ms if use_wow else 0.0,
                "wow_party_count": int(wow_party_info["count"]) if wow_party_info else -1,
                "game_atlas": atlas_log,
                "sensitivity": sensitivity,
                "app_title": effective_identity or decision.foreground_title,
                "exe_path": decision.foreground_exe_path,
                "hint_matched": app_hint.display_name if app_hint else "",
                "visible_evidence": parsed.get("visible_evidence", []),
                "summary": result["summary"],
                "keywords": result["keywords"],
                "mood_hint": result["mood_hint"],
                "resolution": result["resolution"],
                "crop_applied": img.crop_applied,
                "frame_diff": round(img.frame_diff, 2),
                "elapsed_ms": result["elapsed_ms"],
            }
        )
        return result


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
            if path_only in ("/debug", "/"):
                self._send_html(200, DEBUG_HTML)
                return
            if path_only == "/v1/vision/latest-frame":
                raw = ctx.get_latest_frame_jpeg()
                if not raw:
                    self._send_json(404, {"ok": False, "error": "No frame in RAM yet"})
                    return
                self._send_jpeg(raw)
                return
            if path_only.startswith("/v1/vision/frame/"):
                frame_id = path_only[len("/v1/vision/frame/") :].strip()
                cached = ctx.get_cached_frame(frame_id)
                if not cached:
                    self._send_json(404, {"ok": False, "error": "Frame not found in RAM"})
                    return
                use_raw = "raw=1" in query_str
                self._send_jpeg(cached["raw_jpeg"] if use_raw else cached["composite_jpeg"])
                return
            if path_only == "/v1/vision/wow/telemetry":
                qs = parse_qs(query_str)
                force_ref = "refresh=1" in query_str
                delay_sec = 0.0
                if "delay" in qs and qs["delay"]:
                    try:
                        delay_sec = max(0.0, min(10.0, float(qs["delay"][0])))
                    except ValueError:
                        delay_sec = 0.0
                if delay_sec > 0:
                    time.sleep(delay_sec)
                    force_ref = True
                self._send_json(200, ctx.get_live_wow_telemetry(force_refresh=force_ref))
                return
            if path_only == "/v1/vision/atlas/profiles":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "profiles": ctx.game_atlas.list_profiles_summary(),
                        "profiles_path": str(ctx.game_atlas.profiles_path),
                    },
                )
                return
            if path_only == "/v1/vision/atlas/entries":
                qs = parse_qs(query_str)
                gid = str((qs.get("game_id") or [""])[0]).strip()
                if not gid:
                    profs = ctx.game_atlas.load_profiles()
                    gid = profs[0]["id"] if profs else "nte"
                entries = ctx.game_atlas.load_entities(gid)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "game_id": gid,
                        "count": len(entries),
                        "entries": entries,
                        "atlas_path": str(ctx.game_atlas._entities_path(gid)),
                    },
                )
                return
            if path_only.startswith("/v1/vision/atlas/image/"):
                rest = path_only[len("/v1/vision/atlas/image/") :].strip("/")
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self._send_json(400, {"ok": False, "error": "Invalid image path"})
                    return
                raw = ctx.game_atlas.get_image_bytes(parts[0], parts[1])
                if not raw:
                    self._send_json(404, {"ok": False, "error": "Atlas image not found"})
                    return
                self._send_jpeg(raw)
                return
            if path_only == "/v1/vision/atlas/candidates":
                qs = parse_qs(query_str)
                gid = str((qs.get("game_id") or [""])[0]).strip()
                self._send_json(200, ctx.game_atlas.get_automation_status(gid))
                return
            if path_only.startswith("/v1/vision/atlas/pending-image/"):
                rest = path_only[len("/v1/vision/atlas/pending-image/") :].strip("/")
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self._send_json(400, {"ok": False, "error": "Invalid pending image path"})
                    return
                raw = ctx.game_atlas.get_pending_image_bytes(parts[0], parts[1])
                if not raw:
                    self._send_json(404, {"ok": False, "error": "Pending image not found"})
                    return
                self._send_jpeg(raw)
                return
            if path_only == "/v1/vision/samples":
                qs = parse_qs(query_str)
                gid = str((qs.get("game_id") or [""])[0]).strip()
                self._send_json(200, ctx.game_samples.get_summary(gid))
                return
            if path_only == "/v1/vision/samples/compare-status":
                qs = parse_qs(query_str)
                cid = str((qs.get("compare_id") or [""])[0]).strip()
                self._send_json(200, ctx.game_samples.get_compare_session(cid))
                return
            if path_only.startswith("/v1/vision/samples/image/"):
                sid = path_only[len("/v1/vision/samples/image/") :].strip()
                raw = ctx.game_samples.get_image_bytes(sid, is_draft=False)
                if not raw:
                    self._send_json(404, {"ok": False, "error": "Sample image not found"})
                    return
                self._send_jpeg(raw)
                return
            if path_only.startswith("/v1/vision/samples/draft-image/"):
                did = path_only[len("/v1/vision/samples/draft-image/") :].strip()
                raw = ctx.game_samples.get_image_bytes(did, is_draft=True)
                if not raw:
                    self._send_json(404, {"ok": False, "error": "Draft image not found"})
                    return
                self._send_jpeg(raw)
                return
            if path_only == "/v1/vision/wow/profile":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "profile": ctx.wow_profile.load(),
                        "profile_path": str(ctx.wow_profile.profile_path),
                    },
                )
                return
            if path_only == "/v1/vision/wow/samples":
                samples = ctx.game_samples.list_wow_samples()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "count": len(samples),
                        "samples": samples,
                        "dataset_path": str(ctx.game_samples.dataset_path),
                    },
                )
                return
            if path_only.startswith("/v1/vision/wow/sample-image/"):
                sid = path_only[len("/v1/vision/wow/sample-image/") :].strip()
                raw = ctx.game_samples.get_image_bytes(sid, is_draft=False)
                if not raw:
                    self._send_json(404, {"ok": False, "error": "Sample image not found"})
                    return
                self._send_jpeg(raw)
                return
            if path_only == "/v1/vision/logs":
                self._send_json(200, {"ok": True, "logs": ctx.get_logs(), "counts": ctx.get_log_counts()})
                return
            if path_only == "/v1/vision/stream/status":
                self._send_json(200, ctx.stream_watcher.get_status())
                return
            if path_only == "/v1/vision/stream/last-scout":
                raw = ctx.stream_watcher.get_last_scout_jpeg()
                if not raw:
                    self._send_json(404, {"ok": False, "error": "No Stage-1 scout frame yet"})
                    return
                self._send_jpeg(raw)
                return
            if path_only in ("/health", "/v1/vision/status"):
                status = ctx.vlm.check_status()
                stream_st = ctx.stream_watcher.get_status()
                status["captureBackend"] = ctx.capturer.backend_name
                status["cropMode"] = ctx.settings.capture.crop_mode
                status["wowSamplesCount"] = len(ctx.game_samples.list_wow_samples())
                status["atlasEntitiesCount"] = sum(p.get("entity_count", 0) for p in ctx.game_atlas.list_profiles_summary())
                status["atlasBackend"] = ctx.visual_embedder.backend_name
                status["multiSamplesCount"] = len(ctx.game_samples.list_samples())
                status["multiDraftsCount"] = len(ctx.game_samples.load_drafts())
                status["streamActive"] = stream_st["active"]
                status["streamPipelineMode"] = stream_st["config"].get("pipeline_mode", "single_pass")
                status["streamMode"] = stream_st["config"]["stage1_mode"]
                status["ok"] = True
                self._send_json(200, status)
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

            try:
                if path_only == "/v1/vision/capture":
                    self._send_json(200, ctx.handle_capture(body))
                elif path_only == "/v1/vision/proactive-check":
                    self._send_json(200, ctx.handle_proactive_check(body))
                elif path_only == "/v1/vision/atlas/profile":
                    saved = ctx.game_atlas.save_profile(body)
                    self._send_json(200, {"ok": True, "profile": saved, "profiles": ctx.game_atlas.list_profiles_summary()})
                elif path_only == "/v1/vision/atlas/capture-cal":
                    self._send_json(200, ctx.handle_atlas_capture_cal(body))
                elif path_only == "/v1/vision/atlas/entries":
                    self._send_json(200, ctx.handle_atlas_upsert_entry(body))
                elif path_only == "/v1/vision/atlas/entries/delete":
                    gid = str(body.get("game_id") or "").strip()
                    eid = str(body.get("entity_id") or "").strip()
                    img_name = str(body.get("image_name") or "").strip()
                    deleted = ctx.game_atlas.delete_entity(gid, eid, image_name=img_name)
                    self._send_json(200, {"ok": deleted})
                elif path_only == "/v1/vision/atlas/test-match":
                    self._send_json(200, ctx.handle_atlas_test_match(body))
                elif path_only == "/v1/vision/atlas/trigger-auto-cal":
                    self._send_json(200, ctx.handle_atlas_trigger_auto_cal(body))
                elif path_only in ("/v1/vision/jobs/pop", "/v1/vision/atlas/jobs/pop"):
                    job = ctx.job_broker.pop_next_job()
                    is_game_fg, fg_proc = ctx.stream_watcher.get_game_foreground_state()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "job": job,
                            "isGameForeground": is_game_fg,
                            "foregroundProcess": fg_proc,
                        },
                    )
                elif path_only in ("/v1/vision/jobs/complete", "/v1/vision/atlas/jobs/complete"):
                    jid = str(body.get("job_id") or "").strip()
                    res_obj = body.get("result") if isinstance(body.get("result"), dict) else {}
                    self._send_json(200, ctx.job_broker.complete_job(jid, res_obj))
                elif path_only == "/v1/vision/samples/config":
                    saved_cfg = ctx.game_samples.save_config(body)
                    self._send_json(200, {"ok": True, "config": saved_cfg})
                elif path_only == "/v1/vision/samples/compare-thinking":
                    sid = str(body.get("sample_id") or "").strip()
                    self._send_json(200, ctx.game_samples.queue_thinking_comparison(sid))
                elif path_only == "/v1/vision/samples/save":
                    frame_id = str(body.get("frame_id") or "").strip()
                    cached = ctx.get_cached_frame(frame_id)
                    if not cached:
                        self._send_json(404, {"ok": False, "error": "找不到該快取截圖，請重新截圖"})
                        return
                    raw_bgr = ctx._decode_cached_raw_bgr(cached)
                    gid = str(body.get("game_id") or "general").strip()
                    gname = str(body.get("game_name") or cached.get("app_title") or gid).strip()
                    gt = body.get("ground_truth") if isinstance(body.get("ground_truth"), dict) else {}
                    saved_s = ctx.game_samples.save_sample(
                        game_id=gid,
                        game_name=gname,
                        ground_truth=gt,
                        bgr=raw_bgr,
                        scene_type=str(body.get("scene_type") or "other"),
                        source="manual",
                        pinned=bool(body.get("pinned", True)),
                        note=str(body.get("note") or ""),
                    )
                    self._send_json(200, {"ok": True, "sample": saved_s, "dataset_path": str(ctx.game_samples.dataset_path)})
                elif path_only == "/v1/vision/samples/teacher-now":
                    frame_id = str(body.get("frame_id") or "").strip()
                    cached = ctx.get_cached_frame(frame_id)
                    if not cached:
                        self._send_json(404, {"ok": False, "error": "找不到該快取截圖"})
                        return
                    raw_bgr = ctx._decode_cached_raw_bgr(cached)
                    if raw_bgr is None:
                        self._send_json(400, {"ok": False, "error": "無法解碼截圖"})
                        return
                    gid = str(body.get("game_id") or "general").strip()
                    gname = str(body.get("game_name") or cached.get("app_title") or gid).strip()
                    gt_hints = str(body.get("ground_truth_hints") or "").strip()
                    # Enrich with live GameAtlas background reference ([ACTIVE_CHAR] / [SQUAD]) when available
                    if gid and not gid.startswith("wow") and "[ACTIVE_CHAR]" not in gt_hints and "[SQUAD]" not in gt_hints:
                        try:
                            atlas_now = ctx.game_atlas.analyze_frame(
                                raw_bgr,
                                game_id_override=gid,
                                ocr_worker=ctx.ocr_engine,
                                allow_auto_learn=False,
                            )
                            atlas_blk = str((atlas_now or {}).get("prompt_block") or "").strip()
                            if atlas_blk:
                                gt_hints = f"{atlas_blk}\n{gt_hints}".strip() if gt_hints else atlas_blk
                        except Exception:
                            pass
                    queued = ctx.game_samples.maybe_harvest_frame(
                        game_id=gid,
                        game_name=gname,
                        raw_bgr=raw_bgr,
                        ground_truth_hints=gt_hints,
                        student_draft=str(body.get("student_draft") or ""),
                        manual_hint=str(body.get("manual_hint") or ""),
                        force=True,
                    )
                    self._send_json(200, {"ok": bool(queued), "queued": queued})
                elif path_only == "/v1/vision/samples/relabel":
                    tid = str(body.get("id") or body.get("target_id") or "").strip()
                    is_draft = bool(body.get("is_draft", False))
                    manual_hint = str(body.get("manual_hint") or "")
                    res = ctx.game_samples.relabel_with_teacher(
                        tid,
                        is_draft=is_draft,
                        manual_hint=manual_hint,
                    )
                    self._send_json(200 if res.get("ok") else 400, res)
                elif path_only == "/v1/vision/samples/pin":
                    sid = str(body.get("id") or "").strip()
                    upd = ctx.game_samples.toggle_pin(sid, bool(body.get("pinned", False)))
                    self._send_json(200, {"ok": bool(upd), "sample": upd})
                elif path_only == "/v1/vision/samples/delete":
                    sid = str(body.get("id") or "").strip()
                    self._send_json(200, {"ok": ctx.game_samples.delete_sample(sid)})
                elif path_only == "/v1/vision/samples/drafts/approve":
                    did = str(body.get("draft_id") or "").strip()
                    ov = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
                    self._send_json(200, ctx.game_samples.approve_draft(did, ov))
                elif path_only == "/v1/vision/samples/drafts/dismiss":
                    did = str(body.get("draft_id") or "").strip()
                    self._send_json(200, {"ok": ctx.game_samples.dismiss_draft(did)})
                elif path_only == "/v1/vision/atlas/candidates/approve":
                    gid = str(body.get("game_id") or "").strip()
                    cid = str(body.get("candidate_id") or "").strip()
                    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
                    self._send_json(200, ctx.game_atlas.approve_candidate(gid, cid, overrides))
                elif path_only == "/v1/vision/atlas/candidates/dismiss":
                    gid = str(body.get("game_id") or "").strip()
                    cid = str(body.get("candidate_id") or "").strip()
                    self._send_json(200, {"ok": ctx.game_atlas.dismiss_candidate(gid, cid)})
                elif path_only == "/v1/vision/wow/profile":
                    saved = ctx.wow_profile.save(body)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "profile": saved,
                            "profile_path": str(ctx.wow_profile.profile_path),
                        },
                    )
                elif path_only == "/v1/vision/wow/capture-cal":
                    self._send_json(200, ctx.handle_wow_capture_cal(body))
                elif path_only == "/v1/vision/wow/preview-composite":
                    self._send_json(200, ctx.handle_wow_preview_composite(body))
                elif path_only == "/v1/vision/wow/samples":
                    frame_id = str(body.get("frame_id") or "").strip()
                    cached = ctx.get_cached_frame(frame_id)
                    if not cached:
                        self._send_json(404, {"ok": False, "error": "找不到該快取截圖，請重新截圖"})
                        return
                    wow_ver = "retail" if str(body.get("wow_version") or cached.get("wow_version") or "forever") == "retail" else "forever"
                    gt = body.get("ground_truth") if isinstance(body.get("ground_truth"), dict) else {}
                    pinned = bool(body.get("pinned", True))
                    saved_sample = ctx.game_samples.save_sample(
                        game_id=f"wow-{wow_ver}",
                        game_name="魔獸世界：正式服" if wow_ver == "retail" else "魔獸世界：永恆版",
                        jpeg_bytes=cached["composite_jpeg"],
                        ground_truth=gt,
                        source="manual",
                        pinned=pinned,
                        note=str(body.get("note") or ""),
                    )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "sample": {**saved_sample, "wow_version": wow_ver},
                            "dataset_path": str(ctx.game_samples.dataset_path),
                        },
                    )
                elif path_only == "/v1/vision/wow/samples/pin":
                    sid = str(body.get("id") or "").strip()
                    updated = ctx.game_samples.toggle_pin(sid, bool(body.get("pinned", False)))
                    if not updated:
                        self._send_json(404, {"ok": False, "error": "Sample not found"})
                        return
                    self._send_json(200, {"ok": True, "sample": updated})
                elif path_only == "/v1/vision/wow/samples/delete":
                    sid = str(body.get("id") or "").strip()
                    deleted = ctx.game_samples.delete_sample(sid)
                    self._send_json(200, {"ok": deleted})
                elif path_only == "/v1/vision/stream/config":
                    saved_cfg = ctx.stream_watcher.update_config(body)
                    self._send_json(200, {"ok": True, "config": saved_cfg, "status": ctx.stream_watcher.get_status()})
                elif path_only == "/v1/vision/stream/sync":
                    active = bool(body.get("active", False))
                    overrides = {
                        k: body.get(k)
                        for k in (
                            "sensitivity",
                            "max_width",
                            "max_height",
                            "crop_mode",
                            "privacy_keywords",
                            "app_hints",
                            "vlm_prompts",
                            "ollama_url",
                            "model",
                            "react_cooldown_sec",
                            "paused",
                        )
                        if k in body
                    }
                    st = ctx.stream_watcher.set_runtime_active(active, overrides)
                    self._send_json(200, st)
                elif path_only == "/v1/vision/stream/pause":
                    ctx.stream_watcher.set_paused(bool(body.get("paused", False)))
                    self._send_json(200, ctx.stream_watcher.get_status())
                elif path_only == "/v1/vision/stream/poll":
                    st = ctx.stream_watcher.get_status()
                    ev = ctx.stream_watcher.pop_pending_event()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "active": st["active"],
                            "event": ev,
                        },
                    )
                elif path_only == "/v1/vision/stream/wait":
                    timeout_sec = float(body.get("timeout_sec") or 12.0)
                    active, ev = ctx.stream_watcher.wait_for_event(timeout_sec=timeout_sec)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "active": active,
                            "event": ev,
                        },
                    )
                elif path_only == "/v1/vision/logs/outcome":
                    raw_lat = body.get("latency_ms")
                    lat_val = float(raw_lat) if isinstance(raw_lat, (int, float)) else None
                    out_log_id = str(body.get("log_id") or "")
                    out_status = str(body.get("status") or "")
                    updated = ctx.update_log_bubble_outcome(
                        log_id=out_log_id,
                        frame_id=str(body.get("frame_id") or ""),
                        status=out_status,
                        reason=str(body.get("reason") or ""),
                        reply=str(body.get("reply") or ""),
                        model_used=str(body.get("model_used") or ""),
                        latency_ms=lat_val,
                        reaction_id=str(body.get("reaction_id") or ""),
                    )
                    cooldown_adjusted = False
                    if updated and out_status.strip().lower() == "ai_quiet":
                        cooldown_adjusted = ctx.stream_watcher.on_bubble_outcome(
                            log_id=out_log_id,
                            status=out_status,
                        )
                    self._send_json(200, {"ok": True, "updated": updated, "cooldown_adjusted": cooldown_adjusted})
                elif path_only == "/v1/vision/stream/test-once":
                    force_s2 = bool(body.get("force_stage2", False))
                    res = ctx.stream_watcher.run_single_tick(force_scout=True, force_stage2=force_s2)
                    self._send_json(200, res)
                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})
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
