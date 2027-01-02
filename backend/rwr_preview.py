"""Local material discovery and offline instrument calibration."""

import argparse
import html
import json
import math
import struct
from pathlib import Path


def sheet(path, width, height):
    """Read the alpha plane of a local uncompressed 32-bit TGA in display order."""
    data = path.read_bytes()
    if data[1:3] != bytes([0, 2]) or struct.unpack_from("<HHB", data, 12) != (
        width,
        height,
        32,
    ):
        raise ValueError(f"Expected {width}x{height} BGRA TGA at {path}")
    start = 18 + data[0]
    alpha = data[start + 3 : start + width * height * 4 : 4]
    rows = [alpha[i : i + width] for i in range(0, len(alpha), width)]
    if not data[17] & 32:
        rows.reverse()
    if data[17] & 16:
        rows = [row[::-1] for row in rows]
    return b"".join(rows)


def glyph(draw, cfg):
    """Group triangle-list quads by the cells containing their UV centers."""
    stride = draw["stride"]
    offset = cfg["uv_offset"]
    order = draw["order"]
    if (
        draw["topology"] != 4
        or stride != cfg["stride"]
        or not 0 <= offset <= stride - 8
        or len(order) % 6
    ):
        raise ValueError("Check topology, stride and UV offset")
    vertices = bytes.fromhex(draw["vertices"])
    cols, rows = cfg["grid"]
    cells = []
    for start in range(0, len(order), 6):
        points = {
            struct.unpack_from("<2f", vertices, i * stride + offset)
            for i in order[start : start + 6]
        }
        if len(points) != 4 or any(not 0 <= v <= 1 for point in points for v in point):
            raise ValueError("Expected four normalized UV corners per glyph")
        u, v = (sum(axis) / 4 for axis in zip(*points))
        cells.append(
            str(min(int(u * cols), cols - 1) + cols * min(int(v * rows), rows - 1))
        )
    return draw["sheet"] + "/" + ",".join(cells)


def project(draws, cfg):
    """Solve the two-axis least-squares projection and validate the reticle.

    Args:
        draws: Ordered JSON geometry records from one frame.
        cfg: Aircraft-specific atlas, matrix and reticle calibration.
    Returns:
        Glyph keys and scope coordinates with positive y down.
    Raises:
        ValueError: Missing references, incompatible geometry or unstable basis.
    """
    keys = [glyph(d, cfg) for d in draws]
    count = cfg["reference_count"]
    if not 1 <= count <= len(keys) or any(
        k not in cfg["references"] for k in keys[-count:]
    ):
        raise ValueError("Missing trailing reticle marks")
    matrices = [
        struct.unpack_from("<16f", bytes.fromhex(d["constants"])) for d in draws
    ]

    def vector(matrix, field):
        return tuple(matrix[i] for i in cfg[field])

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    x = vector(matrices[0], "axis_x")
    y = vector(matrices[0], "axis_y")
    xx, xy, yy = dot(x, x), dot(x, y), dot(y, y)
    det = xx * yy - xy * xy
    if not det > 1e-4 * (xx + yy) ** 2:
        raise ValueError("Unstable instrument basis")
    origin = vector(matrices[-1], "translation")
    coords = []
    for matrix in matrices:
        delta = [a - b for a, b in zip(vector(matrix, "translation"), origin)]
        dx, dy = dot(delta, x), dot(delta, y)
        coords.append(((dx * yy - dy * xy) / det, (dy * xx - dx * xy) / det))
    cx, cy = (sum(axis) / count for axis in zip(*coords[-count:]))
    scale = cfg["scale"]
    points = [
        (key, (a - cx) * scale, (cy - b) * scale) for key, (a, b) in zip(keys, coords)
    ]
    if any(not math.isfinite(math.hypot(a, b)) for _, a, b in points):
        raise ValueError("Nonfinite position")
    if any(
        abs(math.hypot(a, b) - cfg["reference_radius"]) > cfg["tolerance"]
        for _, a, b in points[-count:]
    ):
        raise ValueError("Reticle radius mismatch")
    return points[:-count]


def render(points, labels):
    """Render one local SVG scope, keeping unrecognized cell IDs visible."""
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-125 -125 250 250" width="750" height="750">',
        '<rect x="-125" y="-125" width="250" height="250" fill="#061009"/>',
        '<g fill="none" stroke="#79ba67" stroke-width=".6"><circle r="100"/><circle r="50"/><path d="M-100 0H100M0 -100V100"/></g>',
    ]
    shapes = {
        "diamond": '<path d="M0 -14L14 0L0 14L-14 0Z"/>',
        "square": '<rect x="-7" y="-7" width="14" height="14"/>',
        "circle": '<circle r="9.9"/>',
        "caret": '<path d="M-4 -8L0 -10L4 -8"/>',
    }
    for key, x, y in points:
        label = labels.get(key, key)
        symbol = (
            shapes.get(label)
            or f'<text fill="#9aff68" stroke="none" font-size="8" text-anchor="middle" y="3">{html.escape(label)}</text>'
        )
        parts.append(
            f'<g transform="translate({x:.3f} {y:.3f})" fill="none" stroke="#9aff68">{symbol}</g>'
        )
    return "".join(parts) + "</svg>"


def main():
    """Collect local metadata, save one matched frame or replay a JSON frame."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("discover", "capture", "preview"))
    parser.add_argument("--pid", type=int)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--frame", type=Path, default=Path("frame.json"))
    parser.add_argument("--svg", type=Path, default=Path("scope.svg"))
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text("utf-8-sig")) if args.config else {}
    if args.action == "preview":
        frame = json.loads(args.frame.read_text("utf-8"))
        if frame["skipped"] or frame["dropped"] or frame["pending"]:
            parser.error("Incomplete frame. Narrow the filters and retry.")
        points = project(frame["geometry"], cfg)
        args.svg.write_text(render(points, cfg.get("labels", {})), "utf8")
        print(json.dumps(points))
        return
    if not args.pid:
        parser.error("Provide --pid for live sampling")
    from .rwr import Profile, alpha_signature, sample

    options = cfg.get("profile", {})
    refs = []
    if args.action == "capture":
        width, height = options.get("width", 512), options.get("height", 512)
        for role, name in cfg["sheets"].items():
            refs.append(
                (
                    role,
                    alpha_signature(
                        sheet(args.root / name, width, height), width, height
                    ),
                )
            )
        if not refs:
            parser.error("Provide at least one sheet")
    report = sample(
        args.pid, Profile(tuple(refs), filter_discovery=bool(options), **options)
    )
    args.frame.write_text(json.dumps(report, default=bytes.hex, indent=2), "utf8")
    print({k: v for k, v in report.items() if isinstance(v, int)})
    print("Draw records", len(report["geometry"]))
    for row in sorted(report["candidates"], key=lambda r: -r["hits"]):
        print(*row.values())


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        RuntimeError,
        KeyError,
        ValueError,
        struct.error,
        IndexError,
    ) as error:
        raise SystemExit(str(error)) from error
