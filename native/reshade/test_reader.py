"""ABI and slot isolation tests with a local memory buffer. No game required."""

import ctypes as ct
import sys
import unittest

if sys.platform != "win32":
    raise unittest.SkipTest("Windows shared memory reader")

from backend.reshade import (
    BASE,
    CATALOG,
    CHANNELS,
    ENTRY,
    HEADER,
    MAGIC,
    SLOT,
    STRIDE,
    Reader,
    Target,
    ticks,
)


class SlotProtocol(unittest.TestCase):
    """Exercise the actual reader against a producer with two independent slots."""

    def setUp(self):
        self.buffer = ct.create_string_buffer(BASE + STRIDE + 128 * 32 * 4)
        HEADER.pack_into(self.buffer, 0, MAGIC, 4, 0, 0, 1, 1, 0, 0)
        ENTRY.pack_into(self.buffer, CATALOG, 7, 128, 32, 28, 0, 4, 2, 5, 3, b"")
        self.reader = Reader.__new__(Reader)
        self.reader.base = ct.addressof(self.buffer)
        self.reader.requests = [None] * CHANNELS
        self.reader.last = [None] * CHANNELS

    def publish(self, i, target, stamp, status=1):
        """Emulate a completed write with the current slot generation."""
        gen = self.reader.requests[i][0]
        SLOT.pack_into(
            self.buffer,
            HEADER.size + SLOT.size * i,
            gen,
            *target,
            2,
            gen,
            target.id,
            128,
            32,
            status,
            stamp,
            1,
            0,
        )

    def test_rectangle_and_order(self):
        (row,) = self.reader.catalog()
        self.assertEqual(
            (row.width, row.height, row.first_bind, row.last_bind, row.binds),
            (128, 32, 2, 5, 3),
        )
        self.reader.poll(0, Target(7, 1))
        self.publish(0, Target(7, 1), ticks())
        status, image = self.reader.poll(0, Target(7, 1))
        self.assertEqual(status, "ready")
        self.assertEqual(len(image.bgra), 128 * 32 * 4)
        self.assertEqual(image.png()[16:24], b"\0\0\0\x80\0\0\0\x20")
        self.assertEqual(self.reader.poll(0, Target(7, 1)), ("unchanged", None))
        self.assertEqual(self.reader.poll(0, Target(7, 2)), ("waiting", None))

    def test_slot_isolation(self):
        self.reader.poll(0, 7)
        self.reader.poll(1, 8)
        self.publish(0, Target(7), (ticks() - 500) & 0xFFFFFFFF)
        self.publish(1, Target(8), ticks())
        self.assertEqual(self.reader.poll(0, 7), ("stale", None))
        self.assertEqual(self.reader.poll(1, 8)[0], "ready")
        self.publish(0, Target(7), ticks(), 3)
        self.assertEqual(self.reader.poll(0, 7), ("unsupported", None))
        self.assertEqual(self.reader.poll(1, 8), ("unchanged", None))

    def test_all_slots_can_request_independently(self):
        for i in range(CHANNELS):
            self.reader.poll(i, Target(i + 1, i))
        self.reader.poll(3, None)
        for i in range(CHANNELS):
            slot = SLOT.unpack_from(self.buffer, HEADER.size + i * SLOT.size)
            self.assertEqual(slot[1], 0 if i == 3 else i + 1)
        self.assertRaises(IndexError, self.reader.poll, CHANNELS, 1)
