"""Async UDP bridge between DCS World (``dcs_glasspad_export.lua``) and FastAPI."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Callable

from backend.config import (
    CNI_COMMANDS,
    SEAT_DEVICE_IDS,
    VALID_SEATS,
    RuntimeSettings,
    load_runtime_settings,
)
from backend.display_probe import DisplayProbeManager, ProbeGroupOutcome
from backend.highlight_tracker import HighlightTracker
from backend.protocol import is_patched_frame, parse_list_indication
from backend.schema import PageMatchResult, PageSchemaStore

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
    """Manages localhost UDP communication, parsing, and live seat state."""

    def __init__(
        self,
        schema: PageSchemaStore,
        tracker: HighlightTracker,
        settings: RuntimeSettings | None = None,
        display_probe: DisplayProbeManager | None = None,
    ) -> None:
        """Initialize the UDP bridge.

        Args:
            schema: Loaded C-130J CNI-MU page layout store.
            tracker: Per-seat highlight state tracker.
            settings: Optional network/timeout settings; defaults to ``config.ini`` or built-ins.
            display_probe: Optional Display Export pixel probe coordinator. When
                omitted on Windows, one is created automatically from ``settings``.
        """
        self.schema = schema
        self.tracker = tracker
        self._settings = settings if settings is not None else load_runtime_settings()
        self._recv_transport: asyncio.DatagramTransport | None = None
        self._send_transport: asyncio.DatagramTransport | None = None
        self._subscribers: set[Callable[[str, dict[str, Any]], Any]] = set()

        self.last_seen: float = 0.0
        self.aircraft: str = ""
        self._export_mode: str = "vanilla"
        # Store the latest raw payload, match, and rendered state per seat.
        self._latest_raw: dict[str, dict[str, Any]] = {}
        self._latest_match: dict[str, PageMatchResult] = {}
        self._latest_state: dict[str, dict[str, Any]] = {}

        if display_probe is not None:
            self._display_probe: DisplayProbeManager | None = display_probe
        elif sys.platform == "win32":
            self._display_probe = DisplayProbeManager(
                self._settings, self._handle_probe_results
            )
        else:
            self._display_probe = None

    async def start(self) -> None:
        """Open UDP sockets for receiving DCS state and sending commands."""
        loop = asyncio.get_running_loop()
        self._recv_transport, _ = await loop.create_datagram_endpoint(
            lambda: _DcsDatagramProtocol(self._handle_datagram),
            local_addr=(self._settings.dcs_recv_host, self._settings.dcs_recv_port),
        )
        self._send_transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol,
            remote_addr=(self._settings.dcs_send_host, self._settings.dcs_send_port),
        )
        if self._display_probe is not None:
            self._display_probe.start()
        logger.info(
            "DCS UDP bridge listening on %s:%d, sending to %s:%d",
            self._settings.dcs_recv_host,
            self._settings.dcs_recv_port,
            self._settings.dcs_send_host,
            self._settings.dcs_send_port,
        )

    async def stop(self) -> None:
        """Close UDP sockets and stop the Display Export probe cleanly on shutdown."""
        if self._display_probe is not None:
            await self._display_probe.stop()
        if self._recv_transport:
            self._recv_transport.close()
            self._recv_transport = None
        if self._send_transport:
            self._send_transport.close()
            self._send_transport = None

    def subscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Register a listener notified whenever a seat's rendered state updates."""
        self._subscribers.add(callback)

    def unsubscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Remove a previously registered listener."""
        self._subscribers.discard(callback)

    @property
    def connected(self) -> bool:
        """True when a DCS datagram has arrived within ``dcs_timeout_sec``."""
        return self.last_seen > 0 and (time.monotonic() - self.last_seen) < self._settings.dcs_timeout_sec

    @property
    def export_mode(self) -> str:
        """Active export mode: ``"patched"``, ``"display_export"``, or ``"vanilla"``."""
        return self._export_mode

    @property
    def display_probe_status(self) -> str:
        """Live status reported by the Display Export pixel probe."""
        if self._display_probe is None:
            return "disabled"
        return self._display_probe.status

    def refresh_display_probe(self, saved_games_dir: Path | None = None) -> None:
        """Re-check Display Export installation and clear cached MonitorSetup rects.

        Args:
            saved_games_dir: Optional updated DCS ``Saved Games`` directory.
        """
        if self._display_probe is not None:
            self._display_probe.refresh_config(saved_games_dir)
            # Re-submit the latest vanilla frames immediately if probing just enabled.
            if self._display_probe.enabled:
                for seat in list(self._latest_raw.keys()):
                    self._process_seat_payload(seat, self._latest_raw[seat])

    def get_seat_state(self, seat: str) -> dict[str, Any]:
        """Return the latest rendered WebSocket payload for ``seat``.

        Args:
            seat: One of ``"pilot"`` or ``"copilot"``.

        Returns:
            JSON-serializable state dict (always includes connection status).
        """
        if seat in self._latest_state:
            state = dict(self._latest_state[seat])
            state["connected"] = self.connected
            return state
        return {
            "type": "state",
            "connected": self.connected,
            "aircraft": self.aircraft,
            "export_mode": self._export_mode,
            "seat": seat,
            "page_id": None,
            "page_title": "WAITING FOR DCS",
            "lights": {"exec": 0.0, "dspy": 0.0, "msg": 0.0, "fail": 0.0, "ofst": 0.0},
            "elements": [],
            "toggle_groups": [],
        }

    def send_key(self, seat: str, key: str, action: str) -> bool:
        """Send a button press or release command to DCS.

        Args:
            seat: Target CNI-MU seat (``pilot`` or ``copilot``).
            key: Logical key name from ``CNI_COMMANDS`` (e.g. ``LSK_L1``, ``INDEX``).
            action: ``"press"`` or ``"release"``.

        Returns:
            True if the UDP packet was dispatched, False for unknown seat/key.
        """
        if seat not in SEAT_DEVICE_IDS or key not in CNI_COMMANDS or not self._send_transport:
            return False
        cmd = CNI_COMMANDS[key]
        device_id = SEAT_DEVICE_IDS[seat]
        value = cmd.press_value if action == "press" else cmd.release_value
        packet = f"{device_id},{cmd.cmd_id},{value}".encode("ascii")
        self._send_transport.sendto(packet)
        return True

    def rebuild_seat(self, seat: str) -> dict[str, Any]:
        """Re-run schema matching and highlight resolution using the latest raw frame.

        Called after user tap-to-calibrate or reset actions so the updated
        highlight appears immediately even while DCS is paused.

        Args:
            seat: CNI-MU seat name to re-render.

        Returns:
            Updated state dictionary for broadcasting.
        """
        payload = self._latest_raw.get(seat)
        if not payload:
            return self.get_seat_state(seat)
        return self._process_seat_payload(seat, payload)

    def _infer_ctrl_suffix(self, seat: str, match: PageMatchResult) -> str | None:
        """Determine the active INAV side suffix (``"_p"`` / ``"_cp"``) for ``NAV_CTRL_*`` pages."""
        if match.page is None or match.page.page_name not in ("NAV_CTRL_1", "NAV_CTRL_2"):
            return None
        title_txt = next(
            (it.raw.text.upper() for it in match.aligned if it.raw.guid == "cni_title"),
            "",
        )
        if "INAV2" in title_txt:
            return "_cp"
        if "INAV1" in title_txt:
            return "_p"
        return "_cp" if seat == "copilot" else "_p"

    def _handle_probe_results(self, seat: str, outcomes: list[ProbeGroupOutcome]) -> None:
        """Apply consensus pixel proofs and soft pixel guesses onto ``HighlightTracker``."""
        match = self._latest_match.get(seat)
        if match is None or match.page is None:
            return
        page = match.page

        live_opts_by_gid: dict[str, list[tuple[int, str]]] = {}
        for item in match.aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                live_opts_by_gid.setdefault(tg["group_id"], []).append((opt_idx, item.raw.guid))

        changed = False
        for out in outcomes:
            entries = live_opts_by_gid.get(out.group_id)
            if not entries:
                continue
            ordered_opts = sorted(entries)
            cur_sig = tuple(g for _, g in ordered_opts)
            if cur_sig != out.signature and out.pair_both_guids is None:
                continue

            if out.pair_both_guids is not None:
                on_guid, off_guid = out.pair_both_guids
                if self.tracker.apply_pixel_pair_both_guids(
                    seat, page.page_name, out.group_id, on_guid, off_guid
                ):
                    changed = True
            elif out.proven and out.active_idxs is not None:
                if self.tracker.apply_pixel_proof(
                    seat,
                    page.page_name,
                    out.group_id,
                    out.kind,
                    ordered_opts,
                    out.active_idxs,
                ):
                    changed = True
            elif not out.proven and out.guess_idx is not None:
                if self.tracker.apply_pixel_guess(
                    seat, page.page_name, out.group_id, cur_sig, out.guess_idx
                ):
                    changed = True

        if changed:
            updated = self.rebuild_seat(seat)
            for cb in list(self._subscribers):
                cb(seat, updated)

    def _process_seat_payload(self, seat: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Parse one DCS JSON payload into a frontend-ready state dict.

        Args:
            seat: Validated CNI-MU seat name.
            payload: Decoded JSON object from ``dcs_glasspad_export.lua``.

        Returns:
            Rendered state dictionary.
        """
        raw_text = str(payload.get("raw", ""))
        raw_elements = parse_list_indication(raw_text)
        patched_frame = is_patched_frame(raw_elements)
        probe_enabled = self._display_probe is not None and self._display_probe.enabled
        if patched_frame:
            mode = "patched"
        elif probe_enabled:
            mode = "display_export"
        else:
            mode = "vanilla"
        self._export_mode = mode
        match = self.schema.match_page(raw_elements)
        self._latest_match[seat] = match

        radios = payload.get("radios") if isinstance(payload.get("radios"), dict) else {}
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        elements, toggle_groups = self.tracker.resolve_frame(seat, match, radios=radios, params=params)

        if self._display_probe is not None and not patched_frame and probe_enabled and match.page is not None:
            unresolved, rebuilt = self.tracker.get_unresolved_groups(seat, match)
            if rebuilt:
                self._display_probe.clear_page(seat, match.page.page_name)
            self._display_probe.submit_frame(
                seat,
                match.page,
                match.aligned,
                unresolved,
                prefer_ctrl_suffix=self._infer_ctrl_suffix(seat, match),
            )

        lights_raw = payload.get("lights") if isinstance(payload.get("lights"), dict) else {}
        lights = {
            k: round(float(lights_raw.get(k, 0.0) or 0.0), 3)
            for k in ("exec", "dspy", "msg", "fail", "ofst")
        }

        page_id = match.page.page_name if match.page else None
        title_el = next((el["text"] for el in elements if el["guid"] == "cni_title"), page_id or "")

        state = {
            "type": "state",
            "connected": self.connected,
            "aircraft": self.aircraft,
            "export_mode": mode,
            "seat": seat,
            "page_id": page_id,
            "page_title": title_el,
            "lights": lights,
            "elements": elements,
            "toggle_groups": toggle_groups,
        }
        self._latest_state[seat] = state
        return state

    def _handle_datagram(self, data: bytes) -> None:
        """Decode and process a single JSON datagram from DCS."""
        try:
            payload = json.loads(data.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            logger.debug("Ignored invalid JSON packet from DCS (%d bytes)", len(data))
            return

        if not isinstance(payload, dict):
            return
        seat = payload.get("seat")
        if seat not in VALID_SEATS:
            return

        self.last_seen = time.monotonic()
        self.aircraft = str(payload.get("aircraft", self.aircraft))
        self._latest_raw[seat] = payload

        state = self._process_seat_payload(seat, payload)
        for cb in list(self._subscribers):
            cb(seat, state)
