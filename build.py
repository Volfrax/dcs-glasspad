"""Build script for packaging DCS GlassPad into a standalone release.

Produces:
- ``dist/<name>/<name>.exe`` (single-file executable built with PyInstaller)
- ``dist/<name>/config.ini`` (editable server host/port config)
- ``dist/<name>/patch_dcs_c130j.bat`` (optional zero-dependency DCS patch/unpatch helper)
- ``dist/<name>/migrate_from_web_cni.bat`` (one-time cleanup for older dcs-web-cni installs)
- ``dist/<name>/INSTALL_EN.md`` and ``INSTALL_CN.md`` (bilingual player guides)
- ``dist/<name>/DCS_Saved_Games/Scripts/dcs-glasspad/`` (export + config Lua scripts)
- ``dist/<name>/DCS_Saved_Games/ADD_TO_Export.lua.txt`` (snippet to append safely)
- ``dist/<name>.zip`` (optional release archive wrapping ``<name>/``)

Run with the ``dcs-web-export`` conda environment:
    python build.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

# Required source assets verified before invoking PyInstaller.
REQUIRED_FILES = (
    PROJECT_ROOT / "run_server.py",
    PROJECT_ROOT / "config.ini",
    PROJECT_ROOT / "data" / "cni_pages.json",
    PROJECT_ROOT / "data" / "vanilla_defaults.json",
    PROJECT_ROOT / "frontend" / "index.html",
    PROJECT_ROOT / "lua" / "dcs_glasspad_export.lua",
    PROJECT_ROOT / "lua" / "dcs_glasspad_config.lua",
    PROJECT_ROOT / "tools" / "patch_dcs_c130j.bat",
    PROJECT_ROOT / "tools" / "migrate_from_web_cni.bat",
    PROJECT_ROOT / "docs" / "INSTALL_EN.md",
    PROJECT_ROOT / "docs" / "INSTALL_CN.md",
)

# Uvicorn, WebSockets, and backend modules loaded dynamically at runtime.
HIDDEN_IMPORTS = (
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.websockets_sansio_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "websockets.legacy",
    "websockets.legacy.server",
    "websockets.asyncio",
    "websockets.asyncio.server",
    "backend.app",
    "backend.config",
    "backend.dcs_bridge",
    "backend.dcs_manager",
    "backend.display_probe",
    "backend.gui",
    "backend.highlight_tracker",
    "backend.protocol",
    "backend.schema",
)

# Build-time or non-Windows modules that are not needed inside the server exe.
EXCLUDED_MODULES = (
    "lupa",
    "watchfiles",
    "uvloop",
    "zuvloop",
    "pytest",
)

# Snippet text written next to Scripts/ instead of shipping a file named Export.lua
# so users cannot accidentally overwrite their existing Export.lua hooks.
EXPORT_LUA_SNIPPET = """-- DCS GlassPad — Add this line to your Export.lua
--
-- [English]
-- 1. Copy the folder Scripts\\dcs-glasspad\\ into:
--      C:\\Users\\<YourName>\\Saved Games\\DCS\\Scripts\\
--    (or DCS.openbeta\\Scripts\\ if you use a separate Open Beta folder).
-- 2. Open Saved Games\\DCS\\Scripts\\Export.lua (create it if it doesn't exist).
-- 3. APPEND the last line of this file to the END of Export.lua.
--    Do NOT delete or overwrite existing lines for SRS, Tacview, WinWing, etc.!
--
-- [中文]
-- 1. 将 Scripts\\dcs-glasspad\\ 整个文件夹复制到：
--      C:\\Users\\<你的用户名>\\Saved Games\\DCS\\Scripts\\
--    （若使用独立 Open Beta 目录，则为 DCS.openbeta\\Scripts\\）。
-- 2. 打开 Saved Games\\DCS\\Scripts\\Export.lua（如不存在请新建）。
-- 3. 将本文件的最后一行追加到 Export.lua 最末尾。
--    切勿删除或覆盖 SRS、Tacview、WinWing 等原有插件的导出行！

pcall(function() dofile(lfs.writedir()..[[Scripts\\dcs-glasspad\\dcs_glasspad_export.lua]]) end)
"""


def validate_inputs() -> None:
    """Confirm PyInstaller is installed and all required project assets exist.

    Raises:
        RuntimeError: If PyInstaller cannot be imported in the active interpreter.
        FileNotFoundError: If any required source file is missing.
    """
    try:
        import PyInstaller  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "PyInstaller is not installed in the current Python environment.\n"
            f"Install it with: {sys.executable} -m pip install pyinstaller"
        ) from exc

    missing = [path for path in REQUIRED_FILES if not path.exists()]
    if missing:
        formatted = "\n  - ".join(str(p) for p in missing)
        raise FileNotFoundError(f"Missing required build inputs:\n  - {formatted}")


def run_pyinstaller(name: str, work_root: Path, clean: bool) -> Path:
    """Build the single-file executable with PyInstaller.

    Args:
        name: Base executable filename (without ``.exe`` on Windows).
        work_root: Temporary directory for PyInstaller spec, work, and dist output.
        clean: Whether to pass ``--clean`` to wipe PyInstaller's cache first.

    Returns:
        Path to the generated executable binary.

    Raises:
        RuntimeError: If PyInstaller exits with a non-zero status or produces no binary.
    """
    pyi_dist = work_root / "pyinstaller_dist"
    pyi_work = work_root / "pyinstaller_work"
    pyi_dist.mkdir(parents=True, exist_ok=True)
    pyi_work.mkdir(parents=True, exist_ok=True)

    # PyInstaller uses ';' on Windows and ':' on POSIX to separate source and dest.
    sep = os.pathsep
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name",
        name,
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        "--specpath",
        str(work_root),
        "--add-data",
        f"{PROJECT_ROOT / 'frontend'}{sep}frontend",
        "--add-data",
        f"{PROJECT_ROOT / 'data' / 'cni_pages.json'}{sep}data",
        "--add-data",
        f"{PROJECT_ROOT / 'data' / 'vanilla_defaults.json'}{sep}data",
        "--add-data",
        f"{PROJECT_ROOT / 'lua'}{sep}lua",
    ]
    if clean:
        cmd.append("--clean")
    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(PROJECT_ROOT / "run_server.py"))

    print("Running PyInstaller:")
    print("  " + " ".join(cmd))
    # Conda environments store OpenSSL/libffi/liblzma/libexpat DLLs under Library\bin.
    # Prepending that folder ensures PyInstaller bundles the matching DLLs even when
    # invoked via full python.exe path without running `conda activate` first.
    env = os.environ.copy()
    conda_bin = Path(sys.prefix) / "Library" / "bin"
    if conda_bin.exists():
        env["PATH"] = str(conda_bin) + os.pathsep + env.get("PATH", "")

    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {result.returncode}")

    exe_name = f"{name}.exe" if os.name == "nt" else name
    exe_path = pyi_dist / exe_name
    if not exe_path.exists():
        raise RuntimeError(f"Expected executable not found after build: {exe_path}")
    return exe_path


def assemble_release(exe_path: Path, release_dir: Path) -> None:
    """Populate the release directory with the exe, configs, Lua scripts, and guides.

    Args:
        exe_path: Path to the freshly built PyInstaller executable.
        release_dir: Target folder (recreated cleanly before copying).
    """
    if release_dir.exists():
        shutil.rmtree(release_dir)

    scripts_dir = release_dir / "DCS_Saved_Games" / "Scripts" / "dcs-glasspad"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(exe_path, release_dir / exe_path.name)
    shutil.copy2(PROJECT_ROOT / "config.ini", release_dir / "config.ini")
    shutil.copy2(PROJECT_ROOT / "tools" / "patch_dcs_c130j.bat", release_dir / "patch_dcs_c130j.bat")
    shutil.copy2(
        PROJECT_ROOT / "tools" / "migrate_from_web_cni.bat",
        release_dir / "migrate_from_web_cni.bat",
    )
    shutil.copy2(PROJECT_ROOT / "docs" / "INSTALL_EN.md", release_dir / "INSTALL_EN.md")
    shutil.copy2(PROJECT_ROOT / "docs" / "INSTALL_CN.md", release_dir / "INSTALL_CN.md")

    shutil.copy2(
        PROJECT_ROOT / "lua" / "dcs_glasspad_export.lua",
        scripts_dir / "dcs_glasspad_export.lua",
    )
    shutil.copy2(
        PROJECT_ROOT / "lua" / "dcs_glasspad_config.lua",
        scripts_dir / "dcs_glasspad_config.lua",
    )

    snippet_path = release_dir / "DCS_Saved_Games" / "ADD_TO_Export.lua.txt"
    snippet_path.write_text(EXPORT_LUA_SNIPPET, encoding="utf-8")


def create_zip_archive(release_dir: Path, zip_path: Path) -> None:
    """Compress ``release_dir`` into a zip archive keeping its top-level folder name.

    Args:
        release_dir: Folder whose contents will be archived.
        zip_path: Destination ``.zip`` file path.
    """
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(release_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(release_dir.name) / file_path.relative_to(release_dir)
                zf.write(file_path, arcname=arcname.as_posix())


def _format_size(num_bytes: int) -> str:
    """Format a byte count into a compact human-readable string.

    Args:
        num_bytes: Size in bytes.

    Returns:
        Formatted string such as ``"18.42 MB"`` or ``"4.1 KB"``.
    """
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def print_summary(release_dir: Path, zip_path: Path | None) -> None:
    """Print the assembled release contents and archive size.

    Args:
        release_dir: Output release directory.
        zip_path: Path to the created ``.zip`` archive, or ``None`` if skipped.
    """
    print("\n" + "=" * 60)
    print("  Build Complete")
    print("=" * 60)
    print(f"  Release folder: {release_dir}")
    for file_path in sorted(release_dir.rglob("*")):
        if file_path.is_file():
            rel = file_path.relative_to(release_dir).as_posix()
            print(f"    - {rel} ({_format_size(file_path.stat().st_size)})")
    if zip_path is not None and zip_path.exists():
        print(f"  Zip archive   : {zip_path} ({_format_size(zip_path.stat().st_size)})")
    print("=" * 60)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for the build script.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Parsed CLI namespace.
    """
    parser = argparse.ArgumentParser(description="Build standalone DCS GlassPad release.")
    parser.add_argument(
        "--name",
        default="dcs-glasspad",
        help="Base name for the executable, release folder, and zip archive (default: dcs-glasspad).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "dist",
        help="Directory where the release folder and zip archive are created (default: dist).",
    )
    parser.add_argument(
        "--no-zip",
        action="store_true",
        help="Skip creating the .zip archive after assembling the release folder.",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Reuse PyInstaller's build cache for faster iterative rebuilds.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Orchestrate validation, PyInstaller build, release assembly, and zipping.

    Args:
        argv: Optional CLI argument list.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    args = parse_args(argv)
    try:
        validate_inputs()
        work_root = PROJECT_ROOT / "build"
        output_dir = args.output_dir.resolve()
        release_dir = output_dir / args.name
        zip_path = None if args.no_zip else output_dir / f"{args.name}.zip"

        exe_path = run_pyinstaller(name=args.name, work_root=work_root, clean=not args.no_clean)
        assemble_release(exe_path=exe_path, release_dir=release_dir)
        if zip_path is not None:
            create_zip_archive(release_dir=release_dir, zip_path=zip_path)

        print_summary(release_dir=release_dir, zip_path=zip_path)
        return 0
    except Exception as exc:
        print(f"\nBUILD FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
