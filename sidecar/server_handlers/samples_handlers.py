"""Request handlers for unified Stage B samples and legacy WoW sample endpoints.

Public API: handle_sample_save, handle_sample_teacher_now, handle_wow_sample_save.
Invariant: Uses injected ctx and send_json callback; holds no route literals.
"""
from __future__ import annotations

from typing import Any, Callable


def handle_sample_save(ctx: Any, body: dict[str, Any], send_json: Callable[[int, dict[str, Any]], None]) -> None:
    frame_id = str(body.get("frame_id") or "").strip()
    cached = ctx.get_cached_frame(frame_id)
    if not cached:
        send_json(404, {"ok": False, "error": "找不到該快取截圖，請重新截圖"})
        return
    raw_bgr = ctx._decode_cached_raw_bgr(cached)
    gid = str(body.get("game_id") or "general").strip()
    gname = str(body.get("game_name") or cached.get("app_title") or gid).strip()
    gt = body.get("ground_truth") if isinstance(body.get("ground_truth"), dict) else {}
    saved_s = ctx.game_samples.save_sample(
        game_id=gid,
        game_name=gname,
        ground_truth=gt,
        bgr=raw_bgr,
        scene_type=str(body.get("scene_type") or "other"),
        source="manual",
        pinned=bool(body.get("pinned", True)),
        note=str(body.get("note") or ""),
    )
    send_json(200, {"ok": True, "sample": saved_s, "dataset_path": str(ctx.game_samples.dataset_path)})


def handle_sample_teacher_now(ctx: Any, body: dict[str, Any], send_json: Callable[[int, dict[str, Any]], None]) -> None:
    frame_id = str(body.get("frame_id") or "").strip()
    cached = ctx.get_cached_frame(frame_id)
    if not cached:
        send_json(404, {"ok": False, "error": "找不到該快取截圖"})
        return
    raw_bgr = ctx._decode_cached_raw_bgr(cached)
    if raw_bgr is None:
        send_json(400, {"ok": False, "error": "無法解碼截圖"})
        return
    gid = str(body.get("game_id") or "general").strip()
    gname = str(body.get("game_name") or cached.get("app_title") or gid).strip()
    gt_hints = str(body.get("ground_truth_hints") or "").strip()
    if gid and not gid.startswith("wow") and "[ACTIVE_CHAR]" not in gt_hints and "[SQUAD]" not in gt_hints:
        try:
            atlas_now = ctx.game_atlas.analyze_frame(
                raw_bgr,
                game_id_override=gid,
                ocr_worker=ctx.ocr_engine,
                allow_auto_learn=False,
            )
            atlas_blk = str((atlas_now or {}).get("prompt_block") or "").strip()
            if atlas_blk:
                gt_hints = f"{atlas_blk}\n{gt_hints}".strip() if gt_hints else atlas_blk
        except Exception:
            pass
    queued = ctx.game_samples.maybe_harvest_frame(
        game_id=gid,
        game_name=gname,
        raw_bgr=raw_bgr,
        ground_truth_hints=gt_hints,
        student_draft=str(body.get("student_draft") or ""),
        manual_hint=str(body.get("manual_hint") or ""),
        force=True,
    )
    send_json(200, {"ok": bool(queued), "queued": queued})


def handle_wow_sample_save(ctx: Any, body: dict[str, Any], send_json: Callable[[int, dict[str, Any]], None]) -> None:
    frame_id = str(body.get("frame_id") or "").strip()
    cached = ctx.get_cached_frame(frame_id)
    if not cached:
        send_json(404, {"ok": False, "error": "找不到該快取截圖，請重新截圖"})
        return
    wow_ver = "retail" if str(body.get("wow_version") or cached.get("wow_version") or "forever") == "retail" else "forever"
    gt = body.get("ground_truth") if isinstance(body.get("ground_truth"), dict) else {}
    pinned = bool(body.get("pinned", True))
    saved_sample = ctx.game_samples.save_sample(
        game_id=f"wow-{wow_ver}",
        game_name="魔獸世界：正式服" if wow_ver == "retail" else "魔獸世界：永恆版",
        jpeg_bytes=cached["composite_jpeg"],
        ground_truth=gt,
        source="manual",
        pinned=pinned,
        note=str(body.get("note") or ""),
    )
    send_json(
        200,
        {
            "ok": True,
            "sample": {**saved_sample, "wow_version": wow_ver},
            "dataset_path": str(ctx.game_samples.dataset_path),
        },
    )
