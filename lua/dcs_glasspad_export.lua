---DCS GlassPad export script for the C-130J-30 CNI-MU.
---Sends Pilot and Copilot CNI-MU display text, annunciator lights,
---radio power states, and selected cockpit parameters as JSON over localhost UDP.
---Receives button press/release commands on a separate localhost UDP port and
---drains all pending commands every frame for responsive tablet keypad typing.

local SEND_HOST = "127.0.0.1"
local SEND_PORT = 26130
local RECV_HOST = "127.0.0.1"
local RECV_PORT = 26131

local POLL_INTERVAL = 0.05      -- 20 Hz outbound display polling
local HEARTBEAT_INTERVAL = 1.0  -- Periodic resend so fresh browsers sync immediately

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

local IND_SEPARATOR = "-----------------------------------------"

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

---Save previously registered export callbacks to chain cleanly alongside
---DCS-ExportScript, SRS, Tacview, or other scripts in Export.lua.
local prevExport = {
    LuaExportStart = LuaExportStart,
    LuaExportAfterNextFrame = LuaExportAfterNextFrame,
    LuaExportStop = LuaExportStop,
}

---@type table|nil
local socketLib = nil
---@type userdata|nil
local sendSocket = nil
---@type userdata|nil
local recvSocket = nil

local lastPollTime = -1
local lastSeatDigest = {}
local lastSeatSendTime = {}
local lastLoggedErrors = {}

---Log an error message to dcs.log once per unique message to avoid per-frame spam.
---@param tag string Short component label (e.g. "drainCommands").
---@param err any Error object returned by pcall.
local function logErrorOnce(tag, err)
    local msg = tostring(err)
    local key = tag .. ":" .. msg
    if lastLoggedErrors[key] then
        return
    end
    lastLoggedErrors[key] = true
    if log and log.write then
        log.write("DCS-GLASSPAD", log.ERROR, tag .. " failed: " .. msg)
    end
end

---Resolve the directory containing this script using debug.getinfo().
---@return string|nil dir Directory path ending with a path separator, or nil if unavailable.
local function getScriptDir()
    if not (debug and debug.getinfo) then
        return nil
    end
    -- Wrap debug.getinfo in a Lua closure rather than pcall(debug.getinfo, 1, "S")
    -- because passing debug.getinfo directly to pcall shifts level 1 onto a C frame.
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
    local fullPath = src:sub(2)
    return fullPath:match("^(.*[/\\])")
end

---Load network and polling overrides from dcs_glasspad_config.lua if present.
---Falls back to built-in defaults if the config file is missing or invalid.
local function loadConfig()
    local candidates = {}
    local scriptDir = getScriptDir()
    if scriptDir then
        table.insert(candidates, scriptDir .. "dcs_glasspad_config.lua")
    end
    if lfs and lfs.writedir then
        local writeDir = lfs.writedir()
        table.insert(candidates, writeDir .. [[Scripts\dcs-glasspad\dcs_glasspad_config.lua]])
        table.insert(candidates, writeDir .. [[Scripts\dcs_glasspad_config.lua]])
    end

    local chosenPath = nil
    for _, path in ipairs(candidates) do
        local fh = io.open(path, "r")
        if fh then
            fh:close()
            chosenPath = path
            break
        end
    end

    if not chosenPath then
        return
    end

    local ok, cfg = pcall(dofile, chosenPath)
    if not ok then
        logErrorOnce("loadConfig", cfg)
        return
    end
    if type(cfg) ~= "table" then
        logErrorOnce("loadConfig", "config file must return a table: " .. chosenPath)
        return
    end

    if type(cfg.send_host) == "string" and cfg.send_host ~= "" then
        SEND_HOST = cfg.send_host
    end
    if type(cfg.send_port) == "number" then
        SEND_PORT = cfg.send_port
    end
    if type(cfg.recv_host) == "string" and cfg.recv_host ~= "" then
        RECV_HOST = cfg.recv_host
    end
    if type(cfg.recv_port) == "number" then
        RECV_PORT = cfg.recv_port
    end
    if type(cfg.poll_interval) == "number" and cfg.poll_interval > 0 then
        POLL_INTERVAL = cfg.poll_interval
    end
    if type(cfg.heartbeat_interval) == "number" and cfg.heartbeat_interval > 0 then
        HEARTBEAT_INTERVAL = cfg.heartbeat_interval
    end
end

loadConfig()

