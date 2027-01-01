"""Read the DX11 add-on's PID-specific map. Does not create a map or open a game process."""

import ctypes as ct
import logging
import struct
import threading
import time
from ctypes import wintypes as wt
from typing import NamedTuple

API = ct.WinDLL("kernel32", use_last_error=True)


def bind(name, result, *args):
    """Declare a Windows API signature, preserving pointer width on x64.

    Args:
        name: Kernel32 export.
        result: ctypes return type.
        *args: ctypes parameter types in declaration order.

    Returns:
        Typed function bound to Kernel32.
    """
    fn = getattr(API, name)
    fn.argtypes = args
    fn.restype = result
    return fn


open_map = bind("OpenFileMappingW", wt.HANDLE, wt.DWORD, wt.BOOL, wt.LPCWSTR)
view = bind(
    "MapViewOfFile", ct.c_void_p, wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ct.c_size_t
)
unmap = bind("UnmapViewOfFile", wt.BOOL, ct.c_void_p)
close = bind("CloseHandle", wt.BOOL, wt.HANDLE)
ticks = bind("GetTickCount", wt.DWORD)
# ABI v5 mirrors native/reshade/capture.cpp. The catalog and each channel
# have separate sequence counters. Pixel pages are committed on first use.
BASE = 16384
STRIDE = 4096 * 4096 * 4
CHANNELS = 8
MAGIC = 0x47503235
HEADER = struct.Struct("<8I")
SLOT = struct.Struct("<12I")
ENTRY = struct.Struct("<11I64s")
CATALOG = HEADER.size + CHANNELS * SLOT.size
STATUS = ("waiting", "ready", "missing", "unsupported", "failed")


class Unavailable(Exception):
    """The local producer has gone away or uses another ABI."""


class Candidate(NamedTuple):
    """One render-target view. Bind statistics refer to its last active frame."""

    id: int
    width: int
    height: int
    format: int
    age: int
    samples: int
    first_bind: int
    last_bind: int
    binds: int
    name: str
    slice: int = 0
    deferred: int = 0


class Target(NamedTuple):
    """Select a view at Present (zero) or at the end of its nth bind."""

    id: int
    bind: int = 0


class Image(NamedTuple):
    """A fresh, tightly packed BGRA8 image in top-down row order."""

    width: int
    height: int
    bgra: bytes
    stamp: int

    def png(self):
        """Encode this frame at native size using the existing viewport encoder."""
        from backend.viewport_stream import encode_bgra_to_png

        return encode_bgra_to_png(self.width, self.height, self.bgra)


class Reader:
    """Single writer of capture requests for one PID. Use as a context manager."""

    def __init__(self, pid):
        """Attach to the local mapping for pid.

        Raises:
            OSError: The add-on is absent or inaccessible.
            Unavailable: Producer version or signature mismatch.
        """
        key = f"Local\\GlassPad-DX11-v5-{int(pid)}"
        handle = open_map(6, False, key)
        if not handle:
            raise ct.WinError(ct.get_last_error())
        try:
            self.base = view(handle, 6, 0, 0, BASE + CHANNELS * STRIDE)
        finally:
            close(handle)
        if not self.base:
            raise ct.WinError(ct.get_last_error())
        self.requests = [None] * CHANNELS
        self.last = [None] * CHANNELS
        try:
            self.pulse()
        except Unavailable:
            self.close()
            raise

    def close(self):
        """Release the mapping view without affecting the game."""
        if self.base:
            unmap(self.base)
            self.base = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def pulse(self):
        """Keep the producer active for another 1.5 seconds."""
        if not self.base or HEADER.unpack(ct.string_at(self.base, HEADER.size))[:2] != (
            MAGIC,
            5,
        ):
            raise Unavailable("Producer closed or incompatible")
        ct.c_uint32.from_address(self.base + 12).value = ticks()

    def catalog(self):
        """Return stable candidate rows or None if a presentation overlaps the read."""
        self.pulse()
        for _ in range(4):
            seq = ct.c_uint32.from_address(self.base + 8).value
            if seq % 2:
                continue
            buf = ct.string_at(self.base, BASE)
            if seq != ct.c_uint32.from_address(self.base + 8).value:
                continue
            count = min(HEADER.unpack_from(buf)[5], 128)
            rows = []
            for i in range(count):
                *meta, name = ENTRY.unpack_from(buf, CATALOG + i * ENTRY.size)
                rows.append(
                    Candidate(
                        *meta[:9],
                        name.partition(b"\0")[0].decode("utf8", "replace"),
                        *meta[9:],
                    )
                )
            return sorted(rows)
        return None

    def poll(self, index, target, *, stale_ms=350):
        """Update one request and read only its matching generation.

        Args:
            stale_ms: Maximum pixel age in milliseconds, or None for static displays.
            index: Zero-based slot in the shared mapping.
            target: Target, integer view ID or None to release the channel.

        Returns:
            A status and optional Image. 'unchanged' retains the last good
            frame. Other non-ready statuses invalidate this channel only.
        """
        self.pulse()
        if not 0 <= index < CHANNELS:
            raise IndexError(index)
        if isinstance(target, int):
            target = Target(target)
        if target is None:
            target = Target(0)
        if not isinstance(target, Target) or not (
            0 <= target.id <= 0xFFFFFFFF and 0 <= target.bind <= 0xFFFFFFFF
        ):
            raise ValueError("Invalid render target")
        ptr = self.base + HEADER.size + index * SLOT.size
        request = (ct.c_uint32 * 3).from_address(ptr)
        if self.requests[index] != (request[0], target):
            # Publish both selection fields under one odd/even generation.
            gen = ((request[0] + 2) & 0xFFFFFFFE) or 2
            request[0] = gen - 1
            request[1], request[2] = target
            request[0] = gen
            self.requests[index] = (gen, target)
            self.last[index] = None
            return "waiting", None
        if not target.id:
            return "missing", None
        for _ in range(3):
            seq = ct.c_uint32.from_address(ptr + 12).value
            if seq % 2:
                continue
            gen, rid, occurrence, _, applied, actual, w, h, status, stamp, serial, _ = (
                SLOT.unpack(ct.string_at(ptr, SLOT.size))
            )
            if seq != ct.c_uint32.from_address(ptr + 12).value:
                continue
            if (
                (gen, target) != self.requests[index]
                or gen != applied
                or rid != actual
                or (rid, occurrence) != target
            ):
                return "waiting", None
            if status != 1:
                return STATUS[status] if status < len(STATUS) else "failed", None
            if not (16 <= w <= 4096 and 16 <= h <= 4096):
                return "failed", None
            if stale_ms is not None and (ticks() - stamp) & 0xFFFFFFFF > stale_ms:
                return "stale", None
            if self.last[index] == serial:
                return "unchanged", None
            pixels = ct.string_at(self.base + BASE + index * STRIDE, w * h * 4)
            if seq == ct.c_uint32.from_address(ptr + 12).value and request[0] == gen:
                self.last[index] = serial
                return "ready", Image(w, h, pixels, stamp)
        return "unchanged", None
