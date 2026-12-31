"""Game Atlas DINOv2 feature cache, crop matching, text resolution, and frame analysis mixin.

Public API: _AtlasMatchMixin (composed into GameAtlasStore by vision.game_atlas).
Invariant: Returns structured match results with prompt_block and optional auto-learn queueing.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import cv2
import numpy as np

from vision.atlas.config import (
    BOSS_SLOT_NAMES,
    GAME_ROI_DEFAULT_MODES,
    PORTRAIT_SLOT_NAMES,
    _ordered_atlas_slots,
)
from vision.atlas.formatters import format_atlas_prompt_block
from vision.atlas.visual_checks import (
    crop_normalized_box,
    has_boss_hp_bar_visual,
    has_meaningful_boss_text,
    parse_boss_names_from_ocr,
    score_active_squad_pink_ring,
)
from vision.visual_embedder import (
    MIN_PORTRAIT_BRIGHTNESS,
    MIN_PORTRAIT_SATURATION,
    MIN_PORTRAIT_SHARPNESS,
    compare_visual_features,
    compute_crop_quality,
    extract_visual_features,
    is_informative_crop,
)

logger = logging.getLogger("vision.game_atlas")


class _AtlasMatchMixin:
    def _get_cached_ref_features(self, img_path: Path) -> dict[str, np.ndarray] | None:
        key = str(img_path)
        try:
            mtime = img_path.stat().st_mtime
        except OSError:
            return None
        with self._lock:
            cached = self._feat_cache.get(key)
            if cached is not None and cached[0] == mtime:
                return cached[1]
        raw = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if raw is None:
            return None
        feats = extract_visual_features(raw, trim_border=True, neural_embedder=self.neural_embedder)
        if feats is None:
            return None
        with self._lock:
            self._feat_cache[key] = (mtime, feats)
        return feats

    def match_crop(
        self,
        game_id: str,
        crop_bgr: np.ndarray,
        *,
        threshold: float = 0.68,
        categories: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        entities = self.load_entities(game_id)
        if not entities:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        query_feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
        if query_feats is None:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        imgs_dir = self._images_dir(game_id)
        scored: list[tuple[float, dict[str, Any]]] = []
        for ent in entities:
            if categories and ent.get("category") not in categories:
                continue
            best_for_ent = 0.0
            for fname in ent.get("images") or []:
                ref_feats = self._get_cached_ref_features(imgs_dir / Path(fname).name)
                if ref_feats is None:
                    continue
                sim = compare_visual_features(query_feats, ref_feats)
                if sim > best_for_ent:
                    best_for_ent = sim
            if best_for_ent > 0.0:
                scored.append((best_for_ent, ent))

        if not scored:
            return {"matched": False, "score": 0.0, "second_score": 0.0, "entity": None}

        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best_ent = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else 0.0
        # Require meeting threshold; if multiple entities exist and score is borderline, require tiny margin
        is_hit = best_score >= threshold and (best_score >= threshold + 0.06 or (best_score - second_score) >= 0.02 or len(scored) == 1)
        return {
            "matched": is_hit,
            "score": round(best_score, 4),
            "second_score": round(second_score, 4),
            "entity": best_ent if is_hit else None,
            "best_candidate": best_ent["name"],
        }

    def resolve_entity_by_text(self, game_id: str, text: str) -> dict[str, Any] | None:
        clean = str(text or "").strip().lower()
        if len(clean) < 2:
            return None
        entities = self.load_entities(game_id)
        # Prefer exact name/alias matches before substring matches
        for ent in entities:
            names = [ent["name"]] + list(ent.get("aliases") or [])
            for nm in names:
                nlow = str(nm or "").strip().lower()
                if len(nlow) >= 2 and nlow == clean:
                    return ent
        for ent in entities:
            names = [ent["name"]] + list(ent.get("aliases") or [])
            for nm in names:
                nlow = str(nm or "").strip().lower()
                if len(nlow) >= 2 and (nlow in clean or clean in nlow):
                    return ent
        return None

    def analyze_frame(
        self,
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        window_title: str = "",
        exe_path: str = "",
        game_id_override: str = "",
        ocr_worker: Any = None,
        allow_auto_learn: bool = True,
    ) -> dict[str, Any] | None:
        """Run <5ms local Visual Atlas + optional WinRT OCR recognition on calibrated game ROIs."""
        t0 = time.perf_counter()
        profile = self.get_profile(game_id_override) if game_id_override else self.match_profile(process_name, window_title, exe_path)
        if profile is None or not profile.get("enabled", True):
            return None

        gid = profile["id"]
        rois = profile.get("rois") or {}
        roi_modes = profile.get("roi_modes") or GAME_ROI_DEFAULT_MODES
        threshold = float(profile.get("match_threshold", 0.68))

        if not rois:
            auto_cal_job = (
                self.enqueue_auto_calibrate(profile, raw_bgr, process_name=process_name)
                if allow_auto_learn
                else None
            )
            return {
                "ok": True,
                "game_id": gid,
                "display_name": profile["display_name"],
                "calibrated": False,
                "auto_calibrate_queued": bool(auto_cal_job),
                "roi_matches": [],
                "active_character": None,
                "squad_members": [],
                "other_entities": [],
                "ocr_texts": {},
                "prompt_block": "",
                "evidence_lines": [],
                "keywords": [gid],
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        # Batch WinRT OCR for any slot whose mode uses OCR
        ocr_rois: dict[str, list[int]] = {}
        for slot, box in rois.items():
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            if "ocr" in mode:
                ocr_rois[slot] = box

        ocr_texts: dict[str, str] = {}
        ocr_ms = 0.0
        if ocr_rois and ocr_worker is not None:
            try:
                ocr_texts, ocr_ms = ocr_worker.read_rois(raw_bgr, ocr_rois)
            except Exception as exc:
                logger.warning("GameAtlas OCR failed for %s: %s", gid, exc)

        roi_matches: list[dict[str, Any]] = []
        active_char: dict[str, Any] | None = None
        squad_members: list[dict[str, Any]] = []
        seen_squad_ids: set[str] = set()
        other_entities: list[dict[str, Any]] = []
        seen_other_ids: set[str] = set()
        pending_id_items: list[dict[str, Any]] = []
        squad_boxes = [rois[s] for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4") if s in rois]
        squad_ring_scores: list[tuple[float, str, dict[str, Any] | None]] = []

        for slot in _ordered_atlas_slots(rois):
            box = rois[slot]
            # Skip redundant ACTIVE_CHAR if it was locked onto one of SQUAD_1..4
            if slot == "ACTIVE_CHAR" and any(_box_iou(box, sb) >= 0.65 for sb in squad_boxes):
                continue
            mode = str(roi_modes.get(slot, GAME_ROI_DEFAULT_MODES.get(slot, "atlas")))
            crop = crop_normalized_box(raw_bgr, box)
            ocr_txt = redact_sensitive_text(str(ocr_texts.get(slot) or "")).strip()[:200]
            is_boss_slot = slot in BOSS_SLOT_NAMES

            matched_ent: dict[str, Any] | None = None
            extra_boss_ents: list[dict[str, Any]] = []
            match_score = 0.0
            second_score = 0.0
            best_cand = ""
            match_source = ""

            if is_boss_slot:
                parsed_boss_names = parse_boss_names_from_ocr(ocr_txt)
                resolved_bosses: list[dict[str, Any]] = []
                unknown_boss_names: list[str] = []
                seen_local_ids: set[str] = set()
                for b_nm in parsed_boss_names:
                    ent_b = self.resolve_entity_by_text(gid, b_nm)
                    if ent_b is not None:
                        if ent_b["id"] not in seen_local_ids:
                            seen_local_ids.add(ent_b["id"])
                            resolved_bosses.append(ent_b)
                    else:
                        unknown_boss_names.append(b_nm)
                if not resolved_bosses and ocr_txt:
                    ent_fb = self.resolve_entity_by_text(gid, ocr_txt)
                    if ent_fb is not None:
                        resolved_bosses.append(ent_fb)

                if resolved_bosses:
                    matched_ent = resolved_bosses[0]
                    extra_boss_ents = resolved_bosses[1:]
                    match_score = 0.99
                    match_source = "ocr_atlas"
                elif crop is not None and "atlas" in mode and has_boss_hp_bar_visual(crop):
                    # Strict visual fallback only when OCR couldn't read stylized Boss text
                    m = self.match_crop(
                        gid,
                        crop,
                        threshold=max(threshold + 0.16, 0.85),
                        categories=("boss", "enemy"),
                    )
                    match_score = float(m.get("score") or 0.0)
                    second_score = float(m.get("second_score") or 0.0)
                    best_cand = str(m.get("best_candidate") or "")
                    if m.get("matched") and m.get("entity"):
                        matched_ent = m["entity"]
                        match_source = "visual_atlas"

                if (
                    allow_auto_learn
                    and len(pending_id_items) < 4
                    and crop is not None
                    and "atlas" in mode
                    and has_boss_hp_bar_visual(crop)
                    and (bool(unknown_boss_names) or (not parsed_boss_names and matched_ent is None))
                ):
                    pending_id_items.append(
                        {
                            "slot": slot,
                            "crop_bgr": crop,
                            "ocr_hint": " / ".join(parsed_boss_names) if parsed_boss_names else ocr_txt,
                        }
                    )
            else:
                if crop is not None and "atlas" in mode:
                    cats = ("character",) if slot in PORTRAIT_SLOT_NAMES else None
                    m = self.match_crop(gid, crop, threshold=threshold, categories=cats)
                    match_score = float(m.get("score") or 0.0)
                    second_score = float(m.get("second_score") or 0.0)
                    best_cand = str(m.get("best_candidate") or "")
                    if m.get("matched") and m.get("entity"):
                        matched_ent = m["entity"]
                        match_source = "visual_atlas"

                if matched_ent is None and ocr_txt:
                    resolved = self.resolve_entity_by_text(gid, ocr_txt)
                    if resolved is not None:
                        matched_ent = resolved
                        match_score = max(match_score, 0.99)
                        match_source = "ocr_atlas"

                if (
                    matched_ent is None
                    and allow_auto_learn
                    and len(pending_id_items) < 4
                    and crop is not None
                    and "atlas" in mode
                ):
                    pending_id_items.append(
                        {
                            "slot": slot,
                            "crop_bgr": crop,
                            "ocr_hint": ocr_txt,
                        }
                    )

            item: dict[str, Any] = {
                "slot": slot,
                "mode": mode,
                "matched": matched_ent is not None,
                "source": match_source,
                "score": round(match_score, 3),
                "second_score": round(second_score, 3),
                "best_candidate": best_cand,
                "ocr_text": ocr_txt,
                "entity_id": matched_ent["id"] if matched_ent else "",
                "name": matched_ent["name"] if matched_ent else "",
                "category": matched_ent["category"] if matched_ent else "",
                "lore": matched_ent.get("lore", "") if matched_ent else "",
            }
            roi_matches.append(item)

            if slot.startswith("SQUAD_"):
                ring_score = score_active_squad_pink_ring(crop) if crop is not None else 0.0
                if matched_ent is not None:
                    if matched_ent["id"] not in seen_squad_ids:
                        seen_squad_ids.add(matched_ent["id"])
                        squad_members.append(item)
                        squad_ring_scores.append((ring_score, slot, item))
                else:
                    # Include unmatched SQUAD_* slots so an unmatched active slot blocks teammate misattribution
                    squad_ring_scores.append((ring_score, slot, None))
            elif matched_ent is not None:
                if slot == "ACTIVE_CHAR":
                    active_char = item
                else:
                    if matched_ent["id"] not in seen_other_ids:
                        seen_other_ids.add(matched_ent["id"])
                        other_entities.append(item)
                    for extra_ent in extra_boss_ents:
                        if extra_ent["id"] not in seen_other_ids:
                            seen_other_ids.add(extra_ent["id"])
                            extra_item: dict[str, Any] = {
                                "slot": slot,
                                "mode": mode,
                                "matched": True,
                                "source": "ocr_atlas",
                                "score": 0.99,
                                "second_score": 0.0,
                                "best_candidate": extra_ent["name"],
                                "ocr_text": ocr_txt,
                                "entity_id": extra_ent["id"],
                                "name": extra_ent["name"],
                                "category": extra_ent["category"],
                                "lore": extra_ent.get("lore", ""),
                            }
                            roi_matches.append(extra_item)
                            other_entities.append(extra_item)

        if pending_id_items:
            self._enqueue_auto_identify_batch(
                profile,
                raw_bgr,
                pending_id_items,
                bypass_throttle=True,
            )

        # If no separate ACTIVE_CHAR box exists, infer active character from the deep pink/magenta bottom gradient ring on SQUAD_* portraits
        if active_char is None and squad_ring_scores:
            squad_ring_scores.sort(key=lambda entry: entry[0], reverse=True)
            top_ring, _top_slot, top_item = squad_ring_scores[0]
            sec_ring = squad_ring_scores[1][0] if len(squad_ring_scores) > 1 else 0.0
            if (
                top_item is not None
                and top_ring >= 0.14
                and (
                    len(squad_ring_scores) == 1
                    or (top_ring - sec_ring) >= 0.05
                    or (sec_ring > 0.0 and top_ring >= sec_ring * 1.45)
                )
            ):
                active_char = top_item

        prompt_block = format_atlas_prompt_block(
            display_name=profile["display_name"],
            active_char=active_char,
            squad_members=squad_members,
            other_entities=other_entities,
            ocr_texts=ocr_texts,
        )
        evidence_lines, keywords = build_atlas_evidence_and_keywords(
            game_id=gid,
            active_char=active_char,
            squad_members=squad_members,
            other_entities=other_entities,
            ocr_texts=ocr_texts,
        )

        return {
            "ok": True,
            "game_id": gid,
            "display_name": profile["display_name"],
            "calibrated": True,
            "roi_matches": roi_matches,
            "active_character": active_char,
            "squad_members": squad_members,
            "other_entities": other_entities,
            "ocr_texts": ocr_texts,
            "ocr_ms": round(ocr_ms, 1),
            "prompt_block": prompt_block,
            "evidence_lines": evidence_lines,
            "keywords": keywords,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
