from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from vision.config import VlmConfig
from vision.privacy import redact_sensitive_text
from vision.wow_bridge import bridge_to_prompt_block
from vision.wow_vision import (
    WOW_GROUP_MODES,
    WOW_MOOD_HINTS,
    WOW_PET_STATUSES,
    WOW_PLAYER_STATUSES,
    WOW_RESOURCE_MECHANICS_PROMPT,
    WOW_SCENE_MODES,
    WOW_TARGET_KINDS,
    reconcile_wow_output,
)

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

WOW_SYSTEM_PROMPT_BASE = (
    "You are a precision World of Warcraft (魔獸世界) structured screen telemetry sensor for an AI desktop pet. "
    "LANGUAGE RULE: Write zone_name, highlight_event, and summary STRICTLY in Traditional Chinese (繁體中文). "
    "NEVER use Simplified Chinese characters; keep exact in-game boss/mob/zone/character names and numbers literal. "
    "CRITICAL ANTI-CONFUSION RULES:\n"
    "1) If the image contains a top '4K ZOOM' HUD strip and colored labeled boxes ([PLAYER], [TARGET], [ZONE], [DPS], [PARTY], [ALERT]), "
    "read EACH JSON field STRICTLY from its designated labeled box:\n"
    "   - player_self & pet: Read ONLY from [PLAYER]. The LARGER main unit frame with the player's portrait & name is player_self (NEVER copy a boss/enemy/NPC/party-member or pet HP into player_self!). "
    "If a SMALLER secondary pet unit frame is visible beside/below the main frame inside [PLAYER], report it ONLY under pet (present=true, hp_pct, status='normal'|'low_hp'|'dead'); otherwise set pet.present=false, hp_pct=-1, status='none'.\n"
    "   - target_entity & target_of_target: Read ONLY from [TARGET]. The larger main unit frame is target_entity (if none/unreadable: name='', kind='none', hp_pct=-1, target_of_target=''). "
    "If a smaller sub-frame (Target of Target / ToT) appears at the bottom-right inside [TARGET], put its character/unit name into target_entity.target_of_target (especially note in highlight_event if a hostile mob/boss is targeting the player = OT/仇恨轉移!).\n"
    "   - zone_name: ONLY read from [ZONE] (top-right minimap header or world map title). If unreadable, set ''.\n"
    "   - group_mode: Check [PARTY] / raid frames (solo vs party_5 vs raid).\n"
    "   - highlight_event: Pick the single most interesting concrete gameplay detail from [DPS], [ALERT], [TARGET], [PLAYER], or local resource sensor (e.g. OT aggro on player, pet low HP/dead, low mana/OOM, DPS rank, rare/boss HP%, purple loot, Need/Greed roll, dead/ghost, AH browsing). Leave '' if nothing notable.\n"
    "   - visual_scene: Describe ONLY concrete visual things actually visible in the 3D world or open UI windows (15-65 chars Traditional Chinese): character action/mount/flying/swimming, environment/landmarks/weather, visible mob pack count, spell/ground AoE/fire effects, or open panels (Auction House, bags, talent tree, world map, quest dialog, vendor, loot roll). NEVER repeat raw HP%/Mana%/zone numbers here.\n"
    "2) Use the bottom annotated overview to determine scene_mode and visual_scene accurately (combat, dungeon_raid, city_idle, open_world_travel, auction_house, dead_ghost, loot_roll, menu_bag, loading_or_charselect).\n"
    "3) NEVER invent unreadable text or guess durations. Return ONLY valid JSON matching the schema."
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
    "Return ONLY JSON matching the schema."
)

