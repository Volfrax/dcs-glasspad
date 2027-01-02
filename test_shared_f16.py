"""Offline regression for the combined F-16C host and shared provider."""

import math
import struct
import unittest
from unittest.mock import patch

from aircraft.f16c import rwr


def draw(role, cells, x, y):
    """Build a live indexed draw with translated camera and UV centers."""
    matrix = [0.0] * 16
    matrix[2] = matrix[5] = 1
    matrix[3], matrix[7] = 1 + x / 2750, 2 + y / 2750
    vertices = bytearray()
    order = []
    for i, cell in enumerate(cells):
        u, v = cell if isinstance(cell, tuple) else ((cell % 7 + .5)/7, (cell // 7 + .5)/7)
        for a, b in ((-1,-1), (1,-1), (1,1), (-1,1)):
            vertices.extend(struct.pack("<12x2f", u + a*.02, v + b*.02))
        order.extend(i*4+j for j in (0,1,2,0,2,3))
    return dict(sheet=role, instances=1, topology=4, stride=20,
                vertices=bytes(vertices), order=tuple(order),
                constants=struct.pack("<16f", *matrix))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.arms = [draw("marks", [18], x, y)
                     for x,y in ((17.38,0),(-17.38,0),(0,17.38),(0,-17.38))]

    def test_live(self):
        geometry = [draw("text", [4,9], 30,40), draw("text", [4,9], -30,-40),
                    draw("marks", [4], 30,49),
                    *(draw("marks", [tuple(uv)], 30,40)
                      for uv in rwr.CONFIG["outlines"].values()), *self.arms]
        with patch("backend.rwr.sample", return_value=dict(geometry=geometry)) as sample:
            snapshot, count = rwr.capture(100, "profile")
            sample.assert_called_once_with(100, "profile")
        self.assertEqual(count, len(geometry))
        state = dict(rwrSource="hmd", rwr=["16", "16"])
        rwr.apply(state, snapshot)
        a, b = state["contacts"]
        self.assertTrue(a["primary"])
        self.assertFalse(b["primary"])
        self.assertAlmostEqual(a["caret"], 9, places=2)
        self.assertAlmostEqual(a["az"], math.atan2(30,40), places=4)
        self.assertAlmostEqual(a["radius"], 50, places=2)
        self.assertEqual([d["kind"] for d in snapshot.overlays], list(rwr.CONFIG["outlines"]))

    def test_atlas_and_duplicate_emitters(self):
        for cell, char in enumerate(" -/0123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            self.assertEqual(rwr.decode_label(f"text/{cell}"), char.strip() or None)
        self.assertIsNone(rwr.decode_label("text/4,40"))
        self.assertIsNone(rwr.decode_label("marks/4"))
        draws = [draw("text", cells, x, 40) for x, cells in enumerate(
            ([4,4], [4,4], [18,6], [8,3], [4,8], [4,9], [5,12], [6,3], [4,4]))]
        state = dict(rwrSource="hmd", rwr=["11","11","E3","50","15","16","29","30"])
        rwr.apply(state, rwr.decode(dict(geometry=draws + self.arms)))
        self.assertEqual([track["code"] for track in state["contacts"]], state["rwr"])

    def test_numeric_and_mixed_labels(self):
        """Exercise all numeric draws up to the four-quad capture limit."""
        alphabet = " -/0123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        labels = [str(n).zfill(width) for width in range(1, 5) for n in range(10**width)]
        labels.extend(["SA5", "SA6", "SA-5", "SA-6", "E3", "S", "L", "5", "5", "6"])
        for start in range(0, len(labels), 16):
            batch = labels[start:start + 16]
            draws = [draw("text", [alphabet.index(c) for c in code], x, 40)
                     for x, code in enumerate(batch)]
            state = dict(rwrSource="hmd", rwr=batch[::-1])
            rwr.apply(state, rwr.decode(dict(geometry=draws + self.arms)))
            self.assertEqual([track["code"] for track in state["contacts"]], batch)

    def test_blink_and_loss(self):
        self.assertIsInstance(rwr.decode(dict(geometry=self.arms)), rwr.Snapshot)
        self.assertIsNone(rwr.decode(dict(geometry=self.arms[:-1])))
        self.assertIsNone(rwr.decode(dict(geometry=self.arms, recorded=5)))
        self.assertIsNone(rwr.decode(dict(geometry=self.arms, skipped=1)))


class LauncherTests(unittest.TestCase):
    def test_worker_uses_selected_factory(self):
        """Exercise the actual server thread without opening a network port."""
        from backend import gui
        from unittest.mock import AsyncMock, Mock

        settings = Mock(host="127.0.0.1", port=8130)
        controller = gui.ServerController(settings=settings, active_aircraft="f16c")
        self.assertIs(controller.app_factory, gui.create_app)
        controller.app_factory = Mock()
        with patch.object(gui.uvicorn, "Config"), patch.object(gui.uvicorn, "Server") as server:
            server.return_value.serve = AsyncMock()
            controller.start()
            controller._thread.join(3)
            self.assertIsNone(controller.last_error)
            controller.app_factory.assert_called_once_with(settings, active_aircraft="f16c")
            server.return_value.serve.assert_awaited_once()


class SensorRightsTests(unittest.TestCase):
    def test_live_source_without_external_log(self):
        for source in ("hmd", "empty", "unavailable"):
            self.assertTrue(rwr.needs_geometry(dict(rwrSource=source)))
        for source in ("restricted", "tws", None):
            state = dict(rwrSource=source)
            self.assertFalse(rwr.needs_geometry(state))
            rwr.apply(state, rwr.Snapshot())
            self.assertNotIn("rwrGeometry", state)
