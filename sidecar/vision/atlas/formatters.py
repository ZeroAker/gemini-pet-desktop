"""Prompt formatting, evidence/keyword extraction, state-delta, and parsed-output merging for Game Atlas.

Public API: format_atlas_prompt_block, build_atlas_evidence_and_keywords, _GENERIC_CHAR_ALIAS_RE,
            _GENERIC_BOSS_ALIAS_RE, build_atlas_state_delta, merge_atlas_into_parsed, summarize_atlas_for_log.
Invariant: Pure dict/text transforms; zero image, disk, or ONNX I/O.
"""
from __future__ import annotations

import re
from typing import Any

from vision.atlas.config import ENTITY_CATEGORY_ZH

def format_atlas_prompt_block(
    *,
    display_name: str,
    active_char: dict[str, Any] | None,
    squad_members: list[dict[str, Any]],
    other_entities: list[dict[str, Any]],
    ocr_texts: dict[str, str],
) -> str:
    lines: list[str] = []
    if active_char:
        lore_part = f" ｜ {active_char['lore']}" if active_char.get("lore") else ""
        lines.append(
            f"  - [ACTIVE_CHAR] 目前操作角色（背景參考）：{active_char['name']} ({int(round(active_char['score'] * 100))}%){lore_part}"
        )
    if squad_members:
        names = [
            f"{m['name']}({int(round(m['score'] * 100))}%)"
            for m in squad_members
            if not active_char or m["entity_id"] != active_char["entity_id"]
        ]
        if names:
            lines.append(f"  - [SQUAD] 隊伍成員：{', '.join(names)}")
        if not active_char:
            # Surface concise lore for all recognized squad members (up to 4) so VLM/Teacher can match the 3D character on screen
            lore_bits = [f"{m['name']}：{str(m['lore'])[:36]}" for m in squad_members[:4] if m.get("lore")]
            if lore_bits:
                lines.append("  - [SQUAD_LORE] " + " ｜ ".join(lore_bits))
    boss_ents = [
        e for e in other_entities
        if e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES
    ]
    if len(boss_ents) >= 2:
        boss_names_joined = " ＋ ".join(b["name"] for b in boss_ents[:4])
        lines.append(f"  - [MULTI_BOSS] 目前為多 Boss 同時戰鬥（共 {len(boss_ents)} 隻）：{boss_names_joined}")
    for ent in other_entities:
        cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "物件")
        lore_part = f" ｜ {ent['lore']}" if ent.get("lore") else ""
        lines.append(f"  - [{ent['slot']}] 已辨識{cat_zh}：{ent['name']} ({int(round(ent['score'] * 100))}%){lore_part}")
    for slot in ("ZONE", "BOSS", "BOSS_2", "BOSS_3", "BOSS_4", "DIALOG"):
        txt = str(ocr_texts.get(slot) or "").strip()
        if txt:
            lines.append(f"  - [{slot}] HUD文字 OCR：{txt}")

    if not lines:
        return ""

    header = (
        f"GAME VISUAL ATLAS BACKGROUND REFERENCE FOR '{display_name}' "
        "(VERIFIED GROUND TRUTH — use exact official names when describing the controlled character/boss; "
        "NEVER use generic appearance labels like '紅髮貓耳少女'):"
    )
    return header + "\n" + "\n".join(lines)


