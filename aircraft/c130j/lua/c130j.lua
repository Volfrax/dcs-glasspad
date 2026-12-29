---DCS GlassPad module script for the C-130J-30.
---Exports Pilot and Copilot CNI-MU display text, annunciator lights,
---AP/REF/AFCS telemetry, radio power states, and selected cockpit parameters.

---@type DcsGlassPadCommon|nil
local common = nil

---Mapping of CNI-MU seats to indicator indices, annunciator args, and AP/REF/HDD sources.
local SEATS = {
    {
        name = "pilot",
        indicator = 8,
        lights = { exec = 3990, dspy = 4137, msg = 4138, fail = 4139, ofst = 4140 },
        hdds = { 0, 1 },
        hud = 14,
        ref_ind = 16,
        ref_select_arg = 110,
        ap_annun = {
            ap_on = 4056, ptch_off = 4057, nav_arm = 4058, gs_arm = 4059,
            go_arnd = 4060, cat2_arm = 4061, ap_dsng = 4062, lat_off = 4063,
            nav_capt = 4064, gs_capt = 4065, back_loc = 4066, cat2 = 4067,
        },
    },
    {
        name = "copilot",
        indicator = 9,
        lights = { exec = 3992, dspy = 4141, msg = 4142, fail = 4143, ofst = 4144 },
        hdds = { 2, 3 },
        hud = 15,
        ref_ind = 17,
        ref_select_arg = 111,
        ap_annun = {
            ap_on = 4114, ptch_off = 4115, nav_arm = 4116, gs_arm = 4117,
            go_arnd = 4118, cat2_arm = 4119, ap_dsng = 4120, lat_off = 4121,
            nav_capt = 4122, gs_capt = 4123, back_loc = 4124, cat2 = 4125,
        },
    },
}

---Shared glareshield MODE button and Master Warning/Caution draw arguments.
---Verified live: Pilot and Copilot MODE button lights share args 4047..4055.
local AP_MODE_LIGHT_ARGS = {
    warn = 4045,
    caut = 4046,
    alt = 4047,
    vs = 4048,
    sel = 4049,
    ias = 4050,
    hdg = 4051,
    nav = 4052,
    caps = 4053,
    appr = 4054,
    at = 4055,
}

---Shared AFCS control panel switch/knob/light draw arguments.
local AFCS_ARGS = {
    eng_p = 52,
    eng_cp = 53,
    turn = 70,
    pitch = 71,
    pitch_off = 4089,
    lat_off = 4090,
}

---Radio and nav device IDs from C-130J devices.lua to probe for getter methods.
---Methods are guarded with type() + pcall so devices without them emit {}.
local RADIO_DEVICES = {
    { name = "vhf1",   id = 6 },
    { name = "uhf1",   id = 7 },
    { name = "vhf2",   id = 8 },
    { name = "uhf2",   id = 9 },
    { name = "hf1",    id = 10 },
    { name = "hf2",    id = 11 },
    { name = "tac1",   id = 12 },
    { name = "tac2",   id = 13 },
    { name = "vor1",   id = 14 },
    { name = "vor2",   id = 15 },
    { name = "adf1",   id = 16 },
    { name = "adf2",   id = 17 },
    { name = "arc210", id = 87 },
}

---Cockpit parameter keys useful for settling CNI-MU toggle highlights.
local PARAM_KEYS = {
    IFF_STATUS = true,
    IFF_INTERROGATOR_STATUS = true,
    IFF_MODE_1_STATUS = true,
    IFF_MODE_2_STATUS = true,
    IFF_MODE_3_STATUS = true,
    IFF_MODE_4_STATUS = true,
    IFF_MODE_C_STATUS = true,
    IFF_MODE_S_STATUS = true,
    IFF_IDENT = true,
    IFF_MIC_IDENT = true,
    AUTONAV_STATE = true,
    MASTER_AV_STATE = true,
    UHF1_GUARD_RCV = true,
    UHF2_GUARD_RCV = true,
}

---Resolve the directory containing this module file using debug.getinfo().
---@return string|nil dir Directory path ending with a path separator, or nil if unavailable.
local function getModuleDir()
    if not (debug and debug.getinfo) then
        return nil
    end
    -- Wrap debug.getinfo in a Lua closure so level 1 refers to this function, not pcall.
    local ok, info = pcall(function()
        return debug.getinfo(1, "S")
    end)
    if not ok or type(info) ~= "table" or type(info.source) ~= "string" then
        return nil
    end
    local src = info.source
    if src:sub(1, 1) ~= "@" then
        return nil
    end
    return src:sub(2):match("^(.*[/\\])")
end

---Inject the shared helper library provided by the global export runner.
---@param sharedLib DcsGlassPadCommon Shared utility table from lib/common.lua.
local function init(sharedLib)
    if type(sharedLib) == "table" then
        common = sharedLib
    end
