# DCS GlassPad — Installation Guide

Use DCS cockpit panels (currently **C-130J-30 CNI-MU**) on your tablet or another browser over your LAN. By default, no DCS game files are modified. *(Optional Display Export and Game Patch modes are built right into the launcher if you want exact toggle highlights.)*

## What's Inside

```text
dcs-glasspad/
├── dcs-glasspad.exe             # Launcher & server app you run on your PC
├── config.ini                   # Optional address/port & saved preferences
├── patch_dcs_c130j.bat          # Optional standalone C-130J patch/unpatch helper
├── migrate_from_web_cni.bat     # One-time cleanup tool for older dcs-web-cni installs
├── INSTALL_EN.md                # This guide
├── INSTALL_CN.md                # Chinese guide (中文安装指南)
└── DCS_Saved_Games/
    ├── ADD_TO_Export.lua.txt    # Optional manual Export.lua snippet
    └── Scripts/
        └── dcs-glasspad/        # Global export runner + lib/ + modules/ (installed by launcher)
            ├── dcs_glasspad_export.lua
            ├── dcs_glasspad_config.lua
            ├── lib/common.lua
            └── modules/c130j.lua
```

## Quick Setup (Recommended: Launcher GUI)

1. Extract this whole folder somewhere you'll keep it (for example, `C:\Games\dcs-glasspad\`).
2. Double-click **`dcs-glasspad.exe`**. If Windows Firewall prompts, allow access on **Private networks**.
3. Confirm your **Saved Games** and **DCS Install** folders (auto-detected on startup).
4. Choose your **Module** (currently `C-130J-30`) and **Highlight Mode**:
   - **None:** Base export script only — Integrity Check safe, leaves game files untouched.
   - **Display Export:** Integrity Check safe — adds a small C-130J-only strip to the lower-right of your main monitor while flying the C-130J.
   - **Game Patch:** Exact highlights without adding anything to your screen (strict multiplayer servers may flag Integrity Check; DCS updates reset it).
5. Click **Apply Mode**. *(Upgrading from the older `dcs-web-cni`? Run `migrate_from_web_cni.bat` once first to clean up old hooks/patches.)*
6. On your tablet or another PC on the **same LAN**, open the **Web URL** shown in the launcher (for example, `http://192.168.1.42:8130`).

## Quick Usage (C-130J-30)

- **Switch seats:** Tap **`PILOT`** or **`COPILOT`** at the top.
- **Options with `?`:** If the highlight doesn't match your cockpit, tap the **option text** directly (not the side button) to flip it.
- **`RESET`:** Clears your manual taps on the current page.

## Manual Export Script Setup (Optional)

If you prefer not to let the launcher touch `Saved Games`:

1. Copy `DCS_Saved_Games\Scripts\dcs-glasspad\` into `Saved Games\DCS\Scripts\`.
2. Append this line to the bottom of `Saved Games\DCS\Scripts\Export.lua` (do **not** delete lines for SRS, Tacview, WinWing, etc.):
   ```lua
   pcall(function() dofile(lfs.writedir()..[[Scripts\dcs-glasspad\dcs_glasspad_export.lua]]) end)
   ```

## Changing Ports (Optional)

If a default port conflicts with another app, edit `config.ini` next to `dcs-glasspad.exe` and click **Apply Mode** (or update `Saved Games\DCS\Scripts\dcs-glasspad\dcs_glasspad_config.lua` to match):

| Setting | `dcs_glasspad_config.lua` | `config.ini` | Default |
|---|---|---|---|
| DCS → App | `send_host` / `send_port` | `[dcs] recv_host` / `recv_port` | `127.0.0.1:26130` |
| App → DCS | `recv_host` / `recv_port` | `[dcs] send_host` / `send_port` | `127.0.0.1:26131` |
| Browser address | *(not used)* | `[server] host` / `port` | `0.0.0.0:8130` |

## Common Issues

- **Page won't load on tablet/browser:** Make sure both devices are on the same LAN (not a guest network), and allow **TCP port `8130`** (or your custom port) for **Private networks** in Windows Defender Firewall.
- **`SERVER OFFLINE`:** Make sure `dcs-glasspad.exe` is running and the URL matches what's shown in the launcher.
- **`NO DCS DATA`:** Make sure you are in a C-130J-30 cockpit, clicked **Apply Mode**, and restarted the DCS mission afterward.
- **Antivirus warning:** The executable is unsigned, so Windows Defender or antivirus tools may prompt on first run. Allow/whitelist the folder if prompted.
