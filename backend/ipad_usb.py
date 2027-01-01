"""Connect a local GlassPad instance to gp.py through Apple's Windows USB mux."""
import asyncio
from statistics import median
import logging
import plistlib
import socket
import struct
import time
from collections import deque

log = logging.getLogger(__name__)
ERRORS = (OSError, EOFError, asyncio.TimeoutError, ValueError, plistlib.InvalidFileException)


async def _mux(kind, **args):
    """Ask Apple Devices for the USB list or a connection to the receiver."""
    reader, writer = await asyncio.open_connection("127.0.0.1", 27015)
    try:
        msg = plistlib.dumps(dict(MessageType=kind, ClientVersionString="GlassPad 1",
                                  ProgName="GlassPad", kLibUSBMuxVersion=3, **args))
        writer.write(struct.pack("<4I", 16 + len(msg), 1, 8, 1) + msg)
        await writer.drain()
        length, version, typ, _ = struct.unpack("<4I", await reader.readexactly(16))
        if version != 1 or typ != 8 or not 16 < length < 1048576:
            raise ValueError("USB mux response invalid")
        data = plistlib.loads(await reader.readexactly(length - 16))
        if kind == "ListDevices":
            writer.close()
            return [d["DeviceID"] for d in data.get("DeviceList", [])
                    if d.get("Properties", {}).get("ConnectionType") == "USB"]
        if data.get("Number") != 0:
            raise ConnectionRefusedError("Waiting for gp.py")
        return reader, writer
    except BaseException:
        writer.close()
        raise


async def _open(device, tag):
    """Open one application stream, addressed only to the iPad local receiver."""
    reader, writer = await _mux("Connect", DeviceID=device, PortNumber=socket.htons(48130))
    writer.write(b"GP01" + tag)
    return reader, writer


class AcknowledgedStream:
    """Count native images after the tablet asks for the next decoded frame."""

    def __init__(self, ws, link):
        self.changed_tiles = ()
        self.ws = ws
        self.link = link
        self.awaiting = False

    def __getattr__(self, key):
        return getattr(self.ws, key)

    async def send_bytes(self, data):
        self.jpeg = data.startswith(b"\xff\xd8")
        self.sent_at = time.perf_counter()
        await self.ws.send_bytes(data)
        self.awaiting = True

    async def receive_text(self):
        message = await self.ws.receive_text()
        if message == "next":
            self.link.video_requests += 1
            if self.awaiting:
                self.link.ack_ms.append(round(1000*(time.perf_counter()-self.sent_at), 2))
                self.link.jpeg_frames += int(self.jpeg)
                self.link.frames += 1
                for i, changed in enumerate(self.changed_tiles):
                    if i == len(self.link.tile_frames):
                        self.link.tile_frames.append(0)
                    self.link.tile_frames[i] += int(changed)
                self.changed_tiles = ()
                self.awaiting = False
        return message


class UsbLink:
    """One control channel and one independent USB stream per browser connection."""
    def __init__(self, port):
        self.port = port
        self.worker = None
        self.clients = set()
        self.rtt = deque(maxlen=90)
        self.state = "idle"
        self.transferred = 0
        self.requests = 0
        self.tile_frames = []
        self.capture_mode = None
        self.source_counts = ()
        self.prepare_ms = deque(maxlen=120)
        self.ack_ms = deque(maxlen=120)
        self.jpeg_frames = 0
        self.frames = 0
        self.video_requests = 0
        self.sources = set()
        self.panels = 0
        self.session = 0

    def owns(self, ws):
        """Match the loopback socket opened by this relay, excluding LAN clients."""
        return ws.client is not None and (ws.client.host, ws.client.port) in self.sources

    def summary(self):
        """Return the current state and recent median round trip for the GUI."""
        recent = list(self.rtt)[-30:]
        return self.state, self.panels, median(recent) if recent and self.state == "USB" else None

    def start(self):
        if not self.worker:
            self.worker = asyncio.create_task(self.run())

    async def stop(self):
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None
            self.state = "idle"
            self.rtt.clear()

    async def run(self):
        while True:
            control = None
            try:
                devices = await asyncio.wait_for(_mux("ListDevices"), 3)
                if len(devices) != 1:
                    self.state = "Connect one iPad via USB"
                else:
                    self.state = "Waiting for gp.py"
                    r, control = await asyncio.wait_for(_open(devices[0], bytes(4)), 4)
                    if await asyncio.wait_for(r.readexactly(2), 4) != b"OK":
                        raise ValueError("Receiver handshake failed")
                    self.rtt.clear()
                    self.session += 1
                    self.state = "USB"
                    log.info("GlassPad USB connected")
                    while True:
                        tag = await asyncio.wait_for(r.readexactly(4), 8)
                        start = time.perf_counter()
                        control.write(b"P")
                        if await asyncio.wait_for(r.readexactly(1), 4) != b"Q":
                            raise ValueError("Lost USB sync")
                        self.rtt.append(round((time.perf_counter() - start)*1000, 2))
                        if tag != bytes(4) and len(self.clients) < 40:
                            task = asyncio.create_task(self.relay(devices[0], tag))
                            self.clients.add(task)
                            task.add_done_callback(self.clients.discard)
            except ERRORS as exc:
                self.state = ("Waiting for gp.py" if str(exc) == "Waiting for gp.py"
                              else "USB disconnected" if control else "Apple service unavailable")
            finally:
                if control:
                    control.close()
                tasks = list(self.clients)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(2)

    async def relay(self, device, tag):
        """Forward HTTP/WebSocket bytes to GlassPad only, never a user-selected host."""
        writers, pipes = [], []
        source = None

        async def copy(src, dest, outbound=False):
            while block := await src.read(65536):
                if outbound:
                    self.transferred += len(block)
                dest.write(block)
                await dest.drain()

        try:
            a, x = await asyncio.wait_for(_open(device, tag), 4)
            writers.append(x)
            b, y = await asyncio.open_connection("127.0.0.1", self.port)
            writers.append(y)
            source = y.get_extra_info("sockname")
            self.sources.add(source)
            self.requests += 1
            pipes = [asyncio.create_task(copy(a, y)), asyncio.create_task(copy(b, x, True))]
            await asyncio.wait(pipes, return_when=asyncio.FIRST_COMPLETED)
        except ERRORS:
            pass
        finally:
            self.sources.discard(source)
            for task in pipes:
                task.cancel()
            for w in writers:
                w.close()
            await asyncio.gather(*pipes, return_exceptions=True)
