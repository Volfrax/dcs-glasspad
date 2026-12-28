# DCS GlassPad — Developer Guide

Technical architecture, local development workflow, and release packaging notes for **DCS GlassPad**.

*(For end-user setup instructions, see [INSTALL_EN.md](INSTALL_EN.md) / [INSTALL_CN.md](INSTALL_CN.md) or the main [README.md](../README.md).)*

## Architecture & How It Works

1. **DCS Lua Export (`lua/`)**  
   Hooks cleanly into `Saved Games\DCS\Scripts\Export.lua` alongside `DCS-ExportScript`, SRS, Tacview, etc.
   - `lua/dcs_glasspad_export.lua` — Global runner that manages `Export.lua` chaining, localhost UDP sockets (`127.0.0.1:26130` outbound / `127.0.0.1:26131` inbound), per-frame command draining, and automatic module discovery from `modules/*.lua`.
   - `lua/dcs_glasspad_config.lua` — Global UDP host/port and polling interval configuration shared across all modules.
   - `lua/lib/common.lua` — Shared Lua 5.1 utilities (JSON encoder, `list_indication()` parser, safe argument/radio/param/heading readers).
   - `lua/modules/c130j.lua` — C-130J-30 module script reading Pilot/Copilot CNI-MU text (`list_indication(8/9)`), annunciators (`EXEC`, `DSPY`, `MSG`, `FAIL`, `OFST`), AP/REF/AFCS telemetry, radio power states, and selected cockpit parameters. Add future aircraft by dropping a new `*.lua` module file into `lua/modules/` implementing `matches(aircraftName)` and `poll(ctx, now, selfData)`.
2. **Page Schema & Defaults (`data/`)**
   - `data/cni_pages.json` — Layout catalog for all 144 C-130J CNI-MU pages, auto-generated from the module's own Lua page scripts via `tools/build_schema.py` (no DCS install files are modified).
   - `data/vanilla_defaults.json` — Recorded Hot Start toggle defaults used to initialize guesses in Vanilla (unpatched) mode.
3. **Backend & Desktop Launcher (`backend/`)**
   - `backend/app.py` — FastAPI server serving the active module selected in the launcher, pushing live updates over WebSocket, and exposing health/API routes.
   - `backend/dcs_bridge.py` — Localhost UDP bridge between DCS Lua and FastAPI.
   - `backend/gui.py` & `backend/gui_strings.py` — Bilingual Tkinter desktop launcher (server controls, DCS path detection, mode switching, Virtual Display toggles).
   - `backend/dcs_manager.py` — Installs/removes `Export.lua` hooks, manages MonitorSetup viewport injections, and applies/reverts the optional `CNI_MU/definitions.lua` patch.
   - `backend/display_probe.py` & `backend/viewport_stream.py` — Screen-capture highlight probing and optional live viewport streaming for Display Export mode.
   - `backend/vdd_manager.py` — Installs, enables, disables, and removes the bundled Virtual Display Driver (`drivers/vdd/`).
   - `backend/highlight_tracker.py`, `backend/protocol.py`, `backend/schema.py` — `list_indication()` parser, page aligner, and multi-tier highlight resolver.
4. **Tablet / Browser Frontend (`frontend/`)**  
   Full-screen touch-friendly bezel with CNI-MU keys, LSKs, annunciators, seat switcher (`PILOT` / `COPILOT`), Autopilot/AFCS strip (`frontend/ap_panel.js`), PWA manifest/icons, and direct tap-to-calibrate on unsettled toggle options.

## Toggle Highlight Modes (Technical)

Because DCS assigns random UUIDs to most CNI-MU elements and omits font-size / inverted-box flags from `list_indication()`, DCS GlassPad supports three modes:

1. **None / Vanilla (IC-safe, no game-file edits):**
   - **Concretely proven (locked, no `?`):** spelling/presence differences (`ADF` vs `ADF/ `, `GUARD`, `scratch_error`), external DCS radio power (`is_on`) and `list_cockpit_params()` cross-checks (`IFF_MODE_1/2/4`, `IFF_MIC_IDENT`, `AUTONAV_STATE`, `MASTER_AV_STATE`, `UHF1/2_GUARD_RCV`), binary complementary flips derived from proven states, reordered active table cells (e.g. `TOLD LANDING DATA` flaps row), and **3+ option rotary elimination** (e.g. `GPS/LAST/REF`, `A/B/C/D`).
   - **Best-guess fallback (marked with `?`, always tappable):** initialized from `data/vanilla_defaults.json` and aircraft-default priorities, flips automatically when DCS swaps GUIDs, and never overrides proven states. Use **RESET** to restore default guesses on the current page.
2. **Display Export (IC-safe):**
   - Injects small C-130J-only viewports into the active MonitorSetup file and probes pixel regions (`backend/display_probe.py`) to determine exact highlight state without touching DCS installation files.
   - Optionally pairs with the bundled MIT-licensed Virtual Display Driver (`drivers/vdd/`) managed by `backend/vdd_manager.py` so the viewport strip renders off-screen.