end

---Return the shared helper library, loading ../lib/common.lua lazily for standalone tests.
---@return DcsGlassPadCommon lib Shared utility table.
local function ensureCommon()
    if common then
        return common
    end
    local modDir = getModuleDir()
    if modDir then
        local sep = modDir:match("[/\\]$") or "\\"
        -- Support both installed DCS layout (../lib/common.lua) and repo layout (../../../lua/lib/common.lua).
        local candidates = {
            modDir .. ".." .. sep .. "lib" .. sep .. "common.lua",
            modDir .. ".." .. sep .. ".." .. sep .. ".." .. sep .. "lua" .. sep .. "lib" .. sep .. "common.lua",
        }
        for _, candidate in ipairs(candidates) do
            local ok, loaded = pcall(dofile, candidate)
            if ok and type(loaded) == "table" then
                common = loaded
                return common
            end
        end
    end
    error("DCS-GLASSPAD c130j module requires lib/common.lua to be initialized via init(common).")
end

---Parse Pilot or Copilot RefModeIndicator (list_indication 16 or 17).
---Uses fixed element names ref_mode_value and ref_symbol_period.
---@param raw string Raw indication text from indicator 16 or 17.
---@return string|nil formatted Formatted LED text (e.g. "116", "-3.0"), or nil if blank.
local function parseRefIndicator(raw)
    local lib = ensureCommon()
    local entries = lib.parseIndicationBlocks(raw)
    local value = nil
    local hasDot = false
    for i = 1, #entries do
        local e = entries[i]
        if e.name == "ref_mode_value" then
            value = lib.trimString(e.val)
        elseif e.name == "ref_symbol_period" then
            hasDot = true
        end
    end
    if not value or value == "" then
        return nil
    end
    if hasDot then
        local sign = ""
        local digits = value
        if digits:sub(1, 1) == "-" or digits:sub(1, 1) == "+" then
            sign = digits:sub(1, 1)
            digits = digits:sub(2)
        end
        if #digits == 1 then
            return sign .. "0." .. digits
        elseif #digits > 1 then
            return sign .. digits:sub(1, -2) .. "." .. digits:sub(-1)
        end
    end
    return value
end

---Extract AP/REF/HDG/CRS numeric readouts from a C-130J PFD indication dump.
---Returns nil when the given HDD indicator is not currently displaying the PFD.
---@param raw string Raw indication text from HDD indicator 0..3.
---@return table|nil parsed Table of extracted strings, or nil if not a PFD page.
local function parsePfdIndicator(raw)
    if type(raw) ~= "string" or not raw:find("ADI_SKY", 1, true) then
        return nil
    end
    local lib = ensureCommon()
    local trimString = lib.trimString
    local entries = lib.parseIndicationBlocks(raw)
    local out = {}
    local n = #entries

    for i = 1, n do
        local v = trimString(entries[i].val)

        if v == "AGL" then
            -- Skip current AGL value (1st numeric) and capture rad_alt_min (2nd numeric).
            local numSeen = 0
            for j = i + 1, math.min(n, i + 5) do
                local nv = trimString(entries[j].val)
                if nv:match("^%d+$") then
                    numSeen = numSeen + 1
                    if numSeen == 2 then
                        out.rad_alt_min = nv
                        break
                    end
                end
            end
        elseif v == "DIST" and i > 1 and trimString(entries[i - 1].val) == "CRS" then
            -- CDI box layout: [src, val/empty, "CRS", "DIST", dist, crs].
            if i >= 4 then
                local src = trimString(entries[i - 3].val)
                if src ~= "" then
                    out.cdi_src = src
                end
            end
            if i + 2 <= n then
                local crs = trimString(entries[i + 2].val)
                if crs:match("^%d%d%d$") then
                    out.crs_sel = crs
                end
            end
        elseif v == "MIN" and not out.mins then
            for j = i + 1, math.min(n, i + 3) do
                local nv = trimString(entries[j].val)
                if nv:match("^%d+$") then
                    out.mins = nv
                    break
                end
            end
        elseif (v:match("^IN%s*HG$") or v == "MB" or v == "HPA") and not out.baro then
            out.baro_unit = v
            if i + 1 <= n then
                local bv = trimString(entries[i + 1].val)
                if bv ~= "" then
                    out.baro = bv
                end
            end
        end

        -- Detect the 5-entry baro_alt_tens rolling drum (e.g. 80,60,40,20,00);
        -- the next numeric entry is ref_alt_readout (ALT SEL).
        if not out.alt_sel and i + 4 <= n then
            local okTens = true
            for k = 0, 4 do
                if not trimString(entries[i + k].val):match("^[02468]0$") then
                    okTens = false
                    break
                end
            end
            if okTens then
                for j = i + 5, math.min(n, i + 8) do
                    local nv = trimString(entries[j].val)
                    if nv:match("^%d+$") then
                        out.alt_sel = nv
                        break
                    end
                end
            end
        end

        -- After the IAS tape top label "540", skip the 10 single-digit IAS drum
        -- entries to reach ref_airspeed_readout (IAS REF).
        if not out.ias_ref and v == "540" then
            local singleDigits = 0
            for j = i + 1, math.min(n, i + 18) do
                local nv = trimString(entries[j].val)
                if singleDigits < 10 then
                    if nv:match("^%d$") then
                        singleDigits = singleDigits + 1
                    end
                elseif nv:match("^%d+$") then
                    out.ias_ref = nv
                    break
                end
            end
        end

        -- Heading select sits just before the empty slot preceding ADI_SKY (pfd.lua adi_roll subtree).
        if entries[i].name == "ADI_SKY" and not out.hdg_sel then
            for j = i - 1, math.max(1, i - 6), -1 do
                local hv = trimString(entries[j].val)
                if hv:match("^%d%d%d$") then
                    out.hdg_sel = hv
                    break
                end
            end
        end
    end

    return out
