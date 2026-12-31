"""Pure JSON schemas, default prompt constants, and normalization helpers for LocalVlmClient.

Contains no HTTP calls, redaction, or WoW imports.
Invariant: prompt texts must stay aligned 1:1 with stage_c/dataset_builder.py runtime strings.
"""
from __future__ import annotations

from typing import Any

CAPTURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "visible_evidence": {
            "type": "array",
            "items": {"type": "string"},
        },
        "summary": {"type": "string"},
        "mood_hint": {
            "type": "string",
            "enum": ["idle", "happy", "caring", "thinking", "excited", "surprised", "teasing"],
        },
    },
    "required": ["visible_evidence", "summary", "mood_hint"],
}

GAME_SCENE_MODES = [
    "boss_fight",
    "combat",
    "story_dialogue",
    "cutscene",
    "gacha_menu",
    "exploration",
    "driving",
    "loading",
    "menu",
    "other",
]
SCENE_TENSIONS = ["low", "mid", "high"]

PROACTIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "visible_evidence": {
            "type": "array",
            "items": {"type": "string"},
        },
        "should_react": {"type": "boolean"},
        "summary": {"type": "string"},
        "keywords": {
            "type": "array",
            "items": {"type": "string"},
        },
        "mood_hint": {
            "type": "string",
            "enum": ["idle", "happy", "caring", "thinking", "excited", "surprised", "teasing"],
        },
    },
    "required": ["visible_evidence", "should_react", "summary", "keywords", "mood_hint"],
}

GAME_PROACTIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **PROACTIVE_SCHEMA["properties"],
        "game_scene_mode": {"type": "string", "enum": GAME_SCENE_MODES},
        "tension": {"type": "string", "enum": SCENE_TENSIONS},
    },
    "required": ["visible_evidence", "should_react", "summary", "keywords", "mood_hint", "game_scene_mode", "tension"],
}

SCOUT_EVENT_TYPES = [
    "boss_engage",
    "low_hp",
    "dead_ghost",
    "loot_roll",
    "zone_change",
    "dps_highlight",
    "error_crash",
    "new_activity",
    "interesting_moment",
    "none",
]

SCOUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "trigger": {"type": "boolean"},
        "event_type": {"type": "string", "enum": SCOUT_EVENT_TYPES},
        "reason": {"type": "string"},
    },
    "required": ["trigger", "event_type", "reason"],
}

SCOUT_SYSTEM_PROMPT = (
    "You are an ultra-fast Stage-1 visual trigger scout for an AI desktop pet. "
    "Your ONLY job is to decide in milliseconds whether this low-res frame (or 3-frame temporal filmstrip [T-2] -> [T-1] -> [NOW]) "
    "shows a genuinely notable moment worth triggering a full 4K high-resolution analysis. "
    "Set trigger=true ONLY for concrete notable events: "
    "boss/elite combat start or big HP shift (boss_engage), player low HP/danger (low_hp), death/ghost/wipe (dead_ghost), "
    "loot/Need-Greed/reward popup (loot_roll), clear zone/dungeon/scene change (zone_change), big DPS/achievement highlight (dps_highlight), "
    "obvious app error/crash/build failure (error_crash), clear switch to a new video/task/app (new_activity), or another clear fun moment (interesting_moment). "
    "Set trigger=false and event_type='none' for routine idle standing, repetitive walking/camera turning, static menus, loading screens, or minor unremarkable movement. "
    "Write reason in Traditional Chinese under 20 chars. Return ONLY JSON."
)

CAPTURE_SYSTEM_PROMPT = (
    "You are a strict, high-precision desktop vision sensor for an AI desktop pet. "
    "LANGUAGE RULE: Write visible_evidence and summary STRICTLY in Traditional Chinese (繁體中文). "
    "NEVER use Simplified Chinese characters (e.g. NEVER write 屏幕/视频/剩余/任务/加载; use 螢幕/影片/剩餘/任務/載入), NEVER write English sentences, and NEVER use awkward spoken Cantonese slang (keep proper nouns, game/skill/boss names, numbers, and code tokens exact). "
    "STEP 1 (visible_evidence): List 2 to 4 concrete, high-signal literal readings ACTUALLY visible on screen "
    "(e.g. exact boss/mob name + HP%, zone name, DPS rank, alert/loot line, video title/channel, filename/error message, or dialog speaker). "
    "If an APP-SPECIFIC FOCUS RULE is provided below, it OVERRIDES generic UI descriptions—NEVER list generic HUD layout, action bars, sidebars, or 'Chinese text'. "
    "STEP 2 (summary): Synthesize ONLY the concrete facts from visible_evidence into a dense, factual Traditional Chinese briefing (1-2 sentences, under 180 chars). "
    "NEVER start with filler like '畫面顯示使用者正在...' or '螢幕上可以看到...'—state the exact activity, target/topic, and key numbers/events directly. "
    "Do NOT invent details or guess unreadable tiny text; if the image is blank or unclear, state that objectively. "
    "NEVER transcribe passwords, API keys, bank balances, private chat/whispers, or personal identifiers. "
    "IGNORE non-gameplay overlays: NEVER transcribe or mention UID, player/account ID, server/channel ID, version/beta watermarks, FPS/ping/latency counters, system clock, or routine keybind prompts. "
    "Return ONLY JSON matching the schema."
)

