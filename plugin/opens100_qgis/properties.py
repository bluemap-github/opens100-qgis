"""The properties of an S-100 layer, as the layer properties of QGIS look: pages chosen in a
list at the left (Information, Source, Display, Context parameters, Rendering)."""
import html
import os

from qgis.core import Qgis, QgsApplication, QgsMessageLog
from qgis.gui import QgsFilterLineEdit, QgsOpacityWidget, QgsOptionsDialogBase, QgsScaleRangeWidget
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import catalogues
from .bridge import MODES, PALETTES, BridgeError

LOG = "OpenS100"

# The display settings of the bridge that are numbers: name, label, default, lowest, highest,
# decimals (0: a whole number).
CONTOURS = (
    ("safetyContour", "Safety contour (m)", 30.0, -100.0, 12000.0, 1),
    ("shallowContour", "Shallow contour (m)", 10.0, -100.0, 12000.0, 1),
    ("deepContour", "Deep contour (m)", 30.0, -100.0, 12000.0, 1),
)
SIZES = (
    ("symbolScale", "Size of symbols", 5.0, 0.5, 50.0, 1),
    ("fontSize", "Size of texts", 15.0, 4.0, 100.0, 0),
)
NUMBERS = CONTOURS + SIZES
SWITCHES = (
    ("text", "Texts", True),
    ("applyScaleMin", "Hide a feature below its scale minimum", True),
    ("fullSectors", "Light sectors at their full length", False),
)


def _is_switch(value):
    return value.lower() in ("true", "false")


def context_editors(form, parameters):
    """A row for each context parameter in a form: {name: (editor, value)}."""
    editors = {}
    for name in sorted(parameters):
        value = parameters[name]
        if _is_switch(value):
            editor = QCheckBox()
            editor.setChecked(value.lower() == "true")
        else:
            editor = QLineEdit(value)
        editors[name] = (editor, value)
        form.addRow(name, editor)
    return editors


def context_value(editor):
    return ("true" if editor.isChecked() else "false") if isinstance(editor, QCheckBox) else editor.text().strip()


