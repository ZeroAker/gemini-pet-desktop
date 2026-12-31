"""WoW version detection, ROI profile sanitization, pacing rules, and structured-state sanitizer.

Public API: detect_wow_version, _clamp_roi_box, get_default_wow_profile, sanitize_wow_profile,
            derive_wow_pacing, _PLAIN_BG_VISUAL_RE, _extract_bigrams, _should_fuse_visual_scene,
            _DUP_TEAMMATE_RE, _sanitize_wow_role_text, sanitize_wow_structured_state.
Invariant: Pure deterministic helpers; zero filesystem, CV, or VLM I/O.
"""
from __future__ import annotations

import re
from typing import Any

from vision.privacy import redact_sensitive_text
from vision.wow.vision_constants import (
    WOW_GROUP_MODES,
    WOW_MOOD_HINTS,
    WOW_PET_STATUSES,
    WOW_PLAYER_STATUSES,
    WOW_ROI_SLOTS,
    WOW_SCENE_MODES,
    WOW_TARGET_KINDS,
)

def detect_wow_version(process_name: str, exe_path: str = "", window_title: str = "") -> str | None:
    proc = (process_name or "").strip().lower()
    path_low = (exe_path or "").strip().lower().replace("/", "\\")
    title_low = (window_title or "").strip().lower()
    if proc not in ("wow.exe", "wowclassic.exe", "wowb.exe", "wowt.exe"):
        return None
    if proc == "wowclassic.exe" or "_forever_" in path_low or "_classic" in path_low or "classic" in title_low:
        return "forever"
    return "retail"


def _clamp_roi_box(raw: Any) -> list[int] | None:
    if isinstance(raw, dict):
        vals = [raw.get("x1"), raw.get("y1"), raw.get("x2"), raw.get("y2")]
    elif isinstance(raw, (list, tuple)) and len(raw) == 4:
        vals = list(raw)
    else:
        return None
    try:
        x1, y1, x2, y2 = [int(round(float(v))) for v in vals]
    except (TypeError, ValueError):
        return None
    x1 = max(0, min(999, x1))
    y1 = max(0, min(999, y1))
    x2 = max(1, min(1000, x2))
    y2 = max(1, min(1000, y2))
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    if (x2 - x1) < 8 or (y2 - y1) < 8:
        return None
    return [x1, y1, x2, y2]


def get_default_wow_profile() -> dict[str, Any]:
    return {
        "enabled": True,
        "use_hud_strip": True,
        "use_few_shot": True,
        "max_few_shot": 2,
        "characters": [],
        "rois": {
            "forever": {},
            "retail": {},
        },
    }


def sanitize_wow_profile(raw: Any) -> dict[str, Any]:
    base = get_default_wow_profile()
    if not isinstance(raw, dict):
        return base

    enabled = bool(raw.get("enabled", True))
    use_hud_strip = bool(raw.get("use_hud_strip", True))
    use_few_shot = bool(raw.get("use_few_shot", True))
    try:
        max_few_shot = max(0, min(3, int(raw.get("max_few_shot", 2))))
    except (TypeError, ValueError):
        max_few_shot = 2

    characters: list[dict[str, str]] = []
    seen_chars: set[tuple[str, str]] = set()
    raw_chars = raw.get("characters")
    if isinstance(raw_chars, list):
        for item in raw_chars[:30]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:40]
            if not name:
                continue
            char_class = str(item.get("class") or item.get("char_class") or "").strip()[:24]
            role = str(item.get("role") or "").strip()[:16]
            version = str(item.get("version") or "all").strip().lower()
            if version not in ("forever", "retail", "all"):
                version = "all"
            key = (name.lower(), version)
            if key in seen_chars:
                continue
            seen_chars.add(key)
            characters.append(
                {
                    "name": name,
                    "class": char_class,
                    "role": role,
                    "version": version,
                }
            )

    rois: dict[str, dict[str, list[int]]] = {"forever": {}, "retail": {}}
    raw_rois = raw.get("rois")
    if isinstance(raw_rois, dict):
        for ver in WOW_VERSIONS:
            ver_map = raw_rois.get(ver)
            if not isinstance(ver_map, dict):
                continue
            cleaned_ver: dict[str, list[int]] = {}
            for slot_key in WOW_ROI_SLOTS:
                box = _clamp_roi_box(ver_map.get(slot_key))
                if box is not None:
                    cleaned_ver[slot_key] = box
            rois[ver] = cleaned_ver

    return {
        "enabled": enabled,
        "use_hud_strip": use_hud_strip,
        "use_few_shot": use_few_shot,
        "max_few_shot": max_few_shot,
        "characters": characters,
        "rois": rois,
    }


