"""Draws a dataset as a layer of a QGIS map, with no window, as a PNG file.

Run with the Python of QGIS:

    "C:\\Program Files\\QGIS 4.0.0\\bin\\python-qgis.bat" tests/qgis_test.py <catalogue root> <dataset> <picture.png>
                                                          [--crs EPSG:4326] [--palette Night]

It goes the way the map canvas goes: the layer makes its renderer and a map job runs it. Then the
pick report tool is asked for the middle of the map, and the panel lists what it gives.
"""
import argparse
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin"))

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsMapRendererParallelJob,
    QgsMapSettings,
    QgsProject,
    QgsReadWriteContext,
)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QTreeWidget  # noqa: E402
from qgis.PyQt.QtXml import QDomDocument  # noqa: E402

from opens100_qgis import catalogues  # noqa: E402
from opens100_qgis.layer import S100Layer, S100LayerType  # noqa: E402
from opens100_qgis.pick import PickPanel, PickTool  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("dataset")
    parser.add_argument("picture")
    parser.add_argument("--crs", default="EPSG:3857")
    parser.add_argument("--palette", default="Day")
    parser.add_argument("--size", nargs=2, type=int, default=[1200, 800])
    parser.add_argument("--version", default="")
    arguments = parser.parse_args()

    # With the widgets of Qt: the panel of the pick report is one.
    application = QgsApplication([], True)
    application.initQgis()
    layer_type = S100LayerType()
    QgsApplication.pluginLayerRegistry().addPluginLayerType(layer_type)

    product = catalogues.product_of(arguments.dataset)
    root = "" if arguments.root == "-" else arguments.root
    chosen = catalogues.choose(arguments.dataset, product, root, arguments.version) if product else None
    if chosen is None:
        sys.exit("no catalogues of the product of %s (directory: %s)" % (arguments.dataset, root or "none"))
    print("catalogues: S-%s %s" % (product, (chosen.version + ", of the plugin") if chosen.bundled else "of " + root))
    layer = S100Layer(os.path.basename(arguments.dataset))
    layer.set_display("palette", arguments.palette)
    layer.open(arguments.dataset, chosen)
    if not layer.isValid():
        sys.exit("the layer is not valid")
    QgsProject.instance().addMapLayer(layer)

    crs = QgsCoordinateReferenceSystem(arguments.crs)
    settings = QgsMapSettings()
    settings.setDestinationCrs(crs)
    settings.setLayers([layer])
    settings.setOutputSize(QSize(*arguments.size))
    settings.setBackgroundColor(QColor("white") if arguments.palette == "Day" else QColor("black"))
    to_map = QgsCoordinateTransform(layer.crs(), crs, QgsProject.instance())
    settings.setExtent(to_map.transformBoundingBox(layer.extent()))

    job = QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    image = job.renderedImage()
    os.makedirs(os.path.dirname(os.path.abspath(arguments.picture)), exist_ok=True)
    if not image.save(arguments.picture):
        sys.exit("cannot write " + arguments.picture)

    # The layer is written in a project and read back.
    document = QDomDocument("test")
    element = document.createElement("maplayer")
    document.appendChild(element)
    layer.writeXml(element, document, QgsReadWriteContext())
    again = S100Layer()
    again.readXml(element, QgsReadWriteContext())

    # The pick report of the middle of the map, as a click there with the tool.
    canvas = QgsMapCanvas()
    canvas.resize(*arguments.size)
    canvas.setDestinationCrs(crs)
    canvas.setLayers([layer])
    canvas.setExtent(settings.visibleExtent())
    panel = PickPanel()
    warnings = []
    tool = PickTool(canvas, panel, warnings.append)
    reports = tool.reports(settings.visibleExtent().center())
    panel.show_reports(reports)
    tree = panel.findChild(QTreeWidget)
    listed = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]

    print("layer:    %s, valid %s, extent %s" % (layer.name(), layer.isValid(), layer.extent().toString(1)))
    print("map:      %s, scale 1:%d, extent %s" % (crs.authid(), settings.scale(), settings.visibleExtent().toString(4)))
    print("errors:   %s" % [error for error in job.errors()])
    print("read back: valid %s, palette %s" % (again.isValid(), again.display("palette")))
    print("picture:  %s" % arguments.picture)
    print("pick:     %s" % panel.findChild(QLabel).text())
    print("          %s" % listed)
    print("          warnings %s" % warnings)

    QgsProject.instance().removeAllMapLayers()
    del tool, panel, canvas, again, layer
    application.exitQgis()


if __name__ == "__main__":
    main()
