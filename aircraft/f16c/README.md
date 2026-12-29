# F-16C Block 50 — Volfrax (experimental)

A community-contributed F-16C Block 50 touch panel for DCS GlassPad.

**Created by Volfrax and ChatGPT (AI-assisted).**

> **Status — work in progress.** The MFD and EHSI pictures in this module are **obtained by display capture, not produced by a final or native cockpit-texture path**. DCS exports three instruments through a dedicated MonitorSetup profile; Windows Graphics Capture reads only those three exported tiles from the DCS window and the browser displays them. The implementation is being shared as an experimental contribution for review and testing. Real-device Safari, live RWR angles and some DCS controls still need verification.

## What is included

- A complete `aircraft/f16c/` plugin: F-16C control commands, the DED page-position map, a Lua exporter, the frontend and a `DisplayExportSpec` extension.
- MFD LEFT, MFD RIGHT and EHSI video from DCS's own viewports. No DCS game files or cockpit scripts are modified. A free edge around the DCS render window is required; no physical second screen or virtual display driver is required.
- An optional display-export layout for F-16C: the DCS window is made large enough to hold a 3 × 1 instrument strip just outside the occupied desktop, and only those tiles are copied to PNG frames at a target of 30 FPS. Mouse, keyboard and DCS renderer hot paths are not patched. ReShade and VDD are not required or used.
- Touch controls for the ICP/comm/nav panel, dual MFD bezels, RWR/EWS and fuel panel, plus the wing/centre selector. Tap a detent or drag a switch; short keys keep a 130 ms minimum press. The original F-16C fonts are retained.
- Three looks on the same fixed-aspect canvas: classic (default), `?style=glasspad` and `?style=clean`. The clean style needs no texture assets.
- DED fields derived from the local F-16C page definitions (25 × 5 grid, 95 page definitions at the time of writing). Unknown fields display `!`; custom/updated DCS pages may need the table regenerated.

### Known limitations

- **Experimental video path.** MFD/EHSI quality is the quality of the DCS display export captured from the window; this is not the final native frame source or the final quality. The development work toward a screen-free/raw-texture output is separate from this PR.
- **RWR is simplified.** It shows target type/status and bearing only when DCS makes the data available. It first reads `LoGetTWSInfo`; if that is unavailable, it can read populated `RWR_CONTACT` parameters only for matching slots and only when symbols and counts agree. Otherwise it labels contacts `NO BRG` or `UNPAIRED` instead of inventing a direction. The exact F-16 bearing availability and sign convention still need flight verification.
- Some cockpit controls (for example BRT, CONT and FLIR) may not be modelled by DCS itself. The 30 FPS target has been exercised with synthetic streams in Edge; physical iPad Safari, a long real flight, multiplayer Integrity Check and other GPUs are not yet validated.
- The DED map and the classic hardware image are derived/contributed assets; see [Credits and assets](#credits-and-assets).

## Requirements

- Windows 10/11 x64 and DCS World with the F-16C module.
- Python 3.12 x64 with the repository requirements (`pip install -r requirements.txt`, including `windows-capture`).
- An F-16C display export needs a free edge around the primary display and DCS accepting a window larger than it. If all four edges are occupied, controls still work but video is unavailable.

## Running

From the repository root:

```powershell
python run_server.py --aircraft f16c
```

With DCS closed, choose **F-16C Block 50 - Volfrax** and **Display Export**, then apply. The launcher's **Check displays** button reports the proposed off-desktop strip. Start GlassPad before DCS and keep `config.ini`'s `[aircraft] default = f16c`. Leave the single-monitor `1camera` profile intact: a separate `glasspad_f16c.lua` MonitorSetup profile is created, and the previous graphics options are restored when mode **None** is applied. Restore the F-16C dedicated profile before changing another module's display export.

Open `http://<PC-LAN-IP>:8130/aircraft/f16c/` (or the active `/` when it is the default aircraft). This is a private-LAN controller; do not expose it to the internet. `?style=glasspad` selects the upstream palette and `?style=clean` removes textures. A hardware-accelerated browser is recommended.

## How it works / host additions

The aircraft directory follows the normal GlassPad plugin contract (`AircraftModule` / `AircraftBackend`). In addition, this PR proposes generic hooks for modules that want to own their video source and display-profile layout. There is no F-16-specific code in `backend/`:

- `backend/dcs_manager.py`: a module can declare `DisplayExportSpec` with `edge_plan`, `edge_script`, `describe`, and `legacy_script` callbacks. The manager owns all MonitorSetup/options writes, backs up the four changed options, uses module-scoped profiles/markers, and keeps other aircraft's profiles intact.
- `backend/app.py`: optional backend callbacks `set_selected`, `require_match`, `release_client`, and `stream_window` let a module maintain its window only when selected, gate commands to matching telemetry, release stuck controls on disconnect, and provide its own pull-paced stream.
- `backend/gui.py`: shows a module-provided display diagnostic button for such modules and avoids VDD shutdown handling when the module does not use VDD.
- `requirements.txt`: adds the optional Windows-only capture binding. The C-130J path and its stock VDD/live-feed path are unchanged.

The F-16 display code lives in `aircraft/f16c/display.py`; controls are resolved by name in `aircraft/f16c/commands.py` rather than accepting raw device IDs. The Lua module is read-only: it only reports cockpit indications/parameters and never updates DCS files.

## Validation snapshot

Before this PR was opened, the branch was exercised with synthetic DCS Lua/UDP input, a synthetic three-tile video feed and headless Edge. Tests covered 27 viewport sizes, 40 MFD OSBs, 11 detents, touch/mouse drags, DED text regions, display-profile round-trip/enable/disable in temporary DCS directories, and an approximately 30 FPS simulated stream. The upstream strict JavaScript type check is run on the final PR tree. These are **simulation results only**; they are not a claim that DCS or an iPad has passed final acceptance.

## Credits and assets

- **Authors:** Volfrax and ChatGPT (AI-assisted implementation and review). Contributed under the repository's **AGPL-3.0** license.
- `frontend/hardware.png`: supplied/authorised by Volfrax for inclusion and redistribution under the project's AGPL-3.0 license (confirmed by Volfrax before this PR was opened). The classic paint uses only unlabelled hardware shapes from that image; all live instrument values are drawn from data/video.
- Shared powder-coat/metal textures, fonts, layout constraints and plugin conventions come from the upstream project. DED positions and F-16 command/argument mappings are derived from the locally installed DCS F-16C cockpit definitions; review them against the DCS version you use.

This module is not affiliated with or endorsed by Eagle Dynamics. See the repository [LICENSE](../../LICENSE).
