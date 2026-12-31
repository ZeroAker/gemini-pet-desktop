"""Decoder lookup tables for GeminiPetBridge v3 binary pixel telemetry.

Public API: _GROUP_MODE_MAP, _RESOURCE_TYPE_MAP, _TARGET_KIND_MAP, _FLAVOR_MAP, _LOOT_QUALITY_MAP, _ROLE_MAP, _CLASS_MAP.
Invariant: Must stay 1:1 synced with wow-addon/GeminiPetBridge/GeminiPetBridge.lua.
"""
from __future__ import annotations

_GROUP_MODE_MAP = {0: "solo", 1: "party_5", 2: "raid"}
_RESOURCE_TYPE_MAP = {
    0: ("mana", "法力"),
    1: ("rage", "怒氣"),
    2: ("focus", "集中值"),
    3: ("energy", "能量"),
    4: ("runic_power", "符能"),
    5: ("resource", "資源"),
}
_TARGET_KIND_MAP = {
    0: "none",
    1: "boss",
    2: "elite",
    3: "rare",
    4: "mob",
    5: "friendly_npc",
    6: "player",
}
_FLAVOR_MAP = {1: "forever", 2: "retail", 3: "classic"}
_LOOT_QUALITY_MAP = {3: "藍裝(精良)", 4: "紫裝(史詩)", 5: "橙裝(傳說)"}
_ROLE_MAP = {
    0: ("unknown", ""),
    1: ("tank", "坦克"),
    2: ("healer", "治療"),
    3: ("damager", "輸出"),
}
_CLASS_MAP = {
    1: ("WARRIOR", "戰士"),
    2: ("PALADIN", "聖騎士"),
    3: ("HUNTER", "獵人"),
    4: ("ROGUE", "盜賊"),
    5: ("PRIEST", "牧師"),
    6: ("DEATHKNIGHT", "死亡騎士"),
    7: ("SHAMAN", "薩滿"),
    8: ("MAGE", "法師"),
    9: ("WARLOCK", "術士"),
    10: ("MONK", "武僧"),
    11: ("DRUID", "德魯伊"),
    12: ("DEMONHUNTER", "惡魔獵人"),
    13: ("EVOKER", "喚能師"),
}