3. **Game Patch (fails IC while applied):**
   - Appends a reversible Lua 5.1 block to `Mods\aircraft\C130J\Cockpit\Scripts\CNI_MU\definitions.lua` (via `backend/dcs_manager.py`; standalone copy kept in `tools/patch_dcs_c130j.bat`).
   - Encodes each `ceStringPoly` element's style flags (`invert`, `large`, `toggle_on`) and 0-based per-page creation index into the first 12 hex digits of its GUID (`{C130CA5E-<F><IDX3>-...}`), keeping the trailing 80 random bits, `cni_title`/`cni_scratchpad` names, element order, and text intact.
   - Unpatching strips only the delimited block and restores the exact original file byte-for-byte (no backup files are written inside `Cockpit\Scripts\`).
   - DCS updates and repairs reset the file back to stock.

## Running from Source

### 1. Hook the Lua Export Script
Copy the contents of `lua/` (`dcs_glasspad_export.lua`, `dcs_glasspad_config.lua`, `lib/`, and `modules/`) into `Saved Games\DCS\Scripts\dcs-glasspad\`, then append to `Saved Games\DCS\Scripts\Export.lua`:
```lua
pcall(function() dofile(lfs.writedir()..[[Scripts\dcs-glasspad\dcs_glasspad_export.lua]]) end)
```
*(Or use the launcher GUI's **Apply Mode** button.)*

### 2. Configure Hosts & Ports (Optional)
- Server settings live in `config.ini` (HTTP bind host/port and DCS UDP ports).
- DCS Lua settings live in `lua/dcs_glasspad_config.lua` (loaded automatically from the same directory as `dcs_glasspad_export.lua`).

### 3. Run the Launcher or Backend
Using the `dcs-web-export` conda environment:
```powershell
conda activate dcs-web-export
python run_server.py        # Launch GUI + server
python -m backend.app       # Run FastAPI backend directly (headless)
```
Or without activating:
```powershell
& python run_server.py
```

### 4. Open in a Browser
1. Use the **Web URL** shown in the launcher or console (e.g. `http://192.168.1.42:8130`).
2. Allow **TCP port 8130** inbound for **Private networks** in Windows Defender Firewall if accessing from another device on the LAN.

## Building a Standalone Release (`.exe` + `.zip`)

Build the single-file Windows executable together with `config.ini`, the DCS Saved Games script package, the bundled Virtual Display Driver (`drivers/vdd/`), and bilingual install guides:
```powershell
& python build.py
```
Available flags:
- `--no-clean` — reuse PyInstaller's build cache for faster iterative rebuilds.
- `--no-zip` — assemble `dist/dcs-glasspad/` without creating `dist/dcs-glasspad.zip`.
- `--icons-only` — regenerate Windows `.ico`, favicons, and PWA PNG icons from `assets/logo.svg` and `assets/logo_transparent.svg`.
- `--name <name>` / `--output-dir <path>` — override release name or destination directory.

This outputs `dist/dcs-glasspad/` and `dist/dcs-glasspad.zip`.

## After a DCS C-130J Update

If a module patch updates any CNI-MU page layouts, regenerate `data/cni_pages.json`:
```powershell
conda activate dcs-web-export
python tools/build_schema.py
```
Pass `--dcs-c130j-scripts "<path-to-Cockpit\Scripts>"` if DCS is installed elsewhere.

To re-record Hot Start toggle defaults for Vanilla mode (with Game Patch enabled):
```powershell
conda activate dcs-web-export
python tools/record_defaults.py
```

## Project Structure

- `assets/` — source SVG/ICO branding assets.
- `backend/` — FastAPI server, UDP bridge, desktop launcher GUI, DCS mode manager, display probe, viewport streamer, VDD manager, and highlight tracker.
- `data/` — `cni_pages.json` (generated layout catalog for all 144 CNI-MU pages) and `vanilla_defaults.json`.
- `docs/` — bilingual player install guides (`INSTALL_EN.md`, `INSTALL_CN.md`) and this developer guide (`DEVELOPMENT.md`).
- `drivers/vdd/` — bundled MIT-licensed Virtual Display Driver (`MttVDD.*`, `vdd_settings.xml`, `LICENSE_VDD.txt`).
- `frontend/` — tablet/browser web UI (`index.html`, `app.js`, `ap_panel.js`, `styles.css`, fonts, textures, icons, PWA manifest).
- `lua/` — global export runner (`dcs_glasspad_export.lua`), config (`dcs_glasspad_config.lua`), shared helpers (`lib/common.lua`), and aircraft modules (`modules/c130j.lua`).
- `tools/` — developer utilities (`build_schema.py`, `record_defaults.py`, `patch_dcs_c130j.bat`, `migrate_from_web_cni.bat`).
- `build.py` — PyInstaller build, icon generator, release assembler, and zip packager.
- `config.ini` — server host/port and DCS UDP configuration file.
- `run_server.py` — PyInstaller entry point launching the GUI/server.

## License

- **DCS GlassPad:** [GNU Affero General Public License v3.0 (AGPL-3.0)](../LICENSE).
- **Bundled Virtual Display Driver (`drivers/vdd/`):** [MIT License](../drivers/vdd/LICENSE_VDD.txt).
