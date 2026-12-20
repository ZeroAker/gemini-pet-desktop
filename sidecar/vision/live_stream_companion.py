from __future__ import annotations

import base64
import json
import logging
import queue
import re
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from vision.config import match_app_hint
from vision.privacy import evaluate_noise_window, evaluate_privacy, redact_sensitive_text
from vision.stream_watcher import (
    BRIDGE_URGENT_INSTANT_EVENTS,
    build_3frame_strip_jpeg,
    build_single_lowres_jpeg,
    compute_roi_max_diff_from_grays,
    extract_roi_grays,
)
from vision.wow_bridge import build_bridge_instant_raw_state, decode_wow_bridge, detect_bridge_fast_trigger
from vision.wow_vision import detect_wow_version

logger = logging.getLogger("vision.live_stream")

VALID_EMOTIONS = ("idle", "happy", "thinking", "sleepy", "caring")
_EMOTION_ALIASES: dict[str, str] = {
    "idle": "idle",
    "happy": "happy",
    "excited": "happy",
    "teasing": "happy",
    "thinking": "thinking",
    "surprised": "thinking",
    "sleepy": "sleepy",
    "caring": "caring",
    "worried": "caring",
    "alert": "caring",
}

LIVE_STREAM_PRESETS: dict[str, dict[str, Any]] = {
    "eco": {
        "interval_sec": 3.0,
        "frame_mode": "single",
        "max_w": 640,
        "max_h": 360,
        "cell_w": 320,
        "cell_h": 180,
        "jpeg_quality": 68,
        "diff_threshold": 2.8,
        "roi_diff_threshold": 3.0,
    },
    "balanced": {
        "interval_sec": 2.0,
        "frame_mode": "strip_3",
        "max_w": 768,
        "max_h": 432,
        "cell_w": 320,
        "cell_h": 180,
        "jpeg_quality": 72,
        "diff_threshold": 2.0,
        "roi_diff_threshold": 2.4,
    },
    "realtime": {
        "interval_sec": 1.2,
        "frame_mode": "strip_2",
        "max_w": 768,
        "max_h": 432,
        "cell_w": 384,
        "cell_h": 216,
        "jpeg_quality": 74,
        "diff_threshold": 1.5,
        "roi_diff_threshold": 2.0,
    },
}


def get_default_live_stream_config() -> dict[str, Any]:
    return {
        "preset": "balanced",       # eco | balanced | realtime
        "sensitivity": "balanced",  # quiet | balanced | chatty
        "min_react_gap_sec": 18,
        "settle_sec": 1.5,
        "max_stale_sec": 6.0,
        "gemini_relay": True,       # True: Qwen summarizes frame -> Gemini writes reaction (recommended)
        "wow_only": False,
    }


def sanitize_live_stream_config(raw: Any) -> dict[str, Any]:
    base = get_default_live_stream_config()
    if not isinstance(raw, dict):
        return base

    def _num(key: str, default: float, lo: float, hi: float) -> float:
        try:
            v = float(raw.get(key, default))
            if np.isfinite(v):
                return max(lo, min(hi, v))
        except (TypeError, ValueError):
            pass
        return default

    preset = str(raw.get("preset") or base["preset"]).strip().lower()
    if preset not in LIVE_STREAM_PRESETS:
        preset = base["preset"]

    sens = str(raw.get("sensitivity") or base["sensitivity"]).strip().lower()
    if sens not in ("quiet", "balanced", "chatty"):
        sens = base["sensitivity"]

    return {
        "preset": preset,
        "sensitivity": sens,
        "min_react_gap_sec": int(round(_num("min_react_gap_sec", base["min_react_gap_sec"], 8.0, 180.0))),
        "settle_sec": round(_num("settle_sec", base["settle_sec"], 0.4, 5.0), 1),
        "max_stale_sec": round(_num("max_stale_sec", base["max_stale_sec"], 3.0, 15.0), 1),
        "gemini_relay": bool(raw.get("gemini_relay", base["gemini_relay"])),
        "wow_only": bool(raw.get("wow_only", base["wow_only"])),
    }


def parse_live_stream_prefix(buffer: str) -> tuple[str, str, str]:
    """Classify streamed Qwen output before emitting tokens.

    Returns (state, emotion, remainder_text):
      - state == "pending": need more chars to decide PASS vs EMOTION|REPLY
      - state == "pass":    model chose to stay quiet
      - state == "react":   emotion resolved, remainder_text is safe to stream immediately
    """
    stripped = buffer.lstrip()
    if not stripped:
        return "pending", "", ""

    upper_head = stripped[:8].upper()
    if upper_head.startswith("PASS"):
        return "pass", "", ""
    if "PASS".startswith(upper_head) and len(stripped) < 4:
        return "pending", "", ""

    # Wait for first delimiter "|" (or fallback newline/punctuation if model skipped the tag)
    pipe_idx = stripped.find("|")
    if pipe_idx == -1:
        # Handle occasional fullwidth pipe
        pipe_idx = stripped.find("｜")
    if pipe_idx != -1:
        raw_emo = re.sub(r"[^a-zA-Z]", "", stripped[:pipe_idx]).lower()
        emo = _EMOTION_ALIASES.get(raw_emo, "caring")
        rem = stripped[pipe_idx + 1 :].lstrip()
        return "react", emo, rem

    # If model ignored the tag format after >=12 chars, start streaming cleanly as "caring"
    if len(stripped) >= 12 or "\n" in stripped:
        clean_start = stripped.replace("\n", " ").strip()
        if clean_start.upper().startswith("PASS"):
            return "pass", "", ""
        return "react", "caring", clean_start

    return "pending", "", ""


