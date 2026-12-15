"""Draws a dataset in the vector mode as layers of a QGIS map, with no window, as a PNG file.

Run with the Python of QGIS:

    "C:\\Program Files\\QGIS 4.0.0\\bin\\python-qgis.bat" tests/vector_test.py <catalogue root> <dataset> <picture.png>
                                                          [--raster <picture.png>] [--rotation 30] [--version 2.0.0]

The drawing instructions are asked of the bridge, the layers are made (opens100_qgis.vector)
and a map job draws them. --raster draws the same range in the raster mode, to compare. It
fails when a layer is missing, has no rows, or the picture is all of the background.
"""
import argparse
import collections
import os
import sys

# Not the offscreen platform of Qt: it has no fonts, and the texts would be drawn as boxes.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin"))

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsMapRendererParallelJob,
    QgsMapSettings,
    QgsProject,
    QgsRenderContext,
)
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

from opens100_qgis import catalogues, vector  # noqa: E402
from opens100_qgis.bridge import View  # noqa: E402
from opens100_qgis.layer import S100Layer, S100LayerType  # noqa: E402

BACKGROUND = QColor(255, 255, 255)


def draw(layers, extent, size, picture, rotation=0.0):
    """The layers (the first over the others) drawn on a picture; how much of it is not the background."""
    settings = QgsMapSettings()
    settings.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    settings.setLayers(layers)
    settings.setExtent(extent)
    settings.setRotation(rotation)
    settings.setOutputSize(QSize(*size))
    settings.setBackgroundColor(BACKGROUND)
    # As the map canvas: the expressions of the layers know the scale and the rotation of the map.
    context = QgsExpressionContext()
    context.appendScope(QgsExpressionContextUtils.globalScope())
    context.appendScope(QgsExpressionContextUtils.projectScope(QgsProject.instance()))
    context.appendScope(QgsExpressionContextUtils.mapSettingsScope(settings))
    settings.setExpressionContext(context)
    job = QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    image = job.renderedImage()
    image.save(picture)
    covered = sum(1 for y in range(0, image.height(), 4) for x in range(0, image.width(), 4)
                  if image.pixelColor(x, y) != BACKGROUND)
    return 100.0 * covered / ((image.height() // 4) * (image.width() // 4))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("dataset")
    parser.add_argument("picture")
    parser.add_argument("--raster", default="")
    parser.add_argument("--rotation", type=float, default=0.0)
    parser.add_argument("--size", nargs=2, type=int, default=[1200, 800])
    parser.add_argument("--version", default="")
    arguments = parser.parse_args()

    application = QgsApplication([], True)
    application.initQgis()

    product = catalogues.product_of(arguments.dataset)
    root = "" if arguments.root == "-" else arguments.root
    chosen = catalogues.choose(arguments.dataset, product, root, arguments.version) if product else None
    if chosen is None:
        sys.exit("no catalogues of the product of %s (directory: %s)" % (arguments.dataset, root or "none"))

    view = View()
    view.add_catalogue(chosen.features, chosen.portrayal)
    view.add_dataset(arguments.dataset)
    instructions = view.instructions(vector.dataset_name(arguments.dataset))
    view.close()
    kinds = collections.Counter(item["instruction"].get("type") for item in instructions)
    print("instructions: %d (%s)" % (len(instructions), ", ".join("%s %d" % pair for pair in sorted(kinds.items()))))

    layers, skipped = vector.build("test", instructions, chosen.portrayal)
    failed = []
    made = {layer.customProperty("opens100/vector"): layer for layer in layers}
    for kind, title in (("area", "area"), ("line", "line"), ("point", "point"), ("text", "text")):
        layer = made.get(kind)
        rows = layer.featureCount() if layer is not None else 0
        symbols = len(layer.renderer().symbols(QgsRenderContext())) if layer is not None and kind != "text" else 0
        print("%-6s %5d rows%s" % (title, rows, ", %d symbols" % symbols if symbols else ""))
        if kinds.get(kind) and not rows:
            failed.append("no rows of the %s instructions" % title)
    for what, count in sorted(skipped.items()):
        print("not drawn yet: %s (%d)" % (what, count))

    project = QgsProject.instance()
    for layer in layers:
        project.addMapLayer(layer, False)
    extent = layers[0].extent()
    for layer in layers[1:]:
        extent.combineExtentWith(layer.extent())
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                       QgsCoordinateReferenceSystem("EPSG:3857"), project)
    extent = transform.transformBoundingBox(extent)
    extent.scale(1.05)

    covered = draw(list(reversed(layers)), extent, arguments.size, arguments.picture, arguments.rotation)
    print("picture: %s, %.1f %% is not the background" % (arguments.picture, covered))
    if covered < 1.0:
        failed.append("the picture is all of the background")

    if arguments.raster:
        layer_type = S100LayerType()
        QgsApplication.pluginLayerRegistry().addPluginLayerType(layer_type)
        raster = S100Layer("raster")
        raster.open(arguments.dataset, chosen)
        project.addMapLayer(raster, False)
        covered = draw([raster], extent, arguments.size, arguments.raster, arguments.rotation)
        print("raster:  %s, %.1f %% is not the background" % (arguments.raster, covered))

    project.removeAllMapLayers()
    for reason in failed:
        print("FAILED: " + reason)
    print("FAILED" if failed else "PASSED")
    # The application is not ended with exitQgis(): the bridge is still loaded.
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
