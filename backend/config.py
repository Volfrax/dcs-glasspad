"""Configuration constants, module registry, and C-130J CNI-MU command mappings.

Command IDs match ``Cockpit/Scripts/command_defs.lua`` where ``P_CNI`` and
``C_CNI`` each reset the counter to 3000 before declaring identical button
sequences starting at 3001.
"""

from __future__ import annotations

import configparser
import sys
from dataclasses import dataclass
from pathlib import Path


def get_bundle_dir() -> Path:
    """Return the root directory containing bundled read-only assets.

    In a PyInstaller ``--onefile`` executable, bundled assets (``frontend/`` and
    ``data/``) are extracted to ``sys._MEIPASS``. When running from source, this
    is the repository root.

    Returns:
        Absolute path to the bundled asset root directory.
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def get_app_dir() -> Path:
    """Return the directory where the executable (or source repo) lives.

    External user-editable files such as ``config.ini`` and optional schema
    overrides live here rather than inside PyInstaller's temp extraction folder.

    Returns:
        Absolute path to the application directory.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _resolve_data_file(filename: str, app_dir: Path, bundle_dir: Path) -> Path:
    """Locate a data JSON file, allowing an external override next to the exe.

    Args:
        filename: File name inside ``data/`` (e.g. ``"cni_pages.json"``).
        app_dir: Directory containing the exe (or project root in dev mode).
        bundle_dir: Directory containing PyInstaller-bundled data files.

    Returns:
        Path to the data file to load.
    """
    external = app_dir / "data" / filename
    if external.exists():
        return external
    return bundle_dir / "data" / filename


BUNDLE_DIR = get_bundle_dir()
APP_DIR = get_app_dir()
PROJECT_ROOT = APP_DIR
LUA_DIR = BUNDLE_DIR / "lua"
SCHEMA_PATH = _resolve_data_file("cni_pages.json", APP_DIR, BUNDLE_DIR)
VANILLA_DEFAULTS_PATH = _resolve_data_file("vanilla_defaults.json", APP_DIR, BUNDLE_DIR)
FRONTEND_DIR = BUNDLE_DIR / "frontend"
DEFAULT_CONFIG_PATH = APP_DIR / "config.ini"

# Built-in fallback defaults used when config.ini is absent or omits a key.
DEFAULT_HTTP_HOST = "0.0.0.0"
DEFAULT_HTTP_PORT = 8130
DEFAULT_DCS_RECV_HOST = "127.0.0.1"
DEFAULT_DCS_RECV_PORT = 26130
DEFAULT_DCS_SEND_HOST = "127.0.0.1"
DEFAULT_DCS_SEND_PORT = 26131
DEFAULT_DCS_TIMEOUT_SEC = 3.0
DEFAULT_DISPLAY_EXPORT_WIDTH = 120
DEFAULT_DISPLAY_EXPORT_HEIGHT = 80
DEFAULT_DISPLAY_EXPORT_POLL_MS = 500
DEFAULT_DISPLAY_EXPORT_SETTLE_MS = 80


@dataclass(frozen=True)
class ModuleSpec:
    """Describes one supported DCS aircraft module and its browser entry page."""

    module_id: str
    display_name: str
    frontend_entry: str


DEFAULT_MODULE_ID = "c130j"

# Registry of supported DCS modules. The backend serves the active module's
# frontend_entry page on "/" based on the launcher selection or config.ini.
SUPPORTED_MODULES: dict[str, ModuleSpec] = {
    "c130j": ModuleSpec(
        module_id="c130j",
        display_name="C-130J-30",
        frontend_entry="index.html",
    ),
}


