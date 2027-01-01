# F-16C V43 companion source

This Windows branch preserves the Volfrax direct path alongside the stock launcher. Run the stock launcher for display export. Use `gui42.py` for the companion. DCS starts normally and the companion can join a running mission after initial installation.

## Build and verify

1. Use Windows x64, Python 3.12, repository requirements, NumPy and opencv-python. Run from the checkout root. Set up the normal GlassPad configuration and resources first.
2. Put the [ReShade 6.9.1 SDK](https://github.com/crosire/reshade/tree/v6.9.1/include) headers in a directory and set `RESHADE_SDK_INCLUDE` to its absolute path. Run `build.cmd` with VS 2022 C++ installed to produce `lab/Volfrax23.addon64`. Build `stable-source.cpp` with the same compiler flags and a separate output named `lab/stable.bin` for rollback.
3. Obtain the compatible x64 full add-on host from [ReShade](https://reshade.me/) and place it at `lab/dxgi.dll`. No ReShade binary or DCS asset is included. This snapshot pins the tested DCS executable and host in `portable26.py` and add-on binaries in `managed39.py`. A local rebuild may have different hashes. Review the outputs and record verified build hashes for the add-on and rollback target before packaging. Keep installation checks enabled.
4. Run `python gui42.py --ui-check`, then `python gui42.py`. Install the normal export scripts first. Close DCS and its launcher before installing or removing direct capture. The installer checks ownership and refuses incompatible hosts. Use a local single-player mission for RWR. Server compatibility is unverified.

5. Run `python package_volfrax.py` to build the Windows application in `dist/GlassPad-Volfrax`. Upgrade the managed V42 add-on with DCS closed before using V43 geometry sampling.

## Data flow

The native producer publishes per-process catalogs and instrument pixels. The host reads them through `reshade5.py` for ABI 5 or `reshade33.py` for legacy ABI 4 video. The aircraft adapter chooses the three views and recovers after a mission change. The independent geometry path matches material summaries in `atlas35.py`, reads matching draws in `symbols39.py`, and sends validated positions through the F-16C backend. See [scope limitations](aircraft/f16c/README.md#rwr-limitations). No Hornet profile is included. The shared ABI 5 producer alone does not publish the extra symbol mapping required for RWR.
