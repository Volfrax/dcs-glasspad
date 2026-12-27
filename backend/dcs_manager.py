"""DCS World directory detection, export script installer, and mode switcher.

Pure-Python module (no GUI imports) managing the three CNI-MU export states:

- ``"none"``: Base ``dcs_glasspad_export.lua`` script only (IC-safe, tears down
  both Display Export and Game Patch). Non-deterministic toggles show ``?``.
- ``"display_export"``: Base export script plus C-130J-only viewports injected into
  the active MonitorSetup file. IC-safe; tears down Game Patch.
- ``"game_patch"``: Base export script plus the reversible, UUID-preserving patch
  at the end of ``Mods/aircraft/C130J/Cockpit/Scripts/CNI_MU/definitions.lua``
  (100% compatible with ``tools/patch_dcs_c130j.bat``). Tears down Display Export.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.config import (
    DEFAULT_MODULE_ID,
    DEFAULT_VDD_VIEWPORT_HEIGHT,
    DEFAULT_VDD_VIEWPORT_WIDTH,
    LUA_DIR,
    SUPPORTED_MODULES,
    RuntimeSettings,
)
from backend.vdd_manager import (
    VddPlacement,
    disable_vdd_monitor,
    enable_vdd_monitor,
    install_vdd_driver,
    is_dcs_running,
    uninstall_vdd_driver,
)

# Relative path inside a DCS World installation directory.
REL_DEFS_PATH = Path("Mods") / "aircraft" / "C130J" / "Cockpit" / "Scripts" / "CNI_MU" / "definitions.lua"

# Exact markers shared with tools/patch_dcs_c130j.bat for full interoperability.
PATCH_START_MARKER = "-- >>> DCS-GLASSPAD PATCH START >>>"
PATCH_END_MARKER = "-- <<< DCS-GLASSPAD PATCH END <<<"
NO_EOF_NL_TAG = "-- [dcs-glasspad:no-eof-nl]"

# Delimiters placed around our hook inside Saved Games\...\Scripts\Export.lua.
EXPORT_START_MARKER = "-- >>> DCS-GLASSPAD EXPORT START >>>"
EXPORT_END_MARKER = "-- <<< DCS-GLASSPAD EXPORT END <<<"
EXPORT_HOOK_LINE = (
    "pcall(function() dofile(lfs.writedir()..[[Scripts\\dcs-glasspad\\dcs_glasspad_export.lua]]) end)"
)

EXPORT_SUBDIR = Path("Scripts") / "dcs-glasspad"
EXPORT_LUA_SUBDIRS = ("lib", "modules")
MONITOR_SETUP_DIR_REL = Path("Config") / "MonitorSetup"

# Delimiters placed around our viewport block inside the active MonitorSetup Lua file.
DISPLAY_START_MARKER = "-- >>> DCS-GLASSPAD DISPLAY EXPORT START >>>"
DISPLAY_END_MARKER = "-- <<< DCS-GLASSPAD DISPLAY EXPORT END <<<"
DISPLAY_SHADOW_TAG = "-- [dcs-glasspad:shadow-copy]"
DISPLAY_VDD_TAG = "-- [dcs-glasspad:vdd-mode]"
VDD_OPTIONS_BACKUP_REL = EXPORT_SUBDIR / "vdd_options_backup.json"

_DISPLAY_BLOCK_RE = re.compile(
    r"(?:\r?\n)?"
    + re.escape(DISPLAY_START_MARKER)
    + r".*?"
    + re.escape(DISPLAY_END_MARKER)
    + r"(?:\r?\n)?",
    re.DOTALL,
)

# Stock 1Camera.lua fallback used only if DCS install dir is not provided.
_FALLBACK_1CAMERA_LUA = """_  = function(p) return p; end;
name = _('1 Screen');
Description = 'One monitor configuration'
Viewports =
{
     Center =
     {
          x = 0;
          y = 0;
          width = screen.width;
          height = screen.height;
          viewDx = 0;
          viewDy = 0;
          aspect = screen.aspect;
     }
}
GU_MAIN_VIEWPORT = Viewports.Center
"""

# Exact Lua 5.1 patch block matching tools/patch_dcs_c130j.bat byte-for-byte.
LUA_PATCH_BLOCK = """-- >>> DCS-GLASSPAD PATCH START >>>
---Encodes CNI-MU ceStringPoly font/invert/toggle metadata into standard GUIDs.
---Leaves cni_title, cni_scratchpad, element order, and random 80-bit tails intact.

__dcs_glasspad_seq = 0
__dcs_glasspad_str_els = __dcs_glasspad_str_els or setmetatable({}, { __mode = "k" })
__dcs_glasspad_orig_CreateElement = __dcs_glasspad_orig_CreateElement or CreateElement
__dcs_glasspad_orig_Add = __dcs_glasspad_orig_Add or Add

local __dcs_glasspad_guid_pat =
    "^%{?[0-9a-fA-F]+%-[0-9a-fA-F]+%-([0-9a-fA-F]+%-[0-9a-fA-F]+%-[0-9a-fA-F]+)%}?$"

---Check whether a ceStringPoly element represents an active toggle variant.
---@param el any DCS ceStringPoly element object
---@param is_large boolean True when the element uses LARGE_FONT_CNI
---@return boolean
local function __dcs_glasspad_is_toggle_on(el, is_large)
    local ctrls = el.controllers
    if type(ctrls) == "table" then
        for i = 1, #ctrls do
            local entry = ctrls[i]
            if type(entry) == "table" and type(entry[1]) == "string" then
                if entry[1]:sub(-3) == "_on" then
                    return true
                end
            end
        end
    end
    -- add_cni_toggle() parents left_on/right_on (large) and left_off/right_off (small).
    return el.parent_element ~= nil and is_large
end

---Wrap DCS CreateElement() to track ceStringPoly objects without mutating userdata.
---@param kind string Element class name (e.g. "ceStringPoly", "ceSimple")
---@return any
function CreateElement(kind)
    local obj = __dcs_glasspad_orig_CreateElement(kind)
    if kind == "ceStringPoly" and obj ~= nil then
        __dcs_glasspad_str_els[obj] = true
    end
    return obj
end

