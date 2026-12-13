"""The pick report of a dataset through the bridge, with no QGIS.

    python tests/pick_test.py <catalogue root> <dataset> [--at <longitude> <latitude>]
                              [--tolerance <metres>] [--json] [--version 2.0.0]

Picks at the point (the middle of the dataset when none is given) and prints what is there. It
fails when the point has neither a feature nor a grid value. The catalogue root is a directory
with FC/ and PC/ (OpenS100's ProgramData), used for a product the plugin has no catalogues of;
"-" for none.
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin"))

from opens100_qgis import catalogues  # noqa: E402
from opens100_qgis.bridge import View  # noqa: E402
from opens100_qgis.report import feature_rows, position_text  # noqa: E402

RADIUS = 6378137.0


def to_mercator(longitude, latitude):
    """Degrees to EPSG:3857."""
    return (math.radians(longitude) * RADIUS,
            math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2)) * RADIUS)


def print_rows(rows, depth):
    for name, value, _, carried in rows:
        print("%s%s: %s" % ("  " * depth, name, value))
        print_rows(carried, depth + 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("dataset")
    parser.add_argument("--at", nargs=2, type=float, metavar=("LONGITUDE", "LATITUDE"))
    parser.add_argument("--tolerance", type=float, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--version", default="")
    arguments = parser.parse_args()

    product = catalogues.product_of(arguments.dataset)
    chosen = catalogues.choose(arguments.dataset, product, "" if arguments.root == "-" else arguments.root, arguments.version)
    if chosen is None:
        sys.exit("there are no catalogues of S-%s" % product)
    view = View()
    view.add_catalogue(chosen.features, chosen.portrayal)
    view.add_dataset(arguments.dataset)
    xmin, ymin, xmax, ymax = view.extent()
    # A grid gives its values where it was drawn.
    view.render_bytes((xmin, ymin, xmax, ymax), 400, max(1, int(400 * (ymax - ymin) / (xmax - xmin))))

    x, y = to_mercator(*arguments.at) if arguments.at else ((xmin + xmax) / 2, (ymin + ymax) / 2)
    tolerance = arguments.tolerance if arguments.tolerance is not None else (xmax - xmin) / 200
    report = view.pick(x, y, tolerance)
    if arguments.json:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        print(position_text(report))
        for feature in report["features"]:
            name, about, code, rows = feature_rows(feature)
            print("%s [%s] %s" % (name, code, about))
            print_rows(rows, 1)
        for coverage in report["coverages"]:
            print("%s %s, %s" % (coverage["product"], coverage["title"], coverage["dataset"]))
            print_rows([(name, value, "", []) for name, value in coverage["rows"]], 1)
    print("%d features, %d grids" % (len(report["features"]), len(report["coverages"])))
    if not report["features"] and not report["coverages"]:
        sys.exit("nothing was picked")


if __name__ == "__main__":
    main()
