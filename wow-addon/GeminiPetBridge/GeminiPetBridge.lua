-- GeminiPetBridge v3.0.0
-- 100% read-only WoW UI telemetry bridge for Gemini Pet Desktop.
-- Compatible with BOTH WoW Classic Era / Forever (1.15.x / 16001) AND WoW Retail (12.0+ Midnight Secret Values).
-- Protocol v3 uses PURE BINARY (0 or 255 per R/G/B channel) cells so it is 100% IMMUNE to
-- WoW Gamma, Brightness, Contrast, Windows Night Light, HDR, ICC color profiles, and GPU drivers!
-- Includes native Mythic+ (M+) Keystone Level, Remaining/Overtime Timer, and Death Count.
-- Footprint: 200x32 physical pixels at top-left corner (TOOLTIP strata).

local ADDON_NAME = "GeminiPetBridge"

local CELL_PX = 4            -- Each logical RGB data cell is 4x4 physical pixels
local ROW_CELLS = 50         -- 50 cells per row = 200 physical px wide
local ROW0_DATA_CELLS = 48   -- Cells 2..49 = 144 bits = 18 header bytes (pure 0/255 binary)
local UTF8_ROWS = 5          -- Rows 1..5: 5 * 50 = 250 cells = 750 bits = 93 bytes (84 UTF-8 + 4 M+ binary + 3 checksum)
local UTF8_MAX_BYTES = 84    -- Max UTF-8 bytes for zone\tplayer\ttarget\ttot\tspec
local BAR_W_PX = 100         -- Native StatusBar width (1px == 1% on pure black backdrop)
local BAR_H_PX = 2           -- Native StatusBar height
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

local function setCellBitRGB(tex, b0, b1, b2)
    tex:SetColorTexture(
        b0 and 1.0 or 0.0,
        b1 and 1.0 or 0.0,
        b2 and 1.0 or 0.0,
        1.0
    )
end

-- Pack an array of bytes (1-indexed, values 0..255) into pure 0/255 binary RGB cells (3 bits per cell, LSB first)
local function writeBinaryBytes(cells, startCellIdx, bytesArr, byteCount)
    local totalBits = byteCount * 8
    local numCells = math.floor((totalBits + 2) / 3)
    for ci = 0, numCells - 1 do
        local bitBase = ci * 3
        local bits = { false, false, false }
        for ch = 0, 2 do
            local bi = bitBase + ch
            if bi < totalBits then
                local byteIdx = math.floor(bi / 8) + 1
                local bitPos = bi % 8
                local val = bytesArr[byteIdx] or 0
                local shifted = math.floor(val / (2 ^ bitPos))
                bits[ch + 1] = (shifted % 2) == 1
            end
        end
        setCellBitRGB(cells[startCellIdx + ci], bits[1], bits[2], bits[3])
    end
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
for i = 0, ROW_CELLS - 1 do
    local t = root:CreateTexture(nil, "OVERLAY")
    row0[i] = t
end

local utf8Cells = {}
for i = 0, (UTF8_ROWS * ROW_CELLS) - 1 do
    local t = root:CreateTexture(nil, "OVERLAY")
    utf8Cells[i] = t
end

-- 4 Native Blizzard StatusBars (100% Retail 12.0 & Forever 16001 Secret-Value compliant!)
local function createNativeBar(r, g, b)
    local bar = CreateFrame("StatusBar", nil, root)
    bar:SetFrameStrata("TOOLTIP")
    bar:SetFrameLevel(9999)
    bar:SetStatusBarTexture("Interface\\Buttons\\WHITE8X8")
    bar:SetStatusBarColor(r, g, b, 1)
    bar:SetMinMaxValues(0, 100)
    bar:SetValue(0)
    local barBg = bar:CreateTexture(nil, "BACKGROUND")
    barBg:SetAllPoints(bar)
    barBg:SetColorTexture(0, 0, 0, 1)
    return bar
end

local barPlayerHP  = createNativeBar(0.0, 1.0, 0.0) -- Pure Green
local barPlayerRes = createNativeBar(0.0, 0.0, 1.0) -- Pure Blue
local barTargetHP  = createNativeBar(1.0, 0.0, 0.0) -- Pure Red
local barPetHP     = createNativeBar(1.0, 1.0, 0.0) -- Pure Yellow

