"""FastAPI server serving the web CNI-MU UI and bridging WebSockets to DCS."""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.config import (
    DEFAULT_MODULE_ID,
    FRONTEND_DIR,
    SCHEMA_PATH,
    SUPPORTED_MODULES,
    VALID_SEATS,
    ModuleSpec,
    RuntimeSettings,
    load_runtime_settings,
)
from backend.dcs_bridge import DcsUdpBridge
from backend.highlight_tracker import HighlightTracker
from backend.schema import PageSchemaStore
from backend.viewport_stream import ViewportStreamer

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class ClientRegistry:
    """Tracks connected WebSocket clients and the seat each client is viewing."""

    def __init__(self) -> None:
        """Initialize an empty client map."""
        self._clients: dict[WebSocket, str] = {}

    def add(self, ws: WebSocket, seat: str = "pilot") -> None:
        """Register a connected WebSocket client."""
        self._clients[ws] = seat

    def set_seat(self, ws: WebSocket, seat: str) -> None:
        """Switch which seat a connected client is subscribed to."""
        if ws in self._clients and seat in VALID_SEATS:
            self._clients[ws] = seat

    def remove(self, ws: WebSocket) -> None:
        """Unregister a disconnected WebSocket client."""
        self._clients.pop(ws, None)

    async def broadcast_seat(self, seat: str, state: dict[str, Any]) -> None:
        """Push a state update to all clients currently viewing ``seat``."""
        targets = [ws for ws, s in self._clients.items() if s == seat]
        for ws in targets:
            try:
                await ws.send_json(state)
            except Exception:
                self.remove(ws)

    async def broadcast_all(self, state_provider: Callable[[str], dict[str, Any]]) -> None:
        """Push each client's current seat state (e.g. when live-feed mode toggles)."""
        cache: dict[str, dict[str, Any]] = {}
        for ws, seat in list(self._clients.items()):
            if seat not in cache:
                cache[seat] = state_provider(seat)
            try:
                await ws.send_json(cache[seat])
            except Exception:
                self.remove(ws)


def _resolve_module_spec(module_id: str) -> ModuleSpec:
    """Resolve a module ID to its ``ModuleSpec``, falling back to ``DEFAULT_MODULE_ID``.

    Args:
        module_id: Requested module identifier (e.g. ``"c130j"``).

    Returns:
        Matching ``ModuleSpec`` from ``SUPPORTED_MODULES``.
    """
    return SUPPORTED_MODULES.get(module_id, SUPPORTED_MODULES[DEFAULT_MODULE_ID])


