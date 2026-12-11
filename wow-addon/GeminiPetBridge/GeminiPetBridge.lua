-- GeminiPetBridge v1.0.0
-- 100% read-only WoW UI telemetry bridge for Gemini Pet Desktop.
-- Compatible with BOTH WoW Classic Era / Forever (1.15.x) AND WoW Retail (12.0+ Midnight Secret Values).
-- Draws an ultra-compact (~196x16 physical px) pixel strip at the top-left corner (TOOLTIP strata)
-- containing binary telemetry + UTF-8 names/zone + native StatusBars for Retail 12.0 secret values.

local ADDON_NAME = "GeminiPetBridge"

local CELL_PX = 4           -- Each logical RGB data cell is 4x4 physical pixels (DPI & scale immune)
local ROW0_CELLS = 8        -- Cells 0..7: Magic + Flags + Numeric Telemetry + XOR Checksum
local ROW1_MAX_BYTES = 144  -- 48 RGB cells (192px) for UTF-8: zone\tplayer\ttarget\ttot
local ROW1_CELLS = 49       -- 48 payload cells + 1 checksum cell
local BAR_W_PX = 100        -- Native StatusBar width (1px == 1% on pure black backdrop)
local BAR_H_PX = 2          -- Native StatusBar height
local UPDATE_INTERVAL = 0.25 -- 4 Hz lightweight refresh

-- Safe check for Retail 12.0+ Secret Values API (does not exist on Classic Era 1.15)
local function isSecret(v)
    if type(issecretvalue) == "function" then
        local ok, res = pcall(issecretvalue, v)
        return ok and res == true
    end
    return false
end

local function safeNum(v, fallback)
    if v == nil or isSecret(v) or type(v) ~= "number" then
        return fallback
    end
    return v
end

local function safeStr(v)
    if v == nil or isSecret(v) or type(v) ~= "string" then
        return ""
    end
    return v
end

local function safeBool(v)
    if v == nil or isSecret(v) then
        return false
    end
    return v == true or v == 1
end

local function bxor(a, b)
    if bit and bit.bxor then
        return bit.bxor(a, b)
    end
    local r, p = 0, 1
    while a > 0 or b > 0 do
        local aa, bb = a % 2, b % 2
        if aa ~= bb then r = r + p end
        a = math.floor(a / 2)
        b = math.floor(b / 2)
        p = p * 2
    end
    return r
end

local function getPhysicalPixelUnit()
    local screenH = 1080
    if type(GetPhysicalScreenSize) == "function" then
        local ok, _, sh = pcall(GetPhysicalScreenSize)
        if ok and type(sh) == "number" and sh > 0 then
            screenH = sh
        end
    end
    local uiScale = (UIParent and UIParent.GetEffectiveScale) and UIParent:GetEffectiveScale() or 1.0
    if not uiScale or uiScale <= 0 then
        uiScale = 1.0
    end
    return (768.0 / screenH) / uiScale
end

local function setCellRGB(tex, r, g, b)
    tex:SetColorTexture(
        math.max(0, math.min(255, math.floor(r or 0))) / 255.0,
        math.max(0, math.min(255, math.floor(g or 0))) / 255.0,
        math.max(0, math.min(255, math.floor(b or 0))) / 255.0,
        1.0
    )
end

-- Create top-left root container (TOOLTIP strata so World Map never hides it)
local root = CreateFrame("Frame", "GeminiPetBridgeFrame", UIParent)
root:SetFrameStrata("TOOLTIP")
root:SetFrameLevel(9999)
root:SetClampedToScreen(true)
root:EnableMouse(false)

local bg = root:CreateTexture(nil, "BACKGROUND")
bg:SetAllPoints(root)
bg:SetColorTexture(0, 0, 0, 1)

local row0 = {}
for i = 0, ROW0_CELLS - 1 do
    local t = root:CreateTexture(nil, "OVERLAY")
    row0[i] = t
end

local row1 = {}
for i = 0, ROW1_CELLS - 1 do
    local t = root:CreateTexture(nil, "OVERLAY")
    row1[i] = t