def build_atlas_evidence_and_keywords(
    *,
    game_id: str,
    active_char: dict[str, Any] | None,
    squad_members: list[dict[str, Any]],
    other_entities: list[dict[str, Any]],
    ocr_texts: dict[str, str],
) -> tuple[list[str], list[str]]:
    evidence: list[str] = []
    keywords: list[str] = [game_id]

    if active_char:
        name = active_char["name"]
        lore = str(active_char.get("lore") or "").strip()
        lore_short = f"（{lore[:42]}）" if lore else ""
        evidence.append(f"操作角色：{name}{lore_short}")
        keywords.append(name.lower()[:32])

    if squad_members:
        other_squad = [m["name"] for m in squad_members if not active_char or m["entity_id"] != active_char["entity_id"]]
        if other_squad:
            label = "隊友" if active_char else "隊伍角色"
            evidence.append(f"{label}：{'、'.join(other_squad[:4])}")
            for nm in other_squad[:2]:
                kw = nm.lower()[:32]
                if kw not in keywords:
                    keywords.append(kw)

    boss_ents = [
        e for e in other_entities
        if e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES
    ]
    non_boss_ents = [e for e in other_entities if e not in boss_ents]

    if len(boss_ents) >= 2:
        boss_joined = " ＋ ".join(b["name"] for b in boss_ents[:4])
        evidence.append(f"同時面對 {len(boss_ents)} 隻 Boss：{boss_joined}")
        for b in boss_ents[:4]:
            kw = b["name"].lower()[:32]
            if kw not in keywords:
                keywords.append(kw)
    else:
        for ent in boss_ents[:1]:
            cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "Boss")
            lore = str(ent.get("lore") or "").strip()
            lore_short = f"（{lore[:32]}）" if lore else ""
            evidence.append(f"辨識{cat_zh}：{ent['name']}{lore_short}")
            kw = ent["name"].lower()[:32]
            if kw not in keywords:
                keywords.append(kw)

    for ent in non_boss_ents[:2]:
        cat_zh = ENTITY_CATEGORY_ZH.get(ent.get("category", ""), "目標")
        lore = str(ent.get("lore") or "").strip()
        lore_short = f"（{lore[:32]}）" if lore else ""
        evidence.append(f"辨識{cat_zh}：{ent['name']}{lore_short}")
        kw = ent["name"].lower()[:32]
        if kw not in keywords:
            keywords.append(kw)

    zone_txt = str(ocr_texts.get("ZONE") or "").strip()
    if zone_txt:
        evidence.append(f"區域/任務：{zone_txt[:48]}")

    return evidence[:4], keywords[:6]


_GENERIC_CHAR_ALIAS_RE = re.compile(
    r"(?:紅髮貓耳少女|紅髮少女|貓耳少女|白髮少女|藍髮少女|金髮少女|黑髮少女|粉髮少女|未知角色|不明角色)"
)
_GENERIC_BOSS_ALIAS_RE = re.compile(r"(?:未知\s*boss|不明\s*boss|未知首領|不明首領)", re.IGNORECASE)


