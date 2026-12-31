"""Internal submodules for LocalVlmClient: prompts, request_builder, parsers, and ollama_http.

External callers should import from vision.vlm_client to preserve the public facade.
"""
from vision.vlm.ollama_http import call_ollama_chat, check_ollama_status, is_legacy_qwen3_model, matches_model_name
from vision.vlm.parsers import parse_json_content, sanitize_capture_response, sanitize_proactive_response, sanitize_scout_response
from vision.vlm.prompts import (
    CAPTURE_SCHEMA, CAPTURE_SYSTEM_PROMPT, DEFAULT_CAPTURE_USER_SUFFIX, DEFAULT_PROACTIVE_USER_SUFFIX,
    GAME_PROACTIVE_SCHEMA, GAME_SCENE_MODES, PROACTIVE_SCHEMA, PROACTIVE_SYSTEM_PROMPT_BASE,
    SCENE_TENSIONS, SCOUT_EVENT_TYPES, SCOUT_SCHEMA, SCOUT_SYSTEM_PROMPT, SENSITIVITY_RULES,
    get_default_vlm_prompts_dict, normalize_vlm_prompts,
)
from vision.vlm.request_builder import (
    build_capture_prompts, build_generic_few_shot_messages, build_proactive_prompts,
    build_scout_user_text, resolve_proactive_num_predict,
)

__all__ = [
    "CAPTURE_SCHEMA", "CAPTURE_SYSTEM_PROMPT", "DEFAULT_CAPTURE_USER_SUFFIX", "DEFAULT_PROACTIVE_USER_SUFFIX",
    "GAME_PROACTIVE_SCHEMA", "GAME_SCENE_MODES", "PROACTIVE_SCHEMA", "PROACTIVE_SYSTEM_PROMPT_BASE",
    "SCENE_TENSIONS", "SCOUT_EVENT_TYPES", "SCOUT_SCHEMA", "SCOUT_SYSTEM_PROMPT", "SENSITIVITY_RULES",
    "build_capture_prompts", "build_generic_few_shot_messages", "build_proactive_prompts", "build_scout_user_text",
    "call_ollama_chat", "check_ollama_status", "get_default_vlm_prompts_dict", "is_legacy_qwen3_model",
    "matches_model_name", "normalize_vlm_prompts", "parse_json_content", "resolve_proactive_num_predict",
    "sanitize_capture_response", "sanitize_proactive_response", "sanitize_scout_response",
]
