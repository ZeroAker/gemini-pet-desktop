"""WoW VLM JSON schemas, system prompts, and frame analysis orchestrator.

Public API: _WOW_BASE_PROPERTIES, WOW_CAPTURE_SCHEMA, WOW_PROACTIVE_SCHEMA,
            WOW_SYSTEM_PROMPT_BASE, WOW_DUAL_TRACK_SYSTEM_PROMPT, analyze_wow_frame.
Invariant: Calls vision.wow_bridge.bridge_to_prompt_block lazily to avoid cross-track import coupling.
"""
from __future__ import annotations

import logging
import time
from typing import Any

import cv2
import numpy as np

from vision.wow.vision_constants import WOW_GROUP_MODES, WOW_MOOD_HINTS, WOW_PET_STATUSES, WOW_PLAYER_STATUSES, WOW_RESOURCE_MECHANICS_PROMPT, WOW_SCENE_MODES, WOW_TARGET_KINDS
from vision.wow.vision_profile import derive_wow_pacing, sanitize_wow_structured_state
from vision.wow.vision_reconcile import reconcile_wow_output
from vision.wow.vision_render import build_wow_composite_image

logger = logging.getLogger("vision.wow")

_WOW_BASE_PROPERTIES: dict[str, Any] = {
    "scene_mode": {"type": "string", "enum": WOW_SCENE_MODES},
    "zone_name": {"type": "string"},
    "player_self": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "hp_pct": {"type": "integer"},
            "resource_pct": {"type": "integer"},
            "status": {"type": "string", "enum": WOW_PLAYER_STATUSES},
        },
        "required": ["name", "hp_pct", "resource_pct", "status"],
    },
    "pet": {
        "type": "object",
        "properties": {
            "present": {"type": "boolean"},
            "hp_pct": {"type": "integer"},
            "status": {"type": "string", "enum": WOW_PET_STATUSES},
        },
        "required": ["present", "hp_pct", "status"],
    },
    "target_entity": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "kind": {"type": "string", "enum": WOW_TARGET_KINDS},
            "hp_pct": {"type": "integer"},
            "target_of_target": {"type": "string"},
        },
        "required": ["name", "kind", "hp_pct", "target_of_target"],
    },
    "group_mode": {"type": "string", "enum": WOW_GROUP_MODES},
    "highlight_event": {"type": "string"},
    "visual_scene": {"type": "string"},
    "summary": {"type": "string"},
    "mood_hint": {"type": "string", "enum": WOW_MOOD_HINTS},
}

WOW_CAPTURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": dict(_WOW_BASE_PROPERTIES),
    "required": [
        "scene_mode",
        "zone_name",
        "player_self",
        "pet",
        "target_entity",
        "group_mode",
        "highlight_event",
        "visual_scene",
        "summary",
        "mood_hint",
    ],
}

WOW_PROACTIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **_WOW_BASE_PROPERTIES,
        "should_react": {"type": "boolean"},
        "keywords": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "scene_mode",
        "zone_name",
        "player_self",
        "pet",
        "target_entity",
        "group_mode",
        "highlight_event",
        "visual_scene",
        "summary",
        "should_react",
        "keywords",
        "mood_hint",
    ],
}