---Escape a Lua string as a valid JSON string literal.
---@param str string Input string to encode.
---@return string jsonStr Double-quoted JSON string.
local function encodeJsonString(str)
    -- Lua 5.1 (used by DCS) truncates patterns at literal \000 bytes, so use %z.
    local escaped = str:gsub('[\\"%z\001-\031]', function(ch)
        if ch == "\\" then return "\\\\" end
        if ch == '"' then return '\\"' end
        if ch == "\n" then return "\\n" end
        if ch == "\r" then return "\\r" end
        if ch == "\t" then return "\\t" end
        return string.format("\\u%04x", string.byte(ch))
    end)
    return '"' .. escaped .. '"'
end

---Encode a Lua table/primitive into a compact JSON string.
---@param value any Value to encode (table, string, number, boolean, or nil).
---@return string json Serialized JSON text.
local function encodeJsonValue(value)
    local t = type(value)
    if value == nil then
        return "null"
    elseif t == "boolean" then
        return value and "true" or "false"
    elseif t == "number" then
        if value ~= value or value == math.huge or value == -math.huge then
            return "null"
        end
        return tostring(value)
    elseif t == "string" then
        return encodeJsonString(value)
    elseif t == "table" then
        -- Serialize empty tables as JSON objects so empty maps (radios/params/lights) decode as dicts.
        if next(value) == nil then
            return "{}"
        end
        local isArray = true
        local maxIdx = 0
        for k, _ in pairs(value) do
            if type(k) ~= "number" or k < 1 or math.floor(k) ~= k then
                isArray = false
                break
            end
            if k > maxIdx then maxIdx = k end
        end
        local parts = {}
        if isArray then
            for i = 1, maxIdx do
                parts[i] = encodeJsonValue(value[i])
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, v in pairs(value) do
                table.insert(parts, encodeJsonString(tostring(k)) .. ":" .. encodeJsonValue(v))
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return "null"
end

---Read annunciator argument values for one CNI-MU seat.
---@param lightArgs table<string, integer> Map of light name to panel arg ID.
---@return table<string, number> values Map of light name to numeric brightness (0..1).
local function readLights(lightArgs)
    local mainPanel = GetDevice(0)
    local result = {}
    if type(mainPanel) ~= "table" then
        for name, _ in pairs(lightArgs) do
            result[name] = 0
        end
        return result
    end
    for name, argId in pairs(lightArgs) do
        local ok, val = pcall(mainPanel.get_argument_value, mainPanel, argId)
        result[name] = (ok and type(val) == "number") and val or 0
    end
    return result
end

---Read power state, frequency, and modulation from stock ED radio devices.
---@return table<string, table> radios Map of radio name to state table.
local function readRadios()
    local radios = {}
    for _, item in ipairs(RADIO_DEVICES) do
        local dev = GetDevice(item.id)
        if type(dev) == "table" then
            local entry = {}
            if type(dev.is_on) == "function" then
                local ok, on = pcall(dev.is_on, dev)
                if ok then entry.on = on and true or false end
            end
            if type(dev.get_frequency) == "function" then
                local ok, freq = pcall(dev.get_frequency, dev)
                if ok and type(freq) == "number" then entry.freq = freq end
            end
            if type(dev.get_modulation) == "function" then
                local ok, mod = pcall(dev.get_modulation, dev)
                if ok and type(mod) == "number" then entry.mod = mod end
            end
            radios[item.name] = entry
        end
    end
    return radios
end

---Parse selected keys from list_cockpit_params() into a Lua table.
---@return table<string, string|number> params Filtered cockpit parameters.
local function readSelectedParams()
    local out = {}
    if not list_cockpit_params then
        return out
    end
    local raw = list_cockpit_params()
    if type(raw) ~= "string" then
        return out
    end
    for line in raw:gmatch("[^\r\n]+") do
        local key, val = line:match("^([^:]+):(.*)$")
        if key and PARAM_KEYS[key] then
            local unquoted = val:match('^"(.*)"$')
            if unquoted ~= nil then
                out[key] = unquoted
            else
                local num = tonumber(val)
                out[key] = (num ~= nil) and num or val
            end
        end
    end
    return out
end

---Trim leading and trailing ASCII whitespace from a string.
---@param s string Input string.
---@return string trimmed Trimmed string.
local function trimString(s)
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

