"""CPU-only regressions for capture layout and acknowledged USB images."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from aircraft.f16c import display
from backend.ipad_usb import AcknowledgedStream, UsbLink
from backend.vdd_manager import MonitorInfo


class InstrumentTests(unittest.TestCase):
    def test_preserves_primary(self):
        main = MonitorInfo("primary", 0, 0, 2560, 1600, True, False)
        for height in (480, 512):
            strip = MonitorInfo("virtual", 0, 1600, 2560, height, False, True)
            cfg = display.plan([main, strip])
            self.assertEqual(cfg["canvas"], [2560, 1600 + height])
            self.assertEqual(cfg["strip"], [0, 1600])
            self.assertEqual(cfg["tile"], height)
            self.assertEqual((cfg["width"], cfg["height"]), (2560, 1600))

    def test_single_tile_change(self):
        before = bytearray(48)
        after = before.copy()
        after[18] = 127
        self.assertEqual(display.tile_changes(before, after), (False, True, False))

    def test_guarded_capture(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy is supplied by windows-capture")
        cap = Mock()
        cfg = dict(strip=[0, 1600], tile=4)
        with patch.object(display.ctypes, "windll", create=True):
            stream = display.VirtualStrip(cap, 1, 2, cfg, 30)
            try:
                # A single covered row must never enter the captured image.
                stream.clear = lambda rect: rect.y > 1600
                cap.capture_rect_bgra.return_value = (bytes([1])*16 + bytes([2])*16 + bytes([3])*16)*3
                _, pixels = stream.read(None)
                tiles = np.frombuffer(pixels, np.uint8).reshape(3, 4, 16)
                self.assertTrue((tiles[:, 0] == 0).all())
                for index in range(3):
                    self.assertTrue((tiles[index, 1:] == index + 1).all())

                # Another window appears between the two ownership checks.
                with patch.object(display, "WindowStrip") as factory:
                    fallback = factory.return_value
                    fallback.read.return_value = (1, b"window")
                    fallback.closed = False
                    stream.clear = Mock(side_effect=[True, True, False])
                    self.assertEqual(stream.read(pixels), (1, b"window"))
                    stream.clear = lambda rect: rect.y > 1600
                    self.assertEqual(stream.read(None)[1], pixels)
                    fallback.close.assert_called_once()
            finally:
                stream.close()


class UsbTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_acknowledged_images_count(self):
        link = UsbLink(8130)
        ws = SimpleNamespace(send_bytes=AsyncMock(), receive_text=AsyncMock(return_value="next"))
        stream = AcknowledgedStream(ws, link)
        await stream.receive_text()
        stream.changed_tiles = (True, False, True)
        await stream.send_bytes(b"image")
        self.assertEqual(link.frames, 0)
        await stream.receive_text()
        await stream.receive_text()
        self.assertEqual(link.frames, 1)
        self.assertEqual(link.tile_frames, [1, 0, 1])
        self.assertEqual(link.video_requests, 3)


if __name__ == "__main__":
    unittest.main()
