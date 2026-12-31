"""Sample CRUD and dynamic / WoW few-shot retrieval mixin for GameSampleStore.

Public API: _SamplesCrudMixin (composed into GameSampleStore by vision.game_samples).
Invariant: Preserves pinned priority, WoW keyword guarantees, and LoRA JSONL re-export on mutations.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text
from vision.samples.config import (
    _ensure_wow_sample_keywords,
    _extract_scene_embedding,
    _slug_game,
    sanitize_generic_label,
)
from vision.wow_vision import sanitize_wow_structured_state

logger = logging.getLogger("vision.game_samples")


class _SamplesCrudMixin:
    def list_wow_samples(self) -> list[dict[str, Any]]:
        """List unified WoW samples with backward-compatible wow_version field."""
        out: list[dict[str, Any]] = []
        for s in self.list_samples():
            gid = str(s.get("game_id") or "")
            if not gid.startswith("wow"):
                continue
            ver = "retail" if "retail" in gid else "forever"
            out.append({**s, "wow_version": ver})
        return out

    def select_wow_few_shot(self, wow_version: str, max_count: int = 2) -> list[dict[str, Any]]:
        """Select pinned/recent WoW few-shot samples from the unified store."""
        if max_count <= 0:
            return []
        ver = "retail" if wow_version == "retail" else "forever"
        all_wow = list(reversed(self.list_wow_samples()))  # oldest -> newest
        same_ver = [s for s in all_wow if s.get("wow_version") == ver]
        pool = same_ver if same_ver else all_wow
        if not pool:
            return []
        pinned = [s for s in reversed(pool) if s.get("pinned")]
        unpinned = [s for s in reversed(pool) if not s.get("pinned")]
        ordered = (pinned + unpinned)[:max_count]

        results: list[dict[str, Any]] = []
        for s in ordered:
            img_path = self.images_dir / Path(str(s.get("image_file") or "")).name
            if not img_path.exists():
                continue
            try:
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                results.append(
                    {
                        "id": s["id"],
                        "wow_version": s.get("wow_version", ver),
                        "image_b64": b64,
                        "ground_truth": sanitize_wow_structured_state(s.get("ground_truth")),
                    }
                )
            except OSError:
                continue
        return results

    def save_sample(
        self,
        *,
        game_id: str,
        game_name: str,
        ground_truth: dict[str, Any],
        bgr: np.ndarray | None = None,
        jpeg_bytes: bytes | None = None,
        scene_type: str = "other",
        source: str = "manual",
        pinned: bool = False,
        note: str = "",
        ground_truth_hints: str = "",
        manual_hint: str = "",
        sample_id: str = "",
        thinking_level: str = "",
        model_used: str = "",
        teacher_ms: int = 0,
    ) -> dict[str, Any]:
        gid = _slug_game(game_id)
        is_wow = gid.startswith("wow")
        gt = _ensure_wow_sample_keywords(sanitize_wow_structured_state(ground_truth), gid) if is_wow else sanitize_generic_label(ground_truth)
        st = str(scene_type or "other").strip().lower()
        if st not in VALID_SCENE_TYPES:
            st = "other"

        if bgr is None and jpeg_bytes is not None:
            arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0:
            raise ValueError("Missing valid image for sample")

        enc_bytes = self._encode_sample_jpeg(bgr, max_w=1024, quality=84)
        sid = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "") or f"smp_{gid}_{int(time.time())}_{uuid.uuid4().hex[:5]}"
        img_name = f"{sid}.jpg"

        with self._lock:
            self._load_samples(force=True)
            self.images_dir.mkdir(parents=True, exist_ok=True)
            img_path = self.images_dir / img_name
            img_path.write_bytes(enc_bytes)

            entry: dict[str, Any] = {
                "id": sid,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "game_id": gid,
                "game_name": redact_sensitive_text(str(game_name or gid)).strip()[:80],
                "scene_type": st,
                "source": source,
                "pinned": bool(pinned),
                "note": redact_sensitive_text(str(note or "")).strip()[:160],
                "ground_truth_hints": redact_sensitive_text(str(ground_truth_hints or "")).strip()[:1200],
                "image_file": img_name,
                "ground_truth": gt,
            }
            clean_manual = redact_sensitive_text(str(manual_hint or "")).strip()[:600]
            if clean_manual:
                entry["manual_hint"] = clean_manual
            if thinking_level:
                entry["thinking_level"] = str(thinking_level).upper()
            if model_used:
                entry["model_used"] = str(model_used)[:64]
            if teacher_ms > 0:
                entry["teacher_ms"] = int(teacher_ms)
            replaced = False
            for idx, ex in enumerate(self._samples_cache):
                if ex.get("id") == sid:
                    self._samples_cache[idx] = entry
                    replaced = True
                    break
            if not replaced:
                self._samples_cache.append(entry)
            self._persist_samples()
            # Pre-cache embedding for immediate dynamic Few-Shot availability
            emb = _extract_scene_embedding(bgr, self.neural_embedder)
            if emb is not None:
                try:
                    self._emb_cache[str(img_path)] = (img_path.stat().st_mtime, emb)
                except OSError:
                    pass
                bucket = self._recent_scene_embs.setdefault(gid, deque(maxlen=60))
                bucket.append(emb)
            return dict(entry)

    def toggle_pin(self, sample_id: str, pinned: bool) -> dict[str, Any] | None:
        with self._lock:
            self._load_samples(force=True)
            for s in self._samples_cache:
                if s.get("id") == sample_id:
                    s["pinned"] = bool(pinned)
                    self._persist_samples()
                    return dict(s)
        return None

    def delete_sample(self, sample_id: str) -> bool:
        with self._lock:
            self._load_samples(force=True)
            kept: list[dict[str, Any]] = []
            found = None
            for s in self._samples_cache:
                if s.get("id") == sample_id:
                    found = s
                else:
                    kept.append(s)
            if found is None:
                return False
            p = self.images_dir / Path(str(found.get("image_file") or "")).name
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
            self._samples_cache = kept
            self._persist_samples()
            return True

    def select_dynamic_few_shot(
        self,
        game_id: str,
        query_bgr: np.ndarray | None,
        *,
        max_count: int | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve top-K visually closest verified samples for this game using DINOv2 scene embeddings."""
        cfg = self.load_config()
        if not cfg.get("use_dynamic_few_shot", True):
            return []
        limit = int(cfg.get("max_few_shot", 1)) if max_count is None else int(max_count)
        if limit <= 0:
            return []

        gid = _slug_game(game_id)
        pool = [s for s in self._load_samples() if s.get("game_id") == gid]
        if not pool:
            return []

        query_emb = _extract_scene_embedding(query_bgr, self.neural_embedder) if query_bgr is not None else None
        scored: list[tuple[float, dict[str, Any], Path]] = []
        for s in pool:
            p = self.images_dir / Path(str(s.get("image_file") or "")).name
            if not p.exists():
                continue
            sim = 0.5
            if query_emb is not None:
                semb = self._get_cached_sample_emb(p)
                if semb is not None:
                    sim = max(0.0, float(np.dot(query_emb, semb)))
            bonus = 0.08 if s.get("pinned") else 0.0
            scored.append((sim + bonus, s, p))

        scored.sort(key=lambda x: x[0], reverse=True)
        out: list[dict[str, Any]] = []
        for sim_val, s, p in scored[:limit]:
            bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            # Compact 512px reference image keeps local VLM Few-Shot token budget fast!
            small_bytes = self._encode_sample_jpeg(bgr, max_w=512, quality=76)
            out.append(
                {
                    "id": s["id"],
                    "game_id": gid,
                    "similarity": round(sim_val, 3),
                    "image_b64": base64.b64encode(small_bytes).decode("ascii"),
                    "ground_truth": s.get("ground_truth") or {},
                }
            )
        return out
