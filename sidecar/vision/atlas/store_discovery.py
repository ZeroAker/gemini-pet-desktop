"""Game Atlas temporal stability tracking, background discovery, job pop, and candidate review mixin.

Public API: _AtlasDiscoveryMixin (composed into GameAtlasStore by vision.game_atlas).
Invariant: Runs Stage 0 discovery without VLM calls; candidate approval persists into entities.
"""
from __future__ import annotations

import logging
import time
from typing import Any

import cv2
import numpy as np

from vision.atlas.config import (
    BOSS_SLOT_NAMES,
    PORTRAIT_SLOT_NAMES,
    STABILITY_MATCH_NCC_THRESHOLD,
    STABILITY_MATCH_SIM_THRESHOLD,
    _ordered_atlas_slots,
    _sanitize_box,
)
from vision.atlas.visual_checks import (
    crop_normalized_box,
    has_boss_hp_bar_visual,
    has_meaningful_boss_text,
    parse_boss_names_from_ocr,
)
from vision.visual_embedder import (
    compare_visual_features,
    extract_visual_features,
    is_clean_portrait_for_auto_learn,
    is_informative_crop,
)

logger = logging.getLogger("vision.game_atlas")


class _AtlasDiscoveryMixin:
    def _check_slot_temporal_stability(
        self,
        game_id: str,
        slot: str,
        feats: dict[str, np.ndarray],
        *,
        required_hits: int = 2,
    ) -> bool:
        """Require an unknown crop in a slot to stay visually steady across consecutive Stage-0 scans
        (prevents half-cropped character-select menus, scrolling lists, and transition animations from
        being sent to the cloud!)."""
        key = (game_id, slot)
        now = time.time()
        with self._lock:
            prev = self._slot_stability.get(key)
            if prev is not None and (now - float(prev.get("ts", 0.0))) <= 16.0:
                sim = compare_visual_features(feats, prev["feats"])
                ncc = float(np.dot(feats["gray"], prev["feats"]["gray"]))
                if sim >= STABILITY_MATCH_SIM_THRESHOLD and ncc >= STABILITY_MATCH_NCC_THRESHOLD:
                    hits = int(prev.get("hits", 1)) + 1
                    self._slot_stability[key] = {"feats": feats, "ts": now, "hits": hits}
                    if hits >= required_hits:
                        self._slot_stability.pop(key, None)
                        return True
                    return False
            self._slot_stability[key] = {"feats": feats, "ts": now, "hits": 1}
            return required_hits <= 1

    def _clear_slot_stability(self, game_id: str, slot: str) -> None:
        with self._lock:
            self._slot_stability.pop((game_id, slot), None)

    def background_discover_frame(
        self,
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        window_title: str = "",
        exe_path: str = "",
        ocr_worker: Any = None,
        require_stability: bool = True,
    ) -> int:
        """Ultra-fast (<2ms, 0 LLM) Stage-0 background scanner: auto-calibrates uncalibrated games
        and queues ALL unknown party/boss portraits once visually stable (ignoring menus/half-crops)."""
        profile = self.match_profile(process_name, window_title, exe_path)
        if profile is None or not profile.get("enabled", True) or not profile.get("auto_learn", True):
            return 0

        gid = profile["id"]
        rois = profile.get("rois") or {}
        if not rois:
            cal = self.enqueue_auto_calibrate(profile, raw_bgr, process_name=process_name)
            return 1 if cal else 0

        roi_modes = profile.get("roi_modes") or GAME_ROI_DEFAULT_MODES
        threshold = float(profile.get("match_threshold", 0.68))

        # Ignore duplicate ACTIVE_CHAR if it overlaps one of SQUAD_1..4 (e.g. NTE/Genshin style HUD)
        squad_slots = [s for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") if s in rois]
        squad_boxes = [rois[s] for s in squad_slots]

        # Pre-check how many known squad members are visible on screen right now:
        # If the atlas already knows >=2 characters yet 0 squad slots match right now, the player is very likely
        # on a full-screen menu/character-select UI -> require 3 steady scans (~8-12s) instead of 2!
        known_char_count = sum(1 for e in self.load_entities(gid) if e.get("category") == "character")
        matched_squad_now = 0
        slot_match_cache: dict[str, tuple[np.ndarray | None, dict[str, Any] | None]] = {}
        for slot in _ordered_atlas_slots(rois):
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            if "atlas" not in mode:
                continue
            box = rois[slot]
            if slot == "ACTIVE_CHAR" and any(_box_iou(box, sb) >= 0.65 for sb in squad_boxes):
                continue
            crop = crop_normalized_box(raw_bgr, box)
            if crop is None:
                slot_match_cache[slot] = (None, None)
                continue
            if slot in BOSS_SLOT_NAMES:
                # BOSS slots are evaluated via HP-bar check + Multi-Boss OCR (never skip at loose 0.68 bar similarity!)
                slot_match_cache[slot] = (crop, None)
                continue
            cats = ("character",) if slot in PORTRAIT_SLOT_NAMES else None
            # 24x24 grayscale ROI cache: skip DINOv2-small CPU ONNX inference when a matched slot is visually unchanged
            gray_crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
            thumb24 = cv2.resize(gray_crop, (24, 24), interpolation=cv2.INTER_AREA)
            cache_key = (gid, slot)
            cached_entry = self._bg_roi_thumbs.get(cache_key)
            if cached_entry is not None:
                prev_thumb, prev_match = cached_entry
                if prev_match.get("matched") and float(np.mean(cv2.absdiff(thumb24, prev_thumb))) < 2.5:
                    m = prev_match
                    slot_match_cache[slot] = (crop, m)
                    if slot in squad_slots and m.get("matched"):
                        matched_squad_now += 1
                    continue
            m = self.match_crop(gid, crop, threshold=threshold, categories=cats)
            if m.get("matched"):
                self._bg_roi_thumbs[cache_key] = (thumb24, m)
            else:
                self._bg_roi_thumbs.pop(cache_key, None)
            slot_match_cache[slot] = (crop, m)
            if slot in squad_slots and m.get("matched"):
                matched_squad_now += 1

        # Stricter stability requirement when 0 known squad portraits are visible (possible menu/char-select screen)
        portrait_req_hits = 3 if (known_char_count >= 2 and len(squad_slots) >= 2 and matched_squad_now == 0) else 2

        pending_id_items: list[dict[str, Any]] = []
        for slot in _ordered_atlas_slots(rois):
            if len(pending_id_items) >= 4:
                break
            if slot not in slot_match_cache:
                continue
            crop, m = slot_match_cache[slot]
            if crop is None:
                self._clear_slot_stability(gid, slot)
                continue
            if m and m.get("matched"):
                self._clear_slot_stability(gid, slot)
                continue

            is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
            is_boss_slot = slot in BOSS_SLOT_NAMES
            if is_portrait_slot:
                if not is_clean_portrait_for_auto_learn(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
            elif not is_informative_crop(crop):
                self._clear_slot_stability(gid, slot)
                continue

            ocr_hint = ""
            boss_ocr_confirmed = False
            # BOSS slot gate: handle 1..4 Bosses per fight & never drop Bosses just because WinRT OCR missed stylized italic text!
            if is_boss_slot:
                if not has_boss_hp_bar_visual(crop):
                    self._clear_slot_stability(gid, slot)
                    continue
                if ocr_worker is not None:
                    try:
                        b_ocr, _ = ocr_worker.read_rois(raw_bgr, {slot: rois[slot]})
                        ocr_hint = redact_sensitive_text(str(b_ocr.get(slot) or "")).strip()[:200]
                    except Exception:
                        ocr_hint = ""
                parsed_bosses = parse_boss_names_from_ocr(ocr_hint)
                if parsed_bosses:
                    unknown_bosses = [nm for nm in parsed_bosses if self.resolve_entity_by_text(gid, nm) is None]
                    if not unknown_bosses:
                        self._clear_slot_stability(gid, slot)
                        continue
                    ocr_hint = " / ".join(parsed_bosses)
                    boss_ocr_confirmed = True
                else:
                    # OCR unreadable (e.g. stylized italic CJK like '囿巢鳥') -> only skip if strict visual Boss match (>=0.85) hits!
                    strict_m = self.match_crop(
                        gid,
                        crop,
                        threshold=max(threshold + 0.16, 0.85),
                        categories=("boss", "enemy"),
                    )
                    if strict_m.get("matched"):
                        self._clear_slot_stability(gid, slot)
                        continue

            if require_stability:
                if is_boss_slot and boss_ocr_confirmed:
                    # Visual HP bar + WinRT OCR already confirmed an unknown Boss name -> queue immediately!
                    pass
                elif is_boss_slot:
                    # Boss HP bar shrinks during combat so pixel NCC drops; just require 2 consecutive visual-bar scans (~4s)
                    now_s = time.time()
                    key = (gid, slot)
                    with self._lock:
                        prev_b = self._slot_stability.get(key)
                        if prev_b is not None and (now_s - float(prev_b.get("ts", 0.0))) <= 16.0:
                            hits = int(prev_b.get("hits", 1)) + 1
                            if hits >= 2:
                                self._slot_stability.pop(key, None)
                            else:
                                self._slot_stability[key] = {"ts": now_s, "hits": hits}
                                continue
                        else:
                            self._slot_stability[key] = {"ts": now_s, "hits": 1}
                            continue
                else:
                    feats = extract_visual_features(crop, trim_border=True, neural_embedder=self.neural_embedder)
                    if feats is None:
                        continue
                    req_hits = portrait_req_hits if is_portrait_slot else 2
                    if not self._check_slot_temporal_stability(gid, slot, feats, required_hits=req_hits):
                        continue

            pending_id_items.append({"slot": slot, "crop_bgr": crop, "ocr_hint": ocr_hint})

        return self._enqueue_auto_identify_batch(
            profile,
            raw_bgr,
            pending_id_items,
            bypass_throttle=True,
        )

    def pop_next_job(self) -> dict[str, Any] | None:
        with self._lock:
            # Prune stale inflight jobs older than 90s
            now = time.time()
            stale = [jid for jid, item in self._inflight_jobs.items() if (now - float(item.get("_popped_at", now))) > 90.0]
            for jid in stale:
                self._inflight_jobs.pop(jid, None)
            if not self._pending_jobs:
                return None
            job = self._pending_jobs.popleft()
            job["_popped_at"] = now
            self._inflight_jobs[job["job_id"]] = job
            # Strip internal numpy objects before returning JSON over HTTP
            return {k: v for k, v in job.items() if not k.startswith("_")}

    def approve_candidate(
        self,
        game_id: str,
        cand_id: str,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        gid = _slugify_game_id(game_id)
        cands = self.load_pending_candidates(gid)
        target = None
        kept: list[dict[str, Any]] = []
        for c in cands:
            if c.get("id") == cand_id:
                target = c
            else:
                kept.append(c)
        if not target:
            return {"ok": False, "error": "找不到該待確認候選"}

        ov = overrides if isinstance(overrides, dict) else {}
        crop_bgr = None
        img_name = str(target.get("image") or "")
        if img_name:
            img_path = self._pending_images_dir(gid) / Path(img_name).name
            if img_path.exists():
                crop_bgr = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                try:
                    img_path.unlink()
                except OSError:
                    pass

        saved_ent = self.upsert_entity(
            game_id=gid,
            name=str(ov.get("name") or target.get("name") or ""),
            category=str(ov.get("category") or target.get("category") or "character"),
            aliases=ov.get("aliases") if "aliases" in ov else target.get("aliases"),
            lore=str(ov.get("lore") if "lore" in ov else target.get("lore") or ""),
            tags=ov.get("tags") if "tags" in ov else target.get("tags"),
            crop_bgr=crop_bgr,
        )
        with self._lock:
            self._save_pending_candidates(gid, kept)
        self._record_auto_event(
            {
                "game_id": gid,
                "type": "review",
                "status": "approved",
                "name": saved_ent["name"],
                "detail": f"✅ 已人工確認入庫「{saved_ent['name']}」",
            }
        )
        return {"ok": True, "entity": saved_ent}

    def dismiss_candidate(self, game_id: str, cand_id: str) -> bool:
        gid = _slugify_game_id(game_id)
        cands = self.load_pending_candidates(gid)
        target = None
        kept: list[dict[str, Any]] = []
        for c in cands:
            if c.get("id") == cand_id:
                target = c
            else:
                kept.append(c)
        if not target:
            return False
        img_name = str(target.get("image") or "")
        if img_name:
            img_path = self._pending_images_dir(gid) / Path(img_name).name
            if img_path.exists():
                raw = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if raw is not None:
                    feats = extract_visual_features(raw, trim_border=True, neural_embedder=self.neural_embedder)
                    if feats is not None:
                        with self._lock:
                            self._remember_unknown(gid, feats)
                try:
                    img_path.unlink()
                except OSError:
                    pass
        with self._lock:
            self._save_pending_candidates(gid, kept)
        return True

    def get_automation_status(self, game_id: str = "") -> dict[str, Any]:
        gid = _slugify_game_id(game_id) if game_id else ""
        cands = self.load_pending_candidates(gid) if gid else []
        with self._lock:
            events = [e for e in self._auto_events if not gid or e.get("game_id") == gid]
            queued_cnt = len(self._pending_jobs)
            inflight_cnt = len(self._inflight_jobs)
            daily_used = self._get_daily_count(gid) if gid else sum(self._get_daily_count(p["id"]) for p in self.load_profiles())
        return {
            "ok": True,
            "game_id": gid,
            "backend": self.neural_embedder.backend_name,
            "pending_candidates": cands,
            "pending_jobs": queued_cnt,
            "inflight_jobs": inflight_cnt,
            "daily_cloud_used": daily_used,
            "recent_events": events[:15],
        }