WOW_SYSTEM_PROMPT_BASE = (
    "You are a precision World of Warcraft (魔獸世界) structured screen telemetry sensor for an AI desktop pet. "
    "LANGUAGE RULE: Write zone_name, highlight_event, and summary STRICTLY in Traditional Chinese (繁體中文). "
    "NEVER use Simplified Chinese characters; keep exact in-game boss/mob/zone/character names and numbers literal. "
    "CRITICAL ANTI-CONFUSION RULES:\n"
    "1) GeminiPetBridge supplies exact Player/Pet/Target/ToT/Zone/Group/Resource/M+ telemetry; "
    "if the image also contains a top '4K ZOOM' HUD strip with [DPS] or [ALERT], read DPS rankings/loot/DBM warnings from those zoomed panels:\n"
    "   - player_self & pet: Read ONLY from [PLAYER]. The LARGER main unit frame with the player's portrait & name is player_self (NEVER copy a boss/enemy/NPC/party-member or pet HP into player_self!). "
    "If a SMALLER secondary pet unit frame is visible beside/below the main frame inside [PLAYER], report it ONLY under pet (present=true, hp_pct, status='normal'|'low_hp'|'dead'); otherwise set pet.present=false, hp_pct=-1, status='none'.\n"
    "   - target_entity & target_of_target: Read ONLY from [TARGET]. The larger main unit frame is target_entity (if none/unreadable: name='', kind='none', hp_pct=-1, target_of_target=''). "
    "If a smaller sub-frame (Target of Target / ToT) appears at the bottom-right inside [TARGET], put its character/unit name into target_entity.target_of_target (especially note in highlight_event if a hostile mob/boss is targeting the player = OT/仇恨轉移!).\n"
    "   - zone_name: ONLY read from [ZONE] (top-right minimap header or world map title). If unreadable, set ''.\n"
    "   - group_mode: Check [PARTY] / raid frames (solo vs party_5 vs raid).\n"
    "   - highlight_event: Pick the single most interesting concrete gameplay detail from [DPS], [ALERT], [TARGET], [PLAYER], or local resource sensor (e.g. OT aggro on player, pet low HP/dead, low mana/OOM, DPS rank, rare/boss HP%, purple loot, Need/Greed roll, dead/ghost, AH browsing). Leave '' if nothing notable.\n"
    "   - visual_scene: Describe ONLY concrete visual things actually visible in the 3D world or open UI windows (15-65 chars Traditional Chinese): character action/mount/flying/swimming, environment/landmarks/weather, visible mob pack count, spell/ground AoE/fire effects, or open panels (Auction House, bags, talent tree, world map, quest dialog, vendor, loot roll). NEVER repeat raw HP%/Mana%/zone numbers here.\n"
    "   - PROGRESS FRACTION RULE (X/Y, CRITICAL): Whenever reading any X/Y counter (quest objectives, crafting materials, M+ forces, achievements, e.g. '0/4' or '2/10'), the LEFT number X (分子) is CURRENT completed/owned progress and the RIGHT number Y (分母) is REQUIRED total. '0/4' means 0 done out of 4 needed (尚未完成／仲差4個) — NEVER misread '0/4' as 'already have 4' or '4 completed'! Only X>=Y (e.g. '4/4') means complete. Always keep the literal 'X/Y' string.\n"
    "   - UNRELATED EVENTS RULE: Treat separate on-screen events independently (e.g. friend login/logout messages vs solo combat, or unrelated guild chat vs crafting). Do NOT invent causal links between them.\n"
    "2) Use the bottom annotated overview to determine scene_mode and visual_scene accurately (combat, dungeon_raid, city_idle, open_world_travel, auction_house, dead_ghost, loot_roll, menu_bag, loading_or_charselect).\n"
    "3) NEVER invent unreadable text or guess durations. Return ONLY valid JSON matching the schema."
)


WOW_DUAL_TRACK_SYSTEM_PROMPT = (
    "You are a precision World of Warcraft (魔獸世界) dual-track visual observer for an AI desktop pet. "
    "LANGUAGE RULE: Write visual_scene, highlight_event, and summary STRICTLY in Traditional Chinese (繁體中文). "
    "NEVER use Simplified Chinese characters; keep exact in-game boss/mob/zone/character names and numbers literal.\n"
    "DUAL-TRACK DIVISION OF LABOR (CRITICAL):\n"
    "1) GeminiPetBridge ALREADY supplies 100% exact Zone, Player HP%/Resource%, Group size, Target name/HP%/ToT, Loot, and M+ data. "
    "DO NOT waste tokens re-reading player/target/zone unit frames or repeating raw HP%/Mana%/zone numbers in `visual_scene`.\n"
    "2) Your PRIMARY VALUE is reporting what Bridge CANNOT see in the 3D world and open UI panels:\n"
    "   - `visual_scene` (Traditional Chinese, 0-65 chars) STRICT PRIORITY ORDER:\n"
    "     (a) Danger/wipe dynamics (ground red circles/fire/AoE, chaotic pulls, OT scramble) >\n"
    "     (b) Burst spell effects / boss phase visuals >\n"
    "     (c) Mount/flying/swimming/party formation >\n"
    "     (d) Open UI panel key values (Auction House prices, Roll item quality, quest dialog choices, talent/bag panels; SKIP routine corner minimap / small dungeon map overlays — mention map ONLY if a large full-screen world map is open for routing) >\n"
    "     (e) Scenery (if just plain static standing with nothing notable, leave `visual_scene` empty '' or ultra-brief!).\n"
    "   - If a top '4K ZOOM' strip contains [DPS] or [ALERT], read concrete DPS rankings, loot rolls, or DBM alerts into `highlight_event`.\n"
    "   - `summary` (Traditional Chinese, 1 natural concise sentence): Fuse the single most interesting Bridge fact + your `visual_scene` observation naturally (no robotic parentheses).\n"
    "   - PROGRESS FRACTION RULE (X/Y, CRITICAL): For ANY X/Y counter (quest objectives, crafting mats, M+ forces, achievements, e.g. '0/4'), the LEFT number X (分子) is CURRENT completed/owned progress and the RIGHT number Y (分母) is REQUIRED total. '0/4' means 0 done out of 4 required (未完成／仲差4個) — NEVER report '0/4' as '4 objectives completed' or 'already have 4'! Only X>=Y is complete. Keep literal 'X/Y'.\n"
    "   - UNRELATED EVENTS RULE: Do NOT fabricate causal links between unrelated on-screen notices (e.g. friend offline message vs solo combat, or random chat vs crafting); report only the real focus.\n"
    "3) Determine `scene_mode` accurately from the screenshot. NEVER invent unreadable text or guess durations. Return ONLY valid JSON matching the schema."
)


