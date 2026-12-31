"""Formatters, OCR merger, delta builder, and urgent fast-trigger rules for decoded WoW bridge state.

Public API: bridge_to_party_info, bridge_to_resource_info, merge_bridge_into_ocr_texts,
            bridge_to_prompt_block, build_bridge_state_delta, detect_bridge_fast_trigger, build_bridge_instant_raw_state.
Invariant: Pure transforms over decoded bridge dicts; zero pixel or I/O operations.
"""
from __future__ import annotations

from typing import Any

def bridge_to_party_info(bridge: dict[str, Any] | None) -> dict[str, Any] | None:
    if not bridge or not bridge.get("ok"):
        return None
    return {
        "count": int(bridge.get("group_count", 0)),
        "group_mode": str(bridge.get("group_mode") or "solo"),
        "blocks": [],
        "cols": 0,
        "rows": 0,
        "confidence": "bridge",
        "source": "addon_bridge",
        "dead_count": int(bridge.get("party_dead_count", -1)),
        "low_hp_count": int(bridge.get("party_low_hp_count", -1)),
    }


def bridge_to_resource_info(bridge: dict[str, Any] | None) -> dict[str, Any] | None:
    if not bridge or not bridge.get("ok"):
        return None
    p = bridge.get("player") or {}
    pct = int(p.get("resource_pct", -1))
    if pct < 0:
        return None
    label_zh = str(p.get("resource_label_zh") or "資源")
    val_txt = str(p.get("resource_value") or "")
    val_suf = f" ({val_txt})" if val_txt else ""
    return {
        "pct": pct,
        "type": str(p.get("resource_type") or "unknown"),
        "label_zh": label_zh,
        "value_text": val_txt,
        "display": f"{label_zh} {pct}%{val_suf}",
        "source": "addon_bridge",
    }


def merge_bridge_into_ocr_texts(bridge: dict[str, Any] | None, ocr_texts: dict[str, str] | None) -> dict[str, str]:
    merged = dict(ocr_texts or {})
    if not bridge or not bridge.get("ok"):
        return merged
    if bridge.get("zone_name"):
        merged["ZONE"] = str(bridge["zone_name"])
    p = bridge.get("player") or {}
    if p.get("name"):
        merged["PLAYER"] = f"{p['name']} Lv{p.get('level', '')} HP{p.get('hp_pct', '')}%"
    t = bridge.get("target") or {}
    if t.get("exists") and t.get("name"):
        merged["TARGET"] = f"{t['name']} HP{t.get('hp_pct', '')}%"
    if t.get("target_of_target"):
        merged["TARGET_TOT"] = str(t["target_of_target"])
    mp = bridge.get("mplus") or {}
    if mp.get("active") and int(mp.get("level", 0)) > 0:
        d_part = f" 死亡{mp['deaths']}" if int(mp.get("deaths", 0)) > 0 else ""
        merged["MPLUS"] = f"M+{mp['level']} {mp.get('timer_display', '')}{d_part}".strip()
    return merged


