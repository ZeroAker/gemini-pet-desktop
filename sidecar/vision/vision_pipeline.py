from __future__ import annotations

import base64
from typing import Any

import cv2
import numpy as np

from vision.game_atlas import merge_atlas_into_parsed
from vision.wow_bridge import (
    bridge_to_party_info,
    bridge_to_prompt_block,
    bridge_to_resource_info,
    build_bridge_instant_raw_state,
    decode_wow_bridge,
    merge_bridge_into_ocr_texts,
)
from vision.wow_ocr import read_wow_rois
from vision.wow_vision import (
    analyze_wow_frame,
    build_wow_composite_image,
    detect_wow_party_blocks,
    detect_wow_resource_bar,
    reconcile_wow_output,
)


def run_wow_analysis_pipeline(
    ctx: Any,
    *,
    raw_bgr: np.ndarray | None,
    base_jpeg_b64: str,
    width: int,
    height: int,
    wow_version: str,
    wow_profile: dict[str, Any],
    foreground_title: str,
    effective_identity: str,
    proactive: bool,
    sensitivity: str = "balanced",
    user_prompt: str = "",
    vlm_prompts: dict[str, Any] | None = None,
    ollama_url: str | None = None,
    model: str | None = None,
    pre_bridge_info: dict[str, Any] | None = None,
    is_bridge_instant: bool = False,
    instant_event_type: str = "",
    instant_reason: str = "",
    harvest_stage_b: bool = False,
    fast_proactive: bool = False,
    overview_max_width: int | None = None,
    overview_max_height: int | None = None,
) -> dict[str, Any]:
    """Unified WoW vision pipeline shared by /capture, /proactive-check, and StreamWatcher Stage-2."""
    ver_rois = (wow_profile.get("rois") or {}).get(wow_version) or {}
    vlm_img_b64 = base_jpeg_b64
    vlm_w = width
    vlm_h = height
    wow_roi_slots: list[str] = []
    ocr_texts: dict[str, str] = {}
    ocr_ms = 0.0
    wow_party_info: dict[str, Any] | None = None
    wow_resource_info: dict[str, Any] | None = None
    wow_bridge_info: dict[str, Any] | None = None

    if raw_bgr is not None:
        wow_bridge_info = decode_wow_bridge(raw_bgr) or pre_bridge_info
        if wow_bridge_info:
            ctx.update_wow_bridge(wow_bridge_info)
            wow_party_info = bridge_to_party_info(wow_bridge_info)
            wow_resource_info = bridge_to_resource_info(wow_bridge_info)
            # Urgent Bridge survival/aggro alerts skip slow OCR & VLM completely (<5ms!)
            if not is_bridge_instant and ver_rois:
                ocr_texts, ocr_ms = read_wow_rois(ctx.ocr_engine, raw_bgr, ver_rois)
            ocr_texts = merge_bridge_into_ocr_texts(wow_bridge_info, ocr_texts)
        elif ver_rois:
            ocr_texts, ocr_ms = read_wow_rois(ctx.ocr_engine, raw_bgr, ver_rois)

        if not is_bridge_instant:
            if ver_rois:
                default_w = 960 if fast_proactive else (1280 if (wow_bridge_info or not proactive) else 1152)
                default_h = 540 if fast_proactive else (720 if (wow_bridge_info or not proactive) else 648)
                max_w_cap = int(overview_max_width) if overview_max_width and overview_max_width >= 640 else default_w
                max_h_cap = int(overview_max_height) if overview_max_height and overview_max_height >= 360 else default_h
                q_val = max(85, ctx.settings.capture.jpeg_quality) if max_w_cap >= 1280 else (80 if fast_proactive else max(88, ctx.settings.capture.jpeg_quality))
                vlm_img_b64, vlm_w, vlm_h, wow_roi_slots = build_wow_composite_image(
                    raw_bgr,
                    ver_rois,
                    overview_max_width=min(max_w_cap, vlm_w),
                    overview_max_height=min(max_h_cap, vlm_h),
                    jpeg_quality=q_val,
                    use_hud_strip=bool(wow_profile.get("use_hud_strip", True)),
                    party_info=wow_party_info,
                )
            elif wow_bridge_info:
                # Re-encode crisp overview for Dual-Track VLM even when no DPS/ALERT ROIs are calibrated
                ov_cap_w = int(overview_max_width) if overview_max_width and overview_max_width >= 640 else (960 if fast_proactive else 1280)
                ov_cap_h = int(overview_max_height) if overview_max_height and overview_max_height >= 360 else (540 if fast_proactive else 720)
                ov_q = max(85, ctx.settings.capture.jpeg_quality) if ov_cap_w >= 1280 else (80 if fast_proactive else max(88, ctx.settings.capture.jpeg_quality))
                scale_w = min(1.0, ov_cap_w / max(1, raw_bgr.shape[1]), ov_cap_h / max(1, raw_bgr.shape[0]))
                ov_img = (
                    cv2.resize(
                        raw_bgr,
                        (
                            max(320, int(round(raw_bgr.shape[1] * scale_w))),
                            max(180, int(round(raw_bgr.shape[0] * scale_w))),
                        ),
                        interpolation=cv2.INTER_AREA,
                    )
                    if scale_w < 0.999
                    else raw_bgr
                )
                ok_ov, ov_buf = cv2.imencode(
                    ".jpg", ov_img, [int(cv2.IMWRITE_JPEG_QUALITY), ov_q]
                )
                if ok_ov:
                    vlm_img_b64 = base64.b64encode(ov_buf.tobytes()).decode("ascii")
                    vlm_w, vlm_h = int(ov_img.shape[1]), int(ov_img.shape[0])

    if is_bridge_instant and wow_bridge_info:
        frame_id = ctx.store_cached_frame(
            composite_b64=base_jpeg_b64,
            raw_b64=base_jpeg_b64,
            raw_bgr=raw_bgr,
            wow_version=wow_version,
            app_title=effective_identity or foreground_title,
            width=vlm_w,
            height=vlm_h,
        )
        raw_inst = build_bridge_instant_raw_state(wow_bridge_info, instant_event_type, instant_reason)
        wow_state, ev_list, inst_summary, inst_kw = reconcile_wow_output(
            raw_inst,
            wow_version,
            wow_profile,
            party_info=wow_party_info,
            resource_info=wow_resource_info,
            bridge_info=wow_bridge_info,
        )
        parsed: dict[str, Any] = {
            "wow_version": wow_version,
            "wow_state": wow_state,
            "visible_evidence": ev_list,
            "summary": inst_summary,
            "keywords": inst_kw,
            "mood_hint": wow_state.get("mood_hint") or raw_inst["mood_hint"],
            "game_scene_mode": str(wow_state.get("game_scene_mode") or "combat"),
            "tension": str(wow_state.get("tension") or "high"),
            "should_react": True,
        }
        return {
            "parsed": parsed,
            "vlm_ms": 0.2,
            "frame_id": frame_id,
            "vlm_w": vlm_w,
            "vlm_h": vlm_h,
            "ocr_texts": ocr_texts,
            "ocr_ms": ocr_ms,
            "wow_roi_slots": wow_roi_slots,
            "wow_party_info": wow_party_info,
            "wow_bridge_info": wow_bridge_info,
            "few_shot_count": 0,
            "atlas_res": None,
        }

    few_shots = (
        []
        if (wow_bridge_info or fast_proactive)
        else (
            ctx.game_samples.select_wow_few_shot(wow_version, int(wow_profile.get("max_few_shot", 2)))
            if wow_profile.get("use_few_shot", True)
            else []
        )
    )
    frame_id = ctx.store_cached_frame(
        composite_b64=vlm_img_b64,
        raw_b64=base_jpeg_b64,
        raw_bgr=raw_bgr,
        wow_version=wow_version,
        app_title=effective_identity or foreground_title,
        width=vlm_w,
        height=vlm_h,
    )
    parsed, vlm_ms = analyze_wow_frame(
        ctx.vlm,
        vlm_img_b64,
        wow_version=wow_version,
        profile=wow_profile,
        active_roi_slots=wow_roi_slots,
        ocr_texts=ocr_texts,
        party_info=wow_party_info,
        resource_info=wow_resource_info,
        bridge_info=wow_bridge_info,
        few_shot_samples=few_shots,
        proactive=proactive,
        sensitivity=sensitivity,
        user_prompt=user_prompt,
        vlm_prompts=vlm_prompts,
        ollama_url=ollama_url,
        model=model,
    )

    if harvest_stage_b and raw_bgr is not None:
        try:
            ctx.game_samples.maybe_harvest_frame(
                game_id=f"wow-{wow_version}",
                game_name=f"魔獸世界 ({wow_version})",
                raw_bgr=raw_bgr,
                ground_truth_hints=bridge_to_prompt_block(wow_bridge_info) if wow_bridge_info else "",
                student_draft=str(parsed.get("summary") or ""),
            )
        except Exception:
            pass

    return {
        "parsed": parsed,
        "vlm_ms": vlm_ms,
        "frame_id": frame_id,
        "vlm_w": vlm_w,
        "vlm_h": vlm_h,
        "ocr_texts": ocr_texts,
        "ocr_ms": ocr_ms,
        "wow_roi_slots": wow_roi_slots,
        "wow_party_info": wow_party_info,
        "wow_bridge_info": wow_bridge_info,
        "few_shot_count": len(few_shots),
        "atlas_res": None,
    }