end

-- 4 Native Blizzard StatusBars (100% Retail 12.0 Secret-Value compliant — zero Lua math on secrets!)
local function createNativeBar(r, g, b)
    local bar = CreateFrame("StatusBar", nil, root)
    bar:SetStatusBarTexture("Interface\\Buttons\\WHITE8X8")
    bar:SetStatusBarColor(r, g, b, 1)
    bar:SetMinMaxValues(0, 100)
    bar:SetValue(0)
    local barBg = bar:CreateTexture(nil, "BACKGROUND")
    barBg:SetAllPoints(bar)
    barBg:SetColorTexture(0, 0, 0, 1)
    return bar
end

local barPlayerHP  = createNativeBar(0.0, 1.0, 0.0)   -- Green
local barPlayerRes = createNativeBar(0.0, 0.55, 1.0)  -- Blue
local barTargetHP  = createNativeBar(1.0, 0.15, 0.15) -- Red
local barPetHP     = createNativeBar(1.0, 0.86, 0.0)  -- Yellow

local function layoutBridge()
    local px = getPhysicalPixelUnit()
    local cell = CELL_PX * px
    local totalW = math.max(ROW1_CELLS * CELL_PX, BAR_W_PX) * px
    local totalH = (CELL_PX * 2 + BAR_H_PX * 4) * px

    root:ClearAllPoints()
    root:SetPoint("TOPLEFT", UIParent, "TOPLEFT", 0, 0)
    root:SetSize(totalW, totalH)

    for i = 0, ROW0_CELLS - 1 do
        local t = row0[i]
        t:ClearAllPoints()
        t:SetPoint("TOPLEFT", root, "TOPLEFT", i * cell, 0)
        t:SetSize(cell, cell)
    end

    for i = 0, ROW1_CELLS - 1 do
        local t = row1[i]
        t:ClearAllPoints()
        t:SetPoint("TOPLEFT", root, "TOPLEFT", i * cell, -cell)
        t:SetSize(cell, cell)
    end

    local bars = { barPlayerHP, barPlayerRes, barTargetHP, barPetHP }
    local barYStart = CELL_PX * 2 * px
    for idx, bar in ipairs(bars) do
        bar:ClearAllPoints()
        bar:SetPoint("TOPLEFT", root, "TOPLEFT", 0, -(barYStart + (idx - 1) * BAR_H_PX * px))
        bar:SetSize(BAR_W_PX * px, BAR_H_PX * px)
    end
end

-- Map WoW Enum.PowerType to compact 0..5 code
local function getResourceTypeCode()
    local pType = safeNum(UnitPowerType("player"), 0)
    if pType == 0 then return 0 end -- Mana
    if pType == 1 then return 1 end -- Rage
    if pType == 2 then return 2 end -- Focus
    if pType == 3 then return 3 end -- Energy
    if pType == 6 then return 4 end -- Runic Power
    return 5                        -- Other (Insanity/Fury/Maelstrom/etc.)
end

local function getTargetKindCode()
    if not safeBool(UnitExists("target")) then
        return 0 -- none
    end
    if safeBool(UnitIsPlayer("target")) then
        return 6 -- player
    end
    if not safeBool(UnitCanAttack("player", "target")) then
        return 5 -- friendly_npc
    end
    local cls = safeStr(UnitClassification("target"))
    if cls == "worldboss" then return 1 end
    local lvl = safeNum(UnitLevel("target"), 0)
    if lvl == -1 then return 1 end -- Skull boss
    if cls == "elite" or cls == "rareelite" then return 2 end
    if cls == "rare" then return 3 end
    return 4 -- mob
end

local function updateNativeStatusBar(bar, curVal, maxVal, existsFlag)
    if not existsFlag then
        bar:SetMinMaxValues(0, 100)
        bar:SetValue(0)
        return
    end
    -- Passing raw curVal/maxVal directly into SetMinMaxValues/SetValue is Retail 12.0 Secret-Value compliant!
    local ok = pcall(function()
        bar:SetMinMaxValues(0, maxVal)
        bar:SetValue(curVal)
    end)
    if not ok then
        bar:SetMinMaxValues(0, 100)
        bar:SetValue(0)
    end