local function layoutBridge()
    local px = getPhysicalPixelUnit()
    local cell = CELL_PX * px
    local totalW = math.max(ROW_CELLS * CELL_PX, BAR_W_PX) * px
    local totalH = (CELL_PX * (1 + UTF8_ROWS) + BAR_H_PX * 4) * px

    root:ClearAllPoints()
    root:SetPoint("TOPLEFT", UIParent, "TOPLEFT", 0, 0)
    root:SetSize(totalW, totalH)

    for i = 0, ROW_CELLS - 1 do
        local t = row0[i]
        t:ClearAllPoints()
        t:SetPoint("TOPLEFT", root, "TOPLEFT", i * cell, 0)
        t:SetSize(cell, cell)
    end

    for idx = 0, (UTF8_ROWS * ROW_CELLS) - 1 do
        local r = math.floor(idx / ROW_CELLS) + 1
        local c = idx % ROW_CELLS
        local t = utf8Cells[idx]
        t:ClearAllPoints()
        t:SetPoint("TOPLEFT", root, "TOPLEFT", c * cell, -r * cell)
        t:SetSize(cell, cell)
    end

    local bars = { barPlayerHP, barPlayerRes, barTargetHP, barPetHP }
    local barYStart = CELL_PX * (1 + UTF8_ROWS) * px
    for idx, bar in ipairs(bars) do
        bar:ClearAllPoints()
        bar:SetPoint("TOPLEFT", root, "TOPLEFT", 0, -(barYStart + (idx - 1) * BAR_H_PX * px))
        bar:SetSize(BAR_W_PX * px, BAR_H_PX * px)
    end
end

-- Map WoW classFile to compact 1..13 code
local CLASS_CODE_MAP = {
    WARRIOR = 1,
    PALADIN = 2,
    HUNTER = 3,
    ROGUE = 4,
    PRIEST = 5,
    DEATHKNIGHT = 6,
    SHAMAN = 7,
    MAGE = 8,
    WARLOCK = 9,
    MONK = 10,
    DRUID = 11,
    DEMONHUNTER = 12,
    EVOKER = 13,
}

-- Optional manual role override via /gpb role tank|heal|dps|auto (useful for Classic hybrid specs)
local manualRoleOverride = 0 -- 0=auto, 1=TANK, 2=HEALER, 3=DAMAGER

local function roleStrToCode(r)
    if r == "TANK" then return 1 end
    if r == "HEALER" then return 2 end
    if r == "DAMAGER" then return 3 end
    return 0
end

local function getPlayerClassRoleSpec()
    local _, classFile = UnitClass("player")
    local classCode = CLASS_CODE_MAP[safeStr(classFile)] or 0
    local roleCode = 0
    local specName = ""

    -- 1. Retail / MoP+ modern Specialization API (100% non-secret even in Retail 12.0!)
    if type(GetSpecialization) == "function" and type(GetSpecializationInfo) == "function" then
        local okIdx, specIdx = pcall(GetSpecialization)
        if okIdx and type(specIdx) == "number" and specIdx >= 1 then
            local okInfo, _, sName, _, _, sRole = pcall(GetSpecializationInfo, specIdx)
            if okInfo then
                specName = safeStr(sName)
                roleCode = roleStrToCode(safeStr(sRole))
            end
        end
    end

    -- 2. Group assigned role fallback (works in both Retail & Classic LFG/Raid)
    if roleCode == 0 and type(UnitGroupRolesAssigned) == "function" then
        local okRole, gRole = pcall(UnitGroupRolesAssigned, "player")
        if okRole then
            roleCode = roleStrToCode(safeStr(gRole))
        end
    end

    -- 3. Classic Era / Forever / TBC fallback: dominant talent tab + stance/form
    if (roleCode == 0 or specName == "") and type(GetTalentTabInfo) == "function" then
        local bestTab, bestPts, bestName = 0, -1, ""
        for tab = 1, 3 do
            local okTab, tName, _, pts = pcall(GetTalentTabInfo, tab)
            if okTab and type(pts) == "number" and pts > bestPts then
                bestPts = pts
                bestTab = tab
                bestName = safeStr(tName)
            end
        end
        if specName == "" and bestPts > 0 and bestName ~= "" then
            specName = bestName
        end
        if roleCode == 0 then
            local form = (type(GetShapeshiftForm) == "function") and safeNum(GetShapeshiftForm(), 0) or 0
            if classFile == "WARRIOR" then
                roleCode = (form == 2 or (bestPts > 0 and bestTab == 3)) and 1 or 3
            elseif classFile == "DRUID" then
                if form == 1 then
                    roleCode = 1
                elseif bestPts > 0 and bestTab == 3 then
                    roleCode = 2
                else
                    roleCode = 3
                end
            elseif classFile == "PALADIN" then
                if bestPts > 0 and bestTab == 2 then
                    roleCode = 1
                elseif bestPts > 0 and bestTab == 1 then
                    roleCode = 2
                else
                    roleCode = 3
                end
            elseif classFile == "PRIEST" then
                roleCode = (bestPts > 0 and bestTab == 3) and 3 or 2
            elseif classFile == "SHAMAN" then
                roleCode = (bestPts > 0 and bestTab == 3) and 2 or 3
            elseif classFile == "DEATHKNIGHT" then
                roleCode = (bestPts > 0 and bestTab == 1) and 1 or 3
            elseif classFile == "MAGE" or classFile == "WARLOCK" or classFile == "HUNTER" or classFile == "ROGUE" then
                roleCode = 3
            end
        end
    end

    -- Pure DPS fallback if talents not yet spent
    if roleCode == 0 and (classFile == "MAGE" or classFile == "WARLOCK" or classFile == "HUNTER" or classFile == "ROGUE") then
        roleCode = 3
    end

    if manualRoleOverride >= 1 and manualRoleOverride <= 3 then
        roleCode = manualRoleOverride
    end

    return classCode, roleCode, specName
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

