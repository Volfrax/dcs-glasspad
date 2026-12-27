---Global configuration table for the DCS GlassPad export runner.
---Keep this file in the same folder as dcs_glasspad_export.lua.
---Applies to all aircraft modules under modules/; changes take effect the next
---time a mission starts (no DCS restart needed).

---@class DcsGlassPadConfig
---@field send_host string Destination IP where DCS sends telemetry JSON (pair with [dcs] recv_host in config.ini).
---@field send_port integer Destination UDP port where DCS sends telemetry JSON (pair with [dcs] recv_port in config.ini).
---@field recv_host string Local IP DCS binds to listen for button commands (pair with [dcs] send_host in config.ini).
---@field recv_port integer Local UDP port DCS listens on for button commands (pair with [dcs] send_port in config.ini).
---@field poll_interval number Seconds between outbound display updates (0.05 = 20 Hz).
---@field heartbeat_interval number Seconds between periodic resend frames so newly opened browsers sync immediately.

---@type DcsGlassPadConfig
local config = {
    -- Pair these hosts and ports with the [dcs] section in config.ini.
    send_host = "127.0.0.1",
    send_port = 26130,

    recv_host = "127.0.0.1",
    recv_port = 26131,

    poll_interval = 0.05,
    heartbeat_interval = 1.0,
}

return config
