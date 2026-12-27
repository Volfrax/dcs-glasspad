"""Zero-dependency live viewport capture and binary WebSocket PNG streamer.

Captures the exported C-130J CNI-MU viewports directly from the off-screen
Virtual Display (using the existing ``Win32DcsCapturer``), lifts DCS's dim
``cnibake`` green output to crisp cockpit brightness via a precomputed lookup
table, encodes lossless fast-zlib PNG frames in pure Python, and pushes changed
frames over ``/ws/stream`` only while at least one browser client is watching.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import time
import zlib
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from backend.config import DEFAULT_LIVE_FEED_FPS, VALID_SEATS, RuntimeSettings
from backend.dcs_manager import MONITOR_SETUP_DIR_REL, get_active_monitor_setup_name
from backend.display_probe import (
    ViewportRect,
    Win32DcsCapturer,
    parse_monitor_setup_viewports,
)

logger = logging.getLogger(__name__)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Soft rational tone curve that lifts DCS's dim cnibake output (G ~ 50-60)
# into bright cockpit green (G ~ 198-208) while pinning near-black noise to 0
# and keeping full-scale 255 values unclipped for future full-color MFDs.
_CNI_TONE_LUT = bytes(
    0
    if v <= 2
    else min(255, int(round(255.0 * (14.0 * (v / 255.0)) / (1.0 + 13.0 * (v / 255.0)))))
    for v in range(256)
)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Wrap one PNG chunk payload with its 4-byte length and CRC32 trailer."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_bgra_to_png(
    width: int,
    height: int,
    bgra: bytes | bytearray,
    *,
    tone_lift: bool = True,
) -> bytes:
    """Encode a top-down 32-bit BGRA buffer into a lossless RGB PNG image.

    Uses ``bytes.translate()`` for C-speed LUT tone mapping, slice assignment
    for BGRA-to-RGB swizzling, and ``zlib`` level 1 for fast LAN encoding
    (typically ~2 ms per 480x360 frame with crisp, artifact-free text).

    Args:
        width: Image width in pixels.
        height: Image height in pixels.
        bgra: Raw top-down BGRA bytes of length ``width * height * 4``.
        tone_lift: When True, applies ``_CNI_TONE_LUT`` to brighten dim DCS
            ``cnibake`` exports while preserving pure black backgrounds.

    Returns:
        Complete PNG file bytes ready to send over HTTP or binary WebSocket.
    """
    n_px = width * height
    if len(bgra) != n_px * 4:
        raise ValueError(f"Expected {n_px * 4} BGRA bytes for {width}x{height}, got {len(bgra)}")

    src = bytes(bgra)
    if tone_lift:
        src = src.translate(_CNI_TONE_LUT)

    rgb = bytearray(n_px * 3)
    rgb[0::3] = src[2::4]
    rgb[1::3] = src[1::4]
    rgb[2::3] = src[0::4]

    stride = width * 3
    # Filter type 0 (None) per scanline keeps encoding minimal and fast.
    raw_rows = b"".join(b"\x00" + bytes(rgb[row * stride : (row + 1) * stride]) for row in range(height))
    compressed = zlib.compress(raw_rows, level=1)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def crop_bgra(bgra: bytes, src_w: int, src_h: int, rect: ViewportRect) -> bytes:
    """Slice a sub-rectangle from a top-down 32-bit BGRA buffer using row copies.

    Args:
        bgra: Source BGRA buffer of length ``src_w * src_h * 4``.
        src_w: Source image width in pixels.
        src_h: Source image height in pixels.
        rect: Sub-rectangle relative to the source image origin.

    Returns:
        Contiguous BGRA byte buffer for the cropped region.
    """
    x0 = max(0, min(src_w, rect.x))
    y0 = max(0, min(src_h, rect.y))
    x1 = max(x0, min(src_w, rect.right))
    y1 = max(y0, min(src_h, rect.bottom))
    cw = x1 - x0
    ch = y1 - y0
    if cw <= 0 or ch <= 0:
        return b""

    src_stride = src_w * 4
    dst_stride = cw * 4
    out = bytearray(ch * dst_stride)
    for row in range(ch):
        s_off = (y0 + row) * src_stride + x0 * 4
        d_off = row * dst_stride
        out[d_off : d_off + dst_stride] = bgra[s_off : s_off + dst_stride]
    return bytes(out)


class ViewportStreamer:
    """Captures exported DCS viewports and streams PNG frames to browser clients."""

    def __init__(
        self,
        settings: RuntimeSettings,
        *,
        capturer: Win32DcsCapturer | None = None,
        enabled: bool | None = None,
    ) -> None:
        """Initialize the streamer without starting its background task yet.

        Args:
            settings: Active runtime settings (Saved Games path, FPS, flags).
            capturer: Optional injected capturer for offline testing.
            enabled: Optional override for initial enabled state; defaults to
                ``settings.display_export_live_feed``.
        """
        self._settings = settings
        self._capturer = capturer if capturer is not None else Win32DcsCapturer()
        self._enabled = bool(settings.display_export_live_feed if enabled is None else enabled)
        self._fps = max(1, int(settings.display_export_live_feed_fps or DEFAULT_LIVE_FEED_FPS))
        self._saved_games_dir: Path | None = (
            Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        )

        # MonitorSetup rect cache keyed by (file_path, mtime, client_w, client_h).
        self._cached_mon_key: tuple[str, float, int, int] | None = None
        self._cached_viewports: dict[str, ViewportRect] = {}

        self._clients: dict[WebSocket, str] = {}
        self._last_bgra: dict[str, bytes] = {}
        self._last_png: dict[str, bytes] = {}
        self._available: bool = False
        self._reason: str = ""
        self._status: str = "idle" if self._enabled else "disabled"

        self._task: asyncio.Task[None] | None = None
        self._wake_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = False

    def _signal_wake(self) -> None:
        """Wake the capture loop safely from either the event loop or GUI thread."""
        ev = self._wake_event
        loop = self._loop
        if ev is None or loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            ev.set()
        else:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    @property
    def enabled(self) -> bool:
        """True when live viewport streaming is enabled by config or GUI."""
        return self._enabled

    @property
    def status(self) -> str:
        """Current streamer state: ``disabled``, ``idle``, ``streaming``, or ``unavailable``."""
        if not self._enabled:
            return "disabled"
        return self._status

    def set_enabled(self, enabled: bool) -> None:
        """Toggle live viewport streaming at runtime (thread-safe).

        Args:
            enabled: True to allow capturing/streaming while clients are connected.
        """
        new_val = bool(enabled)
        if self._enabled == new_val:
            return
        self._enabled = new_val
        if not new_val:
            self._status = "disabled"
            self._available = False
            self._reason = "Live feed disabled"
            self._last_bgra.clear()
            self._last_png.clear()
        else:
            self._status = "idle"
            self._reason = ""
        self._signal_wake()

    def refresh_config(self, saved_games_dir: Path | None = None) -> None:
        """Update the DCS Saved Games directory and clear cached MonitorSetup rects.

        Args:
            saved_games_dir: Optional new ``Saved Games/DCS`` directory path.
        """
        if saved_games_dir is not None:
            self._saved_games_dir = saved_games_dir
        self._cached_mon_key = None
        self._cached_viewports = {}
        self._last_bgra.clear()
        self._last_png.clear()
        self._signal_wake()

    def start(self) -> None:
        """Start the background capture task on the running asyncio event loop."""
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._loop = asyncio.get_running_loop()
        self._wake_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="viewport-stream")

    async def stop(self) -> None:
        """Cancel and await the background capture task cleanly."""
        self._stopped = True
        self._signal_wake()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._loop = None

    async def add_client(self, ws: WebSocket, seat: str = "pilot") -> None:
        """Register a connected ``/ws/stream`` client and send any cached state.

        Args:
            ws: Accepted FastAPI WebSocket connection.
            seat: Initial seat subscription (``"pilot"`` or ``"copilot"``).
        """
        target_seat = seat if seat in VALID_SEATS else "pilot"
        self._clients[ws] = target_seat
        try:
            await ws.send_json(
                {
                    "type": "stream_status",
                    "available": bool(self._enabled and self._available),
                    "reason": self._reason if self._enabled else "Live feed disabled",
                }
            )
            cached = self._last_png.get(target_seat) if (self._enabled and self._available) else None
            if cached:
                await ws.send_bytes(cached)
        except Exception:
            self._clients.pop(ws, None)
            return
        self._signal_wake()

    async def set_client_seat(self, ws: WebSocket, seat: str) -> None:
        """Switch the seat viewed by a connected ``/ws/stream`` client.

        Args:
            ws: Connected stream WebSocket.
            seat: Requested seat name (``"pilot"`` or ``"copilot"``).
        """
        if ws not in self._clients or seat not in VALID_SEATS:
            return
        self._clients[ws] = seat
        cached = self._last_png.get(seat) if (self._enabled and self._available) else None
        if cached:
            try:
                await ws.send_bytes(cached)
            except Exception:
                self._clients.pop(ws, None)
                return
        self._signal_wake()

    def remove_client(self, ws: WebSocket) -> None:
        """Unregister a disconnected ``/ws/stream`` client."""
        self._clients.pop(ws, None)

    def _resolve_viewports(self, client_w: int, client_h: int) -> dict[str, ViewportRect]:
        """Load and cache exported CNI viewport rectangles for the active MonitorSetup."""
        if self._saved_games_dir is None or not self._saved_games_dir.is_dir():
            return {}
        profile = get_active_monitor_setup_name(self._saved_games_dir)
        mon_dir = self._saved_games_dir / MONITOR_SETUP_DIR_REL
        if not mon_dir.is_dir():
            return {}

        target: Path | None = None
        profile_lower = profile.lower()
        try:
            for child in mon_dir.iterdir():
                if child.is_file() and child.suffix.lower() == ".lua" and child.stem.lower() == profile_lower:
                    target = child
                    break
        except OSError:
            return {}
        if target is None:
            return {}

        try:
            mtime = target.stat().st_mtime
        except OSError:
            return {}

        cache_key = (str(target), mtime, client_w, client_h)
        if self._cached_mon_key == cache_key:
            return self._cached_viewports

        try:
            lua_text = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}

        rects = parse_monitor_setup_viewports(lua_text, client_w, client_h)
        self._cached_mon_key = cache_key
        self._cached_viewports = rects
        return rects

    def _capture_seats_once(
        self,
        seats: set[str],
        *,
        force_encode: bool = False,
        update_cache: bool = True,
    ) -> tuple[str, str, dict[str, bytes | None]]:
        """Run one synchronous capture + optional PNG encode pass off the event loop.

        Args:
            seats: Seat names to capture from the DCS window.
            force_encode: When True, always returns encoded PNG bytes even if
                the pixels match the last streamed frame (used by snapshot API).
            update_cache: When True, stores the captured BGRA/PNG in the stream
                deduplication cache. One-shot snapshots pass False so they do
                not suppress the first live frame sent to a new stream client.

        Returns:
            Tuple ``(status, reason, frames_by_seat)`` where values in
            ``frames_by_seat`` are PNG bytes when updated or ``None`` when unchanged.
        """
        dcs_info = self._capturer.find_dcs_client_rect()
        if dcs_info is None:
            return "unavailable", "DCS window not found or minimized", {}

        _hwnd, dcs_pid, client_rect = dcs_info
        vp_map = self._resolve_viewports(client_rect.width, client_rect.height)
        if not vp_map:
            return "unavailable", "No exported CNI viewports in MonitorSetup", {}

        clear_rects: dict[str, ViewportRect] = {}
        for seat in sorted(seats):
            rel = vp_map.get(seat)
            if rel is None:
                continue
            if (
                rel.x < 0
                or rel.y < 0
                or rel.right > client_rect.width
                or rel.bottom > client_rect.height
            ):
                continue
            screen_rect = ViewportRect(
                x=client_rect.x + rel.x,
                y=client_rect.y + rel.y,
                width=rel.width,
                height=rel.height,
            )
            if self._capturer.is_rect_occluded(screen_rect, dcs_pid):
                continue
            clear_rects[seat] = screen_rect

        if not clear_rects:
            return "unavailable", "Exported viewport occluded or out of bounds", {}

        union_x0 = min(r.x for r in clear_rects.values())
        union_y0 = min(r.y for r in clear_rects.values())
        union_x1 = max(r.right for r in clear_rects.values())
        union_y1 = max(r.bottom for r in clear_rects.values())
        union_rect = ViewportRect(union_x0, union_y0, union_x1 - union_x0, union_y1 - union_y0)

        union_bgra = self._capturer.capture_rect_bgra(union_rect)
        if union_bgra is None:
            return "unavailable", "Screen capture failed", {}

        frames: dict[str, bytes | None] = {}
        for seat, s_rect in clear_rects.items():
            sub_rect = ViewportRect(
                x=s_rect.x - union_rect.x,
                y=s_rect.y - union_rect.y,
                width=s_rect.width,
                height=s_rect.height,
            )
            seat_bgra = crop_bgra(union_bgra, union_rect.width, union_rect.height, sub_rect)
            if not seat_bgra:
                continue

            if not force_encode and self._last_bgra.get(seat) == seat_bgra and seat in self._last_png:
                frames[seat] = None
                continue

            png = encode_bgra_to_png(s_rect.width, s_rect.height, seat_bgra, tone_lift=True)
            if update_cache:
                self._last_bgra[seat] = seat_bgra
                self._last_png[seat] = png
            frames[seat] = png

        if not frames:
            return "unavailable", "Exported viewport crop was empty", {}
        return "streaming", "", frames

    def capture_snapshot_png(self, seat: str) -> bytes | None:
        """Capture and return a single fresh PNG snapshot for ``seat``.

        Args:
            seat: Target seat (``"pilot"`` or ``"copilot"``).

        Returns:
            PNG bytes on success, or ``None`` if disabled or unavailable.
        """
        if not self._enabled or seat not in VALID_SEATS:
            return None
        status, _reason, frames = self._capture_seats_once(
            {seat}, force_encode=True, update_cache=False
        )
        if status != "streaming":
            return None
        return frames.get(seat)

    async def _broadcast_status(self, available: bool, reason: str) -> None:
        """Send a ``stream_status`` JSON notification to all connected stream clients."""
        payload = {"type": "stream_status", "available": available, "reason": reason}
        for ws in list(self._clients.keys()):
            try:
                await ws.send_json(payload)
            except Exception:
                self._clients.pop(ws, None)

    async def _broadcast_frame(self, seat: str, png: bytes) -> None:
        """Send a binary PNG frame to all stream clients currently viewing ``seat``."""
        targets = [ws for ws, s in list(self._clients.items()) if s == seat]
        for ws in targets:
            try:
                await ws.send_bytes(png)
            except Exception:
                self._clients.pop(ws, None)

    async def _run_loop(self) -> None:
        """Sleep when idle and capture/push changed viewport PNG frames at target FPS."""
        assert self._wake_event is not None
        while not self._stopped:
            if not self._enabled or not self._clients:
                self._status = "idle" if self._enabled else "disabled"
                self._wake_event.clear()
                await self._wake_event.wait()
                continue

            t0 = time.monotonic()
            active_seats = set(self._clients.values())
            status, reason, frames = await asyncio.to_thread(self._capture_seats_once, active_seats)

            now_available = status == "streaming"
            was_available = self._available
            self._status = status
            self._available = now_available
            self._reason = reason

            if was_available != now_available:
                await self._broadcast_status(now_available, reason)

            if now_available:
                for seat, png in frames.items():
                    payload = png if png is not None else (self._last_png.get(seat) if not was_available else None)
                    if payload is not None:
                        await self._broadcast_frame(seat, payload)

            elapsed = time.monotonic() - t0
            interval = 1.0 / self._fps
            sleep_sec = max(0.005, interval - elapsed)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                pass
