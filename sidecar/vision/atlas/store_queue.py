"""Game Atlas daily budget counters, pending candidate I/O, and auto-calibrate/identify job queuing mixin.

Public API: _AtlasQueueMixin (composed into GameAtlasStore by vision.game_atlas).
Invariant: Deduplicates unknown crops and enforces per-day auto-identify quotas via job_broker.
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

from vision.atlas.config import (
    PORTRAIT_SLOT_NAMES,
    _ordered_atlas_slots,
    _slugify_game_id,
)
from vision.atlas.visual_checks import (
    crop_normalized_box,
    has_boss_hp_bar_visual,
    has_meaningful_boss_text,
    parse_boss_names_from_ocr,
)
from vision.visual_embedder import (
    encode_bgr_jpeg_b64 as _encode_bgr_jpeg_b64,
    is_clean_portrait_for_auto_learn,
    is_informative_crop,
)

logger = logging.getLogger("vision.game_atlas")


class _AtlasQueueMixin:
    def _today_key(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _get_daily_count(self, game_id: str) -> int:
        day, cnt = self._daily_cloud_counts.get(game_id, ("", 0))
        return cnt if day == self._today_key() else 0

    def _bump_daily_count(self, game_id: str) -> int:
        today = self._today_key()
        day, cnt = self._daily_cloud_counts.get(game_id, ("", 0))
        nxt = (cnt + 1) if day == today else 1
        self._daily_cloud_counts[game_id] = (today, nxt)
        return nxt

    def _record_auto_event(self, payload: dict[str, Any]) -> None:
        item = {"ts": time.strftime("%H:%M:%S"), **payload}
        with self._lock:
            self._auto_events.appendleft(item)

    def _is_seen_unknown(self, game_id: str, feats: dict[str, np.ndarray]) -> bool:
        bucket = self._seen_unknowns.get(game_id)
        if not bucket:
            return False
        for prev in bucket:
            if compare_visual_features(feats, prev) >= 0.84:
                return True
        return False

    def _remember_unknown(self, game_id: str, feats: dict[str, np.ndarray]) -> None:
        bucket = self._seen_unknowns.get(game_id)
        if bucket is None:
            bucket = deque(maxlen=80)
            self._seen_unknowns[game_id] = bucket
        bucket.append(feats)

    def load_pending_candidates(self, game_id: str) -> list[dict[str, Any]]:
        gid = _slugify_game_id(game_id)
        path = self._pending_path(gid)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("candidates") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            return [dict(c) for c in items if isinstance(c, dict) and c.get("id")]
        except Exception:
            return []

    def _save_pending_candidates(self, game_id: str, items: list[dict[str, Any]]) -> None:
        gid = _slugify_game_id(game_id)
        path = self._pending_path(gid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"game_id": gid, "candidates": items[-40:]}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def get_pending_image_bytes(self, game_id: str, filename: str) -> bytes | None:
        gid = _slugify_game_id(game_id)
        fname = Path(str(filename or "")).name
        if not fname:
            return None
        path = self._pending_images_dir(gid) / fname
        if not path.exists() or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def enqueue_auto_calibrate(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        *,
        process_name: str = "",
        force: bool = False,
    ) -> dict[str, Any] | None:
        gid = profile["id"]
        now = time.time()
        with self._lock:
            if not force:
                if not profile.get("auto_learn", True):
                    return None
                if profile.get("rois"):
                    return None
                if (now - self._last_auto_cal_at.get(gid, 0.0)) < 180.0:
                    return None
                cap = int(profile.get("daily_cloud_cap", 150))
                if cap > 0 and self._get_daily_count(gid) >= cap:
                    return None
                # Avoid duplicate queued/inflight auto_calibrate for same game
                if any(j.get("type") == "auto_calibrate" and j.get("game_id") == gid for j in self._pending_jobs):
                    return None
                if any(j.get("type") == "auto_calibrate" and j.get("game_id") == gid for j in self._inflight_jobs.values()):
                    return None
            if not is_informative_crop(raw_bgr):
                return None
            img_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=1280, max_h=720, quality=84)
            if not img_b64:
                return None
            job_id = f"job_cal_{uuid.uuid4().hex[:8]}"
            job_payload = {
                "job_id": job_id,
                "type": "auto_calibrate",
                "game_id": gid,
                "game_name": profile["display_name"],
                "process_name": process_name,
                "image_base64": img_b64,
                "image_mime": "image/jpeg",
            }
            self._pending_jobs.append(job_payload)
            self._last_auto_cal_at[gid] = now
            self._bump_daily_count(gid)
        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_calibrate",
                "status": "queued",
                "detail": f"已排入雲端自動框選 HUD（{profile['display_name']}）",
            }
        )
        return {"job_id": job_id, "type": "auto_calibrate", "game_id": gid}

    def _maybe_enqueue_auto_identify(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        *,
        slot: str,
        crop_bgr: np.ndarray,
        ocr_hint: str = "",
        bypass_throttle: bool = False,
    ) -> dict[str, Any] | None:
        gid = profile["id"]
        if not profile.get("auto_learn", True):
            return None
        is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
        is_boss_slot = slot in BOSS_SLOT_NAMES
        if is_portrait_slot:
            if not is_clean_portrait_for_auto_learn(crop_bgr):
                return None
        elif not is_informative_crop(crop_bgr):
            return None
        feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
        if feats is None:
            return None

        boss_names = parse_boss_names_from_ocr(ocr_hint) if is_boss_slot else []
        boss_text_key = "|".join(sorted(n.lower() for n in boss_names)) if boss_names else ""

        now = time.time()
        with self._lock:
            if not bypass_throttle and (now - self._last_auto_id_at.get(gid, 0.0)) < 3.0:
                return None
            cap = int(profile.get("daily_cloud_cap", 150))
            if cap > 0 and self._get_daily_count(gid) >= cap:
                return None
            if is_boss_slot and boss_text_key:
                # Dedupe Bosses by parsed OCR names rather than red HP bar color so different Bosses never collide!
                seen_texts = self._seen_boss_texts.get(gid)
                if seen_texts and boss_text_key in seen_texts:
                    return None
            elif self._is_seen_unknown(gid, feats):
                return None
            if len(self._pending_jobs) >= 10:
                return None

            if is_boss_slot:
                crop_b64 = _encode_bgr_jpeg_b64(crop_bgr, max_w=720, max_h=260, quality=92)
            else:
                crop_b64 = _encode_bgr_jpeg_b64(crop_bgr, max_w=256, max_h=256, quality=90)
            ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
            if not crop_b64:
                return None

            existing_names = [e["name"] for e in self.load_entities(gid)]
            job_id = f"job_id_{uuid.uuid4().hex[:8]}"
            job_payload = {
                "job_id": job_id,
                "type": "auto_identify",
                "game_id": gid,
                "game_name": profile["display_name"],
                "slot": slot,
                "crop_base64": crop_b64,
                "context_base64": ctx_b64,
                "ocr_hint": ocr_hint[:200],
                "existing_names": existing_names[:40],
                "_crop_bgr": crop_bgr.copy(),
                "_feats": feats,
            }
            if is_boss_slot and boss_text_key:
                self._seen_boss_texts.setdefault(gid, set()).add(boss_text_key)
            else:
                self._remember_unknown(gid, feats)
            self._pending_jobs.append(job_payload)
            self._last_auto_id_at[gid] = now
            self._bump_daily_count(gid)

        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_identify",
                "status": "queued",
                "slot": slot,
                "detail": f"偵測到 [{slot}] 未知{'Boss' if is_boss_slot else '角色／物件'}{('（' + ' / '.join(boss_names) + '）') if boss_names else ''}，排入雲端聯網辨識...",
            }
        )
        return {"job_id": job_id, "type": "auto_identify", "game_id": gid, "slot": slot}

    def _enqueue_auto_identify_batch(
        self,
        profile: dict[str, Any],
        raw_bgr: np.ndarray,
        items: list[dict[str, Any]],
        *,
        bypass_throttle: bool = False,
    ) -> int:
        """Queue 1 single auto_identify job (if 1 slot) or 1 shared-context auto_identify_batch job (if 2..6 slots)."""
        if not items or not profile.get("auto_learn", True):
            return 0
        if len(items) == 1:
            one = items[0]
            q = self._maybe_enqueue_auto_identify(
                profile,
                raw_bgr,
                slot=str(one["slot"]),
                crop_bgr=one["crop_bgr"],
                ocr_hint=str(one.get("ocr_hint") or ""),
                bypass_throttle=bypass_throttle,
            )
            return 1 if q is not None else 0

        gid = profile["id"]
        prepared: list[dict[str, Any]] = []
        for raw_item in items[:6]:
            slot = str(raw_item["slot"])
            crop_bgr = raw_item["crop_bgr"]
            ocr_hint = str(raw_item.get("ocr_hint") or "")
            is_portrait_slot = slot in PORTRAIT_SLOT_NAMES
            is_boss_slot = slot in BOSS_SLOT_NAMES
            if is_portrait_slot:
                if not is_clean_portrait_for_auto_learn(crop_bgr):
                    continue
            elif not is_informative_crop(crop_bgr):
                continue
            feats = extract_visual_features(crop_bgr, trim_border=True, neural_embedder=self.neural_embedder)
            if feats is None:
                continue
            boss_names = parse_boss_names_from_ocr(ocr_hint) if is_boss_slot else []
            boss_text_key = "|".join(sorted(n.lower() for n in boss_names)) if boss_names else ""
            prepared.append(
                {
                    "slot": slot,
                    "crop_bgr": crop_bgr,
                    "ocr_hint": ocr_hint,
                    "feats": feats,
                    "is_boss_slot": is_boss_slot,
                    "boss_names": boss_names,
                    "boss_text_key": boss_text_key,
                }
            )

        if not prepared:
            return 0
        if len(prepared) == 1:
            one = prepared[0]
            q = self._maybe_enqueue_auto_identify(
                profile,
                raw_bgr,
                slot=one["slot"],
                crop_bgr=one["crop_bgr"],
                ocr_hint=one["ocr_hint"],
                bypass_throttle=bypass_throttle,
            )
            return 1 if q is not None else 0

        now = time.time()
        accepted: list[dict[str, Any]] = []
        with self._lock:
            if not bypass_throttle and (now - self._last_auto_id_at.get(gid, 0.0)) < 3.0:
                return 0
            cap = int(profile.get("daily_cloud_cap", 150))
            if cap > 0 and self._get_daily_count(gid) >= cap:
                return 0
            if len(self._pending_jobs) >= 10:
                return 0

            seen_batch_boss_keys: set[str] = set()
            seen_batch_feats: list[dict[str, np.ndarray]] = []
            for p in prepared:
                if p["is_boss_slot"] and p["boss_text_key"]:
                    seen_texts = self._seen_boss_texts.get(gid)
                    if (seen_texts and p["boss_text_key"] in seen_texts) or p["boss_text_key"] in seen_batch_boss_keys:
                        continue
                    seen_batch_boss_keys.add(p["boss_text_key"])
                else:
                    if self._is_seen_unknown(gid, p["feats"]):
                        continue
                    if any(compare_visual_features(p["feats"], prev) >= 0.84 for prev in seen_batch_feats):
                        continue
                    seen_batch_feats.append(p["feats"])

                if p["is_boss_slot"]:
                    crop_b64 = _encode_bgr_jpeg_b64(p["crop_bgr"], max_w=720, max_h=260, quality=92)
                else:
                    crop_b64 = _encode_bgr_jpeg_b64(p["crop_bgr"], max_w=256, max_h=256, quality=90)
                if not crop_b64:
                    continue
                accepted.append({**p, "crop_b64": crop_b64})

            if not accepted:
                return 0
            if len(accepted) == 1:
                one = accepted[0]
                ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
                existing_names = [e["name"] for e in self.load_entities(gid)]
                job_id = f"job_id_{uuid.uuid4().hex[:8]}"
                job_payload = {
                    "job_id": job_id,
                    "type": "auto_identify",
                    "game_id": gid,
                    "game_name": profile["display_name"],
                    "slot": one["slot"],
                    "crop_base64": one["crop_b64"],
                    "context_base64": ctx_b64,
                    "ocr_hint": one["ocr_hint"][:200],
                    "existing_names": existing_names[:40],
                    "_crop_bgr": one["crop_bgr"].copy(),
                    "_feats": one["feats"],
                }
                if one["is_boss_slot"] and one["boss_text_key"]:
                    self._seen_boss_texts.setdefault(gid, set()).add(one["boss_text_key"])
                else:
                    self._remember_unknown(gid, one["feats"])
                self._pending_jobs.append(job_payload)
                self._last_auto_id_at[gid] = now
                self._bump_daily_count(gid)
                single_event_slot = one["slot"]
                single_is_boss = one["is_boss_slot"]
                single_boss_names = one["boss_names"]
                batch_slot_labels: list[str] = []
            else:
                ctx_b64 = _encode_bgr_jpeg_b64(raw_bgr, max_w=960, max_h=540, quality=78)
                existing_names = [e["name"] for e in self.load_entities(gid)]
                job_id = f"job_idb_{uuid.uuid4().hex[:8]}"
                job_payload = {
                    "job_id": job_id,
                    "type": "auto_identify_batch",
                    "game_id": gid,
                    "game_name": profile["display_name"],
                    "context_base64": ctx_b64,
                    "existing_names": existing_names[:40],
                    "crops": [
                        {
                            "slot": item["slot"],
                            "crop_base64": item["crop_b64"],
                            "ocr_hint": item["ocr_hint"][:200],
                        }
                        for item in accepted
                    ],
                    "_slots_meta": [
                        {
                            "slot": item["slot"],
                            "crop_bgr": item["crop_bgr"].copy(),
                            "feats": item["feats"],
                        }
                        for item in accepted
                    ],
                }
                for item in accepted:
                    if item["is_boss_slot"] and item["boss_text_key"]:
                        self._seen_boss_texts.setdefault(gid, set()).add(item["boss_text_key"])
                    else:
                        self._remember_unknown(gid, item["feats"])
                self._pending_jobs.append(job_payload)
                self._last_auto_id_at[gid] = now
                self._bump_daily_count(gid)
                single_event_slot = ""
                single_is_boss = False
                single_boss_names = []
                batch_slot_labels = [item["slot"] for item in accepted]

        if single_event_slot:
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_identify",
                    "status": "queued",
                    "slot": single_event_slot,
                    "detail": f"偵測到 [{single_event_slot}] 未知{'Boss' if single_is_boss else '角色／物件'}{('（' + ' / '.join(single_boss_names) + '）') if single_boss_names else ''}，排入雲端聯網辨識...",
                }
            )
            return 1

        self._record_auto_event(
            {
                "game_id": gid,
                "type": "auto_identify",
                "status": "queued",
                "slot": ",".join(batch_slot_labels),
                "detail": f"打包 {len(batch_slot_labels)} 個未知欄位（{', '.join(batch_slot_labels)}），共用 1 張全圖排入批次聯網辨識...",
            }
        )
        return len(batch_slot_labels)
