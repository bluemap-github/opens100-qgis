"""The plugin in the QGIS window: the menu, adding a dataset, the pick report, zooming, the palette, a project.

It is run by QGIS itself (--code), with the plugin directory in QGIS_PLUGINPATH:

    $env:QGIS_PLUGINPATH = "<repository>\\plugin"
    $env:OPENS100_GUI_ROOT = "<OpenS100>\\ProgramData"
    $env:OPENS100_GUI_DATASET = "<OpenS100>\\SampleData\\101KR005X01NE.000"
    $env:OPENS100_GUI_OUT = "tests\\out\\gui"
    & "C:\\Program Files\\QGIS 4.0.0\\bin\\qgis.bat" --nologo --noversioncheck --profiles-path <an empty directory> --code tests\\gui_test.py

The file dialogs are answered by the test; everything else is the code the menu runs. It writes
pictures of the window and log.txt into OPENS100_GUI_OUT, then closes QGIS. The last line of the
log is "PASSED" or "FAILED".
"""
import os
import sys
import time
import traceback

import qgis.utils
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject
from qgis.PyQt.QtCore import QPoint, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QToolButton, QTreeWidget
from qgis.utils import iface

sys.path.insert(0, os.environ["QGIS_PLUGINPATH"])
from opens100_qgis import catalogues, vector  # noqa: E402

ROOT = os.environ["OPENS100_GUI_ROOT"]
DATASET = os.environ["OPENS100_GUI_DATASET"]
OUT = os.path.abspath(os.environ["OPENS100_GUI_OUT"])
NAME = "opens100_qgis"

os.makedirs(OUT, exist_ok=True)
log_file = open(os.path.join(OUT, "log.txt"), "w", encoding="utf-8")
failures = []


def log(text):
    log_file.write(text + "\n")
    log_file.flush()


def check(what, passed, detail=""):
    log("%s  %s%s" % ("ok  " if passed else "FAIL", what, (": " + str(detail)) if detail != "" else ""))
    if not passed:
        failures.append(what)


def settle():
    """Lets the window draw, and the map finish."""
    canvas = iface.mapCanvas()
    for _ in range(3):
        QApplication.processEvents()
        canvas.waitWhileRendering()
    QApplication.processEvents()


def picture(name):
    settle()
    iface.mainWindow().grab().save(os.path.join(OUT, name + ".png"))
    image = iface.mapCanvas().grab().toImage()
    colours = set()
    for y in range(0, image.height(), 16):
        for x in range(0, image.width(), 16):
            colours.add(image.pixel(x, y))
    return len(colours)


def menu_action(*titles):
    """The action of the plugin menu at a path of titles."""
    actions = iface.pluginMenu().actions()
    action = None
    for title in titles:
        action = next((a for a in actions if a.text().replace("&", "") == title), None)
        if action is None:
            return None
        actions = action.menu().actions() if action.menu() is not None else []
    return action


def properties(layer):
    """The properties of the layer: QGIS opens the dialog; a display setting and a context parameter."""
    from opens100_qgis.properties import S100LayerProperties
    seen = []

    def close():
        dialog = QApplication.activeModalWidget()
        seen.append(type(dialog).__name__)
        if dialog is not None:
            for row in range(dialog.stack.count()):
                dialog.pages.setCurrentRow(row)
                QApplication.processEvents()
                dialog.grab().save(os.path.join(OUT, "1-properties-%d.png" % row))
            dialog.reject()

    QTimer.singleShot(1500, close)
    iface.showLayerProperties(layer)
    check("QGIS opens the properties of the layer", seen == ["S100LayerProperties"], seen)

    dialog = S100LayerProperties(layer, iface.mainWindow(), iface.mapCanvas())
    dialog.palette_box.setCurrentText("Dusk")
    dialog.switches["text"].setChecked(False)
    dialog.numbers["fontSize"].setValue(20)
    dialog.opacity.setOpacity(0.8)
    switch = next((name for name, (editor, _) in sorted(dialog.context.items()) if hasattr(editor, "isChecked")), None)
    before = layer.context_parameters().get(switch) if switch else None
    if switch:
        dialog.context[switch][0].setChecked(before != "true")
    check("the properties are applied", dialog.apply(), dialog.message.text())
    check("the display settings reached the layer", (layer.display("palette"), layer.display("text"),
          layer.display("fontSize"), round(layer.opacity(), 2)) == ("Dusk", "false", "20", 0.8))
    if switch:
        check("the context parameter %s was changed" % switch, layer.context_parameters().get(switch) != before)
    check("drawn with the changed properties", picture("1-properties-applied") > 8)

    dialog.palette_box.setCurrentText("Day")
    dialog.switches["text"].setChecked(True)
    dialog.numbers["fontSize"].setValue(15)
    dialog.opacity.setOpacity(1.0)
    if switch:
        dialog.context[switch][0].setChecked(before == "true")
    check("the properties are put back", dialog.apply() and layer.display("palette") == "Day")
    dialog.deleteLater()
    settle()


