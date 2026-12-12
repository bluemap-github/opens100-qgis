"""Takes the pictures of the README in the QGIS window. Run by QGIS itself:

    $env:QGIS_PLUGINPATH = "<repository>\\plugin"
    $env:OPENS100_TDS = "<the Australian test datasets of S-101, S-102 and S-111: AUS_TDS>"
    & "C:\\Program Files\\QGIS 4.0.0\\bin\\qgis.bat" --lang en --nologo --noversioncheck --profiles-path <an empty directory> --code docs\\pictures.py

The pictures are written to docs/images, next to this file; QGIS is closed at the end.
The datasets are the test datasets of the Australian Hydrographic Office for the S-100 sea
trials (Port Phillip Heads, "The Rip").
"""
import glob
import os
import traceback

import qgis.utils
from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QApplication, QDockWidget
from qgis.utils import iface

HERE = os.path.dirname(os.path.abspath(os.environ.get("OPENS100_PICTURES_SCRIPT", "docs/pictures.py")))
OUT = os.path.join(HERE, "images")
TDS = os.environ["OPENS100_TDS"]
NAME = "opens100_qgis"

# The place of the pictures (EPSG:3857) and the scale.
CENTRE = tuple(float(v) for v in os.environ.get("OPENS100_CENTRE", "16101500,-4621500").split(","))
SCALE = float(os.environ.get("OPENS100_SCALE", "30000"))


def first(pattern):
    found = sorted(glob.glob(os.path.join(TDS, pattern), recursive=True))
    if not found:
        raise RuntimeError("no dataset %s under %s" % (pattern, TDS))
    return found[0]


def settle():
    canvas = iface.mapCanvas()
    for _ in range(3):
        QApplication.processEvents()
        canvas.waitWhileRendering()
    QApplication.processEvents()


def picture(name, widget=None):
    settle()
    iface.messageBar().clearWidgets()   # the notes QGIS shows when it starts with a new profile
    settle()
    (widget or iface.mainWindow()).grab().save(os.path.join(OUT, name + ".png"))


def look(scale=None, centre=None):
    settle()   # a layer that was added moves the map when it is the first
    canvas = iface.mapCanvas()
    canvas.zoomScale(scale or SCALE)
    canvas.setCenter(QgsPointXY(*(centre or CENTRE)))
    canvas.refresh()


def run():
    os.makedirs(OUT, exist_ok=True)
    window = iface.mainWindow()
    window.showNormal()
    window.resize(1280, 800)
    for dock in window.findChildren(QDockWidget):
        if dock.objectName() not in ("Layers",):
            dock.hide()
    qgis.utils.updateAvailablePlugins()
    qgis.utils.loadPlugin(NAME)
    qgis.utils.startPlugin(NAME)
    plugin = qgis.utils.plugins[NAME]
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))

    def add(pattern, name):
        layer = plugin.make_layer(first(pattern), "")
        layer.setName(name)
        project.addMapLayer(layer)
        return layer

    chart = add("AUS_S-101/**/101AU005RIP01.000", "S-101 101AU005RIP01")
    iface.messageBar().clearWidgets()
    if os.environ.get("OPENS100_EXPLORE"):
        iface.setActiveLayer(chart)
        iface.zoomToActiveLayer()
        picture("explore")
        for pattern in ("AUS_S-102/**/5M102AU006RIP01/**/*.H5", "AUS_S-111/**/2026/**/111AU00_TheRip_20260101_20260110.h5"):
            layer = plugin.make_layer(first(pattern), "")
            print(pattern, layer.extent().toString(0))
        print("chart", chart.extent().toString(0))
        return

    look()
    picture("s101-day")

    project.setBackgroundColor(QColor(0, 0, 0))
    chart.set_display("palette", "Night")
    picture("s101-night")
    chart.set_display("palette", "Day")
    project.setBackgroundColor(QColor(255, 255, 255))

    currents = add("AUS_S-111/**/2026/**/111AU00_TheRip_20260101_20260110.h5", "S-111 surface currents")
    look()
    picture("s111-over-s101")
    project.layerTreeRoot().findLayer(currents.id()).setItemVisibilityChecked(False)

    depths = add("AUS_S-102/**/5M102AU006RIP01/**/*.H5", "S-102 bathymetric surface")
    depths.setOpacity(0.75)
    look()
    picture("s102-over-s101")
    project.layerTreeRoot().findLayer(depths.id()).setItemVisibilityChecked(False)

    from opens100_qgis.properties import S100LayerProperties
    dialog = S100LayerProperties(chart, window, iface.mapCanvas())
    dialog.show()
    for row, name in ((2, "properties-display"), (3, "properties-context")):
        dialog.pages.setCurrentRow(row)
        QApplication.processEvents()
        picture(name, dialog)
    dialog.close()


def main():
    try:
        run()
        print("pictures: done")
    except Exception:
        traceback.print_exc()
        with open(os.path.join(HERE, "pictures-error.txt"), "w") as file:
            file.write(traceback.format_exc())
    QgsProject.instance().setDirty(False)
    QTimer.singleShot(200, lambda: os._exit(0))


QTimer.singleShot(1500, main)
