"""Core persistence, config I/O, legacy WoW migration, draft storage, and image/embedding cache mixin.

Public API: _SamplesCoreMixin (composed into GameSampleStore by vision.game_samples).
Invariant: All sample files live outside the repo under the configured workspace root.
"""
from __future__ import annotations

import base64
import json
import logging
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.samples.config import (
    _extract_scene_embedding,
    _slug_game,
    get_default_flywheel_config,
    sanitize_flywheel_config,
)
from vision.visual_embedder import DinoV2OnnxEmbedder

logger = logging.getLogger("vision.game_samples")


class _SamplesCoreMixin:
    def __init__(
        self,
        workspace_dir: Path,
        *,
        neural_embedder: DinoV2OnnxEmbedder | None = None,
    ) -> None:
        self.workspace_dir = workspace_dir
        self.samples_dir = workspace_dir / "game_samples"
        self.images_dir = self.samples_dir / "images"
        self.draft_images_dir = self.samples_dir / "draft_images"
        self.config_path = self.samples_dir / "flywheel_config.json"
        self.samples_path = self.samples_dir / "samples.json"
        self.drafts_path = self.samples_dir / "drafts.json"
        self.dataset_path = self.samples_dir / "lora_dataset.jsonl"

        self.neural_embedder = neural_embedder
        self._lock = threading.RLock()
        self._cfg_mtime: float = -1.0
        self._cfg_cache: dict[str, Any] = get_default_flywheel_config()
        self._samples_mtime: float = -1.0
        self._samples_cache: list[dict[str, Any]] = []
        self._emb_cache: dict[str, tuple[float, np.ndarray]] = {}

        # Flywheel background queue & throttles
        self._pending_jobs: deque[dict[str, Any]] = deque(maxlen=16)
        self._inflight_jobs: dict[str, dict[str, Any]] = {}
        self._compare_sessions: dict[str, dict[str, Any]] = {}
        self._recent_scene_embs: dict[str, deque[np.ndarray]] = {}
        self._last_harvest_at: dict[str, float] = {}
        self._daily_teacher_count: tuple[str, int] = ("", 0)
        self._events: deque[dict[str, Any]] = deque(maxlen=30)

        self.load_config(force=True)
        self._load_samples(force=True)
        self._migrate_legacy_wow_samples_if_needed()

    def _migrate_legacy_wow_samples_if_needed(self) -> None:
        """One-time seamless import of any legacy wow_golden_samples/ entries into unified GameSampleStore."""
        legacy_dir = self.workspace_dir / "wow_golden_samples"
        legacy_idx = legacy_dir / "samples.json"
        if not legacy_idx.exists():
            return
        try:
            raw = json.loads(legacy_idx.read_text(encoding="utf-8"))
            if not isinstance(raw, list) or not raw:
                return
            with self._lock:
                existing_ids = {str(s.get("id") or "") for s in self._load_samples(force=True)}
                migrated = 0
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    sid = str(item.get("id") or "").strip()
                    if not sid or sid in existing_ids:
                        continue
                    img_file = str(item.get("image_file") or "")
                    img_path = legacy_dir / Path(img_file).name if img_file else None
                    if img_path is None or not img_path.exists():
                        continue
                    ver = "retail" if item.get("wow_version") == "retail" else "forever"
                    gid = f"wow-{ver}"
                    gname = "魔獸世界：正式服" if ver == "retail" else "魔獸世界：永恆版"
                    self.save_sample(
                        game_id=gid,
                        game_name=gname,
                        ground_truth=item.get("ground_truth") if isinstance(item.get("ground_truth"), dict) else {},
                        jpeg_bytes=img_path.read_bytes(),
                        scene_type="other",
                        source="legacy_wow",
                        pinned=bool(item.get("pinned", True)),
                        note=str(item.get("note") or ""),
                        sample_id=sid,
                    )
                    existing_ids.add(sid)
                    migrated += 1
                if migrated:
                    logger.info("Migrated %d legacy WoW golden sample(s) into unified GameSampleStore", migrated)
        except Exception as exc:
            logger.warning("Legacy WoW sample migration skipped: %s", exc)

    def load_config(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            try:
                if not self.config_path.exists():
                    self.samples_dir.mkdir(parents=True, exist_ok=True)
                    default_cfg = get_default_flywheel_config()
                    self.config_path.write_text(
                        json.dumps(default_cfg, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    self._cfg_cache = default_cfg
                    self._cfg_mtime = self.config_path.stat().st_mtime
                    return dict(self._cfg_cache)
                mtime = self.config_path.stat().st_mtime
                if not force and mtime == self._cfg_mtime:
                    return dict(self._cfg_cache)
                parsed = json.loads(self.config_path.read_text(encoding="utf-8"))
                self._cfg_cache = sanitize_flywheel_config(parsed)
                self._cfg_mtime = mtime
                return dict(self._cfg_cache)
            except Exception as exc:
                logger.warning("Failed to load flywheel_config.json: %s", exc)
                return dict(self._cfg_cache)

    def save_config(self, raw_cfg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            merged = {**self.load_config(), **(raw_cfg if isinstance(raw_cfg, dict) else {})}
            cleaned = sanitize_flywheel_config(merged)
            self.samples_dir.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(
                json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            self._cfg_cache = cleaned
            try:
                self._cfg_mtime = self.config_path.stat().st_mtime
            except OSError:
                self._cfg_mtime = time.time()
            return dict(cleaned)

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _get_daily_teacher_used(self) -> int:
        day, cnt = self._daily_teacher_count
        return cnt if day == self._today() else 0

    def _bump_daily_teacher_used(self) -> int:
        today = self._today()
        day, cnt = self._daily_teacher_count
        nxt = (cnt + 1) if day == today else 1
        self._daily_teacher_count = (today, nxt)
        return nxt

    def _record_event(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._events.appendleft({"ts": time.strftime("%H:%M:%S"), **payload})

    def _load_samples(self, force: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            if not self.samples_path.exists():
                self._samples_cache = []
                self._samples_mtime = -1.0
                return []
            try:
                mtime = self.samples_path.stat().st_mtime
                if not force and mtime == self._samples_mtime:
                    return [dict(s) for s in self._samples_cache]
                raw = json.loads(self.samples_path.read_text(encoding="utf-8"))
                items = raw if isinstance(raw, list) else (raw.get("samples") if isinstance(raw, dict) else [])
                self._samples_cache = [s for s in items if isinstance(s, dict) and s.get("id")]
                self._samples_mtime = mtime
                return [dict(s) for s in self._samples_cache]
            except Exception as exc:
                logger.warning("Failed to load multi-game samples: %s", exc)
                return [dict(s) for s in self._samples_cache]

    def _persist_samples(self) -> None:
        with self._lock:
            self.samples_dir.mkdir(parents=True, exist_ok=True)
            self.samples_path.write_text(
                json.dumps(self._samples_cache, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            try:
                self._samples_mtime = self.samples_path.stat().st_mtime
            except OSError:
                self._samples_mtime = time.time()
            self._export_lora_jsonl()

    def _export_lora_jsonl(self) -> None:
        """Export all verified multi-game samples into LLaMA-Factory / Unsloth ShareGPT Vision LoRA JSONL."""
        lines: list[str] = []
        for s in self._samples_cache:
            img_file = str(s.get("image_file") or "")
            img_path = self.images_dir / Path(img_file).name
            if not img_file or not img_path.exists():
                continue
            gid = str(s.get("game_id") or "general")
            gname = str(s.get("game_name") or gid)
            is_wow = gid.startswith("wow")
            gt = s.get("ground_truth") or {}
            gt_hints = str(s.get("ground_truth_hints") or "").strip()

            if is_wow:
                user_prompt = (
                    f"<image>\nAnalyze this World of Warcraft ({gid}) frame and output strict JSON "
                    "(including `visual_scene` describing concrete 3D world/UI details)."
                )
            else:
                user_prompt = (
                    f"<image>\nAnalyze this {gname} gameplay screen and output strict Traditional Chinese JSON "
                    "(visible_evidence, summary, keywords, mood_hint)."
                )
            if gt_hints:
                user_prompt += f"\nContext hints: {gt_hints[:900]}"

            record = {
                "id": s["id"],
                "game_id": gid,
                "game_name": gname,
                "scene_type": s.get("scene_type", "other"),
                "images": [str(img_path)],
                "messages": [
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": json.dumps(gt, ensure_ascii=False)},
                ],
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        self.dataset_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    def list_samples(self, game_id: str = "") -> list[dict[str, Any]]:
        items = self._load_samples()
        if game_id and game_id != "all":
            gid = _slug_game(game_id)
            items = [s for s in items if s.get("game_id") == gid]
        return list(reversed(items))

    def load_drafts(self, game_id: str = "") -> list[dict[str, Any]]:
        with self._lock:
            if not self.drafts_path.exists():
                return []
            try:
                raw = json.loads(self.drafts_path.read_text(encoding="utf-8"))
                items = raw if isinstance(raw, list) else (raw.get("drafts") if isinstance(raw, dict) else [])
                cleaned = [dict(d) for d in items if isinstance(d, dict) and d.get("id")]
            except Exception:
                return []
        if game_id and game_id != "all":
            gid = _slug_game(game_id)
            cleaned = [d for d in cleaned if d.get("game_id") == gid]
        return list(reversed(cleaned))

    def _save_drafts(self, drafts: list[dict[str, Any]]) -> None:
        with self._lock:
            self.samples_dir.mkdir(parents=True, exist_ok=True)
            self.drafts_path.write_text(
                json.dumps(drafts[-60:], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    def get_image_bytes(self, sample_id: str, *, is_draft: bool = False) -> bytes | None:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "")
        if not safe_id:
            return None
        folder = self.draft_images_dir if is_draft else self.images_dir
        p = folder / f"{safe_id}.jpg"
        if p.exists() and p.is_file():
            try:
                return p.read_bytes()
            except OSError:
                return None
        return None

    def _encode_sample_jpeg(self, bgr: np.ndarray, *, max_w: int = 1024, quality: int = 84) -> bytes:
        h, w = bgr.shape[:2]
        if w > max_w:
            nh = max(64, int(round(h * (max_w / float(w)))))
            bgr = cv2.resize(bgr, (max_w, nh), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            raise ValueError("Failed to encode sample JPEG")
        return buf.tobytes()

    def _get_cached_sample_emb(self, img_path: Path) -> np.ndarray | None:
        key = str(img_path)
        try:
            mtime = img_path.stat().st_mtime
        except OSError:
            return None
        with self._lock:
            cached = self._emb_cache.get(key)
            if cached is not None and cached[0] == mtime:
                return cached[1]
        bgr = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return None
        emb = _extract_scene_embedding(bgr, self.neural_embedder)
        if emb is None:
            return None
        with self._lock:
            self._emb_cache[key] = (mtime, emb)
        return emb