SENSITIVITY_RULES: dict[str, str] = {
    "chatty": (
        "REACTION POLICY (CHATTY): Set should_react=true for ALMOST ANY visible activity "
        "(coding, browsing, watching videos, gaming, reading, editing, etc.). "
        "ONLY set should_react=false if the screen is completely blank, black, locked, or unreadable."
    ),
    "balanced": (
        "REACTION POLICY (BALANCED): Set should_react=true whenever you see concrete user activity "
        "(writing/debugging code, reading an article/post, watching video, playing a game, errors, or clear UI content). "
        "ONLY set should_react=false for empty desktop, blank/loading screens, or totally uninteresting OS dialogs."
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


class LocalVlmClient:
    """Fast Ollama vision client (Qwen3.5 / Qwen4 native think=false; legacy Qwen3-VL fallback)."""

    def __init__(self, config: VlmConfig) -> None:
        self.config = config
        self._client = httpx.Client(timeout=config.timeout_sec)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _is_legacy_qwen3_model(model_name: str) -> bool:
        low = (model_name or "").strip().lower()
        return low.startswith("qwen3-vl") or low.startswith("qwen3:") or low == "qwen3"

    @staticmethod
    def _matches_model_name(installed: str, target: str) -> bool:
        inst = (installed or "").strip().lower()
        tgt = (target or "").strip().lower()
        if not inst or not tgt:
            return False
        if inst == tgt:
            return True
        if ":" not in tgt and inst == f"{tgt}:latest":
            return True
        if ":" not in tgt and inst.startswith(f"{tgt}:"):
            return True
        return False

    @staticmethod
    def _parse_json_content(raw_text: str) -> dict[str, Any]:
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

    def check_status(self) -> dict[str, Any]:
        url = f"{self.config.base_url.rstrip('/')}/api/tags"
        try:
            resp = self._client.get(url, timeout=3.0)
            resp.raise_for_status()
            models = [m.get("name", "") for m in (resp.json().get("models") or []) if isinstance(m, dict)]
            ready = any(self._matches_model_name(m, self.config.model) for m in models)
            return {
                "online": True,
                "modelReady": ready,
                "model": self.config.model,
                "ollamaUrl": self.config.base_url,
                "availableModels": models,
            }
        except Exception as exc:
            return {
                "online": False,
                "modelReady": False,
                "model": self.config.model,
                "ollamaUrl": self.config.base_url,
                "error": str(exc),
            }

    def _call_ollama(
        self,
        *,
        system_prompt: str,
        user_text: str,
        img_b64: str,
        schema: dict[str, Any],
        few_shot_messages: list[dict[str, Any]] | None = None,
        num_predict_override: int | None = None,
        ollama_url_override: str | None = None,
        model_override: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        base_url = (ollama_url_override or self.config.base_url).rstrip("/")
        model_name = (model_override or self.config.model).strip()
        url = f"{base_url}/api/chat"
        use_legacy_prefill = (not self.config.think) and self._is_legacy_qwen3_model(model_name)
        num_predict = max(320, num_predict_override or self.config.num_predict)

        def build_payload(include_think_flag: bool) -> dict[str, Any]:
            sys_text = ("/no_think\n" + system_prompt) if use_legacy_prefill else system_prompt
            messages: list[dict[str, Any]] = [{"role": "system", "content": sys_text}]
            if few_shot_messages:
                messages.extend(few_shot_messages)
            messages.append({"role": "user", "content": user_text, "images": [img_b64]})
            if use_legacy_prefill and include_think_flag:
                messages.append({"role": "assistant", "content": "<think>\n\n</think>\n"})

            body: dict[str, Any] = {
                "model": model_name,
                "stream": False,
                "keep_alive": self.config.keep_alive,
                "format": schema,
                "options": {"temperature": 0.0, "num_predict": num_predict},
                "messages": messages,
            }
            if include_think_flag:
                body["think"] = self.config.think
            return body

        t0 = time.perf_counter()
        resp = self._client.post(url, json=build_payload(True))
        if resp.status_code == 400 and "think" in resp.text.lower():
            resp = self._client.post(url, json=build_payload(False))
        resp.raise_for_status()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        data = resp.json()
        msg = data.get("message") or {}
        content = str(msg.get("content") or "").strip()
        if not content:
            thinking_fallback = str(msg.get("thinking") or "").strip()
            if thinking_fallback:
                return self._parse_json_content(thinking_fallback), elapsed_ms
            raise RuntimeError("Ollama returned empty content")
        return self._parse_json_content(content), elapsed_ms

    @staticmethod
    def _build_generic_few_shot_messages(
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

    def analyze_capture(
        self,
        img_b64: str,
        app_title: str,
        user_prompt: str = "",
        *,
        app_identity: str = "",
        process_name: str = "",
        focus_prompt: str = "",
        atlas_prompt_block: str = "",
        few_shot_samples: list[dict[str, Any]] | None = None,
        extra_tags: list[str] | None = None,
        vlm_prompts: dict[str, Any] | None = None,
        ollama_url: str | None = None,
        model: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        prompts = normalize_vlm_prompts(vlm_prompts)
        system_prompt = prompts["capture_system_prompt"]
        if focus_prompt.strip():
            system_prompt = f"{system_prompt}\nAPP-SPECIFIC FOCUS RULE: {focus_prompt.strip()}"
        if atlas_prompt_block.strip():
            system_prompt = f"{system_prompt}\n{atlas_prompt_block.strip()}"
        few_shot_msgs = self._build_generic_few_shot_messages(few_shot_samples, app_identity or app_title, proactive=False)
        prompt_line = f"Identified App/Game: {app_identity or app_title or 'Unknown'}."
        if process_name:
            prompt_line += f" Process: {process_name}."
        if app_title and app_title != app_identity:
            prompt_line += f" Window title: {app_title}."
        if user_prompt.strip():
            prompt_line += f" User question: {user_prompt.strip()[:240]}"
        if prompts["capture_user_suffix"]:
            prompt_line += f" {prompts['capture_user_suffix']}"
        parsed, ms = self._call_ollama(
            system_prompt=system_prompt,
            user_text=prompt_line,
            img_b64=img_b64,
            schema=CAPTURE_SCHEMA,
            few_shot_messages=few_shot_msgs or None,
            ollama_url_override=ollama_url,
            model_override=model,
        )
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
        return parsed, ms

    def analyze_proactive(
        self,
        img_b64: str,
        app_title: str,
        sensitivity: str = "balanced",
        *,
        app_identity: str = "",
        process_name: str = "",
        focus_prompt: str = "",
        atlas_prompt_block: str = "",
        few_shot_samples: list[dict[str, Any]] | None = None,
        extra_tags: list[str] | None = None,
        vlm_prompts: dict[str, Any] | None = None,
        ollama_url: str | None = None,
        model: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        prompts = normalize_vlm_prompts(vlm_prompts)
        sens_rules = prompts["sensitivity_rules"]
        sens_key = sensitivity if sensitivity in sens_rules else "balanced"
        system_prompt = f"{prompts['proactive_system_prompt']}\n{sens_rules[sens_key]}"
        if focus_prompt.strip():
            system_prompt = f"{system_prompt}\nAPP-SPECIFIC FOCUS RULE: {focus_prompt.strip()}"
        if atlas_prompt_block.strip():
            system_prompt = f"{system_prompt}\n{atlas_prompt_block.strip()}"
        few_shot_msgs = self._build_generic_few_shot_messages(few_shot_samples, app_identity or app_title, proactive=True)
        user_text = (
            f"Identified App/Game: {app_identity or app_title or 'Unknown'}. "
            + (f"Process: {process_name}. " if process_name else "")
            + f"Follow the {sens_key.upper()} reaction policy strictly."
            + (f" {prompts['proactive_user_suffix']}" if prompts["proactive_user_suffix"] else "")
        )
        parsed, ms = self._call_ollama(
            system_prompt=system_prompt,
            user_text=user_text,
            img_b64=img_b64,
            schema=PROACTIVE_SCHEMA,
            few_shot_messages=few_shot_msgs or None,
            ollama_url_override=ollama_url,
            model_override=model,
        )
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
        # In chatty mode, if the VLM found concrete visible_evidence & summary, default to reacting
        if sens_key == "chatty" and parsed["visible_evidence"] and parsed["summary"]:
            parsed["should_react"] = True
        return parsed, ms

    def analyze_wow(
        self,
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
        ver_label = "WoW Forever (魔獸世界：永恆版)" if wow_version == "forever" else "WoW Retail (魔獸世界：正式服)"
        roster = [
            c
            for c in (profile.get("characters") or [])
            if isinstance(c, dict) and c.get("version") in ("all", wow_version)
        ]

        sys_parts = [WOW_SYSTEM_PROMPT_BASE]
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
            sys_parts.append(
                "BRIDGE + VISUAL DUAL-TRACK RULE (CRITICAL):\n"
                "GeminiPetBridge ALREADY supplies 100% exact zone, HP%, resource%, group count, and target name/HP%. "
                "Your PRIMARY VALUE is seeing the actual 3D game screen that Bridge CANNOT see!\n"
                "- In `visual_scene` (Traditional Chinese, 15-65 chars): NEVER repeat HP%/resource%/zone numbers. "
                "Report concrete visual facts from the screenshot: mount/flying/swimming/combat pose, visible mob pack size, "
                "boss model/ground AoE/spell effects, architecture/scenery, or open UI panels (Auction House, bags, talent tree, map, quest dialog, loot roll).\n"
                "- In `summary` (Traditional Chinese, 1 sentence): Fuse BOTH the Bridge context AND your `visual_scene` observation naturally."
            )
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

        # Build optional few-shot turns from user's locally corrected golden samples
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

        raw_parsed, ms = self._call_ollama(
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
        }
        if proactive:
            result["should_react"] = should_react
        return result, ms

    def scout_frame(
        self,
        img_b64: str,
        *,
        stage1_mode: str = "strip_3frame",
        app_identity: str = "",
        wow_version: str | None = None,
        sensitivity: str = "balanced",
        ollama_url: str | None = None,
        model: str | None = None,
    ) -> tuple[dict[str, Any], float]:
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

        user_text = f"{ctx_line} {mode_hint} {sens_hint} Output strict JSON."
        parsed, ms = self._call_ollama(
            system_prompt=SCOUT_SYSTEM_PROMPT,
            user_text=user_text,
            img_b64=img_b64,
            schema=SCOUT_SCHEMA,
            num_predict_override=96,
            ollama_url_override=ollama_url,
            model_override=model,
        )
        trigger = bool(parsed.get("trigger", False))
        event_type = str(parsed.get("event_type") or "none").strip().lower()
        if event_type not in SCOUT_EVENT_TYPES:
            event_type = "interesting_moment" if trigger else "none"
        if event_type == "none":
            trigger = False
        reason = redact_sensitive_text(str(parsed.get("reason") or "")).strip()[:40]
        return {"trigger": trigger, "event_type": event_type, "reason": reason}, ms
