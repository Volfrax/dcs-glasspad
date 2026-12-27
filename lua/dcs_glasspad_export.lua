---Global DCS GlassPad export runner.
---Owns the Export.lua hook chain, config loading, localhost UDP sockets,
---inbound command draining, shared helper library loading, and dynamic
---discovery/dispatch of per-aircraft scripts under modules/*.lua.

local DEFAULT_CONFIG = {
    send_host = "127.0.0.1",
    send_port = 26130,
    recv_host = "127.0.0.1",
    recv_port = 26131,
    poll_interval = 0.05,      -- 20 Hz outbound display polling
    heartbeat_interval = 1.0,  -- Periodic resend so fresh browsers sync immediately
}

---Active network and polling configuration populated by loadConfig().
local config = {
    send_host = DEFAULT_CONFIG.send_host,
    send_port = DEFAULT_CONFIG.send_port,
    recv_host = DEFAULT_CONFIG.recv_host,
    recv_port = DEFAULT_CONFIG.recv_port,
    poll_interval = DEFAULT_CONFIG.poll_interval,
    heartbeat_interval = DEFAULT_CONFIG.heartbeat_interval,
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

---@type DcsGlassPadCommon|nil
local commonLib = nil
---@type table[]
local loadedModules = {}
---@type string|nil
local activeAircraft = nil
local activeAircraftCached = false
---@type table|nil
local activeModule = nil
---@type table|nil
local moduleCtx = nil

local lastPollTime = -1
local lastDigest = {}
local lastSendTime = {}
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
    return src:sub(2):match("^(.*[/\\])")
end

---Resolve the root dcs-glasspad scripts directory with a trailing separator.
---@return string|nil dir Base directory path, or nil if it cannot be determined.
local function resolveBaseDir()
    local scriptDir = getScriptDir()
    if scriptDir then
        return scriptDir
    end
    if lfs and lfs.writedir then
        return lfs.writedir() .. [[Scripts\dcs-glasspad\]]
    end
    return nil
end

---Return the preferred path separator used by a directory string.
---@param dir string Directory path.
---@return string sep "\\" or "/".
local function pathSeparatorFor(dir)
    return dir:match("[/\\]$") or "\\"
end

---Reset cached per-channel transmit digests and timestamps.
local function resetTransmitCache()
    lastDigest = {}
    lastSendTime = {}
end

---Load network and polling overrides from dcs_glasspad_config.lua if present.
---Falls back to built-in defaults if the config file is missing or invalid.
local function loadConfig()
    config.send_host = DEFAULT_CONFIG.send_host
    config.send_port = DEFAULT_CONFIG.send_port
    config.recv_host = DEFAULT_CONFIG.recv_host
    config.recv_port = DEFAULT_CONFIG.recv_port
    config.poll_interval = DEFAULT_CONFIG.poll_interval
    config.heartbeat_interval = DEFAULT_CONFIG.heartbeat_interval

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
        config.send_host = cfg.send_host
    end
    if type(cfg.send_port) == "number" then
        config.send_port = cfg.send_port
    end
    if type(cfg.recv_host) == "string" and cfg.recv_host ~= "" then
        config.recv_host = cfg.recv_host
    end
    if type(cfg.recv_port) == "number" then
        config.recv_port = cfg.recv_port
    end
    if type(cfg.poll_interval) == "number" and cfg.poll_interval > 0 then
        config.poll_interval = cfg.poll_interval
    end
    if type(cfg.heartbeat_interval) == "number" and cfg.heartbeat_interval > 0 then
        config.heartbeat_interval = cfg.heartbeat_interval
    end
end

---Load the shared utility library from lib/common.lua.
---@return boolean loaded True when commonLib is ready for use.
local function loadCommon()
    local baseDir = resolveBaseDir()
    if not baseDir then
        logErrorOnce("loadCommon", "unable to resolve dcs-glasspad directory")
        return false
    end
    local sep = pathSeparatorFor(baseDir)
    local commonPath = baseDir .. "lib" .. sep .. "common.lua"
    local ok, lib = pcall(dofile, commonPath)
    if not ok then
        logErrorOnce("loadCommon", lib)
        return false
    end
    if type(lib) ~= "table" then
        logErrorOnce("loadCommon", "lib/common.lua must return a table")
        return false
    end
    commonLib = lib
    return true
end

---Validate and register one aircraft module table with the runner.
---@param mod table Module table implementing matches(name) and poll(ctx, now, selfData).
---@param sourceLabel? string Optional filename or label used in error logs.
---@return boolean registered True when the module passed validation and was registered.
local function registerModule(mod, sourceLabel)
    local label = sourceLabel or "unknown"
    if type(mod) ~= "table" then
        logErrorOnce("registerModule:" .. label, "module must return a table")
        return false
    end
    if type(mod.matches) ~= "function" or type(mod.poll) ~= "function" then
        logErrorOnce("registerModule:" .. label, "module must define matches() and poll()")
        return false
    end
    if type(mod.init) == "function" and commonLib then
        local okInit, errInit = pcall(mod.init, commonLib)
        if not okInit then
            logErrorOnce("module.init:" .. label, errInit)
            return false
        end
    end
    loadedModules[#loadedModules + 1] = mod
    return true
end

---Discover and load all *.lua module scripts under modules/ in deterministic sorted order.
---Errors in an individual module file are isolated so other modules still load.
---@param overrideModulesDir? string Optional directory path override for offline testing.
local function loadModules(overrideModulesDir)
    loadedModules = {}
    activeModule = nil
    activeAircraft = nil
    activeAircraftCached = false

    if not (lfs and type(lfs.dir) == "function") then
        logErrorOnce("loadModules", "lfs.dir is unavailable")
        return
    end

    local modulesDir = overrideModulesDir
    local sep = "\\"
    if modulesDir then
        sep = modulesDir:match("[/\\]") or "\\"
    else
        local baseDir = resolveBaseDir()
        if not baseDir then
            logErrorOnce("loadModules", "unable to resolve dcs-glasspad directory")
            return
        end
        sep = pathSeparatorFor(baseDir)
        modulesDir = baseDir .. "modules" .. sep
    end

    -- Some Windows lfs builds reject trailing separators on lfs.dir(), so retry without one.
    local okIter, iter, iterState = pcall(lfs.dir, modulesDir)
    local dirBase = modulesDir
    if not okIter then
        local stripped = modulesDir:gsub("[/\\]+$", "")
        okIter, iter, iterState = pcall(lfs.dir, stripped)
        dirBase = stripped .. sep
    elseif not dirBase:match("[/\\]$") then
        dirBase = dirBase .. sep
    end
    if not okIter then
        logErrorOnce("loadModules", iter)
        return
    end

    local filenames = {}
    for entry in iter, iterState do
        if entry ~= "." and entry ~= ".." and entry:lower():match("%.lua$") then
            local fullPath = dirBase .. entry
            local isFile = true
            if type(lfs.attributes) == "function" then
                local okAttr, mode = pcall(lfs.attributes, fullPath, "mode")
                if okAttr and mode ~= nil then
                    isFile = (mode == "file")
                end
            end
            if isFile then
                filenames[#filenames + 1] = entry
            end
        end
    end

    table.sort(filenames)

    for _, filename in ipairs(filenames) do
        local fullPath = dirBase .. filename
        local okLoad, mod = pcall(dofile, fullPath)
        if not okLoad then
            logErrorOnce("loadModule:" .. filename, mod)
        else
            registerModule(mod, filename)
        end
    end
end

---Serialize a Lua payload table (or pre-encoded JSON string) and send it over UDP.
---@param payload table|string Data table to encode as JSON, or pre-serialized JSON text.
local function sendPayload(payload)
    if not sendSocket then
        return
    end
    local wire = payload
    if type(payload) ~= "string" then
        if not commonLib then
            return
        end
        wire = commonLib.encodeJsonValue(payload)
    end
    sendSocket:sendto(wire, config.send_host, config.send_port)
end

---Send a payload on channelKey when its digest changed or the heartbeat interval elapsed.
---@param channelKey string Logical channel identifier (e.g. "pilot", "copilot").
---@param digest string Lightweight fingerprint of the current frame state.
---@param now number Current DCS model time in seconds.
---@param payloadOrBuilder table|string|fun():table|string Payload or lazy builder called only on send.
---@return boolean sent True if a UDP datagram was transmitted.
local function sendIfChanged(channelKey, digest, now, payloadOrBuilder)
    if not sendSocket then
        return false
    end
    local lastSent = lastSendTime[channelKey] or -10
    if digest == lastDigest[channelKey] and (now - lastSent) < config.heartbeat_interval then
        return false
    end
    local payload = payloadOrBuilder
    if type(payloadOrBuilder) == "function" then
        payload = payloadOrBuilder()
    end
    if payload == nil then
        return false
    end
    sendPayload(payload)
    lastDigest[channelKey] = digest
    lastSendTime[channelKey] = now
    return true
end

---Build the context table passed into each aircraft module's poll() and handleCommand().
---@return table ctx Runner context table.
local function buildContext()
    return {
        config = config,
        common = commonLib,
        send = sendPayload,
        sendIfChanged = sendIfChanged,
        logErrorOnce = logErrorOnce,
    }
end

---Notify the currently active module to clear any internal per-aircraft/mission state.
local function resetActiveModule()
    if activeModule and type(activeModule.reset) == "function" then
        local ok, err = pcall(activeModule.reset)
        if not ok then
            logErrorOnce("module.reset:" .. tostring(activeModule.id or "unknown"), err)
        end
    end
end

---Resolve and cache the matching module for the player's current aircraft name.
---Caches unsupported aircraft names and nil as well so we do not rescan every frame.
---@param aircraftName string|nil Value from LoGetSelfData().Name, or nil when not in a cockpit.
---@return table|nil mod Matched module table, or nil if unsupported or out of cockpit.
local function selectModuleForAircraft(aircraftName)
    if activeAircraftCached and aircraftName == activeAircraft then
        return activeModule
    end

    resetActiveModule()
    resetTransmitCache()

    activeAircraft = aircraftName
    activeAircraftCached = true
    activeModule = nil

    if type(aircraftName) ~= "string" or aircraftName == "" then
        return nil
    end

    for _, mod in ipairs(loadedModules) do
        local okMatch, matched = pcall(mod.matches, aircraftName)
        if okMatch and matched then
            activeModule = mod
            resetActiveModule()
            return activeModule
        elseif not okMatch then
            logErrorOnce("module.matches:" .. tostring(mod.id or "unknown"), matched)
        end
    end

    return nil
end

---Drain all pending UDP command packets and forward them to DCS devices.
---Gives the active module first chance via handleCommand(ctx, data); otherwise parses
---"<deviceId>,<commandId>,<value>" or "<deviceId>,<commandId>,<value>,<count>".
local function drainCommands()
    if not recvSocket then
        return
    end
    while true do
        local data = recvSocket:receivefrom()
        if not data then
            break
        end
        local handled = false
        if activeModule and type(activeModule.handleCommand) == "function" then
            local okHandle, res = pcall(activeModule.handleCommand, moduleCtx, data)
            if not okHandle then
                logErrorOnce("module.handleCommand:" .. tostring(activeModule.id or "unknown"), res)
            elseif res then
                handled = true
            end
        end
        if not handled then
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
end

---Poll the active aircraft module and emit changed (or heartbeat) JSON datagrams.
local function pollAndSend()
    if not sendSocket or not commonLib then
        return
    end

    local now = LoGetModelTime() or 0
    if now < lastPollTime then
        -- Mission restarted; reset cached state so fresh frames go out right away.
        lastPollTime = -1
        resetTransmitCache()
        resetActiveModule()
    end

    if lastPollTime >= 0 and (now - lastPollTime) < config.poll_interval then
        return
    end
    lastPollTime = now

    local selfData = LoGetSelfData and LoGetSelfData() or nil
    if not selfData or type(selfData.Name) ~= "string" or selfData.Name == "" then
        selectModuleForAircraft(nil)
        return
    end

    local mod = selectModuleForAircraft(selfData.Name)
    if not mod then
        return
    end

    local okPoll, errPoll = pcall(mod.poll, moduleCtx, now, selfData)
    if not okPoll then
        logErrorOnce("module.poll:" .. tostring(mod.id or "unknown"), errPoll)
    end
end

---DCS callback invoked once before mission start; reloads modules and opens UDP sockets.
function LuaExportStart()
    lastLoggedErrors = {}
    loadConfig()
    loadCommon()
    loadModules()
    moduleCtx = buildContext()

    pcall(function()
        package.path = package.path .. ";.\\LuaSocket\\?.lua"
        package.cpath = package.cpath .. ";.\\LuaSocket\\?.dll"
        socketLib = require("socket")

        sendSocket = socketLib.udp()
        sendSocket:settimeout(0)

        recvSocket = socketLib.udp()
        recvSocket:setsockname(config.recv_host, config.recv_port)
        recvSocket:settimeout(0)
    end)

    lastPollTime = -1
    resetTransmitCache()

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

---DCS callback invoked once after mission stop; resets active module and closes sockets.
function LuaExportStop()
    resetActiveModule()
    activeModule = nil
    activeAircraft = nil
    activeAircraftCached = false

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

-- Bootstrap eagerly so offline checks and syntax validation inspect loaded modules immediately.
loadConfig()
loadCommon()
loadModules()
moduleCtx = buildContext()

-- Export runner helpers when loaded outside DCS (e.g. offline verification in lupa).
if LoGetModelTime == nil then
    return {
        common = commonLib,
        config = config,
        getModules = function() return loadedModules end,
        loadCommon = loadCommon,
        loadModules = loadModules,
        registerModule = registerModule,
        selectModuleForAircraft = selectModuleForAircraft,
        pollAndSend = pollAndSend,
        drainCommands = drainCommands,
        resetTransmitCache = resetTransmitCache,
        _setSocketsForTest = function(sSock, rSock)
            sendSocket = sSock
            recvSocket = rSock
        end,
        _setRecvSocketForTest = function(sock)
            recvSocket = sock
        end,
    }
end