def create_app(settings: RuntimeSettings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance.

    Args:
        settings: Optional runtime network settings; falls back to ``config.ini`` or built-ins.

    Returns:
        Configured FastAPI app ready for Uvicorn or ``TestClient``.
    """
    active_settings = settings if settings is not None else load_runtime_settings()
    schema = PageSchemaStore(SCHEMA_PATH)
    tracker = HighlightTracker()
    bridge = DcsUdpBridge(schema, tracker, settings=active_settings)
    streamer = ViewportStreamer(active_settings)
    registry = ClientRegistry()

    def _augment_state(state: dict[str, Any]) -> dict[str, Any]:
        """Attach backend-controlled ``live_feed`` flag to outgoing WebSocket state."""
        return {**state, "live_feed": bool(app.state.live_feed)}

    def _set_live_feed(enabled: bool) -> None:
        """Toggle live viewport feed state and notify connected WebSocket clients."""
        new_val = bool(enabled)
        changed = bool(app.state.live_feed) != new_val
        app.state.live_feed = new_val
        streamer.set_enabled(new_val)
        if not changed:
            return
        loop: asyncio.AbstractEventLoop | None = getattr(app.state, "loop", None)
        if loop is None or loop.is_closed():
            return

        def _schedule() -> None:
            loop.create_task(registry.broadcast_all(lambda seat: _augment_state(bridge.get_seat_state(seat))))

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            _schedule()
        else:
            try:
                loop.call_soon_threadsafe(_schedule)
            except RuntimeError:
                pass

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        loop = asyncio.get_running_loop()
        app.state.loop = loop
        await bridge.start()
        streamer.start()

        def _on_seat_update(seat: str, state: dict[str, Any]) -> None:
            loop.create_task(registry.broadcast_seat(seat, _augment_state(state)))

        bridge.subscribe(_on_seat_update)
        try:
            yield
        finally:
            bridge.unsubscribe(_on_seat_update)
            await streamer.stop()
            await bridge.stop()
            app.state.loop = None

    app = FastAPI(title="DCS GlassPad", lifespan=lifespan)
    # Expose components on app.state for inspection, GUI live control, and offline testing.
    app.state.schema = schema
    app.state.tracker = tracker
    app.state.bridge = bridge
    app.state.streamer = streamer
    app.state.registry = registry
    app.state.loop = None
    app.state.live_feed = bool(active_settings.display_export_live_feed)
    app.state.set_live_feed = _set_live_feed
    app.state.active_module = (
        active_settings.default_module
        if active_settings.default_module in SUPPORTED_MODULES
        else DEFAULT_MODULE_ID
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        """Return server status, active module, DCS link state, and loaded schema summary."""
        return {
            "status": "ok",
            "module": _resolve_module_spec(app.state.active_module).module_id,
            "connected": bridge.connected,
            "aircraft": bridge.aircraft,
            "export_mode": bridge.export_mode,
            "display_probe": bridge.display_probe_status,
            "live_feed": bool(app.state.live_feed),
            "live_feed_status": streamer.status,
            "schema_pages": len(schema.pages),
        }

    @app.get("/api/viewport/{seat}.png")
    async def viewport_snapshot(seat: str) -> Response:
        """Return a single brightness-lifted PNG snapshot of an exported CNI viewport."""
        if seat not in VALID_SEATS:
            return JSONResponse({"error": "unknown seat"}, status_code=404)
        if not app.state.live_feed:
            return JSONResponse({"error": "live feed disabled"}, status_code=404)
        png = await asyncio.to_thread(streamer.capture_snapshot_png, seat)
        if png is None:
            return JSONResponse({"error": "viewport unavailable"}, status_code=503)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/module")
    async def module_info() -> dict[str, Any]:
        """Return the active module selected on the backend and all supported modules."""
        spec = _resolve_module_spec(app.state.active_module)
        return {
            "module_id": spec.module_id,
            "display_name": spec.display_name,
            "available_modules": [
                {"module_id": m.module_id, "display_name": m.display_name}
                for m in SUPPORTED_MODULES.values()
            ],
        }

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        """Handle real-time CNI-MU screen updates, keypresses, and calibrations."""
        await ws.accept()
        active_seat = "pilot"
        registry.add(ws, active_seat)
        await ws.send_json(_augment_state(bridge.get_seat_state(active_seat)))

        try:
            while True:
                msg = await ws.receive_json()
                if not isinstance(msg, dict):
                    continue
                msg_type = msg.get("type")

                if msg_type == "select_seat":
                    seat = msg.get("seat")
                    if seat in VALID_SEATS:
                        active_seat = seat
                        registry.set_seat(ws, seat)
                        await ws.send_json(_augment_state(bridge.get_seat_state(seat)))

                elif msg_type == "key":
                    seat = msg.get("seat", active_seat)
                    key = str(msg.get("key", ""))
                    action = str(msg.get("action", "tap"))
                    if action in ("press", "release"):
                        bridge.send_key(seat, key, action)
                    elif action == "tap":
                        bridge.send_key(seat, key, "press")
                        await asyncio.sleep(0.06)
                        bridge.send_key(seat, key, "release")

                elif msg_type == "ap_button":
                    seat = msg.get("seat", active_seat)
                    control = str(msg.get("control", ""))
                    action = str(msg.get("action", "tap"))
                    if action in ("press", "release"):
                        bridge.send_ap_button(seat, control, action)
                    elif action == "tap":
                        bridge.send_ap_button(seat, control, "press")
                        if control != "afcs_pitch_ctr":
                            await asyncio.sleep(0.06)
                            bridge.send_ap_button(seat, control, "release")

                elif msg_type == "ap_switch":
                    seat = msg.get("seat", active_seat)
                    control = str(msg.get("control", ""))
                    bridge.send_ap_switch(seat, control, msg.get("value"))

                elif msg_type == "ap_wheel":
                    seat = msg.get("seat", active_seat)
                    wheel = str(msg.get("wheel", ""))
                    raw_delta = msg.get("delta", 0.0)
                    raw_count = msg.get("count", 0)
                    try:
                        delta = float(raw_delta or 0.0)
                    except (TypeError, ValueError):
                        delta = 0.0
                    try:
                        count = int(raw_count or 0)
                    except (TypeError, ValueError):
                        count = 0
                    bridge.send_ap_wheel(seat, wheel, delta=delta, count=count)

                elif msg_type == "calibrate_toggle":
                    seat = msg.get("seat", active_seat)
                    page_id = msg.get("page_id")
                    group_id = msg.get("group_id")
                    active_option_idx = msg.get("active_option_idx")
                    active_guid = msg.get("active_guid")
                    options = msg.get("options") or []
                    if (
                        seat in VALID_SEATS
                        and isinstance(page_id, str)
                        and isinstance(group_id, str)
                        and isinstance(active_option_idx, int)
                        and isinstance(active_guid, str)
                    ):
                        tracker.calibrate_toggle(
                            seat=seat,
                            page_name=page_id,
                            group_id=group_id,
                            active_option_idx=active_option_idx,
                            active_guid=active_guid,
                            options=options,
                        )
                        updated = bridge.rebuild_seat(seat)
                        await registry.broadcast_seat(seat, _augment_state(updated))

                elif msg_type == "reset_calibration":
                    seat = msg.get("seat", active_seat)
                    page_id = msg.get("page_id")
                    group_id = msg.get("group_id")
                    group_guids = msg.get("group_guids")
                    if seat in VALID_SEATS:
                        tracker.reset_calibration(
                            seat=seat,
                            page_name=page_id if isinstance(page_id, str) else None,
                            group_id=group_id if isinstance(group_id, str) else None,
                            group_guids=group_guids if isinstance(group_guids, list) else None,
                        )
                        updated = bridge.rebuild_seat(seat)
                        await registry.broadcast_seat(seat, _augment_state(updated))

        except WebSocketDisconnect:
            registry.remove(ws)
        except Exception:
            logger.exception("WebSocket handler error")
            registry.remove(ws)

    @app.websocket("/ws/stream")
    async def viewport_stream_endpoint(ws: WebSocket) -> None:
        """Stream live brightness-lifted PNG frames of the active seat's exported viewport."""
        await ws.accept()
        await streamer.add_client(ws, "pilot")
        try:
            while True:
                msg = await ws.receive_json()
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "select_seat":
                    seat = msg.get("seat")
                    if seat in VALID_SEATS:
                        await streamer.set_client_seat(ws, seat)
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.debug("Viewport stream WebSocket closed", exc_info=True)
        finally:
            streamer.remove_client(ws)

    # Serve the tablet/browser frontend directly from the same origin.
    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/favicon.ico")
    async def favicon() -> Response:
        """Serve the multi-resolution website favicon from the root URL."""
        ico_path = FRONTEND_DIR / "favicon.ico"
        if ico_path.is_file():
            return FileResponse(ico_path, media_type="image/x-icon")
        return JSONResponse({"error": "favicon not found"}, status_code=404)

    @app.get("/apple-touch-icon.png")
    @app.get("/apple-touch-icon-precomposed.png")
    async def apple_touch_icon() -> Response:
        """Serve the 180x180 iPad/iOS home screen icon from root URLs."""
        icon_path = FRONTEND_DIR / "icons" / "apple-touch-icon.png"
        if icon_path.is_file():
            return FileResponse(icon_path, media_type="image/png")
        return JSONResponse({"error": "icon not found"}, status_code=404)

    @app.get("/")
    async def index() -> FileResponse:
        """Serve the web interface corresponding to the backend's active module."""
        spec = _resolve_module_spec(app.state.active_module)
        return FileResponse(
            FRONTEND_DIR / spec.frontend_entry,
            headers={"Cache-Control": "no-store"},
        )

    return app


app = create_app()


def _detect_lan_ips() -> list[str]:
    """Discover non-loopback IPv4 addresses suitable for tablet LAN access.

    Opens a temporary UDP socket (no packets are actually transmitted) to let
    the OS pick the default outbound network interface, then falls back to
    hostname resolution to pick up additional LAN adapters.

    Returns:
        Deduplicated list of local IPv4 address strings (may be empty offline).
    """
    ips: list[str] = []
    # Probe default routing interface without sending network traffic.
    for target in (("8.8.8.8", 80), ("10.255.255.255", 1)):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(target)
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except OSError:
            continue

    try:
        _, _, candidates = socket.gethostbyname_ex(socket.gethostname())
        for ip in candidates:
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    return ips


def _print_startup_banner(settings: RuntimeSettings) -> None:
    """Print human-friendly startup details and URLs for players.

    Args:
        settings: Active server and DCS UDP configuration.
    """
    print("=" * 60)
    print("  DCS GlassPad Server")
    print("=" * 60)
    if settings.config_path is not None:
        print(f"  Config file : {settings.config_path}")
    else:
        print("  Config file : (built-in defaults; config.ini not found)")

    print(f"  Local URL   : http://127.0.0.1:{settings.http_port}")
    if settings.http_host in ("0.0.0.0", "::", ""):
        for ip in _detect_lan_ips():
            print(f"  Browser/LAN : http://{ip}:{settings.http_port}")
    elif not settings.http_host.startswith("127."):
        print(f"  Browser/LAN : http://{settings.http_host}:{settings.http_port}")

    print(f"  DCS -> App  : UDP {settings.dcs_recv_host}:{settings.dcs_recv_port}")
    print(f"  App -> DCS  : UDP {settings.dcs_send_host}:{settings.dcs_send_port}")
    print("=" * 60)
    print("  Keep this window open while flying. Press Ctrl+C to stop.")
    print("=" * 60)


def _pause_if_frozen_tty() -> None:
    """Wait for Enter on fatal startup errors when running as a double-clicked exe."""
    if getattr(sys, "frozen", False) and sys.stdin is not None and sys.stdin.isatty():
        try:
            input("Press Enter to exit...")
        except EOFError:
            pass


def main(argv: list[str] | None = None) -> None:
    """Parse CLI arguments, load ``config.ini``, and launch Uvicorn.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(description="DCS GlassPad server")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to a config.ini file (defaults to config.ini next to the executable).",
    )
    args = parser.parse_args(argv)

    try:
        settings = load_runtime_settings(args.config)
        fastapi_app = create_app(settings)
        _print_startup_banner(settings)
        # Pass the FastAPI object directly rather than an import string so
        # PyInstaller --onefile executables start reliably without dynamic module loading.
        uvicorn.run(fastapi_app, host=settings.http_host, port=settings.http_port, reload=False)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        logger.error("Server failed to start: %s", exc)
        _pause_if_frozen_tty()
        sys.exit(1)


if __name__ == "__main__":
    main()