end

local function computeSafePct(curVal, maxVal)
    if isSecret(curVal) or isSecret(maxVal) then
        return 255 -- Sentinel: Secret Value -> decoder reads native StatusBar instead!
    end
    if type(curVal) ~= "number" or type(maxVal) ~= "number" or maxVal <= 0 then
        return 0
    end
    return math.max(0, math.min(100, math.floor((curVal * 100.0 / maxVal) + 0.5)))
end

local function getWowFlavorCode()
    if WOW_PROJECT_ID == WOW_PROJECT_CLASSIC then
        return 1 -- Classic Era / Forever
    elseif WOW_PROJECT_ID == WOW_PROJECT_MAINLINE then
        return 2 -- Retail
    end
    return 3 -- TBC / Wrath / Cata / MoP Classic
end

-- Track rare/epic/legendary loot drops for 8 seconds
local lastLootQuality = 0
local lastLootExpire = 0

local function onLootMessage(msg)
    if isSecret(msg) or type(msg) ~= "string" then return end
    -- Classic & Retail item link hex colors:
    -- |cff0070dd = Rare (3), |cffa335ee = Epic (4), |cffff8000 = Legendary (5)
    local q = 0
    local low = string.lower(msg)
    if string.find(low, "|cffff8000", 1, true) then
        q = 5
    elseif string.find(low, "|cffa335ee", 1, true) then
        q = 4
    elseif string.find(low, "|cff0070dd", 1, true) then
        q = 3
    end
    if q > 0 then
        lastLootQuality = q
        lastLootExpire = GetTime() + 8.0
    end
end

local heartbeat = 0

