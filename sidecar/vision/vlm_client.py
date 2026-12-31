"""Thin public facade for local Ollama VLM inference (Qwen3.5/Qwen4 native think=false; Qwen3 fallback).

Preserves all public schemas, prompt constants, helpers, and LocalVlmClient method signatures.
"""
from __future__ import annotations

from typing import Any

import httpx

from vision.config import VlmConfig
from vision.privacy import redact_sensitive_text
from vision.vlm import ollama_http, parsers, request_builder
from vision.vlm.prompts import (
    CAPTURE_SCHEMA, CAPTURE_SYSTEM_PROMPT, DEFAULT_CAPTURE_USER_SUFFIX,
    DEFAULT_PROACTIVE_USER_SUFFIX, GAME_PROACTIVE_SCHEMA, GAME_SCENE_MODES,
    PROACTIVE_SCHEMA, PROACTIVE_SYSTEM_PROMPT_BASE, SCENE_TENSIONS,
    SCOUT_EVENT_TYPES, SCOUT_SCHEMA, SCOUT_SYSTEM_PROMPT, SENSITIVITY_RULES,
    get_default_vlm_prompts_dict, normalize_vlm_prompts,
)
from vision.wow_vision import (
    WOW_CAPTURE_SCHEMA, WOW_PROACTIVE_SCHEMA, WOW_SYSTEM_PROMPT_BASE, analyze_wow_frame,
)

__all__ = [
    "CAPTURE_SCHEMA", "CAPTURE_SYSTEM_PROMPT", "DEFAULT_CAPTURE_USER_SUFFIX",
    "DEFAULT_PROACTIVE_USER_SUFFIX", "GAME_PROACTIVE_SCHEMA", "GAME_SCENE_MODES",
    "LocalVlmClient", "PROACTIVE_SCHEMA", "PROACTIVE_SYSTEM_PROMPT_BASE",
    "SCENE_TENSIONS", "SCOUT_EVENT_TYPES", "SCOUT_SCHEMA", "SCOUT_SYSTEM_PROMPT",
    "SENSITIVITY_RULES", "WOW_CAPTURE_SCHEMA", "WOW_PROACTIVE_SCHEMA",
    "WOW_SYSTEM_PROMPT_BASE", "analyze_wow_frame",
    "get_default_vlm_prompts_dict", "normalize_vlm_prompts",
]


class LocalVlmClient:
    """Fast Ollama vision client (Qwen3.5 / Qwen4 native think=false; legacy Qwen3-VL fallback)."""

    def __init__(self, config: VlmConfig) -> None:
        self.config = config
        self._client = httpx.Client(timeout=config.timeout_sec)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _is_legacy_qwen3_model(model_name: str) -> bool:
        return ollama_http.is_legacy_qwen3_model(model_name)

    @staticmethod
    def _matches_model_name(installed: str, target: str) -> bool:
        return ollama_http.matches_model_name(installed, target)

    @staticmethod
    def _parse_json_content(raw_text: str) -> dict[str, Any]:
        return parsers.parse_json_content(raw_text)

    @staticmethod
    def _build_generic_few_shot_messages(
        few_shot_samples: list[dict[str, Any]] | None,
        game_label: str,
        *,
        proactive: bool,
    ) -> list[dict[str, Any]]:
        return request_builder.build_generic_few_shot_messages(
            few_shot_samples, game_label, proactive=proactive,
        )

    def check_status(self) -> dict[str, Any]:
        return ollama_http.check_ollama_status(self._client, self.config)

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
        return ollama_http.call_ollama_chat(
            self._client, self.config,
            system_prompt=system_prompt, user_text=user_text, img_b64=img_b64,
            schema=schema, few_shot_messages=few_shot_messages,
            num_predict_override=num_predict_override, num_ctx_override=num_ctx_override,
            ollama_url_override=ollama_url_override, model_override=model_override,
        )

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
            system_prompt=system_prompt, user_text=user_text, img_b64=img_b64,
            schema=schema, few_shot_messages=few_shot_messages,
            num_predict_override=num_predict_override,
            ollama_url_override=ollama_url_override, model_override=model_override,
        )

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
        system_prompt, prompt_line = request_builder.build_capture_prompts(
            app_title=app_title, user_prompt=user_prompt, app_identity=app_identity,
            process_name=process_name, focus_prompt=focus_prompt,
            atlas_prompt_block=atlas_prompt_block, vlm_prompts=vlm_prompts,
        )
        few_shot_msgs = self._build_generic_few_shot_messages(
            few_shot_samples, app_identity or app_title, proactive=False,
        )
        parsed, ms = self._call_ollama(
            system_prompt=system_prompt, user_text=prompt_line, img_b64=img_b64,
            schema=CAPTURE_SCHEMA, few_shot_messages=few_shot_msgs or None,
            ollama_url_override=ollama_url, model_override=model,
        )
        return parsers.sanitize_capture_response(parsed), ms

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
        ocr_clean = redact_sensitive_text(str(ocr_excerpt or "")).strip()[:550]
        system_prompt, user_text, sens_key, is_game_mode = request_builder.build_proactive_prompts(
            app_title=app_title, sensitivity=sensitivity, app_identity=app_identity,
            process_name=process_name, focus_prompt=focus_prompt,
            atlas_prompt_block=atlas_prompt_block, vlm_prompts=vlm_prompts,
            fast_mode=fast_mode, scene_type=scene_type, ocr_clean=ocr_clean,
            summary_max_chars=summary_max_chars,
        )
        few_shot_msgs = [] if fast_mode else self._build_generic_few_shot_messages(
            few_shot_samples, app_identity or app_title, proactive=True,
        )
        effective_num_predict = request_builder.resolve_proactive_num_predict(
            num_predict_override, fast_mode=fast_mode,
            is_game_mode=is_game_mode, has_atlas_block=bool(atlas_prompt_block.strip()),
        )
        parsed, ms = self._call_ollama(
            system_prompt=system_prompt, user_text=user_text, img_b64=img_b64,
            schema=GAME_PROACTIVE_SCHEMA if is_game_mode else PROACTIVE_SCHEMA,
            few_shot_messages=few_shot_msgs or None, num_predict_override=effective_num_predict,
            num_ctx_override=None, ollama_url_override=ollama_url, model_override=model,
        )
        return parsers.sanitize_proactive_response(
            parsed, extra_tags=extra_tags, is_game_mode=is_game_mode, sens_key=sens_key,
        ), ms

    def analyze_wow(self, img_b64: str, **kwargs: Any) -> tuple[dict[str, Any], float]:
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
        user_text = request_builder.build_scout_user_text(
            stage1_mode=stage1_mode, app_identity=app_identity,
            wow_version=wow_version, sensitivity=sensitivity,
        )
        parsed, ms = self._call_ollama(
            system_prompt=SCOUT_SYSTEM_PROMPT, user_text=user_text, img_b64=img_b64,
            schema=SCOUT_SCHEMA, num_predict_override=96,
            ollama_url_override=ollama_url, model_override=model,
        )
        return parsers.sanitize_scout_response(parsed), ms
