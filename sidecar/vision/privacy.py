from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from vision.config import PrivacyConfig


def _enable_windows_dpi_awareness() -> None:
    """Ensure GetWindowRect returns physical 4K pixels matching DXGI (bettercam)."""
    if sys.platform != "win32":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_windows_dpi_awareness()


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    process_name: str
    exe_path: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom
    is_foreground: bool = False


@dataclass
class PrivacyDecision:
    blocked: bool
    reason: str = ""
    foreground_title: str = ""
    foreground_process: str = ""
    foreground_exe_path: str = ""
    foreground_app_identity: str = ""
    foreground_rect: tuple[int, int, int, int] | None = None
    mask_rects: list[tuple[int, int, int, int]] = field(default_factory=list)


_GAME_LIBRARY_MARKERS = (
    "steamapps\\common\\",
    "epic games\\",
    "xboxgames\\",
    "ubisoft game launcher\\games\\",
    "ea games\\",
    "riot games\\",
    "gog galaxy\\games\\",
    "battle.net\\",
    "blizzard\\",
)

_KNOWN_APP_NAMES: dict[str, str] = {
    "wow.exe": "World of Warcraft",
    "wowclassic.exe": "World of Warcraft Classic",
    "diablo iv.exe": "Diablo IV",
    "eldenring.exe": "Elden Ring",
    "antigravity.exe": "Antigravity AI IDE",
    "htgame.exe": "異環 (Neverness to Everness)",
    "nteglobalgame.exe": "異環 (Neverness to Everness)",
    "code.exe": "VS Code",
    "cursor.exe": "Cursor",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "windowsterminal.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
}


def infer_app_identity(title: str, process_name: str, exe_path: str) -> str:
    """Infer an exact human-readable game/app/tab identity from exe path, process name, and window title."""
    proc_low = (process_name or "").strip().lower()
    clean_title = (title or "").strip()

    # 1. Extract exact game folder name from Steam / Epic / Xbox / Battle.net paths
    if exe_path:
        path_low = exe_path.replace("/", "\\").lower()
        orig_norm = exe_path.replace("/", "\\")
        for marker in _GAME_LIBRARY_MARKERS:
            idx = path_low.find(marker)
            if idx != -1:
                after = orig_norm[idx + len(marker) :]
                folder = after.split("\\", 1)[0].strip()
                if folder:
                    suffix = f" ({process_name})" if process_name else ""
                    return f"{folder}{suffix}"

    # 2. Known app / browser with tab title
    known = _KNOWN_APP_NAMES.get(proc_low)
    if known:
        if proc_low in ("chrome.exe", "msedge.exe", "firefox.exe") and clean_title:
            return f"{known} | {clean_title[:90]}"
        if clean_title and known.lower() not in clean_title.lower():
            return f"{known} | {clean_title[:80]}"
        return f"{known} ({process_name})" if process_name else known

    # 3. Fallback: combine cleaned title + process name
    stem = Path(process_name).stem if process_name else ""
    if clean_title and stem and stem.lower() not in clean_title.lower():
        return f"{clean_title[:80]} ({process_name})"
    return clean_title[:100] or process_name or "Unknown"


# Regex patterns for secondary text redaction before returning summaries
_SENSITIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:(?:sk|pk|rk)[-_]|ghp_|gho_|glpat-|AIza)[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_CARD]"),
    (re.compile(r"(?i)(password|passwd|pwd|otp|驗證碼|密碼)\s*[:=：]\s*\S+"), r"\1: [REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]

# OS shell overlays / transient system popups that should NEVER trigger proactive vision or Gemini
_IGNORED_SHELL_PROCESSES = frozenset({
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "searchhost.exe",
    "searchapp.exe",
    "textinputhost.exe",
    "lockapp.exe",
    "dwm.exe",
    "cortana.exe",
    "widgets.exe",
    "widgetservice.exe",
})

_IGNORED_EXPLORER_TITLES = (
    "工作切換",
    "task switching",
    "系統盤溢位視窗",
    "system tray overflow",
    "程式管理員",
    "program manager",
    "快速設定",
    "quick settings",
    "通知中心",
    "notification center",
    "跳轉清單",
    "jump list",
    "工作列",
    "taskbar",
    "windows 輸入體驗",
    "windows input experience",
    "開始",
)


_IGNORED_WORKBENCH_TITLES = (
    "local gpu vision workbench",
    "多遊戲視覺認知與訓練台",
)


def evaluate_noise_window(
    decision: PrivacyDecision,
    *,
    min_width: int = 420,
    min_height: int = 280,
) -> str | None:
    """Return a short reason string if the foreground window is an OS overlay, self debug workbench, or tiny popup."""
    proc = (decision.foreground_process or "").strip().lower()
    title_low = (decision.foreground_title or "").strip().lower()

    if proc in _IGNORED_SHELL_PROCESSES:
        return f"os_shell:{proc}"
    if title_low and any(kw in title_low for kw in _IGNORED_WORKBENCH_TITLES):
        return "self_debug_workbench"
    if proc == "explorer.exe" and title_low:
        clean_t = title_low.rstrip("。.! ")
        for kw in _IGNORED_EXPLORER_TITLES:
            if kw == "開始":
                if clean_t == "開始":
                    return "os_shell:start_menu"
            elif kw in title_low:
                return f"os_shell:{kw}"
    if not proc and not title_low:
        return "empty_foreground"
    if decision.foreground_rect is not None:
        left, top, right, bottom = decision.foreground_rect
        w = max(0, right - left)
        h = max(0, bottom - top)
        if w > 0 and h > 0 and (w < min_width or h < min_height):
            return f"tiny_window:{w}x{h}"
    return None


def redact_sensitive_text(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    for pattern, repl in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned.strip()


def _get_process_info(pid: int) -> tuple[str, str]:
    if sys.platform != "win32" or pid <= 0:
        return "", ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return "", ""
    try:
        size = wintypes.DWORD(520)
        buf = ctypes.create_unicode_buffer(520)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            full_path = buf.value
            return Path(full_path).name.lower(), full_path
        return "", ""
    finally:
        kernel32.CloseHandle(handle)


def enumerate_visible_windows() -> list[WindowInfo]:
    """Enumerate all visible, non-minimized top-level windows on Windows."""
    if sys.platform != "win32":
        return []

    user32 = ctypes.windll.user32
    fg_hwnd = user32.GetForegroundWindow()
    results: list[WindowInfo] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        if (rect.right - rect.left) < 40 or (rect.bottom - rect.top) < 40:
            return True

        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc, exe_path = _get_process_info(pid.value)

        results.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                process_name=proc,
                exe_path=exe_path,
                rect=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                is_foreground=(int(hwnd) == int(fg_hwnd)),
            )
        )
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return results


