"""The properties of an S-100 layer: what it is, how it is displayed, the context parameters."""
import os

from qgis.core import Qgis, QgsMessageLog
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import catalogues
from .bridge import MODES, PALETTES, BridgeError

LOG = "OpenS100"

# The display settings of the bridge that are numbers: name, label, default, lowest, highest,
# decimals (0: a whole number).
NUMBERS = (
    ("safetyContour", "Safety contour (m)", 30.0, -100.0, 12000.0, 1),
    ("shallowContour", "Shallow contour (m)", 10.0, -100.0, 12000.0, 1),
    ("deepContour", "Deep contour (m)", 30.0, -100.0, 12000.0, 1),
    ("symbolScale", "Size of symbols", 5.0, 0.5, 50.0, 1),
    ("fontSize", "Size of texts", 15.0, 4.0, 100.0, 0),
)
SWITCHES = (
    ("text", "Texts", True),
    ("applyScaleMin", "Hide a feature below its scale minimum", True),
    ("fullSectors", "Light sectors at their full length", False),
)


def _is_switch(value):
    return value.lower() in ("true", "false")


class S100LayerProperties(QDialog):
    def __init__(self, layer, parent=None):
        super().__init__(parent)
        self.layer = layer
        self.setWindowTitle("Layer Properties - %s" % layer.name())
        self.resize(560, 620)

        tabs = QTabWidget(self)
        tabs.addTab(self._information(), "Information")
        tabs.addTab(self._display(), "Display")
        tabs.addTab(self._context(), "Context parameters")
        tabs.setCurrentIndex(1)
        self.tabs = tabs

        standard = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(standard.Ok | standard.Cancel | standard.Apply, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(standard.Apply).clicked.connect(self.apply)
        self.message = QLabel("", self)
        self.message.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(self.message)
        layout.addWidget(buttons)

    # The pages.

    def _information(self):
        page = QWidget()
        form = QFormLayout(page)
        self.name = QLineEdit(self.layer.name())
        form.addRow("Name", self.name)
        form.addRow("Dataset", self._text(self.layer.dataset()))
        catalogue = self.layer.catalogue()

        self.version = None
        if catalogue is not None:
            form.addRow("Product", self._text("S-" + catalogue.product))
            versions = catalogues.bundled_versions(catalogue.product) if catalogue.bundled else []
            if len(versions) > 1:
                self.version = QComboBox()
                self.version.addItems(versions)
                self.version.setCurrentIndex(versions.index(catalogue.version))
                form.addRow("Catalogues", self.version)
            else:
                form.addRow("Catalogues", self._text(catalogue.version or "of a folder"))
            form.addRow("Feature catalogue", self._text(catalogue.features))
            form.addRow("Portrayal catalogue", self._text(os.path.dirname(catalogue.portrayal)))
        extent = self.layer.extent()
        form.addRow("Extent (EPSG:3857)", self._text("%.1f, %.1f : %.1f, %.1f" % (
            extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())))
        return page

    def _display(self):
        page = QWidget()
        form = QFormLayout(page)
        self.palette_box = QComboBox()
        self.palette_box.addItems(PALETTES)
        self.palette_box.setCurrentText(self.layer.display("palette") or PALETTES[0])
        form.addRow("Palette", self.palette_box)
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentText(self.layer.display("mode") or "all")
        form.addRow("Display category", self.mode)

        self.switches = {}
        for name, label, default in SWITCHES:
            box = QCheckBox(label)
            value = self.layer.display(name)
            box.setChecked(default if value is None else value == "true")
            self.switches[name] = box
            form.addRow("", box)

        self.numbers = {}
        for name, label, default, lowest, highest, decimals in NUMBERS:
            if decimals:
                box = QDoubleSpinBox()
                box.setDecimals(decimals)
            else:
                box = QSpinBox()
            box.setRange(lowest if decimals else int(lowest), highest if decimals else int(highest))
            value = self.layer.display(name)
            number = default if value is None else float(value)
            box.setValue(number if decimals else int(number))
            self.numbers[name] = box
            form.addRow(label, box)
        note = QLabel("The contours here are used by the coverage products (S-102). A portrayal "
                      "catalogue with context parameters has its own, on the next page.")
        note.setWordWrap(True)
        form.addRow(note)

        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(int(round(self.layer.opacity() * 100)))
        form.addRow("Opacity (%)", self.opacity)
        return page

    def _context(self):
        """One row a context parameter of the portrayal catalogue."""
        self.context = {}
        inside = QWidget()
        form = QFormLayout(inside)
        self.context_form = form
        self._fill_context()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inside)
        return area

    def _fill_context(self):
        form = self.context_form
        while form.rowCount():
            form.removeRow(0)
        self.context = {}
        parameters = self.layer.context_parameters()
        for name in sorted(parameters):
            value = parameters[name]
            if _is_switch(value):
                editor = QCheckBox()
                editor.setChecked(value.lower() == "true")
            else:
                editor = QLineEdit(value)
            self.context[name] = (editor, value)
            form.addRow(name, editor)
        if not parameters:
            form.addRow(QLabel("The portrayal catalogue of this layer has no context parameters."))

    @staticmethod
    def _text(text):
        label = QLabel(text)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        return label

    # What the dialog does.

    def apply(self):
        """Gives the layer what was changed. False, with the message shown, when it refused."""
        layer = self.layer
        problems = []
        if self.name.text() and self.name.text() != layer.name():
            layer.setName(self.name.text())

        # Other catalogues first: the context parameters are those of the catalogues.
        if self.version is not None and self.version.currentText() != layer.catalogue().version:
            chosen = catalogues.bundled(layer.catalogue().product, self.version.currentText())
            try:
                layer.open(layer.dataset(), chosen)
                self._fill_context()
            except BridgeError as error:
                problems.append(str(error))

        wanted = {"palette": self.palette_box.currentText(), "mode": self.mode.currentText()}
        for name, box in self.switches.items():
            wanted[name] = "true" if box.isChecked() else "false"
        defaults = {name: default for name, _, default in SWITCHES}
        for name, _, default, _, _, decimals in NUMBERS:
            wanted[name] = ("%.*f" % (decimals, self.numbers[name].value())) if decimals else str(self.numbers[name].value())
            defaults[name] = ("%.*f" % (decimals, default)) if decimals else str(int(default))
        for name, value in wanted.items():
            now = layer.display(name)
            if now is None:
                default = defaults.get(name)
                now = ("true" if default else "false") if isinstance(default, bool) else default
            if value != now:
                try:
                    layer.set_display(name, value)
                except BridgeError as error:
                    problems.append("%s: %s" % (name, error))

        for name, (editor, before) in list(self.context.items()):
            value = ("true" if editor.isChecked() else "false") if isinstance(editor, QCheckBox) else editor.text().strip()
            if value != before:
                try:
                    layer.set_context(name, value)
                    self.context[name] = (editor, value)
                except BridgeError as error:
                    problems.append("%s: %s" % (name, error))

        if abs(layer.opacity() * 100 - self.opacity.value()) >= 0.5:
            layer.setOpacity(self.opacity.value() / 100.0)
        layer.triggerRepaint()

        self.message.setText("\n".join(problems))
        for problem in problems:
            QgsMessageLog.logMessage("%s: %s" % (layer.name(), problem), LOG, Qgis.MessageLevel.Warning)
        return not problems

    def accept(self):
        if self.apply():
            super().accept()
