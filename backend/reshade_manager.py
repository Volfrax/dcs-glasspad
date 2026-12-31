"""Own only the files introduced by GlassPad. Never launch or modify DCS binaries."""

import configparser
import hashlib
import json
import os
from pathlib import Path

from backend.vdd_manager import is_dcs_running

PAYLOAD = Path(__file__).resolve().parents[1] / "assets" / "reshade"
MARK = "GlassPad.install.json"
ADD = "GlassPad.addon64"
DLL = "dxgi.dll"
INI = "ReShade.ini"
DEFAULT = b"[GENERAL]\r\nNoReloadOnInit=1\r\nNoEffectCache=1\r\n\r\n[OVERLAY]\r\nTutorialProgress=4\r\nShowFPS=0\r\nShowClock=0\r\nShowFrameTime=0\r\nShowPresetName=0\r\nShowPresetTransitionMessage=0\r\nShowScreenshotMessage=0\r\n"
# The add-on varies by toolchain. Store its actual digest in the receipt.
# The runtime and default INI have fixed digests independent of the build.
HASH = {
    DLL: "df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b",
    ADD: None,
    INI: hashlib.sha256(DEFAULT).hexdigest(),
}


def digest(path):
    """Read the current file contents before trusting an ownership claim.

    Args:
        path: Local file to check.

    Returns:
        Lowercase SHA-256 hex digest.

    Raises:
        OSError: The file cannot be read.
    """
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create(path, data):
    """Create one new file exclusively and flush it before verification.

    Args:
        path: Destination that must not already exist.
        data: Complete file contents.

    Raises:
        FileExistsError: Another installer or user already owns the path.
        OSError: Writing failed. A partial new file is removed if possible.
    """
    with path.open("xb") as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            path.unlink(missing_ok=True)
            raise


def check_root(folder):
    """Check the installation boundary again before any managed change.

    Args:
        folder: Absolute local bin or bin-mt path containing DCS.exe.

    Raises:
        ValueError: The folder is invalid or redirected.
        RuntimeError: DCS is running.
    """
    if (
        not folder.is_absolute()
        or folder.name.lower() not in ("bin", "bin-mt")
        or folder.resolve() != folder
        or str(folder).startswith("\\\\")
        or not (folder / "DCS.exe").is_file()
    ):
        raise ValueError("无效的 DCS 游戏目录")
    if is_dcs_running():
        raise RuntimeError("请先退出 DCS 和启动器。安装后可随时打开 GlassPad。")


def addon_dir(folder):
    """Honor a local ReShade add-on directory without editing user settings.

    Args:
        folder: Validated directory containing the graphics runtime.

    Returns:
        Existing add-on directory, defaulting to the runtime directory.

    Raises:
        ValueError: The INI cannot be trusted or the path leaves the install tree.
    """
    path = folder / INI
    if not path.exists():
        return folder
    if path.resolve() != path or path.stat().st_size > 4 * 1024**2:
        raise ValueError("ReShade.ini 路径或大小异常")
    cfg = configparser.ConfigParser(
        interpolation=None, strict=False, allow_no_value=True
    )
    try:
        cfg.read_string(path.read_text("utf-8-sig"))
    except (UnicodeError, configparser.Error) as e:
        raise ValueError("无法解析已有 ReShade.ini，未更改") from e
    rel = (cfg.get("ADDON", "AddonPath", fallback="") or "").strip().strip('"')
    dest = Path(os.path.abspath(folder / rel))
    if not dest.is_relative_to(folder) or dest.resolve() != dest or not dest.is_dir():
        raise ValueError("已有 ReShade 使用外部或无效的插件目录，已保留原设置。")
    return dest


