# DCS GlassPad

A lightweight, **100% Integrity-Check-safe** browser-based cockpit display and control pad for DCS World, designed to run on any tablet or browser over your local network. Currently supports **C-130J-30 (CNI-MU)**.

## How It Works

1. **DCS Lua Export (`lua/`)**  
   Hooks cleanly into `Saved Games\DCS\Scripts\Export.lua` alongside `DCS-ExportScript`, SRS, Tacview, etc.
   - `lua/dcs_glasspad_export.lua` — Global runner that manages `Export.lua` chaining, localhost UDP sockets (`127.0.0.1:26130` outbound / `127.0.0.1:26131` inbound), per-frame command draining, and automatic module discovery from `modules/*.lua`.
   - `lua/dcs_glasspad_config.lua` — Global UDP host/port and polling interval configuration shared across all modules.
   - `lua/lib/common.lua` — Shared Lua 5.1 utilities (JSON encoder, `list_indication()` parser, safe argument/radio/param/heading readers).
   - `lua/modules/c130j.lua` — C-130J-30 module script reading Pilot/Copilot CNI-MU text (`list_indication(8/9)`), annunciators (`EXEC`, `DSPY`, `MSG`, `FAIL`, `OFST`), AP/REF/AFCS telemetry, radio power states, and selected cockpit parameters. Add future aircraft by dropping a new `*.lua` module file into `lua/modules/` implementing `matches(aircraftName)` and `poll(ctx, now, selfData)`.
2. **Page Schema (`data/cni_pages.json`)**  
   Auto-generated from the C-130J module's own Lua page scripts via `tools/build_schema.py` — no DCS install files are modified.