---Stamp {C130CA5E-<F><IDX3>-<tail>} onto each ceStringPoly before Add().
---@param el any DCS indicator element object
local function __dcs_glasspad_stamp_element(el)
    local seq = __dcs_glasspad_seq
    __dcs_glasspad_seq = seq + 1

    local name = el.name
    if type(name) ~= "string" or name == "cni_title" or name == "cni_scratchpad" then
        return
    end

    local tail = name:match(__dcs_glasspad_guid_pat)
    if not tail then
        return
    end

    local sd = el.stringdefs
    local is_large = (sd == LARGE_FONT_CNI)
        or (type(sd) == "table" and type(sd[1]) == "number" and sd[1] > 0.0052)
    local is_invert = (el.material == "cni_font_green_invert")
    local is_on = __dcs_glasspad_is_toggle_on(el, is_large)

    local flags = 0
    if is_invert then flags = flags + 1 end
    if is_large then flags = flags + 2 end
    if is_on then flags = flags + 4 end

    el.name = string.format("{C130CA5E-%X%03X-%s}", flags, seq % 4096, tail)
end

---Wrap DCS Add() safely so unexpected element fields never break cockpit rendering.
---@param el any DCS indicator element object
function Add(el)
    if el ~= nil and __dcs_glasspad_str_els[el] then
        pcall(__dcs_glasspad_stamp_element, el)
    end
    return __dcs_glasspad_orig_Add(el)
end
-- <<< DCS-GLASSPAD PATCH END <<<"""

_PATCH_BLOCK_RE = re.compile(
    r"(?:\r?\n)?"
    + re.escape(PATCH_START_MARKER)
    + r"(?:\r?\n"
    + re.escape(NO_EOF_NL_TAG)
    + r")?.*?"
    + re.escape(PATCH_END_MARKER)
    + r"(?:\r?\n)?",
    re.DOTALL,
)

_EXPORT_BLOCK_RE = re.compile(
    r"(?:\r?\n)?"
    + re.escape(EXPORT_START_MARKER)
    + r".*?"
    + re.escape(EXPORT_END_MARKER)
    + r"(?:\r?\n)?",
    re.DOTALL,
)


@dataclass(frozen=True)
class DcsInstallStatus:
    """Snapshot of detected DCS paths and currently installed export/mode state."""

    saved_games_dir: Path | None
    dcs_install_dir: Path | None
    saved_games_valid: bool
    dcs_install_valid: bool
    export_files_present: bool
    export_hook_present: bool
    display_export_installed: bool
    game_patch_installed: bool
    active_mode: str  # "not_installed" | "none" | "display_export" | "game_patch" | "mixed"
    vdd_display_mode: bool = False


def _add_unique_dir(dirs: list[Path], candidate: Path | str | None) -> None:
    """Append an existing directory to ``dirs`` if not already present (case-insensitive on Windows)."""
    if not candidate:
        return
    try:
        path = Path(str(candidate).strip().strip('"')).expanduser()
        if not path.is_dir():
            return
        norm = os.path.normcase(str(path.resolve()))
    except OSError:
        return
    if all(os.path.normcase(str(existing.resolve())) != norm for existing in dirs):
        dirs.append(path)


def _get_windows_saved_games_root() -> Path | None:
    """Resolve the Windows KnownFolder path for ``Saved Games`` (handles redirected folders).

    Returns:
        Path to the user's ``Saved Games`` folder, or ``None`` if unavailable.
    """
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_SavedGames = {4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}
        fid = _GUID(
            0x4C5C32FF,
            0xBB9D,
            0x43B0,
            (ctypes.c_ubyte * 8)(0xB5, 0xB4, 0x2D, 0x72, 0xE5, 0x4E, 0xAA, 0xA4),
        )
        path_ptr = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(path_ptr))
        if hr == 0 and path_ptr.value:
            resolved = Path(path_ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
            if resolved.is_dir():
                return resolved
    except Exception:
        pass
    fallback = Path.home() / "Saved Games"
    return fallback if fallback.is_dir() else None


def detect_saved_games_dirs() -> list[Path]:
    """Discover existing DCS ``Saved Games`` folders (e.g. ``DCS``, ``DCS.openbeta``).

    Returns:
        Deduplicated list of existing DCS Saved Games directories.
    """
    found: list[Path] = []
    roots: list[Path] = []
    known = _get_windows_saved_games_root()
    if known is not None:
        roots.append(known)
    home_sg = Path.home() / "Saved Games"
    if home_sg.is_dir() and home_sg not in roots:
        roots.append(home_sg)

    for root in roots:
        for name in ("DCS", "DCS.openbeta", "DCS.release"):
            _add_unique_dir(found, root / name)
        # Pick up any custom DCS.* variant folder if present.
        try:
            for child in sorted(root.iterdir()):
                if child.is_dir() and child.name.lower().startswith("dcs."):
                    _add_unique_dir(found, child)
        except OSError:
            pass
    return found


def detect_dcs_install_dirs() -> list[Path]:
    """Discover DCS World installation directories (preferring those with C-130J installed).

    Returns:
        Deduplicated list of candidate DCS World root directories.
    """
    candidates: list[Path] = []

    if sys.platform == "win32":
        import winreg

        for reg_path in (
            r"Software\Eagle Dynamics\DCS World OpenBeta",
            r"Software\Eagle Dynamics\DCS World",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
                    val, _ = winreg.QueryValueEx(key, "Path")
                    _add_unique_dir(candidates, val)
            except OSError:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
                if steam_path:
                    _add_unique_dir(candidates, Path(steam_path) / "steamapps" / "common" / "DCSWorld")
        except OSError:
            pass

    for drive in ("C", "D", "E", "F"):
        root = Path(f"{drive}:\\")
        if not root.exists():
            continue
        for rel in (
            r"Program Files\Eagle Dynamics\DCS World OpenBeta",
            r"Program Files\Eagle Dynamics\DCS World",
            r"Eagle Dynamics\DCS World OpenBeta",
            r"Eagle Dynamics\DCS World",
            r"DCS World\Beta",
            r"DCS World OpenBeta",
            r"DCS World",
        ):
            _add_unique_dir(candidates, root / rel)

    # Keep dirs that either contain C-130J definitions.lua or bin/DCS.exe.
    valid = [
        d for d in candidates
        if (d / REL_DEFS_PATH).is_file() or (d / "bin" / "DCS.exe").is_file() or (d / "bin-mt" / "DCS.exe").is_file()
    ]
    # Sort installs that actually have the C-130J module first.
    valid.sort(key=lambda d: (0 if (d / REL_DEFS_PATH).is_file() else 1, str(d).lower()))
    return valid


def get_definitions_path(dcs_install_dir: Path | None) -> Path | None:
    """Return the path to ``CNI_MU/definitions.lua`` inside ``dcs_install_dir`` if present."""
    if dcs_install_dir is None:
        return None
    target = dcs_install_dir / REL_DEFS_PATH
    return target if target.is_file() else None


def short_sha256(path: Path) -> str:
    """Compute the first 12 lowercase hex characters of a file's SHA-256 digest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _read_exact_text(path: Path) -> str:
    """Read raw file bytes via ISO-8859-1 so every byte round-trips losslessly."""
    return path.read_bytes().decode("latin-1")