---Parse raw DCS list_indication() output into ordered { name, val } entries.
---Strips tree-structure markers ("children are {" and trailing "}") cleanly.
---@param raw string Raw text returned by list_indication().
---@return table[] entries Ordered list of { name = string, val = string }.
local function parseIndicationBlocks(raw)
    local entries = {}
    if type(raw) ~= "string" or raw == "" then
        return entries
    end
    local pos = 1
    local sepLen = #IND_SEPARATOR
    while true do
        local sIdx, eIdx = raw:find(IND_SEPARATOR, pos, true)
        if not sIdx then
            break
        end
        local nextIdx = raw:find(IND_SEPARATOR, eIdx + 1, true)
        local block = nextIdx and raw:sub(eIdx + 1, nextIdx - 1) or raw:sub(eIdx + 1)
        local lines = {}
        for line in (block .. "\n"):gmatch("([^\r\n]*)\r?\n") do
            lines[#lines + 1] = line
        end
        -- Drop empty line(s) directly after the dashed separator.
        while #lines > 0 and lines[1] == "" do
            table.remove(lines, 1)
        end
        -- Drop trailing blank lines and structural brace lines.
        while #lines > 0 and (lines[#lines] == "" or lines[#lines] == "}" or lines[#lines] == "children are {") do
            table.remove(lines, #lines)
        end
        if #lines >= 1 then
            local name = trimString(lines[1])
            local valParts = {}
            for i = 2, #lines do
                local ln = lines[i]
                if ln ~= "children are {" and ln ~= "}" then
                    valParts[#valParts + 1] = ln
                end
            end
            entries[#entries + 1] = {
                name = name,
                val = table.concat(valParts, "\n"),
            }
        end
        if not nextIdx then
            break
        end
        pos = nextIdx
    end
    return entries
end

---Parse Pilot or Copilot RefModeIndicator (list_indication 16 or 17).
---Uses fixed element names ref_mode_value and ref_symbol_period.
---@param raw string Raw indication text from indicator 16 or 17.
---@return string|nil formatted Formatted LED text (e.g. "116", "-3.0"), or nil if blank.
local function parseRefIndicator(raw)
    local entries = parseIndicationBlocks(raw)
    local value = nil
    local hasDot = false
    for i = 1, #entries do
        local e = entries[i]
        if e.name == "ref_mode_value" then
            value = trimString(e.val)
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
    local entries = parseIndicationBlocks(raw)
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

        -- Heading select sits just before the empty slot preceding ADI_SKY.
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
    local pos = 1
    local depth = 0
    local sawAltDigits = false
    local sawPointerGap = false

    while true do
        local sIdx, eIdx = raw:find(IND_SEPARATOR, pos, true)
        if not sIdx then
            break
        end
        local nextIdx = raw:find(IND_SEPARATOR, eIdx + 1, true)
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
    out.alt_sel = parseHudAltSel(raw)
    local entries = parseIndicationBlocks(raw)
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
    local mainPanel = GetDevice(0)
    local refSelect = 0.0
    if type(mainPanel) == "table" and type(mainPanel.get_argument_value) == "function" then
        local ok, val = pcall(mainPanel.get_argument_value, mainPanel, seat.ref_select_arg)
        if ok and type(val) == "number" then
            refSelect = val
        end
    end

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
    local annun = readLights(seat.ap_annun)

    return {
        ref_select = refSelect,
        ref_value = refVal,
        alt_sel = pfd.alt_sel or hud.alt_sel,
        baro = pfd.baro or hud.baro,
        baro_unit = pfd.baro_unit,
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

---Drain all pending UDP command packets and forward them to DCS devices.
---Supports "<deviceId>,<commandId>,<value>" and "<deviceId>,<commandId>,<value>,<count>"
---so discrete encoders (ALT SEL, BARO, REF SET) can emit clean multi-tick bursts per frame.
local function drainCommands()
    if not recvSocket then
        return
    end
    while true do
        local data = recvSocket:receivefrom()
        if not data then
            break
        end
        local devStr, cmdStr, valStr, countStr =
            data:match("^%s*(%d+)%s*,%s*(%d+)%s*,%s*([%-]?%d*%.?%d+)%s*,%s*(%d+)%s*$")
        if not devStr then
            devStr, cmdStr, valStr =
                data:match("^%s*(%d+)%s*,%s*(%d+)%s*,%s*([%-]?%d*%.?%d+)%s*$")
        end
        if devStr and cmdStr and valStr then
            local devId = tonumber(devStr)
            local cmdId = tonumber(cmdStr)
            local val = tonumber(valStr)
            local count = tonumber(countStr) or 1
            if count < 1 then count = 1 end
            if count > 15 then count = 15 end
            local dev = GetDevice(devId)
            if type(dev) == "table" and type(dev.performClickableAction) == "function" then
                for _ = 1, count do
                    pcall(dev.performClickableAction, dev, cmdId, val)
                end
            end
        end
    end
end

---Poll CNI-MU and AP/AFCS state and send changed (or heartbeat) JSON datagrams to the backend.
local function pollAndSend()
    if not sendSocket then
        return
    end

    local now = LoGetModelTime() or 0
    if now < lastPollTime then
        -- Mission restarted; reset cached state so fresh frames go out right away.
        lastPollTime = -1
        lastSeatDigest = {}
        lastSeatSendTime = {}
    end

    if lastPollTime >= 0 and (now - lastPollTime) < POLL_INTERVAL then
        return
    end
    lastPollTime = now

    local selfData = LoGetSelfData and LoGetSelfData() or nil
    if not selfData or not selfData.Name or not string.find(selfData.Name, "130") then
        return
    end

    local radios = readRadios()
    local params = readSelectedParams()
    local modeLights = readLights(AP_MODE_LIGHT_ARGS)
    local afcsArgs = readLights(AFCS_ARGS)
    local radiosJson = encodeJsonValue(radios)
    local paramsJson = encodeJsonValue(params)

    for _, seat in ipairs(SEATS) do
        local raw = list_indication and list_indication(seat.indicator) or ""
        local lights = readLights(seat.lights)
        local ap = readApState(seat, modeLights, afcsArgs)
        local lightsJson = encodeJsonValue(lights)
        local apJson = encodeJsonValue(ap)
        local digest = tostring(#raw) .. "|" .. raw .. "|" .. lightsJson .. "|" .. apJson .. "|" .. radiosJson .. "|" .. paramsJson
        local lastSent = lastSeatSendTime[seat.name] or -10

        if digest ~= lastSeatDigest[seat.name] or (now - lastSent) >= HEARTBEAT_INTERVAL then
            local payload = encodeJsonValue({
                v = 1,
                aircraft = selfData.Name,
                seat = seat.name,
                t = now,
                raw = raw,
                lights = lights,
                radios = radios,
                params = params,
                ap = ap,
            })
            sendSocket:sendto(payload, SEND_HOST, SEND_PORT)
            lastSeatDigest[seat.name] = digest
            lastSeatSendTime[seat.name] = now
        end
    end
end

---DCS callback invoked once before mission start; initializes UDP sockets.
function LuaExportStart()
    loadConfig()
    pcall(function()
        package.path = package.path .. ";.\\LuaSocket\\?.lua"
        package.cpath = package.cpath .. ";.\\LuaSocket\\?.dll"
        socketLib = require("socket")

        sendSocket = socketLib.udp()
        sendSocket:settimeout(0)

        recvSocket = socketLib.udp()
        recvSocket:setsockname(RECV_HOST, RECV_PORT)
        recvSocket:settimeout(0)
    end)

    lastPollTime = -1
    lastSeatDigest = {}
    lastSeatSendTime = {}
    lastLoggedErrors = {}

    if prevExport.LuaExportStart then
        prevExport.LuaExportStart()
    end
end

---DCS callback invoked after every rendered frame.
---Drains inbound commands every frame for low-latency typing and throttles outbound polling.
function LuaExportAfterNextFrame()
    local okDrain, errDrain = pcall(drainCommands)
    if not okDrain then
        logErrorOnce("drainCommands", errDrain)
    end
    local okPoll, errPoll = pcall(pollAndSend)
    if not okPoll then
        logErrorOnce("pollAndSend", errPoll)
    end

    if prevExport.LuaExportAfterNextFrame then
        prevExport.LuaExportAfterNextFrame()
    end
end

---DCS callback invoked once after mission stop; closes UDP sockets cleanly.
function LuaExportStop()
    if sendSocket then
        pcall(sendSocket.close, sendSocket)
        sendSocket = nil
    end
    if recvSocket then
        pcall(recvSocket.close, recvSocket)
        recvSocket = nil
    end

    if prevExport.LuaExportStop then
        prevExport.LuaExportStop()
    end
end

-- Export pure parser helpers when loaded outside DCS (e.g. offline unit checks in lupa).
if LoGetModelTime == nil then
    return {
        parseIndicationBlocks = parseIndicationBlocks,
        parseRefIndicator = parseRefIndicator,
        parsePfdIndicator = parsePfdIndicator,
        parseHudIndicator = parseHudIndicator,
        readApState = readApState,
        drainCommands = drainCommands,
        _setRecvSocketForTest = function(sock) recvSocket = sock end,
    }
end