3. **FastAPI Backend (`backend/`)**  
   Serves the active module selected in the desktop launcher (`/` resolves from the backend's active module), matches live text streams against the 144 page layouts, resolves toggle highlights, and pushes live updates to browsers via WebSocket.
4. **Tablet / Browser Frontend (`frontend/`)**  
   Full-screen touch-friendly bezel with all CNI-MU keys, LSKs, annunciators, seat switcher (`PILOT` / `COPILOT`), and **direct tap-to-calibrate** on unsettled toggle options.

## Toggle Highlight Handling

Because DCS assigns random UUIDs to most CNI-MU elements and omits font-size / inverted-box flags from `list_indication()`, identical-text toggles are handled in two tiers:

1. **Concretely proven (locked, no `?`):**
   - Spelling / presence differences (e.g. `ADF` vs `ADF/ `, `GUARD`, `scratch_error`).
   - External DCS radio power (`is_on`) and `list_cockpit_params()` cross-checks (`IFF_MODE_1/2/4`, `IFF_MIC_IDENT`, `AUTONAV_STATE`, `MASTER_AV_STATE`, `UHF1/2_GUARD_RCV`), plus binary complementary flips derived *only* from those proven states.
   - Reordered active cells on tables (e.g. `TOLD LANDING DATA` flaps row).
   - **3+ option rotary elimination** (e.g. `GPS/LAST/REF` or `A/B/C/D`): turning the rotary leaves unselected GUIDs unchanged, mathematically proving the active option and automatically upgrading the group from guessed → proven.
2. **Best-guess fallback (marked with `?`, always tappable):**
   - Every non-deterministic toggle immediately highlights a sensible aircraft-default option (e.g. `OFF`, `STBY`, `SAFE`, `SLAVE`, `GPS`, `A`) and automatically flips when DCS swaps its GUIDs.
   - A small out-of-flow `?` marks non-deterministic toggles without shifting page layout.
   - **Tap directly on any option text** (not the side LSK) to switch the active guess — even after prior taps, since a user can tap the wrong one by mistake.
   - User taps never mark a toggle as proven; use **RESET** in the top bar to restore default guesses on the current page without clearing concretely proven state.

### Optional DCS Patch (`tools/patch_dcs_c130j.bat`)

For exact, zero-`?` highlights on every page (in single-player or non-IC multiplayer), we also provide a zero-dependency PowerShell/batch patcher (`tools/patch_dcs_c130j.bat`) that appends a small Lua block to `Mods\aircraft\C130J\Cockpit\Scripts\CNI_MU\definitions.lua`.

- **How it works:** Encodes each text element's style flags (`invert`, `large`, `toggle_on`) and creation index into the first 12 hex digits of its GUID (`{C130CA5E-<F><IDX3>-...}`), keeping the trailing 80 random bits, `cni_title`/`cni_scratchpad` names, element order, and text intact. The backend detects patched GUIDs automatically.
- **Usage:** Double-click `patch_dcs_c130j.bat` (or run `patch_dcs_c130j.bat status | patch | unpatch [--dcs-dir "<DCS root>"]`). No extra backup files are written into DCS; `unpatch` restores the exact original file byte-for-byte.
- **Implications:**
  - Modifies a DCS install file, so **it fails Multiplayer Integrity Check (IC)** while patched. Unpatch before joining IC-enforced servers.
  - DCS updates and repairs overwrite the file back to vanilla — re-run the patch afterward if desired.
  - Completely optional; leaving DCS unpatched keeps everything IC-safe.

## Migrating from `dcs-web-cni`

If you previously installed the old `dcs-web-cni` scripts, display export, or patch, run `tools/migrate_from_web_cni.bat` once to remove all legacy hooks and patches cleanly (without touching SRS, Tacview, or custom MonitorSetup viewports), then launch **DCS GlassPad** and click **Apply Mode**.

## Quick Start

### 1. Hook the Lua Export Script
Copy the contents of `lua/` (`dcs_glasspad_export.lua`, `dcs_glasspad_config.lua`, `lib/`, and `modules/`) into `Saved Games\DCS\Scripts\dcs-glasspad\`, then append to `Saved Games\DCS\Scripts\Export.lua`:
```lua
pcall(function() dofile(lfs.writedir()..[[Scripts\dcs-glasspad\dcs_glasspad_export.lua]]) end)
```
*(Or simply use the desktop launcher's **Apply Mode** button.)*

### 2. Configure Hosts & Ports (Optional)
- Server settings live in `config.ini` (HTTP bind host/port and DCS UDP ports).
- DCS Lua settings live in `lua/dcs_glasspad_config.lua` (loaded automatically from the same directory as `dcs_glasspad_export.lua`).

### 3. Run the FastAPI Server
Using the `dcs-web-export` conda environment:
```powershell
conda activate dcs-web-export
python -m backend.app
```
Or without activating:
```powershell
& "C:\Users\Omelette\miniconda3\envs\dcs-web-export\python.exe" -m backend.app
```

### 4. Open on Your iPad (Same LAN)
1. Use the **iPad / LAN** URL printed on startup (e.g. `http://192.168.1.42:8130`).
2. *(Optional)* Tap **Share → Add to Home Screen** for a full-screen bezel-less CNI-MU.
3. If the iPad cannot connect, allow **TCP port 8130** inbound for **Private networks** in Windows Defender Firewall.

## Building a Standalone Release (`.exe` + `.zip`)

Build a single-file Windows executable together with `config.ini`, `patch_dcs_c130j.bat`, `migrate_from_web_cni.bat`, the DCS Saved Games script package, and bilingual install guides:
```powershell
& "C:\Users\Omelette\miniconda3\envs\dcs-web-export\python.exe" build.py
```
This outputs `dist/dcs-glasspad/` and `dist/dcs-glasspad.zip`.

- English install guide: [docs/INSTALL_EN.md](docs/INSTALL_EN.md)
- Chinese install guide: [docs/INSTALL_CN.md](docs/INSTALL_CN.md)

## After a DCS C-130J Update

If a module patch updates any CNI-MU page layouts, regenerate `data/cni_pages.json`:
```powershell
conda activate dcs-web-export
python tools/build_schema.py
```
Pass `--dcs-c130j-scripts "<path-to-Cockpit\Scripts>"` if DCS is installed elsewhere.

## Project Structure

- `config.ini` — server host/port and DCS UDP configuration file.
- `run_server.py` — thin entry point used by PyInstaller.
- `build.py` — builds the standalone `.exe`, release folder, and `.zip` archive.
- `lua/dcs_glasspad_export.lua` — global DCS Export runner (UDP sockets, command drain, dynamic module loader).
- `lua/dcs_glasspad_config.lua` — global DCS-side UDP host/port and polling config table.
- `lua/lib/common.lua` — shared Lua 5.1 helper library (JSON, indication parser, device readers).
- `lua/modules/c130j.lua` — C-130J-30 export module (add future aircraft modules here).
- `docs/INSTALL_EN.md` & `docs/INSTALL_CN.md` — bilingual player installation guides.
- `tools/patch_dcs_c130j.bat` — optional zero-dependency patch/unpatch script for exact CNI-MU highlight & font-size reporting (fails IC while applied).
- `tools/migrate_from_web_cni.bat` — one-time cleanup tool for older `dcs-web-cni` installs.
- `tools/build_schema.py` — sandboxed Lua schema generator (uses `lupa`).
- `data/cni_pages.json` — generated layout catalog for all 144 CNI-MU pages.
- `backend/` — FastAPI server, UDP bridge, page matcher, display probe, and highlight tracker.
- `frontend/` — tablet/browser-friendly HTML/CSS/JS web UI with PWA metadata.