def _write_exact_text(path: Path, text: str) -> None:
    """Write ISO-8859-1 decoded text back as exact raw bytes."""
    path.write_bytes(text.encode("latin-1"))


def _remove_patch_text(content: str) -> tuple[str, bool]:
    """Strip the delimited DCS GlassPad patch block from ``definitions.lua`` text.

    Args:
        content: Raw ISO-8859-1 text of ``definitions.lua``.

    Returns:
        Tuple ``(cleaned_text, changed)``.
    """
    match = _PATCH_BLOCK_RE.search(content)
    if match is None:
        return content, False
    block = match.group(0)
    had_no_eof_nl = NO_EOF_NL_TAG in block
    prefix = content[: match.start()]
    suffix = content[match.end() :]

    if had_no_eof_nl and not suffix:
        return prefix, True
    if not suffix and prefix and not prefix.endswith("\n"):
        eol = "\r\n" if "\r\n" in content else "\n"
        return prefix + eol, True
    return prefix + suffix, True


def _add_patch_text(content: str) -> tuple[str, bool]:
    """Append the UUID-preserving Lua patch block to ``definitions.lua`` text.

    Args:
        content: Raw ISO-8859-1 text of ``definitions.lua``.

    Returns:
        Tuple ``(patched_text, changed)``.

    Raises:
        ValueError: If ``content`` does not resemble C-130J ``CNI_MU/definitions.lua``.
    """
    if "function add_cni_el" not in content or "function add_cni_toggle" not in content:
        raise ValueError(
            "Target file does not look like DCS C-130J CNI_MU/definitions.lua "
            "(missing add_cni_el / add_cni_toggle)."
        )

    base_text, _ = _remove_patch_text(content)
    eol = "\r\n" if "\r\n" in base_text else "\n"
    no_eof_nl = not base_text.endswith("\n")

    lines = LUA_PATCH_BLOCK.replace("\r\n", "\n").rstrip("\n").split("\n")
    if no_eof_nl:
        lines.insert(1, NO_EOF_NL_TAG)

    patch_body = eol.join(lines)
    sep = eol if no_eof_nl else ""
    new_text = base_text + sep + patch_body
    return new_text, (new_text != content)


def is_definitions_patched(defs_path: Path) -> bool:
    """Return True if ``definitions.lua`` currently contains our patch block."""
    if not defs_path.is_file():
        return False
    text = _read_exact_text(defs_path)
    return PATCH_START_MARKER in text and PATCH_END_MARKER in text


def apply_patch_direct(defs_path: Path) -> bool:
    """Patch ``definitions.lua`` directly without elevation (may raise ``PermissionError``).

    Args:
        defs_path: Absolute path to ``CNI_MU/definitions.lua``.

    Returns:
        True if the file was modified, False if it was already patched identically.
    """
    content = _read_exact_text(defs_path)
    new_content, changed = _add_patch_text(content)
    if changed:
        _write_exact_text(defs_path, new_content)
    return changed


def remove_patch_direct(defs_path: Path) -> bool:
    """Unpatch ``definitions.lua`` directly without elevation (may raise ``PermissionError``).

    Args:
        defs_path: Absolute path to ``CNI_MU/definitions.lua``.

    Returns:
        True if the patch block was removed, False if already vanilla.
    """
    content = _read_exact_text(defs_path)
    new_content, changed = _remove_patch_text(content)
    if changed:
        _write_exact_text(defs_path, new_content)
    return changed


def _run_elevated_file_op(flag: str, defs_path: Path, expect_patched: bool) -> None:
    """Invoke our own exe/script via Windows UAC to patch or unpatch a protected DCS folder.

    Args:
        flag: CLI flag (``"--elevated-patch"`` or ``"--elevated-unpatch"``).
        defs_path: Target ``definitions.lua`` path.
        expect_patched: Expected patched state once the elevated helper finishes.

    Raises:
        PermissionError: If not on Windows, user cancels UAC, or operation did not take effect.
    """
    if sys.platform != "win32":
        raise PermissionError(f"Permission denied writing {defs_path}")

    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = f'{flag} "{defs_path}"'
    else:
        entry = Path(__file__).resolve().parent.parent / "run_server.py"
        exe = sys.executable
        params = f'"{entry}" {flag} "{defs_path}"'

    # ShellExecuteW returns > 32 on success, <= 32 on error (e.g. 5 / 1223 when cancelled).
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 0)
    if rc <= 32:
        raise PermissionError(
            "Administrator permission was declined or failed when updating definitions.lua."
        )

    # Poll briefly until the elevated process completes the file update.
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        try:
            if is_definitions_patched(defs_path) == expect_patched:
                return
        except OSError:
            pass
        time.sleep(0.2)

    raise PermissionError(
        f"Timed out waiting for elevated update to {defs_path}."
    )


def patch_definitions_file(defs_path: Path) -> bool:
    """Patch ``definitions.lua``, requesting Windows UAC elevation only if write-protected.

    Args:
        defs_path: Absolute path to ``CNI_MU/definitions.lua``.

    Returns:
        True if the file changed, False if it was already patched identically.
    """
    if is_definitions_patched(defs_path):
        return False
    try:
        return apply_patch_direct(defs_path)
    except PermissionError:
        _run_elevated_file_op("--elevated-patch", defs_path, expect_patched=True)
        return True


def unpatch_definitions_file(defs_path: Path) -> bool:
    """Restore ``definitions.lua`` to exact vanilla bytes, elevating only if write-protected.

    Args:
        defs_path: Absolute path to ``CNI_MU/definitions.lua``.

    Returns:
        True if the patch was removed, False if it was already unpatched.
    """
    if not is_definitions_patched(defs_path):
        return False
    try:
        return remove_patch_direct(defs_path)
    except PermissionError:
        _run_elevated_file_op("--elevated-unpatch", defs_path, expect_patched=False)
        return True


