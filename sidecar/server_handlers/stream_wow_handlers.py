"""Request handlers for health/status, WoW telemetry, stream sync, and bubble outcome endpoints.

Public API: handle_status, handle_wow_telemetry, handle_stream_sync, handle_logs_outcome.
Invariant: Uses injected ctx and send_json callback; holds no route literals.
"""
from __future__ import annotations

import time
from typing import Any, Callable
from urllib.parse import parse_qs


def handle_status(ctx: Any, send_json: Callable[[int, dict[str, Any]], None]) -> None:
    status = ctx.vlm.check_status()
    stream_st = ctx.stream_watcher.get_status()
    status["captureBackend"] = ctx.capturer.backend_name
    status["cropMode"] = ctx.settings.capture.crop_mode
    status["wowSamplesCount"] = len(ctx.game_samples.list_wow_samples())
    status["atlasEntitiesCount"] = sum(p.get("entity_count", 0) for p in ctx.game_atlas.list_profiles_summary())
    status["atlasBackend"] = ctx.visual_embedder.backend_name
    status["multiSamplesCount"] = len(ctx.game_samples.list_samples())
    status["multiDraftsCount"] = len(ctx.game_samples.load_drafts())
    status["streamActive"] = stream_st["active"]
    status["streamPipelineMode"] = stream_st["config"].get("pipeline_mode", "single_pass")
    status["streamMode"] = stream_st["config"]["stage1_mode"]
    status["ok"] = True
    send_json(200, status)


def handle_wow_telemetry(ctx: Any, query_str: str, send_json: Callable[[int, dict[str, Any]], None]) -> None:
    qs = parse_qs(query_str)
    force_ref = "refresh=1" in query_str
    delay_sec = 0.0
    if "delay" in qs and qs["delay"]:
        try:
            delay_sec = max(0.0, min(10.0, float(qs["delay"][0])))
        except ValueError:
            delay_sec = 0.0
    if delay_sec > 0:
        time.sleep(delay_sec)
        force_ref = True
    send_json(200, ctx.get_live_wow_telemetry(force_refresh=force_ref))


def handle_stream_sync(ctx: Any, body: dict[str, Any], send_json: Callable[[int, dict[str, Any]], None]) -> None:
    active = bool(body.get("active", False))
    overrides = {
        k: body.get(k)
        for k in (
            "sensitivity", "max_width", "max_height", "crop_mode",
            "privacy_keywords", "app_hints", "vlm_prompts",
            "ollama_url", "model", "react_cooldown_sec", "paused",
        )
        if k in body
    }
    send_json(200, ctx.stream_watcher.set_runtime_active(active, overrides))


def handle_logs_outcome(ctx: Any, body: dict[str, Any], send_json: Callable[[int, dict[str, Any]], None]) -> None:
    raw_lat = body.get("latency_ms")
    lat_val = float(raw_lat) if isinstance(raw_lat, (int, float)) else None
    out_log_id = str(body.get("log_id") or "")
    out_status = str(body.get("status") or "")
    updated = ctx.update_log_bubble_outcome(
        log_id=out_log_id,
        frame_id=str(body.get("frame_id") or ""),
        status=out_status,
        reason=str(body.get("reason") or ""),
        reply=str(body.get("reply") or ""),
        model_used=str(body.get("model_used") or ""),
        latency_ms=lat_val,
        reaction_id=str(body.get("reaction_id") or ""),
    )
    cooldown_adjusted = False
    if updated and out_status.strip().lower() == "ai_quiet":
        cooldown_adjusted = ctx.stream_watcher.on_bubble_outcome(
            log_id=out_log_id,
            status=out_status,
        )
    send_json(200, {"ok": True, "updated": updated, "cooldown_adjusted": cooldown_adjusted})
