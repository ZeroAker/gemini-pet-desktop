from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from vision.config import VlmConfig
from vision.privacy import redact_sensitive_text
from vision.wow_vision import (
    WOW_CAPTURE_SCHEMA,
    WOW_PROACTIVE_SCHEMA,
    WOW_SYSTEM_PROMPT_BASE,
    analyze_wow_frame,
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
        num_ctx_override: int | None = None,
        ollama_url_override: str | None = None,
        model_override: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        base_url = (ollama_url_override or self.config.base_url).rstrip("/")
        model_name = (model_override or self.config.model).strip()
        url = f"{base_url}/api/chat"
        use_legacy_prefill = (not self.config.think) and self._is_legacy_qwen3_model(model_name)
        num_predict = max(64, int(num_predict_override or self.config.num_predict))

        def build_payload(
            include_think_flag: bool,
            ctx_override: int | None = None,
            predict_override: int | None = None,
        ) -> dict[str, Any]:
            sys_text = ("/no_think\n" + system_prompt) if use_legacy_prefill else system_prompt
            messages: list[dict[str, Any]] = [{"role": "system", "content": sys_text}]
            if few_shot_messages:
                messages.extend(few_shot_messages)
            messages.append({"role": "user", "content": user_text, "images": [img_b64]})
            if use_legacy_prefill and include_think_flag:
                messages.append({"role": "assistant", "content": "<think>\n\n</think>\n"})

            base_ctx = (
                max(2048, int(num_ctx_override))
                if num_ctx_override
                else (6144 if few_shot_messages else 4096)
            )
            num_ctx = max(base_ctx, int(ctx_override)) if ctx_override else base_ctx
            eff_predict = max(num_predict, int(predict_override)) if predict_override else num_predict
            body: dict[str, Any] = {
                "model": model_name,
                "stream": False,
                "keep_alive": self.config.keep_alive,
                "format": schema,
                "options": {
                    "temperature": 0.0,
                    "num_predict": eff_predict,
                    "num_ctx": num_ctx,
                },
                "messages": messages,
            }
            if include_think_flag:
                body["think"] = self.config.think
            return body

        t0 = time.perf_counter()
        use_think_flag = True
        used_ctx_override: int | None = None
        used_num_predict = num_predict
        resp = self._client.post(url, json=build_payload(use_think_flag))
        if resp.status_code == 400 and "think" in resp.text.lower():
            use_think_flag = False
            resp = self._client.post(url, json=build_payload(use_think_flag))
        if resp.status_code == 400 and any(k in resp.text.lower() for k in ("context size", "exceeds", "n_ctx")):
            used_ctx_override = 8192
            resp = self._client.post(url, json=build_payload(use_think_flag, ctx_override=used_ctx_override))
        if resp.status_code >= 400:
            err_detail = (resp.text or "").strip().replace("\n", " ")[:240]
            raise RuntimeError(f"Ollama HTTP {resp.status_code}: {err_detail}")

        data = resp.json()
        msg = data.get("message") or {}
        content = str(msg.get("content") or "").strip()
        done_reason = str(data.get("done_reason") or "").strip().lower()
        thinking_fallback = str(msg.get("thinking") or "").strip()

        def try_parse(raw_content: str, raw_thinking: str) -> dict[str, Any] | None:
            if raw_content:
                return self._parse_json_content(raw_content)
            if raw_thinking:
                return self._parse_json_content(raw_thinking)
            return None

        parsed_result: dict[str, Any] | None = None
        parse_err: Exception | None = None
        try:
            parsed_result = try_parse(content, thinking_fallback)
        except Exception as exc:
            parse_err = exc

        if (parsed_result is None and parse_err is not None) or (done_reason == "length" and parsed_result is None):
            retry_predict = min(800, max(int(used_num_predict * 1.6), 560))
            if retry_predict > used_num_predict:
                used_num_predict = retry_predict
                retry_resp = self._client.post(
                    url,
                    json=build_payload(
                        use_think_flag,
                        ctx_override=used_ctx_override,
                        predict_override=retry_predict,
                    ),
                )
                if retry_resp.status_code >= 400:
                    err_detail = (retry_resp.text or "").strip().replace("\n", " ")[:240]
                    raise RuntimeError(f"Ollama HTTP {retry_resp.status_code}: {err_detail}")
                data = retry_resp.json()
                msg = data.get("message") or {}
                content = str(msg.get("content") or "").strip()
                done_reason = str(data.get("done_reason") or "").strip().lower()
                thinking_fallback = str(msg.get("thinking") or "").strip()
                parse_err = None
                try:
                    parsed_result = try_parse(content, thinking_fallback)
                except Exception as exc:
                    parse_err = exc

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if parsed_result is not None:
            return parsed_result, elapsed_ms
        if parse_err is not None:
            if done_reason == "length":
                snippet = (content or thinking_fallback)[:160]
                raise RuntimeError(
                    f"Ollama JSON truncated (done_reason=length, num_predict={used_num_predict}): {snippet}"
                ) from parse_err
            raise parse_err
        if done_reason == "length":
            raise RuntimeError(
                f"Ollama returned empty content (truncated, done_reason=length, num_predict={used_num_predict})"
            )
        raise RuntimeError("Ollama returned empty content")

    def call_structured_vision(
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
        """Public generic structured-JSON vision inference endpoint for game-specific modules."""
        return self._call_ollama(
            system_prompt=system_prompt,
            user_text=user_text,
            img_b64=img_b64,
            schema=schema,
            few_shot_messages=few_shot_messages,
            num_predict_override=num_predict_override,
            ollama_url_override=ollama_url_override,
            model_override=model_override,
        )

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
        fast_mode: bool = False,
        scene_type: str = "",
        ocr_excerpt: str = "",
        num_predict_override: int | None = None,
        summary_max_chars: int = 150,
    ) -> tuple[dict[str, Any], float]:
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
        few_shot_msgs = (
            []
            if fast_mode
            else self._build_generic_few_shot_messages(few_shot_samples, app_identity or app_title, proactive=True)
        )
        effective_summary_cap = max(80, min(280, int(summary_max_chars or (90 if fast_mode else 150))))
        ocr_clean = redact_sensitive_text(str(ocr_excerpt or "")).strip()[:550]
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
        default_fast_predict = 420 if (is_game_mode or bool(atlas_prompt_block.strip())) else 380
        effective_num_predict = (
            max(120, int(num_predict_override))
            if num_predict_override is not None and int(num_predict_override) > 0
            else (default_fast_predict if fast_mode else None)
        )
        parsed, ms = self._call_ollama(
            system_prompt=system_prompt,
            user_text=user_text,
            img_b64=img_b64,
            schema=GAME_PROACTIVE_SCHEMA if is_game_mode else PROACTIVE_SCHEMA,
            few_shot_messages=few_shot_msgs or None,
            num_predict_override=effective_num_predict,
            num_ctx_override=None,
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
        return parsed, ms

    def analyze_wow(
        self,
        img_b64: str,
        **kwargs: Any,
    ) -> tuple[dict[str, Any], float]:
        """Backward-compatible wrapper delegating WoW schema/prompt logic to vision.wow_vision.analyze_wow_frame."""
        return analyze_wow_frame(self, img_b64, **kwargs)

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