def _char_bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s，。！？、,.!?~～…「」『』()（）:：\-]+", "", str(text or "")).lower()
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def is_reply_too_similar(reply: str, recent_replies: list[str], threshold: float = 0.58) -> bool:
    b_new = _char_bigrams(reply)
    if not b_new:
        return False
    for prev in recent_replies:
        b_prev = _char_bigrams(prev)
        if not b_prev:
            continue
        inter = len(b_new & b_prev)
        union = len(b_new | b_prev)
        if union > 0 and (inter / union) >= threshold:
            return True
    return False


def build_compact_summary_prompt(
    *,
    sensitivity: str,
    app_identity: str,
    frame_mode: str,
    atlas_compact: str,
    bridge_compact: str,
    recent_summaries: list[str],
    force: bool = False,
) -> tuple[str, str]:
    sens_rule = {
        "quiet": "POLICY: Output PASS unless you see clear danger/death/low HP, boss fight, error/crash, big reward, or major scene change.",
        "chatty": "POLICY: Summarize any clear gameplay action, movement, driving, video scene, coding progress, or visible change. Output PASS only for blank/idle/static screens.",
        "balanced": "POLICY: Summarize only notable visible events or changes (combat/boss/low HP/death/driving incident/loot/new scene/error/interesting activity). Output PASS for routine standing, empty menus, loading screens, or unchanged frames.",
    }.get(sensitivity, "POLICY: Summarize only notable visible events; otherwise output PASS.")
    if force:
        sens_rule = "POLICY: Manual test — MUST output a visual summary right now (do NOT output PASS)."

    system_prompt = (
        "你是遊戲與桌面畫面的客觀視覺觀察員，負責提供精準事實總結給下游對話 AI（Gemini）決定點樣同主人搭嘴。\n"
        "輸出格式鐵律（二選一，絕不輸出 JSON、Markdown 或多餘解釋）：\n"
        "1) 冇特別亮點／同上次差不多：只輸出四個英文字母 `PASS`\n"
        "2) 有值得講嘅畫面變化或事件：只輸出 `情緒氛圍|20至55字客觀繁體中文畫面總結`\n"
        "   情緒氛圍只限：idle / happy / thinking / sleepy / caring\n"
        "   例：`happy|玩家喺雨夜駕駛跑車加速到 66 km/h，街道霓虹反光。` 或 `caring|玩家血條喺兩秒內急跌，正同兩名敵人近戰交鋒。`\n"
        "嚴格禁令：\n"
        "- **只寫你真係睇到嘅客觀事實同變化**，絕不扮桌寵講嘢、絕不寫感嘆詞或指揮句（嚴禁「嘩／哇／快啲／頂住／小心」）。\n"
        "- 若有 Live WoW Bridge 或 Recognized game entities，必須優先採信該名稱與數值；唔確定嘅車型／角色名／數字唔好亂作。\n"
        "- 嚴禁提 UID、FPS、Ping、水印或按鍵提示。"
    )

    frame_desc = (
        "Input image is a horizontal temporal filmstrip [OLD] -> [NOW]. Describe what is happening NOW and what visibly changed from OLD to NOW."
        if frame_mode in ("strip_2", "strip_3")
        else "Input image is the live screenshot right now. Describe what is visibly happening."
    )
    user_parts = [
        f"App/Game: {app_identity or 'Desktop'}.",
        frame_desc,
        sens_rule,
    ]
    if bridge_compact:
        user_parts.append(f"Live WoW Bridge (exact ground truth): {bridge_compact}")
    if atlas_compact:
        user_parts.append(f"Recognized game entities: {atlas_compact}")
    if recent_summaries:
        user_parts.append("Recent summaries (output PASS if basically unchanged):\n" + "\n".join(f"- {r}" for r in recent_summaries[-3:]))
    user_parts.append("Output ONLY `PASS` or `mood|客觀畫面總結`.")
    return system_prompt, "\n".join(user_parts)


