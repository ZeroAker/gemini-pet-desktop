from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ScenePolicy:
    scene_type: str
    dwell_sec: float
    cooldown_sec: int
    fingerprint_ttl_sec: int
    enable_ocr: bool
    allow_error_bypass: bool
    require_change_after_dwell: bool
    quiet_by_default: bool
    vlm_max_width: int
    vlm_max_height: int
    vlm_num_predict: int
    summary_max_chars: int


_TERMINAL_PROCS = frozenset({
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "conhost.exe",
    "alacritty.exe",
    "wezterm-gui.exe",
})

_IDE_PROCS = frozenset({
    "antigravity.exe",
    "code.exe",
    "cursor.exe",
    "windsurf.exe",
    "devenv.exe",
    "pycharm64.exe",
    "webstorm64.exe",
    "idea64.exe",
    "rider64.exe",
})

_CHAT_SOCIAL_PROCS = frozenset({
    "discord.exe",
    "slack.exe",
    "teams.exe",
    "ms-teams.exe",
    "whatsapp.exe",
    "telegram.exe",
    "line.exe",
    "outlook.exe",
    "olk.exe",
    "thunderbird.exe",
})

_BROWSER_PROCS = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "arc.exe",
    "opera.exe",
    "vivaldi.exe",
})

_PDF_READER_PROCS = frozenset({
    "acrobat.exe",
    "acrord32.exe",
    "foxitpdfreader.exe",
    "sumatrapdf.exe",
})

_VIDEO_TITLE_MARKERS = (
    "youtube",
    "bilibili",
    "嗶哩嗶哩",
    "哔哩哔哩",
    "twitch",
    "netflix",
    "vimeo",
    "disney+",
)

_SHOPPING_TITLE_MARKERS = (
    "amazon",
    "taobao",
    "淘寶",
    "淘宝",
    "jd.com",
    "京東",
    "京东",
    "price.com",
    "hkepc",
    "hktvmall",
    "carousell",
    "ebay",
    "newegg",
    "pcpartpicker",
    "評測",
    "開箱",
    "格價",
)

_DOCS_TITLE_MARKERS = (
    "github",
    "gitlab",
    "stackoverflow",
    "stack overflow",
    "mdn",
    "wikipedia",
    "維基百科",
    "arxiv",
    "reddit",
    "medium",
    "notion",
    "confluence",
    "docs",
    "documentation",
    "新聞",
    "news",
    ".pdf",
)

_BROWSER_SUFFIX_RE = re.compile(
    r"\s*[-–—|]\s*(?:google chrome|microsoft edge|mozilla firefox|brave|arc|opera|vivaldi|youtube|bilibili|twitch)\s*$",
    flags=re.IGNORECASE,
)
_UNREAD_PREFIX_RE = re.compile(r"^\s*(?:\(\d+\+?\)|\[\d+\+?\])\s*")