def analyze_wow_frame(
    vlm_client: Any,
    img_b64: str,
    *,
    wow_version: str,
    profile: dict[str, Any],
    active_roi_slots: list[str],
    ocr_texts: dict[str, str] | None = None,
    party_info: dict[str, Any] | None = None,
    resource_info: dict[str, Any] | None = None,
    bridge_info: dict[str, Any] | None = None,
    few_shot_samples: list[dict[str, Any]] | None = None,
    proactive: bool = False,
    sensitivity: str = "balanced",
    user_prompt: str = "",
    vlm_prompts: dict[str, Any] | None = None,
    ollama_url: str | None = None,
    model: str | None = None,
) -> tuple[dict[str, Any], float]:
    """Run WoW-specific structured VLM analysis via the generic LocalVlmClient + reconcile deterministic ground truth."""
    from vision.vlm_client import normalize_vlm_prompts
    from vision.wow_bridge import bridge_to_prompt_block

    ver_label = "WoW Forever (魔獸世界：永恆版)" if wow_version == "forever" else "WoW Retail (魔獸世界：正式服)"
    roster = [
        c
        for c in (profile.get("characters") or [])
        if isinstance(c, dict) and c.get("version") in ("all", wow_version)
    ]

    has_bridge = bool(bridge_info and bridge_info.get("ok"))
    sys_parts = [WOW_DUAL_TRACK_SYSTEM_PROMPT if has_bridge else WOW_SYSTEM_PROMPT_BASE]
    if roster:
        roster_lines = [
            f"- {c.get('name')} ({c.get('class') or '未知職業'}{('/' + c['role']) if c.get('role') else ''})"
            for c in roster[:12]
        ]
        sys_parts.append(
            "USER'S OWN CHARACTER ROSTER (ONLY these names belong to player_self; any other character name is a teammate, NPC, or enemy):\n"
            + "\n".join(roster_lines)
        )
    hud_zoom_slots = [s for s in active_roi_slots if s != "RESOURCE"]
    if hud_zoom_slots:
        sys_parts.append(
            "CALIBRATED HUD ROI LABELS PRESENT IN IMAGE: "
            + ", ".join(f"[{s}]" for s in hud_zoom_slots)
            + ". Prioritize reading these 4K ZOOM panels at the top of the image."
        )
    if ocr_texts:
        ocr_lines = [f"  - [{k}] OCR: {v}" for k, v in ocr_texts.items() if v]
        if ocr_lines:
            sys_parts.append(
                "HIGH-PRECISION 4K LOSSLESS TRADITIONAL CHINESE OCR READINGS (Trust these exact Chinese character strokes over compressed image blur when reading names/zones/numbers; cross-check visually and ignore stray OCR symbols):\n"
                + "\n".join(ocr_lines)
            )
    if bridge_info and bridge_info.get("ok"):
        b_block = bridge_to_prompt_block(bridge_info)
        if b_block:
            sys_parts.append(b_block)
    if party_info and int(party_info.get("count", -1)) >= 0 and not (bridge_info and bridge_info.get("ok")):
        p_cnt = int(party_info["count"])
        p_mode = str(party_info.get("group_mode") or "unknown")
        p_conf = str(party_info.get("confidence") or "low")
        sys_parts.append(
            f"OPENCV DETERMINISTIC [PARTY] COLOR-BLOCK COUNT: {p_cnt} unit frame(s) detected (group_mode={p_mode}, confidence={p_conf}). "
            "STRICT GROUP RULE: count <= 1 is solo (單人); 1 < count <= 5 is party_5 (隊伍, e.g. '3人隊伍'/'5人隊伍'); count > 5 is raid (團隊, e.g. '20人團隊'/'40人團隊'). "
            "Use this exact headcount and rule; do NOT miscount colored raid blocks!"
        )
    if resource_info and int(resource_info.get("pct", -1)) >= 0:
        r_disp = str(resource_info.get("display") or "").strip()
        r_pct = int(resource_info["pct"])
        r_type = str(resource_info.get("type") or "unknown")
        mech_rule = WOW_RESOURCE_MECHANICS_PROMPT.get(
            r_type,
            "Trust this exact resource percentage and value for player_self.resource_pct.",
        )
        sys_parts.append(
            f"LOCAL OPENCV+OCR [RESOURCE] BAR SENSOR: {r_disp} (type={r_type}, resource_pct={r_pct}). "
            f"Trust this exact value for player_self.resource_pct. {mech_rule}"
        )

    prompts = normalize_vlm_prompts(vlm_prompts)
    sens_rules = prompts["sensitivity_rules"]
    sens_key = sensitivity if sensitivity in sens_rules else "balanced"
    if proactive:
        sys_parts.append(sens_rules[sens_key])

    system_prompt = "\n".join(sys_parts)

    few_shot_msgs: list[dict[str, Any]] = []
    for sample in (few_shot_samples or [])[:3]:
        s_b64 = sample.get("image_b64")
        s_gt = sample.get("ground_truth")
        if not s_b64 or not isinstance(s_gt, dict):
            continue
        gt_obj = dict(s_gt)
        if proactive:
            gt_obj.setdefault("should_react", gt_obj.get("scene_mode") not in ("loading_or_charselect",))
            gt_obj.setdefault("keywords", ["wow", f"wow-{wow_version}"])
        else:
            gt_obj.pop("should_react", None)
            gt_obj.pop("keywords", None)
        few_shot_msgs.append(
            {
                "role": "user",
                "content": f"Reference example ({ver_label}). Output strict JSON for this frame.",
                "images": [s_b64],
            }
        )
        few_shot_msgs.append(
            {
                "role": "assistant",
                "content": json.dumps(gt_obj, ensure_ascii=False),
            }
        )

    user_text = f"Analyze this current {ver_label} screen."
    if user_prompt.strip():
        user_text += f" User question: {user_prompt.strip()[:220]}"
    if proactive:
        user_text += f" Follow {sens_key.upper()} reaction policy. Return ONLY valid JSON."
    else:
        user_text += " Return ONLY valid JSON."

    raw_parsed, ms = vlm_client.call_structured_vision(
        system_prompt=system_prompt,
        user_text=user_text,
        img_b64=img_b64,
        schema=WOW_PROACTIVE_SCHEMA if proactive else WOW_CAPTURE_SCHEMA,
        few_shot_messages=few_shot_msgs if (few_shot_msgs and not (bridge_info and bridge_info.get("ok"))) else None,
        num_predict_override=340 if (bridge_info and bridge_info.get("ok")) else 480,
        ollama_url_override=ollama_url,
        model_override=model,
    )

    wow_state, evidence, summary, keywords = reconcile_wow_output(
        raw_parsed,
        wow_version,
        profile,
        party_info=party_info,
        resource_info=resource_info,
        bridge_info=bridge_info,
    )
    should_react = bool(raw_parsed.get("should_react", True)) if proactive else True
    if proactive and sens_key == "chatty" and wow_state["scene_mode"] != "loading_or_charselect":
        should_react = True

    result: dict[str, Any] = {
        "wow_version": wow_version,
        "wow_state": wow_state,
        "visible_evidence": evidence,
        "summary": summary,
        "keywords": keywords,
        "mood_hint": wow_state["mood_hint"],
        "game_scene_mode": str(wow_state.get("game_scene_mode") or "other"),
        "tension": str(wow_state.get("tension") or "mid"),
    }
    if proactive:
        result["should_react"] = should_react
    return result, ms
