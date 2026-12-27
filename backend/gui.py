"""High-DPI, bilingual (EN / 中文) tkinter launcher for DCS GlassPad.

Replaces the raw console window with a compact desktop manager that:
- Auto-starts the FastAPI/Uvicorn server in a background thread (with Start/Stop).
- Shows copyable browser/tablet LAN URL and live DCS connection/export mode status.
- Selects the active DCS module (determining which page the server supplies).
- Auto-detects DCS World & Saved Games paths and active toggle-highlight mode.
- Switches cleanly between ``None``, ``Display Export``, and ``Game Patch``.
- Supports one-click ``Uninstall All``.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import uvicorn

from backend.app import _detect_lan_ips, create_app
from backend.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_MODULE_ID,
    SUPPORTED_MODULES,
    RuntimeSettings,
    UiPreferences,
    enable_high_dpi,
    load_runtime_settings,
    load_ui_preferences,
    save_ui_preferences,
)
from backend.dcs_manager import (
    DcsInstallStatus,
    apply_export_mode,
    detect_dcs_install_dirs,
    detect_saved_games_dirs,
    inspect_dcs_status,
    uninstall_all,
)

logger = logging.getLogger(__name__)

# Complete English / Simplified Chinese UI string table.
STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "app_title": "DCS GlassPad",
        "lang_btn": "中文",
        "sec_server": "Server & Browser Connection",
        "status_running": "Server Running",
        "status_stopped": "Server Stopped",
        "status_starting": "Starting...",
        "btn_start": "Start Server",
        "btn_stop": "Stop Server",
        "lbl_url": "Web URL:",
        "btn_copy": "Copy URL",
        "btn_copied": "Copied!",
        "btn_open": "Open",
        "dcs_waiting": "DCS: Waiting for mission...",
        "dcs_connected": "DCS: Connected ({aircraft} · {mode})",
        "mode_tag_patched": "Patched",
        "mode_tag_display_export": "Display Export",
        "mode_tag_vanilla": "Vanilla",
        "sec_setup": "DCS Setup & Module",
        "lbl_saved_games": "Saved Games:",
        "lbl_dcs_dir": "DCS Install:",
        "lbl_module": "Module:",
        "btn_browse": "Browse…",
        "lbl_detected": "Detected:",
        "state_not_installed": "Not Installed",
        "state_none": "None",
        "state_display_export": "Display Export",
        "state_game_patch": "Game Patch",
        "state_mixed": "Mixed (Display Export + Game Patch — click Apply to fix)",
        "lbl_choose_mode": "Highlight Mode:",
        "opt_none": "None (Base Export Only)",
        "opt_display": "Display Export (Integrity Check Safe)",
        "opt_patch": "Game Patch (Exact Highlights)",
        "info_none": (
            "Uses only the standard DCS export script — completely Integrity Check safe and leaves game files untouched.\n"
            "Some toggle highlights cannot be read reliably and will show a '?' marker; tap the text in your browser to fix it."
        ),
        "info_display": (
            "Reads toggle highlights from small C-130J-only displays added to your screen — Integrity Check safe and does not affect other aircraft.\n"
            "Shows a small CNI strip in the lower-right corner of your main monitor while flying the C-130J."
        ),
        "info_patch": (
            "Modifies one C-130J cockpit file so every toggle highlight and font size is 100% exact without adding anything to your screen.\n"
            "DCS updates or repairs will reset the patch (just click Apply again), and strict multiplayer servers may flag Integrity Check."
        ),
        "btn_apply": "Apply Mode",
        "btn_refresh": "Refresh Status",
        "btn_uninstall": "Uninstall All",
        "dlg_err_title": "Error",
        "dlg_ok_title": "Done",
        "err_no_sg": "Please select a valid DCS Saved Games folder first (e.g. Saved Games\\DCS).",
        "err_no_dcs": (
            "Please select a valid DCS World installation folder with the C-130J module installed."
        ),
        "confirm_uninstall": (
            "Remove all DCS GlassPad scripts, display outputs, and the game patch (if applied)?\n\n"
            "Your other DCS plugins (SRS, Tacview, etc.) will not be touched."
        ),
        "msg_applied": "Applied mode: {mode}. Restart your DCS mission for changes to take effect.",
        "msg_uninstalled": "Uninstall complete.",
        "browse_sg": "Select DCS Saved Games folder",
        "browse_dcs": "Select DCS World installation folder",
        "port_note": "Port {port} · {config}",
        "config_builtin": "built-in defaults",
    },
    "zh": {
        "app_title": "DCS GlassPad",
        "lang_btn": "EN",
        "sec_server": "服务与浏览器连接",
        "status_running": "服务运行中",
        "status_stopped": "服务已停止",
        "status_starting": "正在启动...",
        "btn_start": "启动服务",
        "btn_stop": "停止服务",
        "lbl_url": "网页地址：",
        "btn_copy": "复制地址",
        "btn_copied": "已复制！",
        "btn_open": "打开",
        "dcs_waiting": "DCS：等待任务数据...",
        "dcs_connected": "DCS：已连接（{aircraft} · {mode}）",
        "mode_tag_patched": "补丁模式",
        "mode_tag_display_export": "显示器导出",
        "mode_tag_vanilla": "原版模式",
        "sec_setup": "DCS 配置与模组",
        "lbl_saved_games": "存档目录：",
        "lbl_dcs_dir": "游戏目录：",
        "lbl_module": "模组：",
        "btn_browse": "浏览…",
        "lbl_detected": "当前检测：",
        "state_not_installed": "未安装",
        "state_none": "无增强",
        "state_display_export": "显示器导出",
        "state_game_patch": "游戏补丁",
        "state_mixed": "混合状态（同时存在显示器导出与补丁 — 点击应用以修正）",
        "lbl_choose_mode": "高亮模式：",
        "opt_none": "无（仅基础导出脚本）",
        "opt_display": "显示器导出（可过绿盾）",
        "opt_patch": "游戏补丁（精确高亮）",
        "info_none": (
            "仅使用标准导出脚本，保持绿盾且不修改任何游戏文件。\n"
            "部分选项的高亮状态无法可靠读取，会显示“?”标记，需在浏览器中点击文字手动校正。"
        ),
        "info_display": (
            "通过主屏幕右下角的小窗口读取高亮状态，保持绿盾且不影响其他机型。\n"
            "驾驶 C-130J 时，主屏幕右下角会出现一条小型 CNI 画面。"
        ),
        "info_patch": (
            "修改一个 C-130J 座舱文件，无需在屏幕上显示小窗口即可 100% 精确同步所有高亮与字号。\n"
            "游戏更新或修复后会失效（重新点击应用即可），且严格联机服务器可能触发红盾。"
        ),
        "btn_apply": "应用模式",
        "btn_refresh": "刷新状态",
        "btn_uninstall": "全部卸载",
        "dlg_err_title": "错误",
        "dlg_ok_title": "完成",
        "err_no_sg": "请先选择有效的 DCS 存档目录（例如 Saved Games\\DCS）。",
        "err_no_dcs": (
            "请选择已安装 C-130J 模组的有效 DCS World 游戏目录。"
        ),
        "confirm_uninstall": (
            "确定要卸载所有 DCS GlassPad 脚本、显示输出和游戏补丁吗？\n\n"
            "其他插件（SRS、Tacview 等）不会受到影响。"
        ),
        "msg_applied": "已应用模式：{mode}。重启当前 DCS 任务后生效。",
        "msg_uninstalled": "已完成卸载。",
        "browse_sg": "选择 DCS 存档目录（Saved Games）",
        "browse_dcs": "选择 DCS World 安装目录",
        "port_note": "端口 {port} · {config}",
        "config_builtin": "内置默认配置",
    },
}


class ServerController:
    """Runs FastAPI/Uvicorn inside a daemon thread with clean start/stop control."""

    def __init__(self, settings: RuntimeSettings, active_module: str = DEFAULT_MODULE_ID) -> None:
        """Initialize the controller without starting the server yet.

        Args:
            settings: Network host, port, and DCS UDP settings.
            active_module: Initial module ID determining which web page ``/`` serves.
        """
        self.settings = settings
        self._active_module = active_module if active_module in SUPPORTED_MODULES else DEFAULT_MODULE_ID
        self._thread: threading.Thread | None = None
        self._server: uvicorn.Server | None = None
        self._fastapi_app: Any = None
        self._lock = threading.Lock()
        self._started_event = threading.Event()
        self._error: str | None = None

    @property
    def active_module(self) -> str:
        """Currently selected module ID served by the FastAPI backend."""
        return self._active_module

    def set_active_module(self, module_id: str) -> None:
        """Switch the active module served on ``/`` immediately (even while running).

        Args:
            module_id: Module identifier from ``SUPPORTED_MODULES``.

        Raises:
            ValueError: If ``module_id`` is not in ``SUPPORTED_MODULES``.
        """
        if module_id not in SUPPORTED_MODULES:
            raise ValueError(f"Unsupported module: {module_id!r}")
        self._active_module = module_id
        if self._fastapi_app is not None:
            self._fastapi_app.state.active_module = module_id

    @property
    def is_running(self) -> bool:
        """True while the background Uvicorn thread is alive and serving."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def last_error(self) -> str | None:
        """Most recent startup error message, if any."""
        return self._error

    @property
    def bridge(self) -> Any | None:
        """Active ``DcsUdpBridge`` instance for polling live DCS status."""
        if self._fastapi_app is None:
            return None
        return getattr(self._fastapi_app.state, "bridge", None)

    def start(self) -> None:
        """Start FastAPI/Uvicorn in a dedicated background thread if not running."""
        with self._lock:
            if self.is_running:
                return
            self._error = None
            self._started_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="uvicorn-bg", daemon=True)
            self._thread.start()

    def _run_loop(self) -> None:
        """Create an isolated asyncio event loop and serve until ``stop()`` is called."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            self._fastapi_app = create_app(self.settings)
            self._fastapi_app.state.active_module = self._active_module
            # log_config=None avoids Uvicorn touching sys.stdout/sys.stderr when
            # packaged as a PyInstaller --windowed executable (where both are None).
            cfg = uvicorn.Config(
                self._fastapi_app,
                host=self.settings.http_host,
                port=self.settings.http_port,
                reload=False,
                log_config=None,
                access_log=False,
            )
            server = uvicorn.Server(cfg)
            self._server = server
            self._started_event.set()
            loop.run_until_complete(server.serve())
        except Exception as exc:
            self._error = str(exc)
            logger.error("Server failed: %s", exc)
        finally:
            self._server = None
            self._started_event.set()
            try:
                loop.close()
            except Exception:
                pass

    def stop(self, timeout: float = 4.0) -> None:
        """Signal Uvicorn to shut down gracefully and join the background thread.

        Args:
            timeout: Maximum seconds to wait for clean exit.
        """
        with self._lock:
            server = self._server
            thread = self._thread
        if server is not None:
            server.should_exit = True
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._thread = None
            self._server = None


class GlassPadLauncherApp:
    """Bilingual, high-DPI ``tkinter``/``ttk`` launcher and DCS mode manager."""

    def __init__(
        self,
        root: tk.Tk,
        config_path: Path | None = None,
        *,
        auto_start: bool = True,
    ) -> None:
        """Build the launcher UI, inspect DCS paths, and optionally start the server.

        Args:
            root: Root ``tk.Tk`` window (created after ``enable_high_dpi()``).
            config_path: Optional explicit ``config.ini`` path.
            auto_start: When True, starts the FastAPI server immediately on launch.
        """
        self.root = root
        self.config_path = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
        self.settings = load_runtime_settings(config_path)
        self.prefs = load_ui_preferences(self.config_path)
        self.lang = self.prefs.language if self.prefs.language in ("en", "zh") else "en"
        self._selected_module_id = (
            self.prefs.selected_module
            if self.prefs.selected_module in SUPPORTED_MODULES
            else DEFAULT_MODULE_ID
        )

        # Compute crisp DPI scaling factors from actual monitor DPI.
        dpi = float(self.root.winfo_fpixels("1i"))
        self.scale = max(1.0, dpi / 96.0)
        self.root.tk.call("tk", "scaling", dpi / 72.0)

        self.server = ServerController(self.settings, active_module=self._selected_module_id)

        self._dcs_candidates: list[Path] = []
        self._sg_candidates: list[Path] = []
        self._current_status: DcsInstallStatus | None = None
        self._wrap_labels: list[tk.Label] = []
        self._busy = False
        self._closed = False
        self._copied_after_id: str | None = None

        self._configure_styles()
        self._init_variables()
        self._build_ui()
        self._discover_paths()
        self._apply_language()
        self.refresh_status(sync_radio=True)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(400, self._poll_server_status)

        if auto_start:
            self.start_server()

    def _px(self, base: float) -> int:
        """Scale a logical 96-DPI pixel size to the active monitor DPI."""
        return max(1, int(round(base * self.scale)))

    def _t(self, key: str, **kwargs: Any) -> str:
        """Look up a localized UI string for the active language."""
        template = STRINGS[self.lang].get(key, STRINGS["en"].get(key, key))
        return template.format(**kwargs) if kwargs else template

    def _ui_font_family(self) -> str:
        """Choose the cleanest installed font family for EN/中文 text on Windows."""
        if sys.platform == "win32":
            return "Microsoft YaHei UI" if self.lang == "zh" else "Segoe UI"
        return "TkDefaultFont"

    def _configure_styles(self) -> None:
        """Configure DPI-scaled fonts and native ``ttk`` widget styling."""
        fam = self._ui_font_family()
        self.font_title = (fam, 14, "bold")
        self.font_section = (fam, 10, "bold")
        self.font_body = (fam, 9)
        self.font_body_bold = (fam, 9, "bold")
        self.font_small = (fam, 8)
        self.font_mono = ("Consolas" if sys.platform == "win32" else "TkFixedFont", 9)

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(".", font=self.font_body)
        style.configure("TLabelframe.Label", font=self.font_section)
        style.configure("Header.TLabel", font=self.font_title)
        style.configure("Sub.TLabel", font=self.font_small, foreground="#555e6b")
        style.configure("StatusBold.TLabel", font=self.font_body_bold)
        style.configure("Accent.TButton", font=self.font_body_bold, padding=(self._px(12), self._px(5)))
        style.configure("TButton", padding=(self._px(10), self._px(4)))
        style.configure("TRadiobutton", font=self.font_body)

    def _init_variables(self) -> None:
        """Create Tk control variables for paths, mode selection, and display text."""
        self.var_sg_dir = tk.StringVar()
        self.var_dcs_dir = tk.StringVar()
        self.var_module = tk.StringVar(value=SUPPORTED_MODULES[self._selected_module_id].display_name)
        self.var_selected_mode = tk.StringVar(value="none")
        self.var_lan_url = tk.StringVar(value=self._primary_lan_url())

    def _primary_lan_url(self) -> str:
        """Return the best URL for connecting a browser or tablet on the same LAN."""
        host = self.settings.http_host
        if host in ("0.0.0.0", "::", ""):
            ips = _detect_lan_ips()
            if ips:
                return f"http://{ips[0]}:{self.settings.http_port}"
            return f"http://127.0.0.1:{self.settings.http_port}"
        return f"http://{host}:{self.settings.http_port}"

    def _build_ui(self) -> None:
        """Construct the responsive, DPI-scaled launcher window layout."""
        pad = self._px(10)
        gap = self._px(6)

        self.root.minsize(self._px(650), self._px(545))
        self.root.geometry(f"{self._px(650)}x{self._px(555)}")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        main = ttk.Frame(self.root, padding=pad)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)

        # --- Header ---
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, gap))
        header.columnconfigure(0, weight=1)

        title_box = ttk.Frame(header)
        title_box.grid(row=0, column=0, sticky="w")
        self.lbl_title = ttk.Label(title_box, style="Header.TLabel")
        self.lbl_title.grid(row=0, column=0, sticky="w")
        cfg_name = self.settings.config_path.name if self.settings.config_path else ""
        self._cfg_label_name = cfg_name
        self.lbl_subtitle = ttk.Label(title_box, style="Sub.TLabel")
        self.lbl_subtitle.grid(row=1, column=0, sticky="w")

        self.btn_lang = ttk.Button(header, width=6, command=self._toggle_language)
        self.btn_lang.grid(row=0, column=1, sticky="e", padx=(gap, 0))

        # --- Section 1: Server & iPad Connection ---
        self.frm_server = ttk.LabelFrame(main, padding=gap)
        self.frm_server.grid(row=1, column=0, sticky="ew", pady=(0, gap))
        self.frm_server.columnconfigure(1, weight=1)

        status_row = ttk.Frame(self.frm_server)
        status_row.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, self._px(6)))
        status_row.columnconfigure(1, weight=1)

        self.dot_server = tk.Canvas(
            status_row,
            width=self._px(12),
            height=self._px(12),
            highlightthickness=0,
            bd=0,
        )
        self.dot_server.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)))
        self._dot_id = self.dot_server.create_oval(1, 1, self._px(11), self._px(11), fill="#888888", outline="")

        self.lbl_server_status = ttk.Label(status_row, style="StatusBold.TLabel")
        self.lbl_server_status.grid(row=0, column=1, sticky="w")

        self.btn_toggle_server = ttk.Button(status_row, command=self._on_toggle_server)
        self.btn_toggle_server.grid(row=0, column=2, sticky="e")

        self.lbl_url = ttk.Label(self.frm_server)
        self.lbl_url.grid(row=1, column=0, sticky="w", padx=(0, self._px(6)))

        self.ent_url = ttk.Entry(self.frm_server, textvariable=self.var_lan_url, state="readonly", font=self.font_mono)
        self.ent_url.grid(row=1, column=1, sticky="ew", padx=(0, self._px(6)))

        self.btn_copy_url = ttk.Button(self.frm_server, command=self._on_copy_url)
        self.btn_copy_url.grid(row=1, column=2, sticky="e", padx=(0, self._px(4)))

        self.btn_open_url = ttk.Button(self.frm_server, command=self._on_open_url)
        self.btn_open_url.grid(row=1, column=3, sticky="e")

        self.lbl_dcs_link = ttk.Label(self.frm_server, style="Sub.TLabel")
        self.lbl_dcs_link.grid(row=2, column=0, columnspan=4, sticky="w", pady=(self._px(6), 0))

        # --- Section 2: DCS Setup & Module ---
        self.frm_setup = ttk.LabelFrame(main, padding=gap)
        self.frm_setup.grid(row=2, column=0, sticky="ew")
        self.frm_setup.columnconfigure(1, weight=1)

        self.lbl_sg = ttk.Label(self.frm_setup)
        self.lbl_sg.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(5)))
        self.cmb_sg = ttk.Combobox(self.frm_setup, textvariable=self.var_sg_dir)
        self.cmb_sg.grid(row=0, column=1, sticky="ew", padx=(0, self._px(6)), pady=(0, self._px(5)))
        self.cmb_sg.bind("<<ComboboxSelected>>", lambda _e: self._on_path_changed())
        self.cmb_sg.bind("<FocusOut>", lambda _e: self._on_path_changed())
        self.btn_browse_sg = ttk.Button(self.frm_setup, command=self._on_browse_sg)
        self.btn_browse_sg.grid(row=0, column=2, sticky="e", pady=(0, self._px(5)))

        self.lbl_dcs = ttk.Label(self.frm_setup)
        self.lbl_dcs.grid(row=1, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_dcs = ttk.Combobox(self.frm_setup, textvariable=self.var_dcs_dir)
        self.cmb_dcs.grid(row=1, column=1, sticky="ew", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_dcs.bind("<<ComboboxSelected>>", lambda _e: self._on_path_changed())
        self.cmb_dcs.bind("<FocusOut>", lambda _e: self._on_path_changed())
        self.btn_browse_dcs = ttk.Button(self.frm_setup, command=self._on_browse_dcs)
        self.btn_browse_dcs.grid(row=1, column=2, sticky="e", pady=(0, self._px(6)))

        ttk.Separator(self.frm_setup, orient="horizontal").grid(
            row=2, column=0, columnspan=3, sticky="ew", pady=(0, self._px(6))
        )

        self.lbl_module = ttk.Label(self.frm_setup)
        self.lbl_module.grid(row=3, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.cmb_module = ttk.Combobox(
            self.frm_setup,
            textvariable=self.var_module,
            values=[m.display_name for m in SUPPORTED_MODULES.values()],
            state="readonly",
        )
        self.cmb_module.grid(row=3, column=1, columnspan=2, sticky="ew", pady=(0, self._px(6)))
        self.cmb_module.bind("<<ComboboxSelected>>", lambda _e: self._on_module_changed())

        self.lbl_detected_title = ttk.Label(self.frm_setup)
        self.lbl_detected_title.grid(row=4, column=0, sticky="w", padx=(0, self._px(6)), pady=(0, self._px(6)))
        self.lbl_detected_val = ttk.Label(self.frm_setup, style="StatusBold.TLabel")
        self.lbl_detected_val.grid(row=4, column=1, columnspan=2, sticky="w", pady=(0, self._px(6)))

        self.lbl_choose_mode = ttk.Label(self.frm_setup, style="StatusBold.TLabel")
        self.lbl_choose_mode.grid(row=5, column=0, columnspan=3, sticky="w", pady=(0, self._px(4)))

        radio_row = ttk.Frame(self.frm_setup)
        radio_row.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(0, self._px(6)))
        self.rb_none = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="none", command=self._update_mode_info
        )
        self.rb_none.grid(row=0, column=0, sticky="w", padx=(0, self._px(14)))
        self.rb_display = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="display_export", command=self._update_mode_info
        )
        self.rb_display.grid(row=0, column=1, sticky="w", padx=(0, self._px(14)))
        self.rb_patch = ttk.Radiobutton(
            radio_row, variable=self.var_selected_mode, value="game_patch", command=self._update_mode_info
        )
        self.rb_patch.grid(row=0, column=2, sticky="w")

        # Details / implications box (switches to amber highlight for "None" mode).
        self.info_frame = tk.Frame(
            self.frm_setup,
            bd=1,
            relief="solid",
            highlightthickness=0,
            padx=self._px(10),
            pady=self._px(8),
        )
        self.info_frame.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(0, self._px(8)))
        self.info_frame.columnconfigure(0, weight=1)

        self.lbl_mode_info = tk.Label(
            self.info_frame,
            anchor="w",
            justify="left",
            font=self.font_body,
            wraplength=self._px(600),
        )
        self.lbl_mode_info.grid(row=0, column=0, sticky="ew")
        self._wrap_labels.append(self.lbl_mode_info)
        self.info_frame.bind("<Configure>", self._on_info_resize)

        btn_row = ttk.Frame(self.frm_setup)
        btn_row.grid(row=8, column=0, columnspan=3, sticky="ew")
        btn_row.columnconfigure(2, weight=1)

        self.btn_apply = ttk.Button(btn_row, style="Accent.TButton", command=self._on_apply_mode)
        self.btn_apply.grid(row=0, column=0, sticky="w", padx=(0, self._px(6)))

        self.btn_refresh = ttk.Button(btn_row, command=lambda: self.refresh_status(sync_radio=False))
        self.btn_refresh.grid(row=0, column=1, sticky="w")

        self.btn_uninstall = ttk.Button(btn_row, command=self._on_uninstall_all)
        self.btn_uninstall.grid(row=0, column=3, sticky="e")

    def _on_info_resize(self, event: tk.Event) -> None:
        """Keep wrapped text flush with the details box across window resizes and DPI scales."""
        wrap = max(self._px(200), event.width - self._px(24))
        for lbl in self._wrap_labels:
            lbl.configure(wraplength=wrap)

    def _discover_paths(self) -> None:
        """Populate Saved Games and DCS World dropdowns using saved prefs + auto-detection."""
        self._sg_candidates = detect_saved_games_dirs()
        self._dcs_candidates = detect_dcs_install_dirs()

        sg_values = [str(p) for p in self._sg_candidates]
        dcs_values = [str(p) for p in self._dcs_candidates]
        self.cmb_sg.configure(values=sg_values)
        self.cmb_dcs.configure(values=dcs_values)

        if self.prefs.dcs_saved_games_dir and Path(self.prefs.dcs_saved_games_dir).is_dir():
            self.var_sg_dir.set(self.prefs.dcs_saved_games_dir)
        elif sg_values:
            self.var_sg_dir.set(sg_values[0])

        if self.prefs.dcs_install_dir and Path(self.prefs.dcs_install_dir).is_dir():
            self.var_dcs_dir.set(self.prefs.dcs_install_dir)
        elif dcs_values:
            self.var_dcs_dir.set(dcs_values[0])

    def _persist_prefs(self) -> None:
        """Save current language, selected module, and directories into ``config.ini``."""
        self.prefs = UiPreferences(
            language=self.lang,
            dcs_install_dir=self.var_dcs_dir.get().strip(),
            dcs_saved_games_dir=self.var_sg_dir.get().strip(),
            selected_module=self._selected_module_id,
        )
        try:
            save_ui_preferences(self.prefs, self.config_path)
        except OSError as exc:
            logger.warning("Could not save preferences: %s", exc)

    def _toggle_language(self) -> None:
        """Switch UI text live between English and Simplified Chinese."""
        self.lang = "zh" if self.lang == "en" else "en"
        self._configure_styles()
        self._apply_font_updates()
        self._apply_language()
        self._persist_prefs()

    def _apply_font_updates(self) -> None:
        """Refresh fonts on classic ``tk`` widgets after switching language."""
        self.lbl_mode_info.configure(font=self.font_body)
        self.ent_url.configure(font=self.font_mono)

    def _apply_language(self) -> None:
        """Push localized labels to every widget in the window."""
        self.root.title(self._t("app_title"))
        self.lbl_title.configure(text=self._t("app_title"))
        cfg_label = self._cfg_label_name or self._t("config_builtin")
        self.lbl_subtitle.configure(text=self._t("port_note", port=self.settings.http_port, config=cfg_label))
        self.btn_lang.configure(text=self._t("lang_btn"))

        self.frm_server.configure(text=self._t("sec_server"))
        self.lbl_url.configure(text=self._t("lbl_url"))
        self.btn_copy_url.configure(text=self._t("btn_copy"))
        self.btn_open_url.configure(text=self._t("btn_open"))

        self.frm_setup.configure(text=self._t("sec_setup"))
        self.lbl_sg.configure(text=self._t("lbl_saved_games"))
        self.lbl_dcs.configure(text=self._t("lbl_dcs_dir"))
        self.lbl_module.configure(text=self._t("lbl_module"))
        self.btn_browse_sg.configure(text=self._t("btn_browse"))
        self.btn_browse_dcs.configure(text=self._t("btn_browse"))
        self.lbl_detected_title.configure(text=self._t("lbl_detected"))
        self.lbl_choose_mode.configure(text=self._t("lbl_choose_mode"))
        self.rb_none.configure(text=self._t("opt_none"))
        self.rb_display.configure(text=self._t("opt_display"))
        self.rb_patch.configure(text=self._t("opt_patch"))
        self.btn_apply.configure(text=self._t("btn_apply"))
        self.btn_refresh.configure(text=self._t("btn_refresh"))
        self.btn_uninstall.configure(text=self._t("btn_uninstall"))

        self._update_detected_label()
        self._update_mode_info()
        self._update_server_widgets()

    def _update_mode_info(self) -> None:
        """Update the mode description and tint for the selected radio button."""
        mode = self.var_selected_mode.get()
        if mode == "none":
            bg, fg = "#fff7e0", "#4a3800"
            self.info_frame.configure(bg=bg, highlightbackground="#e6c365")
            self.lbl_mode_info.configure(text=self._t("info_none"), bg=bg, fg=fg)
        elif mode == "display_export":
            bg, fg = "#eef5fc", "#1c3654"
            self.info_frame.configure(bg=bg)
            self.lbl_mode_info.configure(text=self._t("info_display"), bg=bg, fg=fg)
        else:
            bg, fg = "#eef8f1", "#1d442a"
            self.info_frame.configure(bg=bg)
            self.lbl_mode_info.configure(text=self._t("info_patch"), bg=bg, fg=fg)

    def _update_detected_label(self) -> None:
        """Render the color-coded detected mode badge based on ``self._current_status``."""
        if self._current_status is None:
            self.lbl_detected_val.configure(text="—", foreground="#555e6b")
            return
        mode = self._current_status.active_mode
        color_map = {
            "not_installed": "#6b7280",
            "none": "#9a6700",
            "display_export": "#0969da",
            "game_patch": "#1a7f37",
            "mixed": "#cf222e",
        }
        self.lbl_detected_val.configure(
            text=self._t(f"state_{mode}"),
            foreground=color_map.get(mode, "#1f2933"),
        )

    def refresh_status(self, *, sync_radio: bool = False) -> DcsInstallStatus:
        """Inspect selected DCS directories and update the detected-mode badge.

        Args:
            sync_radio: When True, pre-selects the radio button matching the
                detected active mode.

        Returns:
            Latest ``DcsInstallStatus`` snapshot.
        """
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None

        status = inspect_dcs_status(sg_path, dcs_path, module_id=self._selected_module_id)

        self._current_status = status
        self._update_detected_label()

        if sync_radio:
            if status.active_mode in ("none", "display_export", "game_patch"):
                self.var_selected_mode.set(status.active_mode)
            else:
                self.var_selected_mode.set("none")
            self._update_mode_info()
        return status

    def _on_module_changed(self) -> None:
        """Update the backend's active module, save prefs, and refresh mode status."""
        chosen_name = self.var_module.get()
        matched_id = next(
            (m.module_id for m in SUPPORTED_MODULES.values() if m.display_name == chosen_name),
            DEFAULT_MODULE_ID,
        )
        self._selected_module_id = matched_id
        self.server.set_active_module(matched_id)
        self._persist_prefs()
        self.refresh_status(sync_radio=True)

    def _on_path_changed(self) -> None:
        """Refresh detected mode and persist prefs whenever a directory changes."""
        self._persist_prefs()
        self.refresh_status(sync_radio=False)
        sg_raw = self.var_sg_dir.get().strip()
        if self.server.bridge is not None and sg_raw:
            self.server.bridge.refresh_display_probe(Path(sg_raw))

    def _on_browse_sg(self) -> None:
        """Open a folder picker for the DCS Saved Games directory."""
        chosen = filedialog.askdirectory(
            title=self._t("browse_sg"),
            initialdir=self.var_sg_dir.get() or str(Path.home() / "Saved Games"),
        )
        if chosen:
            self.var_sg_dir.set(chosen)
            self._on_path_changed()

    def _on_browse_dcs(self) -> None:
        """Open a folder picker for the DCS World installation directory."""
        chosen = filedialog.askdirectory(
            title=self._t("browse_dcs"),
            initialdir=self.var_dcs_dir.get() or "C:\\",
        )
        if chosen:
            self.var_dcs_dir.set(chosen)
            self._on_path_changed()

    def _set_busy(self, busy: bool) -> None:
        """Enable or disable setup action buttons while a file operation runs."""
        self._busy = busy
        state = "disabled" if busy else "normal"
        for btn in (self.btn_apply, self.btn_refresh, self.btn_uninstall, self.btn_browse_sg, self.btn_browse_dcs):
            btn.configure(state=state)

    def _run_background_action(self, work_fn, on_done_msg: str) -> None:
        """Execute a filesystem/UAC action off the UI thread so the window stays responsive."""
        self._set_busy(True)

        def _worker() -> None:
            try:
                lines = work_fn()
                self.root.after(0, lambda: self._finish_background_action(lines, on_done_msg, None))
            except Exception as exc:
                self.root.after(0, lambda: self._finish_background_action([], "", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_background_action(self, lines: list[str], done_msg: str, error: str | None) -> None:
        """Update UI state and logs after a background mode/uninstall action completes."""
        if self._closed:
            return
        self._set_busy(False)
        for ln in lines:
            logger.info("%s", ln)
        self.refresh_status(sync_radio=False)
        sg_raw = self.var_sg_dir.get().strip()
        if self.server.bridge is not None and sg_raw:
            self.server.bridge.refresh_display_probe(Path(sg_raw))
        if error:
            logger.error("%s", error)
            messagebox.showerror(self._t("dlg_err_title"), error, parent=self.root)
        elif done_msg:
            logger.info("%s", done_msg)
            messagebox.showinfo(self._t("dlg_ok_title"), done_msg, parent=self.root)

    def _on_apply_mode(self) -> None:
        """Validate paths and apply the selected export/highlight mode."""
        if self._busy:
            return
        mode = self.var_selected_mode.get()
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None

        if sg_path is None or not sg_path.is_dir():
            messagebox.showerror(self._t("dlg_err_title"), self._t("err_no_sg"), parent=self.root)
            return
        if mode == "game_patch":
            status = inspect_dcs_status(sg_path, dcs_path, module_id=self._selected_module_id)
            if not status.dcs_install_valid:
                messagebox.showerror(self._t("dlg_err_title"), self._t("err_no_dcs"), parent=self.root)
                return

        self._persist_prefs()
        done_msg = self._t("msg_applied", mode=self._t(f"state_{mode}"))
        self._run_background_action(
            lambda: apply_export_mode(
                mode, sg_path, dcs_path, self.settings, module_id=self._selected_module_id
            ),
            done_msg,
        )

    def _on_uninstall_all(self) -> None:
        """Confirm and cleanly remove all installed components without touching other hooks."""
        if self._busy:
            return
        if not messagebox.askyesno(self._t("dlg_ok_title"), self._t("confirm_uninstall"), parent=self.root):
            return
        sg_raw = self.var_sg_dir.get().strip()
        dcs_raw = self.var_dcs_dir.get().strip()
        sg_path = Path(sg_raw) if sg_raw else None
        dcs_path = Path(dcs_raw) if dcs_raw else None
        self._run_background_action(
            lambda: uninstall_all(sg_path, dcs_path),
            self._t("msg_uninstalled"),
        )

    def start_server(self) -> None:
        """Start the background FastAPI/Uvicorn server and refresh header widgets."""
        self.server.start()
        logger.info("Starting server on %s ...", self.var_lan_url.get())
        self._update_server_widgets()

    def stop_server(self) -> None:
        """Stop the background FastAPI/Uvicorn server and refresh header widgets."""
        self.server.stop()
        logger.info("Server stopped.")
        self._update_server_widgets()

    def _on_toggle_server(self) -> None:
        """Toggle server running state from the Start/Stop button."""
        if self.server.is_running:
            self.stop_server()
        else:
            self.start_server()

    def _on_copy_url(self) -> None:
        """Copy the browser LAN URL to the Windows clipboard with brief button feedback."""
        self.root.clipboard_clear()
        self.root.clipboard_append(self.var_lan_url.get())
        self.btn_copy_url.configure(text=self._t("btn_copied"))
        if self._copied_after_id is not None:
            self.root.after_cancel(self._copied_after_id)
        self._copied_after_id = self.root.after(
            1400, lambda: self.btn_copy_url.configure(text=self._t("btn_copy"))
        )

    def _on_open_url(self) -> None:
        """Open the local DCS GlassPad page in the default browser."""
        webbrowser.open(f"http://127.0.0.1:{self.settings.http_port}")

    def _update_server_widgets(self) -> None:
        """Refresh server status dot, button caption, and live DCS link summary."""
        running = self.server.is_running
        color = "#1a7f37" if running else "#8c959f"
        self.dot_server.itemconfigure(self._dot_id, fill=color)
        self.lbl_server_status.configure(
            text=self._t("status_running") if running else self._t("status_stopped")
        )
        self.btn_toggle_server.configure(
            text=self._t("btn_stop") if running else self._t("btn_start")
        )

        bridge = self.server.bridge if running else None
        if bridge is not None and bridge.connected:
            if bridge.export_mode == "patched":
                mode_tag = self._t("mode_tag_patched")
            elif bridge.export_mode == "display_export":
                mode_tag = self._t("mode_tag_display_export")
            else:
                mode_tag = self._t("mode_tag_vanilla")
            ac = bridge.aircraft or "C-130J"
            self.lbl_dcs_link.configure(
                text=self._t("dcs_connected", aircraft=ac, mode=mode_tag),
                foreground="#1a7f37",
            )
        else:
            self.lbl_dcs_link.configure(text=self._t("dcs_waiting"), foreground="#555e6b")

    def _poll_server_status(self) -> None:
        """Refresh running server and live DCS link indicators periodically."""
        if self._closed:
            return
        self._update_server_widgets()
        self.root.after(500, self._poll_server_status)

    def _on_close(self) -> None:
        """Stop the server cleanly and close the window."""
        self._closed = True
        self.server.stop(timeout=3.0)
        self.root.destroy()


def launch_gui(config_path: Path | None = None, *, auto_start: bool = True) -> None:
    """Enable high-DPI mode, create the Tk window, and run the launcher main loop.

    Args:
        config_path: Optional explicit ``config.ini`` path.
        auto_start: When True, automatically starts the FastAPI server on open.
    """
    enable_high_dpi()
    root = tk.Tk()
    GlassPadLauncherApp(root, config_path=config_path, auto_start=auto_start)
    root.mainloop()
