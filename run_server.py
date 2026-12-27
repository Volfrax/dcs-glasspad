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
    args = parser.parse_args(argv)

    if args.elevated_patch is not None:
        from backend.dcs_manager import apply_patch_direct

        apply_patch_direct(args.elevated_patch)
        return 0

    if args.elevated_unpatch is not None:
        from backend.dcs_manager import remove_patch_direct

        remove_patch_direct(args.elevated_unpatch)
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
