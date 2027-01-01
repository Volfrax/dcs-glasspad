"""English and Simplified Chinese UI string table for the DCS GlassPad launcher.

Contains only aircraft-agnostic copy. Individual aircraft modules can supply
overrides via ``AircraftMetadata.mode_info``.
"""

from __future__ import annotations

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
        "lbl_url": "LAN URL:",
        "usb_help": "USB setup",
        "usb_stats": "USB stats",
        "usb_idle": "USB · Stopped",
        "usb_device": "USB · Connect one unlocked iPad",
        "usb_script": "USB · Run gp.py in a-Shell mini",
        "usb_apple": "USB · Open Apple Devices",
        "usb_retry": "USB · Reconnecting…",
        "usb_panel": "USB · Panel connected",
        "usb_ready": "USB · Receiver connected",
        "btn_copy": "Copy URL",
        "btn_copied": "Copied!",
        "btn_open": "Open",
        "dcs_waiting": "DCS: Waiting for mission...",
        "dcs_connected": "DCS: Connected ({aircraft} · {mode})",
        "mode_tag_patched": "Patched",
        "mode_tag_display_export": "Display Export",
        "mode_tag_vanilla": "Vanilla",
        "sec_setup": "DCS Setup & Aircraft",
        "lbl_saved_games": "Saved Games:",
        "lbl_dcs_dir": "DCS Install:",
        "lbl_module": "Aircraft:",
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
            "Some display states may require manual adjustment in your browser."
        ),
        "info_display": (
            "Reads display states from small viewport exports added to your MonitorSetup file (Integrity Check safe).\n"
            "A small display strip will appear in the lower-right corner unless using Virtual Display."
        ),
        "info_patch": (
            "Applies a reversible patch to one aircraft cockpit file for exact output without adding anything to your screen.\n"
            "DCS updates will reset the patch (click Apply again). May not pass Integrity Check in multiplayer."
        ),
        "btn_apply": "Apply Mode",
        "btn_refresh": "Refresh Status",
        "btn_uninstall": "Uninstall All",
        "dlg_err_title": "Error",
        "dlg_ok_title": "Done",
        "err_no_sg": "Please select a valid DCS Saved Games folder first (e.g. Saved Games\\DCS).",
        "err_no_dcs": (
            "Please select a valid DCS World installation folder containing the selected aircraft module."
        ),
        "confirm_uninstall": (
            "Remove all DCS GlassPad scripts, display outputs, and game patches (if applied)?\n\n"
            "Your other DCS plugins (SRS, Tacview, etc.) will not be touched."
        ),
        "msg_applied": "Applied mode: {mode}. Restart your DCS mission for changes to take effect.",
        "msg_uninstalled": "Uninstall complete.",
        "browse_sg": "Select DCS Saved Games folder",
        "browse_dcs": "Select DCS World installation folder",
        "port_note": "Port {port} · {config}",
        "config_builtin": "built-in defaults",
        "chk_use_vdd": "Use Virtual Display",
        "chk_vdd_auto_off": "Auto turn off Virtual Display on exit",
        "chk_live_feed": "Stream live viewport feed",
        "vdd_status_missing": "Virtual Display: Not installed (Apply installs it once via UAC)",
        "vdd_status_off": "Virtual Display: OFF",
        "vdd_status_on": "Virtual Display: Active ({w}×{h} at {x},{y})",
        "btn_vdd_on": "Turn ON",
        "btn_vdd_off": "Turn OFF",
        "btn_vdd_remove": "Remove Driver",
        "msg_vdd_on": "Virtual Display enabled. Restart DCS if it was already running.",
        "msg_vdd_off": "Virtual Display disabled and DCS options.lua restored.",
        "msg_vdd_removed": "Virtual Display Driver removed and DCS options.lua restored.",
        "confirm_vdd_remove_btn": (
            "Remove all Virtual Display Driver monitors added by DCS GlassPad and restore DCS options.lua?\n\n"
            "Your GlassPad DCS export scripts will stay installed."
        ),
        "confirm_remove_vdd": "Also uninstall the Virtual Display Driver (C:\\VirtualDisplayDriver)?",
        "warn_dcs_running_vdd": (
            "DCS World is currently running.\n\n"
            "Please close DCS first before turning off or removing the Virtual Display."
        ),
        "credit_line": (
            "Made by[omltcat](https://github.com/omltcat/)under AGPLv3 license. "
            "[GitHub Repo](https://github.com/omltcat/dcs-glasspad/)for updates and issues, and stars!"
        ),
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
        "lbl_url": "局域网地址：",
        "usb_help": "USB 设置",
        "usb_stats": "USB 监测",
        "usb_idle": "USB · 服务已停止",
        "usb_device": "USB · 请连接一台已解锁的 iPad",
        "usb_script": "USB · 请在 a-Shell mini 启动 gp.py",
        "usb_apple": "USB · 请打开 Apple 设备",
        "usb_retry": "USB · 正在重连",
        "usb_panel": "USB · 面板已连接",
        "usb_ready": "USB · 接收端已连接",
        "btn_copy": "复制地址",
        "btn_copied": "已复制！",
        "btn_open": "打开",
        "dcs_waiting": "DCS：等待任务数据...",
        "dcs_connected": "DCS：已连接（{aircraft} · {mode}）",
        "mode_tag_patched": "补丁模式",
        "mode_tag_display_export": "显示器导出",
        "mode_tag_vanilla": "原版模式",
        "sec_setup": "DCS 配置与机型",
        "lbl_saved_games": "存档目录：",
        "lbl_dcs_dir": "游戏目录：",
        "lbl_module": "机型：",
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
            "部分显示状态可能需要在浏览器中手动校正。"
        ),
        "info_display": (
            "通过添加到 MonitorSetup 的小窗口读取显示状态，保持绿盾。\n"
            "若不使用虚拟显示器，主屏幕右下角会出现一小块导出画面。"
        ),
        "info_patch": (
            "对当前机型的一个座舱文件应用可还原补丁，无需在屏幕上显示小窗口即可精确同步状态。\n"
            "游戏更新或修复后会失效（重新点击应用即可），且严格联机服务器可能触发红盾。"
        ),
        "btn_apply": "应用模式",
        "btn_refresh": "刷新状态",
        "btn_uninstall": "全部卸载",
        "dlg_err_title": "错误",
        "dlg_ok_title": "完成",
        "err_no_sg": "请先选择有效的 DCS 存档目录（例如 Saved Games\\DCS）。",
        "err_no_dcs": (
            "请选择已安装所选机型的有效 DCS World 游戏目录。"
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
        "chk_use_vdd": "使用虚拟显示器",
        "chk_vdd_auto_off": "退出时自动关闭虚拟显示器",
        "chk_live_feed": "推送实时导出画面",
        "vdd_status_missing": "虚拟显示器：未安装（点击“应用模式”时会通过 UAC 自动安装一次）",
        "vdd_status_off": "虚拟显示器：已关闭",
        "vdd_status_on": "虚拟显示器：已开启（{w}×{h}，位置 {x},{y}）",
        "btn_vdd_on": "开启",
        "btn_vdd_off": "关闭",
        "btn_vdd_remove": "卸载虚拟屏",
        "msg_vdd_on": "虚拟显示器已开启。如 DCS 已在运行请重启游戏。",
        "msg_vdd_off": "虚拟显示器已关闭，已恢复 DCS options.lua 分辨率。",
        "msg_vdd_removed": "已彻底移除虚拟显示器驱动，并恢复 DCS options.lua 分辨率。",
        "confirm_vdd_remove_btn": (
            "确定要彻底移除由 DCS GlassPad 添加的所有虚拟显示器并恢复 DCS options.lua 吗？\n\n"
            "基础导出脚本会保持安装。"
        ),
        "confirm_remove_vdd": "是否同时卸载虚拟显示器驱动（C:\\VirtualDisplayDriver）？",
        "warn_dcs_running_vdd": (
            "检测到 DCS World 正在运行。\n\n"
            "请先退出 DCS，再关闭或卸载虚拟显示器。"
        ),
        "credit_line": (
            "[小猫蛋卷](https://space.bilibili.com/257463461)制作，AGPLv3开源协议。"
            "更新、反馈和 Star，请见[GitHub仓库](https://github.com/omltcat/dcs-glasspad/)。"
        ),
    },
}