def enable_high_dpi() -> None:
    """Enable Windows Per-Monitor DPI Awareness v2 before creating windows or capturing pixels.

    Falls back gracefully through earlier Windows DPI APIs and does nothing on
    non-Windows platforms.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        import ctypes

        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


@dataclass(frozen=True)
class RuntimeSettings:
    """Network hosts, ports, timeout, and optional Display Export settings."""

    http_host: str = DEFAULT_HTTP_HOST
    http_port: int = DEFAULT_HTTP_PORT
    dcs_recv_host: str = DEFAULT_DCS_RECV_HOST
    dcs_recv_port: int = DEFAULT_DCS_RECV_PORT
    dcs_send_host: str = DEFAULT_DCS_SEND_HOST
    dcs_send_port: int = DEFAULT_DCS_SEND_PORT
    dcs_timeout_sec: float = DEFAULT_DCS_TIMEOUT_SEC
    dcs_saved_games_dir: str = ""
    display_export_enabled: bool | None = None
    display_export_width: int = DEFAULT_DISPLAY_EXPORT_WIDTH
    display_export_height: int = DEFAULT_DISPLAY_EXPORT_HEIGHT
    display_export_poll_ms: int = DEFAULT_DISPLAY_EXPORT_POLL_MS
    display_export_settle_ms: int = DEFAULT_DISPLAY_EXPORT_SETTLE_MS
    default_module: str = DEFAULT_MODULE_ID
    config_path: Path | None = None


@dataclass(frozen=True)
class UiPreferences:
    """User preferences persisted in ``config.ini`` under ``[ui]`` and ``[paths]``."""

    language: str = "en"
    dcs_install_dir: str = ""
    dcs_saved_games_dir: str = ""
    selected_module: str = DEFAULT_MODULE_ID


def load_ui_preferences(config_path: Path | None = None) -> UiPreferences:
    """Load launcher language, active module, and DCS directories from ``config.ini``.

    Args:
        config_path: Optional explicit path to ``config.ini``; defaults to
            ``DEFAULT_CONFIG_PATH``.

    Returns:
        Populated ``UiPreferences`` instance (defaults if the file or keys are absent).
    """
    target = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
    if not target.exists():
        return UiPreferences()

    parser = configparser.ConfigParser()
    try:
        with target.open("r", encoding="utf-8-sig") as fh:
            parser.read_file(fh)
    except (OSError, configparser.Error):
        return UiPreferences()

    lang = parser.get("ui", "language", fallback="en").strip().lower()
    if lang not in ("en", "zh"):
        lang = "en"
    module_id = parser.get("ui", "module", fallback=DEFAULT_MODULE_ID).strip().lower()
    if module_id not in SUPPORTED_MODULES:
        module_id = DEFAULT_MODULE_ID
    install_dir = parser.get("paths", "dcs_install_dir", fallback="").strip()
    saved_games_dir = parser.get("paths", "dcs_saved_games_dir", fallback="").strip()
    return UiPreferences(
        language=lang,
        dcs_install_dir=install_dir,
        dcs_saved_games_dir=saved_games_dir,
        selected_module=module_id,
    )


def save_ui_preferences(prefs: UiPreferences, config_path: Path | None = None) -> Path:
    """Save launcher language, active module, and DCS paths to ``config.ini``.

    Args:
        prefs: Preferences to persist.
        config_path: Optional explicit path to ``config.ini``; defaults to
            ``DEFAULT_CONFIG_PATH``.

    Returns:
        Resolved path of the written configuration file.
    """
    target = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
    parser = configparser.ConfigParser()
    if target.exists():
        try:
            with target.open("r", encoding="utf-8-sig") as fh:
                parser.read_file(fh)
        except (OSError, configparser.Error):
            parser = configparser.ConfigParser()

    if not parser.has_section("ui"):
        parser.add_section("ui")
    parser.set("ui", "language", prefs.language if prefs.language in ("en", "zh") else "en")
    module_id = prefs.selected_module if prefs.selected_module in SUPPORTED_MODULES else DEFAULT_MODULE_ID
    parser.set("ui", "module", module_id)

    if not parser.has_section("paths"):
        parser.add_section("paths")
    parser.set("paths", "dcs_install_dir", prefs.dcs_install_dir.strip())
    parser.set("paths", "dcs_saved_games_dir", prefs.dcs_saved_games_dir.strip())

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        parser.write(fh)
    return target


def _parse_port(parser: configparser.ConfigParser, section: str, option: str, fallback: int) -> int:
    """Read and validate a TCP/UDP port number from ``config.ini``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name (e.g. ``"server"`` or ``"dcs"``).
        option: Key name inside the section.
        fallback: Default port used if the option is missing.

    Returns:
        Validated port integer in the range 1..65535.

    Raises:
        ValueError: If the configured value is not an integer port in range.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid port for [{section}] {option}: {raw!r} (expected integer 1-65535)") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Invalid port for [{section}] {option}: {port} (must be between 1 and 65535)")
    return port


def _parse_positive_float(
    parser: configparser.ConfigParser, section: str, option: str, fallback: float
) -> float:
    """Read and validate a strictly positive float setting from ``config.ini``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default value used if the option is missing.

    Returns:
        Validated positive float value.

    Raises:
        ValueError: If the configured value cannot be parsed or is not > 0.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid number for [{section}] {option}: {raw!r} (expected positive number)") from exc
    if value <= 0:
        raise ValueError(f"Invalid value for [{section}] {option}: {value} (must be > 0)")
    return value


def _parse_host(parser: configparser.ConfigParser, section: str, option: str, fallback: str) -> str:
    """Read a host/IP string from ``config.ini``, falling back if empty.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default host string used if the option is missing or blank.

    Returns:
        Trimmed host or IP address string.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    return raw or fallback


