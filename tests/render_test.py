"""Draws a dataset through the bridge with no QGIS, as a PNG file.

    python tests/render_test.py <catalogue root> <dataset> <picture.png> [--palette Night]
                                [--size 1200 800] [--context SafetyContour=10]... [--version 2.0.0]

The catalogue root is a directory with FC/ and PC/ (OpenS100's ProgramData), used for a product
the plugin has no catalogues of; "-" for none. --version asks for a version of the plugin's.
"""
import argparse
import os
import struct
import sys
import time
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin"))

from opens100_qgis import catalogues  # noqa: E402
from opens100_qgis.bridge import View  # noqa: E402


def write_png(path, pixels, width, height, background=(255, 255, 255)):
    """Premultiplied blue, green, red, alpha over a background colour, as an RGB PNG."""
    rows = bytearray()
    for y in range(height):
        row = pixels[y * width * 4:(y + 1) * width * 4]
        blue, green, red, alpha = row[0::4], row[1::4], row[2::4], row[3::4]
        line = bytearray(width * 3)
        for channel, source, under in ((0, red, background[0]), (1, green, background[1]), (2, blue, background[2])):
            line[channel::3] = bytes(min(255, s + under * (255 - a) // 255) for s, a in zip(source, alpha))
        rows += b"\x00" + line

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    with open(path, "wb") as file:
        file.write(b"\x89PNG\r\n\x1a\n")
        file.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        file.write(chunk(b"IDAT", zlib.compress(bytes(rows), 6)))
        file.write(chunk(b"IEND", b""))


def fit(extent, width, height):
    """The range widened one way to the shape of the picture."""
    xmin, ymin, xmax, ymax = extent
    if (xmax - xmin) * height > (ymax - ymin) * width:
        grow = ((xmax - xmin) * height / width - (ymax - ymin)) / 2
        return xmin, ymin - grow, xmax, ymax + grow
    grow = ((ymax - ymin) * width / height - (xmax - xmin)) / 2
    return xmin - grow, ymin, xmax + grow, ymax


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("dataset")
    parser.add_argument("picture")
    parser.add_argument("--palette", default="Day")
    parser.add_argument("--size", nargs=2, type=int, default=[1200, 800])
    parser.add_argument("--context", action="append", default=[])
    parser.add_argument("--version", default="")
    arguments = parser.parse_args()
    width, height = arguments.size

    product = catalogues.product_of(arguments.dataset)
    root = "" if arguments.root == "-" else arguments.root
    chosen = catalogues.choose(arguments.dataset, product, root, arguments.version) if product else None
    if chosen is None:
        sys.exit("no catalogues of the product of %s (directory: %s)" % (arguments.dataset, root or "none"))
    print("catalogues: S-%s %s" % (product, (chosen.version + ", of the plugin") if chosen.bundled else "of " + root))

    started = time.perf_counter()
    view = View()
    view.add_catalogue(chosen.features, chosen.portrayal)
    view.set_display("palette", arguments.palette)
    for item in arguments.context:
        name, value = item.split("=", 1)
        view.set_context(name, value)
    view.add_dataset(arguments.dataset)
    opened = time.perf_counter()

    extent = fit(view.extent(), width, height)
    pixels, scale = view.render_bytes(extent, width, height)
    drawn = time.perf_counter()

    os.makedirs(os.path.dirname(os.path.abspath(arguments.picture)), exist_ok=True)
    background = (255, 255, 255) if arguments.palette == "Day" else (0, 0, 0)
    write_png(arguments.picture, pixels, width, height, background)
    covered = sum(1 for alpha in pixels[3::4] if alpha) * 100.0 / (width * height)
    print("product:  S-%s" % product)
    print("extent:   %.1f %.1f %.1f %.1f (EPSG:3857)" % extent)
    print("scale:    1:%d" % scale)
    print("covered:  %.1f %% of the pixels" % covered)
    print("opened in %.0f ms, drawn in %.0f ms" % ((opened - started) * 1000, (drawn - opened) * 1000))
    print("context:  %s" % view.context())
    print("picture:  %s" % arguments.picture)
    view.close()
    if covered == 0:
        sys.exit("nothing was drawn")


if __name__ == "__main__":
    main()
