"""F-16C Block 50 – Volfrax, single seat with three synchronized instruments."""
import asyncio
import json
import logging
import time
from pathlib import Path

from fastapi import WebSocketDisconnect
from backend.aircraft_base import AircraftBackend, AircraftMetadata, AircraftModule, DisplayExportSpec, ViewportDef
from backend.config import get_aircraft_dir, resolve_aircraft_data_file
from backend import dcs_manager
from . import commands, display
from .display import InstrumentFeed
from .ded import position_fields

ROOT = get_aircraft_dir("f16c")
EDGE_SUPPORT = hasattr(dcs_manager, "configure_edge")
LOG = logging.getLogger(__name__)


class NativeStrip(DisplayExportSpec):
    """Optional native window capture extension. No VDD or cockpit patch."""
    edge_plan = staticmethod(display.plan)
    edge_script = staticmethod(display.monitor_script)
    describe = staticmethod(display.describe)
    legacy_script = staticmethod(display.legacy_script)


class Viper(AircraftModule):
    metadata = AircraftMetadata(
        aircraft_id="f16c", display_name="F-16C Block 50 - Volfrax",
        channels=("pilot",), default_channel="pilot",
        supported_modes=("none", "display_export") if EDGE_SUPPORT else ("none",),
        frontend_dir=ROOT/"frontend", data_dir=ROOT/"data", lua_dir=ROOT/"lua",
        dcs_install_marker=Path("Mods/aircraft/F-16C/Cockpit/Scripts/clickabledata.lua"),
        display_export=NativeStrip(viewports=(
            ViewportDef("LEFT_MFCD", "left"), ViewportDef("RIGHT_MFCD", "right"),
            ViewportDef("EHSI", "ehsi"),
        )) if EDGE_SUPPORT else None,
        mode_info={
            "zh": {"app_title": "DCS GlassPad - Volfrax", "check_displays": "检查显示器",
                   "info_display": "导出双 MFD 和 EHSI，优先使用主屏下方的虚拟屏。请在 DCS 关闭时应用。"},
            "en": {"app_title": "DCS GlassPad - Volfrax", "check_displays": "Check displays",
                   "info_display": "Window capture for both MFDs and EHSI. Close DCS before applying."},
        },
    )

    @staticmethod
    def matches_dcs_aircraft(aircraft_name):
        return aircraft_name in ("F-16C_50", "F-16C")

    def create_backend(self, settings, send_cmd):
        return Panel(settings, send_cmd)


