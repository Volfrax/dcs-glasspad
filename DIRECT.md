# F-16C V43 companion source

This Windows branch preserves the Volfrax direct path alongside the stock launcher. Run the stock launcher for display export. Use `gui42.py` for the companion. DCS starts normally and the companion can join a running mission after initial installation.

## Build and verify

1. Use Windows x64, Python 3.12, repository requirements, NumPy and opencv-python. Run from the checkout root. Set up the normal GlassPad configuration and resources first.
2. Put the [ReShade 6.9.1 SDK](https://github.com/crosire/reshade/tree/v6.9.1/include) headers in a directory and set `RESHADE_SDK_INCLUDE` to its absolute path. Run `build.cmd` with VS 2022 C++ installed to produce `lab/Volfrax23.addon64`. Build `stable-source.cpp` with the same compiler flags and a separate output named `lab/stable.bin` for rollback.
3. Obtain the compatible x64 full add-on host from [ReShade](https://reshade.me/) and place it at `lab/dxgi.dll`. No ReShade binary or DCS asset is included. This snapshot pins the tested DCS executable and host in `portable26.py` and add-on binaries in `managed39.py`. A local rebuild may have different hashes. Review the outputs and record verified build hashes for the add-on and rollback target before packaging. Keep installation checks enabled.
4. Run `python gui42.py --ui-check`, then `python gui42.py`. Install the normal export scripts first. Close DCS and its launcher before installing or removing direct capture. The installer checks ownership and refuses incompatible hosts. RWR sampling requires fresh cockpit data and uses the same live DCS export state in single-player and multiplayer. No Tacview installation is required. A restricted feed stops sampling.

5. Run `python package_volfrax.py` to build the Windows application in `dist/GlassPad-Volfrax`. Upgrade the managed V42 add-on with DCS closed before using V43 geometry sampling.

## Data flow

The native producer publishes per-process catalogs and instrument pixels. The host reads them through `backend/reshade.py` for ABI 5 or `reshade33.py` for legacy ABI 4 video. The aircraft adapter chooses the three views and recovers after a mission change. The [shared provider](backend/rwr.py) samples draw geometry. The [F-16C adapter](aircraft/f16c/rwr.py) uses [shared projection](backend/rwr_geometry.py) with a [local profile](aircraft/f16c/data/rwr.json). See the [integration guide](aircraft/f16c/README.md#developer-example). Earlier ABI 5 builds still support video and require an add-on update for shared symbols. No Hornet profile is included.
