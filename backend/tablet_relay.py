"""Optional tablet-only HTTP/WebSocket relay managed by the GlassPad lifespan."""
import asyncio
import logging
import socket
from ipaddress import IPv4Address, IPv4Network

from backend.config import RuntimeSettings

log = logging.getLogger(__name__)


def tablet_host(client: str) -> str:
    """Find the local IPv4 on the tablet's private /24 without sending traffic."""
    addr = IPv4Address(client)
    if not addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        raise ValueError("Expected a private tablet IPv4")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((client, 80))
        host = probe.getsockname()[0]
    if IPv4Address(host) not in IPv4Network(f"{client}/24", strict=False) or host == client:
        raise ValueError("No local interface on the tablet subnet")
    return host


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Stream bytes with backpressure, including upgraded WebSocket frames."""
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.write_eof()


class TabletRelay:
    """Own the optional second listener and all its active connections."""

    def __init__(self, settings: RuntimeSettings):
        self.settings = settings
        self.url = ""
        self.host = ""
        self.server = None
        self.tasks = set()

    async def start(self) -> None:
        """Keep the original server usable if Wi-Fi or port 80 is unavailable."""
        cfg = self.settings
        if not cfg.tablet_ip or cfg.http_host != "0.0.0.0" or cfg.http_port == 80:
            return
        try:
            self.host = tablet_host(cfg.tablet_ip)
            self.server = await asyncio.start_server(self._serve, self.host, 80)
            self.url = f"http://{self.host}/"
            log.info("Tablet: %s", self.url)
        except (ValueError, OSError) as exc:
            log.warning("Tablet relay unavailable: %s", exc)

    async def _serve(self, reader, writer) -> None:
        """Accept only the configured tablet and local diagnostics."""
        task = asyncio.current_task()
        self.tasks.add(task)
        upstream = None
        pipes = []
        try:
            if writer.get_extra_info("peername")[0] not in (self.host, self.settings.tablet_ip):
                return
            source, upstream = await asyncio.open_connection("127.0.0.1", self.settings.http_port)
            pipes = [asyncio.create_task(_copy(reader, upstream)),
                     asyncio.create_task(_copy(source, writer))]
            await asyncio.wait(pipes, return_when=asyncio.FIRST_COMPLETED)
            await asyncio.wait_for(asyncio.gather(*pipes), 10)
        except (OSError, asyncio.TimeoutError):
            pass
        finally:
            for pipe in pipes:
                pipe.cancel()
            if upstream:
                upstream.close()
            writer.close()
            await asyncio.gather(*pipes, return_exceptions=True)
            self.tasks.discard(task)

    async def stop(self) -> None:
        """Release the listener and pending streams on server shutdown."""
        if self.server:
            self.server.close()
            self.url = ""
            tasks = list(self.tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.server.wait_closed()
            self.server = None
