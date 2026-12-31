"""Flywheel configuration defaults, sanitizers, keyword hygiene, and embedding helpers.

Public API: VALID_* constants, get_default_flywheel_config, sanitize_flywheel_config, sanitize_generic_label.
Invariant: Pure helpers plus deterministic cv2/ONNX embedding extraction (no disk persistence).
"""
from __future__ import annotations

import logging
import re
from typing import Any

import cv2
import numpy as np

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
