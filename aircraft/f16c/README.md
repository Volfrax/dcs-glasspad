# F-16C Block 50 — Volfrax (experimental)

A community-contributed **F-16C Block 50** touch panel for DCS GlassPad. It turns a tablet or another browser into a supplementary set of F-16C cockpit controls while DCS is running.

**Created by Volfrax and ChatGPT (AI-assisted).**

> [!IMPORTANT]
> **Status — work in progress / not the final result.** The **MFD and EHSI pictures are obtained by display capture**: DCS exports three instruments through a dedicated MonitorSetup profile; Windows Graphics Capture reads those three exported tiles from the DCS window and the browser displays them. This is an experimental, interim display-capture path, **not** a final result or a native cockpit-texture implementation. Real-device Safari, live RWR angles and some DCS controls still need verification.

## Preview / 效果图

All images below are **rendered previews using simulated telemetry and placeholder instrument images**, to show the panel layout and the three visual styles. They are not live-flight screenshots. In use, the MFD and EHSI glass is filled by DCS's display-export feed.

### Default classic panel

![Classic F-16C panel — main view](docs/preview/classic-main.png)

### Expand ICP / DED

Tap the bracket button in the lower-right corner of the ICP area (visible in the main view). It enlarges the ICP and DED together, exposes the four thumbwheels and auxiliary switches, and keeps RWR and fuel at the right. Tap the upper-right bracket button to return.

![Classic F-16C panel — expanded ICP and DED](docs/preview/classic-expanded-icp.png)

### Other styles

| Upstream GlassPad palette — add `?style=glasspad` | No textures — add `?style=clean` |
|---|---|
| ![GlassPad-palette F-16C panel](docs/preview/glasspad-main.png) | ![Clean F-16C panel](docs/preview/clean-main.png) |

An expanded ICP preview in the GlassPad palette is also available at [glasspad-expanded-icp.png](docs/preview/glasspad-expanded-icp.png).

## What it does

- **Touch controls for the F-16C forward controls:** ICP/COMM/NAV keys and four-way Data Control Switch, both MFD bezels (20 OSB touch targets per side), warning/arm switches, RWR/EWS area, fuel panel and EHSI mode key.
- **Cockpit feedback in the browser:** DED text, switch positions, fuel readings/needles and a simplified RWR are drawn from DCS export data. MFD LEFT, MFD RIGHT and EHSI are shown as live video from DCS's own viewports.
- **Fixed-ratio, one-glance layout:** the canvas is always 1200 × 834 logical units (2400 × 1668 backing pixels) scaled uniformly to fit the browser. Buttons stay aligned with the drawn panel at any aspect ratio.
- **Three looks:** classic (default), upstream GlassPad palette via `?style=glasspad`, and clean via `?style=clean`.
- **No DCS installation patch:** it uses Saved Games export scripts and a dedicated MonitorSetup profile owned by `backend/dcs_manager.py`. It does not use ReShade or process injection, and never edits `Cockpit/Scripts` files.

### Shared controls and artwork

Every touch zone is mounted through GlassPad’s [primitive library](../../docs/UI_PRIMITIVES.md). The canvas retains the existing panel geometry, legends and instrument rendering. Shared buttons and rockers handle press and release. The switches use shared gestures with optimistic feedback, the DCS four-way switch uses the hat primitive, and all four thumbwheels use the bounded wheel engine. Tap a switch label to select a specific position or swipe the shaft one detent. The two fuel keys send a latched selection. The bracket and double-tap gestures change the local view only.

The light-grey ICP rocker skin and metal toggle SVG layers come from [the upstream examples](../_examples/frontend/). The module ships its own copies because the reference package is excluded from aircraft releases. The weathered panel and powder-coated caps continue to use the shared textures. See [control visuals](../../docs/UI_PRIMITIVE_VISUALS.md) for the layer conventions.

所有触控区均通过 GlassPad 统一控件库挂载。保留原来的布局、键帽和字体，摇键和金属拨杆使用上游示例素材。点文字可直接选档，滑动杆身一次切换一档。滚轮可滑动，也可轻点上半部或下半部微调。放大和返回只改变本地视图。

### Panel map and basic use

