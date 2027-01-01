"""Install and verify the optional display strip before starting DCS."""
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from backend.config import enable_high_dpi, load_runtime_settings
from backend import dcs_manager as manager, vdd_manager as vdd
from aircraft.f16c import display


def main():
    """Only configure the existing GlassPad profile, preserving the primary monitor."""
    enable_high_dpi()
    folder = Path(load_runtime_settings().dcs_saved_games_dir)
    if manager.is_dcs_running():
        raise SystemExit("Please close DCS before setting up the instrument display.")
    if manager.get_active_monitor_setup_name(folder).lower() != display.PROFILE or not display.layout(folder):
        raise SystemExit("Select F-16C Display Export in GlassPad first.")
    before = next(m for m in vdd.enumerate_monitors() if m.is_primary)
    if "--check" not in sys.argv:
        print(vdd.install_vdd_driver(strip_height=512), flush=True)
        print(vdd.enable_vdd_monitor(strip_height=512), flush=True)
        time.sleep(1)
    monitors = vdd.enumerate_monitors()
    print(monitors, flush=True)
    current = next(m for m in monitors if m.is_primary)
    if current.is_vdd or (before.width, before.height) != (current.width, current.height):
        raise SystemExit("Primary monitor changed, leaving DCS settings untouched.")
    cfg = display.plan(monitors)
    if not cfg["horizontal"] or not any(m.is_vdd and m.x==0 and m.y==current.height and m.width==current.width for m in monitors):
        raise SystemExit("No full-width virtual display below the primary.")
    if "--check" not in sys.argv:
        manager.configure_edge(folder, "f16c", True)
    if not display.profile_matches(folder, display.layout(folder), cfg):
        raise SystemExit("The saved profile does not match Windows.")
    print("Ready. DCS canvas:", cfg["canvas"], "Primary:", current.width, current.height)


if __name__ == "__main__":
    main()