def plan(folder):
    """Resolve a non-destructive installation plan without writing files.

    Args:
        folder: Validated game binary directory.

    Returns:
        New paths in write order. A new runtime goes last so its add-on and
        configuration are present before the host can load it.

    Raises:
        ValueError: Existing graphics components are ambiguous or incompatible.
    """
    if (folder / MARK).exists():
        raise ValueError("已有 GlassPad 安装记录，请先卸载")
    hosts = [f for f in (folder / DLL, folder / "d3d11.dll") if f.exists()]
    if len(hosts) > 1 or any(f.resolve() != f or digest(f) != HASH[DLL] for f in hosts):
        raise ValueError(
            "已有其他图形组件或未验证的 ReShade 版本，未覆盖。仅自动复用 6.9.1 完整插件版。"
        )
    if not hosts and any(
        (folder / name).exists()
        for name in ("ReShade64.dll", "ReShade32.dll", "d3d9.dll", "opengl32.dll")
    ):
        raise ValueError("Unrecognized graphics runtime. No files changed.")
    dest = addon_dir(folder)
    if any(
        (d / name).exists()
        for d in {dest, folder}
        for name in (ADD, "Volfrax23.addon64")
    ):
        raise ValueError("已存在同名插件，未覆盖。")
    if not hosts and any(
        f.suffix.lower() in (".addon", ".addon64") for f in dest.iterdir()
    ):
        raise ValueError("发现已有插件但未识别 ReShade，请核对安装目录。")
    files = [dest / ADD]
    if not hosts:
        if not (folder / INI).exists():
            files.append(folder / INI)
        files.append(folder / DLL)
    return files


def record(folder):
    """Validate the receipt as untrusted input before planning removal.

    Args:
        folder: Validated game binary directory.

    Returns:
        Ordered paths and the digest of the locally built add-on. Only known
        file names and layouts produced by the installer are accepted.

    Raises:
        ValueError: The receipt is missing, malformed or refers to unexpected files.
    """
    mark = folder / MARK
    if not mark.is_file() or mark.resolve() != mark or mark.stat().st_size > 8192:
        raise ValueError("缺少有效的 GlassPad 安装记录")
    data = json.loads(mark.read_text("utf8"))
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("无法确认组件归属")
    files = data.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 3:
        raise ValueError("组件列表异常")
    result = []
    for name in files:
        if not isinstance(name, str) or ".." in Path(name).parts or Path(name).anchor:
            raise ValueError("组件路径异常")
        path = folder / name
        if (
            Path(name).is_absolute()
            or not path.is_relative_to(folder)
            or path.resolve() != path
            or path.name not in HASH
            or (path.name != ADD and path.parent != folder)
            or (
                path.name == ADD
                and path.parent != folder
                and path.parent != addon_dir(folder)
            )
        ):
            raise ValueError("组件位置已变化，未自动删除。")
        result.append(path)
    if [x.name for x in result] not in ([ADD], [ADD, DLL], [ADD, INI, DLL]):
        raise ValueError("无法确认原始安装内容")
    addon_hash = data.get("addon_sha256")
    if not isinstance(addon_hash, str) or len(addon_hash) != 64:
        raise ValueError("Invalid add-on receipt")
    return result, addon_hash


def shared_reason(folder, paths):
    """Check whether removing the runtime could affect other content.

    Args:
        folder: Game binary directory.
        paths: Files listed in a validated receipt.

    Returns:
        An explanation when the runtime must stay, or an empty string if private.
        Changed settings may reference files outside the local directory.

    Raises:
        OSError: The caller must retain the runtime if inventory fails.
    """
    if folder / DLL not in paths:
        return "ReShade 原本已安装"
    if folder / INI not in paths:
        return "检测到原有的 ReShade 配置"
    for file in (folder / INI, folder / DLL):
        if not file.is_file() or digest(file) != HASH[file.name]:
            return f"{file.name} 已变化"
    # Bound traversal and never follow junctions into unrelated directories.
    pending = [folder]
    budget = 4096
    while pending:
        for item in pending.pop().iterdir():
            budget -= 1
            if (
                budget < 0
                or item.is_symlink()
                or getattr(item, "is_junction", lambda: False)()
            ):
                return "无法确认 ReShade 是否独占"
            if item in paths:
                continue
            name = item.name.lower()
            if item.is_dir():
                if name.startswith("reshade") or name in (
                    "shaders",
                    "presets",
                    "addons",
                ):
                    return "检测到其他 ReShade 内容"
                pending.append(item)
            elif item.suffix.lower() in (
                ".addon",
                ".addon64",
                ".addon32",
                ".fx",
                ".fxh",
                ".ini",
            ) or name in ("d3d11.dll", "reshade64.dll", "reshade32.dll"):
                return f"检测到其他插件或配置（{item.name}）"
    return ""


