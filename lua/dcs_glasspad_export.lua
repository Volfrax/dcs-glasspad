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

---Mapping of CNI-MU seats to indicator indices and main-panel annunciator args.
local SEATS = {
    {
        name = "pilot",
        indicator = 8,
        lights = { exec = 3990, dspy = 4137, msg = 4138, fail = 4139, ofst = 4140 },
    },
    {
        name = "copilot",
        indicator = 9,
        lights = { exec = 3992, dspy = 4141, msg = 4142, fail = 4143, ofst = 4144 },
    },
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

---Drain all pending UDP button command packets and forward them to DCS devices.
---Command format: "<deviceId>,<commandId>,<value>" (e.g. "25,3001,1").
local function drainCommands()
    if not recvSocket then
        return
    end
    while true do
        local data = recvSocket:receivefrom()
        if not data then
            break
        end
        local devStr, cmdStr, valStr = data:match("^%s*(%d+)%s*,%s*(%d+)%s*,%s*([%-]?%d*%.?%d+)%s*$")
        if devStr and cmdStr and valStr then
            local devId = tonumber(devStr)
            local cmdId = tonumber(cmdStr)
            local val = tonumber(valStr)
            local dev = GetDevice(devId)
            if type(dev) == "table" and type(dev.performClickableAction) == "function" then
                pcall(dev.performClickableAction, dev, cmdId, val)
            end
        end
    end
end

---Poll CNI-MU state and send changed (or heartbeat) JSON datagrams to the backend.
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
    local radiosJson = encodeJsonValue(radios)
    local paramsJson = encodeJsonValue(params)

    for _, seat in ipairs(SEATS) do
        local raw = list_indication and list_indication(seat.indicator) or ""
        local lights = readLights(seat.lights)
        local lightsJson = encodeJsonValue(lights)
        local digest = tostring(#raw) .. "|" .. raw .. "|" .. lightsJson .. "|" .. radiosJson .. "|" .. paramsJson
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
