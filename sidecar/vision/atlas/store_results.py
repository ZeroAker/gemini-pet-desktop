"""Game Atlas cloud auto-calibration and batch-identify job completion mixin.

Public API: _AtlasResultsMixin (composed into GameAtlasStore by vision.game_atlas).
Invariant: Safely merges validated teacher identifications and updates pending review queues.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import cv2
import numpy as np

from vision.atlas.config import (
    ENTITY_CATEGORIES,
    GAME_ROI_DEFAULT_MODES,
    GAME_ROI_SLOTS,
    _box_iou,
    _sanitize_box,
)
from vision.atlas.visual_checks import crop_normalized_box
from vision.visual_embedder import (
    compare_visual_features,
    extract_visual_features,
    is_clean_portrait_for_auto_learn,
    is_informative_crop,
)

logger = logging.getLogger("vision.game_atlas")


class _AtlasResultsMixin:
    def _process_identify_result(
        self,
        gid: str,
        prof: dict[str, Any],
        slot: str,
        crop_bgr: Any,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        raw_list = result.get("entities")
        items_to_process: list[dict[str, Any]] = (
            [it for it in raw_list[:4] if isinstance(it, dict)]
            if isinstance(raw_list, list) and len(raw_list) > 0
            else [result]
        )
        enroll_th = float(prof.get("auto_enroll_threshold", 0.85))
        enrolled_entities: list[dict[str, Any]] = []
        pending_candidates: list[dict[str, Any]] = []
        seen_item_names: set[str] = set()
        best_conf = 0.0
        last_ignored_action = "ignored"
        cached_tag = " · 快取命中" if result.get("cached") else ""

        for item in items_to_process:
            name = redact_sensitive_text(str(item.get("name") or "")).strip()[:60]
            try:
                conf = float(item.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.0
            best_conf = max(best_conf, conf)
            category = str(item.get("category") or ("boss" if slot in BOSS_SLOT_NAMES else "character")).strip().lower()
            if category not in ENTITY_CATEGORIES:
                category = "boss" if slot in BOSS_SLOT_NAMES else "character"
            aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
            lore = redact_sensitive_text(str(item.get("lore") or "")).strip()[:240]
            tags = item.get("tags") if isinstance(item.get("tags"), list) else []
            reason = redact_sensitive_text(str(item.get("reason") or result.get("reason") or "")).strip()[:140]

            if not name or conf < 0.40:
                continue
            nkey = name.lower()
            if nkey in seen_item_names:
                continue
            seen_item_names.add(nkey)

            # Slot-category guard: prevent BOSS slots from mis-enrolling playable party characters or vice versa
            if slot in BOSS_SLOT_NAMES and category == "character":
                last_ignored_action = "ignored_category_mismatch"
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 略過誤判為玩家角色「{name}」的結果{cached_tag}",
                    }
                )
                continue
            if slot in PORTRAIT_SLOT_NAMES and category in ("location", "ui"):
                last_ignored_action = "ignored_category_mismatch"
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "ignored",
                        "slot": slot,
                        "detail": f"[{slot}] 略過非角色介面／場景結果（{name}）{cached_tag}",
                    }
                )
                continue

            if conf >= enroll_th:
                saved_ent = self.upsert_entity(
                    game_id=gid,
                    name=name,
                    category=category,
                    aliases=aliases,
                    lore=lore,
                    tags=tags,
                    crop_bgr=crop_bgr,
                    auto_learned=True,
                )
                enrolled_entities.append(saved_ent)
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "auto_enrolled",
                        "slot": slot,
                        "name": saved_ent["name"],
                        "confidence": round(conf, 3),
                        "detail": f"✅ 自動入庫「{saved_ent['name']}」（信心 {int(round(conf * 100))}%{cached_tag}）｜ {lore[:48]}",
                    }
                )
            else:
                # 0.40 <= conf < enroll_th -> save to pending candidates for 1-click user review in /debug
                cand_id = f"cand_{uuid.uuid4().hex[:8]}"
                img_fname = ""
                if crop_bgr is not None and crop_bgr.size > 0:
                    pdir = self._pending_images_dir(gid)
                    pdir.mkdir(parents=True, exist_ok=True)
                    ok_enc, buf = cv2.imencode(".jpg", crop_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                    if ok_enc:
                        img_fname = f"{cand_id}.jpg"
                        (pdir / img_fname).write_bytes(buf.tobytes())
                cand = {
                    "id": cand_id,
                    "game_id": gid,
                    "slot": slot,
                    "name": name,
                    "category": category,
                    "aliases": aliases[:8],
                    "lore": lore,
                    "tags": tags[:6],
                    "confidence": round(conf, 3),
                    "reason": reason,
                    "image": img_fname,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                with self._lock:
                    cands = self.load_pending_candidates(gid)
                    cands.append(cand)
                    self._save_pending_candidates(gid, cands)
                pending_candidates.append(cand)
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_identify",
                        "status": "pending_review",
                        "slot": slot,
                        "name": name,
                        "confidence": round(conf, 3),
                        "detail": f"🟡 待確認候選「{name}」（信心 {int(round(conf * 100))}% < {int(round(enroll_th * 100))}%{cached_tag}）",
                    }
                )

        if enrolled_entities:
            return {
                "ok": True,
                "action": "auto_enrolled",
                "entity": enrolled_entities[0],
                "entities": enrolled_entities,
                "pending_candidates": pending_candidates,
                "confidence": best_conf,
            }
        if pending_candidates:
            return {
                "ok": True,
                "action": "pending_review",
                "candidate": pending_candidates[0],
                "candidates": pending_candidates,
                "confidence": best_conf,
            }
        if last_ignored_action == "ignored":
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_identify",
                    "status": "ignored",
                    "slot": slot,
                    "detail": f"[{slot}] 非有效角色／信心過低（{int(round(best_conf * 100))}%{cached_tag}），已略過",
                }
            )
        return {"ok": True, "action": last_ignored_action, "confidence": best_conf}

    def complete_job(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            job = self._inflight_jobs.pop(str(job_id or "").strip(), None)
        if not job:
            return {"ok": False, "error": "找不到對應的自動化任務（可能已逾時或完成）"}

        jtype = job.get("type")
        gid = str(job.get("game_id") or "")
        prof = self.get_profile(gid)
        if not prof:
            return {"ok": False, "error": f"找不到遊戲設定檔 {gid}"}

        has_partial_batch_results = (
            jtype == "auto_identify_batch"
            and isinstance(result, dict)
            and isinstance(result.get("results"), list)
            and len(result["results"]) > 0
        )
        if not isinstance(result, dict) or (not result.get("ok") and not has_partial_batch_results):
            err_msg = str((result or {}).get("error") or "雲端識別失敗")[:160]
            self._record_auto_event({"game_id": gid, "type": jtype, "status": "error", "detail": err_msg})
            return {"ok": False, "error": err_msg}

        if jtype == "auto_calibrate":
            raw_rois = result.get("rois") if isinstance(result.get("rois"), dict) else {}
            merged_rois = dict(prof.get("rois") or {})
            added = 0
            for k, v in raw_rois.items():
                slot = str(k or "").strip().upper()
                box = _sanitize_box(v)
                if slot in GAME_ROI_SLOTS and box is not None:
                    merged_rois[slot] = box
                    added += 1
            # Remove duplicate ACTIVE_CHAR if it overlaps one of SQUAD_1..4 so switching characters stays dynamic
            if "ACTIVE_CHAR" in merged_rois:
                ac_box = merged_rois["ACTIVE_CHAR"]
                if any(
                    s in merged_rois and _box_iou(ac_box, merged_rois[s]) >= 0.65
                    for s in ("SQUAD_1", "SQUAD_2", "SQUAD_3", "SQUAD_4")
                ):
                    merged_rois.pop("ACTIVE_CHAR", None)
            if added > 0:
                saved = self.save_profile({**prof, "rois": merged_rois})
                notes = str(result.get("notes") or "")
                self._record_auto_event(
                    {
                        "game_id": gid,
                        "type": "auto_calibrate",
                        "status": "done",
                        "detail": f"自動框選完成（{added} 個 ROI：{', '.join(sorted(merged_rois.keys()))}）{(' · ' + notes) if notes else ''}",
                    }
                )
                return {"ok": True, "action": "calibrated", "added_rois": added, "profile": saved}
            self._record_auto_event(
                {
                    "game_id": gid,
                    "type": "auto_calibrate",
                    "status": "empty",
                    "detail": "此畫面未偵測到明確 HUD 角色欄，稍後進入遊戲主畫面會再嘗試",
                }
            )
            return {"ok": True, "action": "no_rois_found", "added_rois": 0}

        if jtype == "auto_identify":
            return self._process_identify_result(
                gid,
                prof,
                str(job.get("slot") or ""),
                job.get("_crop_bgr"),
                result,
            )

        if jtype == "auto_identify_batch":
            slots_meta = list(job.get("_slots_meta") or [])
            raw_results = result.get("results") if isinstance(result.get("results"), list) else []
            by_slot: dict[str, dict[str, Any]] = {}
            for entry in raw_results:
                if isinstance(entry, dict):
                    skey = str(entry.get("slot") or "").strip().upper()
                    if skey and skey not in by_slot:
                        by_slot[skey] = entry

            outcomes: list[dict[str, Any]] = []
            enrolled_total = 0
            pending_total = 0
            errors_total = 0
            for meta in slots_meta:
                slot = str(meta.get("slot") or "")
                slot_res = by_slot.get(slot.strip().upper())
                if not slot_res or not slot_res.get("ok"):
                    errors_total += 1
                    err_msg = str((slot_res or {}).get("error") or result.get("error") or "批次未回傳此欄位結果")[:140]
                    self._record_auto_event(
                        {
                            "game_id": gid,
                            "type": "auto_identify",
                            "status": "error",
                            "slot": slot,
                            "detail": f"[{slot}] {err_msg}",
                        }
                    )
                    outcomes.append({"slot": slot, "ok": False, "error": err_msg})
                    continue
                out = self._process_identify_result(gid, prof, slot, meta.get("crop_bgr"), slot_res)
                if out.get("action") == "auto_enrolled":
                    enrolled_total += len(out.get("entities") or [])
                elif out.get("action") == "pending_review":
                    pending_total += len(out.get("candidates") or [])
                outcomes.append({"slot": slot, **out})

            return {
                "ok": enrolled_total > 0 or pending_total > 0 or errors_total < len(slots_meta),
                "action": "batch_completed",
                "cache_hits": int(result.get("cache_hits") or 0),
                "misses_processed": int(result.get("misses_processed") or 0),
                "enrolled_count": enrolled_total,
                "pending_count": pending_total,
                "error_count": errors_total,
                "results": outcomes,
            }

        return {"ok": False, "error": f"未知任務類型：{jtype}"}
