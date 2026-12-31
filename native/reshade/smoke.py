"""Run from the repository root with python -m native.reshade.smoke."""

import subprocess
import time

from backend.reshade import InstrumentSource, Unavailable
from backend.reshade_manager import PAYLOAD


def select(rows):
    ids = []
    for name in names:
        matches = [r[0] for r in rows if r[-1] == name and r[3] < 5]
        if len(matches) != 1:
            return None
        ids.extend(matches)
    return ids


def validate(images):
    return all(
        im[8, 8, :3].argmax() == channel and im[8, 8, channel] > 100
        for im, channel in zip(images, [2, 1, 0])
    )


if __name__ == "__main__":
    with subprocess.Popen(
        [str(PAYLOAD / "InstrumentTest.exe"), "named", "8500"], cwd=PAYLOAD
    ) as proc:
        deadline = time.monotonic() + 6
        while True:
            try:
                source = InstrumentSource(proc.pid, select, validate)
                break
            except (OSError, Unavailable):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        try:
            for count in (1, 2, 3):
                names = ["Left", "Right", "Aux"][:count]
                frames = 0
                while frames < 5:
                    if time.monotonic() > deadline:
                        raise RuntimeError(
                            f"Timed out with {count} slots, {source.reader.catalog()[1]}"
                        )
                    time.sleep(0.03)
                    try:
                        tiles = source.poll_png()
                    except Unavailable:
                        continue
                    if tiles is not None:
                        assert len(tiles) == count and all(
                            b[1:4] == b"PNG" for b in tiles
                        )
                        frames += 1
                print(count, "slots OK")
        finally:
            source.close()
