"""Game Atlas initialization, profile/entity CRUD, and image persistence mixin.

Public API: _AtlasCrudMixin (composed into GameAtlasStore by vision.game_atlas).
Invariant: Keeps all atlas images and JSON files outside the repo under workspace_dir.
"""
from __future__ import annotations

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

from vision.atlas.config import (
    MAX_AUTO_IMAGES_PER_ENTITY,
    SKIN_DEDUPE_SIM_THRESHOLD,
    _normalize_proc,
    _slugify_game_id,
    get_default_game_profiles,
    sanitize_atlas_entity,
    sanitize_game_profile,
)
from vision.visual_embedder import (
    DinoV2OnnxEmbedder,
    compare_visual_features,
    extract_visual_features,
)

logger = logging.getLogger("vision.game_atlas")


class _AtlasCrudMixin:
    def __init__(self, workspace_dir: Path, *, neural_embedder: DinoV2OnnxEmbedder | None = None) -> None:
        self.workspace_dir = workspace_dir
        self.atlas_root = workspace_dir / "game_atlas"
        self.profiles_path = self.atlas_root / "profiles.json"
        self._lock = threading.RLock()
        self._profiles_mtime: float = -1.0
        self._profiles_cache: list[dict[str, Any]] = get_default_game_profiles()
        self._entities_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._feat_cache: dict[str, tuple[float, dict[str, np.ndarray]]] = {}
        self.neural_embedder = (
            neural_embedder
            if neural_embedder is not None
            else DinoV2OnnxEmbedder(workspace_dir / "models" / "dinov2_small.onnx")
        )
        # Automation queues & safeguards (Auto-ROI + Auto-Discovery + 1A/2A Auto-Enroll)
        self._pending_jobs: deque[dict[str, Any]] = deque(maxlen=12)
        self._inflight_jobs: dict[str, dict[str, Any]] = {}
        self._seen_unknowns: dict[str, deque[dict[str, np.ndarray]]] = {}
        self._seen_boss_texts: dict[str, set[str]] = {}
        self._slot_stability: dict[tuple[str, str], dict[str, Any]] = {}
        self._bg_roi_thumbs: dict[tuple[str, str], tuple[np.ndarray, dict[str, Any]]] = {}
        self._last_auto_cal_at: dict[str, float] = {}
        self._last_auto_id_at: dict[str, float] = {}
        self._daily_cloud_counts: dict[str, tuple[str, int]] = {}
        self._auto_events: deque[dict[str, Any]] = deque(maxlen=30)
        self.load_profiles(force=True)

    def _game_dir(self, game_id: str) -> Path:
        return self.atlas_root / _slugify_game_id(game_id)

    def _entities_path(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "atlas.json"

    def _images_dir(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "images"

    def _pending_path(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "pending.json"

    def _pending_images_dir(self, game_id: str) -> Path:
        return self._game_dir(game_id) / "pending_images"

    def load_profiles(self, force: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            try:
                if not self.profiles_path.exists():
                    self.atlas_root.mkdir(parents=True, exist_ok=True)
                    defaults = get_default_game_profiles()
                    self.profiles_path.write_text(
                        json.dumps({"profiles": defaults}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    self._profiles_cache = defaults
                    self._profiles_mtime = self.profiles_path.stat().st_mtime
                    return [dict(p) for p in self._profiles_cache]

                mtime = self.profiles_path.stat().st_mtime
                if not force and mtime == self._profiles_mtime:
                    return [dict(p) for p in self._profiles_cache]

                raw = json.loads(self.profiles_path.read_text(encoding="utf-8"))
                items = raw.get("profiles") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                cleaned: list[dict[str, Any]] = []
                seen: set[str] = set()
                for item in items:
                    p = sanitize_game_profile(item)
                    if p and p["id"] not in seen:
                        seen.add(p["id"])
                        cleaned.append(p)
                if not cleaned:
                    cleaned = get_default_game_profiles()
                self._profiles_cache = cleaned
                self._profiles_mtime = mtime
                return [dict(p) for p in self._profiles_cache]
            except Exception as exc:
                logger.warning("Failed to load game atlas profiles: %s", exc)
                return [dict(p) for p in self._profiles_cache]

    def save_profile(self, raw_profile: dict[str, Any]) -> dict[str, Any]:
        cleaned = sanitize_game_profile(raw_profile)
        if cleaned is None:
            raise ValueError("Invalid game profile payload")
        profiles = self.load_profiles()
        replaced = False
        for i, p in enumerate(profiles):
            if p["id"] == cleaned["id"]:
                profiles[i] = cleaned
                replaced = True
                break
        if not replaced:
            profiles.append(cleaned)
        with self._lock:
            self.atlas_root.mkdir(parents=True, exist_ok=True)
            self.profiles_path.write_text(
                json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            self._profiles_cache = profiles
            try:
                self._profiles_mtime = self.profiles_path.stat().st_mtime
            except OSError:
                self._profiles_mtime = time.time()
        return dict(cleaned)

    def get_profile(self, game_id: str) -> dict[str, Any] | None:
        gid = _slugify_game_id(game_id)
        for p in self.load_profiles():
            if p["id"] == gid:
                return p
        return None

    def match_profile(
        self,
        process_name: str,
        window_title: str = "",
        exe_path: str = "",
    ) -> dict[str, Any] | None:
        proc_raw = str(process_name or "").strip().lower()
        proc_norm = _normalize_proc(proc_raw)
        title_low = str(window_title or "").strip().lower()
        path_low = str(exe_path or "").strip().lower().replace("/", "\\")

        for prof in self.load_profiles():
            if not prof.get("enabled", True):
                continue
            procs = prof.get("match_process") or []
            titles = prof.get("match_title") or []
            if not procs and not titles:
                continue
            proc_hit = any(
                (p == proc_raw or _normalize_proc(p) == proc_norm or (p and p in path_low))
                for p in procs
                if p
            ) if proc_raw else False
            title_hit = any(t in title_low for t in titles if t) if title_low else False
            if proc_hit or (not procs and title_hit) or (procs and title_hit and not proc_raw):
                return prof
        return None

    def load_entities(self, game_id: str, force: bool = False) -> list[dict[str, Any]]:
        gid = _slugify_game_id(game_id)
        path = self._entities_path(gid)
        with self._lock:
            try:
                if not path.exists():
                    return []
                mtime = path.stat().st_mtime
                cached = self._entities_cache.get(gid)
                if not force and cached is not None and cached[0] == mtime:
                    return [dict(e) for e in cached[1]]
                raw = json.loads(path.read_text(encoding="utf-8"))
                items = raw.get("entities") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                cleaned: list[dict[str, Any]] = []
                for item in items:
                    ent = sanitize_atlas_entity(item)
                    if ent:
                        cleaned.append(ent)
                self._entities_cache[gid] = (mtime, cleaned)
                return [dict(e) for e in cleaned]
            except Exception as exc:
                logger.warning("Failed to load atlas entities for %s: %s", gid, exc)
                cached = self._entities_cache.get(gid)
                return [dict(e) for e in cached[1]] if cached else []

    def _write_entities(self, game_id: str, entities: list[dict[str, Any]]) -> None:
        gid = _slugify_game_id(game_id)
        path = self._entities_path(gid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"game_id": gid, "entities": entities}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = time.time()
        self._entities_cache[gid] = (mtime, [dict(e) for e in entities])

    def upsert_entity(
        self,
        *,
        game_id: str,
        name: str,
        category: str = "character",
        aliases: list[str] | str | None = None,
        lore: str = "",
        tags: list[str] | str | None = None,
        crop_bgr: np.ndarray | None = None,
        entity_id: str = "",
        auto_learned: bool = False,
    ) -> dict[str, Any]:
        gid = _slugify_game_id(game_id)
        clean_name = redact_sensitive_text(str(name or "")).strip()[:60]
        if not clean_name:
            raise ValueError("角色／物件名稱不能為空")

        # Hold re-entrant lock across full read-modify-write so concurrent auto-enrolls never clobber each other
        with self._lock:
            entities = self.load_entities(gid, force=True)

            existing_idx = -1
            for idx, ent in enumerate(entities):
                if (entity_id and ent["id"] == entity_id) or ent["name"].lower() == clean_name.lower():
                    existing_idx = idx
                    break

            base = dict(entities[existing_idx]) if existing_idx >= 0 else {
                "id": f"ent_{uuid.uuid4().hex[:8]}",
                "name": clean_name,
                "category": category,
                "aliases": [],
                "lore": "",
                "tags": [],
                "images": [],
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            base["name"] = clean_name
            if category:
                base["category"] = category
            if aliases is not None:
                base["aliases"] = aliases
            if lore is not None and (not auto_learned or not base.get("lore")):
                base["lore"] = lore
            if tags is not None:
                base["tags"] = tags

            sanitized = sanitize_atlas_entity(base)
            if sanitized is None:
                raise ValueError("無效的圖鑑物件資料")

            if crop_bgr is not None and crop_bgr.size > 0:
                imgs_dir = self._images_dir(gid)
                imgs_dir.mkdir(parents=True, exist_ok=True)
                imgs_list = list(sanitized.get("images") or [])
                should_save_crop = True
                replace_fname = ""

                if auto_learned and imgs_list:
                    new_q = compute_crop_quality(crop_bgr)
                    new_feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
                    # Per-Skin Deduplication:
                    # - Same skin (best_sim >= 0.76): keep 1 crispest image per skin (replace in-place only if >1.25x sharper)
                    # - Distinct new skin (best_sim < 0.76): auto-append up to MAX_AUTO_IMAGES_PER_ENTITY (8 distinct skins!)
                    best_sim = 0.0
                    best_im = ""
                    if new_feats is not None:
                        for ex_im in imgs_list:
                            ex_f = self._get_cached_ref_features(imgs_dir / Path(ex_im).name)
                            if ex_f is None:
                                continue
                            sim = compare_visual_features(new_feats, ex_f)
                            if sim > best_sim:
                                best_sim = sim
                                best_im = ex_im

                    if best_im and best_sim >= SKIN_DEDUPE_SIM_THRESHOLD:
                        p_ex = imgs_dir / Path(best_im).name
                        ex_bgr = cv2.imdecode(np.fromfile(str(p_ex), dtype=np.uint8), cv2.IMREAD_COLOR) if p_ex.exists() else None
                        ex_q = compute_crop_quality(ex_bgr) if ex_bgr is not None else {"sharpness": 0.0}
                        if new_q["sharpness"] > ex_q["sharpness"] * 1.25:
                            replace_fname = best_im
                        else:
                            should_save_crop = False
                    elif len(imgs_list) >= MAX_AUTO_IMAGES_PER_ENTITY:
                        worst_sharp = float("inf")
                        worst_im = ""
                        for ex_im in imgs_list:
                            p_ex = imgs_dir / Path(ex_im).name
                            if p_ex.exists():
                                ex_bgr = cv2.imdecode(np.fromfile(str(p_ex), dtype=np.uint8), cv2.IMREAD_COLOR)
                                ex_q = compute_crop_quality(ex_bgr) if ex_bgr is not None else {"sharpness": 0.0}
                                if ex_q["sharpness"] < worst_sharp:
                                    worst_sharp = ex_q["sharpness"]
                                    worst_im = ex_im
                        if worst_im and new_q["sharpness"] > worst_sharp * 1.25:
                            replace_fname = worst_im
                        else:
                            should_save_crop = False

                if should_save_crop:
                    ch, cw = crop_bgr.shape[:2]
                    max_dim = 640.0 if (cw >= ch * 2.5) else 256.0
                    scale = min(1.0, max_dim / max(1, cw, ch))
                    save_img = (
                        cv2.resize(crop_bgr, (max(16, int(round(cw * scale))), max(16, int(round(ch * scale)))), interpolation=cv2.INTER_AREA)
                        if scale < 0.999
                        else crop_bgr
                    )
                    ok_enc, buf = cv2.imencode(".jpg", save_img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                    if not ok_enc:
                        raise RuntimeError("無法編碼參考圖 JPEG")
                    fname = f"{sanitized['id']}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.jpg"
                    img_path = imgs_dir / fname
                    img_path.write_bytes(buf.tobytes())
                    if replace_fname:
                        imgs_list = [im for im in imgs_list if im != replace_fname]
                        try:
                            old_p = imgs_dir / Path(replace_fname).name
                            if old_p.exists():
                                old_p.unlink()
                        except OSError:
                            pass
                    imgs_list.append(fname)
                    sanitized["images"] = imgs_list[-12:]

            if existing_idx >= 0:
                entities[existing_idx] = sanitized
            else:
                entities.append(sanitized)
            self._write_entities(gid, entities)
            for key in [k for k in self._bg_roi_thumbs if k[0] == gid]:
                self._bg_roi_thumbs.pop(key, None)
            return dict(sanitized)

    def delete_entity(self, game_id: str, entity_id: str, image_name: str = "") -> bool:
        gid = _slugify_game_id(game_id)
        with self._lock:
            entities = self.load_entities(gid, force=True)
            imgs_dir = self._images_dir(gid)
            changed = False
            deleted_full = False
            new_entities: list[dict[str, Any]] = []
            for ent in entities:
                if ent["id"] != entity_id:
                    new_entities.append(ent)
                    continue
                if image_name:
                    target_img = Path(image_name).name
                    kept_imgs = [im for im in ent.get("images", []) if im != target_img]
                    if len(kept_imgs) != len(ent.get("images", [])):
                        changed = True
                        ent = {**ent, "images": kept_imgs}
                        try:
                            p = imgs_dir / target_img
                            if p.exists():
                                p.unlink()
                        except OSError:
                            pass
                    new_entities.append(ent)
                else:
                    changed = True
                    deleted_full = True
                    for im in ent.get("images", []):
                        try:
                            p = imgs_dir / Path(im).name
                            if p.exists():
                                p.unlink()
                        except OSError:
                            pass
            if changed:
                self._write_entities(gid, new_entities)
                for key in [k for k in self._bg_roi_thumbs if k[0] == gid]:
                    self._bg_roi_thumbs.pop(key, None)
                if deleted_full:
                    # Reset session dedupe caches so manually deleted entities (e.g. re-testing Boss auto-learn)
                    # can be re-learned immediately without restarting the Sidecar!
                    self._seen_unknowns.pop(gid, None)
                    self._seen_boss_texts.pop(gid, None)
                    for key in [k for k in self._slot_stability if k[0] == gid]:
                        self._slot_stability.pop(key, None)
            return changed

    def get_image_bytes(self, game_id: str, filename: str) -> bytes | None:
        gid = _slugify_game_id(game_id)
        fname = Path(str(filename or "")).name
        if not fname:
            return None
        path = self._images_dir(gid) / fname
        if not path.exists() or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def list_profiles_summary(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for prof in self.load_profiles():
            ents = self.load_entities(prof["id"])
            img_count = sum(len(e.get("images") or []) for e in ents)
            cand_count = len(self.load_pending_candidates(prof["id"]))
            out.append(
                {
                    **prof,
                    "entity_count": len(ents),
                    "image_count": img_count,
                    "pending_count": cand_count,
                }
            )
        return out