local function updateBridge()
    heartbeat = (heartbeat + 1) % 256
    if lastLootQuality > 0 and GetTime() > lastLootExpire then
        lastLootQuality = 0
    end

    -- 1. Player & Pet & Target existence / status
    local inCombat   = safeBool(UnitAffectingCombat("player"))
    local isDead     = safeBool(UnitIsDeadOrGhost("player"))
    local isMounted  = safeBool(IsMounted())
    local isAfk      = safeBool(UnitIsAFK("player"))
    local castName = (type(UnitCastingInfo) == "function") and safeStr(UnitCastingInfo("player")) or ""
    local chanName = (type(UnitChannelInfo) == "function") and safeStr(UnitChannelInfo("player")) or ""
    local isCasting  = castName ~= "" or chanName ~= ""
    local petExists  = safeBool(UnitExists("pet"))
    local tgtExists  = safeBool(UnitExists("target"))
    local tgtKind    = getTargetKindCode()

    -- OT / Aggro check (hostile target targeting player)
    local isOtPlayer = false
    if tgtExists and tgtKind >= 1 and tgtKind <= 4 then
        local okTot, totIsMe = pcall(UnitIsUnit, "targettarget", "player")
        if okTot and safeBool(totIsMe) then
            isOtPlayer = true
        else
            local okThr, thr = pcall(UnitThreatSituation, "player", "target")
            if okThr and safeNum(thr, 0) == 3 then
                isOtPlayer = true
            end
        end
    end

    -- 2. Group count & mode (always non-secret even in Retail 12.0!)
    local isRaid = safeBool(IsInRaid())
    local isGroup = safeBool(IsInGroup())
    local rawMembers = safeNum(GetNumGroupMembers(), 0)
    local groupMode = 0 -- 0=solo, 1=party_5, 2=raid
    local groupCount = 0
    if isRaid then
        groupCount = math.max(0, math.min(40, rawMembers))
        groupMode = (groupCount > 5) and 2 or ((groupCount >= 2) and 1 or 0)
    elseif isGroup then
        groupCount = math.max(0, math.min(40, rawMembers))
        groupMode = (groupCount > 5) and 2 or ((groupCount >= 2) and 1 or 0)
    else
        groupCount = 0
        groupMode = 0
    end

    -- Count dead / low-HP teammates (gracefully returns 255 if Secret Values in Retail 12.0)
    local partyDead = 0
    local partyLow = 0
    local partySecret = false
    if groupCount >= 2 then
        local prefix = isRaid and "raid" or "party"
        local maxLoop = isRaid and groupCount or (groupCount - 1)
        for i = 1, maxLoop do
            local unit = prefix .. i
            if safeBool(UnitExists(unit)) then
                if safeBool(UnitIsDeadOrGhost(unit)) then
                    partyDead = partyDead + 1
                else
                    local uh = UnitHealth(unit)
                    local um = UnitHealthMax(unit)
                    if isSecret(uh) or isSecret(um) then
                        partySecret = true
                    elseif type(uh) == "number" and type(um) == "number" and um > 0 then
                        if (uh / um) <= 0.35 then
                            partyLow = partyLow + 1
                        end
                    end
                end
            end
        end
    end
    if partySecret then
        partyDead = 255
        partyLow = 255
    end

    -- 3. Health & Resource raw values (update native StatusBars unconditionally for Retail 12.0!)
    local pHP, pHPMax = UnitHealth("player"), UnitHealthMax("player")
    local pPow, pPowMax = UnitPower("player"), UnitPowerMax("player")
    local tHP, tHPMax = 0, 100
    if tgtExists then
        tHP, tHPMax = UnitHealth("target"), UnitHealthMax("target")
    end
    local petHP, petHPMax = 0, 100
    if petExists then
        petHP, petHPMax = UnitHealth("pet"), UnitHealthMax("pet")
    end

    updateNativeStatusBar(barPlayerHP, pHP, pHPMax, true)
    updateNativeStatusBar(barPlayerRes, pPow, pPowMax, true)
    updateNativeStatusBar(barTargetHP, tHP, tHPMax, tgtExists)
    updateNativeStatusBar(barPetHP, petHP, petHPMax, petExists)

    local pHpPct   = computeSafePct(pHP, pHPMax)
    local pResPct  = computeSafePct(pPow, pPowMax)
    local tHpPct   = tgtExists and computeSafePct(tHP, tHPMax) or 254
    local petHpPct = petExists and computeSafePct(petHP, petHPMax) or 254

    local resValHi, resValLo = 255, 255
    if not isSecret(pPow) and type(pPow) == "number" and pPow >= 0 then
        local clamped = math.min(65023, math.floor(pPow))
        resValHi = math.floor(clamped / 256)
        resValLo = clamped % 256
    end

    -- 4. Pack UTF-8 strings: zone\tplayer\ttarget\ttot (max 144 bytes)
    local zoneName = safeStr(GetMinimapZoneText())
    if zoneName == "" then zoneName = safeStr(GetZoneText()) end
    local playerName = safeStr(UnitName("player"))
    local targetName = tgtExists and safeStr(UnitName("target")) or ""
    local totName = (tgtExists and safeBool(UnitExists("targettarget"))) and safeStr(UnitName("targettarget")) or ""

    local payload = zoneName .. "\t" .. playerName .. "\t" .. targetName .. "\t" .. totName
    if #payload > ROW1_MAX_BYTES then
        -- Trim cleanly without breaking UTF-8 leading byte boundaries
        local cut = ROW1_MAX_BYTES
        while cut > 0 do
            local b = string.byte(payload, cut + 1)
            if not b or b < 128 or b >= 192 then
                break
            end
            cut = cut - 1
        end
        payload = string.sub(payload, 1, cut)
    end
    local utf8Len = #payload

    -- 5. Encode Row 0 cells (Magic + Flags + Telemetry + Checksum)
    local flags1 = (inCombat and 1 or 0)
        + (isDead and 2 or 0)
        + (isMounted and 4 or 0)
        + (isAfk and 8 or 0)
        + (isCasting and 16 or 0)
        + (petExists and 32 or 0)
        + (tgtExists and 64 or 0)
        + (isOtPlayer and 128 or 0)

    local resType = getResourceTypeCode()
    local flags2 = (groupMode % 4)
        + ((resType % 8) * 4)
        + ((tgtKind % 8) * 32)

    local pLevel = math.max(0, math.min(255, safeNum(UnitLevel("player"), 0)))
    local flavor = getWowFlavorCode()

    local c2r, c2g, c2b = 1, flags1, flags2
    local c3r, c3g, c3b = groupCount, pHpPct, pResPct
    local c4r, c4g, c4b = petHpPct, tHpPct, math.min(255, partyDead)
    local c5r, c5g, c5b = math.min(255, partyLow), pLevel, lastLootQuality
    local c6r, c6g, c6b = resValHi, resValLo, utf8Len
    local c7r, c7g      = flavor, heartbeat

    local crc0 = 0
    local headerBytes = {
        c2r, c2g, c2b,
        c3r, c3g, c3b,
        c4r, c4g, c4b,
        c5r, c5g, c5b,
        c6r, c6g, c6b,
        c7r, c7g,
    }
    for _, v in ipairs(headerBytes) do
        crc0 = bxor(crc0, v)
    end

    setCellRGB(row0[0], 255, 0, 255)    -- Magic A (Magenta)
    setCellRGB(row0[1], 0, 255, 255)    -- Magic B (Cyan)
    setCellRGB(row0[2], c2r, c2g, c2b)
    setCellRGB(row0[3], c3r, c3g, c3b)
    setCellRGB(row0[4], c4r, c4g, c4b)
    setCellRGB(row0[5], c5r, c5g, c5b)
    setCellRGB(row0[6], c6r, c6g, c6b)
    setCellRGB(row0[7], c7r, c7g, crc0)

    -- 6. Encode Row 1 UTF-8 payload + checksum cell
    local uXor, uSum = 0, 0
    for i = 0, 47 do
        local idx = i * 3
        local b1 = (idx + 1 <= utf8Len) and string.byte(payload, idx + 1) or 0
        local b2 = (idx + 2 <= utf8Len) and string.byte(payload, idx + 2) or 0
        local b3 = (idx + 3 <= utf8Len) and string.byte(payload, idx + 3) or 0
        if idx + 1 <= utf8Len then uXor = bxor(uXor, b1); uSum = (uSum + b1) % 256 end
        if idx + 2 <= utf8Len then uXor = bxor(uXor, b2); uSum = (uSum + b2) % 256 end
        if idx + 3 <= utf8Len then uXor = bxor(uXor, b3); uSum = (uSum + b3) % 256 end
        setCellRGB(row1[i], b1, b2, b3)
    end
    setCellRGB(row1[48], uXor, uSum, utf8Len)