def _strip_export_hooks(content: str) -> str:
    """Remove marked DCS GlassPad blocks and single-line ``dcs_glasspad_export.lua`` hooks.

    Leaves all other lines (SRS, Tacview, WinWing, DCS-ExportScript, etc.) untouched.

    Args:
        content: Existing ``Export.lua`` text.

    Returns:
        Cleaned ``Export.lua`` text.
    """
    cleaned = _EXPORT_BLOCK_RE.sub("", content)
    lines = cleaned.splitlines(keepends=True)
    kept = [ln for ln in lines if "dcs_glasspad_export.lua" not in ln.lower()]
    return "".join(kept)


def _expected_bundled_lua_relpaths() -> list[Path]:
    """Return relative Lua script paths expected inside ``Scripts/dcs-glasspad/``.

    Includes the global entry script plus every ``*.lua`` file under the bundled
    ``lib/`` and ``modules/`` directories. Falls back to core paths if those
    subdirectories are absent.
    """
    relpaths: list[Path] = [Path("dcs_glasspad_export.lua")]
    for sub in EXPORT_LUA_SUBDIRS:
        sub_dir = LUA_DIR / sub
        if sub_dir.is_dir():
            for src in sorted(sub_dir.glob("*.lua")):
                relpaths.append(Path(sub) / src.name)
    return relpaths


def is_export_installed(saved_games_dir: Path | None) -> tuple[bool, bool]:
    """Check whether our export script files and ``Export.lua`` hook are installed.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or ``DCS.openbeta``).

    Returns:
        Tuple ``(files_present, hook_present)``.
    """
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return False, False
    dest_dir = saved_games_dir / EXPORT_SUBDIR
    expected = _expected_bundled_lua_relpaths()
    files_present = all((dest_dir / rel).is_file() for rel in expected)
    if files_present and not (LUA_DIR / "modules").is_dir():
        # Guard against missing bundled subdirectories during minimal layouts.
        modules_dir = dest_dir / "modules"
        files_present = (dest_dir / "lib" / "common.lua").is_file() and (
            modules_dir.is_dir() and any(modules_dir.glob("*.lua"))
        )

    export_lua = saved_games_dir / "Scripts" / "Export.lua"
    hook_present = False
    if export_lua.is_file():
        try:
            text = export_lua.read_text(encoding="utf-8", errors="replace")
            hook_present = (
                (EXPORT_START_MARKER in text and EXPORT_END_MARKER in text)
                or "dcs_glasspad_export.lua" in text.lower()
            )
        except OSError:
            hook_present = False
    return files_present, hook_present


def _render_lua_config(settings: RuntimeSettings) -> str:
    """Generate ``dcs_glasspad_config.lua`` synchronized with ``RuntimeSettings``.

    Args:
        settings: Active server/UDP configuration from ``config.ini``.

    Returns:
        Lua configuration script text.
    """
    template_path = LUA_DIR / "dcs_glasspad_config.lua"
    if template_path.is_file():
        text = template_path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r'(send_host\s*=\s*)"[^"]*"', rf'\1"{settings.dcs_recv_host}"', text)
        text = re.sub(r"(send_port\s*=\s*)\d+", rf"\g<1>{settings.dcs_recv_port}", text)
        text = re.sub(r'(recv_host\s*=\s*)"[^"]*"', rf'\1"{settings.dcs_send_host}"', text)
        text = re.sub(r"(recv_port\s*=\s*)\d+", rf"\g<1>{settings.dcs_send_port}", text)
        return text
    return (
        "return {\n"
        f'    send_host = "{settings.dcs_recv_host}",\n'
        f"    send_port = {settings.dcs_recv_port},\n"
        f'    recv_host = "{settings.dcs_send_host}",\n'
        f"    recv_port = {settings.dcs_send_port},\n"
        "    poll_interval = 0.05,\n"
        "    heartbeat_interval = 1.0,\n"
        "}\n"
    )


def install_export_scripts(saved_games_dir: Path, settings: RuntimeSettings) -> list[str]:
    """Install/update our Lua export scripts and add a clean marked hook to ``Export.lua``.

    Syncs the global runner, config, ``lib/``, and ``modules/`` subdirectories while
    leaving unrelated files in ``Scripts/dcs-glasspad/`` (such as
    ``vdd_options_backup.json``) untouched.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        settings: Active UDP port settings to embed in ``dcs_glasspad_config.lua``.

    Returns:
        Human-readable list of performed actions.
    """
    actions: list[str] = []
    dest_dir = saved_games_dir / EXPORT_SUBDIR
    dest_dir.mkdir(parents=True, exist_ok=True)

    src_export = LUA_DIR / "dcs_glasspad_export.lua"
    if not src_export.is_file():
        raise FileNotFoundError(f"Bundled export script not found: {src_export}")

    shutil.copy2(src_export, dest_dir / "dcs_glasspad_export.lua")
    (dest_dir / "dcs_glasspad_config.lua").write_text(_render_lua_config(settings), encoding="utf-8")

    # Replace only lib/ and modules/ cleanly so stale scripts are removed without
    # touching top-level state files like vdd_options_backup.json.
    for sub in EXPORT_LUA_SUBDIRS:
        src_sub = LUA_DIR / sub
        if not src_sub.is_dir():
            raise FileNotFoundError(f"Bundled export script folder not found: {src_sub}")
        dest_sub = dest_dir / sub
        if dest_sub.exists():
            shutil.rmtree(dest_sub)
        shutil.copytree(src_sub, dest_sub)

    actions.append(f"Installed export scripts -> {dest_dir}")

    scripts_dir = saved_games_dir / "Scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    export_lua = scripts_dir / "Export.lua"
    existing = export_lua.read_text(encoding="utf-8", errors="replace") if export_lua.is_file() else ""
    eol = "\r\n" if "\r\n" in existing else "\n"
    cleaned = _strip_export_hooks(existing)

    if cleaned and not cleaned.endswith("\n"):
        cleaned += eol
    if cleaned.strip():
        cleaned += eol
    block = f"{EXPORT_START_MARKER}{eol}{EXPORT_HOOK_LINE}{eol}{EXPORT_END_MARKER}{eol}"
    export_lua.write_text(cleaned + block, encoding="utf-8")
    actions.append(f"Updated Export.lua hook -> {export_lua}")
    return actions


