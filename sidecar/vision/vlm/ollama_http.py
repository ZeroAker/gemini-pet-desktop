"""Ollama HTTP transport for local VLM chat/status calls.

Handles native think=false for Qwen3.5/Qwen4, /no_think prefill fallback for legacy Qwen3,
context-size 400 retry, and JSON truncation retry on done_reason=length.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from vision.config import VlmConfig
from vision.vlm.parsers import parse_json_content


def is_legacy_qwen3_model(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    return low.startswith("qwen3-vl") or low.startswith("qwen3:") or low == "qwen3"


def matches_model_name(installed: str, target: str) -> bool:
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


def check_ollama_status(client: httpx.Client, config: VlmConfig) -> dict[str, Any]:
    url = f"{config.base_url.rstrip('/')}/api/tags"
    try:
        resp = client.get(url, timeout=3.0)
        resp.raise_for_status()
        models = [m.get("name", "") for m in (resp.json().get("models") or []) if isinstance(m, dict)]
        ready = any(matches_model_name(m, config.model) for m in models)
        return {
            "online": True,
            "modelReady": ready,
            "model": config.model,
            "ollamaUrl": config.base_url,
            "availableModels": models,
        }
    except Exception as exc:
        return {
            "online": False,
            "modelReady": False,
            "model": config.model,
            "ollamaUrl": config.base_url,
            "error": str(exc),
        }


def call_ollama_chat(
    client: httpx.Client,
    config: VlmConfig,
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
    base_url = (ollama_url_override or config.base_url).rstrip("/")
    model_name = (model_override or config.model).strip()
    url = f"{base_url}/api/chat"
    use_legacy_prefill = (not config.think) and is_legacy_qwen3_model(model_name)
    num_predict = max(64, int(num_predict_override or config.num_predict))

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
            "keep_alive": config.keep_alive,
            "format": schema,
            "options": {
                "temperature": 0.0,
                "num_predict": eff_predict,
                "num_ctx": num_ctx,
            },
            "messages": messages,
        }
        if include_think_flag:
            body["think"] = config.think
        return body

    t0 = time.perf_counter()
    use_think_flag = True
    used_ctx_override: int | None = None
    used_num_predict = num_predict
    resp = client.post(url, json=build_payload(use_think_flag))
    if resp.status_code == 400 and "think" in resp.text.lower():
        use_think_flag = False
        resp = client.post(url, json=build_payload(use_think_flag))
    if resp.status_code == 400 and any(k in resp.text.lower() for k in ("context size", "exceeds", "n_ctx")):
        used_ctx_override = 8192
        resp = client.post(url, json=build_payload(use_think_flag, ctx_override=used_ctx_override))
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
            return parse_json_content(raw_content)
        if raw_thinking:
            return parse_json_content(raw_thinking)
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
            retry_resp = client.post(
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