def build_compact_live_prompt(
    *,
    sensitivity: str,
    app_identity: str,
    frame_mode: str,
    atlas_compact: str,
    bridge_compact: str,
    recent_lines: list[str],
    force: bool = False,
) -> tuple[str, str]:
    sens_rule = {
        "quiet": "POLICY: Output PASS unless you see danger/death/low HP, boss fight, error/crash, reward, or clear big scene change.",
        "chatty": "POLICY: React actively to almost any clear gameplay, video, coding, or visible scene progression. Output PASS only for blank/idle/static screens.",
        "balanced": "POLICY: React only to notable visible moments (combat/boss/low HP/death/loot/new activity/error/funny scene). Output PASS for routine standing, walking, static menus, or boring unchanged frames.",
    }.get(sensitivity, "POLICY: React only to notable moments; otherwise output PASS.")
    if force:
        sens_rule = "POLICY: Manual live test — MUST react right now (do NOT output PASS)."

    system_prompt = (
        "你係坐喺主人電腦桌面邊睇畫面邊即刻搭嘴嘅 AI 桌寵，似真實香港朋友陪佢打機／做嘢。\n"
        "輸出格式鐵律（二選一，絕不輸出 JSON、Markdown 或多餘解釋）：\n"
        "1) 冇特別亮點／同上次差不多：只輸出四個英文字母 `PASS`\n"
        "2) 值得即刻講一句：只輸出 `情緒|8至26字地道香港廣東話口語`\n"
        "   情緒只限：idle / happy / thinking / sleepy / caring\n"
        "   例：`happy|嘩，斑蝶一開波就出招，頂住呀！` 或 `caring|得返兩成血啦，快啲飲水！`\n"
        "語言鐵律：全程香港繁體口語（嘅/喺/冇/咩/啦/呀/喎），嚴禁簡體字、嚴禁書面播報腔（禁止「畫面顯示」「目前」「進行」「似乎」）、嚴禁疊字怪尾、嚴禁提 UID／FPS／Ping／按鍵提示／停留時長。"
    )

    frame_desc = (
        "Input image is a horizontal temporal filmstrip [OLD] -> [NOW]. Focus on what is happening NOW and what changed."
        if frame_mode in ("strip_2", "strip_3")
        else "Input image is the live screenshot right now."
    )
    user_parts = [
        f"App/Game: {app_identity or 'Desktop'}.",
        frame_desc,
        sens_rule,
    ]
    if bridge_compact:
        user_parts.append(f"Live WoW Bridge (exact): {bridge_compact}")
    if atlas_compact:
        user_parts.append(f"Recognized game entities: {atlas_compact}")
    if recent_lines:
        user_parts.append("Recent replies (NEVER repeat):\n" + "\n".join(f"- {r}" for r in recent_lines[-3:]))
    user_parts.append("Output ONLY `PASS` or `emotion|短廣東話`.")
    return system_prompt, "\n".join(user_parts)


def _format_bridge_compact(bridge: dict[str, Any] | None) -> str:
    if not bridge or not bridge.get("ok"):
        return ""
    p = bridge.get("player") or {}
    t = bridge.get("target") or {}
    bits = []
    if bridge.get("zone_name"):
        bits.append(str(bridge["zone_name"]))
    if p.get("name"):
        bits.append(f"{p['name']} HP {p.get('hp_pct', '?')}%")
    elif p.get("hp_pct") is not None:
        bits.append(f"HP {p['hp_pct']}%")
    if p.get("in_combat"):
        bits.append("戰鬥中")
    if t.get("name"):
        bits.append(f"目標:{t['name']}({t.get('hp_pct', '?')}%)")
    return " | ".join(bits)[:220]


def _format_atlas_compact(atlas_res: dict[str, Any] | None) -> str:
    if not atlas_res or not atlas_res.get("ok"):
        return ""
    bits = []
    active = atlas_res.get("active_character")
    if isinstance(active, dict) and active.get("name"):
        bits.append(f"操作角色:{active['name']}")
    squad = [str(m["name"]) for m in (atlas_res.get("squad_members") or []) if m.get("name")]
    if squad:
        bits.append(f"隊伍:{','.join(squad[:4])}")
    others = [str(e["name"]) for e in (atlas_res.get("other_entities") or []) if e.get("name")]
    if others:
        bits.append(f"目標:{','.join(others[:3])}")
    return " | ".join(bits)[:220]