def bridge_to_prompt_block(bridge: dict[str, Any] | None) -> str:
    """Format verified Addon Bridge telemetry as absolute ground truth for the VLM prompt."""
    if not bridge or not bridge.get("ok"):
        return ""
    p = bridge.get("player") or {}
    pet = bridge.get("pet") or {}
    t = bridge.get("target") or {}
    lines = [
        "GEMINIPETBRIDGE OFFICIAL IN-GAME API TELEMETRY (100% EXACT GROUND TRUTH — NEVER CONTRADICT THESE NUMBERS OR NAMES):"
    ]
    if bridge.get("zone_name"):
        lines.append(f"  - Zone: {bridge['zone_name']}")
    g_cnt = int(bridge.get("group_count", 0))
    g_mode = str(bridge.get("group_mode") or "solo")
    p_dead = int(bridge.get("party_dead_count", -1))
    p_low = int(bridge.get("party_low_hp_count", -1))
    extra_g = ""
    if p_dead > 0:
        extra_g += f", {p_dead} dead"
    if p_low > 0:
        extra_g += f", {p_low} low_hp(<35%)"
    lines.append(f"  - Group: {g_cnt} member(s), group_mode={g_mode}{extra_g}")
    role = str(p.get("role") or "unknown")
    role_zh = str(p.get("role_zh") or "")
    class_zh = str(p.get("class_zh") or "")
    spec_name = str(p.get("spec_name") or "")
    spec_tag = "·".join([x for x in (class_zh, spec_name) if x])
    role_tag = f" ({spec_tag}/{role_zh})" if (spec_tag and role_zh) else (f" ({spec_tag or role_zh})" if (spec_tag or role_zh) else "")
    lines.append(
        f"  - Player: name='{p.get('name', '')}'{role_tag}, role={role}, lv={p.get('level', 0)}, hp={p.get('hp_pct', -1)}%, "
        f"{p.get('resource_label_zh', '資源')}={p.get('resource_pct', -1)}% ({p.get('resource_value', '')}), "
        f"in_combat={bridge.get('in_combat', False)}, status={p.get('status', 'normal')}"
    )
    if pet.get("present"):
        lines.append(f"  - Pet: present=true, hp={pet.get('hp_pct', -1)}%, status={pet.get('status', 'normal')}")
    else:
        lines.append("  - Pet: present=false")
    if t.get("exists"):
        aggro_note = ""
        if g_cnt >= 2 and bridge.get("in_combat") and t.get("kind") in ("boss", "elite", "rare", "mob"):
            if role == "tank":
                if t.get("tank_lost_aggro"):
                    aggro_note = f", AGGRO_STATUS='TANK_LOST_AGGRO (teammate {t.get('target_of_target', '')} pulled aggro — Tank needs to taunt back!)'"
                elif t.get("targeting_player"):
                    aggro_note = ", AGGRO_STATUS='TANK_HOLDING_AGGRO_NORMAL (Player is TANK; holding boss aggro is GOOD and NORMAL — NEVER warn about OT!)'"
            else:
                if t.get("targeting_player"):
                    aggro_note = ", AGGRO_STATUS='DPS_OR_HEALER_OT_WARNING (Player is non-tank and enemy is attacking player!)'"
        lines.append(
            f"  - Target: name='{t.get('name', '')}', kind={t.get('kind', 'mob')}, hp={t.get('hp_pct', -1)}%, "
            f"target_of_target='{t.get('target_of_target', '')}', targeting_player={t.get('targeting_player', False)}{aggro_note}"
        )
    else:
        lines.append("  - Target: none")
    if bridge.get("loot_quality", 0) >= 3:
        lines.append(f"  - Recent Loot Event: {bridge.get('loot_label_zh', '')} dropped!")
    mp = bridge.get("mplus") or {}
    if mp.get("active") and int(mp.get("level", 0)) > 0:
        d_note = f", deaths={mp['deaths']}" if int(mp.get("deaths", 0)) > 0 else ""
        lines.append(
            f"  - Mythic+ Keystone (M+): +{mp['level']}, {mp.get('timer_display', '')}{d_note} "
            "(100% EXACT M+ level & timer from WoW ChallengeMode API)"
        )
    return "\n".join(lines)