SCENE_POLICIES: dict[str, ScenePolicy] = {
    "wow": ScenePolicy(
        scene_type="wow",
        dwell_sec=1.8,
        cooldown_sec=120,
        fingerprint_ttl_sec=180,
        enable_ocr=False,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1280,
        vlm_max_height=720,
        vlm_num_predict=420,
        summary_max_chars=215,
    ),
    "game_atlas": ScenePolicy(
        scene_type="game_atlas",
        dwell_sec=1.8,
        cooldown_sec=120,
        fingerprint_ttl_sec=180,
        enable_ocr=False,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1280,
        vlm_max_height=720,
        vlm_num_predict=320,
        summary_max_chars=180,
    ),
    "terminal": ScenePolicy(
        scene_type="terminal",
        dwell_sec=2.0,
        cooldown_sec=45,
        fingerprint_ttl_sec=600,
        enable_ocr=True,
        allow_error_bypass=True,
        require_change_after_dwell=False,
        quiet_by_default=True,
        vlm_max_width=1600,
        vlm_max_height=900,
        vlm_num_predict=360,
        summary_max_chars=240,
    ),
    "coding_ide": ScenePolicy(
        scene_type="coding_ide",
        dwell_sec=12.0,
        cooldown_sec=180,
        fingerprint_ttl_sec=600,
        enable_ocr=True,
        allow_error_bypass=True,
        require_change_after_dwell=False,
        quiet_by_default=True,
        vlm_max_width=1600,
        vlm_max_height=900,
        vlm_num_predict=320,
        summary_max_chars=220,
    ),
    "chat_social": ScenePolicy(
        scene_type="chat_social",
        dwell_sec=45.0,
        cooldown_sec=420,
        fingerprint_ttl_sec=1800,
        enable_ocr=False,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=True,
        vlm_max_width=1280,
        vlm_max_height=720,
        vlm_num_predict=200,
        summary_max_chars=120,
    ),
    "video": ScenePolicy(
        scene_type="video",
        dwell_sec=12.0,
        cooldown_sec=90,
        fingerprint_ttl_sec=3600,
        enable_ocr=False,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1280,
        vlm_max_height=720,
        vlm_num_predict=240,
        summary_max_chars=140,
    ),
    "shopping_compare": ScenePolicy(
        scene_type="shopping_compare",
        dwell_sec=25.0,
        cooldown_sec=180,
        fingerprint_ttl_sec=1800,
        enable_ocr=True,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1440,
        vlm_max_height=810,
        vlm_num_predict=280,
        summary_max_chars=180,
    ),
    "reading_docs": ScenePolicy(
        scene_type="reading_docs",
        dwell_sec=20.0,
        cooldown_sec=240,
        fingerprint_ttl_sec=1800,
        enable_ocr=True,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1440,
        vlm_max_height=810,
        vlm_num_predict=360,
        summary_max_chars=240,
    ),
    "general_other": ScenePolicy(
        scene_type="general_other",
        dwell_sec=25.0,
        cooldown_sec=240,
        fingerprint_ttl_sec=1200,
        enable_ocr=False,
        allow_error_bypass=False,
        require_change_after_dwell=False,
        quiet_by_default=False,
        vlm_max_width=1280,
        vlm_max_height=720,
        vlm_num_predict=220,
        summary_max_chars=120,
    ),
}


def classify_scene(
    process_name: str,
    window_title: str,
    exe_path: str = "",
    *,
    wow_version: str | None = None,
    atlas_matched: bool = False,
) -> ScenePolicy:
    """Zero-GPU pure-CPU classifier returning scene-specific proactive policies (<0.1ms)."""
    if wow_version:
        return SCENE_POLICIES["wow"]
    if atlas_matched:
        return SCENE_POLICIES["game_atlas"]

    proc = (process_name or "").strip().lower()
    title_low = (window_title or "").strip().lower()
    _ = exe_path

    if proc in _TERMINAL_PROCS:
        return SCENE_POLICIES["terminal"]
    if proc in _IDE_PROCS:
        return SCENE_POLICIES["coding_ide"]
    if proc in _CHAT_SOCIAL_PROCS:
        return SCENE_POLICIES["chat_social"]
    if proc in _PDF_READER_PROCS:
        return SCENE_POLICIES["reading_docs"]

    if proc in _BROWSER_PROCS:
        if any(m in title_low for m in _VIDEO_TITLE_MARKERS):
            return SCENE_POLICIES["video"]
        if any(m in title_low for m in _SHOPPING_TITLE_MARKERS):
            return SCENE_POLICIES["shopping_compare"]
        if any(m in title_low for m in _DOCS_TITLE_MARKERS):
            return SCENE_POLICIES["reading_docs"]

    return SCENE_POLICIES["general_other"]


def normalize_window_title(window_title: str) -> str:
    """Normalize window titles by stripping unread badges, browser suffixes, and extra spaces."""
    text = (window_title or "").strip()
    if not text:
        return ""
    text = _UNREAD_PREFIX_RE.sub("", text)
    for _ in range(2):
        stripped = _BROWSER_SUFFIX_RE.sub("", text).strip()
        if stripped == text:
            break
        text = stripped
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text[:140]


def build_scene_fingerprint(
    scene_type: str,
    process_name: str,
    window_title: str,
    error_sig: str = "",
) -> str:
    """Build a short deterministic dedup fingerprint for non-game scenes or normalized errors."""
    st = (scene_type or "general_other").strip().lower()
    proc = (process_name or "").strip().lower()
    if error_sig:
        payload = f"{st}|{proc}|err:{error_sig.strip().lower()}"
    else:
        norm_title = normalize_window_title(window_title)
        payload = f"{st}|{proc}|{norm_title}"
    digest = hashlib.sha1(payload.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"{st}:{digest}"
