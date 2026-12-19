from __future__ import annotations

import base64
from collections import deque
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text
from vision.visual_embedder import DinoV2OnnxEmbedder, is_informative_crop
from vision.wow_vision import sanitize_wow_structured_state

logger = logging.getLogger("vision.game_samples")

VALID_MOOD_HINTS = ("idle", "happy", "caring", "thinking", "excited", "surprised", "teasing")
VALID_SCENE_TYPES = ("combat", "exploration", "dialogue", "driving", "boss", "city", "menu", "ui", "cutscene", "other")
VALID_THINKING_LEVELS = ("LOW", "MEDIUM", "HIGH")


def _ensure_wow_sample_keywords(gt: dict[str, Any], game_id: str) -> dict[str, Any]:
    """Guarantee every WoW training sample carries clean non-empty keywords so LoRA never learns empty keywords."""
    if not isinstance(gt, dict):
        return gt
    existing = [
        str(k).strip().lower()[:32]
        for k in (gt.get("keywords") or [])
        if isinstance(k, str) and str(k).strip()
    ]
    out: list[str] = []
    for k in existing:
        if k not in out:
            out.append(k)
    if len(out) < 2:
        candidates: list[str] = ["wow"]
        if game_id and game_id != "wow":
            candidates.append(game_id.lower()[:32])
        zone = str(gt.get("zone_name") or "").strip().lower()[:32]
        if zone:
            candidates.append(zone)
        tgt = gt.get("target_entity") if isinstance(gt.get("target_entity"), dict) else {}
        t_name = str(tgt.get("name") or "").strip().lower()[:32]
        if t_name and str(tgt.get("kind") or "") not in ("", "none"):
            candidates.append(t_name)
        scene = str(gt.get("scene_mode") or "").strip().lower()[:32]
        if scene and scene != "other":
            candidates.append(scene)
        for c in candidates:
            if c and c not in out:
                out.append(c)
            if len(out) >= 5:
                break
    gt["keywords"] = out[:5]
    return gt


def get_default_flywheel_config() -> dict[str, Any]:
    return {
        "auto_harvest_enabled": True,
        "auto_teacher_label": True,
        "harvest_interval_sec": 45,
        "diversity_sim_threshold": 0.88,
        "auto_approve_threshold": 0.90,
        "daily_teacher_cap": 40,
        "teacher_thinking_level": "MEDIUM",
        "use_dynamic_few_shot": True,
        "max_few_shot": 1,
    }


def sanitize_flywheel_config(raw: Any) -> dict[str, Any]:
    base = get_default_flywheel_config()
    if not isinstance(raw, dict):
        return base

    def _flt(key: str, default: float, lo: float, hi: float) -> float:
        try:
            v = float(raw.get(key, default))
            if np.isfinite(v):
                return max(lo, min(hi, v))
        except (TypeError, ValueError):
            pass
        return default

    try:
        cap = int(round(float(raw.get("daily_teacher_cap", base["daily_teacher_cap"]))))
    except (TypeError, ValueError):
        cap = base["daily_teacher_cap"]
    cap = 0 if cap <= 0 else min(500, cap)

    raw_think = str(raw.get("teacher_thinking_level") or base["teacher_thinking_level"]).strip().upper()
    thinking_level = raw_think if raw_think in VALID_THINKING_LEVELS else "MEDIUM"

    return {
        "auto_harvest_enabled": bool(raw.get("auto_harvest_enabled", base["auto_harvest_enabled"])),
        "auto_teacher_label": bool(raw.get("auto_teacher_label", base["auto_teacher_label"])),
        "harvest_interval_sec": int(round(_flt("harvest_interval_sec", base["harvest_interval_sec"], 15.0, 600.0))),
        "diversity_sim_threshold": round(_flt("diversity_sim_threshold", base["diversity_sim_threshold"], 0.70, 0.98), 2),
        "auto_approve_threshold": round(_flt("auto_approve_threshold", base["auto_approve_threshold"], 0.65, 0.99), 2),
        "daily_teacher_cap": cap,
        "teacher_thinking_level": thinking_level,
        "use_dynamic_few_shot": bool(raw.get("use_dynamic_few_shot", base["use_dynamic_few_shot"])),
        "max_few_shot": int(round(_flt("max_few_shot", base["max_few_shot"], 0.0, 2.0))),
    }