def removal_plan(folder, addon_only=False):
    """Restrict deletion to verified files and preserve shared installations.

    Args:
        folder: Game binary directory.
        addon_only: Always retain the graphics runtime and its configuration.

    Returns:
        Paths to remove, retention reason and expected add-on digest.

    Raises:
        ValueError: The receipt is invalid or the add-on has been replaced.
    """
    paths, addon_hash = record(folder)
    addon = paths[0]
    if addon.exists() and (not addon.is_file() or digest(addon) != addon_hash):
        raise ValueError("直读插件已被替换。为保护现有文件，已停止卸载。")
    try:
        reason = shared_reason(folder, paths)
    except OSError:
        reason = "无法完整核对 ReShade 目录"
    if addon_only and not reason:
        reason = "已选择只卸载直读插件"
    return ([addon] if reason else paths), reason, addon_hash


def manage(folder, action, expected=None):
    """Apply the confirmed operation, rechecking ownership on the worker thread.

    Args:
        folder: Game binary directory chosen through dcs_manager.
        action: install, remove or remove-addon.
        expected: Optional ordered paths from the confirmation dialog.

    Returns:
        Log messages explaining any retained runtime.

    Raises:
        ValueError: A conflict, changed plan or hash mismatch prevented completion.
        RuntimeError: DCS started before the operation.
        OSError: A file could not be read or written. Installation attempts to
            roll back only the files successfully created by this invocation.
    """
    if action not in ("install", "remove", "remove-addon"):
        raise ValueError("未知操作")
    check_root(folder)
    mark = folder / MARK
    if action != "install":
        paths, reason, addon_hash = removal_plan(folder, action == "remove-addon")
        if expected is not None and paths != expected:
            raise ValueError("Removal plan changed. Please retry.")
        for path in paths:
            if path.exists():
                if path.resolve() != path or digest(path) != (
                    addon_hash if path.name == ADD else HASH[path.name]
                ):
                    raise ValueError("组件在卸载过程中发生变化，已停止。请重新检查。")
                path.unlink()
        mark.unlink()
        return ["ReShade retained / 保留 ReShade — " + reason] if reason else []
    paths = plan(folder)
    if expected is not None and paths != expected:
        raise ValueError("Installation plan changed. Please retry.")
    if any(not (PAYLOAD / path.name).is_file() for path in paths if path.name != INI):
        raise ValueError("Missing optional ReShade build. See docs/RESHADE.md")
    blobs = {
        f.name: DEFAULT if f.name == INI else (PAYLOAD / f.name).read_bytes()
        for f in paths
    }
    addon_hash = hashlib.sha256(blobs[ADD]).hexdigest()
    if not blobs[ADD] or any(
        name != ADD and hashlib.sha256(data).hexdigest() != HASH[name]
        for name, data in blobs.items()
    ):
        raise ValueError("随包组件校验失败")
    receipt = json.dumps(
        {
            "version": 1,
            "addon_sha256": addon_hash,
            "files": [str(x.relative_to(folder)) for x in paths],
        }
    ).encode()
    # Claim the receipt exclusively so concurrent installs fail before writing.
    create(mark, receipt)
    done = []
    try:
        for path in paths:
            create(path, blobs[path.name])
            done.append(path)
            if digest(path) != (addon_hash if path.name == ADD else HASH[path.name]):
                raise ValueError("写入校验失败")
    except BaseException:
        # Preserve any file another writer replaced during the failed job.
        for path in reversed(done):
            if digest(path) == (addon_hash if path.name == ADD else HASH[path.name]):
                path.unlink()
        mark.unlink()
        raise
    return []