def pick_report(plugin):
    """The pick report tool: chosen in the menu, a click in the middle of the map, another tool after."""
    canvas = iface.mapCanvas()
    action = menu_action("OpenS100", "Pick report")
    action.trigger()
    settle()
    check("the pick report tool is the tool of the map", canvas.mapTool() is plugin.pick_tool and action.isChecked())
    viewport = canvas.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(viewport.width() // 2, viewport.height() // 2))
    settle()
    tree = plugin.pick_panel.findChild(QTreeWidget)
    listed = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    check("the panel of the pick report is shown", plugin.pick_panel.isVisible())
    check("the click lists what is there", len(listed) > 0, listed)
    first = tree.topLevelItem(0) if listed else None
    check("the first has attributes", first is not None and first.childCount() > 0,
          [(first.child(i).text(0), first.child(i).text(1)) for i in range(first.childCount())] if first else "")
    band = plugin.pick_tool._band
    check("the first of the list is shown on the map", band is not None and band.numberOfVertices() > 0,
          band.numberOfVertices() if band is not None else "")
    if tree.topLevelItemCount() > 1:
        tree.setCurrentItem(tree.topLevelItem(tree.topLevelItemCount() - 1))
        settle()
        other = plugin.pick_tool._band
        check("another of the list is shown in its place", other is not None and other is not band and other.numberOfVertices() > 0,
              (listed[-1], other.numberOfVertices() if other is not None else ""))
        picture("1-pick-highlight")
        tree.setCurrentItem(tree.topLevelItem(0))
        settle()
    picture("1-pick-report")
    iface.actionPan().trigger()
    settle()
    check("another tool takes the mark of the pick away", plugin.pick_tool._marker is None and plugin.pick_tool._band is None and not action.isChecked())
    button = plugin.pick_panel.findChild(QToolButton, "OpenS100PickButton")
    check("the panel has the button of the tool", button is not None and button.isVisible())
    if button is not None:
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle()
        check("the button turns the tool on", canvas.mapTool() is plugin.pick_tool and button.isChecked() and action.isChecked())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle()
        check("the button turns the tool off, the tool before is back",
              canvas.mapTool() is not plugin.pick_tool and canvas.mapTool() is not None and not button.isChecked())
    plugin.pick_panel.hide()
    settle()


def run():
    from qgis.core import Qgis
    log("QGIS %s" % Qgis.QGIS_VERSION)
    messages = []
    QgsApplication.messageLog().messageReceived.connect(
        lambda text, tag, level: messages.append((tag, int(level) if not hasattr(level, "value") else level.value, text)))

    qgis.utils.updateAvailablePlugins()
    check("the plugin is found", NAME in qgis.utils.available_plugins, qgis.utils.plugin_paths)
    check("the plugin loads", qgis.utils.loadPlugin(NAME))
    check("the plugin starts", qgis.utils.startPlugin(NAME))
    plugin = qgis.utils.plugins[NAME]
    iface.mainWindow().showNormal()
    iface.mainWindow().resize(1400, 900)
    settle()

    for path in (["OpenS100", "Add S-100 dataset..."], ["OpenS100", "Pick report"], ["OpenS100", "Catalogue folder..."],
                 ["OpenS100", "Palette", "Night"], ["OpenS100", "Display mode", "base"], ["OpenS100", "Texts"]):
        check("menu " + " > ".join(path), menu_action(*path) is not None)

    # The dialogs: the first asks for the datasets, the second for the catalogue folder.
    asked = []
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (asked.append("datasets"), ([DATASET], ""))[1])
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: (asked.append("folder"), ROOT)[1])

    started = time.time()
    menu_action("OpenS100", "Add S-100 dataset...").trigger()
    has = bool(catalogues.bundled_versions(catalogues.product_of(DATASET) or ""))
    check("the dialogs were asked", asked == (["datasets"] if has else ["datasets", "folder"]), asked)
    layers = plugin.layers()
    check("one layer was added", len(layers) == 1, len(layers))
    if not layers:
        return
    layer = layers[0]
    canvas = iface.mapCanvas()
    colours = picture("1-added")
    log("     added and drawn in %d ms" % ((time.time() - started) * 1000))
    log("     project CRS %s, canvas scale 1:%d, extent %s" % (
        QgsProject.instance().crs().authid(), canvas.scale(), canvas.extent().toString(0)))
    check("the layer is valid", layer.isValid())
    log("     catalogues: S-%s %s" % (layer.catalogue().product, layer.catalogue().version or "of the folder"))
    versions = catalogues.bundled_versions(layer.catalogue().product) if layer.catalogue().bundled else []
    if len(versions) > 1:
        title = "S-%s catalogue" % layer.catalogue().product
        for version in reversed(versions):
            menu_action("OpenS100", title, version).trigger()
            check("drawn with the catalogues of %s" % version,
                  layer.catalogue().version == version and picture("1-version-" + version) > 8)
            log("     context: %s" % ", ".join(sorted(layer.context_parameters())))
        menu_action("OpenS100", title, "As the dataset says").trigger()
        settle()
    check("the layer is in the layer tree", QgsProject.instance().layerTreeRoot().findLayer(layer.id()) is not None)
    model = iface.layerTreeView().layerTreeModel()
    index = model.node2index(QgsProject.instance().layerTreeRoot().findLayer(layer.id()))
    icon = model.data(index, Qt.ItemDataRole.DecorationRole)
    check("the layer has an icon in the layer tree", icon is not None and not icon.isNull())
    iface.layerTreeView().grab().save(os.path.join(OUT, "1-layer-tree.png"))
    properties(layer)
    check("the map shows the chart", colours > 8, "%d colours" % colours)
    pick_report(plugin)

    started = time.time()
    canvas.zoomByFactor(0.25)
    colours = picture("2-zoomed")
    log("     zoomed in %d ms, scale 1:%d" % ((time.time() - started) * 1000, canvas.scale()))
    check("zoomed in, the map shows the chart", colours > 8, "%d colours" % colours)

    centre = canvas.center()
    centre.setX(centre.x() + canvas.extent().width() / 3)
    canvas.setCenter(centre)
    canvas.refresh()
    check("moved, the map shows the chart", picture("3-moved") > 8)

    menu_action("OpenS100", "Palette", "Night").trigger()
    check("night palette", picture("4-night") > 8)
    # Where the chart is: the map outside a layer keeps the background colour of the project.
    dark = canvas.grab().toImage()
    values = [dark.pixelColor(x, y).lightness() for x in range(4, dark.width(), 8) for y in range(4, dark.height(), 8)]
    values = [value for value in values if value < 255]
    lightness = sum(values) / max(1, len(values))
    check("the night picture is dark", lightness < 110, "mean lightness %d" % lightness)

    menu_action("OpenS100", "Texts").trigger()
    menu_action("OpenS100", "Display mode", "base").trigger()
    check("base display, no texts", picture("5-night-base") > 2)
    menu_action("OpenS100", "Texts").trigger()
    menu_action("OpenS100", "Display mode", "all").trigger()
    menu_action("OpenS100", "Palette", "Day").trigger()

    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    canvas.zoomToFullExtent()
    check("project in EPSG:4326", picture("6-wgs84") > 8, canvas.mapSettings().destinationCrs().authid())
    canvas.setRotation(30)
    check("rotated map", picture("7-rotated") > 2)
    canvas.setRotation(0)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    canvas.zoomToFullExtent()

    # The vector mode: the same dataset as layers QGIS draws, in a group of the layer tree.
    if catalogues.product_of(DATASET) == "101":
        check("menu OpenS100 > Add S-100 dataset as vector layers...",
              menu_action("OpenS100", "Add S-100 dataset as vector layers...") is not None)
        started = time.time()
        menu_action("OpenS100", "Add S-100 dataset as vector layers...").trigger()
        tree = QgsProject.instance().layerTreeRoot()
        group = tree.findGroup(os.path.splitext(os.path.basename(DATASET))[0])
        vectors = [node.layer() for node in group.findLayers()] if group is not None else []
        kinds = [made.customProperty("opens100/vector") for made in vectors]
        check("the vector layers are in a group, the texts over the others",
              kinds[:1] == ["text"] and kinds[-1:] == ["area"] and len(kinds) >= 3, kinds)
        check("the vector layers have rows", vectors and all(made.featureCount() > 0 for made in vectors),
              [made.featureCount() for made in vectors])
        tree.findLayer(layer.id()).setItemVisibilityChecked(False)
        colours = picture("9-vector")
        log("     vector layers added and drawn in %d ms" % ((time.time() - started) * 1000))
        check("the map shows the chart as vectors", colours > 8, "%d colours" % colours)
        points = [made for made in vectors if made.customProperty("opens100/vector") == "point"]
        styles = set(row["style"].split(" ")[0] for row in points[0].getFeatures()) if points else set()
        check("the sectors of the lights are rows of the points", {"ray", "arc"} <= styles or not styles & {"ray", "arc"},
              sorted(styles & {"ray", "arc"}))

        def drawn():
            """How many pixels of the map are not of its most common colour."""
            settle()
            image = canvas.grab().toImage()
            counts = {}
            for x in range(0, image.width(), 3):
                for y in range(0, image.height(), 3):
                    counts[image.pixel(x, y)] = counts.get(image.pixel(x, y), 0) + 1
            return sum(counts.values()) - max(counts.values())

        everything = drawn()
        menu_action("OpenS100", "Display mode", "base").trigger()
        base = drawn()
        picture("9-vector-base")
        check("base display: less is drawn as vectors", 0 < base < everything, "%d of %d" % (base, everything))
        menu_action("OpenS100", "Texts").trigger()
        texts = [made for made in vectors if made.customProperty("opens100/vector") == "text"]
        check("no texts: the labels are off", texts and not texts[0].labelsEnabled())
        menu_action("OpenS100", "Texts").trigger()
        menu_action("OpenS100", "Display mode", "all").trigger()
        check("all: drawn as before", abs(drawn() - everything) <= everything // 50, "%d of %d" % (drawn(), everything))
        canvas.setRotation(30)
        check("rotated map, as vectors", picture("9-vector-rotated") > 8)
        canvas.setRotation(0)
        canvas.refresh()

        def sample():
            """The pixels of the map, one of every 4 each way."""
            settle()
            image = canvas.grab().toImage()
            return [image.pixel(x, y) for x in range(2, image.width(), 4) for y in range(2, image.height(), 4)]

        def differing(one, other):
            """How many of a hundred pixels of two pictures of the map are not the same."""
            return 100.0 * sum(1 for a, b in zip(one, other) if a != b) / max(1, len(one))

        def lightness():
            """The mean lightness of the map where the chart is (the map beside it is white)."""
            settle()
            image = canvas.grab().toImage()
            values = [image.pixelColor(x, y).lightness() for x in range(4, image.width(), 8)
                      for y in range(4, image.height(), 8)]
            values = [value for value in values if value < 255]
            return sum(values) / max(1, len(values))

        # The palette: the same layers, their symbols and rows in the colours of the night.
        ids = sorted(made.id() for made in vectors)
        day = sample()
        day_lightness = lightness()
        menu_action("OpenS100", "Palette", "Night").trigger()
        picture("9-vector-night")
        night = lightness()
        check("night palette, as vectors: the picture is dark", night < 110 and night < day_lightness - 60,
              "mean lightness %d, by day %d" % (night, day_lightness))
        now = [node.layer() for node in group.findLayers()]
        check("the layers are the same after another palette", sorted(made.id() for made in now) == ids, len(now))
        check("the group keeps the palette", vector.remembered(group, QgsProject.instance())["palette"] == "Night")
        menu_action("OpenS100", "Palette", "Day").trigger()
        again = differing(day, sample())
        check("day palette again: drawn as before", again < 1.0, "%.2f %% differ" % again)

        # A context parameter, in the dialog of the menu: portrayed and drawn again.
        check("menu OpenS100 > Context parameters of vector layers...",
              menu_action("OpenS100", "Context parameters of vector layers...") is not None)
        iface.setActiveLayer(vectors[0])
        parameters = plugin.vector_context(group)
        log("     context of the vector layers: %s" % ", ".join("%s=%s" % item for item in sorted(parameters.items())))
        seen = []

        def answer(values, accept=True):
            def close():
                dialog = QApplication.activeModalWidget()
                seen.append(type(dialog).__name__)
                if dialog is None:
                    return
                for name, value in values.items():
                    editor = dialog.context[name][0]
                    editor.setChecked(value == "true") if hasattr(editor, "isChecked") else editor.setText(value)
                QApplication.processEvents()
                dialog.grab().save(os.path.join(OUT, "9-vector-context-dialog.png"))
                dialog.accept() if accept else dialog.reject()
            QTimer.singleShot(1500, close)
            menu_action("OpenS100", "Context parameters of vector layers...").trigger()

        contour = "10" if float(parameters.get("SafetyContour") or 0) != 10 else "20"
        areas = [made for made in vectors if made.customProperty("opens100/vector") == "area"]

        def styles():
            counts = {}
            for row in areas[0].getFeatures():
                counts[row["style"]] = counts.get(row["style"], 0) + 1
            return counts

        styles_before = styles()
        answer({"SafetyContour": contour}, accept=False)
        check("the dialog of the context parameters is shown", seen == ["ContextDialog"], seen)
        check("the dialog cancelled: nothing is changed", differing(day, sample()) < 1.0
              and not vector.remembered(group, QgsProject.instance())["context"])
        answer({"SafetyContour": contour})
        changed = differing(day, sample())
        picture("9-vector-context")
        check("safety contour %s: the picture is another" % contour, changed > 1.0, "%.2f %% differ" % changed)
        check("safety contour %s: the rows are others" % contour, styles() != styles_before,
              sorted(set(styles().items()) ^ set(styles_before.items()))[:8])
        check("the group keeps the context parameter",
              vector.remembered(group, QgsProject.instance())["context"] == {"SafetyContour": contour}
              and plugin.vector_context(group).get("SafetyContour") == contour,
              vector.remembered(group, QgsProject.instance())["context"])
        check("the layers are the same after another context",
              sorted(node.layer().id() for node in group.findLayers()) == ids)
        check("a parameter the catalogue has not is refused",
              not plugin.set_vector_context(group, {"NoSuchParameter": "1"})
              and vector.remembered(group, QgsProject.instance())["context"] == {"SafetyContour": contour})
        del messages[:]   # the warning of the refusal

        # What the project is saved with: night, standard display, the safety contour.
        menu_action("OpenS100", "Palette", "Night").trigger()
        menu_action("OpenS100", "Display mode", "standard").trigger()
        saved = sample()
        picture("9-vector-saved")
        rows = sorted((made.customProperty("opens100/vector"), made.featureCount()) for made in vectors)

    # A project: saved, closed, opened again.
    project = os.path.join(OUT, "project.qgz")
    check("the project is saved", QgsProject.instance().write(project))
    QgsProject.instance().clear()
    settle()
    check("the project is empty", not plugin.layers() and not vector.groups(QgsProject.instance()))
    plugin._portrayed.clear()
    check("the project is read", QgsProject.instance().read(project))
    layers = plugin.layers()
    check("the layer came back", len(layers) == 1 and layers[0].isValid(), len(layers))
    if catalogues.product_of(DATASET) == "101":
        found = vector.groups(QgsProject.instance())
        check("the group of the vector layers came back", len(found) == 1, len(found))
        back = [node.layer() for node in found[0].findLayers()] if found else []
        check("the vector layers came back with their rows",
              sorted((made.customProperty("opens100/vector"), made.featureCount()) for made in back) == rows,
              [(made.name(), made.featureCount()) for made in back])
        state = vector.remembered(found[0], QgsProject.instance()) if found else {}
        check("the group came back with palette and context",
              (state.get("palette"), state.get("context")) == ("Night", {"SafetyContour": contour}), state)
        log("     dataset kept as %s" % found[0].customProperty("opens100/datasetSaved") if found else "")
        colours = picture("8-reopened")
        reopened = differing(saved, sample())
        check("the vector layers are drawn as they were saved", reopened < 1.0, "%.2f %% differ" % reopened)
        check("the map shows the chart again", colours > 8)
        # The raster layer too.
        QgsProject.instance().layerTreeRoot().findLayer(layers[0].id()).setItemVisibilityChecked(True)
        for node in found[0].findLayers():
            node.setItemVisibilityChecked(False)
        check("the raster layer is drawn again", picture("8-reopened-raster") > 8)
        menu_action("OpenS100", "Display mode", "all").trigger()
        menu_action("OpenS100", "Palette", "Day").trigger()
    else:
        check("the map shows the chart again", picture("8-reopened") > 8)

    QgsProject.instance().clear()
    settle()
    qgis.utils.unloadPlugin(NAME)
    check("the menu is gone", menu_action("OpenS100") is None)
    check("the panel of the pick report is gone", plugin.pick_panel is None)
    settle()

    for tag, level, text in messages:
        if level >= 1:
            log("     message [%s] level %d: %s" % (tag, level, text[:400]))
    check("no warning from the plugin", not [m for m in messages if m[0] == "OpenS100" and m[1] >= 1])


def main():
    try:
        run()
    except Exception:
        log(traceback.format_exc())
        failures.append("exception")
    log("FAILED" if failures else "PASSED")
    log_file.close()
    QgsProject.instance().setDirty(False)
    QTimer.singleShot(200, lambda: os._exit(1 if failures else 0))


QTimer.singleShot(1500, main)
