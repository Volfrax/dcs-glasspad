"""Entry point for DCS GlassPad.

Launches the high-DPI bilingual tkinter GUI by default, while keeping CLI
flags for headless console mode (``--nogui``) and UAC-elevated patch/unpatch
helper invocations (``--elevated-patch`` / ``--elevated-unpatch``).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Parse startup flags and dispatch to GUI, console server, or elevated helper.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code (0 on success, non-zero on error).
    """
    from backend.config import DEFAULT_VDD_STRIP_HEIGHT

    parser = argparse.ArgumentParser(description="DCS GlassPad")
    parser.add_argument(
        "--nogui",
        action="store_true",
        help="Run the headless console server without opening the GUI window.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config.ini (defaults to config.ini next to the executable).",
    )
    parser.add_argument(
        "--elevated-patch",
        type=Path,
        default=None,
        help="Internal helper: patch the given definitions.lua file and exit.",
    )
    parser.add_argument(
        "--elevated-unpatch",
        type=Path,
        default=None,
        help="Internal helper: unpatch the given definitions.lua file and exit.",
    )
    parser.add_argument(
        "--elevated-vdd-install",
        type=Path,
        default=None,
        help="Internal helper: install the Virtual Display Driver from the given folder and exit.",
    )
    parser.add_argument(
        "--vdd-height",
        type=int,
        default=DEFAULT_VDD_STRIP_HEIGHT,
        help="Internal helper: desired height for the wide virtual export strip.",
    )
    parser.add_argument(
        "--elevated-vdd-uninstall",
        action="store_true",
        help="Internal helper: remove the Virtual Display Driver and exit.",
    )
    args = parser.parse_args(argv)

    if args.elevated_patch is not None:
        from backend.dcs_manager import apply_patch_direct

        apply_patch_direct(args.elevated_patch)
        return 0

    if args.elevated_unpatch is not None:
        from backend.dcs_manager import remove_patch_direct

        remove_patch_direct(args.elevated_unpatch)
        return 0

    if args.elevated_vdd_install is not None:
        from backend.config import enable_high_dpi
        from backend.vdd_manager import install_vdd_direct

        # Ensure DPI-scaled PCs (125%/150%) report real physical monitor pixels inside the UAC child.
        enable_high_dpi()
        install_vdd_direct(source_dir=args.elevated_vdd_install, strip_height=args.vdd_height)
        return 0

    if args.elevated_vdd_uninstall:
        from backend.vdd_manager import uninstall_vdd_direct

        uninstall_vdd_direct()
        return 0

    if args.nogui:
        from backend.app import main as console_main
        from backend.config import enable_high_dpi

        enable_high_dpi()
        console_argv = ["--config", str(args.config)] if args.config is not None else []
        console_main(console_argv)
        return 0

    from backend.gui import launch_gui

    launch_gui(config_path=args.config, auto_start=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