class ContextDialog(QDialog):
    """The context parameters of a portrayal catalogue, for a dataset drawn as vector layers."""

    def __init__(self, title, parameters, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        group = QGroupBox("Context parameters of the portrayal catalogue")
        self.context = context_editors(QFormLayout(group), parameters)
        standard = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(standard.Ok | standard.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(group)
        layout.addWidget(buttons)
        self.resize(420, self.sizeHint().height())

    def changed(self):
        """{name: value} of the parameters that are not what they were."""
        return {name: context_value(editor) for name, (editor, before) in self.context.items()
                if context_value(editor) != before}


def information(layer):
    """What the layer is, as the Information page of a QGIS layer tells it (HTML)."""
    def row(name, value):
        return "<tr><td class=\"highlight\">%s</td><td>%s</td></tr>" % (html.escape(name), html.escape(str(value)))

    rows = [row("Name", layer.name()), row("Dataset", layer.dataset())]
    catalogue = layer.catalogue()
    if catalogue is not None:
        rows.append(row("Product", "S-" + catalogue.product))
        rows.append(row("Catalogues", (catalogue.version + " (of the plugin)") if catalogue.bundled else "of a folder"))
        rows.append(row("Feature catalogue", catalogue.features))
        rows.append(row("Portrayal catalogue", os.path.dirname(catalogue.portrayal)))
    rows.append(row("Drawn by", "OpenS100"))
    extent = layer.extent()
    place = [row("CRS", "%s - %s" % (layer.crs().authid(), layer.crs().description())),
             row("Extent", "%.4f, %.4f : %.4f, %.4f" % (
                 extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()))]
    parameters = layer.context_parameters()
    context = [row(name, parameters[name]) for name in sorted(parameters)]

    parts = ["<html><head><style>%s</style></head><body>" % (
        QgsApplication.reportStyleSheet() if hasattr(QgsApplication, "reportStyleSheet") else "")]
    for title, lines in (("Information from provider", rows), ("Coordinate Reference System (CRS)", place),
                         ("Context parameters", context)):
        if lines:
            parts.append("<h1>%s</h1><hr><table class=\"list-view\">%s</table><br>" % (title, "".join(lines)))
    parts.append("</body></html>")
    return "".join(parts)


class S100LayerProperties(QgsOptionsDialogBase):
    def __init__(self, layer, parent=None, canvas=None):
        super().__init__("S100LayerProperties", parent)
        self.layer = layer
        self.canvas = canvas

        # The parts QgsOptionsDialogBase looks for, by their names.
        self.search = QgsFilterLineEdit()
        self.search.setObjectName("mSearchLineEdit")
        self.search.setShowSearchIcon(True)
        pages = QListWidget()
        pages.setObjectName("mOptionsListWidget")
        pages.setIconSize(QSize(32, 32))
        pages.setFrameShape(QFrame.Shape.NoFrame)
        left = QFrame()
        left.setObjectName("mOptionsListFrame")
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.search)
        column.addWidget(pages)

        self.stack = QStackedWidget()
        self.stack.setObjectName("mOptionsStackedWidget")
        standard = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(standard.Ok | standard.Cancel | standard.Apply)
        buttons.setObjectName("mButtonBox")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(standard.Apply).clicked.connect(self.apply)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setVisible(False)
        right = QFrame()
        right.setObjectName("mOptionsFrame")
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.stack)
        column.addWidget(self.message)
        column.addWidget(buttons)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("mOptionsSplitter")
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)

        for title, tip, icon, page in (
                ("Information", "Information", "propertyicons/metadata.svg", self._information()),
                ("Source", "Source", "propertyicons/system.svg", self._source()),
                ("Display", "Display", "propertyicons/symbology.svg", self._display()),
                ("Context parameters", "Context parameters of the portrayal catalogue",
                 "propertyicons/attributes.svg", self._context()),
                ("Rendering", "Rendering", "propertyicons/rendering.svg", self._rendering())):
            item = QListWidgetItem(QgsApplication.getThemeIcon(icon), title)
            item.setToolTip(tip)
            pages.addItem(item)
            self.stack.addWidget(page)

        self.resize(820, 620)
        self.initOptionsBase(False, "Layer Properties - %s" % layer.name())
        # QgsOptionsDialogBase of some versions does not turn the page with the list.
        pages.currentRowChanged.connect(self.stack.setCurrentIndex)
        pages.setCurrentRow(2)
        self.stack.setCurrentIndex(2)
        self.pages = pages

    # The pages.

    @staticmethod
    def _page(*parts):
        """A page that scrolls, its parts one under the other."""
        inside = QWidget()
        column = QVBoxLayout(inside)
        for part in parts:
            column.addWidget(part)
        column.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(inside)
        return area

    def _information(self):
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setHtml(information(self.layer))
        return self.browser

    def _source(self):
        settings = QGroupBox("Settings")
        form = QFormLayout(settings)
        self.name = QLineEdit(self.layer.name())
        form.addRow("Layer name", self.name)

        source = QGroupBox("Dataset and catalogues")
        form = QFormLayout(source)
        form.addRow("Dataset", self._path(self.layer.dataset()))
        catalogue = self.layer.catalogue()
        self.version = None
        if catalogue is not None:
            form.addRow("Product", self._text("S-" + catalogue.product))
            versions = catalogues.bundled_versions(catalogue.product) if catalogue.bundled else []
            if len(versions) > 1:
                self.version = QComboBox()
                self.version.addItems(versions)
                self.version.setCurrentIndex(versions.index(catalogue.version))
                form.addRow("Version of the catalogues", self.version)
            else:
                form.addRow("Version of the catalogues", self._text(catalogue.version or "of a folder"))
            form.addRow("Feature catalogue", self._path(catalogue.features))
            form.addRow("Portrayal catalogue", self._path(os.path.dirname(catalogue.portrayal)))

        place = QGroupBox("Assigned Coordinate Reference System (CRS)")
        form = QFormLayout(place)
        form.addRow(self._text("%s - %s. OpenS100 draws in this projection; it cannot be changed." % (
            self.layer.crs().authid(), self.layer.crs().description())))
        return self._page(settings, source, place)

    def _display(self):
        chart = QGroupBox("Chart display")
        form = QFormLayout(chart)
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
            form.addRow(box)

        self.numbers = {}
        sizes = QGroupBox("Sizes")
        self._numbers(QFormLayout(sizes), SIZES)
        contours = QGroupBox("Depth contours of coverage products (S-102)")
        form = QFormLayout(contours)
        self._numbers(form, CONTOURS)
        note = QLabel("A portrayal catalogue with context parameters (S-101) has its own contours, "
                      "on the page Context parameters.")
        note.setWordWrap(True)
        form.addRow(note)
        return self._page(chart, sizes, contours)

    def _numbers(self, form, numbers):
        for name, label, default, lowest, highest, decimals in numbers:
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

    def _context(self):
        """One row a context parameter of the portrayal catalogue."""
        self.context = {}
        group = QGroupBox("Context parameters of the portrayal catalogue")
        self.context_form = QFormLayout(group)
        self._fill_context()
        return self._page(group)

    def _fill_context(self):
        form = self.context_form
        while form.rowCount():
            form.removeRow(0)
        parameters = self.layer.context_parameters()
        self.context = context_editors(form, parameters)
        if not parameters:
            form.addRow(QLabel("The portrayal catalogue of this layer has no context parameters."))

    def _rendering(self):
        layer = QGroupBox("Layer rendering")
        form = QFormLayout(layer)
        self.opacity = QgsOpacityWidget()
        self.opacity.setOpacity(self.layer.opacity())
        form.addRow("Opacity", self.opacity)

        self.scales = QGroupBox("Scale dependent visibility")
        self.scales.setCheckable(True)
        self.scales.setChecked(self.layer.hasScaleBasedVisibility())
        column = QVBoxLayout(self.scales)
        self.scale_range = QgsScaleRangeWidget()
        if self.canvas is not None:
            self.scale_range.setMapCanvas(self.canvas)
        self.scale_range.setScaleRange(self.layer.minimumScale(), self.layer.maximumScale())
        column.addWidget(self.scale_range)
        return self._page(layer, self.scales)

    @staticmethod
    def _path(path):
        """A path that can be long: in one line, read and copied but not changed."""
        line = QLineEdit(path)
        line.setReadOnly(True)
        line.setCursorPosition(0)
        return line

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
            value = context_value(editor)
            if value != before:
                try:
                    layer.set_context(name, value)
                    self.context[name] = (editor, value)
                except BridgeError as error:
                    problems.append("%s: %s" % (name, error))

        if abs(layer.opacity() - self.opacity.opacity()) >= 0.005:
            layer.setOpacity(self.opacity.opacity())
        layer.setScaleBasedVisibility(self.scales.isChecked())
        layer.setMinimumScale(self.scale_range.minimumScale())
        layer.setMaximumScale(self.scale_range.maximumScale())
        layer.triggerRepaint()
        self.browser.setHtml(information(layer))

        self.message.setText("\n".join(problems))
        self.message.setVisible(bool(problems))
        for problem in problems:
            QgsMessageLog.logMessage("%s: %s" % (layer.name(), problem), LOG, Qgis.MessageLevel.Warning)
        return not problems

    def accept(self):
        if self.apply():
            super().accept()