def uninstall_export_scripts(saved_games_dir: Path) -> list[str]:
    """Remove our hook from ``Export.lua`` and delete ``Scripts/dcs-glasspad/``.

    Never deletes ``Export.lua`` itself if other plugins' hooks remain.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.

    Returns:
        Human-readable list of performed actions.
    """
    actions: list[str] = []
    export_lua = saved_games_dir / "Scripts" / "Export.lua"
    if export_lua.is_file():
        original = export_lua.read_text(encoding="utf-8", errors="replace")
        cleaned = _strip_export_hooks(original)
        if cleaned != original:
            export_lua.write_text(cleaned, encoding="utf-8")
            actions.append(f"Removed hook from {export_lua}")

    dest_dir = saved_games_dir / EXPORT_SUBDIR
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
        actions.append(f"Removed {dest_dir}")
    return actions


_MULTI_MONITOR_RE = re.compile(r'\["multiMonitorSetup"\]\s*=\s*"([^"]+)"')


def get_active_monitor_setup_name(saved_games_dir: Path) -> str:
    """Read the active ``multiMonitorSetup`` profile name from ``Config/options.lua``.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or variant).

    Returns:
        Lowercase/raw MonitorSetup filename stem (defaults to ``"1camera"``).
    """
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return "1camera"
    try:
        text = options_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "1camera"
    match = _MULTI_MONITOR_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return "1camera"


def _find_lua_by_stem(folder: Path, stem: str) -> Path | None:
    """Find a ``.lua`` file inside ``folder`` matching ``stem`` case-insensitively."""
    if not folder.is_dir():
        return None
    target = stem.lower()
    try:
        for child in folder.iterdir():
            if child.is_file() and child.suffix.lower() == ".lua" and child.stem.lower() == target:
                return child
    except OSError:
        return None
    return None


def resolve_active_monitor_setup_file(
    saved_games_dir: Path,
    dcs_install_dir: Path | None = None,
) -> tuple[Path, Path | None]:
    """Resolve the target MonitorSetup file in ``Saved Games`` for the active profile.

    If the user already has a custom MonitorSetup file in ``Saved Games``, we
    inject directly into it (and never delete it on uninstall). If the active
    profile is a built-in DCS preset (like ``1Camera.lua``), we shadow-copy it
    into ``Saved Games`` so DCS loads it automatically without modifying the
    DCS installation or requiring manual selection in Settings.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        dcs_install_dir: Optional DCS World installation directory.

    Returns:
        Tuple ``(target_saved_games_path, builtin_source_path_or_none)``.
    """
    profile_stem = get_active_monitor_setup_name(saved_games_dir)
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL

    sg_existing = _find_lua_by_stem(sg_mon_dir, profile_stem)
    if sg_existing is not None:
        return sg_existing, None

    if dcs_install_dir is not None:
        builtin_src = _find_lua_by_stem(dcs_install_dir / MONITOR_SETUP_DIR_REL, profile_stem)
        if builtin_src is not None:
            return sg_mon_dir / builtin_src.name, builtin_src

    if profile_stem.lower() == "1camera":
        return sg_mon_dir / "1Camera.lua", None

    return sg_mon_dir / f"{profile_stem}.lua", None


def _find_graphics_block_span(text: str) -> tuple[int, int] | None:
    """Locate the inner character span ``(start, end)`` of ``["graphics"] = { ... }``."""
    match = re.search(r'\["graphics"\]\s*=\s*\{', text)
    if match is None:
        return None
    open_idx = match.end() - 1
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return open_idx + 1, idx
    return None


def read_graphics_options(saved_games_dir: Path) -> dict[str, Any]:
    """Read ``width``, ``height``, and ``fullScreen`` from ``Config/options.lua``.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or variant).

    Returns:
        Dict with keys present among ``"width"``, ``"height"``, and ``"fullScreen"``.
    """
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return {}
    try:
        text = options_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    span = _find_graphics_block_span(text)
    if span is None:
        return {}
    block = text[span[0] : span[1]]
    out: dict[str, Any] = {}
    for key in ("width", "height"):
        m = re.search(rf'\["{key}"\]\s*=\s*(\d+)', block)
        if m:
            out[key] = int(m.group(1))
    m_fs = re.search(r'\["fullScreen"\]\s*=\s*(true|false)', block)
    if m_fs:
        out["fullScreen"] = m_fs.group(1) == "true"
    return out


def _write_graphics_options(saved_games_dir: Path, updates: dict[str, Any]) -> bool:
    """Surgically update only the specified keys inside ``["graphics"] = { ... }``."""
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return False
    text = options_path.read_text(encoding="utf-8", errors="replace")
    span = _find_graphics_block_span(text)
    if span is None:
        return False

    start, end = span
    block = text[start:end]
    eol = "\r\n" if "\r\n" in text else "\n"
    new_block = block
    for key, val in updates.items():
        if isinstance(val, bool):
            lua_val = "true" if val else "false"
        else:
            lua_val = str(int(val))
        pattern = re.compile(rf'(\["{re.escape(key)}"\]\s*=\s*)(?:\d+|true|false)')
        if pattern.search(new_block):
            new_block = pattern.sub(rf"\g<1>{lua_val}", new_block, count=1)
        else:
            sep = "" if new_block.endswith("\n") else eol
            new_block = new_block + f'{sep}\t\t["{key}"] = {lua_val},{eol}'

    if new_block == block:
        return False
    options_path.write_text(text[:start] + new_block + text[end:], encoding="utf-8")
    return True


def apply_vdd_graphics_options(
    saved_games_dir: Path,
    total_w: int,
    total_h: int,
    *,
    fallback_w: int | None = None,
    fallback_h: int | None = None,
) -> bool:
    """Back up original graphics options (once) and expand DCS canvas to cover VDD.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        total_w: Total borderless canvas width covering primary + virtual display.
        total_h: Total borderless canvas height covering primary + virtual display.
        fallback_w: Primary monitor width to back up if ``options.lua`` was already
            expanded before a backup file existed.
        fallback_h: Primary monitor height to back up if ``options.lua`` was already
            expanded before a backup file existed.

    Returns:
        True if ``options.lua`` was modified.
    """
    backup_path = saved_games_dir / VDD_OPTIONS_BACKUP_REL
    if not backup_path.is_file():
        original = read_graphics_options(saved_games_dir)
        if original:
            orig_w = int(original.get("width", 0))
            orig_h = int(original.get("height", 0))
            # Avoid backing up an already-expanded VDD canvas when no prior backup exists.
            if (
                fallback_w is not None
                and fallback_h is not None
                and orig_w >= int(total_w)
                and orig_h >= int(total_h)
                and (int(fallback_w) < int(total_w) or int(fallback_h) < int(total_h))
            ):
                original["width"] = int(fallback_w)
                original["height"] = int(fallback_h)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path.write_text(json.dumps(original, indent=2), encoding="utf-8")
    return _write_graphics_options(
        saved_games_dir,
        {"width": int(total_w), "height": int(total_h), "fullScreen": False},
    )