_NOISE_EVIDENCE_RE = re.compile(
    r"^\s*(?:uid|player\s*id|account\s*id|server\s*id|ping|fps|latency|ms)\s*[:：=]?\s*[\dA-Za-z._-]+\s*$",
    re.IGNORECASE,
)
_NOISE_KEYWORDS = {"uid", "fps", "ping", "latency", "watermark", "serverid", "playerid"}


def sanitize_generic_label(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    ev_raw = src.get("visible_evidence")
    evidence: list[str] = []
    if isinstance(ev_raw, list):
        for item in ev_raw[:6]:
            if isinstance(item, str) and item.strip():
                cl = redact_sensitive_text(item).strip()[:95]
                if cl and not _NOISE_EVIDENCE_RE.match(cl):
                    evidence.append(cl)
                    if len(evidence) >= 4:
                        break
    elif isinstance(ev_raw, str) and ev_raw.strip():
        for line in re.split(r"[\n｜|]+", ev_raw):
            cl = redact_sensitive_text(line).strip()[:95]
            if cl and not _NOISE_EVIDENCE_RE.match(cl):
                evidence.append(cl)
                if len(evidence) >= 4:
                    break

    summary = redact_sensitive_text(str(src.get("summary") or "")).strip()[:220]
    kw_raw = src.get("keywords")
    keywords: list[str] = []
    if isinstance(kw_raw, list):
        for k in kw_raw[:6]:
            if isinstance(k, str) and k.strip():
                ck = redact_sensitive_text(k).strip().lower()[:32]
                if ck and ck not in _NOISE_KEYWORDS and ck not in keywords:
                    keywords.append(ck)
                    if len(keywords) >= 5:
                        break
    elif isinstance(kw_raw, str) and kw_raw.strip():
        for k in re.split(r"[,，、\s]+", kw_raw):
            ck = redact_sensitive_text(k).strip().lower()[:32]
            if ck and ck not in _NOISE_KEYWORDS and ck not in keywords:
                keywords.append(ck)
                if len(keywords) >= 5:
                    break

    mood = str(src.get("mood_hint") or "thinking").strip().lower()
    if mood not in VALID_MOOD_HINTS:
        mood = "thinking"

    return {
        "visible_evidence": evidence,
        "summary": summary,
        "keywords": keywords,
        "mood_hint": mood,
        "should_react": bool(src.get("should_react", True)),
    }


def _slug_game(raw: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower()).strip("-_")
    return s[:36] or "general"


def _extract_scene_embedding(
    bgr: np.ndarray,
    neural_embedder: DinoV2OnnxEmbedder | None = None,
) -> np.ndarray | None:
    """Compact full-frame scene embedding for diversity filtering & dynamic Few-Shot retrieval."""
    if bgr is None or bgr.size == 0:
        return None
    if neural_embedder is not None and neural_embedder.ready:
        emb = neural_embedder.embed(bgr, trim_border=False)
        if emb is not None:
            return emb
    # Lightweight OpenCV fallback (8x8 LAB + 16x8 HSV)
    img96 = cv2.resize(bgr, (96, 96), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(img96, cv2.COLOR_BGR2LAB).astype(np.float32)
    cells = lab.reshape(6, 16, 6, 16, 3).transpose(0, 2, 1, 3, 4).reshape(36, 256, 3).mean(axis=1).ravel()
    hsv = cv2.cvtColor(img96, cv2.COLOR_BGR2HSV)
    hh = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]).astype(np.float32).ravel()
    vec = np.concatenate([cells / (np.linalg.norm(cells) + 1e-6), hh / (np.linalg.norm(hh) + 1e-6)]).astype(np.float32)
    vec /= float(np.linalg.norm(vec)) + 1e-6
    return vec


class GameSampleStore:
    """Stage B Multi-Game Golden Sample Store, Auto-Harvest Flywheel, Dynamic Few-Shot & LoRA JSONL Exporter.

    Stored under Documents\\GeminiPetWorkspace\\game_samples\\ (outside repo).
    Supports ALL games (e.g. nte, wow-forever, wow-retail, and any user-added game profile).
    """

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

    # ==================== FLYWHEEL: AUTO-HARVEST + TEACHER DISTILLATION ====================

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