class Panel(AircraftBackend):
    require_match = True

    def __init__(self, settings, send_cmd):
        self.send = send_cmd
        self.fps = settings.display_export_live_feed_fps
        self._config = getattr(settings, "config_path", None)
        self._config_time = None
        self.folder = Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        self.pages = json.loads(resolve_aircraft_data_file("f16c", "ded.json").read_text(encoding="utf8"))
        self.callbacks = set()
        self.payload = {}
        self.held = {}
        self.task = None
        self.selected = False
        self.last_packet = 0.0
        self.timeout = settings.dcs_timeout_sec

    def set_selected(self, selected):
        """Only maintain the window for the active launcher selection."""
        self.selected = selected

    def start(self):
        if EDGE_SUPPORT:
            self.task = asyncio.create_task(self.watch())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def watch(self):
        """Align only a matching dedicated window, including before telemetry starts."""
        while True:
            if self.selected and self.folder:
                try:
                    await asyncio.to_thread(self._refresh_rate)
                    await asyncio.to_thread(self.check, self.folder)
                except (OSError, ValueError, KeyError):
                    LOG.debug("Display check failed", exc_info=True)
            await asyncio.sleep(1)

    def _refresh_rate(self):
        """Adopt a validated frame limit between requests without restarting DCS."""
        if not self._config:
            return
        import configparser
        from backend.config import load_runtime_settings
        try:
            updated = self._config.stat().st_mtime_ns
            if self._config_time != updated and self._config.stat().st_size:
                self.fps = load_runtime_settings(self._config).display_export_live_feed_fps
                self._config_time = updated
        except (OSError, ValueError, configparser.Error):
            LOG.debug("Keeping current instrument rate while config is being edited")

    @staticmethod
    def check(folder):
        if not display.layout(folder):
            return
        display.adapt_display(folder)
        InstrumentFeed(folder).check_window(align=True)

    def refresh_saved_games(self, saved_games_dir):
        self.folder = saved_games_dir

    def subscribe(self, callback):
        self.callbacks.add(callback)

    def unsubscribe(self, callback):
        self.callbacks.discard(callback)

    @property
    def export_mode(self):
        if self.folder and EDGE_SUPPORT and dcs_manager.is_display_export_installed(self.folder, "f16c"):
            return "display_export"
        return "none"

    def get_health_info(self):
        return {"export_mode": self.export_mode, "instrument_fps_target": self.fps,
                "ded_pages": len(self.pages), "window_capture_supported": EDGE_SUPPORT}

    def handle_dcs_packet(self, payload, *, connected, dcs_aircraft):
        if not Viper.matches_dcs_aircraft(dcs_aircraft):
            return
        self.last_packet = time.monotonic()
        self.payload = dict(payload)
        entries = payload.get("ded")
        if isinstance(entries, list):
            self.payload["grid"] = position_fields(entries, self.pages)
        state = self.get_channel_state("pilot", connected=connected, dcs_aircraft=dcs_aircraft)
        for callback in tuple(self.callbacks):
            callback("pilot", state)

    def get_channel_state(self, channel, *, connected, dcs_aircraft):
        current = connected and Viper.matches_dcs_aircraft(dcs_aircraft)
        return {**(self.payload if current else {}), "type": "f16c", "connected": current,
                "module": "f16c", "channel": "pilot", "native_strip": EDGE_SUPPORT}

    async def handle_ws_message(self, channel, msg):
        """Route pilot input while the last telemetry sample is fresh.

        Args:
            channel: Current seat, always pilot for this module.
            msg: Decoded control or seat selection from the shared socket.

        Returns:
            Current channel and optional state reply. Each connection tracks
            its own held keys so one tablet cannot release another tablet's keys.
        """
        if msg.get("type") == "select_channel" and msg.get("channel") == "pilot":
            return channel, self.get_channel_state(channel, connected=time.monotonic()-self.last_packet < self.timeout,
                                                   dcs_aircraft=self.payload.get("aircraft"))
        if self.last_packet and time.monotonic() - self.last_packet < self.timeout:
            task = asyncio.current_task()
            if task not in self.held:
                self.held[task] = set()
                task.add_done_callback(lambda t: self.held.pop(t, None))
            commands.dispatch(msg, self.send, self.held[task])
        return channel, None

    def release_client(self, connected):
        """Clear the departing client's outstanding presses.

        Args:
            connected: Whether the bridge can still deliver releases to DCS.
        """
        held = self.held.pop(asyncio.current_task(), ())
        if connected:
            for key in held:
                self.send(*commands.MOMENTARY[key][:2], 0)

    async def stream_window(self, ws, connected):
        """Keep one strip in flight, even if the iPad cannot keep up."""

        feed = InstrumentFeed(self.folder or Path(), self.fps)
        deadline = 0.0
        last_insets = None
        pending = None
        usb = hasattr(ws, "changed_tiles")
        sent_at = None
        fast_frames = 0
        try:
            while True:
                if pending is None and await asyncio.wait_for(ws.receive_text(), timeout=8) != "next":
                    break
                if feed.fps != self.fps:
                    await asyncio.to_thread(feed.close)
                    feed.fps = self.fps
                    deadline = 0.0
                frame_period = 1 / feed.fps
                # "next" acknowledges browser decode. Use hysteresis to avoid
                # oscillating between full and reduced resolution on weak Wi-Fi.
                if not usb and sent_at is not None:
                    elapsed = time.perf_counter() - sent_at
                    sent_at = None
                    fast_frames = fast_frames + 1 if elapsed < 0.08 else 0
                    if elapsed > 0.30:
                        feed.compact = True
                    elif fast_frames >= 20:
                        feed.compact = False
                await asyncio.sleep(max(0, deadline - time.perf_counter()))
                started = time.perf_counter()
                feed.folder = self.folder
                if not connected() or not self.folder:
                    if feed.session:
                        await asyncio.to_thread(feed.close)
                    frame = "WAITING FOR F-16C"
                else:
                    try:
                        frame = await asyncio.to_thread(feed.frame)
                    except (OSError, ValueError, KeyError):
                        await asyncio.to_thread(feed.close)
                        frame = "CHECK DISPLAY PROFILE"
                # USB can prepare one strip concurrently with the previous
                # decode. Only release it on acknowledgement, never queue video.
                prepared = time.perf_counter()
                if pending is not None:
                    if await pending != "next":
                        break
                    pending = None
                    if time.perf_counter() - prepared > frame_period:
                        # The tablet stalled. Resample against the last delivered
                        # strip so a discarded change cannot disappear.
                        feed.previous = delivered if feed.source == delivered_source else None
                        deadline = 0
                        frame = "unchanged"
                if usb and feed.session:
                    ws.link.source_counts = feed.session.counts
                    direct = isinstance(feed.session, display.VirtualStrip) and not feed.session.fallback
                    ws.link.capture_mode = "strip" if direct else "window"
                if isinstance(frame, bytes):
                    if last_insets != feed.insets:
                        last_insets = feed.insets
                        await ws.send_text("insets:%d,%d" % last_insets)
                    sent_at = time.perf_counter()
                    if usb:
                        ws.link.prepare_ms.append(round(1000*(prepared-started), 2))
                        ws.changed_tiles = feed.changed_tiles
                        delivered, delivered_source = feed.previous, feed.source
                    await ws.send_bytes(frame)
                    if usb:
                        if (frame.startswith(b"\x89PNG") and feed.jpeg_available
                                and feed.last_png_size > 155000 and ws.link.ack_ms
                                and ws.link.ack_ms[-1] > frame_period * 900):
                            feed.jpeg_remaining = 90
                        pending = asyncio.create_task(asyncio.wait_for(ws.receive_text(), timeout=8))
                else:
                    await ws.send_text(frame)
                    if frame != "unchanged":
                        feed.previous = None
                delay = frame_period if isinstance(frame, bytes) or frame == "unchanged" else 0.5
                # Preserve cadence across Windows timer rounding, but never build a backlog.
                if started - deadline >= delay:
                    deadline = started
                deadline += delay
        except WebSocketDisconnect:
            pass
        except asyncio.TimeoutError:
            await ws.close()
        finally:
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await asyncio.to_thread(feed.close)