def restore_vdd_graphics_options(saved_games_dir: Path) -> bool:
    """Restore original ``options.lua`` resolution/fullscreen from backup if present.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.

    Returns:
        True if original settings were restored and the backup was cleaned up.
    """
    backup_path = saved_games_dir / VDD_OPTIONS_BACKUP_REL
    if not backup_path.is_file():
        return False
    try:
        saved = json.loads(backup_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        backup_path.unlink(missing_ok=True)
        return False
    updates = {k: v for k, v in saved.items() if k in ("width", "height", "fullScreen")}
    changed = _write_graphics_options(saved_games_dir, updates) if updates else False
    backup_path.unlink(missing_ok=True)
    return changed


def _render_display_export_block(
    is_shadow: bool,
    eol: str,
    width: int = 120,
    height: int = 80,
    vdd_placement: VddPlacement | None = None,
) -> str:
    """Build the Lua block adding C-130J-only viewports (overlay or off-screen VDD).

    Uses only ``Viewports``, ``screen``, and local arithmetic so it executes cleanly
    inside DCS's minimal ``optionsUtils.lua`` sandbox.

    Args:
        is_shadow: True when injected into a shadow-copied built-in preset that
            should be deleted completely on uninstall.
        eol: Line ending style (``"\\r\\n"`` or ``"\\n"``) matching the host file.
        width: Width in pixels for each exported CNI-MU viewport.
        height: Height in pixels for each exported CNI-MU viewport.
        vdd_placement: Optional active Virtual Display placement; when set, locks
            ``Viewports.Center`` to the primary monitor and places full-size CNI
            viewports inside the off-screen virtual display.

    Returns:
        Delimited Lua snippet ready to append at EOF.
    """
    lines = [DISPLAY_START_MARKER]
    if is_shadow:
        lines.append(DISPLAY_SHADOW_TAG)
    if vdd_placement is not None:
        lines.append(DISPLAY_VDD_TAG)
        pw = int(vdd_placement.primary_width)
        ph = int(vdd_placement.primary_height)
        vp_w = min(int(width), max(60, int(vdd_placement.width) // 2))
        vp_h = min(int(height), max(40, int(vdd_placement.height)))
        vx = int(vdd_placement.x)
        vy = int(vdd_placement.y)
        req_w = max(pw, vx + vp_w * 2)
        req_h = max(ph, vy + vp_h)
        lines.extend(
            [
                "do",
                f"    if screen and screen.width and screen.height and screen.width >= {req_w} and screen.height >= {req_h} then",
                "        Viewports = Viewports or {}",
                "        Viewports.Center = {",
                "            x = 0,",
                "            y = 0,",
                f"            width = {pw},",
                f"            height = {ph},",
                "            viewDx = 0,",
                "            viewDy = 0,",
                f"            aspect = {pw} / {ph},",
                "        }",
                "        GU_MAIN_VIEWPORT = Viewports.Center",
                "        UIMainView = Viewports.Center",
                f"        C130J_PILOT_CNI   = {{ x = {vx}, y = {vy}, width = {vp_w}, height = {vp_h} }}",
                f"        C130J_COPILOT_CNI = {{ x = {vx + vp_w}, y = {vy}, width = {vp_w}, height = {vp_h} }}",
                "    end",
                "end",
                DISPLAY_END_MARKER,
            ]
        )
    else:
        lines.extend(
            [
                "do",
                "    local __main = (Viewports and Viewports.Center) or { x = 0, y = 0, width = screen.width, height = screen.height }",
                f"    local __w = {int(width)}",
                f"    local __h = {int(height)}",
                "    local __y = __main.y + __main.height - __h",
                "    C130J_PILOT_CNI   = { x = __main.x + __main.width - (__w * 2), y = __y, width = __w, height = __h }",
                "    C130J_COPILOT_CNI = { x = __main.x + __main.width - __w,       y = __y, width = __w, height = __h }",
                "end",
                DISPLAY_END_MARKER,
            ]
        )
    return eol.join(lines) + eol


def is_vdd_display_export_installed(saved_games_dir: Path | None) -> bool:
    """Return True when the installed Display Export block targets a Virtual Display."""
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return False
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return False
    try:
        for child in sg_mon_dir.iterdir():
            if not (child.is_file() and child.suffix.lower() == ".lua"):
                continue
            text = child.read_text(encoding="utf-8", errors="replace")
            if DISPLAY_VDD_TAG in text and DISPLAY_START_MARKER in text:
                return True
    except OSError:
        return False
    return False


_CENTER_WH_RE = re.compile(
    r"Viewports\.Center\s*=\s*\{[^}]*?\bwidth\s*=\s*(\d+)[^}]*?\bheight\s*=\s*(\d+)",
    re.DOTALL,
)
_PILOT_VP_RE = re.compile(
    r"C130J_PILOT_CNI\s*=\s*\{\s*x\s*=\s*(\d+)\s*,\s*y\s*=\s*(\d+)\s*,\s*width\s*=\s*(\d+)\s*,\s*height\s*=\s*(\d+)\s*\}"
)


def ensure_vdd_export_screen_guard(saved_games_dir: Path | None) -> list[Path]:
    """Upgrade legacy unguarded VDD MonitorSetup blocks with a runtime screen-size guard.

    Older builds emitted unconditional off-screen viewports that prevent DCS from
    launching after the Virtual Display is turned off and ``options.lua`` returns
    to primary resolution. This rewrites only our delimited block in place.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or ``None``).

    Returns:
        List of MonitorSetup ``.lua`` file paths that were upgraded.
    """
    upgraded: list[Path] = []
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return upgraded
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return upgraded

    for child in list(sg_mon_dir.iterdir()):
        if not (child.is_file() and child.suffix.lower() == ".lua"):
            continue
        try:
            text = child.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = _DISPLAY_BLOCK_RE.search(text)
        if match is None:
            continue
        block = match.group(0)
        if DISPLAY_VDD_TAG not in block or "screen.width >=" in block:
            continue

        c_match = _CENTER_WH_RE.search(block)
        p_match = _PILOT_VP_RE.search(block)
        if c_match is None or p_match is None:
            continue

        pw = int(c_match.group(1))
        ph = int(c_match.group(2))
        vx = int(p_match.group(1))
        vy = int(p_match.group(2))
        vp_w = int(p_match.group(3))
        vp_h = int(p_match.group(4))
        is_shadow = DISPLAY_SHADOW_TAG in block
        eol = "\r\n" if "\r\n" in text else "\n"

        synthetic = VddPlacement(
            x=vx,
            y=vy,
            width=vp_w * 2,
            height=vp_h,
            primary_width=pw,
            primary_height=ph,
            edge="below" if vy >= ph else "right",
        )
        new_block = _render_display_export_block(
            is_shadow=is_shadow,
            eol=eol,
            width=vp_w,
            height=vp_h,
            vdd_placement=synthetic,
        )
        cleaned = _DISPLAY_BLOCK_RE.sub("", text)
        if cleaned and not cleaned.endswith("\n"):
            cleaned += eol
        if cleaned.strip():
            cleaned += eol
        child.write_text(cleaned + new_block, encoding="utf-8")
        upgraded.append(child)

    return upgraded


def is_display_export_installed(saved_games_dir: Path | None) -> bool:
    """Return True when our viewport block is present in any MonitorSetup Lua file."""
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return False
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return False
    try:
        for child in sg_mon_dir.iterdir():
            if not (child.is_file() and child.suffix.lower() == ".lua"):
                continue
            text = child.read_text(encoding="utf-8", errors="replace")
            if DISPLAY_START_MARKER in text and DISPLAY_END_MARKER in text:
                return True
    except OSError:
        return False
    return False


def install_display_export(
    saved_games_dir: Path,
    dcs_install_dir: Path | None = None,
    width: int = 120,
    height: int = 80,
    vdd_placement: VddPlacement | None = None,
) -> Path:
    """Inject C-130J-only viewports (corner overlay or off-screen VDD) into MonitorSetup.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        dcs_install_dir: Optional DCS World installation directory (used to copy
            built-in presets like ``1Camera.lua`` cleanly into ``Saved Games``).
        width: Width in pixels for each exported CNI-MU viewport.
        height: Height in pixels for each exported CNI-MU viewport.
        vdd_placement: Optional active Virtual Display placement for off-screen mode.

    Returns:
        Path to the updated (or shadow-copied) MonitorSetup Lua file.
    """
    uninstall_display_export(saved_games_dir)

    target, builtin_src = resolve_active_monitor_setup_file(saved_games_dir, dcs_install_dir)
    target.parent.mkdir(parents=True, exist_ok=True)

    is_shadow = False
    if target.is_file():
        base_text = target.read_text(encoding="utf-8", errors="replace")
    elif builtin_src is not None and builtin_src.is_file():
        base_text = builtin_src.read_text(encoding="utf-8", errors="replace")
        is_shadow = True
    elif target.name.lower() == "1camera.lua":
        base_text = _FALLBACK_1CAMERA_LUA
        is_shadow = True
    else:
        raise FileNotFoundError(
            f"Active MonitorSetup file '{target.name}' was not found in Saved Games or DCS install."
        )

    eol = "\r\n" if "\r\n" in base_text else "\n"
    cleaned = _DISPLAY_BLOCK_RE.sub("", base_text)
    if cleaned and not cleaned.endswith("\n"):
        cleaned += eol
    if cleaned.strip():
        cleaned += eol

    block = _render_display_export_block(
        is_shadow=is_shadow,
        eol=eol,
        width=width,
        height=height,
        vdd_placement=vdd_placement,
    )
    target.write_text(cleaned + block, encoding="utf-8")
    return target


def uninstall_display_export(saved_games_dir: Path) -> list[Path]:
    """Remove our injected MonitorSetup block (or delete shadow copies).

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.

    Returns:
        List of modified or deleted MonitorSetup file paths.
    """
    touched: list[Path] = []
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return touched

    for child in list(sg_mon_dir.iterdir()):
        if not (child.is_file() and child.suffix.lower() == ".lua"):
            continue
        try:
            text = child.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = _DISPLAY_BLOCK_RE.search(text)
        if match is None:
            continue
        if DISPLAY_SHADOW_TAG in match.group(0):
            child.unlink()
            touched.append(child)
        else:
            cleaned = _DISPLAY_BLOCK_RE.sub("", text)
            child.write_text(cleaned, encoding="utf-8")
            touched.append(child)
    return touched


def _validate_module_id(module_id: str) -> str:
    """Validate that ``module_id`` exists in ``SUPPORTED_MODULES``."""
    if module_id not in SUPPORTED_MODULES:
        raise ValueError(f"Unsupported module: {module_id!r}")
    return module_id


def inspect_dcs_status(
    saved_games_dir: Path | None,
    dcs_install_dir: Path | None,
    module_id: str = DEFAULT_MODULE_ID,
) -> DcsInstallStatus:
    """Inspect both DCS directories and summarize the currently active mode.

    Args:
        saved_games_dir: Selected ``Saved Games/DCS`` directory (or ``None``).
        dcs_install_dir: Selected DCS World installation directory (or ``None``).
        module_id: Target aircraft module ID from ``SUPPORTED_MODULES``.

    Returns:
        ``DcsInstallStatus`` snapshot describing installed components and mode.
    """
    _validate_module_id(module_id)
    sg_valid = saved_games_dir is not None and saved_games_dir.is_dir()
    defs_path = get_definitions_path(dcs_install_dir)
    dcs_valid = defs_path is not None

    export_files, export_hook = is_export_installed(saved_games_dir if sg_valid else None)
    display_on = is_display_export_installed(saved_games_dir if sg_valid else None)
    vdd_mode = is_vdd_display_export_installed(saved_games_dir if sg_valid else None)
    patch_on = is_definitions_patched(defs_path) if defs_path is not None else False

    if display_on and patch_on:
        active_mode = "mixed"
    elif patch_on:
        active_mode = "game_patch"
    elif display_on:
        active_mode = "display_export"
    elif export_files or export_hook:
        active_mode = "none"
    else:
        active_mode = "not_installed"

    return DcsInstallStatus(
        saved_games_dir=saved_games_dir,
        dcs_install_dir=dcs_install_dir,
        saved_games_valid=sg_valid,
        dcs_install_valid=dcs_valid,
        export_files_present=export_files,
        export_hook_present=export_hook,
        display_export_installed=display_on,
        game_patch_installed=patch_on,
        active_mode=active_mode,
        vdd_display_mode=vdd_mode,
    )


def apply_export_mode(
    mode: str,
    saved_games_dir: Path,
    dcs_install_dir: Path | None,
    settings: RuntimeSettings,
    module_id: str = DEFAULT_MODULE_ID,
    use_vdd: bool = False,
) -> list[str]:
    """Switch DCS cleanly to ``none``, ``display_export``, or ``game_patch``.

    Installs/updates base export scripts first, then tears down incompatible
    enhancements so the two modes are never left enabled together.

    Args:
        mode: Target mode (``"none"``, ``"display_export"``, or ``"game_patch"``).
        saved_games_dir: Valid ``Saved Games/DCS`` directory.
        dcs_install_dir: DCS World install directory (required for ``game_patch``
            or if unpatching an existing patch).
        settings: Active runtime UDP settings for ``dcs_glasspad_config.lua``.
        module_id: Target aircraft module ID from ``SUPPORTED_MODULES``.
        use_vdd: When True in ``display_export`` mode, installs/enables the
            Virtual Display Driver and exports full-size CNI viewports off-screen.

    Returns:
        Human-readable list of performed actions.

    Raises:
        ValueError: If ``mode`` or ``module_id`` is invalid or required directories are missing.
        PermissionError: If patching/unpatching/VDD install fails due to permissions or UAC cancel.
    """
    _validate_module_id(module_id)
    if mode not in ("none", "display_export", "game_patch"):
        raise ValueError(f"Unsupported export mode: {mode!r}")
    if not saved_games_dir.is_dir():
        raise ValueError(f"Saved Games folder does not exist: {saved_games_dir}")

    defs_path = get_definitions_path(dcs_install_dir)
    if mode == "game_patch" and defs_path is None:
        raise ValueError(
            "Valid DCS World install folder containing C-130J CNI_MU/definitions.lua is required for Game Patch."
        )

    actions: list[str] = []
    actions.extend(install_export_scripts(saved_games_dir, settings))

    if mode == "none":
        for p in uninstall_display_export(saved_games_dir):
            actions.append(f"Removed Display Export -> {p}")
        if restore_vdd_graphics_options(saved_games_dir):
            actions.append("Restored DCS options.lua resolution.")
        if is_dcs_running():
            actions.append("Skipped disabling Virtual Display because DCS is still running.")
        elif disable_vdd_monitor():
            actions.append("Disabled Virtual Display monitor.")
        if defs_path is not None and unpatch_definitions_file(defs_path):
            actions.append(f"Removed Game Patch -> {defs_path}")

    elif mode == "display_export":
        if defs_path is not None and unpatch_definitions_file(defs_path):
            actions.append(f"Removed Game Patch -> {defs_path}")
        if use_vdd:
            actions.extend(install_vdd_driver(strip_height=settings.vdd_strip_height))
            placement = enable_vdd_monitor(strip_height=settings.vdd_strip_height)
            actions.append(
                f"Enabled Virtual Display ({placement.width}x{placement.height} {placement.edge} primary "
                f"at {placement.x},{placement.y})"
            )
            total_w = max(placement.primary_width, placement.x + placement.width)
            total_h = max(placement.primary_height, placement.y + placement.height)
            apply_vdd_graphics_options(
                saved_games_dir,
                total_w,
                total_h,
                fallback_w=placement.primary_width,
                fallback_h=placement.primary_height,
            )
            actions.append(f"Updated DCS options.lua -> {total_w}x{total_h} borderless")
            mon_path = install_display_export(
                saved_games_dir,
                dcs_install_dir,
                width=DEFAULT_VDD_VIEWPORT_WIDTH,
                height=DEFAULT_VDD_VIEWPORT_HEIGHT,
                vdd_placement=placement,
            )
            actions.append(f"Installed Virtual Display Export -> {mon_path}")
        else:
            if restore_vdd_graphics_options(saved_games_dir):
                actions.append("Restored DCS options.lua resolution.")
            if is_dcs_running():
                actions.append("Skipped disabling Virtual Display because DCS is still running.")
            elif disable_vdd_monitor():
                actions.append("Disabled Virtual Display monitor.")
            mon_path = install_display_export(
                saved_games_dir,
                dcs_install_dir,
                width=settings.display_export_width,
                height=settings.display_export_height,
            )
            actions.append(f"Installed Display Export -> {mon_path}")

    elif mode == "game_patch":
        for p in uninstall_display_export(saved_games_dir):
            actions.append(f"Removed Display Export -> {p}")
        if restore_vdd_graphics_options(saved_games_dir):
            actions.append("Restored DCS options.lua resolution.")
        if is_dcs_running():
            actions.append("Skipped disabling Virtual Display because DCS is still running.")
        elif disable_vdd_monitor():
            actions.append("Disabled Virtual Display monitor.")
        assert defs_path is not None
        if patch_definitions_file(defs_path):
            actions.append(f"Applied Game Patch -> {defs_path}")
        else:
            actions.append(f"Game Patch already active -> {defs_path}")

    return actions


def uninstall_all(
    saved_games_dir: Path | None,
    dcs_install_dir: Path | None,
    *,
    remove_vdd_driver: bool = False,
) -> list[str]:
    """Remove Display Export, Game Patch, export scripts, and ``Export.lua`` hook.

    Args:
        saved_games_dir: ``Saved Games/DCS`` directory (if selected).
        dcs_install_dir: DCS World install directory (if selected).
        remove_vdd_driver: When True, also removes ``Root\\MttVDD`` and ``C:\\VirtualDisplayDriver``.

    Returns:
        Human-readable list of performed actions.
    """
    actions: list[str] = []
    if saved_games_dir is not None and saved_games_dir.is_dir():
        for p in uninstall_display_export(saved_games_dir):
            actions.append(f"Removed Display Export -> {p}")
        if restore_vdd_graphics_options(saved_games_dir):
            actions.append("Restored DCS options.lua resolution.")
        actions.extend(uninstall_export_scripts(saved_games_dir))

    if is_dcs_running():
        actions.append("Skipped disabling Virtual Display because DCS is still running.")
        if remove_vdd_driver:
            actions.append("Skipped removing Virtual Display Driver because DCS is still running.")
    else:
        if disable_vdd_monitor():
            actions.append("Disabled Virtual Display monitor.")
        if remove_vdd_driver:
            actions.extend(uninstall_vdd_driver())

    defs_path = get_definitions_path(dcs_install_dir)
    if defs_path is not None and unpatch_definitions_file(defs_path):
        actions.append(f"Removed Game Patch -> {defs_path}")

    if not actions:
        actions.append("Nothing installed to remove.")
    return actions
