"""Pure prompt and few-shot message builders for capture, proactive, and scout VLM requests.

Contains no HTTP calls or storage I/O.
"""
from __future__ import annotations

import json
from typing import Any

from vision.vlm.prompts import normalize_vlm_prompts


def build_generic_few_shot_messages(
    few_shot_samples: list[dict[str, Any]] | None,
    game_label: str,
    *,
    proactive: bool,
) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = []
    for sample in (few_shot_samples or [])[:2]:
        s_b64 = sample.get("image_b64")
        s_gt = sample.get("ground_truth")
        if not s_b64 or not isinstance(s_gt, dict):
            continue
        gt_obj: dict[str, Any] = {
            "visible_evidence": list(s_gt.get("visible_evidence") or [])[:4],
            "summary": str(s_gt.get("summary") or ""),
            "mood_hint": str(s_gt.get("mood_hint") or "thinking"),
        }
        if proactive:
            gt_obj["should_react"] = bool(s_gt.get("should_react", True))
            gt_obj["keywords"] = list(s_gt.get("keywords") or [])[:5]
        msgs.append(
            {
                "role": "user",
                "content": f"Reference example ({game_label or 'Game'}). Output strict Traditional Chinese JSON.",
                "images": [s_b64],
            }
        )
        msgs.append(
            {
                "role": "assistant",
                "content": json.dumps(gt_obj, ensure_ascii=False),
            }
        )
    return msgs


def build_capture_prompts(
    *,
    app_title: str,
    user_prompt: str,
    app_identity: str,
    process_name: str,
    focus_prompt: str,
    atlas_prompt_block: str,
    vlm_prompts: dict[str, Any] | None,
) -> tuple[str, str]:
    prompts = normalize_vlm_prompts(vlm_prompts)
    system_prompt = prompts["capture_system_prompt"]
    if focus_prompt.strip():
        system_prompt = f"{system_prompt}\nAPP-SPECIFIC FOCUS RULE: {focus_prompt.strip()}"
    if atlas_prompt_block.strip():
        system_prompt = f"{system_prompt}\n{atlas_prompt_block.strip()}"
    prompt_line = f"Identified App/Game: {app_identity or app_title or 'Unknown'}."
    if process_name:
        prompt_line += f" Process: {process_name}."
    if app_title and app_title != app_identity:
        prompt_line += f" Window title: {app_title}."
    if user_prompt.strip():
        prompt_line += f" User question: {user_prompt.strip()[:240]}"
    if prompts["capture_user_suffix"]:
        prompt_line += f" {prompts['capture_user_suffix']}"
    return system_prompt, prompt_line


def build_proactive_prompts(
    *,
    app_title: str,
    sensitivity: str,
    app_identity: str,
    process_name: str,
    focus_prompt: str,
    atlas_prompt_block: str,
    vlm_prompts: dict[str, Any] | None,
    fast_mode: bool,
    scene_type: str,
    ocr_clean: str,
    summary_max_chars: int,
) -> tuple[str, str, str, bool]:
    prompts = normalize_vlm_prompts(vlm_prompts)
    sens_rules = prompts["sensitivity_rules"]
    sens_key = sensitivity if sensitivity in sens_rules else "balanced"
    is_game_mode = scene_type == "game_atlas" or bool(atlas_prompt_block.strip())
    system_prompt = f"{prompts['proactive_system_prompt']}\n{sens_rules[sens_key]}"
    if focus_prompt.strip():
        system_prompt = f"{system_prompt}\nAPP-SPECIFIC FOCUS RULE: {focus_prompt.strip()}"
    if atlas_prompt_block.strip():
        system_prompt = f"{system_prompt}\n{atlas_prompt_block.strip()}"
    if is_game_mode:
        system_prompt = (
            f"{system_prompt}\n"
            "GAME SCENE CLASSIFICATION: Also set game_scene_mode "
            "(boss_fight|combat|story_dialogue|cutscene|gacha_menu|exploration|driving|loading|menu|other) "
            "and tension (low|mid|high). For loading screens or static menus, set should_react=false and tension='low'."
        )
    effective_summary_cap = max(80, min(280, int(summary_max_chars or (90 if fast_mode else 150))))
    user_text = (
        f"Identified App/Game: {app_identity or app_title or 'Unknown'}. "
        + (f"Process: {process_name}. " if process_name else "")
        + (f"Scene category: {scene_type}. " if scene_type else "")
        + (
            f"VERIFIED ON-SCREEN OCR EXCERPT (cross-check exact error codes/titles/names; never invent missing text): {ocr_clean} "
            if ocr_clean
            else ""
        )
        + f"Follow the {sens_key.upper()} reaction policy strictly."
        + (
            f" Return compact JSON: 2-4 concrete visible_evidence items, summary under {effective_summary_cap} chars."
            if fast_mode
            else (
                f" Keep summary under {effective_summary_cap} chars. {prompts['proactive_user_suffix']}"
                if prompts["proactive_user_suffix"]
                else f" Keep summary under {effective_summary_cap} chars."
            )
        )
    )
    return system_prompt, user_text, sens_key, is_game_mode


def resolve_proactive_num_predict(
    num_predict_override: int | None,
    *,
    fast_mode: bool,
    is_game_mode: bool,
    has_atlas_block: bool,
) -> int | None:
    if num_predict_override is not None and int(num_predict_override) > 0:
        return max(120, int(num_predict_override))
    if not fast_mode:
        return None
    return 420 if (is_game_mode or has_atlas_block) else 380


def build_scout_user_text(
    *,
    stage1_mode: str,
    app_identity: str,
    wow_version: str | None,
    sensitivity: str,
) -> str:
    sens_hint = {
        "quiet": "POLICY (QUIET): Be strict. Trigger ONLY for boss/death/low_hp/loot_roll/error_crash or major scene switch.",
        "chatty": "POLICY (CHATTY): Trigger readily when any meaningful action, combat, dialogue, video, or scene change appears.",
        "balanced": "POLICY (BALANCED): Trigger for clear combat/boss/low_hp/death/loot/zone change/errors/notable new activity; ignore routine idle or walking.",
    }.get(sensitivity, "POLICY (BALANCED): Trigger for clear notable moments; ignore routine idle.")
    mode_hint = (
        "IMAGE FORMAT: 3-frame horizontal filmstrip ordered left-to-right ([OLDEST] -> [MID] -> [NOW]). Focus on what CHANGED into [NOW]."
        if stage1_mode == "strip_3frame"
        else "IMAGE FORMAT: Single low-resolution snapshot of the current screen."
    )
    ctx_line = f"App: {app_identity or 'Desktop'}."
    if wow_version:
        ctx_line += f" Game: World of Warcraft ({wow_version})."
    return f"{ctx_line} {mode_hint} {sens_hint} Output strict JSON."