def run_generic_analysis_pipeline(
    ctx: Any,
    *,
    raw_bgr: np.ndarray | None,
    base_jpeg_b64: str,
    width: int,
    height: int,
    process_name: str,
    foreground_title: str,
    exe_path: str,
    effective_identity: str,
    wow_version: str | None = None,
    focus_prompt: str = "",
    extra_tags: list[str] | None = None,
    proactive: bool,
    sensitivity: str = "balanced",
    user_prompt: str = "",
    vlm_prompts: dict[str, Any] | None = None,
    ollama_url: str | None = None,
    model: str | None = None,
    atlas_profile: dict[str, Any] | None = None,
    harvest_stage_b: bool = False,
    fast_proactive: bool = False,
    overview_max_width: int | None = None,
    overview_max_height: int | None = None,
    scene_type: str = "",
    ocr_excerpt: str = "",
    vlm_num_predict: int | None = None,
    summary_max_chars: int = 150,
) -> dict[str, Any]:
    """Unified generic game/app vision pipeline (GameAtlas + Dynamic Few-Shot + Local VLM)."""
    frame_id = ctx.store_cached_frame(
        composite_b64=base_jpeg_b64,
        raw_b64=base_jpeg_b64,
        raw_bgr=raw_bgr,
        wow_version=wow_version,
        app_title=effective_identity or foreground_title,
        width=width,
        height=height,
    )

    atlas_res: dict[str, Any] | None = None
    if raw_bgr is not None:
        if atlas_profile is not None:
            atlas_res = ctx.game_atlas.analyze_frame(
                raw_bgr,
                game_id_override=atlas_profile["id"],
                ocr_worker=ctx.ocr_engine,
            )
        else:
            atlas_res = ctx.game_atlas.analyze_frame(
                raw_bgr,
                process_name=process_name,
                window_title=foreground_title,
                exe_path=exe_path,
                ocr_worker=ctx.ocr_engine,
            )

    game_id = str(atlas_res.get("game_id") or "") if atlas_res else (str(atlas_profile["id"]) if atlas_profile else "")
    dyn_few_shots = (
        []
        if fast_proactive
        else (
            ctx.game_samples.select_dynamic_few_shot(game_id, raw_bgr)
            if (game_id and raw_bgr is not None)
            else []
        )
    )
    atlas_prompt = str(atlas_res.get("prompt_block") or "") if atlas_res else ""

    if proactive:
        effective_num_predict = vlm_num_predict
        effective_summary_cap = summary_max_chars
        if atlas_res and atlas_res.get("ok"):
            boss_count = sum(
                1
                for e in (atlas_res.get("other_entities") or [])
                if e.get("category") == "boss" or str(e.get("slot") or "").startswith("BOSS")
            )
            if boss_count >= 1:
                effective_num_predict = max(int(effective_num_predict or 0), 340)
                effective_summary_cap = max(int(effective_summary_cap or 0), 180)
        parsed, vlm_ms = ctx.vlm.analyze_proactive(
            base_jpeg_b64,
            foreground_title,
            sensitivity,
            app_identity=effective_identity,
            process_name=process_name,
            focus_prompt=focus_prompt,
            atlas_prompt_block=atlas_prompt,
            few_shot_samples=dyn_few_shots,
            extra_tags=extra_tags,
            vlm_prompts=vlm_prompts,
            ollama_url=ollama_url,
            model=model,
            fast_mode=fast_proactive,
            scene_type=scene_type,
            ocr_excerpt=ocr_excerpt,
            num_predict_override=effective_num_predict,
            summary_max_chars=effective_summary_cap,
        )
    else:
        parsed, vlm_ms = ctx.vlm.analyze_capture(
            base_jpeg_b64,
            foreground_title,
            user_prompt,
            app_identity=effective_identity,
            process_name=process_name,
            focus_prompt=focus_prompt,
            atlas_prompt_block=atlas_prompt,
            few_shot_samples=dyn_few_shots,
            extra_tags=extra_tags,
            vlm_prompts=vlm_prompts,
            ollama_url=ollama_url,
            model=model,
        )

    merge_atlas_into_parsed(parsed, atlas_res)

    if harvest_stage_b and raw_bgr is not None and atlas_res and atlas_res.get("game_id"):
        try:
            ctx.game_samples.maybe_harvest_frame(
                game_id=str(atlas_res["game_id"]),
                game_name=str(atlas_res.get("display_name") or effective_identity),
                raw_bgr=raw_bgr,
                ground_truth_hints=atlas_prompt,
                student_draft=str(parsed.get("summary") or ""),
            )
        except Exception:
            pass

    ocr_texts = dict(atlas_res.get("ocr_texts") or {}) if atlas_res else {}
    ocr_ms = float(atlas_res.get("ocr_ms") or 0.0) if atlas_res else 0.0
    return {
        "parsed": parsed,
        "vlm_ms": vlm_ms,
        "frame_id": frame_id,
        "vlm_w": width,
        "vlm_h": height,
        "ocr_texts": ocr_texts,
        "ocr_ms": ocr_ms,
        "wow_roi_slots": [],
        "wow_party_info": None,
        "wow_bridge_info": None,
        "few_shot_count": len(dyn_few_shots),
        "atlas_res": atlas_res,
    }
