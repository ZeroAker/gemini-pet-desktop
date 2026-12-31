"""Cloud teacher job completion, draft approval/dismissal, and flywheel summary mixin.

Public API: _FlywheelJobsMixin (composed into GameSampleStore by vision.game_samples).
Invariant: Safely merges teacher outputs into drafts/samples and re-exports LoRA JSONL on approval.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from vision.samples.config import (
    _ensure_wow_sample_keywords,
    _slug_game,
    sanitize_generic_label,
)
from vision.wow_vision import sanitize_wow_structured_state

logger = logging.getLogger("vision.game_samples")


class _FlywheelJobsMixin:
    def pop_next_job(self) -> dict[str, Any] | None:
        with self._lock:
            now = time.time()
            stale = [jid for jid, item in self._inflight_jobs.items() if (now - float(item.get("_popped_at", now))) > 90.0]
            for jid in stale:
                self._inflight_jobs.pop(jid, None)
            if not self._pending_jobs:
                return None
            job = self._pending_jobs.popleft()
            job["_popped_at"] = now
            self._inflight_jobs[job["job_id"]] = job
            return {k: v for k, v in job.items() if not k.startswith("_")}

    def complete_job(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            job = self._inflight_jobs.pop(str(job_id or "").strip(), None)
        if not job:
            return {"ok": False, "error": "找不到對應的 Teacher 標註任務"}

        gid = str(job.get("game_id") or "general")
        gname = str(job.get("game_name") or gid)
        thinking_level = str(
            (result.get("thinking_level") if isinstance(result, dict) else "")
            or job.get("thinking_level")
            or "MEDIUM"
        ).upper()
        model_used = str((result.get("model_used") if isinstance(result, dict) else "") or "")[:64]
        try:
            teacher_ms = int(round(float((result.get("elapsed_ms") if isinstance(result, dict) else 0) or 0)))
        except (TypeError, ValueError):
            teacher_ms = 0

        # Handle Thinking Level comparison jobs without mutating the saved dataset!
        cmp_id = str(job.get("_compare_id") or "")
        cmp_lvl = str(job.get("_compare_level") or thinking_level).upper()
        if cmp_id:
            with self._lock:
                sess = self._compare_sessions.get(cmp_id)
                if sess is not None:
                    if not isinstance(result, dict) or not result.get("ok"):
                        sess["results"][cmp_lvl] = {
                            "status": "error",
                            "error": str((result or {}).get("error") or "標註失敗")[:160],
                            "elapsed_ms": teacher_ms,
                            "model_used": model_used,
                        }
                    else:
                        raw_lbl = result.get("label") if isinstance(result.get("label"), dict) else {}
                        clean_lbl = (
                            _ensure_wow_sample_keywords(sanitize_wow_structured_state(raw_lbl), gid)
                            if gid.startswith("wow")
                            else sanitize_generic_label(raw_lbl)
                        )
                        sess["results"][cmp_lvl] = {
                            "status": "done",
                            "confidence": round(float(result.get("confidence") or 0.0), 3),
                            "scene_type": str(result.get("scene_type") or "other"),
                            "correction_note": redact_sensitive_text(str(result.get("correction_note") or "")).strip()[:180],
                            "elapsed_ms": teacher_ms,
                            "model_used": model_used,
                            "label": clean_lbl,
                        }
            return {"ok": True, "action": "compare_recorded", "compare_id": cmp_id, "thinking_level": cmp_lvl}

        if not isinstance(result, dict) or not result.get("ok"):
            err_msg = str((result or {}).get("error") or "Teacher 標註失敗")[:160]
            self._record_event({"game_id": gid, "status": "error", "detail": err_msg})
            return {"ok": False, "error": err_msg}

        label = result.get("label") if isinstance(result.get("label"), dict) else {}
        try:
            conf = float(result.get("confidence") or 0.0)
        except (TypeError, ValueError):
            conf = 0.0
        scene_type = str(result.get("scene_type") or "other").strip().lower()
        if scene_type not in VALID_SCENE_TYPES:
            scene_type = "other"
        note = redact_sensitive_text(str(result.get("correction_note") or "")).strip()[:160]
        bgr = job.get("_bgr")

        if not label or conf < 0.50 or bgr is None:
            self._record_event(
                {
                    "game_id": gid,
                    "status": "ignored",
                    "detail": f"略過低品質／過渡畫面（[{thinking_level}] 信心 {int(round(conf * 100))}%）",
                }
            )
            return {"ok": True, "action": "ignored", "confidence": conf}

        cfg = self.load_config()
        auto_th = float(cfg.get("auto_approve_threshold", 0.90))
        manual_hint = str(job.get("manual_hint") or "").strip()
        replace_sid = str(job.get("_replace_sample_id") or "").strip()
        replace_did = str(job.get("_replace_draft_id") or "").strip()
        if replace_did:
            self.dismiss_draft(replace_did)
        if manual_hint and not note:
            note = f"人工補充：{manual_hint[:120]}"
        elif manual_hint and manual_hint[:20] not in note:
            note = f"{note} ｜ 人工補充：{manual_hint[:80]}"[:160]

        if conf >= auto_th or bool(replace_sid):
            saved = self.save_sample(
                game_id=gid,
                game_name=gname,
                ground_truth=label,
                bgr=bgr,
                scene_type=scene_type,
                source="teacher_manual" if manual_hint else "teacher_auto",
                pinned=bool(job.get("_replace_pinned", False)),
                note=note,
                ground_truth_hints=str(job.get("ground_truth_hints") or ""),
                manual_hint=manual_hint,
                sample_id=replace_sid,
                thinking_level=thinking_level,
                model_used=model_used,
                teacher_ms=teacher_ms,
            )
            ms_tag = f" {teacher_ms}ms" if teacher_ms > 0 else ""
            self._record_event(
                {
                    "game_id": gid,
                    "status": "auto_approved",
                    "detail": f"✅ Teacher [{thinking_level}{ms_tag}] {'已覆寫更新' if replace_sid else '自動入庫'} [{gname}/{scene_type}]（{int(round(conf * 100))}%）{(' · ' + note[:48]) if note else ''}",
                }
            )
            return {"ok": True, "action": "auto_approved", "sample": saved}

        # 0.50 <= conf < auto_th -> save to drafts.json for 1-click review in /debug
        did = f"drf_{gid}_{int(time.time())}_{uuid.uuid4().hex[:5]}"
        enc_bytes = self._encode_sample_jpeg(bgr, max_w=1024, quality=82)
        with self._lock:
            self.draft_images_dir.mkdir(parents=True, exist_ok=True)
            (self.draft_images_dir / f"{did}.jpg").write_bytes(enc_bytes)
            is_wow = gid.startswith("wow")
            sanitized_lbl = (
                _ensure_wow_sample_keywords(sanitize_wow_structured_state(label), gid)
                if is_wow
                else sanitize_generic_label(label)
            )
            draft = {
                "id": did,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "game_id": gid,
                "game_name": gname,
                "scene_type": scene_type,
                "confidence": round(conf, 3),
                "thinking_level": thinking_level,
                "model_used": model_used,
                "teacher_ms": teacher_ms,
                "correction_note": note,
                "ground_truth_hints": str(job.get("ground_truth_hints") or "")[:1200],
                "manual_hint": manual_hint[:600],
                "student_draft": str(job.get("student_draft") or "")[:400],
                "ground_truth": sanitized_lbl,
            }
            drafts = list(reversed(self.load_drafts()))
            drafts.append(draft)
            self._save_drafts(drafts)
        self._record_event(
            {
                "game_id": gid,
                "status": "draft_saved",
                "detail": f"🟡 待審核 Teacher 草稿 [{gname}/{scene_type}]（{int(round(conf * 100))}%）",
            }
        )
        return {"ok": True, "action": "draft_saved", "draft": draft}

    def approve_draft(self, draft_id: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            all_drafts = list(reversed(self.load_drafts()))
            target = None
            kept: list[dict[str, Any]] = []
            for d in all_drafts:
                if d.get("id") == draft_id:
                    target = d
                else:
                    kept.append(d)
            if target is None:
                return {"ok": False, "error": "找不到該待審核草稿"}

            img_path = self.draft_images_dir / f"{draft_id}.jpg"
            if not img_path.exists():
                return {"ok": False, "error": "草稿圖片已遺失"}
            bgr = cv2.imdecode(np.fromfile(str(img_path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                return {"ok": False, "error": "無法讀取草稿圖片"}

            ov = overrides if isinstance(overrides, dict) else {}
            gt = dict(target.get("ground_truth") or {})
            if isinstance(ov.get("ground_truth"), dict):
                gt.update(ov["ground_truth"])
            if isinstance(ov.get("summary"), str) and ov["summary"].strip():
                gt["summary"] = ov["summary"].strip()
            if isinstance(ov.get("visual_scene"), str):
                gt["visual_scene"] = ov["visual_scene"].strip()
            if "visible_evidence" in ov:
                gt["visible_evidence"] = ov["visible_evidence"]

            saved = self.save_sample(
                game_id=str(target.get("game_id") or "general"),
                game_name=str(target.get("game_name") or ""),
                ground_truth=gt,
                bgr=bgr,
                scene_type=str(ov.get("scene_type") or target.get("scene_type") or "other"),
                source="teacher_reviewed",
                pinned=bool(ov.get("pinned", False)),
                note=str(ov.get("note") or target.get("correction_note") or ""),
                ground_truth_hints=str(target.get("ground_truth_hints") or ""),
            )
            try:
                img_path.unlink()
            except OSError:
                pass
            self._save_drafts(kept)
            self._record_event(
                {
                    "game_id": saved["game_id"],
                    "status": "approved",
                    "detail": f"✅ 已人工確認收入範例庫 [{saved['game_name']}]",
                }
            )
            return {"ok": True, "sample": saved}

    def dismiss_draft(self, draft_id: str) -> bool:
        with self._lock:
            all_drafts = list(reversed(self.load_drafts()))
            kept = [d for d in all_drafts if d.get("id") != draft_id]
            if len(kept) == len(all_drafts):
                return False
            p = self.draft_images_dir / f"{draft_id}.jpg"
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
            self._save_drafts(kept)
            return True

    def get_summary(self, game_id: str = "") -> dict[str, Any]:
        all_samples = self._load_samples()
        all_drafts = self.load_drafts()
        by_game: dict[str, int] = {}
        for s in all_samples:
            g = str(s.get("game_id") or "general")
            by_game[g] = by_game.get(g, 0) + 1
        with self._lock:
            events = list(self._events)[:12]
            queued = len(self._pending_jobs)
            inflight = len(self._inflight_jobs)
            daily_used = self._get_daily_teacher_used()
        return {
            "ok": True,
            "config": self.load_config(),
            "total_samples": len(all_samples),
            "by_game": by_game,
            "total_drafts": len(all_drafts),
            "pending_jobs": queued,
            "inflight_jobs": inflight,
            "daily_teacher_used": daily_used,
            "dataset_path": str(self.dataset_path),
            "samples": self.list_samples(game_id),
            "drafts": self.load_drafts(game_id),
            "recent_events": events,
        }
