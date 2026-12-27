---Shared Lua 5.1 utilities for DCS GlassPad export modules.
---Provides JSON serialization, list_indication() block parsing, and safe
---wrappers for reading DCS panel arguments, radios, cockpit params, and heading.

---@class DcsGlassPadCommon
---@field IND_SEPARATOR string Separator line emitted by DCS list_indication().
---@field trimString fun(s: string): string
---@field encodeJsonString fun(str: string): string
---@field encodeJsonValue fun(value: any): string
---@field parseIndicationBlocks fun(raw: string): { name: string, val: string }[]
---@field readArg fun(argId: integer, deviceId?: integer): number|nil
---@field readArgs fun(argMap: table<string, integer>, deviceId?: integer): table<string, number>
---@field readRadios fun(radioDevices: { name: string, id: integer }[]): table<string, table>
---@field readSelectedParams fun(paramKeys: table<string, boolean>): table<string, string|number>
---@field readMagneticHeading fun(): number|nil
local M = {}

---Exact dashed separator line emitted between elements by DCS list_indication().
M.IND_SEPARATOR = "-----------------------------------------"

---Trim leading and trailing ASCII whitespace from a string.
---@param s string Input string.
---@return string trimmed Trimmed string.
function M.trimString(s)
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

---Escape a Lua string as a valid JSON string literal.
---@param str string Input string to encode.
---@return string jsonStr Double-quoted JSON string.
function M.encodeJsonString(str)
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

---Encode a Lua table or primitive into a compact JSON string.
---@param value any Value to encode (table, string, number, boolean, or nil).
---@return string json Serialized JSON text.
function M.encodeJsonValue(value)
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
        return M.encodeJsonString(value)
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
                parts[i] = M.encodeJsonValue(value[i])
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, v in pairs(value) do
                table.insert(parts, M.encodeJsonString(tostring(k)) .. ":" .. M.encodeJsonValue(v))
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return "null"
end

---Parse raw DCS list_indication() output into ordered { name, val } entries.
---Strips tree-structure markers ("children are {" and trailing "}") cleanly.
---@param raw string Raw text returned by list_indication().
---@return { name: string, val: string }[] entries Ordered list of indicator entries.
function M.parseIndicationBlocks(raw)
    local entries = {}
    if type(raw) ~= "string" or raw == "" then
        return entries
    end
    local pos = 1
    while true do
        local sIdx, eIdx = raw:find(M.IND_SEPARATOR, pos, true)
        if not sIdx then
            break
        end
        local nextIdx = raw:find(M.IND_SEPARATOR, eIdx + 1, true)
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
            local name = M.trimString(lines[1])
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

---Safely read a single draw argument value from a DCS cockpit device.
---@param argId integer Draw argument ID to query.
---@param deviceId? integer Optional device ID (defaults to 0, the main panel).
---@return number|nil value Numeric argument value, or nil if unavailable.
function M.readArg(argId, deviceId)
    if type(GetDevice) ~= "function" then
        return nil
    end
    local dev = GetDevice(deviceId or 0)
    if type(dev) ~= "table" or type(dev.get_argument_value) ~= "function" then
        return nil
    end
    local ok, val = pcall(dev.get_argument_value, dev, argId)
    if ok and type(val) == "number" then
        return val
    end
    return nil
end

---Safely read a named map of draw argument values from a DCS cockpit device.
---Missing devices or failed reads default each key to 0 so payloads stay consistent.
---@param argMap table<string, integer> Map of logical name to draw argument ID.
---@param deviceId? integer Optional device ID (defaults to 0, the main panel).
---@return table<string, number> values Map of logical name to numeric argument value.
function M.readArgs(argMap, deviceId)
    local result = {}
    local dev = (type(GetDevice) == "function") and GetDevice(deviceId or 0) or nil
    if type(dev) ~= "table" or type(dev.get_argument_value) ~= "function" then
        for name, _ in pairs(argMap) do
            result[name] = 0
        end
        return result
    end
    for name, argId in pairs(argMap) do
        local ok, val = pcall(dev.get_argument_value, dev, argId)
        result[name] = (ok and type(val) == "number") and val or 0
    end
    return result
end

---Probe power state, frequency, and modulation from a list of DCS radio devices.
---Each getter is guarded with type() + pcall so devices lacking methods emit {}.
---@param radioDevices { name: string, id: integer }[] Radio device specs to probe.
---@return table<string, table> radios Map of radio name to state table.
function M.readRadios(radioDevices)
    local radios = {}
    if type(GetDevice) ~= "function" or type(radioDevices) ~= "table" then
        return radios
    end
    for _, item in ipairs(radioDevices) do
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
---@param paramKeys table<string, boolean> Set of cockpit parameter keys to keep.
---@return table<string, string|number> params Filtered cockpit parameters.
function M.readSelectedParams(paramKeys)
    local out = {}
    if not list_cockpit_params or type(paramKeys) ~= "table" then
        return out
    end
    local raw = list_cockpit_params()
    if type(raw) ~= "string" then
        return out
    end
    for line in raw:gmatch("[^\r\n]+") do
        local key, val = line:match("^([^:]+):(.*)$")
        if key and paramKeys[key] then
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

---Read the aircraft's current magnetic heading in degrees [0.0, 360.0) via Export API.
---@return number|nil hdg Magnetic heading in degrees (0.1° precision), or nil if unavailable.
function M.readMagneticHeading()
    if type(LoGetMagneticYaw) ~= "function" then
        return nil
    end
    local ok, rad = pcall(LoGetMagneticYaw)
    if not ok or type(rad) ~= "number" or rad ~= rad or rad == math.huge or rad == -math.huge then
        return nil
    end
    local deg = (math.deg(rad) % 360 + 360) % 360
    local rounded = math.floor(deg * 10 + 0.5) / 10
    if rounded >= 360 then
        rounded = 0.0
    end
    return rounded
end

return M