PROACTIVE_SYSTEM_PROMPT_BASE = (
    "You are a strict, high-precision proactive screen sensor for an AI desktop pet. "
    "LANGUAGE RULE: Write visible_evidence and summary STRICTLY in Traditional Chinese (繁體中文). "
    "NEVER use Simplified Chinese characters, NEVER write English sentences, and NEVER use awkward spoken Cantonese slang (keep proper nouns, boss/skill/file names, numbers, and code tokens exact). "
    "STEP 1 (visible_evidence): List 2 to 4 concrete, specific literal readings ACTUALLY visible in the image "
    "(exact boss/mob name + HP%, zone name, party status, DPS/heal rank, rare/loot alert, video title/channel, code topic/error, etc.). "
    "If an APP-SPECIFIC FOCUS RULE is provided below, strictly obey its priority order and NEVER list generic HUD layout or boilerplate UI elements. "
    "STEP 2 (summary): Combine visible_evidence into a concise, information-dense Traditional Chinese factual summary (under 150 chars). "
    "NEVER waste characters on filler like '畫面顯示使用者正在玩...' or '介面有很多按鈕'—report the exact situation, names, numbers, and notable events directly. "
    "Do NOT hallucinate actions, guess unreadable tiny text, or infer unshown events from the window title alone. "
    "Output 2 to 4 concise lowercase keywords representing the core app/topic/task (e.g. ['wow','煙網蛛后','dungeon'] or ['youtube','gaming']). "
    "NEVER guess or mention how long the user has been viewing the screen (no 'for hours', 'a long time', etc.). "
    "NEVER transcribe passwords, API keys, bank details, or private messages/whispers. "
    "IGNORE non-gameplay overlays: NEVER transcribe or mention UID, player/account ID, server/channel ID, version/beta watermarks, FPS/ping/latency counters, system clock, or routine keybind prompts. "
    "Return ONLY JSON matching the schema."
)

SENSITIVITY_RULES: dict[str, str] = {
    "chatty": (
        "REACTION POLICY (CHATTY): Set should_react=true for ALMOST ANY visible activity "
        "(coding, browsing, watching videos, gaming, reading, editing, etc.). "
        "ONLY set should_react=false if the screen is completely blank, black, locked, or unreadable."
    ),
    "balanced": (
        "REACTION POLICY (BALANCED): Set should_react=true for genuinely interesting or helpful moments: "
        "errors/crashes/build failures, active gameplay/combat/bosses/notable visuals or setbacks, a distinct new video/article topic, product/price comparison, or clear scene changes. "
        "Set should_react=false ONLY for routine plain code typing, empty desktop, blank/loading/transition screens, or totally uninteresting OS dialogs."
    ),
    "quiet": (
        "REACTION POLICY (QUIET): ONLY set should_react=true for obvious errors/crashes, completed tasks/popups, "
        "or clear entertainment (games/videos). Set should_react=false for routine coding, browsing, or idle screens."
    ),
}

DEFAULT_CAPTURE_USER_SUFFIX = (
    "Extract 2-4 concrete visible_evidence facts and a dense Traditional Chinese summary (no filler, no Simplified Chinese)."
)
DEFAULT_PROACTIVE_USER_SUFFIX = (
    "Extract 2-4 concrete visible_evidence readings and a dense Traditional Chinese factual summary (no filler, no Simplified Chinese)."
)


def _join_prompt_text(raw: Any, fallback: str, max_len: int = 3000) -> str:
    if isinstance(raw, list):
        joined = " ".join(str(line).strip() for line in raw if isinstance(line, str) and line.strip())
        return joined[:max_len] if joined else fallback
    if isinstance(raw, str) and raw.strip():
        return raw.strip()[:max_len]
    return fallback


def get_default_vlm_prompts_dict() -> dict[str, Any]:
    return {
        "capture_system_prompt": [CAPTURE_SYSTEM_PROMPT],
        "proactive_system_prompt": [PROACTIVE_SYSTEM_PROMPT_BASE],
        "sensitivity_rules": dict(SENSITIVITY_RULES),
        "capture_user_suffix": DEFAULT_CAPTURE_USER_SUFFIX,
        "proactive_user_suffix": DEFAULT_PROACTIVE_USER_SUFFIX,
    }


def normalize_vlm_prompts(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    src_sens = src.get("sensitivity_rules") if isinstance(src.get("sensitivity_rules"), dict) else {}
    return {
        "capture_system_prompt": _join_prompt_text(src.get("capture_system_prompt"), CAPTURE_SYSTEM_PROMPT, 3000),
        "proactive_system_prompt": _join_prompt_text(src.get("proactive_system_prompt"), PROACTIVE_SYSTEM_PROMPT_BASE, 3000),
        "sensitivity_rules": {
            "chatty": _join_prompt_text(src_sens.get("chatty"), SENSITIVITY_RULES["chatty"], 600),
            "balanced": _join_prompt_text(src_sens.get("balanced"), SENSITIVITY_RULES["balanced"], 600),
            "quiet": _join_prompt_text(src_sens.get("quiet"), SENSITIVITY_RULES["quiet"], 600),
        },
        "capture_user_suffix": _join_prompt_text(src.get("capture_user_suffix"), DEFAULT_CAPTURE_USER_SUFFIX, 400),
        "proactive_user_suffix": _join_prompt_text(src.get("proactive_user_suffix"), DEFAULT_PROACTIVE_USER_SUFFIX, 400),
    }
