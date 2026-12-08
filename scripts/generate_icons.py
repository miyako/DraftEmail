#!/usr/bin/env python3
"""Produce the component icons from assets/icon-source.png (or the shape SVG)."""
import argparse
import base64
import json
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)


def normalize_raster(source):
    """Accept a 1024x1024 8-bit RGBA PNG and emit it with a single IDAT chunk."""
    if source[:8] != PNG_SIGNATURE:
        raise ValueError("icon source is not a PNG file")
    if struct.unpack(">IIBBBBB", source[16:29]) != (1024, 1024, 8, 6, 0, 0, 0):
        raise ValueError("icon source must be a non-interlaced 1024x1024 8-bit RGBA PNG")
    position = 8
    kinds = []
    header = b""
    compressed = b""
    while position < len(source):
        length = struct.unpack(">I", source[position:position + 4])[0]
        kind = source[position + 4:position + 8]
        payload = source[position + 8:position + 8 + length]
        checksum = struct.unpack(">I", source[position + 8 + length:position + 12 + length])[0]
        if checksum != zlib.crc32(kind + payload) & 0xffffffff:
            raise ValueError("icon source has a corrupt PNG chunk")
        kinds.append(kind)
        if kind == b"IHDR":
            header = payload
        elif kind == b"IDAT":
            compressed += payload
        position += length + 12
    if position != len(source):
        raise ValueError("icon source has trailing bytes")
    if not kinds or kinds[0] != b"IHDR" or kinds[-1] != b"IEND" or set(kinds[1:-1]) != {b"IDAT"}:
        raise ValueError("icon source must contain IHDR, one or more IDAT and IEND chunks")
    return (PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", compressed)
            + chunk(b"IEND", b""))


def inside_polygon(x, y, points):
    inside = False
    previous = points[-1]
    for current in points:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


def render(source):
    svg = ET.fromstring(source)
    if svg.attrib.get("viewBox") != "0 0 64 64":
        raise ValueError("icon renderer requires the 64x64 viewBox")
    shapes = []
    for element in svg:
        kind = element.tag.rsplit("}", 1)[-1]
        color = element.attrib["fill"]
        if len(color) != 7 or not color.startswith("#"):
            raise ValueError("icon fills must be six-digit hex colors")
        rgba = bytes.fromhex(color[1:]) + b"\xff"
        if kind == "rect":
            data = tuple(float(element.attrib[key]) for key in ("x", "y", "width", "height"))
        elif kind == "polygon":
            data = [tuple(float(c) for c in p.split(",")) for p in element.attrib["points"].split()]
        else:
            raise ValueError("unsupported SVG element: " + kind)
        shapes.append((kind, data, rgba))
    rows = bytearray()
    for py in range(1024):
        rows.append(0)
        y = (py + 0.5) / 16
        for px in range(1024):
            x = (px + 0.5) / 16
            color = b"\0\0\0\0"
            for kind, data, rgba in shapes:
                if kind == "rect":
                    left, top, width, height = data
                    hit = left <= x < left + width and top <= y < top + height
                else:
                    hit = inside_polygon(x, y, data)
                if hit:
                    color = rgba
            rows.extend(color)
    return (PNG_SIGNATURE
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1024, 1024, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
            + chunk(b"IEND", b""))


def load_source(root):
    """The raster artwork wins; the rectangle/polygon SVG stays as a fallback."""
    raster = root / "assets" / "icon-source.png"
    if raster.is_file():
        return normalize_raster(raster.read_bytes())
    vector = root / "assets" / "icon-source.svg"
    if vector.is_file():
        return render(vector.read_bytes())
    raise ValueError("icon source is missing: assets/icon-source.png or assets/icon-source.svg")


def generate(root, check=False):
    root = Path(root)
    config = json.loads((root / "template.json").read_text())
    directory = root / "component" / config["repository"] / "Resources"
    png = load_source(root)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="64" height="64" viewport-fill-opacity="0">\n'
           '  <image x="0" y="0" width="64" height="64" xlink:href="data:image/png;base64,'
           + base64.b64encode(png).decode("ascii") + '"/>\n</svg>\n').encode("ascii")
    for name, content in (("logo.png", png), ("logo.svg", svg)):
        path = directory / name
        if check:
            if not path.is_file() or path.read_bytes() != content:
                raise ValueError("icon is missing or stale: " + str(path))
        else:
            directory.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        generate(args.root, args.check)
    except (ValueError, OSError, ET.ParseError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