def build_bridge_state_delta(
    prev_bridge: dict[str, Any] | None,
    curr_bridge: dict[str, Any] | None,
) -> str:
    """Build a concise deterministic Traditional Chinese delta string from prev -> curr WoW Bridge telemetry."""
    if not curr_bridge or not curr_bridge.get("ok") or not prev_bridge or not prev_bridge.get("ok"):
        return ""

    changes: list[str] = []
    cp = curr_bridge.get("player") or {}
    pp = prev_bridge.get("player") or {}
    ct = curr_bridge.get("target") or {}
    pt = prev_bridge.get("target") or {}

    old_zone = str(prev_bridge.get("zone_name") or "").strip()
    new_zone = str(curr_bridge.get("zone_name") or "").strip()
    if old_zone and new_zone and old_zone != new_zone:
        changes.append(f"地區切換：{old_zone} → {new_zone}")

    if cp.get("is_dead") and not pp.get("is_dead"):
        changes.append("主人剛剛陣亡")
    elif not cp.get("is_dead") and pp.get("is_dead"):
        changes.append("主人已復活")
    else:
        old_hp = int(pp.get("hp_pct", -1))
        new_hp = int(cp.get("hp_pct", -1))
        if old_hp >= 0 and new_hp >= 0 and abs(new_hp - old_hp) >= 25:
            if new_hp > old_hp and old_hp <= 45 and new_hp >= 75:
                changes.append(f"主人血量 {old_hp}% → {new_hp}%（已拉返穩）")
            elif new_hp < old_hp and new_hp <= 40:
                changes.append(f"主人血量驟降 {old_hp}% → {new_hp}%")
            else:
                changes.append(f"主人血量 {old_hp}% → {new_hp}%")

    old_tname = str(pt.get("name") or "").strip()
    new_tname = str(ct.get("name") or "").strip()
    new_tkind = str(ct.get("kind") or "")
    old_thp = int(pt.get("hp_pct", -1))
    new_thp = int(ct.get("hp_pct", -1))
    if ct.get("exists") and new_tname and new_tkind in ("boss", "elite", "rare"):
        if new_tname != old_tname:
            hp_note = f" ({new_thp}%)" if new_thp >= 0 else ""
            changes.append(f"新目標：{new_tname}{hp_note}")
        elif old_thp >= 0 and new_thp >= 0:
            if old_thp >= 20 and 0 < new_thp < 20:
                changes.append(f"{new_tname} 血量 {old_thp}% → {new_thp}%（進入斬殺期）")
            elif abs(old_thp - new_thp) >= 30:
                changes.append(f"{new_tname} 血量 {old_thp}% → {new_thp}%")

    old_combat = bool(prev_bridge.get("in_combat", False))
    new_combat = bool(curr_bridge.get("in_combat", False))
    if old_combat and not new_combat and not cp.get("is_dead"):
        changes.append("剛脫離戰鬥")

    old_pdead = int(prev_bridge.get("party_dead_count", 0) or 0)
    new_pdead = int(curr_bridge.get("party_dead_count", 0) or 0)
    if new_pdead > old_pdead and new_pdead > 0:
        changes.append(f"隊友陣亡增至 {new_pdead} 人")

    old_grp = int(prev_bridge.get("group_count", 0) or 0)
    new_grp = int(curr_bridge.get("group_count", 0) or 0)
    if old_grp <= 1 and new_grp >= 2:
        changes.append(f"加入 {new_grp} 人隊伍")

    old_loot = int(prev_bridge.get("loot_quality", 0) or 0)
    new_loot = int(curr_bridge.get("loot_quality", 0) or 0)
    if new_loot >= 3 and new_loot != old_loot and curr_bridge.get("loot_label_zh"):
        changes.append(f"剛剛掉落 {curr_bridge['loot_label_zh']}")

    if not changes:
        return ""
    return "；".join(changes)[:180]