end

---Extract Aref_altitude (ALT SEL) strictly within an altitude_rose_origin scope.
---Uses brace depth tracking so nested mins_altitude_caret_origin blocks are ignored
---and trailing visual.lua entries (e.g. heading "088") can never leak in.
---@param raw string Raw indication text from HUD indicator 14 or 15.
---@return string|nil altSel Extracted ALT SEL digits (e.g. "15000"), or nil if hidden.
local function parseHudAltSel(raw)
    local lib = ensureCommon()
    local indSeparator = lib.IND_SEPARATOR
    local trimString = lib.trimString
    local pos = 1
    local depth = 0
    local sawAltDigits = false
    local sawPointerGap = false

    while true do
        local sIdx, eIdx = raw:find(indSeparator, pos, true)
        if not sIdx then
            break
        end
        local nextIdx = raw:find(indSeparator, eIdx + 1, true)
        local block = nextIdx and raw:sub(eIdx + 1, nextIdx - 1) or raw:sub(eIdx + 1)

        local lines = {}
        for line in (block .. "\n"):gmatch("([^\r\n]*)\r?\n") do
            lines[#lines + 1] = line
        end
        while #lines > 0 and trimString(lines[1]) == "" do
            table.remove(lines, 1)
        end

        if #lines >= 1 then
            local name = trimString(lines[1])
            local opens = 0
            local closes = 0
            local valParts = {}
            for i = 2, #lines do
                local ln = trimString(lines[i])
                if ln == "children are {" then
                    opens = opens + 1
                elseif ln == "}" then
                    closes = closes + 1
                elseif ln ~= "" then
                    valParts[#valParts + 1] = ln
                end
            end
            local val = trimString(table.concat(valParts, "\n"))

            if depth == 0 then
                if name == "altitude_rose_origin" and opens > closes then
                    depth = opens - closes
                    sawAltDigits = false
                    sawPointerGap = false
                end
            else
                -- Inspect only direct children of altitude_rose_origin (depth == 1).
                if depth == 1 then
                    if val:match("^%d+$") then
                        if sawPointerGap then
                            return val
                        end
                        sawAltDigits = true
                    elseif val == "" and sawAltDigits then
                        sawPointerGap = true
                    end
                end
                depth = depth + opens - closes
                if depth <= 0 then
                    depth = 0
                    sawAltDigits = false
                    sawPointerGap = false
                end
            end
        end

        if not nextIdx then
            break
        end
        pos = nextIdx
    end

    return nil
end

---Fallback parser for HUD indication dumps (14 Pilot / 15 Copilot) when no HDD shows PFD.
---@param raw string Raw indication text from indicator 14 or 15.
---@return table parsed Table of extracted numeric strings (may be empty).
local function parseHudIndicator(raw)
    local out = {}
    if type(raw) ~= "string" or raw == "" then
        return out
    end
    local lib = ensureCommon()
    local trimString = lib.trimString
    out.alt_sel = parseHudAltSel(raw)
    local entries = lib.parseIndicationBlocks(raw)
    local n = #entries
    local sawGForce = false

    for i = 1, n do
        local name = entries[i].name
        local v = trimString(entries[i].val)

        if name == "g_force_origin" then
            sawGForce = true
        elseif sawGForce and not out.baro then
            if v:match("^%d%d%.%d%d$") or v:match("^9%d%d$") or v:match("^10%d%d$") then
                out.baro = v
            end
        end

        local hdg = v:match("^HDG%s+(%d%d%d)$")
        if hdg then
            out.hdg_sel = hdg
        end
        local crs = v:match("^CRS%s+(%d%d%d)$")
        if crs then
            out.crs_sel = crs
        end
        local mins = v:match("^(%d+)%s+M$")
        if mins then
            out.mins = mins
        end
    end

    return out
end

---Assemble compact autopilot, REF/MODE, AFCS, and HDG/CRS state for one seat.
---@param seat table Seat entry from SEATS.
---@param modeLights table<string, number> Shared glareshield MODE/WARN/CAUT arg values.
---@param afcsArgs table<string, number> Shared AFCS panel switch/knob/light arg values.
---@return table ap Compact AP telemetry table serialized inside the seat UDP packet.
local function readApState(seat, modeLights, afcsArgs)
    local lib = ensureCommon()
    local refSelect = lib.readArg(seat.ref_select_arg) or 0.0

    local refVal = nil
    if list_indication and seat.ref_ind then
        refVal = parseRefIndicator(list_indication(seat.ref_ind) or "")
    end

    -- Scan on-side HDDs for the PFD first; fall back to HUD for any missing fields.
    local pfd = nil
    if list_indication and seat.hdds then
        for _, hddIdx in ipairs(seat.hdds) do
            local parsed = parsePfdIndicator(list_indication(hddIdx) or "")
            if parsed then
                pfd = parsed
                break
            end
        end
    end

    local hud = {}
    if list_indication and seat.hud then
        local needHud = (not pfd)
            or (not pfd.alt_sel)
            or (not pfd.baro)
            or (not pfd.hdg_sel)
            or (not pfd.crs_sel)
            or (not pfd.mins)
        if needHud then
            hud = parseHudIndicator(list_indication(seat.hud) or "")
        end
    end

    pfd = pfd or {}
    local annun = lib.readArgs(seat.ap_annun)

    return {
        ref_select = refSelect,
        ref_value = refVal,
        alt_sel = pfd.alt_sel or hud.alt_sel,
        baro = pfd.baro or hud.baro,
        baro_unit = pfd.baro_unit,
        hdg_cur = lib.readMagneticHeading(),
        hdg_sel = pfd.hdg_sel or hud.hdg_sel,
        crs_sel = pfd.crs_sel or hud.crs_sel,
        cdi_src = pfd.cdi_src,
        ias_ref = pfd.ias_ref,
        mins = pfd.mins or hud.mins,
        rad_alt_min = pfd.rad_alt_min,
        mode_lights = modeLights,
        annun = annun,
        afcs = afcsArgs,
    }
end

---Return true if the DCS aircraft name belongs to the C-130J family.
---@param aircraftName string|nil Value of LoGetSelfData().Name.
---@return boolean matched True when this module should handle the aircraft.
local function matches(aircraftName)
    return type(aircraftName) == "string" and string.find(aircraftName, "130") ~= nil
end

---Poll both C-130J CNI-MU seats and emit changed (or heartbeat) UDP payloads.
---@param ctx table Runner context providing common helpers and sendIfChanged().
---@param now number Current DCS model time in seconds.
---@param selfData table Table returned by LoGetSelfData().
local function poll(ctx, now, selfData)
    local lib = (ctx and ctx.common) or ensureCommon()
    local encodeJsonValue = lib.encodeJsonValue

    local radios = lib.readRadios(RADIO_DEVICES)
    local params = lib.readSelectedParams(PARAM_KEYS)
    local modeLights = lib.readArgs(AP_MODE_LIGHT_ARGS)
    local afcsArgs = lib.readArgs(AFCS_ARGS)
    local radiosJson = encodeJsonValue(radios)
    local paramsJson = encodeJsonValue(params)

    for _, seat in ipairs(SEATS) do
        local raw = list_indication and list_indication(seat.indicator) or ""
        local lights = lib.readArgs(seat.lights)
        local ap = readApState(seat, modeLights, afcsArgs)
        local lightsJson = encodeJsonValue(lights)
        local apJson = encodeJsonValue(ap)
        local digest = tostring(#raw) .. "|" .. raw .. "|" .. lightsJson .. "|" .. apJson .. "|" .. radiosJson .. "|" .. paramsJson

        ctx.sendIfChanged(seat.name, digest, now, function()
            return {
                v = 1,
                module = "c130j",
                aircraft = selfData.Name,
                seat = seat.name,
                t = now,
                raw = raw,
                lights = lights,
                radios = radios,
                params = params,
                ap = ap,
            }
        end)
    end
end

return {
    id = "c130j",
    init = init,
    matches = matches,
    poll = poll,
    -- Exported for offline parser verification outside DCS.
    SEATS = SEATS,
    parseRefIndicator = parseRefIndicator,
    parsePfdIndicator = parsePfdIndicator,
    parseHudAltSel = parseHudAltSel,
    parseHudIndicator = parseHudIndicator,
    readApState = readApState,
}
