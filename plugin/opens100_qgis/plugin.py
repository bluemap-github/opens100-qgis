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
        self._portrayed = {}       # dataset -> (what it was portrayed with, instructions, parameters)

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
        context = QAction("Context parameters of vector layers...", window)
        context.setToolTip("The context parameters (safety contour ...) of the dataset the chosen vector layer is of")
        context.triggered.connect(self.edit_vector_context)
        self.actions = [add, vectors, context, pick, root]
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

        # The vector layers of a project are read with no rows: they are filled again.
        QgsProject.instance().readProject.connect(self.restore_vector_layers)
        QgsProject.instance().fileNameChanged.connect(self._project_named)
        self.restore_vector_layers()

    def unload(self):
        for signal, slot in ((QgsProject.instance().readProject, self.restore_vector_layers),
                             (QgsProject.instance().fileNameChanged, self._project_named)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._portrayed = {}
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
        if name == "palette":
            # The colours are in the symbols and the rows: the layers are filled again.
            for group in vector.groups(QgsProject.instance()):
                vector.remember(group, QgsProject.instance(), palette=value)
                self.draw_vector_layers(group)
            return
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
        project = QgsProject.instance()
        group = project.layerTreeRoot().insertGroup(0, os.path.splitext(name)[0])
        vector.remember(group, project, path, chosen, "Day", {})
        if not self.draw_vector_layers(group, said=True):
            project.layerTreeRoot().removeChildNode(group)
            return None
        return group

    def draw_vector_layers(self, group, context=None, said=False):
        """Fills the vector layers of a group from what the group says they are of.

        context: context parameters to portray with, in the place of those of the group; they
        are kept on the group when the catalogue takes them all. False (with a message) when
        there is nothing to draw.
        """
        project = QgsProject.instance()
        state = vector.remembered(group, project)
        name = os.path.basename(state["dataset"])
        if state["catalogue"] is None:
            self._warn("%s: the plugin has no catalogues of S-%s" % (name, catalogues.product_of(name) or "?"))
            return False
        wanted = state["context"] if context is None else context
        key = (state["catalogue"], tuple(sorted(wanted.items())))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            portrayed = self._portrayed.get(state["dataset"])
            if portrayed is None or portrayed[0] != key:
                instructions, parameters, refused = vector.portray(state["dataset"], state["catalogue"], wanted)
                if context is not None and refused:
                    self._warn("%s: %s" % (name, "; ".join("%s: %s" % item for item in sorted(refused.items()))))
                    return False
                portrayed = self._portrayed[state["dataset"]] = (key, instructions, parameters)
            if context is not None:
                vector.remember(group, project, context=context)
            skipped = vector.draw(group, project, portrayed[1])
        except BridgeError as error:
            self._warn("%s: %s" % (name, error))
            return False
        finally:
            QApplication.restoreOverrideCursor()
        if not vector.layers_of(group):
            self._warn("%s: nothing to draw" % name)
            return False
        if said:
            self._say("%s: %d drawing instructions as vector layers" % (name, len(portrayed[1])))
            if skipped:
                self._say("%s: not drawn yet: %s" % (name, ", ".join(
                    "%s (%d)" % (what, count) for what, count in sorted(skipped.items()))))
        return True

    def restore_vector_layers(self, *_):
        """The vector layers of the project, filled again (they are read with no rows)."""
        for group in vector.groups(QgsProject.instance()):
            self.draw_vector_layers(group)

    def _project_named(self, *_):
        vector.saved_paths(QgsProject.instance())

    def vector_context(self, group):
        """Every context parameter of the catalogue of a group with its value, or {} (with a message)."""
        state = vector.remembered(group, QgsProject.instance())
        portrayed = self._portrayed.get(state["dataset"])
        if portrayed is None and self.draw_vector_layers(group):
            portrayed = self._portrayed.get(state["dataset"])
        return dict(portrayed[2]) if portrayed is not None else {}

    def set_vector_context(self, group, values):
        """Context parameters ({name: value}) of the dataset of a group: portrayed and drawn again."""
        state = vector.remembered(group, QgsProject.instance())
        context = dict(state["context"])
        context.update({name: str(value) for name, value in values.items()})
        return self.draw_vector_layers(group, context)

    def edit_vector_context(self):
        """The dialog of the context parameters, for the dataset the active layer is a vector layer of."""
        from .properties import ContextDialog
        project = QgsProject.instance()
        group = vector.group_of(self.iface.activeLayer(), project)
        found = vector.groups(project)
        if group is None and len(found) == 1:
            group = found[0]
        if group is None:
            self._warn("Choose a vector layer of the dataset in the layer tree first" if found
                       else "There are no vector layers of an S-100 dataset in the project")
            return
        parameters = self.vector_context(group)
        if not parameters:
            return
        dialog = ContextDialog("Context parameters - %s" % group.name(), parameters, self.iface.mainWindow())
        if dialog.exec() and dialog.changed():
            self.set_vector_context(group, dialog.changed())
        dialog.deleteLater()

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