def build_atlas_state_delta(
    prev_atlas: dict[str, Any] | None,
    curr_atlas: dict[str, Any] | None,
) -> str:
    """Build a concise deterministic Traditional Chinese delta string between consecutive GameAtlas frames."""
    if not curr_atlas or not prev_atlas:
        return ""
    if str(prev_atlas.get("game_id") or "") != str(curr_atlas.get("game_id") or ""):
        return ""

    changes: list[str] = []

    prev_char = (prev_atlas.get("active_character") or {}).get("name", "") if isinstance(prev_atlas.get("active_character"), dict) else ""
    curr_char = (curr_atlas.get("active_character") or {}).get("name", "") if isinstance(curr_atlas.get("active_character"), dict) else ""
    if prev_char and curr_char and prev_char != curr_char:
        changes.append(f"切換角色：{prev_char} → {curr_char}")

    def _boss_names(atlas_obj: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for ent in atlas_obj.get("other_entities") or []:
            if not isinstance(ent, dict):
                continue
            if ent.get("category") == "boss" or str(ent.get("slot") or "") in BOSS_SLOT_NAMES:
                nm = str(ent.get("name") or "").strip()
                if nm and nm not in out:
                    out.append(nm)
        return out

    prev_bosses = _boss_names(prev_atlas)
    curr_bosses = _boss_names(curr_atlas)
    added_bosses = [b for b in curr_bosses if b not in prev_bosses]
    removed_bosses = [b for b in prev_bosses if b not in curr_bosses]
    if added_bosses:
        if len(curr_bosses) >= 2:
            changes.append(f"多 Boss 同場：{' ＋ '.join(curr_bosses[:4])}")
        else:
            changes.append(f"新登場 Boss：{'、'.join(added_bosses[:3])}")
    elif removed_bosses and not curr_bosses:
        changes.append(f"Boss 已離場：{'、'.join(removed_bosses[:3])}")

    prev_zone = str((prev_atlas.get("ocr_texts") or {}).get("ZONE") or "").strip()
    curr_zone = str((curr_atlas.get("ocr_texts") or {}).get("ZONE") or "").strip()
    if prev_zone and curr_zone and prev_zone != curr_zone:
        changes.append(f"場景變化：{prev_zone[:24]} → {curr_zone[:24]}")

    if not changes:
        return ""
    return "；".join(changes)[:180]


def merge_atlas_into_parsed(parsed: dict[str, Any], atlas_res: dict[str, Any] | None) -> dict[str, Any]:
    """Merge verified Visual Atlas facts into VLM output and protect summary from generic alias leakage."""
    if not atlas_res or not atlas_res.get("ok"):
        return parsed

    atlas_ev = [str(e).strip() for e in (atlas_res.get("evidence_lines") or []) if str(e).strip()]
    vlm_ev = [str(e).strip() for e in (parsed.get("visible_evidence") or []) if str(e).strip()]
    # Prioritize Boss / Zone / non-character atlas facts + concrete VLM scene facts first,
    # keeping active/squad character lines as background fallback so they don't crowd out scene actions.
    high_pri_atlas = [line for line in atlas_ev if not line.startswith(("操作角色：", "隊友：", "隊伍角色："))]
    bg_char_atlas = [line for line in atlas_ev if line.startswith(("操作角色：", "隊友：", "隊伍角色："))]

    merged_ev: list[str] = []
    for line in high_pri_atlas + vlm_ev + bg_char_atlas:
        if line not in merged_ev:
            merged_ev.append(line)
        if len(merged_ev) >= 4:
            break
    parsed["visible_evidence"] = merged_ev

    atlas_kw = [str(k).strip().lower() for k in (atlas_res.get("keywords") or []) if str(k).strip()]
    vlm_kw = [str(k).strip().lower() for k in (parsed.get("keywords") or []) if str(k).strip()]
    merged_kw: list[str] = []
    for kw in atlas_kw + vlm_kw:
        if kw not in merged_kw:
            merged_kw.append(kw)
        if len(merged_kw) >= 5:
            break
    parsed["keywords"] = merged_kw

    # Protect summary from generic appearance aliases and ensure high-confidence Boss names aren't dropped
    summary = str(parsed.get("summary") or "").strip()
    if summary:
        active_char = atlas_res.get("active_character")
        if isinstance(active_char, dict) and active_char.get("name") and float(active_char.get("score") or 0.0) >= 0.72:
            char_name = str(active_char["name"]).strip()
            if char_name and _GENERIC_CHAR_ALIAS_RE.search(summary) and char_name not in summary:
                summary = _GENERIC_CHAR_ALIAS_RE.sub(char_name, summary)

        boss_ents = [
            e
            for e in (atlas_res.get("other_entities") or [])
            if isinstance(e, dict)
            and (e.get("category") == "boss" or str(e.get("slot") or "") in BOSS_SLOT_NAMES)
            and str(e.get("name") or "").strip()
            and float(e.get("score") or 0.0) >= 0.72
        ]
        if boss_ents:
            boss_names = [str(b["name"]).strip() for b in boss_ents[:4]]
            joined_bosses = " ＋ ".join(boss_names)
            if _GENERIC_BOSS_ALIAS_RE.search(summary):
                summary = _GENERIC_BOSS_ALIAS_RE.sub(joined_bosses, summary)
            missing_bosses = [nm for nm in boss_names if nm not in summary]
            if missing_bosses and len(summary) + len(joined_bosses) + 4 <= 220:
                prefix = f"[{joined_bosses}] " if len(boss_names) >= 2 else f"[{missing_bosses[0]}] "
                summary = prefix + summary
        parsed["summary"] = summary

    return parsed


def summarize_atlas_for_log(atlas_res: dict[str, Any] | None) -> dict[str, Any] | None:
    if not atlas_res or not atlas_res.get("ok"):
        return None
    active = atlas_res.get("active_character")
    squad = [m.get("name") for m in (atlas_res.get("squad_members") or []) if m.get("name")]
    others = [m.get("name") for m in (atlas_res.get("other_entities") or []) if m.get("name")]
    if not active and not squad and not others and not atlas_res.get("ocr_texts"):
        return None
    return {
        "game_id": atlas_res.get("game_id", ""),
        "display_name": atlas_res.get("display_name", ""),
        "active_char": active.get("name", "") if isinstance(active, dict) else "",
        "active_score": active.get("score", 0.0) if isinstance(active, dict) else 0.0,
        "squad": squad,
        "others": others,
        "elapsed_ms": atlas_res.get("elapsed_ms", 0.0),
    }