def detect_bridge_fast_trigger(
    prev_bridge: dict[str, Any] | None,
    curr_bridge: dict[str, Any] | None,
    *,
    ot_min_group: int = 3,
) -> tuple[str, str, bool] | None:
    """Detect high-value real-time WoW events in 0.05ms from bridge state deltas for Stage 1 fast-path.

    Returns (event_type, reason, bypass_cooldown) or None.
    """
    if not curr_bridge or not curr_bridge.get("ok"):
        return None
    cp = curr_bridge.get("player") or {}
    ct = curr_bridge.get("target") or {}
    pp = (prev_bridge or {}).get("player") or {}
    pt = (prev_bridge or {}).get("target") or {}
    g_cnt = int(curr_bridge.get("group_count", 0))
    role = str(cp.get("role") or "unknown")

    # 1. Player died / ghost -> HIGHEST PRIORITY: BYPASSES COOLDOWN IMMEDIATELY!
    if cp.get("is_dead") and not pp.get("is_dead"):
        return ("player_death", "主人剛剛角色陣亡／靈魂狀態！", True)

    # 2. Role-aware Aggro / OT detection (strict anti-spam: requires known role, party >= ot_min_group, meaningful mob, and real threat!)
    t_kind = str(ct.get("kind") or "")
    cur_hp = int(cp.get("hp_pct", -1))
    min_grp = max(2, min(40, int(ot_min_group)))
    if g_cnt >= min_grp and curr_bridge.get("in_combat") and ct.get("exists") and t_kind in ("boss", "elite", "rare"):
        tname = ct.get("name") or "目標"
        if role == "tank":
            # Tank inverted logic: losing aggro on a boss/elite/rare to a teammate IS the emergency!
            if ct.get("tank_lost_aggro") and not pt.get("tank_lost_aggro"):
                tot_n = ct.get("target_of_target") or "隊友"
                return ("tank_lost_aggro", f"甩仇恨／隊友 OT：{tname} 轉頭打 {tot_n}，坦克快拉返住！", False)
        elif role == "healer":
            # Healer getting targeted by a boss/elite/rare is genuinely dangerous
            if ct.get("targeting_player") and not pt.get("targeting_player"):
                return ("ot_aggro", f"補師 OT 警告：{tname} 轉頭攻擊主人！", False)
        elif role == "dps":
            # DPS only warns on bosses or when HP has actually dropped (<= 75%) on elite/rare
            if ct.get("targeting_player") and not pt.get("targeting_player"):
                if t_kind == "boss" or (0 < cur_hp <= 75):
                    return ("ot_aggro", f"OT 警告：{tname} 轉頭攻擊主人！", False)

    # 3. Player dropped into low HP danger (<= 30%)
    prev_hp = int(pp.get("hp_pct", 100)) if prev_bridge else 100
    if 0 < cur_hp <= 30 and prev_hp > 35:
        return ("low_hp", f"殘血警告（血量 {cur_hp}%）", False)

    # 4. Engaged a new Boss or Rare mob
    if (
        ct.get("exists")
        and ct.get("kind") in ("boss", "rare")
        and curr_bridge.get("in_combat")
        and (ct.get("name") != pt.get("name") or not (prev_bridge or {}).get("in_combat"))
    ):
        tname = ct.get("name") or ("Boss" if ct.get("kind") == "boss" else "稀有怪")
        return ("boss_engage", f"開戰 {tname}", False)

    # 5. Epic / Legendary loot drop
    cur_loot = int(curr_bridge.get("loot_quality", 0))
    prev_loot = int((prev_bridge or {}).get("loot_quality", 0))
    if cur_loot >= 4 and cur_loot != prev_loot:
        return ("loot_roll", f"獲得{curr_bridge.get('loot_label_zh', '高品裝備')}", False)

    # 6. Teammate died in party/raid
    cur_dead = int(curr_bridge.get("party_dead_count", -1))
    prev_dead = int((prev_bridge or {}).get("party_dead_count", -1))
    if cur_dead > 0 and prev_dead >= 0 and cur_dead > prev_dead:
        return ("party_death", f"隊友陣亡（累計 {cur_dead} 人倒地）", False)

    # 7. Zone transition
    cur_zone = str(curr_bridge.get("zone_name") or "").strip()
    prev_zone = str((prev_bridge or {}).get("zone_name") or "").strip()
    if cur_zone and prev_zone and cur_zone != prev_zone:
        return ("zone_change", f"切換區域：{cur_zone}", False)

    return None