| Area | What it is for | How to use it |
|---|---|---|
| Top row | ROLL / PITCH and MASTER ARM / LASER ARM switches | Tap a detent label or drag vertically. A short flick advances one detent. Switches show the read-back position; the arm position is amber. |
| Top centre | DED (25 × 5 character display) | Tap the up/down DED arrows below the keypad, or the ICP keys. Unresolved fields show `!`; tiny/dynamic pages depend on the bundled page-position table. |
| Left and right | MFD LEFT and MFD RIGHT | Each has 20 OSB touch zones around the glass. Presses are momentary and turn grey while held. **Double-tap the glass** to enlarge that MFD; double-tap again to restore. |
| Centre | ICP keypad and Data Control Switch | Tap a key, or tap/flick the four-way switch (UP / DOWN / RTN / SEQ). For a flick, hold inside the centre, move in a cardinal direction and release. Moving away cancels. The bracket key opens the expanded ICP/DED view. |
| Centre, expanded | ICP thumbwheels, WX/FLIR, DRIFT C/O, GAIN and WARN RESET | Slide vertically on SYM, BRT, DEPR or CONT to turn; release to coast. Touch again to brake, or pause briefly before lifting for a precise stop. Tapping above/below the wheel's midpoint or using the mouse wheel steps by 5%. Travel stops at both ends, on exit and on disconnect. Tap the DRIFT C/O or GAIN legends, or drag their levers; WARN RESET is momentary. DCS may not model every control's cockpit effect. |
| Bottom left | RWR (simplified) | Shows bearing-positioned contacts when DCS provides them. Threat letters/numbers are attached only when the observed names/counts agree; otherwise the panel uses `NO BRG` or `UNPAIRED` and never invents a direction. See [RWR limitations](#rwr-limitations). |
| Bottom centre | EHSI and `M` key | The EHSI glass is live display-export video. `M` sends the cockpit EHSI mode-button press/release. |
| Bottom right | Fuel total, needles and selector | Total fuel stays visible. Red `A/L` is the wide/long aft-left needle; white `F/R` is the narrow/short forward-right needle (fixed colours); `EXT WING` and `EXT CTR` operate the cockpit fuel selector. |

Buttons are resolved by **name** in `commands.py`; the browser cannot send arbitrary DCS device or command IDs. Momentary keys are released on disconnect, page hide, blur and pointer cancellation so a button does not stay stuck.

## Requirements

- Windows 10/11 x64 and DCS World with the F-16C module.
- Python 3.12 x64. Install the repository requirements, including the Windows-only `windows-capture==2.0.1` binding.
- For video, DCS must accept a window larger than the primary display using either the dedicated virtual strip below the primary or an unoccupied edge.
- A modern browser with Canvas, WebSocket and hardware-accelerated image decoding. Chrome/Edge and iPad Safari are the intended targets; the USB receiver was tested with a-Shell mini on iPad.

## Running and enabling video

From the repository root:

```powershell
pip install -r requirements.txt
python run_server.py --aircraft f16c
```

1. **Close DCS.** In the launcher select **F-16C Block 50 - Volfrax** and first make sure DCS uses its normal single-screen `1camera` preset. The **Check displays** button shows the detected primary display and proposed export edge.
2. Choose **Display Export** and apply. GlassPad writes a separate `Config/MonitorSetup/glasspad_f16c.lua` profile and the `Scripts/dcs-glasspad/modules/f16c.lua` exporter, after saving the previous `width`, `height`, `fullScreen` and `multiMonitorSetup` values. Other aircraft profiles are untouched. Alternatively choose **None** for controls/DED only.
3. **Start GlassPad before DCS.** Start DCS and enter an F-16C single-player mission. The video path reads the DCS window with Windows Graphics Capture; bring DCS back into focus to fly.
4. On the same private LAN open `http://<PC-IP>:8130/aircraft/f16c/` (or `/` when F-16C is the active default). Append `?style=glasspad` or `?style=clean` to change the look.
5. To stop, close DCS first. Select **None** and apply to remove the dedicated profile and restore the four backed-up graphics options. Before applying another aircraft's display export, restore this F-16C profile first.

The browser is a trusted-LAN controller only. Do not port-forward it or expose it to the internet. Changing monitors? Close DCS, reopen GlassPad and check/apply display export again.

### Display-capture path (what is and is not final)

- `display.py` prefers a full-width GlassPad virtual monitor below the primary. Otherwise it plans a free primary edge (right, left, below or above), with three tiles of `min(512, width/3, height/3)` pixels. The DCS window is resized to the combined canvas (for example 3040 × 1440 on a 2560 × 1440 primary) and the three exported squares sit just beyond the occupied desktop.
- On a dedicated virtual display below the primary, GlassPad reads just the three tiles using BitBlt. It checks window ownership and overlap before and after each read. A one-pixel overlay along the top is masked. Other overlaps and off-screen layouts use Windows Graphics Capture on the DCS window. The full desktop is never sent to the browser. Frames travel over a separate pull-paced `/aircraft/f16c/ws/stream` WebSocket. The target comes from `[display_export] live_feed_fps` (1–60; upstream default 15, tested here at 30) and there is no backlog. Add `[display_export]` → `live_feed_fps = 30` to `config.ini` to use the tested setting.
- The image therefore has the display-export path's quality and timing, including possible black bezel/margins and capture latency. **It is an interim workaround being shared for review, not the final rendering result.**

## RWR limitations

The RWR is a simplified drawing, not a pixel-accurate ALR-56. It reads TWS bearings when DCS provides them; otherwise it tries only a read-only fallback for populated `RWR_CONTACT` cockpit parameters and pairs labels only when symbols/counts agree. When no valid angle exists, it shows `NO BRG` or `UNPAIRED`. Live F-16C angle availability and sign convention still need flight validation. Do not rely on it as a tactical instrument.

## Credits, assets and licence

- **Authors:** Volfrax and ChatGPT (AI-assisted design, implementation and review). Contributed under the repository's **AGPL-3.0** license.
- `frontend/hardware.png`: supplied and authorised by Volfrax for public redistribution with this contribution under AGPL-3.0 (confirmed before the PR was opened). The classic paint uses only unlabelled hardware shapes from it; no live aircraft values are taken from the reference image.
- Shared powder-coat/metal textures, fonts, plugin conventions and the C-130J reference module come from upstream DCS GlassPad. DED positions and F-16C command/argument mappings are derived from the locally installed DCS F-16C definitions; they can change with DCS versions.
- Screenshot files under `docs/preview/` are previews generated from this branch with simulated data; they are not DCS flight captures.

This module is not affiliated with or endorsed by Eagle Dynamics. See the repository [LICENSE](../../LICENSE). For the host-side additions and validation snapshot, see the pull request description and [docs/DEVELOPMENT.md](../../docs/DEVELOPMENT.md).


### 保留完整主画面的单屏配置

在 Windows 限制游戏窗口尺寸时，可将一个与主屏等宽的虚拟显示器放在主屏正下方。关闭 DCS 和 GlassPad 后，从项目根目录运行 `python aircraft/f16c/tools/setup_strip.py`。此工具依赖已启用的 F-16C 显示器导出配置，以及 drivers/vdd 下的 Virtual Display Driver 文件。首次安装需要管理员确认。

使用 2560 × 1600 主屏和 2560 × 512 虚拟屏时，DCS 的总分辨率是 2560 × 2112。主视角保持 2560 × 1600。左 MFD、右 MFD 和 EHSI 分别位于下方的三个 512 × 512 方块中。请保留扩展模式。先启动 GlassPad，再启动 DCS。若 Windows 重新排列屏幕，请关闭游戏后重新运行上述工具。

### Video setup and diagnostics

With DCS closed, enable F-16C Display Export first. If Windows clamps the game to the primary screen, close GlassPad and run `python aircraft/f16c/tools/setup_strip.py` from the source tree. This installs and enables the optional driver from `drivers/vdd` and updates the GlassPad monitor profile. Administrator approval may be required. Use `--check` to verify the layout without installing. Start GlassPad before DCS.

USB can prepare one frame while the iPad decodes the previous one. PNG is lossless. If large frames exceed the delivery budget, optional OpenCV (`opencv-python-headless>=4.8`) enables full-resolution JPEG at quality 90 with 4:4:4 sampling. Without OpenCV the stream remains PNG. A compatible Windows Conda libdeflate library can accelerate PNG compression. Standard zlib is the fallback. See [USB setup](../../tools/ipad_usb/README.md).

虚拟屏路径只读取仪表区域。顶边被遮挡一行时会屏蔽该行，其他遮挡会触发 DCS 窗口采集。USB 支持预备一帧。安装可选的 OpenCV 后，大帧传输超时可自动切换为全分辨率有损 JPEG。局域网视频按浏览器的解码反馈逐帧发送。安装 Pillow 时，若单帧交付时间超过 300 毫秒，后续发生变化的图像会使用 320 像素的仪表图块。连续 20 帧低于 80 毫秒后恢复原尺寸。主屏和控制数据不受图像缩放影响。