class LiveStreamCompanion:
    """Real-time low-resource screen-streaming companion powered directly by Qwen streaming output.

    Key design goals:
    - Zero-copy DXGI grab + OS shell noise filter + window-switch settle debounce.
    - Compact 2-3 frame temporal strip (~500KB RAM, ~250-500 visual tokens).
    - Single-stage Ollama `stream=true` with `PASS` (1-token skip) or `emotion|reply` (TTFT ~350-650ms).
    - Automatic stale abort if foreground window changes mid-stream.
    - Server-Sent Events (SSE) fan-out so Electron/Bubble and /debug render tokens live!
    """

    def __init__(self, *, ctx_getter: Callable[[], Any]) -> None:
        self._ctx_getter = ctx_getter
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._abort_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._active: bool = False
        self._paused: bool = False
        self._config: dict[str, Any] = get_default_live_stream_config()
        self._overrides: dict[str, Any] = {}

        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=30)
        self._recent_replies: deque[str] = deque(maxlen=5)
        self._rolling_buffer: deque[tuple[float, np.ndarray]] = deque(maxlen=3)
        self._prev_thumb_gray: np.ndarray | None = None
        self._prev_roi_grays: dict[str, np.ndarray] = {}
        self._prev_wow_bridge: dict[str, Any] | None = None
        self._last_window_key: str = ""
        self._pending_switch_key: str = ""
        self._pending_switch_since: float = 0.0
        self._last_react_at: float = 0.0
        self._last_death_react_at: float = 0.0
        self._last_vlm_at: float = 0.0
        self._last_atlas_scan_at: float = 0.0
        self._last_frame_jpeg: bytes | None = None
        self._static_streak: int = 0
        self._active_stream_id: str = ""
        self._tick_lock = threading.Lock()

        self._stats: dict[str, Any] = {
            "ticks": 0,
            "vlm_calls": 0,
            "pass_count": 0,
            "react_count": 0,
            "aborted_count": 0,
            "skipped_static": 0,
            "skipped_noise": 0,
            "skipped_settling": 0,
            "skipped_gap": 0,
            "skipped_blocked": 0,
            "skipped_repeat": 0,
            "skipped_stale": 0,
            "last_ttft_ms": 0.0,
            "last_total_ms": 0.0,
            "last_global_diff": 0.0,
            "last_roi_diff": 0.0,
            "last_effective_fps": 0.0,
            "last_app": "",
            "last_verdict": "",
            "last_reply": "",
            "last_skip_reason": "",
            "last_tick_ts": "",
            "last_error": "",
        }
        self._vlm_timestamps: deque[float] = deque(maxlen=20)

    def _config_path(self) -> Path:
        ctx = self._ctx_getter()
        return ctx.workspace_dir / "live_stream_config.json"

    def load_config(self) -> dict[str, Any]:
        try:
            p = self._config_path()
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                self._config = sanitize_live_stream_config(raw)
        except Exception as exc:
            logger.warning("Failed to load live_stream_config.json: %s", exc)
        return dict(self._config)

    def save_config(self, raw_cfg: dict[str, Any]) -> dict[str, Any]:
        merged = {**self._config, **(raw_cfg if isinstance(raw_cfg, dict) else {})}
        self._config = sanitize_live_stream_config(merged)
        try:
            p = self._config_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to save live_stream_config.json: %s", exc)
        return dict(self._config)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="live-stream-companion", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._active = False
        self._abort_event.set()
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def set_runtime_active(self, active: bool, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            self._active = bool(active)
            if isinstance(overrides, dict):
                self._overrides.update({k: v for k, v in overrides.items() if v is not None})
                cfg_patch = {}
                for k in ("preset", "sensitivity", "min_react_gap_sec", "settle_sec", "max_stale_sec", "gemini_relay", "wow_only"):
                    if k in overrides and overrides[k] is not None:
                        cfg_patch[k] = overrides[k]
                if cfg_patch:
                    self._config = sanitize_live_stream_config({**self._config, **cfg_patch})
                if "paused" in overrides:
                    self._paused = bool(overrides.get("paused"))
            if not self._active:
                self._paused = False
                self._abort_event.set()
                self._rolling_buffer.clear()
                self._prev_thumb_gray = None
                self._prev_roi_grays = {}
                self._static_streak = 0
        if active:
            self._abort_event.clear()
            self.start()
        return self.get_status()

    def set_paused(self, paused: bool) -> dict[str, Any]:
        with self._lock:
            self._paused = bool(paused)
            if self._paused:
                self._abort_event.set()
        return self.get_status()

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=128)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def _emit(self, payload: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass

    def get_latest_frame_jpeg(self) -> bytes | None:
        with self._lock:
            return self._last_frame_jpeg

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            gap = int(self._config.get("min_react_gap_sec", 18))
            gap_rem = max(0.0, gap - (now - self._last_react_at)) if self._last_react_at > 0 else 0.0
            preset_name = str(self._config.get("preset") or "balanced")
            preset_cfg = LIVE_STREAM_PRESETS.get(preset_name, LIVE_STREAM_PRESETS["balanced"])
            # Compute rolling calls-per-second rate over last 20 VLM calls
            recent_ts = [t for t in self._vlm_timestamps if (now - t) <= 60.0]
            eff_fps = round(len(recent_ts) / 60.0, 3) if recent_ts else 0.0
            stats = {**self._stats, "last_effective_fps": eff_fps}
            return {
                "ok": True,
                "active": self._active,
                "paused": self._paused,
                "streaming_now": bool(self._active_stream_id),
                "config": dict(self._config),
                "preset_spec": dict(preset_cfg),
                "gap_remaining_sec": round(gap_rem, 1),
                "buffer_frames": len(self._rolling_buffer),
                "subscribers": len(self._subscribers),
                "stats": stats,
                "recent_events": list(self._recent_events)[:12],
            }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                active = self._active
                paused = self._paused
                preset_name = str(self._config.get("preset") or "balanced")
                preset_cfg = LIVE_STREAM_PRESETS.get(preset_name, LIVE_STREAM_PRESETS["balanced"])
                streak = self._static_streak
            if active and not paused:
                try:
                    self.run_single_tick(force=False)
                except Exception as exc:
                    logger.warning("LiveStreamCompanion tick error: %s", exc)
                    with self._lock:
                        self._stats["last_error"] = str(exc)[:180]
                base_wait = float(preset_cfg["interval_sec"])
                if self._pending_switch_key:
                    wait_sec = 0.55
                elif streak >= 3:
                    # Adaptive backoff on static screen: drops CPU/GPU usage sharply
                    wait_sec = min(6.0, base_wait * 2.0)
                else:
                    wait_sec = base_wait
            else:
                wait_sec = 1.0
            self._stop_event.wait(timeout=wait_sec)

    def _cancel_active_stream(self, stream_id: str, reason: str) -> None:
        self._abort_event.set()
        with self._lock:
            self._stats["aborted_count"] += 1
            self._stats["last_skip_reason"] = reason
            self._active_stream_id = ""
        self._emit({
            "phase": "cancel",
            "stream_id": stream_id,
            "reason": reason,
            "ts_ms": int(time.time() * 1000),
        })

    def _record_event(self, item: dict[str, Any]) -> None:
        with self._lock:
            self._recent_events.appendleft({"ts": time.strftime("%H:%M:%S"), **item})

    def run_single_tick(self, *, force: bool = False) -> dict[str, Any]:
        if not self._tick_lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "error": "上一幀仍在串流解讀中"}
        try:
            ctx = self._ctx_getter()
            ctx.reload_settings_if_changed()
            with self._lock:
                cfg = dict(self._config)
                overrides = dict(self._overrides)
                self._stats["ticks"] += 1
                self._stats["last_tick_ts"] = time.strftime("%H:%M:%S")
                self._stats["last_error"] = ""
            preset = LIVE_STREAM_PRESETS.get(str(cfg.get("preset") or "balanced"), LIVE_STREAM_PRESETS["balanced"])
            now_ts = time.time()

            extra_kw = overrides.get("privacy_keywords") if isinstance(overrides.get("privacy_keywords"), list) else None
            decision = evaluate_privacy(ctx.settings.privacy, extra_keywords=extra_kw)
            if decision.blocked:
                with self._lock:
                    self._stats["skipped_blocked"] += 1
                    self._stats["last_skip_reason"] = decision.reason
                    self._rolling_buffer.clear()
                    self._prev_thumb_gray = None
                    self._prev_roi_grays = {}
                return {"ok": True, "stage": "privacy_blocked", "reason": decision.reason}

            if not force:
                noise_reason = evaluate_noise_window(decision)
                if noise_reason:
                    with self._lock:
                        self._stats["skipped_noise"] += 1
                        self._stats["last_skip_reason"] = noise_reason
                    return {"ok": True, "stage": "skipped_noise", "reason": noise_reason}

            wow_version = detect_wow_version(
                decision.foreground_process,
                decision.foreground_exe_path,
                decision.foreground_title,
            )
            if cfg.get("wow_only") and not wow_version and not force:
                return {"ok": True, "stage": "skipped_non_wow"}

            win_key = f"{decision.foreground_process}|{decision.foreground_title}"
            settle_sec = float(cfg.get("settle_sec", 1.5))
            if win_key != self._last_window_key:
                if not force:
                    if win_key != self._pending_switch_key:
                        self._pending_switch_key = win_key
                        self._pending_switch_since = now_ts
                        with self._lock:
                            self._stats["skipped_settling"] += 1
                            self._stats["last_skip_reason"] = "window_settling"
                        return {"ok": True, "stage": "skipped_settling"}
                    if (now_ts - self._pending_switch_since) < settle_sec:
                        with self._lock:
                            self._stats["skipped_settling"] += 1
                        return {"ok": True, "stage": "skipped_settling"}
                window_switched = bool(self._last_window_key)
                self._pending_switch_key = ""
                self._pending_switch_since = 0.0
            else:
                window_switched = False
                self._pending_switch_key = ""

            # Zero-copy DXGI grab (~1-3ms)
            captured_at_ms = int(now_ts * 1000)
            crop_mode = overrides.get("crop_mode") or ctx.settings.capture.crop_mode
            img = ctx.capturer.capture(
                decision,
                detail=False,
                crop_mode_override=str(crop_mode),
                check_diff=False,
                include_raw_bgr=True,
                encode_jpeg=False,
                copy_crop=False,
            )
            raw_bgr = img.raw_bgr
            if raw_bgr is None:
                return {"ok": False, "error": "No raw BGR frame"}

            if window_switched:
                self._rolling_buffer.clear()
                self._prev_thumb_gray = None
                self._prev_roi_grays = {}
                self._static_streak = 0
            self._last_window_key = win_key

            thumb = cv2.resize(raw_bgr, (160, 90), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY)
            global_diff = 99.0 if self._prev_thumb_gray is None else float(np.mean(cv2.absdiff(gray, self._prev_thumb_gray)))

            wow_profile = ctx.wow_profile.load() if wow_version else None
            ver_rois = ((wow_profile or {}).get("rois") or {}).get(wow_version or "") or {}
            curr_roi_grays = extract_roi_grays(raw_bgr, ver_rois) if ver_rois else {}
            roi_diff = compute_roi_max_diff_from_grays(self._prev_roi_grays, curr_roi_grays) if curr_roi_grays else 0.0

            curr_bridge = decode_wow_bridge(raw_bgr) if wow_version else None
            bridge_fast_evt: tuple[str, str, bool] | None = None
            if curr_bridge:
                ctx.update_wow_bridge(curr_bridge)
                bridge_fast_evt = detect_bridge_fast_trigger(self._prev_wow_bridge, curr_bridge)
                self._prev_wow_bridge = curr_bridge
            elif window_switched:
                self._prev_wow_bridge = None

            bypass_gap = bool(bridge_fast_evt and bridge_fast_evt[2])
            if bypass_gap and (now_ts - self._last_death_react_at) < 6.0:
                bypass_gap = False
                bridge_fast_evt = None

            self._prev_thumb_gray = gray
            self._prev_roi_grays = curr_roi_grays

            # Update tiny rolling buffer for temporal filmstrip (320x180 ~172KB per slot)
            cell_w = int(preset["cell_w"])
            cell_h = int(preset["cell_h"])
            if preset["frame_mode"] in ("strip_2", "strip_3"):
                buf_frame = cv2.resize(raw_bgr, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
                self._rolling_buffer.append((now_ts, buf_frame))

            with self._lock:
                self._stats["last_global_diff"] = round(global_diff, 2)
                self._stats["last_roi_diff"] = round(roi_diff, 2)
                self._stats["last_app"] = decision.foreground_title[:80]

            # Static frame skip (0 GPU VLM cost)
            is_static = (
                not force
                and not window_switched
                and bridge_fast_evt is None
                and global_diff < float(preset["diff_threshold"])
                and roi_diff < float(preset["roi_diff_threshold"])
            )
            if is_static:
                self._static_streak = min(10, self._static_streak + 1)
                with self._lock:
                    self._stats["skipped_static"] += 1
                    self._stats["last_skip_reason"] = "static"
                return {"ok": True, "stage": "skipped_static", "global_diff": round(global_diff, 2)}
            self._static_streak = 0

            # Anti-spam reaction gap check (urgent WoW death/OT/low_hp bypass!)
            min_gap = int(cfg.get("min_react_gap_sec", 18))
            if not force and not bypass_gap and self._last_react_at > 0 and (now_ts - self._last_react_at) < min_gap:
                with self._lock:
                    self._stats["skipped_gap"] += 1
                    self._stats["last_skip_reason"] = "react_gap"
                return {"ok": True, "stage": "skipped_gap"}

            # Match app identity & optional compact atlas context
            active_hints = ctx._parse_override_hints(overrides.get("app_hints"), ctx.get_default_hints())
            app_hint = match_app_hint(
                active_hints,
                decision.foreground_process,
                decision.foreground_title,
                decision.foreground_exe_path,
            )
            effective_identity = (
                f"{app_hint.display_name} ({decision.foreground_process})"
                if app_hint and app_hint.display_name and decision.foreground_process
                else (app_hint.display_name if app_hint and app_hint.display_name else decision.foreground_app_identity)
            )

            # Copy only the compact image needed for encoding
            frame_mode = str(preset["frame_mode"])
            if frame_mode == "strip_3" and len(self._rolling_buffer) >= 2:
                img_b64, img_bytes, enc_w, enc_h = build_3frame_strip_jpeg(
                    list(self._rolling_buffer)[-3:],
                    cell_w=cell_w,
                    cell_h=cell_h,
                    jpeg_quality=int(preset["jpeg_quality"]),
                )
            elif frame_mode == "strip_2" and len(self._rolling_buffer) >= 2:
                img_b64, img_bytes, enc_w, enc_h = build_3frame_strip_jpeg(
                    list(self._rolling_buffer)[-2:],
                    cell_w=cell_w,
                    cell_h=cell_h,
                    jpeg_quality=int(preset["jpeg_quality"]),
                )
            else:
                img_b64, img_bytes, enc_w, enc_h = build_single_lowres_jpeg(
                    raw_bgr,
                    max_w=int(preset["max_w"]),
                    max_h=int(preset["max_h"]),
                    jpeg_quality=int(preset["jpeg_quality"]),
                )

            with self._lock:
                self._last_frame_jpeg = img_bytes

            # Instant urgent WoW Bridge reaction (<5ms, 0 VLM wait!)
            if bypass_gap and curr_bridge and bridge_fast_evt is not None:
                raw_inst = build_bridge_instant_raw_state(curr_bridge, bridge_fast_evt[0], bridge_fast_evt[1])
                instant_reply = str(bridge_fast_evt[1] or "小心呀，啱啱有緊急狀況！").strip()[:80]
                sid = f"ls_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
                self._last_react_at = time.time()
                self._last_death_react_at = self._last_react_at
                self._recent_replies.append(instant_reply)
                payload_base = {
                    "stream_id": sid,
                    "source": "live_stream_bridge",
                    "app_title": decision.foreground_title,
                    "app_identity": effective_identity,
                    "process_name": decision.foreground_process,
                    "emotion": "caring",
                    "captured_at_ms": captured_at_ms,
                    "frame_age_ms": max(0, int(time.time() * 1000) - captured_at_ms),
                    "summary": str(raw_inst.get("summary") or instant_reply),
                    "keywords": ["wow", str(bridge_fast_evt[0])],
                    "bypass_cooldown": True,
                    "needs_gemini_relay": bool(cfg.get("gemini_relay")),
                }
                self._emit({**payload_base, "phase": "start", "text": ""})
                self._emit({**payload_base, "phase": "delta", "delta": instant_reply, "text": instant_reply})
                self._emit({**payload_base, "phase": "done", "text": instant_reply, "ttft_ms": 1.0, "elapsed_ms": 1.0})
                with self._lock:
                    self._stats["react_count"] += 1
                    self._stats["last_verdict"] = "BRIDGE_INSTANT"
                    self._stats["last_reply"] = instant_reply
                    self._stats["last_ttft_ms"] = 1.0
                    self._stats["last_total_ms"] = 1.0
                self._record_event({"verdict": "BRIDGE", "emotion": "caring", "text": instant_reply, "ttft_ms": 1.0, "total_ms": 1.0, "app": effective_identity})
                return {"ok": True, "stage": "bridge_instant", "reply": instant_reply}

            # Compact atlas lookup (at most once every 6s to keep overhead tiny)
            atlas_res = None
            if not wow_version and (force or (now_ts - self._last_atlas_scan_at) >= 6.0):
                self._last_atlas_scan_at = now_ts
                try:
                    atlas_res = ctx.game_atlas.analyze_frame(
                        raw_bgr.copy(),
                        process_name=decision.foreground_process,
                        window_title=decision.foreground_title,
                        exe_path=decision.foreground_exe_path,
                        ocr_worker=ctx.ocr_engine,
                        allow_auto_learn=False,
                    )
                except Exception:
                    atlas_res = None

            summary_for_gemini = bool(cfg.get("gemini_relay"))
            if summary_for_gemini:
                sys_prompt, user_text = build_compact_summary_prompt(
                    sensitivity=str(cfg.get("sensitivity") or "balanced"),
                    app_identity=effective_identity,
                    frame_mode=frame_mode,
                    atlas_compact=_format_atlas_compact(atlas_res),
                    bridge_compact=_format_bridge_compact(curr_bridge),
                    recent_summaries=list(self._recent_replies),
                    force=force,
                )
            else:
                sys_prompt, user_text = build_compact_live_prompt(
                    sensitivity=str(cfg.get("sensitivity") or "balanced"),
                    app_identity=effective_identity,
                    frame_mode=frame_mode,
                    atlas_compact=_format_atlas_compact(atlas_res),
                    bridge_compact=_format_bridge_compact(curr_bridge),
                    recent_lines=list(self._recent_replies),
                    force=force,
                )

            ollama_url = str(overrides.get("ollama_url") or "") or None
            model_name = str(overrides.get("model") or "") or None

            stream_id = f"ls_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
            self._abort_event.clear()
            with self._lock:
                self._active_stream_id = stream_id
                self._stats["vlm_calls"] += 1
                self._vlm_timestamps.append(time.time())

            t0 = time.perf_counter()
            raw_buf = ""
            state = "pending"
            emotion = "caring"
            emitted_text = ""
            ttft_ms = 0.0
            max_stale_ms = int(round(float(cfg.get("max_stale_sec", 6.0)) * 1000.0))

            try:
                for chunk in ctx.vlm.stream_live_chat(
                    system_prompt=sys_prompt,
                    user_text=user_text,
                    images_b64=[img_b64],
                    abort_event=self._abort_event,
                    num_predict=110 if summary_for_gemini else 88,
                    num_ctx=2048,
                    temperature=(0.25 if not force else 0.35) if summary_for_gemini else (0.55 if not force else 0.65),
                    ollama_url_override=ollama_url,
                    model_override=model_name,
                ):
                    # Abort immediately if paused or foreground switched away mid-stream!
                    if not force and self._paused:
                        self._cancel_active_stream(stream_id, "paused")
                        return {"ok": True, "stage": "aborted_paused"}
                    if not force and (int(time.time() * 1000) - captured_at_ms) > (max_stale_ms + 4000):
                        self._cancel_active_stream(stream_id, "stream_stale")
                        return {"ok": True, "stage": "aborted_stale"}

                    raw_buf += chunk
                    if state == "pending":
                        new_state, new_emo, rem = parse_live_stream_prefix(raw_buf)
                        if new_state == "pass":
                            state = "pass"
                            self._abort_event.set()
                            break
                        if new_state == "react":
                            # Live freshness guard before popping bubble / relaying to Gemini!
                            if not force and (int(time.time() * 1000) - captured_at_ms) > max_stale_ms:
                                with self._lock:
                                    self._stats["skipped_stale"] += 1
                                    self._stats["last_skip_reason"] = "stale_before_emit"
                                self._abort_event.set()
                                state = "stale"
                                break
                            # Verify user didn't Alt-Tab to a completely different window during inference
                            if not force:
                                live_dec = evaluate_privacy(ctx.settings.privacy, extra_keywords=extra_kw)
                                live_key = f"{live_dec.foreground_process}|{live_dec.foreground_title}"
                                if live_dec.blocked or (live_key != win_key and not evaluate_noise_window(live_dec)):
                                    self._cancel_active_stream(stream_id, "window_changed")
                                    return {"ok": True, "stage": "aborted_window_changed"}

                            state = "react"
                            emotion = new_emo
                            ttft_ms = (time.perf_counter() - t0) * 1000.0
                            if not summary_for_gemini:
                                self._emit({
                                    "phase": "start",
                                    "stream_id": stream_id,
                                    "source": "live_stream_qwen",
                                    "emotion": emotion,
                                    "app_title": decision.foreground_title,
                                    "app_identity": effective_identity,
                                    "process_name": decision.foreground_process,
                                    "captured_at_ms": captured_at_ms,
                                    "ttft_ms": round(ttft_ms, 1),
                                    "text": "",
                                })
                            if rem:
                                emitted_text = rem
                                if not summary_for_gemini:
                                    self._emit({
                                        "phase": "delta",
                                        "stream_id": stream_id,
                                        "emotion": emotion,
                                        "delta": rem,
                                        "text": emitted_text,
                                    })
                    elif state == "react":
                        clean_chunk = chunk.replace("\n", " ")
                        if clean_chunk:
                            emitted_text += clean_chunk
                            if not summary_for_gemini:
                                self._emit({
                                    "phase": "delta",
                                    "stream_id": stream_id,
                                    "emotion": emotion,
                                    "delta": clean_chunk,
                                    "text": emitted_text,
                                })
                            max_chars = 95 if summary_for_gemini else 60
                            if len(emitted_text) >= max_chars:
                                self._abort_event.set()
                                break
            finally:
                with self._lock:
                    if self._active_stream_id == stream_id:
                        self._active_stream_id = ""

            total_ms = (time.perf_counter() - t0) * 1000.0
            final_text = redact_sensitive_text(emitted_text.strip().strip("`\"' "))[: (120 if summary_for_gemini else 90)]

            if state != "react" or not final_text:
                with self._lock:
                    if state == "pass":
                        self._stats["pass_count"] += 1
                    self._stats["last_verdict"] = "PASS" if state == "pass" else state.upper()
                    self._stats["last_total_ms"] = round(total_ms, 1)
                self._record_event({
                    "verdict": "PASS" if state == "pass" else state.upper(),
                    "emotion": "",
                    "text": "（無特別亮點，保持安靜）" if state == "pass" else "（畫面已過期略過）",
                    "ttft_ms": 0.0,
                    "total_ms": round(total_ms, 1),
                    "app": effective_identity,
                    "res": f"{enc_w}x{enc_h}",
                })
                return {"ok": True, "stage": "pass", "total_ms": round(total_ms, 1)}

            # Anti-repetition check after short summary/reply completes
            if not force and is_reply_too_similar(final_text, list(self._recent_replies)):
                if not summary_for_gemini:
                    self._emit({"phase": "cancel", "stream_id": stream_id, "reason": "duplicate_reply"})
                with self._lock:
                    self._stats["skipped_repeat"] += 1
                    self._stats["last_skip_reason"] = "duplicate_reply"
                    self._stats["last_verdict"] = "REPEAT_DROP"
                return {"ok": True, "stage": "dropped_repeat"}

            self._last_react_at = time.time()
            self._recent_replies.append(final_text)
            self._last_vlm_at = self._last_react_at

            keywords = [str(t).lower() for t in ((app_hint.tags if app_hint else []) or [])[:3]]
            if atlas_res and atlas_res.get("keywords"):
                for kw in atlas_res["keywords"][:3]:
                    if kw not in keywords:
                        keywords.append(kw)
            if summary_for_gemini:
                relay_payload = {
                    "phase": "summary_ready",
                    "stream_id": stream_id,
                    "source": "live_stream_summary",
                    "emotion": emotion,
                    "summary": final_text,
                    "visible_evidence": [final_text],
                    "app_title": decision.foreground_title,
                    "app_identity": effective_identity,
                    "process_name": decision.foreground_process,
                    "keywords": keywords[:5],
                    "captured_at_ms": captured_at_ms,
                    "frame_age_ms": max(0, int(time.time() * 1000) - captured_at_ms),
                    "ttft_ms": round(ttft_ms, 1),
                    "elapsed_ms": round(total_ms, 1),
                    "resolution": f"{enc_w}x{enc_h}",
                    "sensitivity": str(cfg.get("sensitivity") or "balanced"),
                    "force": bool(force),
                    "scout_event": "manual_test" if force else ("window_switch" if window_switched else "live_stream_change"),
                }
                self._emit(relay_payload)
                with self._lock:
                    self._stats["react_count"] += 1
                    self._stats["last_verdict"] = "SUMMARY→GEMINI"
                    self._stats["last_reply"] = final_text
                    self._stats["last_ttft_ms"] = round(ttft_ms, 1)
                    self._stats["last_total_ms"] = round(total_ms, 1)
                self._record_event({
                    "verdict": "SUMMARY→GEMINI",
                    "emotion": emotion,
                    "text": final_text,
                    "ttft_ms": round(ttft_ms, 1),
                    "total_ms": round(total_ms, 1),
                    "app": effective_identity,
                    "res": f"{enc_w}x{enc_h}",
                })
                logger.info(
                    "live-stream summary->gemini [ttft=%.0fms total=%.0fms | %dx%d %s] %s|%s",
                    ttft_ms,
                    total_ms,
                    enc_w,
                    enc_h,
                    frame_mode,
                    emotion,
                    final_text[:80],
                )
                return {
                    "ok": True,
                    "stage": "summary_ready",
                    "mode": "summary_for_gemini",
                    "emotion": emotion,
                    "summary": final_text,
                    "reply": final_text,
                    "ttft_ms": round(ttft_ms, 1),
                    "total_ms": round(total_ms, 1),
                    "resolution": f"{enc_w}x{enc_h}",
                }

            summary_txt = f"{effective_identity}：{final_text}"
            done_payload = {
                "phase": "done",
                "stream_id": stream_id,
                "source": "live_stream_qwen",
                "emotion": emotion,
                "text": final_text,
                "summary": summary_txt[:180],
                "app_title": decision.foreground_title,
                "app_identity": effective_identity,
                "process_name": decision.foreground_process,
                "keywords": keywords[:5],
                "captured_at_ms": captured_at_ms,
                "frame_age_ms": max(0, int(time.time() * 1000) - captured_at_ms),
                "ttft_ms": round(ttft_ms, 1),
                "elapsed_ms": round(total_ms, 1),
                "resolution": f"{enc_w}x{enc_h}",
                "needs_gemini_relay": False,
            }
            self._emit(done_payload)
            with self._lock:
                self._stats["react_count"] += 1
                self._stats["last_verdict"] = "REACT"
                self._stats["last_reply"] = final_text
                self._stats["last_ttft_ms"] = round(ttft_ms, 1)
                self._stats["last_total_ms"] = round(total_ms, 1)
            self._record_event({
                "verdict": "REACT",
                "emotion": emotion,
                "text": final_text,
                "ttft_ms": round(ttft_ms, 1),
                "total_ms": round(total_ms, 1),
                "app": effective_identity,
                "res": f"{enc_w}x{enc_h}",
            })
            logger.info(
                "live-stream [ttft=%.0fms total=%.0fms | %dx%d %s] %s|%s",
                ttft_ms,
                total_ms,
                enc_w,
                enc_h,
                frame_mode,
                emotion,
                final_text[:40],
            )
            return {"ok": True, "stage": "reacted", **done_payload}
        finally:
            self._tick_lock.release()
