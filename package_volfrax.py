"""Build the Windows companion using an explicit runtime allowlist."""
from pathlib import Path
import subprocess
import sys
import build

def main():
    """Bundle configured aircraft and verified native files. Exclude test hosts."""
    import managed39 as manager
    root = Path(__file__).resolve().parent
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir",
            "--windowed", "--name", "GlassPad-Volfrax", "--icon", "assets/logo_transparent.ico"]
    for name, expected in [(manager.ADD, manager.HASH[manager.ADD]),
                           (manager.DLL, manager.HASH[manager.DLL]), ("stable.bin", manager.STABLE)]:
        path = root / "lab" / name
        if manager.p.s.digest(path) != expected:
            raise ValueError(f"Unexpected binary: {name}")
        args += ["--add-data", f"{path};lab"]
    ids = build.discover_aircraft_ids()
    for folder in ["frontend", "lua", "assets"] + [
        f"aircraft/{aid}/{sub}" for aid in ids for sub in ("data", "frontend", "lua")
    ]:
        if (root / folder).is_dir():
            args += ["--add-data", f"{folder};{folder}"]
    for name in build.collect_hidden_imports(ids) + ["windows_capture"]:
        args += ["--hidden-import", name]
    for name in (*build.EXCLUDED_MODULES, "cv2"):
        args += ["--exclude-module", name]
    subprocess.run(args + ["gui42.py"], cwd=root, check=True)

if __name__ == "__main__":
    main()