def derive_wow_pacing(state: dict[str, Any]) -> tuple[str, str]:
    """Deterministically derive (game_scene_mode, tension) from reconciled WoW state."""
    sm = str(state.get("scene_mode") or "other").strip().lower()
    ps = state.get("player_self") if isinstance(state.get("player_self"), dict) else {}
    te = state.get("target_entity") if isinstance(state.get("target_entity"), dict) else {}
    t_kind = str(te.get("kind") or "none").strip().lower()
    hp = int(ps.get("hp_pct", -1)) if isinstance(ps.get("hp_pct"), (int, float)) else -1
    t_hp = int(te.get("hp_pct", -1)) if isinstance(te.get("hp_pct"), (int, float)) else -1

    if sm == "loading_or_charselect":
        return "loading", "low"
    if sm == "dead_ghost" or ps.get("status") == "dead_ghost":
        return ("boss_fight" if t_kind == "boss" else "combat"), "high"
    if sm in ("menu_bag", "auction_house"):
        return "menu", "low"
    if sm in ("city_idle", "open_world_travel"):
        return "exploration", "low"
    if sm == "loot_roll":
        return "combat", "mid"

    is_boss = t_kind == "boss"
    game_mode = "boss_fight" if is_boss else ("combat" if sm in ("combat", "dungeon_raid") else "other")
    is_high = (
        ps.get("status") == "low_hp"
        or (0 <= hp <= 35)
        or bool(te.get("tank_lost_aggro"))
        or (
            bool(te.get("targeting_player"))
            and str(ps.get("role") or "") != "tank"
            and state.get("group_mode") in ("party_5", "raid")
        )
        or (is_boss and 0 < t_hp <= 25)
    )
    if is_high:
        return game_mode, "high"
    if sm in ("combat", "dungeon_raid"):
        return game_mode, "mid"
    return game_mode, "low"


_PLAIN_BG_VISUAL_RE = re.compile(r"^(?:角色)?(?:站立|企喺|處於|停留)(?:在|喺)?[^，。]{0,12}(?:前面|附近|旁邊)?[。.]?$")


def _extract_bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s，,。；;：:！!？?()（）「」『』【】\[\]·、~～]+", "", (text or "").lower())
    if len(clean) < 2:
        return set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _should_fuse_visual_scene(summary: str, visual_scene: str) -> bool:
    vs = (visual_scene or "").strip()
    if len(vs) < 8 or _PLAIN_BG_VISUAL_RE.match(vs):
        return False
    # Keep concise event summaries focused instead of bloating them with duplicated scenery text
    if len((summary or "").strip()) >= 28:
        return False
    if vs[:10] in summary:
        return False
    vs_bi = _extract_bigrams(vs)
    if vs_bi:
        sum_bi = _extract_bigrams(summary)
        overlap = len(vs_bi & sum_bi) / len(vs_bi)
        if overlap >= 0.30:
            return False
    return len(summary) + len(vs) + 1 <= 160


_DUP_TEAMMATE_RE = re.compile(r"隊友\s*[「『\"']隊友[」』\"']")


def _sanitize_wow_role_text(text: str, player_name: str) -> str:
    """Fix awkward '隊友「隊友」' placeholders and self-name mislabelled as '隊友 <player>'."""
    s = (text or "").strip()
    if not s:
        return ""
    s = _DUP_TEAMMATE_RE.sub("隊友", s)
    pname = (player_name or "").strip()
    if len(pname) >= 2:
        # Handle both full name (e.g. "Prayer Xz") and first token if distinct enough (>= 4 ASCII chars)
        candidates = [pname]
        first_tok = pname.split()[0]
        if len(first_tok) >= 4 and first_tok.lower() != pname.lower():
            candidates.append(first_tok)
        for cand in candidates:
            pat = re.compile(rf"隊友\s*{re.escape(cand)}(?![A-Za-z0-9])", re.IGNORECASE)
            s = pat.sub(cand, s)
    return s