def _is_desktop_pet_window(title: str, process_name: str, exe_path: str) -> bool:
    """Detect the desktop pet's own Electron window so clicking the pet/chat bubble is never treated as a game frame."""
    proc_low = (process_name or "").strip().lower()
    title_low = (title or "").strip().lower()
    path_low = (exe_path or "").strip().lower().replace("/", "\\")
    if proc_low in ("gemini pet.exe", "gemini-pet.exe", "gemini-pet-desktop.exe"):
        return True
    if "gemini-pet-desktop" in path_low and proc_low in ("electron.exe", "gemini pet.exe"):
        return True
    if proc_low == "electron.exe" and ("gemini 桌寵" in title_low or "gemini pet" in title_low or "桌寵" in title_low):
        return True
    return False


def _matches_any(text: str, keywords: list[str]) -> str | None:
    low = text.lower()
    for kw in keywords:
        k = kw.strip().lower()
        if k and k in low:
            return kw
    return None


def evaluate_privacy(
    config: PrivacyConfig,
    extra_keywords: list[str] | None = None,
) -> PrivacyDecision:
    """Evaluate all visible windows BEFORE grabbing any screen frame."""
    windows = enumerate_visible_windows()
    block_keywords = list(config.block_keywords) + [k for k in (extra_keywords or []) if k]
    block_procs = {p.strip().lower() for p in config.block_processes if p.strip()}

    fg_win: WindowInfo | None = next((w for w in windows if w.is_foreground), None)
    fg_title = fg_win.title if fg_win else ""
    fg_proc = fg_win.process_name if fg_win else ""
    fg_exe_path = fg_win.exe_path if fg_win else ""
    fg_identity = infer_app_identity(fg_title, fg_proc, fg_exe_path)
    fg_rect = fg_win.rect if fg_win else None

    # 1. Check foreground window first (always enforced)
    if fg_win:
        if _is_desktop_pet_window(fg_win.title, fg_win.process_name, fg_win.exe_path):
            return PrivacyDecision(
                blocked=True,
                reason="self_pet_window",
                foreground_title=fg_title,
                foreground_process=fg_proc,
                foreground_exe_path=fg_exe_path,
                foreground_app_identity=fg_identity,
                foreground_rect=fg_rect,
            )
        if fg_win.process_name in block_procs:
            return PrivacyDecision(
                blocked=True,
                reason=f"privacy_process:{fg_win.process_name}",
                foreground_title=fg_title,
                foreground_process=fg_proc,
                foreground_exe_path=fg_exe_path,
                foreground_app_identity=fg_identity,
                foreground_rect=fg_rect,
            )
        hit = _matches_any(fg_win.title, block_keywords)
        if hit:
            return PrivacyDecision(
                blocked=True,
                reason=f"privacy_keyword:{hit}",
                foreground_title=fg_title,
                foreground_process=fg_proc,
                foreground_exe_path=fg_exe_path,
                foreground_app_identity=fg_identity,
                foreground_rect=fg_rect,
            )

    # 2. Check ALL visible windows on screen (catches side-by-side banking / password apps)
    mask_rects: list[tuple[int, int, int, int]] = []
    for win in windows:
        if config.block_if_any_visible:
            if win.process_name in block_procs:
                return PrivacyDecision(
                    blocked=True,
                    reason=f"visible_privacy_process:{win.process_name}",
                    foreground_title=fg_title,
                    foreground_process=fg_proc,
                    foreground_exe_path=fg_exe_path,
                    foreground_app_identity=fg_identity,
                    foreground_rect=fg_rect,
                )
            hit = _matches_any(win.title, block_keywords)
            if hit:
                return PrivacyDecision(
                    blocked=True,
                    reason=f"visible_privacy_keyword:{hit}",
                    foreground_title=fg_title,
                    foreground_process=fg_proc,
                    foreground_exe_path=fg_exe_path,
                    foreground_app_identity=fg_identity,
                    foreground_rect=fg_rect,
                )

        if config.mask_private_windows and not win.is_foreground:
            if _matches_any(win.title, config.mask_keywords):
                mask_rects.append(win.rect)

    return PrivacyDecision(
        blocked=False,
        foreground_title=fg_title,
        foreground_process=fg_proc,
        foreground_exe_path=fg_exe_path,
        foreground_app_identity=fg_identity,
        foreground_rect=fg_rect,
        mask_rects=mask_rects,
    )