-- Safe Mythic+ (Challenge Mode) level, remaining/overtime timer & death count (Retail 10.x / 11.x / 12.0+)
local function getMythicPlusInfo()
    if not C_ChallengeMode or type(C_ChallengeMode.IsChallengeModeActive) ~= "function" then
        return false, 0, false, 0, 0
    end
    local okAct, isActive = pcall(C_ChallengeMode.IsChallengeModeActive)
    if not okAct or not safeBool(isActive) then
        return false, 0, false, 0, 0
    end
    local lvl = 0
    if type(C_ChallengeMode.GetActiveKeystoneInfo) == "function" then
        local okLvl, rawLvl = pcall(C_ChallengeMode.GetActiveKeystoneInfo)
        if okLvl then
            lvl = math.max(0, math.min(255, math.floor(safeNum(rawLvl, 0))))
        end
    end
    local timeLimit = 0
    if type(C_ChallengeMode.GetActiveChallengeMapID) == "function" and type(C_ChallengeMode.GetMapUIInfo) == "function" then
        local okMap, mapID = pcall(C_ChallengeMode.GetActiveChallengeMapID)
        if okMap and safeNum(mapID, 0) > 0 then
            local okInfo, _, _, rawLimit = pcall(C_ChallengeMode.GetMapUIInfo, mapID)
            if okInfo then
                timeLimit = math.max(0, safeNum(rawLimit, 0))
            end
        end
    end
    local elapsedSec = 0
    if type(GetWorldElapsedTimers) == "function" and type(GetWorldElapsedTime) == "function" then
        local okTimers, t1, t2, t3, t4 = pcall(GetWorldElapsedTimers)
        if okTimers then
            local cmType = (Enum and Enum.WorldElapsedTimerTypes and Enum.WorldElapsedTimerTypes.ChallengeMode)
                or LE_WORLD_ELAPSED_TIMER_TYPE_CHALLENGE_MODE
                or 2
            local timerIDs = { t1, t2, t3, t4 }
            for _, tid in ipairs(timerIDs) do
                if tid then
                    local okT, _, rawElapsed, timerType = pcall(GetWorldElapsedTime, tid)
                    if okT and safeNum(timerType, -1) == cmType then
                        elapsedSec = math.max(0, safeNum(rawElapsed, 0))
                        break
                    end
                end
            end
        end
    end
    local deaths = 0
    if type(C_ChallengeMode.GetDeathCount) == "function" then
        local okD, rawDeaths = pcall(C_ChallengeMode.GetDeathCount)
        if okD then
            deaths = math.max(0, math.min(63, math.floor(safeNum(rawDeaths, 0))))
        end
    end
    local isOvertime = false
    local secAbs = 0
    if timeLimit > 0 then
        local rem = timeLimit - elapsedSec
        if rem < 0 then
            isOvertime = true
            secAbs = math.min(65535, math.floor(-rem + 0.5))
        else
            secAbs = math.min(65535, math.floor(rem + 0.5))
        end
    end
    return true, lvl, isOvertime, secAbs, deaths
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

    -- 1.5 Player class, specialization & role (Tank / Healer / DPS)
    local classCode, roleCode, specName = getPlayerClassRoleSpec()

    -- Aggro check: separate "target targeting player" from "tank lost aggro to a non-tank teammate"
    local isTargetingPlayer = false
    local tankLostAggro = false
    if tgtExists and tgtKind >= 1 and tgtKind <= 4 then
        local okTot, totIsMe = pcall(UnitIsUnit, "targettarget", "player")
        if okTot and safeBool(totIsMe) then
            isTargetingPlayer = true
        else
            local okThr, thr = pcall(UnitThreatSituation, "player", "target")
            if okThr and safeNum(thr, 0) == 3 then
                isTargetingPlayer = true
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

    -- Tank lost-aggro check: in party/raid combat, hostile target is hitting a non-tank teammate!
    if roleCode == 1 and inCombat and groupCount >= 2 and tgtExists and tgtKind >= 1 and tgtKind <= 4 and not isTargetingPlayer then
        if safeBool(UnitExists("targettarget")) and safeBool(UnitIsPlayer("targettarget")) then
            local totRole = ""
            if type(UnitGroupRolesAssigned) == "function" then
                local okR, rStr = pcall(UnitGroupRolesAssigned, "targettarget")
                if okR then totRole = safeStr(rStr) end
            end
            if totRole ~= "TANK" then
                tankLostAggro = true
            end
        end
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

    -- 4. Pack UTF-8 strings: zone\tplayer\ttarget\ttot\tspec (max 72 bytes, pure binary immune to Gamma/HDR)
    local zoneName = safeStr(GetMinimapZoneText())
    if zoneName == "" then zoneName = safeStr(GetZoneText()) end
    local playerName = safeStr(UnitName("player"))
    local targetName = tgtExists and safeStr(UnitName("target")) or ""
    local totName = (tgtExists and safeBool(UnitExists("targettarget"))) and safeStr(UnitName("targettarget")) or ""

    local payload = zoneName .. "\t" .. playerName .. "\t" .. targetName .. "\t" .. totName .. "\t" .. specName
    if #payload > UTF8_MAX_BYTES then
        -- Trim cleanly without breaking UTF-8 leading byte boundaries
        local cut = UTF8_MAX_BYTES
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

    -- 5. Encode Row 0 Protocol v3 (Magic A + Magic B + 18 pure-binary header bytes across cells 2..49)
    local flags1 = (inCombat and 1 or 0)
        + (isDead and 2 or 0)
        + (isMounted and 4 or 0)
        + (isAfk and 8 or 0)
        + (isCasting and 16 or 0)
        + (petExists and 32 or 0)
        + (tgtExists and 64 or 0)
        + (isTargetingPlayer and 128 or 0)

    local resType = getResourceTypeCode()
    local flags2 = (groupMode % 4)
        + ((resType % 8) * 4)
        + ((tgtKind % 8) * 32)

    local pLevel = math.max(0, math.min(255, safeNum(UnitLevel("player"), 0)))
    local flavor = getWowFlavorCode()
    local lootAndAggro = (lastLootQuality % 8) + (tankLostAggro and 8 or 0)
    local flavorRoleClass = (flavor % 4) + ((roleCode % 4) * 4) + ((classCode % 16) * 16)

    local headerBytes = {
        3, -- Protocol v3 (pure 0/255 binary + Mythic+ keystone level, remaining/overtime timer & deaths)
        flags1,
        flags2,
        groupCount,
        pHpPct,
        pResPct,
        petHpPct,
        tHpPct,
        math.min(255, partyDead),
        math.min(255, partyLow),
        pLevel,
        lootAndAggro,
        resValHi,
        resValLo,
        utf8Len,
        flavorRoleClass,
        heartbeat,
    }
    local crc0 = 0
    for _, v in ipairs(headerBytes) do
        crc0 = bxor(crc0, v)
    end
    headerBytes[18] = crc0

    setCellRGB(row0[0], 255, 0, 255) -- Magic A (Magenta)
    setCellRGB(row0[1], 0, 255, 255) -- Magic B (Cyan)
    writeBinaryBytes(row0, 2, headerBytes, 18)

    -- 6. Encode Rows 1..5: UTF-8 payload (84B) + M+ binary telemetry (4B) + 3 checksum bytes (uXor, uSum, utf8Len)
    local mplusActive, mplusLevel, mplusOvertime, mplusSecAbs, mplusDeaths = getMythicPlusInfo()
    local mplusFlags = (mplusActive and 1 or 0)
        + (mplusOvertime and 2 or 0)
        + ((math.min(63, mplusDeaths) % 64) * 4)
    local mplusSecHi = math.floor(mplusSecAbs / 256)
    local mplusSecLo = mplusSecAbs % 256

    local utf8Bytes = {}
    local uXor, uSum = 0, 0
    for i = 1, UTF8_MAX_BYTES do
        local bv = (i <= utf8Len) and string.byte(payload, i) or 0
        utf8Bytes[i] = bv
        if i <= utf8Len then
            uXor = bxor(uXor, bv)
            uSum = (uSum + bv) % 256
        end
    end
    utf8Bytes[85] = mplusLevel
    utf8Bytes[86] = mplusFlags
    utf8Bytes[87] = mplusSecHi
    utf8Bytes[88] = mplusSecLo
    for i = 85, 88 do
        uXor = bxor(uXor, utf8Bytes[i])
        uSum = (uSum + utf8Bytes[i]) % 256
    end
    utf8Bytes[89] = uXor
    utf8Bytes[90] = uSum
    utf8Bytes[91] = utf8Len
    writeBinaryBytes(utf8Cells, 0, utf8Bytes, 91)
