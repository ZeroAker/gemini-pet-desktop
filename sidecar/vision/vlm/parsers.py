"""Pure JSON extraction and response sanitization helpers for Ollama VLM outputs.

Strips <think> blocks, code fences, and sensitive text via vision.privacy.redact_sensitive_text.
"""
from __future__ import annotations

import json
import re
from typing import Any

from vision.privacy import redact_sensitive_text
from vision.vlm.prompts import GAME_SCENE_MODES, SCENE_TENSIONS, SCOUT_EVENT_TYPES


def parse_json_content(raw_text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_text or ""), flags=re.IGNORECASE).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, dict):
            return parsed
    raise RuntimeError(f"Ollama returned non-JSON content: {cleaned[:160]}")


def sanitize_capture_response(parsed: dict[str, Any]) -> dict[str, Any]:
    parsed["summary"] = redact_sensitive_text(str(parsed.get("summary", "")))
    raw_ev = parsed.get("visible_evidence")
    if isinstance(raw_ev, list):
        parsed["visible_evidence"] = [
            redact_sensitive_text(str(e)).strip()[:90]
            for e in raw_ev
            if isinstance(e, str) and str(e).strip()
        ][:4]
    else:
        parsed["visible_evidence"] = []
    raw_kw = parsed.get("keywords")
    if isinstance(raw_kw, list):
        parsed["keywords"] = [
            redact_sensitive_text(str(k)).strip().lower()[:32]
            for k in raw_kw
            if isinstance(k, str) and str(k).strip()
        ][:5]
    else:
        parsed["keywords"] = []
    return parsed


def sanitize_proactive_response(
    parsed: dict[str, Any],
    *,
    extra_tags: list[str] | None,
    is_game_mode: bool,
    sens_key: str,
) -> dict[str, Any]:
    parsed["summary"] = redact_sensitive_text(str(parsed.get("summary", "")))
    raw_ev = parsed.get("visible_evidence")
    if isinstance(raw_ev, list):
        parsed["visible_evidence"] = [
            redact_sensitive_text(str(e)).strip()[:90]
            for e in raw_ev
            if isinstance(e, str) and str(e).strip()
        ][:4]
    else:
        parsed["visible_evidence"] = []
    raw_kw = parsed.get("keywords")
    merged_kw: list[str] = []
    seen_kw: set[str] = set()
    for src in (extra_tags or [], raw_kw if isinstance(raw_kw, list) else []):
        for k in src:
            if not isinstance(k, str):
                continue
            clean_k = redact_sensitive_text(k).strip().lower()[:32]
            if clean_k and clean_k not in seen_kw:
                seen_kw.add(clean_k)
                merged_kw.append(clean_k)
                if len(merged_kw) >= 5:
                    break
        if len(merged_kw) >= 5:
            break
    parsed["keywords"] = merged_kw
    if is_game_mode:
        raw_gsm = str(parsed.get("game_scene_mode") or "other").strip().lower()
        parsed["game_scene_mode"] = raw_gsm if raw_gsm in GAME_SCENE_MODES else "other"
        raw_ten = str(parsed.get("tension") or "mid").strip().lower()
        parsed["tension"] = raw_ten if raw_ten in SCENE_TENSIONS else "mid"
        if parsed["game_scene_mode"] == "loading":
            parsed["should_react"] = False
    # In chatty mode, if the VLM found concrete visible_evidence & summary, default to reacting (except loading)
    if (
        sens_key == "chatty"
        and parsed["visible_evidence"]
        and parsed["summary"]
        and parsed.get("game_scene_mode") != "loading"
    ):
        parsed["should_react"] = True
    return parsed


def sanitize_scout_response(parsed: dict[str, Any]) -> dict[str, Any]:
    trigger = bool(parsed.get("trigger", False))
    event_type = str(parsed.get("event_type") or "none").strip().lower()
    if event_type not in SCOUT_EVENT_TYPES:
        event_type = "interesting_moment" if trigger else "none"
    if event_type == "none":
        trigger = False
    reason = redact_sensitive_text(str(parsed.get("reason") or "")).strip()[:40]
    return {"trigger": trigger, "event_type": event_type, "reason": reason}