def _parse_optional_bool(parser: configparser.ConfigParser, section: str, option: str) -> bool | None:
    """Read an optional boolean setting where ``"auto"`` or empty means ``None``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.

    Returns:
        ``True``, ``False``, or ``None`` for automatic detection.

    Raises:
        ValueError: If the value is not a recognized boolean or ``"auto"``.
    """
    if not parser.has_option(section, option):
        return None
    raw = parser.get(section, option).strip().lower()
    if raw in ("", "auto"):
        return None
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(
        f"Invalid boolean for [{section}] {option}: {raw!r} (expected auto, true, or false)"
    )


def _parse_bounded_int(
    parser: configparser.ConfigParser,
    section: str,
    option: str,
    fallback: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Read and validate an integer setting within optional bounds.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default integer used when the option is missing.
        min_value: Inclusive lower bound.
        max_value: Optional inclusive upper bound.

    Returns:
        Validated integer value.

    Raises:
        ValueError: If the value is not an integer or falls outside bounds.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        val = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for [{section}] {option}: {raw!r}") from exc
    if val < min_value or (max_value is not None and val > max_value):
        bound_desc = f"{min_value}-{max_value}" if max_value is not None else f">= {min_value}"
        raise ValueError(f"Invalid value for [{section}] {option}: {val} (expected {bound_desc})")
    return val


def load_runtime_settings(config_path: Path | None = None) -> RuntimeSettings:
    """Load server and DCS UDP settings from an INI file.

    When ``config_path`` is omitted, looks for ``DEFAULT_CONFIG_PATH`` next to
    the executable (or repo root). If that default file does not exist, built-in
    defaults are returned silently. Passing an explicit ``config_path`` that
    does not exist raises ``FileNotFoundError``.

    Args:
        config_path: Optional explicit path to a ``config.ini`` file.

    Returns:
        Populated ``RuntimeSettings`` instance.

    Raises:
        FileNotFoundError: If an explicitly requested ``config_path`` is missing.
        ValueError: If any port, timeout, or Display Export value in the INI file is invalid.
    """
    explicit = config_path is not None
    target = Path(config_path).resolve() if explicit else DEFAULT_CONFIG_PATH

    if not target.exists():
        if explicit:
            raise FileNotFoundError(f"Configuration file not found: {target}")
        return RuntimeSettings(config_path=None)

    parser = configparser.ConfigParser()
    # Use utf-8-sig so files edited and saved with a BOM in Windows Notepad load cleanly.
    with target.open("r", encoding="utf-8-sig") as fh:
        parser.read_file(fh)

    raw_module = parser.get("ui", "module", fallback=DEFAULT_MODULE_ID).strip().lower()
    default_module = raw_module if raw_module in SUPPORTED_MODULES else DEFAULT_MODULE_ID

    return RuntimeSettings(
        http_host=_parse_host(parser, "server", "host", DEFAULT_HTTP_HOST),
        http_port=_parse_port(parser, "server", "port", DEFAULT_HTTP_PORT),
        dcs_recv_host=_parse_host(parser, "dcs", "recv_host", DEFAULT_DCS_RECV_HOST),
        dcs_recv_port=_parse_port(parser, "dcs", "recv_port", DEFAULT_DCS_RECV_PORT),
        dcs_send_host=_parse_host(parser, "dcs", "send_host", DEFAULT_DCS_SEND_HOST),
        dcs_send_port=_parse_port(parser, "dcs", "send_port", DEFAULT_DCS_SEND_PORT),
        dcs_timeout_sec=_parse_positive_float(parser, "dcs", "timeout_sec", DEFAULT_DCS_TIMEOUT_SEC),
        dcs_saved_games_dir=parser.get("paths", "dcs_saved_games_dir", fallback="").strip(),
        display_export_enabled=_parse_optional_bool(parser, "display_export", "enabled"),
        display_export_width=_parse_bounded_int(
            parser, "display_export", "width", DEFAULT_DISPLAY_EXPORT_WIDTH, min_value=60, max_value=1000
        ),
        display_export_height=_parse_bounded_int(
            parser, "display_export", "height", DEFAULT_DISPLAY_EXPORT_HEIGHT, min_value=40, max_value=1000
        ),
        display_export_poll_ms=_parse_bounded_int(
            parser, "display_export", "poll_ms", DEFAULT_DISPLAY_EXPORT_POLL_MS, min_value=100
        ),
        display_export_settle_ms=_parse_bounded_int(
            parser, "display_export", "settle_ms", DEFAULT_DISPLAY_EXPORT_SETTLE_MS, min_value=0
        ),
        default_module=default_module,
        config_path=target,
    )


def _load_module_defaults() -> RuntimeSettings:
    """Load default settings on module import without crashing on bad CLI configs.

    Returns:
        Settings from ``DEFAULT_CONFIG_PATH`` if valid and present, else defaults.
    """
    try:
        return load_runtime_settings()
    except (OSError, ValueError, configparser.Error):
        return RuntimeSettings(config_path=None)


_ACTIVE_DEFAULTS = _load_module_defaults()

# Network configuration (UDP defaults to localhost between DCS Lua and Python).
DCS_HOST = _ACTIVE_DEFAULTS.dcs_recv_host
DCS_RECV_HOST = _ACTIVE_DEFAULTS.dcs_recv_host
DCS_RECV_PORT = _ACTIVE_DEFAULTS.dcs_recv_port  # Python listens here for JSON frames sent by DCS Lua
DCS_SEND_HOST = _ACTIVE_DEFAULTS.dcs_send_host
DCS_SEND_PORT = _ACTIVE_DEFAULTS.dcs_send_port  # Python sends "<device>,<cmd>,<val>" commands here

# HTTP/WebSocket server bind settings for LAN iPad access.
HTTP_HOST = _ACTIVE_DEFAULTS.http_host
HTTP_PORT = _ACTIVE_DEFAULTS.http_port

# Seconds without a DCS packet before marking the live link disconnected.
DCS_TIMEOUT_SEC = _ACTIVE_DEFAULTS.dcs_timeout_sec

# DCS device IDs from C-130J Cockpit/Scripts/devices.lua.
SEAT_DEVICE_IDS: dict[str, int] = {
    "pilot": 25,    # P_CNI
    "copilot": 26,  # C_CNI
}

VALID_SEATS = tuple(SEAT_DEVICE_IDS.keys())


@dataclass(frozen=True)
class CniCommand:
    """Represents a clickable CNI-MU button command and its press/release values."""

    cmd_id: int
    press_value: float = 1.0
    release_value: float = 0.0


# Exact command table derived from C-130J command_defs.lua (P_CNI / C_CNI).
CNI_COMMANDS: dict[str, CniCommand] = {
    # Line select keys (left top-to-bottom, then right top-to-bottom).
    "LSK_L1": CniCommand(3001),
    "LSK_L2": CniCommand(3002),
    "LSK_L3": CniCommand(3003),
    "LSK_L4": CniCommand(3004),
    "LSK_L5": CniCommand(3005),
    "LSK_L6": CniCommand(3006),
    "LSK_R1": CniCommand(3007),
    "LSK_R2": CniCommand(3008),
    "LSK_R3": CniCommand(3009),
    "LSK_R4": CniCommand(3010),
    "LSK_R5": CniCommand(3011),
    "LSK_R6": CniCommand(3012),
    # Mode / page keys.
    "COMM_TUNE": CniCommand(3013),
    "TOLD": CniCommand(3014),
    "NAV_CTRL": CniCommand(3015),
    "INDEX": CniCommand(3016),
    "MC_INDX": CniCommand(3017),
    "DIR": CniCommand(3018),
    "LEGS": CniCommand(3019),
    "MARK": CniCommand(3020),
    "IFF": CniCommand(3021),
    "NAV_TUNE": CniCommand(3022),
    "MSN": CniCommand(3023),
    "CAPS": CniCommand(3024),
    # Action / paging / edit keys.
    "EXEC": CniCommand(3025),
    "NEXT": CniCommand(3026),
    "PREV": CniCommand(3027),
    "DEL": CniCommand(3028),
    "CLR": CniCommand(3029),
    # Numeric keypad.
    "KBD_0": CniCommand(3030),
    "KBD_1": CniCommand(3031),
    "KBD_2": CniCommand(3032),
    "KBD_3": CniCommand(3033),
    "KBD_4": CniCommand(3034),
    "KBD_5": CniCommand(3035),
    "KBD_6": CniCommand(3036),
    "KBD_7": CniCommand(3037),
    "KBD_8": CniCommand(3038),
    "KBD_9": CniCommand(3039),
    "KBD_DOT": CniCommand(3040),
    "KBD_PLUSMINUS": CniCommand(3041),
    # Alpha keypad (A..Z = 3042..3067).
    **{f"KBD_{chr(ord('A') + i)}": CniCommand(3042 + i) for i in range(26)},
    "KBD_SLASH": CniCommand(3068),
    "KBD_SPACE": CniCommand(3069),
    # Brightness rocker uses stop_value = 0.5 in clickable_defs.lua (cni_brt).
    "BRT_UP": CniCommand(3070, press_value=1.0, release_value=0.5),
    "BRT_DN": CniCommand(3071, press_value=0.0, release_value=0.5),
}
