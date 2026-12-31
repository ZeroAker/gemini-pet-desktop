"""Teacher-model harvesting, relabeling, and thinking-comparison queue mixin for GameSampleStore.

Public API: _FlywheelHarvestMixin (composed into GameSampleStore by vision.game_samples).
Invariant: Enforces daily teacher caps, redacts hints, and submits jobs via the injected job_broker.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text
from vision.samples.config import _extract_scene_embedding, _slug_game

logger = logging.getLogger("vision.game_samples")


class _FlywheelHarvestMixin:
    def maybe_harvest_frame(
        self,
        *,
        game_id: str,
        game_name: str,
        raw_bgr: np.ndarray,
        ground_truth_hints: str = "",
        student_draft: str = "",
        manual_hint: str = "",
        force: bool = False,
    ) -> dict[str, Any] | None:
        """Diversity-filtered background frame harvester -> queues Teacher distillation job."""
        cfg = self.load_config()
        if not force and (not cfg.get("auto_harvest_enabled", True) or not cfg.get("auto_teacher_label", True)):
            return None
        if raw_bgr is None or not is_informative_crop(raw_bgr):
            return None

        gid = _slug_game(game_id)
        now = time.time()
        with self._lock:
            if not force:
                if (now - self._last_harvest_at.get(gid, 0.0)) < float(cfg.get("harvest_interval_sec", 45)):
                    return None
                cap = int(cfg.get("daily_teacher_cap", 40))
                if cap > 0 and self._get_daily_teacher_used() >= cap:
                    return None
                if len(self._pending_jobs) >= 6:
                    return None

        emb = _extract_scene_embedding(raw_bgr, self.neural_embedder)
        div_th = float(cfg.get("diversity_sim_threshold", 0.88))
        if not force and emb is not None:
            # Skip if visually too similar to recently harvested OR already saved samples of same game
            with self._lock:
                recent_bucket = list(self._recent_scene_embs.get(gid, ()))
            for prev_emb in recent_bucket:
                if float(np.dot(emb, prev_emb)) >= div_th:
                    return None
            for s in self._load_samples():
                if s.get("game_id") != gid:
                    continue
                p = self.images_dir / Path(str(s.get("image_file") or "")).name
                semb = self._get_cached_sample_emb(p)
                if semb is not None and float(np.dot(emb, semb)) >= div_th:
                    return None

        enc_bytes = self._encode_sample_jpeg(raw_bgr, max_w=1024, quality=82)
        img_b64 = base64.b64encode(enc_bytes).decode("ascii")
        job_id = f"job_lbl_{uuid.uuid4().hex[:8]}"
        is_wow = gid.startswith("wow")
        thinking_level = str(cfg.get("teacher_thinking_level") or "MEDIUM").upper()
        if thinking_level not in VALID_THINKING_LEVELS:
            thinking_level = "MEDIUM"

        clean_manual = redact_sensitive_text(str(manual_hint or "")).strip()[:600]
        with self._lock:
            self._last_harvest_at[gid] = now
            self._bump_daily_teacher_used()
            if emb is not None:
                self._recent_scene_embs.setdefault(gid, deque(maxlen=60)).append(emb)
            self._pending_jobs.append(
                {
                    "job_id": job_id,
                    "type": "teacher_label",
                    "game_id": gid,
                    "game_name": str(game_name or gid)[:80],
                    "is_wow": is_wow,
                    "image_base64": img_b64,
                    "ground_truth_hints": str(ground_truth_hints or "")[:1500],
                    "student_draft": str(student_draft or "")[:650],
                    "manual_hint": clean_manual,
                    "thinking_level": thinking_level,
                    "_bgr": raw_bgr.copy(),
                }
            )
        hint_tag = f"（含人工補充：{clean_manual[:24]}）" if clean_manual else ""
        self._record_event(
            {
                "game_id": gid,
                "status": "queued",
                "detail": f"📸 已採集多樣化畫面（{game_name}），排入雲端 Teacher [{thinking_level}] 標註{hint_tag}...",
            }
        )
        return {"job_id": job_id, "game_id": gid, "thinking_level": thinking_level}

    def relabel_with_teacher(
        self,
        target_id: str,
        *,
        is_draft: bool = False,
        manual_hint: str = "",
    ) -> dict[str, Any]:
        """Re-queue an existing draft or saved sample for Teacher re-annotation with an optional human supplement."""
        tid = re.sub(r"[^a-zA-Z0-9_-]", "", str(target_id or ""))
        if not tid:
            return {"ok": False, "error": "缺少 target_id"}
        clean_manual = redact_sensitive_text(str(manual_hint or "")).strip()[:600]
        target: dict[str, Any] | None = None
        if is_draft:
            for d in self.load_drafts():
                if d.get("id") == tid:
                    target = d
                    break
        else:
            for s in self._load_samples(force=True):
                if s.get("id") == tid:
                    target = s
                    break
        if not target:
            return {"ok": False, "error": "找不到對應的草稿或標準範例"}

        img_bytes = self.get_image_bytes(tid, is_draft=is_draft)
        if not img_bytes:
            return {"ok": False, "error": "找不到對應截圖檔案"}
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        raw_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if raw_bgr is None or raw_bgr.size == 0:
            return {"ok": False, "error": "無法解碼截圖"}

        cfg = self.load_config()
        thinking_level = str(cfg.get("teacher_thinking_level") or "MEDIUM").upper()
        if thinking_level not in VALID_THINKING_LEVELS:
            thinking_level = "MEDIUM"

        gid = str(target.get("game_id") or "general")
        gname = str(target.get("game_name") or gid)
        is_wow = gid.startswith("wow")
        img_b64 = base64.b64encode(img_bytes).decode("ascii")
        hints = str(target.get("ground_truth_hints") or "")[:1500]
        prev_draft = str(target.get("student_draft") or (target.get("ground_truth") or {}).get("summary") or "")[:650]
        job_id = f"job_lbl_re_{uuid.uuid4().hex[:8]}"

        with self._lock:
            self._bump_daily_teacher_used()
            self._pending_jobs.append(
                {
                    "job_id": job_id,
                    "type": "teacher_label",
                    "game_id": gid,
                    "game_name": gname[:80],
                    "is_wow": is_wow,
                    "image_base64": img_b64,
                    "ground_truth_hints": hints,
                    "student_draft": prev_draft,
                    "manual_hint": clean_manual,
                    "thinking_level": thinking_level,
                    "_bgr": raw_bgr,
                    "_replace_sample_id": "" if is_draft else tid,
                    "_replace_pinned": False if is_draft else bool(target.get("pinned", False)),
                    "_replace_draft_id": tid if is_draft else "",
                }
            )
        hint_tag = f"（補充：{clean_manual[:28]}）" if clean_manual else ""
        self._record_event(
            {
                "game_id": gid,
                "status": "queued",
                "detail": f"🔁 已排入人工補充重標 [{gname} / {tid}] [{thinking_level}]{hint_tag}",
            }
        )
        return {"ok": True, "job_id": job_id, "target_id": tid, "thinking_level": thinking_level}

    def queue_thinking_comparison(self, sample_id: str) -> dict[str, Any]:
        """Queue LOW, MEDIUM, and HIGH Teacher evaluations on the exact same saved sample for side-by-side comparison."""
        sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(sample_id or ""))
        if not sid:
            return {"ok": False, "error": "缺少 sample_id"}
        target = None
        for s in self._load_samples(force=True):
            if s.get("id") == sid:
                target = s
                break
        if not target:
            return {"ok": False, "error": "找不到該標準範例"}
        img_bytes = self.get_image_bytes(sid, is_draft=False)
        if not img_bytes:
            return {"ok": False, "error": "找不到該範例對應截圖"}

        gid = str(target.get("game_id") or "general")
        gname = str(target.get("game_name") or gid)
        is_wow = gid.startswith("wow")
        img_b64 = base64.b64encode(img_bytes).decode("ascii")
        hints = str(target.get("ground_truth_hints") or "")[:1500]
        cmp_id = f"cmp_{uuid.uuid4().hex[:8]}"

        session = {
            "compare_id": cmp_id,
            "sample_id": sid,
            "game_id": gid,
            "game_name": gname,
            "created_at": time.strftime("%H:%M:%S"),
            "results": {
                "LOW": {"status": "queued"},
                "MEDIUM": {"status": "queued"},
                "HIGH": {"status": "queued"},
            },
        }
        with self._lock:
            # Keep last 8 comparison sessions in RAM
            if len(self._compare_sessions) >= 8:
                oldest_key = next(iter(self._compare_sessions))
                self._compare_sessions.pop(oldest_key, None)
            self._compare_sessions[cmp_id] = session
            for lvl in VALID_THINKING_LEVELS:
                self._pending_jobs.append(
                    {
                        "job_id": f"job_lbl_cmp_{lvl.lower()}_{uuid.uuid4().hex[:6]}",
                        "type": "teacher_label",
                        "game_id": gid,
                        "game_name": gname,
                        "is_wow": is_wow,
                        "image_base64": img_b64,
                        "ground_truth_hints": hints,
                        "student_draft": "",
                        "manual_hint": str(target.get("manual_hint") or "")[:600],
                        "thinking_level": lvl,
                        "_compare_id": cmp_id,
                        "_compare_level": lvl,
                    }
                )
        self._record_event(
            {
                "game_id": gid,
                "status": "queued",
                "detail": f"🔬 已排入 Thinking Level 對比測試 [{gname} / {sid}] (LOW / MEDIUM / HIGH)",
            }
        )
        return {"ok": True, "compare_id": cmp_id, "session": session}

    def get_compare_session(self, compare_id: str = "") -> dict[str, Any]:
        with self._lock:
            if compare_id and compare_id in self._compare_sessions:
                return {"ok": True, "session": self._compare_sessions[compare_id]}
            if self._compare_sessions:
                last_key = list(self._compare_sessions.keys())[-1]
                return {"ok": True, "session": self._compare_sessions[last_key]}
            return {"ok": True, "session": None}
