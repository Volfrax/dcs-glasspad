# Optional ReShade instrument capture (Windows x64, DX11)

This is a shared source for aircraft developers. Installing it alone does **not** switch an existing aircraft panel to direct video. Each aircraft needs a target selector, validation and a stream consumer. The default display export remains available. No virtual monitor, desktop crop, separate game launcher or change to MonitorSetup is needed by this source.

## 使用和卸载

需要包含直读组件的构建和已经适配的机型。退出 DCS，在 GlassPad 原窗口选好游戏根目录，点「安装直读」，检查列出的文件后确认。以后照常从 DCS 启动器进游戏，GlassPad 可以稍后打开。退出游戏后用「卸载直读」单独移除。普通机型的「全部卸载」不管理这个跨机型组件。

只自动复用下方列出的完整插件版。遇到未知 DLL、旧版实验插件、目录不明确或权限不足时，请保留原文件并检查日志。没有验证所有机型和服务器的兼容性。请遵守服务器规则。

## Installation and ownership

Close DCS, select its installation root in GlassPad, choose **Install capture** and review the file list. Start DCS normally. The add-on loads with DCS and waits for a local consumer. GlassPad can connect later. Close DCS before **Remove capture**. This shared component is independent of aircraft uninstall and export mode changes.

| Initial state or change | Action |
| --- | --- |
| Clean game folder | Create GlassPad.addon64, a minimal ReShade.ini if absent, dxgi.dll and GlassPad.install.json. |
| Matching dxgi.dll or d3d11.dll | Add only the add-on and receipt. Respect an existing local [ADDON] AddonPath. Leave presets, shaders, host and INI untouched. |
| Private install, still pristine | Remove the recorded files after checking their hashes. |
| Existing host, new plugins, effects, presets, changed INI or uncertainty during inventory | Keep the host and configuration. Remove the unchanged GlassPad add-on and receipt only. |
| Replaced add-on, missing receipt or invalid paths | Stop and inspect manually. Never delete unknown files to force a reinstall. |

The receipt lists relative files GlassPad created and the installed add-on digest. Keep it until removal. Review the exact preview again after changes. A normal failed write rolls back newly created files. After a power loss inspect the receipt and directory before retrying. Runtime logs and unrecorded files are left alone. A generated preset or an unrelated INI may conservatively retain the runtime.

Use a writable local install with one DCS.exe under bin or bin-mt. Multiple candidate folders, external add-on paths, unknown host hashes, conflicting graphics wrappers or a legacy test add-on require manual review. No automatic elevation, existing DLL upgrades or integrity-check changes. Check multiplayer policies before loading third-party components.

## Build and test

Use the repository Python environment on Windows (tested with 3.12), Visual Studio C++ x64 tools and the Windows SDK. Install the normal requirements plus NumPy. Obtain the [ReShade 6.9.1 SDK](https://github.com/crosire/reshade/tree/v6.9.1) including its headers. In a command prompt at the project root run

~~~bat
python -m pip install numpy
set "RESHADE_SDK_INCLUDE=C:\path\to\reshade\include"
native\reshade\build.cmd
python -m unittest native.reshade.test_install
~~~

The build writes GlassPad.addon64 into assets/reshade. Supply the unmodified **x64 full add-on** runtime from [ReShade](https://reshade.me/) as assets/reshade/dxgi.dll for clean installs. The supported 6.9.1 DLL has SHA-256
`df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b`.
A different version needs compatibility testing before its hash can be accepted. Keep the included ReShade license with distributions. No runtime binaries are committed.

The unit tests use temporary directories and a synthetic host digest. For a separate GPU check use a local DX11 test host with four distinct colors on named square targets. Request one, two and three tiles in a different order than creation. Check each output color, ensure the fourth target is excluded and verify that a missing target invalidates the batch. Keep host-specific test programs outside the repository.

Use the normal build.py workflow with upstream prerequisites for a release. Only the add-on and optional DLL go into the executable. An add-on-only build requires an existing compatible host.

## Aircraft integration

Create **one** InstrumentSource per local DCS PID on a capture worker. Share the result among clients. The native producer uses public ReShade events, a local PID-specific mapping, a three-batch staging ring and nonblocking GPU reads. A fresh heartbeat activates capture. After 1.5 seconds without polling it idles. Budget for a 96 MiB pixel mapping plus GPU resources. Poll around 30 Hz and drop old frames rather than queuing work.

Example for a **hypothetical test host** with two named targets

~~~python
from backend.reshade import InstrumentSource, Unavailable

def choose(rows):
    result = []
    for label in ("Left", "Right"):
        matches = [rid for rid, size, fmt, age, samples, name in rows
                   if name == label and size == 512 and age < 5]
        if len(matches) != 1:
            return None
        result.append(matches[0])
    return result

def validate(images):
    return len(images) == 2 and all(im.shape == (512, 512, 4) for im in images)

source = InstrumentSource(pid, choose, validate)
try:
    while running():
        wait_for_next_tick()
        try:
            tiles = source.poll_png()
        except Unavailable:
            clear_displays()
            continue
        if tiles is not None:
            publish_latest(tiles)
finally:
    source.close()
~~~

The caller provides the PID, loop, timing and aircraft stream functions. Import the optional reader only when enabled. Retry opening on OSError during startup. Dispose and reopen on process/device replacement. Clear images on disconnect or prolonged silence. A fresh selection can return None while waiting for the first frame.

- Rows carry transient ID, side in pixels, DXGI format, age in presents, MSAA sample count and optional debug name. Up to 128 recent square targets of 128–2048 pixels are listed. Only supported formats can be read.
- Choose one to three distinct live IDs in panel order. Return None when ambiguous. Never persist IDs across missions or assume debug names exist. A module must verify page identity and ordering on real hardware. Check mission restart, slot changes, power loss, MSAA, duplicate candidates and late attachment.
- poll() returns top-down NumPy BGRA arrays. Ignore alpha. poll_png() uses the existing GlassPad encoder for each native size. Frame age over 350 ms, mismatches or rejected validation raise Unavailable. Do not silently substitute a desktop capture.
- A synthetic GPU test verifies transport only. This branch contains no F-16C, F/A-18C or C-130J target mappings and makes no performance or multiplayer guarantees.
