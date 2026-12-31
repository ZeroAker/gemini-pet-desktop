"""Dual-track WoW output reconciler fusing OCR, party detection, resource bar, bridge, and VLM output.

Public API: reconcile_wow_output.
Invariant: Preserves exact priority order and deterministic summary synthesis rules.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from vision.wow.vision_constants import WOW_SCENE_MODE_LABELS
from vision.wow.vision_profile import (
    _DUP_TEAMMATE_RE,
    _should_fuse_visual_scene,
    derive_wow_pacing,
    sanitize_wow_structured_state,
)

logger = logging.getLogger("vision.wow")

def reconcile_wow_output(
    raw_parsed: dict[str, Any],
    wow_version: str,
    profile: dict[str, Any],
    *,
    party_info: dict[str, Any] | None = None,
    resource_info: dict[str, Any] | None = None,
    bridge_info: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], str, list[str]]:
    """Apply character roster grounding, Addon Bridge ground truth, CV anchoring, and evidence synthesis."""
    state = sanitize_wow_structured_state(raw_parsed)
    roster = [
        c
        for c in (profile.get("characters") or [])
        if isinstance(c, dict) and c.get("version") in ("all", wow_version)
    ]

    # Anchor party_count & group_mode when Addon Bridge or OpenCV confidently counted group size
    if party_info and int(party_info.get("count", -1)) >= 0:
        cv_count = int(party_info["count"])
        cv_mode = str(party_info.get("group_mode") or "unknown")
        cv_conf = str(party_info.get("confidence") or "none")
        state["party_count"] = cv_count
        if cv_conf == "bridge":
            state["group_mode"] = cv_mode if cv_mode in ("solo", "party_5", "raid") else ("solo" if cv_count <= 1 else ("party_5" if cv_count <= 5 else "raid"))
        elif cv_conf == "high" and cv_mode in ("party_5", "raid"):
            state["group_mode"] = cv_mode
        elif cv_count == 0 and state["group_mode"] == "unknown":
            state["group_mode"] = "solo"

    ps = state["player_self"]
    pet = state["pet"]
    te = state["target_entity"]

    # Anchor player resource % / type / value from Addon Bridge or pure local CV+OCR [RESOURCE] sensor
    res_label_zh = "資源"
    res_value_txt = ""
    if resource_info and int(resource_info.get("pct", -1)) >= 0:
        ps["resource_pct"] = int(resource_info["pct"])
        res_label_zh = str(resource_info.get("label_zh") or "資源")
        res_value_txt = str(resource_info.get("value_text") or "")
        ps["resource_type"] = str(resource_info.get("type") or "unknown")
        if res_value_txt:
            ps["resource_value"] = res_value_txt

    # Hard-lock 100% official in-game ground truth when GeminiPetBridge addon is active!
    bridge_party_dead = -1
    bridge_party_low = -1
    if bridge_info and bridge_info.get("ok"):
        state["telemetry_source"] = "addon_bridge+vlm_visual" if state.get("visual_scene") else "addon_bridge"
        if bridge_info.get("zone_name"):
            state["zone_name"] = str(bridge_info["zone_name"])
        bg_cnt = int(bridge_info.get("group_count", -1))
        if bg_cnt >= 0:
            state["party_count"] = bg_cnt
            state["group_mode"] = "solo" if bg_cnt <= 1 else ("party_5" if bg_cnt <= 5 else "raid")
        bp = bridge_info.get("player") or {}
        if bp.get("name"):
            ps["name"] = str(bp["name"])
        if bp.get("role") and bp.get("role") != "unknown":
            ps["role"] = str(bp["role"])
            ps["role_zh"] = str(bp.get("role_zh") or "")
        if bp.get("class_zh"):
            ps["class_zh"] = str(bp["class_zh"])
        if bp.get("spec_name"):
            ps["spec_name"] = str(bp["spec_name"])
        if int(bp.get("hp_pct", -1)) >= 0:
            ps["hp_pct"] = int(bp["hp_pct"])
        if int(bp.get("resource_pct", -1)) >= 0:
            ps["resource_pct"] = int(bp["resource_pct"])
            res_label_zh = str(bp.get("resource_label_zh") or res_label_zh)
            res_value_txt = str(bp.get("resource_value") or res_value_txt)
            ps["resource_type"] = str(bp.get("resource_type") or ps.get("resource_type") or "unknown")
            if res_value_txt:
                ps["resource_value"] = res_value_txt
        if bp.get("status"):
            ps["status"] = str(bp["status"])
        bpet = bridge_info.get("pet") or {}
        pet["present"] = bool(bpet.get("present"))
        pet["hp_pct"] = int(bpet.get("hp_pct", -1)) if pet["present"] else -1
        pet["status"] = str(bpet.get("status") or ("normal" if pet["present"] else "none"))
        bt = bridge_info.get("target") or {}
        if bt.get("exists"):
            if bt.get("name"):
                te["name"] = str(bt["name"])
            if bt.get("kind") and bt["kind"] != "none":
                te["kind"] = str(bt["kind"])
            if int(bt.get("hp_pct", -1)) >= 0:
                te["hp_pct"] = int(bt["hp_pct"])
            if bt.get("target_of_target"):
                te["target_of_target"] = str(bt["target_of_target"])
            te["targeting_player"] = bool(bt.get("targeting_player"))
            te["tank_lost_aggro"] = bool(bt.get("tank_lost_aggro"))
        else:
            te["name"] = ""
            te["kind"] = "none"
            te["hp_pct"] = -1
            te["target_of_target"] = ""
            te["targeting_player"] = False
            te["tank_lost_aggro"] = False
        if bridge_info.get("in_combat") and state["scene_mode"] in ("other", "open_world_travel", "city_idle"):
            state["scene_mode"] = "dungeon_raid" if int(bridge_info.get("group_count", 0)) >= 2 else "combat"
        if bp.get("is_dead"):
            state["scene_mode"] = "dead_ghost"
        bridge_party_dead = int(bridge_info.get("party_dead_count", -1))
        bridge_party_low = int(bridge_info.get("party_low_hp_count", -1))
        if int(bridge_info.get("loot_quality", 0)) >= 3 and not state["highlight_event"]:
            state["highlight_event"] = f"拾取{bridge_info.get('loot_label_zh', '高品裝備')}"
        bmp = bridge_info.get("mplus") or {}
        if bmp.get("active") and int(bmp.get("level", 0)) > 0:
            state["mplus"] = {
                "active": True,
                "level": int(bmp.get("level", 0)),
                "overtime": bool(bmp.get("overtime", False)),
                "remaining_sec": int(bmp.get("remaining_sec", 0)),
                "timer_display": str(bmp.get("timer_display") or ""),
                "deaths": int(bmp.get("deaths", 0)),
            }
            if state["scene_mode"] in ("other", "combat", "open_world_travel"):
                state["scene_mode"] = "dungeon_raid"

    # Match player name against user's known character roster
    matched_char: dict[str, str] | None = None
    ps_name_low = ps["name"].lower()
    if ps_name_low:
        for ch in roster:
            cname = str(ch.get("name") or "").strip()
            if cname and (cname.lower() == ps_name_low or cname.lower() in ps_name_low or ps_name_low in cname.lower()):
                matched_char = ch
                ps["name"] = cname
                break

    # Anti-confusion guard: never allow a hostile target/boss name to overwrite player_self.name
    if (
        ps["name"]
        and te["name"]
        and ps["name"].lower() == te["name"].lower()
        and te["kind"] in ("boss", "elite", "rare", "mob")
        and matched_char is None
    ):
        ps["name"] = ""

    # If roster has only 1 character for this version and player name wasn't readable, annotate softly
    if not ps["name"] and len(roster) == 1 and state["scene_mode"] != "loading_or_charselect":
        matched_char = roster[0]
        ps["name"] = str(roster[0].get("name") or "")

    # Build high-signal structured visible_evidence for downstream Gemini reaction
    # Party vs Raid rule: <=1 solo (單人), 1 < count <= 5 party_5 (隊伍), count > 5 raid (團隊)
    evidence: list[str] = []
    scene_zh = WOW_SCENE_MODE_LABELS.get(state["scene_mode"], state["scene_mode"])
    zone_part = f"（{state['zone_name']}）" if state["zone_name"] else ""
    group_map = {"solo": "單人", "party_5": "隊伍", "raid": "團隊"}
    p_cnt = int(state.get("party_count", -1))
    if p_cnt >= 2:
        derived_label = "隊伍" if p_cnt <= 5 else "團隊"
        extra_p = ""
        if bridge_party_dead > 0:
            extra_p += f"/{bridge_party_dead}人陣亡"
        if bridge_party_low > 0:
            extra_p += f"/{bridge_party_low}人殘血"
        group_part = f" · {derived_label}({p_cnt}人{extra_p})"
    elif state["group_mode"] in group_map:
        group_part = f" · {group_map[state['group_mode']]}"
    else:
        group_part = ""
    mp_state = state.get("mplus") if isinstance(state.get("mplus"), dict) else None
    mplus_part = ""
    if mp_state and mp_state.get("active") and int(mp_state.get("level", 0)) > 0:
        d_txt = f"/死亡{mp_state['deaths']}" if int(mp_state.get("deaths", 0)) > 0 else ""
        mplus_part = f" · M+{mp_state['level']}({mp_state.get('timer_display', '')}{d_txt})"
    evidence.append(f"場景：{scene_zh}{zone_part}{mplus_part}{group_part}")

    player_bits: list[str] = []
    p_class_zh = str(ps.get("class_zh") or (matched_char.get("class") if matched_char else "") or "").strip()
    p_spec_name = str(ps.get("spec_name") or "").strip()
    p_role_key = str(ps.get("role") or "").strip().lower()
    if not p_role_key and matched_char and matched_char.get("role"):
        r_low = str(matched_char.get("role") or "").strip().lower()
        if "tank" in r_low or "坦" in r_low:
            p_role_key = "tank"
        elif "heal" in r_low or "補" in r_low or "治" in r_low:
            p_role_key = "healer"
        elif "dps" in r_low or "輸" in r_low:
            p_role_key = "damager"
    p_role_zh = str(ps.get("role_zh") or {"tank": "坦克", "healer": "治療", "damager": "輸出"}.get(p_role_key, "")).strip()
    if ps["name"]:
        spec_join = "·".join([x for x in (p_class_zh, p_spec_name) if x])
        role_suf = f"/{p_role_zh}" if p_role_zh else ""
        if spec_join or role_suf:
            player_bits.append(f"{ps['name']}({spec_join}{role_suf})")
        else:
            player_bits.append(ps["name"])
    if ps["hp_pct"] >= 0:
        player_bits.append(f"血量{ps['hp_pct']}%")
    if ps["resource_pct"] >= 0:
        val_suf = f"({res_value_txt})" if res_value_txt else ""
        r_type = str(ps.get("resource_type") or "unknown")
        r_pct_val = int(ps["resource_pct"])
        in_combat = state["scene_mode"] in ("combat", "dungeon_raid") and te["kind"] in ("boss", "elite", "rare", "mob")
        r_note = ""
        if r_type == "mana":
            if r_pct_val <= 25:
                r_note = " [乾魔警告/需回魔]"
        elif r_type == "rage":
            if r_pct_val == 0 and not in_combat:
                r_note = " [脫戰歸零正常]"
            elif r_pct_val >= 80:
                r_note = " [怒氣充沛可傾瀉]"
        elif r_type == "runic_power":
            if r_pct_val == 0 and not in_combat:
                r_note = " [脫戰衰減正常]"
            elif r_pct_val >= 80:
                r_note = " [高符能可洩能]"
        elif r_type == "energy":
            if r_pct_val <= 25 and in_combat:
                r_note = " [自動回復中]"
        player_bits.append(f"{res_label_zh}{r_pct_val}%{val_suf}{r_note}")
    status_zh = {
        "low_hp": "殘血警告",
        "casting": "施法中",
        "dead_ghost": "靈魂／已陣亡",
        "drinking_eating": "飲水回復",
        "mounted": "騎乘中",
        "afk_idle": "掛機待命",
    }.get(ps["status"], "")
    if status_zh:
        player_bits.append(status_zh)
    if player_bits:
        evidence.append("操作角色(主人)：" + " ".join(player_bits))

    # Pet status evidence (append onto player line when possible so visual_scene stays in top 4 items)
    if pet.get("present") and (pet.get("hp_pct", -1) >= 0 or pet.get("status") in ("low_hp", "dead")):
        pet_bits: list[str] = []
        if pet.get("hp_pct", -1) >= 0:
            pet_bits.append(f"血量{pet['hp_pct']}%")
        if pet.get("status") == "dead":
            pet_bits.append("已陣亡")
        elif pet.get("status") == "low_hp":
            pet_bits.append("殘血")
        if pet_bits:
            pet_txt = "寵物：" + " ".join(pet_bits)
            if evidence and evidence[-1].startswith("操作角色(主人)："):
                evidence[-1] = f"{evidence[-1]} ｜ {pet_txt}"
            else:
                evidence.append(pet_txt)

    # Role-aware Target of Target (ToT) / Aggro / OT detection (inverted for Tank vs DPS/Healer!)
    tot_name = str(te.get("target_of_target") or "").strip()
    is_targeting_player = bool(te.get("targeting_player"))
    is_tank_lost_aggro = bool(te.get("tank_lost_aggro"))
    if not is_targeting_player and tot_name and te["kind"] in ("boss", "elite", "rare", "mob"):
        tot_low = tot_name.lower()
        player_names = [n.lower() for n in ([ps["name"]] + [str(c.get("name") or "").strip() for c in roster]) if n]
        if any(pn == tot_low or pn in tot_low or tot_low in pn for pn in player_names):
            is_targeting_player = True
    te["targeting_player"] = is_targeting_player
    in_group_now = p_cnt >= 2 or state.get("group_mode") in ("party_5", "raid")

    if te["name"] and te["kind"] != "none":
        kind_zh = {
            "boss": "Boss",
            "elite": "精英",
            "rare": "稀有",
            "mob": "小怪",
            "friendly_npc": "友善NPC",
            "player": "其他玩家",
        }.get(te["kind"], "")
        hp_str = f" 血量{te['hp_pct']}%" if te["hp_pct"] >= 0 else ""
        label_k = f"({kind_zh})" if kind_zh else ""
        tot_str = ""
        if te["kind"] in ("boss", "elite", "rare", "mob") and in_group_now:
            if p_role_key == "tank":
                if is_tank_lost_aggro:
                    tot_str = f" ⚠️甩仇恨/隊友OT(目標打緊:{tot_name or '隊友'})"
                elif is_targeting_player:
                    tot_str = " 🛡️正扛怪中(坦克仇恨穩)"
                elif tot_name:
                    tot_str = f" → 目標:{tot_name}"
            else:
                if is_targeting_player:
                    tot_str = " ⚠️正攻擊主人(輸出/治療OT警告)"
                elif tot_name:
                    tot_str = f" → 目標:{tot_name}"
        elif tot_name:
            tot_str = f" → 目標:{tot_name}"
        evidence.append(f"目標{label_k}：{te['name']}{hp_str}{tot_str}")

    hl_clean = _sanitize_wow_role_text(state["highlight_event"], ps.get("name", ""))
    state["highlight_event"] = hl_clean
    if hl_clean:
        evidence.append(f"重點：{hl_clean}")

    visual_scene = _sanitize_wow_role_text(str(state.get("visual_scene") or ""), ps.get("name", ""))
    state["visual_scene"] = visual_scene
    if visual_scene:
        evidence.append(f"畫面所見：{visual_scene}")

    summary = _sanitize_wow_role_text(state["summary"], ps.get("name", ""))
    if not summary:
        summary = "；".join(evidence)[:200]
    elif _should_fuse_visual_scene(summary, visual_scene):
        summary = f"{summary.rstrip('。；，')}，{visual_scene}"
    state["summary"] = summary

    game_scene_mode, tension = derive_wow_pacing(state)
    state["game_scene_mode"] = game_scene_mode
    state["tension"] = tension

    # Build clean keywords
    kw_list: list[str] = ["wow", f"wow-{wow_version}"]
    if mp_state and mp_state.get("active") and int(mp_state.get("level", 0)) > 0:
        kw_list.append(f"m+{mp_state['level']}")
    if state["zone_name"]:
        kw_list.append(state["zone_name"].lower()[:32])
    if te["name"] and te["kind"] in ("boss", "elite", "rare"):
        kw_list.append(te["name"].lower()[:32])
    for k in state.get("keywords", []):
        if k not in kw_list:
            kw_list.append(k)
    kw_list = kw_list[:5]
    state["keywords"] = kw_list

    return state, evidence[:5], summary, kw_list