def build_bridge_instant_raw_state(
    bridge: dict[str, Any],
    event_type: str,
    reason: str,
) -> dict[str, Any]:
    """Synthesize a high-signal WoW state + summary directly from Bridge telemetry in <1ms (0 VLM latency!)."""
    p = bridge.get("player") or {}
    t = bridge.get("target") or {}
    zone = str(bridge.get("zone_name") or "").strip()
    g_cnt = int(bridge.get("group_count", 0))
    in_combat = bool(bridge.get("in_combat", False))
    p_name = str(p.get("name") or "主人").strip()
    class_zh = str(p.get("class_zh") or "").strip()
    spec_name = str(p.get("spec_name") or "").strip()
    role_zh = str(p.get("role_zh") or "").strip()
    hp_pct = int(p.get("hp_pct", -1))
    res_pct = int(p.get("resource_pct", -1))
    res_zh = str(p.get("resource_label_zh") or "資源").strip()
    t_name = str(t.get("name") or "").strip()
    t_hp = int(t.get("hp_pct", -1))
    tot_name = str(t.get("target_of_target") or "").strip()

    spec_join = "·".join([x for x in (class_zh, spec_name) if x])
    role_tag = f"（{spec_join}/{role_zh}）" if (spec_join and role_zh) else (f"（{spec_join or role_zh}）" if (spec_join or role_zh) else "")
    zone_tag = f"喺【{zone}】" if zone else ""
    group_tag = f"{g_cnt}人團隊" if g_cnt > 5 else (f"{g_cnt}人隊伍" if g_cnt >= 2 else "單人")
    tgt_tag = f"，目標【{t_name}】" + (f"({t_hp}%)" if t_hp >= 0 else "") if (t.get("exists") and t_name) else ""

    scene_mode = "dead_ghost" if p.get("is_dead") else ("dungeon_raid" if (in_combat and g_cnt >= 2) else ("combat" if in_combat else "open_world_travel"))
    mood_hint = "caring"
    summary = reason
    highlight = reason

    if event_type == "player_death":
        scene_mode = "dead_ghost"
        mood_hint = "caring"
        highlight = "主人角色陣亡"
        summary = f"主人「{p_name}」{role_tag}{zone_tag}（{group_tag}）啱啱角色陣亡變咗靈魂{tgt_tag}！"
    elif event_type == "tank_lost_aggro":
        mood_hint = "excited"
        tot_label = f"隊友「{tot_name}」" if (tot_name and tot_name != "隊友") else "隊友"
        highlight = f"甩仇恨／隊友OT（{tot_name or '隊友'}）"
        summary = f"甩仇恨／隊友OT！主人係坦克{role_tag}{zone_tag}（{group_tag}），但敵人【{t_name or 'Boss'}】轉頭打緊{tot_label}，要快啲嘲諷拉返住！"
    elif event_type == "ot_aggro":
        mood_hint = "excited"
        highlight = f"輸出/治療 OT 警告（{t_name or '敵人'}）"
        hp_part = f"（現時血量 {hp_pct}%）" if hp_pct >= 0 else ""
        summary = f"OT 警告！主人{role_tag}{zone_tag}（{group_tag}）戰鬥中，敵人【{t_name or '目標'}】轉頭攻擊主人{hp_part}！"
    elif event_type == "low_hp":
        mood_hint = "caring"
        highlight = f"主人殘血警告（{hp_pct}%）"
        res_part = f"、{res_zh} {res_pct}%" if res_pct >= 0 else ""
        summary = f"殘血警告！主人「{p_name}」{role_tag}{zone_tag}（{group_tag}）血量跌到 {hp_pct}%{res_part}{tgt_tag}！"
    elif event_type == "boss_engage":
        mood_hint = "excited"
        highlight = f"開戰 {t_name or 'Boss'}"
        summary = f"開戰啦！主人{role_tag}同{group_tag}{zone_tag}正式開打【{t_name or 'Boss'}】！"
    elif event_type == "loot_roll":
        mood_hint = "happy"
        loot_zh = str(bridge.get("loot_label_zh") or "高品裝備")
        highlight = f"掉落{loot_zh}"
        summary = f"出好嘢啦！主人{zone_tag}（{group_tag}）掉落咗{loot_zh}！"
    elif event_type == "party_death":
        mood_hint = "caring"
        p_dead = int(bridge.get("party_dead_count", 1))
        highlight = f"隊友陣亡（累計 {p_dead} 人）"
        summary = f"隊友倒地！主人{zone_tag}（{group_tag}）戰鬥中已經有 {p_dead} 位隊友陣亡{tgt_tag}！"
    elif event_type == "zone_change":
        scene_mode = "open_world_travel"
        mood_hint = "curious"
        highlight = f"前往 {zone}"
        summary = f"主人「{p_name}」{role_tag}啱啱切換去咗新區域【{zone}】（{group_tag}）！"

    return {
        "scene_mode": scene_mode,
        "zone_name": zone,
        "group_mode": str(bridge.get("group_mode") or "solo"),
        "highlight_event": highlight,
        "summary": summary[:220],
        "mood_hint": mood_hint,
        "should_react": True,
        "keywords": [event_type],
    }
