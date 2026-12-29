"""Aircraft-agnostic async UDP bridge routing DCS telemetry to aircraft backends."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from backend.aircraft_base import AircraftBackend, AircraftModule
from backend.config import RuntimeSettings, load_runtime_settings
from backend.registry import discover_aircraft

logger = logging.getLogger(__name__)


class _DcsDatagramProtocol(asyncio.DatagramProtocol):
    """Asyncio datagram handler that forwards incoming DCS JSON packets."""

    def __init__(self, on_packet: Callable[[bytes], None]) -> None:
        """Bind a packet callback.

        Args:
            on_packet: Callback invoked for every received UDP datagram.
        """
        self._on_packet = on_packet

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Forward raw UDP bytes received from DCS."""
        self._on_packet(data)


class DcsUdpBridge:
    """Owns localhost UDP sockets and routes packets across registered aircraft backends."""

    def __init__(
        self,
        modules: dict[str, AircraftModule] | None = None,
        settings: RuntimeSettings | None = None,
    ) -> None:
        """Initialize the bridge and instantiate a backend for every registered aircraft.

        Args:
            modules: Optional pre-discovered aircraft registry mapping; defaults to
                ``discover_aircraft()``.
            settings: Optional network/timeout settings; defaults to ``config.ini`` or built-ins.
        """
        self._settings = settings if settings is not None else load_runtime_settings()
        self.modules: dict[str, AircraftModule] = (
            dict(modules) if modules is not None else dict(discover_aircraft())
        )
        self._backends: dict[str, AircraftBackend] = {
            aid: mod.create_backend(self._settings, self.send_dcs_cmd)
            for aid, mod in self.modules.items()
        }
        self._recv_transport: asyncio.DatagramTransport | None = None
        self._send_transport: asyncio.DatagramTransport | None = None

        self.last_seen: float = 0.0
        self.dcs_aircraft_name: str = ""
        self.last_active_aircraft_id: str | None = None

    async def start(self) -> None:
        """Open UDP sockets and start every registered aircraft backend."""
        loop = asyncio.get_running_loop()
        self._recv_transport, _ = await loop.create_datagram_endpoint(
            lambda: _DcsDatagramProtocol(self._handle_datagram),
            local_addr=(self._settings.dcs_recv_host, self._settings.dcs_recv_port),
        )
        self._send_transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol,
            remote_addr=(self._settings.dcs_send_host, self._settings.dcs_send_port),
        )
        for backend in self._backends.values():
            backend.start()
        logger.info(
            "DCS UDP bridge listening on %s:%d, sending to %s:%d (aircraft: %s)",
            self._settings.dcs_recv_host,
            self._settings.dcs_recv_port,
            self._settings.dcs_send_host,
            self._settings.dcs_send_port,
            ", ".join(sorted(self._backends)) or "(none)",
        )

    async def stop(self) -> None:
        """Stop all aircraft backends and close UDP sockets cleanly on shutdown."""
        for backend in self._backends.values():
            await backend.stop()
        if self._recv_transport:
            self._recv_transport.close()
            self._recv_transport = None
        if self._send_transport:
            self._send_transport.close()
            self._send_transport = None

    @property
    def connected(self) -> bool:
        """True when any DCS datagram has arrived within ``dcs_timeout_sec``."""
        return (
            self.last_seen > 0
            and (time.monotonic() - self.last_seen) < self._settings.dcs_timeout_sec
        )

    def get_backend(self, aircraft_id: str) -> AircraftBackend:
        """Return the runtime ``AircraftBackend`` instance for ``aircraft_id``.

        Args:
            aircraft_id: Registered lowercase aircraft ID.

        Returns:
            Corresponding ``AircraftBackend``.

        Raises:
            KeyError: If ``aircraft_id`` is not loaded in this bridge.
        """
        return self._backends[aircraft_id]

    def subscribe(self, aircraft_id: str, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Subscribe to state updates emitted by one aircraft backend."""
        self._backends[aircraft_id].subscribe(callback)

    def unsubscribe(self, aircraft_id: str, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Unsubscribe from state updates emitted by one aircraft backend."""
        self._backends[aircraft_id].unsubscribe(callback)

    def refresh_saved_games(self, saved_games_dir: Path | None) -> None:
        """Notify all aircraft backends that the Saved Games directory or mode changed."""
        for backend in self._backends.values():
            backend.refresh_saved_games(saved_games_dir)

    def send_dcs_cmd(self, device_id: int, cmd_id: int, value: float, count: int = 1) -> bool:
        """Dispatch a raw ``performClickableAction`` command packet to DCS over UDP.

        Emits ``"<dev>,<cmd>,<val>"`` for single calls or ``"<dev>,<cmd>,<val>,<count>"``
        for multi-tick bursts consumed within the same DCS frame.

        Args:
            device_id: Numeric DCS cockpit device ID.
            cmd_id: Numeric command ID (typically ``3001+``).
            value: Command argument value sent to ``performClickableAction``.
            count: Number of repetitions (clamped to ``1..15``).

        Returns:
            True if the UDP packet was sent, False if the socket is closed.
        """
        if not self._send_transport:
            return False
        clamped_count = max(1, min(15, int(count)))
        val_str = f"{float(value):.6g}"
        if clamped_count > 1:
            packet = f"{device_id},{cmd_id},{val_str},{clamped_count}".encode("ascii")
        else:
            packet = f"{device_id},{cmd_id},{val_str}".encode("ascii")
        self._send_transport.sendto(packet)
        return True

    def _resolve_target_aircraft_id(self, payload: dict[str, Any]) -> str | None:
        """Resolve which loaded aircraft backend should handle an incoming UDP packet."""
        raw_mod = payload.get("module")
        if isinstance(raw_mod, str):
            key = raw_mod.strip().lower()
            if key in self._backends:
                return key

        ac_name = str(payload.get("aircraft", ""))
        if ac_name:
            for aid, mod in self.modules.items():
                try:
                    if mod.matches_dcs_aircraft(ac_name):
                        return aid
                except Exception:
                    logger.exception("Error matching aircraft %r in module %s", ac_name, aid)
        return None

    def _handle_datagram(self, data: bytes) -> None:
        """Decode and route a single JSON datagram from DCS to its owning aircraft backend."""
        try:
            payload = json.loads(data.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            logger.debug("Ignored invalid JSON packet from DCS (%d bytes)", len(data))
            return

        if not isinstance(payload, dict):
            return

        target_id = self._resolve_target_aircraft_id(payload)
        self.last_seen = time.monotonic()
        self.dcs_aircraft_name = str(payload.get("aircraft", self.dcs_aircraft_name))
        if target_id is None:
            return

        self.last_active_aircraft_id = target_id
        self._backends[target_id].handle_dcs_packet(
            payload,
            connected=self.connected,
            dcs_aircraft=self.dcs_aircraft_name,
        )