end

-- Event & throttled OnUpdate driver
local elapsedAcc = 0
root:RegisterEvent("PLAYER_ENTERING_WORLD")
root:RegisterEvent("UI_SCALE_CHANGED")
root:RegisterEvent("DISPLAY_SIZE_CHANGED")
root:RegisterEvent("GROUP_ROSTER_UPDATE")
root:RegisterEvent("PLAYER_TARGET_CHANGED")
root:RegisterEvent("CHAT_MSG_LOOT")
root:RegisterEvent("UPDATE_SHAPESHIFT_FORM")
pcall(root.RegisterEvent, root, "PLAYER_SPECIALIZATION_CHANGED")
pcall(root.RegisterEvent, root, "ACTIVE_TALENT_GROUP_CHANGED")
pcall(root.RegisterEvent, root, "PLAYER_ROLES_ASSIGNED")
pcall(root.RegisterEvent, root, "CHALLENGE_MODE_START")
pcall(root.RegisterEvent, root, "CHALLENGE_MODE_COMPLETED")
pcall(root.RegisterEvent, root, "CHALLENGE_MODE_RESET")
pcall(root.RegisterEvent, root, "CHALLENGE_MODE_DEATH_COUNT_UPDATED")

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

-- Optional slash command to check status or override role (/gpb | /gpb role tank|heal|dps|auto)
SLASH_GEMINIPETBRIDGE1 = "/gpb"
SlashCmdList["GEMINIPETBRIDGE"] = function(msg)
    local arg = string.lower(string.gsub(msg or "", "^%s*(.-)%s*$", "%1"))
    if arg == "role tank" or arg == "tank" then
        manualRoleOverride = 1
    elseif arg == "role heal" or arg == "role healer" or arg == "heal" then
        manualRoleOverride = 2
    elseif arg == "role dps" or arg == "dps" then
        manualRoleOverride = 3
    elseif arg == "role auto" or arg == "auto" then
        manualRoleOverride = 0
    end
    layoutBridge()
    updateBridge()
    local _, rCode, sName = getPlayerClassRoleSpec()
    local rLabel = (rCode == 1 and "TANK") or (rCode == 2 and "HEALER") or (rCode == 3 and "DAMAGER") or "AUTO"
    local specPart = (sName ~= "") and (" · " .. sName) or ""
    local mAct, mLvl, mOver, mSec, mDeaths = getMythicPlusInfo()
    local mPart = ""
    if mAct then
        local mm = math.floor(mSec / 60)
        local ss = mSec % 60
        mPart = string.format(" | M+%d %s %02d:%02d (Deaths:%d)", mLvl, mOver and "OVERTIME +" or "REM", mm, ss, mDeaths)
    end
    DEFAULT_CHAT_FRAME:AddMessage("|cff4bd7f5[GeminiPetBridge v3]|r Active | Role: " .. rLabel .. specPart .. mPart .. " (override: /gpb tank|heal|dps|auto)")
end