end

-- Event & throttled OnUpdate driver
local elapsedAcc = 0
root:RegisterEvent("PLAYER_ENTERING_WORLD")
root:RegisterEvent("UI_SCALE_CHANGED")
root:RegisterEvent("DISPLAY_SIZE_CHANGED")
root:RegisterEvent("GROUP_ROSTER_UPDATE")
root:RegisterEvent("PLAYER_TARGET_CHANGED")
root:RegisterEvent("CHAT_MSG_LOOT")

root:SetScript("OnEvent", function(_, event, arg1)
    if event == "PLAYER_ENTERING_WORLD" or event == "UI_SCALE_CHANGED" or event == "DISPLAY_SIZE_CHANGED" then
        layoutBridge()
        updateBridge()
    elseif event == "CHAT_MSG_LOOT" then
        onLootMessage(arg1)
        updateBridge()
    else
        updateBridge()
    end
end)

root:SetScript("OnUpdate", function(_, elapsed)
    elapsedAcc = elapsedAcc + elapsed
    if elapsedAcc >= UPDATE_INTERVAL then
        elapsedAcc = 0
        updateBridge()
    end
end)

-- Optional slash command to check status (/gpb)
SLASH_GEMINIPETBRIDGE1 = "/gpb"
SlashCmdList["GEMINIPETBRIDGE"] = function()
    layoutBridge()
    updateBridge()
    DEFAULT_CHAT_FRAME:AddMessage("|cff4bd7f5[GeminiPetBridge]|r Active at top-left (Classic Era + Retail 12.0 safe).")
end
