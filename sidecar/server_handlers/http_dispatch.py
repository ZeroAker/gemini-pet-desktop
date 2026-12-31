"""HTTP GET/POST endpoint implementations dispatched from server.py route tables.

Public API: GET_HANDLERS / POST_HANDLERS / handle_get / handle_post.
Invariant: Holds zero "/v1/..." route literals; server.py owns the literal route dispatch tables.
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import parse_qs

from server_handlers.samples_handlers import (
    handle_sample_save,
    handle_sample_teacher_now,
    handle_wow_sample_save,
)
from server_handlers.stream_wow_handlers import (
    handle_logs_outcome,
    handle_status,
    handle_stream_sync,
    handle_wow_telemetry,
)
from vision.debug_ui import DEBUG_HTML

SendJson = Callable[[int, dict[str, Any]], None]
SendJpeg = Callable[[bytes], None]
SendHtml = Callable[[int, str], None]


def _serve_jpeg(raw: bytes | None, err: str, send_json: SendJson, send_jpeg: SendJpeg) -> None:
    if not raw:
        send_json(404, {"ok": False, "error": err})
        return
    send_jpeg(raw)


def _split_pair(prefix: str, path_only: str, err: str, send_json: SendJson) -> tuple[str, str] | None:
    parts = path_only[len(prefix) :].strip("/").split("/", 1)
    if len(parts) != 2:
        send_json(400, {"ok": False, "error": err})
        return None
    return parts[0], parts[1]


def dispatch_get_route(
    key: str,
    ctx: Any,
    path_only: str,
    query_str: str,
    prefix: str,
    send_html: SendHtml,
    send_jpeg: SendJpeg,
    send_json: SendJson,
) -> None:
    qs = parse_qs(query_str)
    gid = str((qs.get("game_id") or [""])[0]).strip()
    if key == "debug":
        send_html(200, DEBUG_HTML)
    elif key == "latest_frame":
        _serve_jpeg(ctx.get_latest_frame_jpeg(), "No frame in RAM yet", send_json, send_jpeg)
    elif key == "frame":
        cached = ctx.get_cached_frame(path_only[len(prefix) :].strip())
        if not cached:
            send_json(404, {"ok": False, "error": "Frame not found in RAM"})
        else:
            send_jpeg(cached["raw_jpeg"] if "raw=1" in query_str else cached["composite_jpeg"])
    elif key == "wow_telemetry":
        handle_wow_telemetry(ctx, query_str, send_json)
    elif key == "atlas_profiles":
        send_json(200, {"ok": True, "profiles": ctx.game_atlas.list_profiles_summary(), "profiles_path": str(ctx.game_atlas.profiles_path)})
    elif key == "atlas_entries":
        use_gid = gid or ((ctx.game_atlas.load_profiles() or [{"id": "nte"}])[0]["id"])
        entries = ctx.game_atlas.load_entities(use_gid)
        send_json(200, {"ok": True, "game_id": use_gid, "count": len(entries), "entries": entries, "atlas_path": str(ctx.game_atlas._entities_path(use_gid))})
    elif key == "atlas_image":
        pair = _split_pair(prefix, path_only, "Invalid image path", send_json)
        if pair:
            _serve_jpeg(ctx.game_atlas.get_image_bytes(*pair), "Atlas image not found", send_json, send_jpeg)
    elif key == "atlas_candidates":
        send_json(200, ctx.game_atlas.get_automation_status(gid))
    elif key == "atlas_pending_image":
        pair = _split_pair(prefix, path_only, "Invalid pending image path", send_json)
        if pair:
            _serve_jpeg(ctx.game_atlas.get_pending_image_bytes(*pair), "Pending image not found", send_json, send_jpeg)
    elif key == "samples":
        send_json(200, ctx.game_samples.get_summary(gid))
    elif key == "samples_compare_status":
        send_json(200, ctx.game_samples.get_compare_session(str((qs.get("compare_id") or [""])[0]).strip()))
    elif key == "samples_image":
        _serve_jpeg(ctx.game_samples.get_image_bytes(path_only[len(prefix) :].strip(), is_draft=False), "Sample image not found", send_json, send_jpeg)
    elif key == "samples_draft_image":
        _serve_jpeg(ctx.game_samples.get_image_bytes(path_only[len(prefix) :].strip(), is_draft=True), "Draft image not found", send_json, send_jpeg)
    elif key == "wow_profile":
        send_json(200, {"ok": True, "profile": ctx.wow_profile.load(), "profile_path": str(ctx.wow_profile.profile_path)})
    elif key == "wow_samples":
        samples = ctx.game_samples.list_wow_samples()
        send_json(200, {"ok": True, "count": len(samples), "samples": samples, "dataset_path": str(ctx.game_samples.dataset_path)})
    elif key == "wow_sample_image":
        _serve_jpeg(ctx.game_samples.get_image_bytes(path_only[len(prefix) :].strip(), is_draft=False), "Sample image not found", send_json, send_jpeg)
    elif key == "logs":
        send_json(200, {"ok": True, "logs": ctx.get_logs(), "counts": ctx.get_log_counts()})
    elif key == "stream_status":
        send_json(200, ctx.stream_watcher.get_status())
    elif key == "stream_last_scout":
        _serve_jpeg(ctx.stream_watcher.get_last_scout_jpeg(), "No Stage-1 scout frame yet", send_json, send_jpeg)
    elif key == "status":
        handle_status(ctx, send_json)
    else:
        send_json(404, {"ok": False, "error": "Not found"})


def dispatch_post_route(key: str, ctx: Any, body: dict[str, Any], send_json: SendJson) -> None:
    gid = str(body.get("game_id") or "").strip()
    cid = str(body.get("candidate_id") or "").strip()
    sid = str(body.get("id") or "").strip()
    did = str(body.get("draft_id") or "").strip()
    if key == "capture":
        send_json(200, ctx.handle_capture(body))
    elif key == "proactive_check":
        send_json(200, ctx.handle_proactive_check(body))
    elif key == "atlas_profile":
        send_json(200, {"ok": True, "profile": ctx.game_atlas.save_profile(body), "profiles": ctx.game_atlas.list_profiles_summary()})
    elif key == "atlas_capture_cal":
        send_json(200, ctx.handle_atlas_capture_cal(body))
    elif key == "atlas_entries":
        send_json(200, ctx.handle_atlas_upsert_entry(body))
    elif key == "atlas_entries_delete":
        send_json(200, {"ok": ctx.game_atlas.delete_entity(gid, str(body.get("entity_id") or "").strip(), image_name=str(body.get("image_name") or "").strip())})
    elif key == "atlas_test_match":
        send_json(200, ctx.handle_atlas_test_match(body))
    elif key == "atlas_trigger_auto_cal":
        send_json(200, ctx.handle_atlas_trigger_auto_cal(body))
    elif key == "jobs_pop":
        is_fg, fg_proc = ctx.stream_watcher.get_game_foreground_state()
        send_json(200, {"ok": True, "job": ctx.job_broker.pop_next_job(), "isGameForeground": is_fg, "foregroundProcess": fg_proc})
    elif key == "jobs_complete":
        res_obj = body.get("result") if isinstance(body.get("result"), dict) else {}
        send_json(200, ctx.job_broker.complete_job(str(body.get("job_id") or "").strip(), res_obj))
    elif key == "samples_config":
        send_json(200, {"ok": True, "config": ctx.game_samples.save_config(body)})
    elif key == "samples_compare_thinking":
        send_json(200, ctx.game_samples.queue_thinking_comparison(str(body.get("sample_id") or "").strip()))
    elif key == "samples_save":
        handle_sample_save(ctx, body, send_json)
    elif key == "samples_teacher_now":
        handle_sample_teacher_now(ctx, body, send_json)
    elif key == "samples_relabel":
        res = ctx.game_samples.relabel_with_teacher(str(body.get("id") or body.get("target_id") or "").strip(), is_draft=bool(body.get("is_draft", False)), manual_hint=str(body.get("manual_hint") or ""))
        send_json(200 if res.get("ok") else 400, res)
    elif key == "samples_pin":
        upd = ctx.game_samples.toggle_pin(sid, bool(body.get("pinned", False)))
        send_json(200, {"ok": bool(upd), "sample": upd})
    elif key == "samples_delete":
        send_json(200, {"ok": ctx.game_samples.delete_sample(sid)})
    elif key == "samples_drafts_approve":
        ov = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        send_json(200, ctx.game_samples.approve_draft(did, ov))
    elif key == "samples_drafts_dismiss":
        send_json(200, ctx.game_samples.dismiss_draft(did))
    elif key == "atlas_candidates_approve":
        ov = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        send_json(200, ctx.game_atlas.approve_candidate(gid, cid, ov))
    elif key == "atlas_candidates_dismiss":
        send_json(200, ctx.game_atlas.dismiss_candidate(gid, cid))
    elif key == "wow_profile":
        send_json(200, {"ok": True, "profile": ctx.wow_profile.save(body), "profile_path": str(ctx.wow_profile.profile_path)})
    elif key == "wow_capture_cal":
        send_json(200, ctx.handle_wow_capture_cal(body))
    elif key == "wow_preview_composite":
        send_json(200, ctx.handle_wow_preview_composite(body))
    elif key == "wow_samples":
        handle_wow_sample_save(ctx, body, send_json)
    elif key == "wow_samples_pin":
        updated = ctx.game_samples.toggle_pin(sid, bool(body.get("pinned", False)))
        send_json(200 if updated else 404, {"ok": True, "sample": updated} if updated else {"ok": False, "error": "Sample not found"})
    elif key == "wow_samples_delete":
        send_json(200, {"ok": ctx.game_samples.delete_sample(sid)})
    elif key == "stream_config":
        send_json(200, {"ok": True, "config": ctx.stream_watcher.update_config(body), "status": ctx.stream_watcher.get_status()})
    elif key == "stream_sync":
        handle_stream_sync(ctx, body, send_json)
    elif key == "stream_pause":
        ctx.stream_watcher.set_paused(bool(body.get("paused", False)))
        send_json(200, ctx.stream_watcher.get_status())
    elif key == "stream_poll":
        send_json(200, {"ok": True, "active": ctx.stream_watcher.get_status()["active"], "event": ctx.stream_watcher.pop_pending_event()})
    elif key == "stream_wait":
        active, ev = ctx.stream_watcher.wait_for_event(timeout_sec=float(body.get("timeout_sec") or 12.0))
        send_json(200, {"ok": True, "active": active, "event": ev})
    elif key == "logs_outcome":
        handle_logs_outcome(ctx, body, send_json)
    elif key == "stream_test_once":
        send_json(200, ctx.stream_watcher.run_single_tick(force_scout=True, force_stage2=bool(body.get("force_stage2", False))))
    else:
        send_json(404, {"ok": False, "error": "Not found"})
