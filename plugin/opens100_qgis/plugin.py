"""The menu of the plugin: add S-100 datasets, choose the catalogues, set the display."""
import os

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsProject, QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
# QAction is of QtWidgets in Qt 5 and of QtGui in Qt 6: qgis.PyQt has it in QtWidgets for both.
from qgis.PyQt.QtWidgets import QAction, QActionGroup, QApplication, QFileDialog, QMenu

from . import catalogues, vector
from .bridge import MODES, PALETTES, BridgeError, View
from .layer import ICON, LOG, S100Layer, S100LayerType
from .pick import PickPanel, PickTool

MENU = "&OpenS100"
SETTING_ROOT = "opens100/catalogueRoot"
SETTING_LAST = "opens100/lastDirectory"
SETTING_VERSION = "opens100/catalogueVersion/"   # + the product: "" lets the dataset say
FILTER = "S-100 datasets (*.000 *.gml *.h5 *.hdf5);;All files (*)"


class OpenS100Plugin:
    def __init__(self, iface):
        self.iface = iface
        self.layer_type = None
        self.tools = []
        self.actions = []
        self.menus = []
        self.pick_panel = None
        self.pick_tool = None
        self.tool_before = None

    # QGIS.

    def initGui(self):
        self.layer_type = S100LayerType()
        QgsApplication.pluginLayerRegistry().addPluginLayerType(self.layer_type)

        window = self.iface.mainWindow()
        add = QAction(QIcon(ICON), "Add S-100 dataset...", window)
        add.triggered.connect(self.add_datasets)
        vectors = QAction("Add S-100 dataset as vector layers...", window)
        vectors.setToolTip("The drawing instructions of a dataset as vector layers QGIS draws (a first step: S-101)")
        vectors.triggered.connect(self.add_vector_datasets)
        root = QAction("Catalogue folder...", window)
        root.triggered.connect(self.choose_catalogue_root)
        pick = QAction(QgsApplication.getThemeIcon("/mActionIdentify.svg"), "Pick report", window)
        pick.setCheckable(True)
        pick.setToolTip("Pick report: the features and the grid values of the S-100 layers at a click")
        pick.triggered.connect(self.start_pick)
        self.actions = [add, vectors, pick, root]
        for action in self.actions:
            self.iface.addPluginToMenu(MENU, action)
        self.tools = [add, pick]
        for action in self.tools:
            self.iface.addToolBarIcon(action)

        self.pick_panel = PickPanel(window, pick)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.pick_panel)
        self.pick_panel.hide()
        self.pick_tool = PickTool(self.iface.mapCanvas(), self.pick_panel, self._warn)
        # The map checks the action while the tool is the one of the map.
        self.pick_tool.setAction(pick)

        # A product the plugin has several versions of the catalogues of: which one draws.
        for product in catalogues.bundled_products():
            versions = catalogues.bundled_versions(product)
            if len(versions) > 1:
                self._add_version_menu(product, versions)

        self._add_choice_menu("Palette", "palette", PALETTES)
        self._add_choice_menu("Display mode", "mode", MODES)
        text = QAction("Texts", window)
        text.setCheckable(True)
        text.setChecked(True)
        text.toggled.connect(lambda on: self.set_display("text", on))
        self.actions.append(text)
        self.iface.addPluginToMenu(MENU, text)

    def unload(self):
        for action in self.actions:
            self.iface.removePluginMenu(MENU, action)
        for action in self.tools:
            self.iface.removeToolBarIcon(action)
        self.tools = []
        self.actions = []
        self.menus = []
        if self.pick_tool is not None:
            self.pick_tool.clear()
            self.iface.mapCanvas().unsetMapTool(self.pick_tool)
            self.pick_tool = None
            self.tool_before = None
        if self.pick_panel is not None:
            self.iface.removeDockWidget(self.pick_panel)
            self.pick_panel.deleteLater()
            self.pick_panel = None
        if self.layer_type is not None:
            QgsApplication.pluginLayerRegistry().removePluginLayerType(S100Layer.LAYER_TYPE)
            self.layer_type = None

    # The menu.

    def _add_choice_menu(self, title, setting, choices):
        window = self.iface.mainWindow()
        menu = QMenu(title, window)
        group = QActionGroup(menu)
        for index, choice in enumerate(choices):
            action = QAction(choice, menu)
            action.setCheckable(True)
            action.setChecked(choice == ("all" if setting == "mode" else choices[0]))
            action.triggered.connect(lambda checked, value=choice: self.set_display(setting, value))
            group.addAction(action)
            menu.addAction(action)
        self.menus.append((menu, group))
        self.actions.append(menu.menuAction())
        self.iface.addPluginToMenu(MENU, menu.menuAction())

    def _add_version_menu(self, product, versions):
        window = self.iface.mainWindow()
        menu = QMenu("S-%s catalogue" % product, window)
        group = QActionGroup(menu)
        chosen = QgsSettings().value(SETTING_VERSION + product, "", type=str)
        for version in [""] + versions:
            action = QAction(version or "As the dataset says", menu)
            action.setCheckable(True)
            action.setChecked(version == (chosen if chosen in versions else ""))
            action.triggered.connect(lambda checked, value=version: self.set_version(product, value))
            group.addAction(action)
            menu.addAction(action)
        self.menus.append((menu, group))
        self.actions.append(menu.menuAction())
        self.iface.addPluginToMenu(MENU, menu.menuAction())

    def set_version(self, product, version):
        """The version of the catalogues the datasets of a product are drawn with ("": theirs)."""
        QgsSettings().setValue(SETTING_VERSION + product, version)
        root = self.catalogue_root(ask=False)
        for layer in self.layers():
            now = layer.catalogue()
            if now is None or now.product != product:
                continue
            chosen = catalogues.choose(layer.dataset(), product, root, version)
            if chosen is None or chosen == now:
                continue
            try:
                layer.open(layer.dataset(), chosen)
                self._say("%s: S-%s %s" % (layer.name(), product, chosen.version))
            except BridgeError as error:
                self._warn("%s: %s" % (layer.name(), error))

    def start_pick(self, on=True):
        """The pick report tool as the tool of the map; off, the tool there was before it."""
        canvas = self.iface.mapCanvas()
        if on:
            if canvas.mapTool() is not self.pick_tool:
                self.tool_before = canvas.mapTool()
            canvas.setMapTool(self.pick_tool)
        elif canvas.mapTool() is self.pick_tool:
            before, self.tool_before = self.tool_before, None
            try:
                if before is None:
                    raise RuntimeError("no tool before")
                canvas.setMapTool(before)
            except RuntimeError:   # there was none, or QGIS has deleted it
                self.iface.actionPan().trigger()

    def layers(self):
        return [layer for layer in QgsProject.instance().mapLayers().values() if isinstance(layer, S100Layer)]

    def set_display(self, name, value):
        """A display setting of every S-100 layer of the project."""
        for layer in self.layers():
            try:
                layer.set_display(name, value)
            except BridgeError as error:
                self._warn(str(error))
        for layer in QgsProject.instance().mapLayers().values():
            if vector.is_vector(layer):
                vector.set_display(layer, name, value)

    def catalogue_root(self, ask=True):
        root = QgsSettings().value(SETTING_ROOT, "", type=str)
        if catalogues.is_catalogue_root(root) or not ask:
            return root
        return self.choose_catalogue_root()

    def choose_catalogue_root(self):
        """The directory with FC/ and PC/ (the ProgramData of OpenS100)."""
        before = QgsSettings().value(SETTING_ROOT, "", type=str)
        root = QFileDialog.getExistingDirectory(
            self.iface.mainWindow(), "Folder of the catalogues of other products (it has FC and PC, as OpenS100's ProgramData)", before)
        if not root:
            return ""
        if not catalogues.is_catalogue_root(root):
            self._warn("%s has no FC and PC folders" % root)
            return ""
        QgsSettings().setValue(SETTING_ROOT, root)
        return root

    def ask_datasets(self, title):
        """The datasets the user chooses and the folder of the catalogues: (paths, root), or ([], "")."""
        settings = QgsSettings()
        paths, _ = QFileDialog.getOpenFileNames(
            self.iface.mainWindow(), title, settings.value(SETTING_LAST, "", type=str), FILTER)
        if not paths:
            return [], ""
        settings.setValue(SETTING_LAST, os.path.dirname(paths[0]))
        # The directory of the user is asked for only when a dataset needs it.
        root = self.catalogue_root(ask=False)
        for path in paths:
            product = catalogues.product_of(path)
            if product and not catalogues.bundled_versions(product) and not catalogues.is_catalogue_root(root):
                root = self.catalogue_root()
                if not root:
                    return [], ""
                break
        return paths, root

    def add_vector_datasets(self):
        paths, root = self.ask_datasets("Add S-100 dataset as vector layers")
        first = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for path in paths:
                group = self.add_vector_layers(path, root)
                first = first or group
        finally:
            QApplication.restoreOverrideCursor()
        if first is not None:
            layers = [node.layer() for node in first.findLayers() if node.layer() is not None]
            if layers:
                self.iface.setActiveLayer(layers[-1])
                self.iface.zoomToActiveLayer()

    def add_vector_layers(self, path, root):
        """A group of the layer tree with the vector layers of a dataset, or None (with a message)."""
        name = os.path.basename(path)
        chosen = self.choose_catalogue(path, root)
        if chosen is None:
            return None
        view = None
        try:
            view = View()
            view.add_catalogue(chosen.features, chosen.portrayal)
            view.add_dataset(path)
            instructions = view.instructions(vector.dataset_name(path))
        except BridgeError as error:
            self._warn("%s: %s" % (name, error))
            return None
        finally:
            if view is not None:
                view.close()
        layers, skipped = vector.build(os.path.splitext(name)[0], instructions, chosen.portrayal)
        if not layers:
            self._warn("%s: nothing to draw" % name)
            return None
        group = QgsProject.instance().layerTreeRoot().insertGroup(0, os.path.splitext(name)[0])
        # The first of a group is drawn over the others.
        for layer in reversed(layers):
            QgsProject.instance().addMapLayer(layer, False)
            group.addLayer(layer)
        self._say("%s: %d drawing instructions as vector layers" % (name, len(instructions)))
        if skipped:
            self._say("%s: not drawn yet: %s" % (name, ", ".join(
                "%s (%d)" % (what, count) for what, count in sorted(skipped.items()))))
        return group

    def add_datasets(self):
        paths, root = self.ask_datasets("Add S-100 dataset")

        added = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for path in paths:
                layer = self.make_layer(path, root)
                if layer is not None:
                    QgsProject.instance().addMapLayer(layer)
                    added.append(layer)
        finally:
            QApplication.restoreOverrideCursor()
        if added and len(self.layers()) == len(added):
            self.iface.setActiveLayer(added[0])
            self.iface.zoomToActiveLayer()

    def choose_catalogue(self, path, root):
        """The catalogues a dataset is drawn with (catalogues.Catalogue), or None (with a message)."""
        name = os.path.basename(path)
        product = catalogues.product_of(path)
        if product is None:
            self._warn("%s: cannot tell which product it is of (its name does not begin with the number)" % name)
            return None
        version = QgsSettings().value(SETTING_VERSION + product, "", type=str)
        chosen = catalogues.choose(path, product, root, version)
        if chosen is None:
            self._warn("%s: there are no catalogues of S-%s in %s" % (name, product, root))
        return chosen

    def make_layer(self, path, root):
        """The layer of a dataset, or None (with a message) when it cannot be opened."""
        name = os.path.basename(path)
        chosen = self.choose_catalogue(path, root)
        if chosen is None:
            return None
        product = chosen.product
        layer = S100Layer(os.path.splitext(name)[0])
        try:
            layer.open(path, chosen)
        except BridgeError as error:
            self._warn("%s: %s" % (name, error))
            return None
        self._say("%s: S-%s %s" % (name, product, chosen.version if chosen.bundled else "catalogues of " + root))
        return layer

    def _say(self, message):
        QgsMessageLog.logMessage(message, LOG, Qgis.MessageLevel.Info)

    def _warn(self, message):
        QgsMessageLog.logMessage(message, LOG, Qgis.MessageLevel.Warning)
        self.iface.messageBar().pushMessage("OpenS100", message, level=Qgis.MessageLevel.Warning)
