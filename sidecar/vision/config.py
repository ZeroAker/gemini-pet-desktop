from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8766


@dataclass
class CaptureConfig:
    backend: str = "auto"
    monitor_index: int = 0
    crop_mode: str = "active_window"  # active_window | full_monitor
    proactive_max_width: int = 1280
    proactive_max_height: int = 720
    detail_max_width: int = 1600
    detail_max_height: int = 900
    jpeg_quality: int = 82
    frame_diff_threshold: float = 1.8


@dataclass
class PrivacyConfig:
    block_if_any_visible: bool = True
    mask_private_windows: bool = True
    block_keywords: list[str] = field(default_factory=list)
    block_processes: list[str] = field(default_factory=list)
    mask_keywords: list[str] = field(default_factory=list)


@dataclass
class VlmConfig:
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:9b"
    think: bool = False
    keep_alive: str = "30m"
    timeout_sec: float = 12.0
    num_predict: int = 160


@dataclass
class AppHintRule:
    match_process: list[str] = field(default_factory=list)
    match_path: list[str] = field(default_factory=list)
    match_title: list[str] = field(default_factory=list)
    display_name: str = ""
    tags: list[str] = field(default_factory=list)
    focus_prompt: str = ""


@dataclass
class VisionSettings:
    server: ServerConfig = field(default_factory=ServerConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    vlm: VlmConfig = field(default_factory=VlmConfig)
    app_hints: list[AppHintRule] = field(default_factory=list)


def match_app_hint(
    hints: list[AppHintRule],
    process_name: str,
    window_title: str,
    exe_path: str = "",
) -> AppHintRule | None:
    proc_low = (process_name or "").strip().lower()
    title_low = (window_title or "").strip().lower()
    path_low = (exe_path or "").strip().lower().replace("/", "\\")
    for rule in hints:
        if not (rule.match_process or rule.match_path or rule.match_title):
            continue
        proc_ok = not rule.match_process or any(
            p.strip().lower() == proc_low for p in rule.match_process if p.strip()
        )
        path_ok = not rule.match_path or any(
            p.strip().lower().replace("/", "\\") in path_low for p in rule.match_path if p.strip()
        )
        title_ok = not rule.match_title or any(
            t.strip().lower() in title_low for t in rule.match_title if t.strip()
        )
        if proc_ok and path_ok and title_ok:
            return rule
    return None


def normalize_focus_prompt(raw: Any) -> str:
    if isinstance(raw, list):
        parts = [str(line).strip() for line in raw if isinstance(line, str) and line.strip()]
        return " ".join(parts)[:1500]
    return str(raw or "").strip()[:1500]


def parse_app_hints_list(hints_raw: Any) -> list[AppHintRule]:
    if not isinstance(hints_raw, list):
        return []
    result: list[AppHintRule] = []
    for item in hints_raw[:50]:
        if not isinstance(item, dict):
            continue
        match_process = [str(p).strip().lower() for p in (item.get("match_process") or []) if str(p).strip()]
        match_path = [str(p).strip().lower() for p in (item.get("match_path") or []) if str(p).strip()]
        match_title = [str(t).strip().lower() for t in (item.get("match_title") or []) if str(t).strip()]
        if not match_process and not match_path and not match_title:
            continue
        result.append(
            AppHintRule(
                match_process=match_process[:10],
                match_path=match_path[:10],
                match_title=match_title[:10],
                display_name=str(item.get("display_name") or "").strip()[:80],
                tags=[str(t).strip().lower() for t in (item.get("tags") or []) if str(t).strip()][:6],
                focus_prompt=normalize_focus_prompt(item.get("focus_prompt")),
            )
        )
    return result


def app_hints_to_dicts(hints: list[AppHintRule]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for h in hints:
        entry: dict[str, Any] = {
            "match_process": list(h.match_process),
            "display_name": h.display_name,
            "tags": list(h.tags),
            "focus_prompt": h.focus_prompt,
        }
        if h.match_path:
            entry["match_path"] = list(h.match_path)
        if h.match_title:
            entry["match_title"] = list(h.match_title)
        out.append(entry)
    return out


def ensure_and_load_app_hints_json(path: Path, defaults: list[AppHintRule]) -> list[AppHintRule]:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(app_hints_to_dicts(defaults), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return list(defaults)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("app_hints"), list):
        return parse_app_hints_list(raw["app_hints"])
    if isinstance(raw, list):
        return parse_app_hints_list(raw)
    raise ValueError("app_hints JSON must be an array or an object containing an app_hints array")


def resolve_default_settings_template(sidecar_root: Path) -> Path:
    default_tpl = sidecar_root / "config" / "vision_settings.default.yaml"
    if default_tpl.exists():
        return default_tpl
    return sidecar_root / "config" / "vision_settings.yaml"


def _parse_vision_settings_file(path: Path) -> VisionSettings:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    app_hints = parse_app_hints_list(raw.get("app_hints") or [])
    return VisionSettings(
        server=ServerConfig(**(raw.get("server") or {})),
        capture=CaptureConfig(**(raw.get("capture") or {})),
        privacy=PrivacyConfig(**(raw.get("privacy") or {})),
        vlm=VlmConfig(**(raw.get("vlm") or {})),
        app_hints=app_hints,
    )


def ensure_and_load_vision_settings(sidecar_root: Path, settings_path: Path) -> VisionSettings:
    """Ensure local customization YAML exists outside repo (bootstrapped from default template) and load it."""
    if not settings_path.exists():
        tpl = resolve_default_settings_template(sidecar_root)
        if tpl.exists():
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            settings_path.write_text(tpl.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            return VisionSettings()
    return _parse_vision_settings_file(settings_path)


def load_vision_settings(sidecar_root: Path, settings_path: Path | None = None) -> VisionSettings:
    if settings_path is not None and settings_path.exists():
        return _parse_vision_settings_file(settings_path)
    workspace_default = Path.home() / "Documents" / "GeminiPetWorkspace" / "vision_settings.yaml"
    if settings_path is None and workspace_default.exists():
        return _parse_vision_settings_file(workspace_default)
    tpl = resolve_default_settings_template(sidecar_root)
    if tpl.exists():
        return _parse_vision_settings_file(tpl)
    return VisionSettings()