def sanitize_wow_structured_state(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    scene_mode = str(src.get("scene_mode") or "other").strip().lower()
    if scene_mode not in WOW_SCENE_MODES:
        scene_mode = "other"

    zone_name = redact_sensitive_text(str(src.get("zone_name") or "")).strip()[:60]
    if zone_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        zone_name = ""

    ps = src.get("player_self") if isinstance(src.get("player_self"), dict) else {}
    ps_name = redact_sensitive_text(str(ps.get("name") or "")).strip()[:40]
    if ps_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        ps_name = ""

    def _safe_pct(val: Any) -> int:
        try:
            n = int(round(float(val)))
            if 0 <= n <= 100:
                return n
        except (TypeError, ValueError):
            pass
        return -1

    ps_hp = _safe_pct(ps.get("hp_pct"))
    ps_res = _safe_pct(ps.get("resource_pct"))
    ps_status = str(ps.get("status") or "unknown").strip().lower()
    if ps_status not in WOW_PLAYER_STATUSES:
        ps_status = "unknown"

    te = src.get("target_entity") if isinstance(src.get("target_entity"), dict) else {}
    te_name = redact_sensitive_text(str(te.get("name") or "")).strip()[:50]
    if te_name.lower() in ("null", "none", "unknown", "n/a", "無"):
        te_name = ""
    te_kind = str(te.get("kind") or ("none" if not te_name else "mob")).strip().lower()
    if te_kind not in WOW_TARGET_KINDS:
        te_kind = "none" if not te_name else "mob"
    if not te_name:
        te_kind = "none"
    te_hp = _safe_pct(te.get("hp_pct")) if te_name else -1
    te_tot = redact_sensitive_text(str(te.get("target_of_target") or "")).strip()[:40] if te_name else ""
    if te_tot.lower() in ("null", "none", "unknown", "n/a", "無"):
        te_tot = ""

    pet_raw = src.get("pet") if isinstance(src.get("pet"), dict) else {}
    pet_status = str(pet_raw.get("status") or "none").strip().lower()
    if pet_status not in WOW_PET_STATUSES:
        pet_status = "none"
    pet_hp = _safe_pct(pet_raw.get("hp_pct"))
    pet_present = bool(pet_raw.get("present")) or pet_hp >= 0 or pet_status in ("normal", "low_hp", "dead")
    if not pet_present:
        pet_hp = -1
        pet_status = "none"
    elif pet_status == "none":
        if pet_hp == 0:
            pet_status = "dead"
        elif 0 < pet_hp <= 35:
            pet_status = "low_hp"
        else:
            pet_status = "normal"

    group_mode = str(src.get("group_mode") or "unknown").strip().lower()
    if group_mode not in WOW_GROUP_MODES:
        group_mode = "unknown"

    party_count = -1
    try:
        pc_raw = src.get("party_count")
        if pc_raw is not None:
            pc_int = int(round(float(pc_raw)))
            if 0 <= pc_int <= 40:
                party_count = pc_int
    except (TypeError, ValueError):
        party_count = -1

    highlight_event = redact_sensitive_text(str(src.get("highlight_event") or "")).strip()[:120]
    visual_scene = redact_sensitive_text(str(src.get("visual_scene") or "")).strip()[:140]
    if visual_scene.lower() in ("null", "none", "unknown", "n/a", "無"):
        visual_scene = ""
    summary = redact_sensitive_text(str(src.get("summary") or "")).strip()[:220]
    mood_hint = str(src.get("mood_hint") or "thinking").strip().lower()
    if mood_hint not in WOW_MOOD_HINTS:
        mood_hint = "thinking"

    raw_kw = src.get("keywords")
    keywords: list[str] = []
    if isinstance(raw_kw, list):
        for k in raw_kw[:6]:
            if isinstance(k, str) and k.strip():
                clean_k = redact_sensitive_text(k).strip().lower()[:32]
                if clean_k and clean_k not in keywords:
                    keywords.append(clean_k)

    result: dict[str, Any] = {
        "scene_mode": scene_mode,
        "zone_name": zone_name,
        "player_self": {
            "name": ps_name,
            "hp_pct": ps_hp,
            "resource_pct": ps_res,
            "status": ps_status,
        },
        "pet": {
            "present": pet_present,
            "hp_pct": pet_hp,
            "status": pet_status,
        },
        "target_entity": {
            "name": te_name,
            "kind": te_kind,
            "hp_pct": te_hp,
            "target_of_target": te_tot,
        },
        "group_mode": group_mode,
        "party_count": party_count,
        "highlight_event": highlight_event,
        "visual_scene": visual_scene,
        "summary": summary,
        "mood_hint": mood_hint,
        "keywords": keywords,
    }
    if "should_react" in src:
        result["should_react"] = bool(src.get("should_react"))
    return result
