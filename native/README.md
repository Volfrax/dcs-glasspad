# Native components / 原生组件

## ReShade DX11

这里的 C++ 代码编译成 GlassPad.addon64，由 ReShade 随游戏加载。它负责从 DX11 渲染目标中复制选定的仪表画面，通过本机共享内存交给 GlassPad。用户无需运行第二个启动器。这个目录不包含 ReShade 运行时，也没有写死具体机型的纹理名称。

安装和卸载问题先看安装记录。找不到仪表时先检查机型选择器。画面断流时检查共享内存里的请求版本、时间戳和帧序号。构建和机型迁移步骤见[接入文档](../docs/RESHADE.md)。

### Where to start

| Component | Responsibility |
| --- | --- |
| [build.cmd](reshade/build.cmd) | Compile the x64 add-on with the supplied ReShade SDK. |
| [capture.cpp](reshade/capture.cpp) | Track live DX11 views, queue GPU copies and publish complete batches. |
| [Reader and InstrumentSource](../backend/reshade.py) | Request targets, validate snapshots and convert pixels for aircraft adapters. |
| [Launcher entry point](../backend/dcs_manager.py) | Prepare a preview and defer changes until confirmation. |
| [Ownership manager](../backend/reshade_manager.py) | Verify existing components and preserve files belonging to other users or plug-ins. |
| [Installation tests](reshade/test_install.py) | Exercise ownership and rollback in temporary directories. |

### Following a frame

1. ReShade calls start on device creation. The producer creates a session-local mapping scoped to the process ID. Without a recent reader heartbeat, the presentation callback skips GPU copies.
2. viewCreated registers candidates. The bound callback tracks actual use. The aircraft selector receives recent candidates and requests one to three IDs in panel order.
3. choose accepts the request and marks the selected views for the next bind. The producer queues GPU copies. A later call to consume publishes a batch only when every selected texture is ready.
4. Reader.read checks the snapshot, then the aircraft validates the decoded images. A change of target, expired timestamp or partial copy must never be presented as a fresh frame.

The producer sequence changes when the catalog or pixels are being written. The reader configuration generation changes when the selected IDs change. Both must be stable across a copy. If the binary layout changes, update the C++ header, Python offsets and protocol version together.
