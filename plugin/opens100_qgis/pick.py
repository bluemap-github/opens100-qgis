"""The pick report: the features and the grid values of the S-100 layers at a point of the map.

A click with the tool asks every S-100 layer shown on the map, the topmost first, and lists what
they give in a panel: a feature with its attributes (the names of the feature catalogue, an
enumeration with its listed value), the information types and the features it is associated
with; for a grid (S-102, S-104, S-111) the values under the point.
"""
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject
from qgis.gui import QgsMapToolEmitPoint, QgsVertexMarker
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QDockWidget, QHBoxLayout, QLabel, QToolButton, QTreeWidget, QTreeWidgetItem,
                                 QVBoxLayout, QWidget)

from .bridge import BridgeError
from .layer import S100Layer
from .report import feature_rows, position_text

# How far from the click a point or a line is picked, in pixels of the map.
REACH = 5


class PickPanel(QDockWidget):
    """The panel the reports are listed in. Its button turns the tool on and off, as the action does."""

    def __init__(self, parent=None, action=None):
        super().__init__("S-100 pick report", parent)
        self.setObjectName("OpenS100PickReport")
        self._place = QLabel("Turn the tool on, then click on an S-100 layer.")
        self._place.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._tree = QTreeWidget()
        self._tree.setColumnCount(2)
        self._tree.setHeaderLabels(["Item", "Value"])
        self._tree.setAlternatingRowColors(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        if action is not None:
            self._button = QToolButton()
            self._button.setObjectName("OpenS100PickButton")
            self._button.setDefaultAction(action)
            self._button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            top.addWidget(self._button)
        top.addWidget(self._place, 1)
        layout.addLayout(top)
        layout.addWidget(self._tree)
        self.setWidget(body)

    def show_reports(self, reports):
        """The reports of the layers at one point: [(name of the layer, report of bridge.View.pick)]."""
        self._tree.clear()
        features = 0
        for _, report in reports:
            for feature in report.get("features", []):
                item = self._add(self._tree.invisibleRootItem(), feature_rows(feature), heading=True)
                item.setExpanded(features == 0)
                features += 1
            for coverage in report.get("coverages", []):
                title = ("%s %s" % (coverage.get("product", ""), coverage.get("title", ""))).strip()
                rows = [(name, value, "", []) for name, value in coverage.get("rows", [])]
                self._add(self._tree.invisibleRootItem(), (title, coverage.get("dataset", ""), "", rows), heading=True).setExpanded(True)
        place = position_text(reports[0][1]) if reports else ""
        found = self._tree.topLevelItemCount()
        self._place.setText("%s   %s" % (place, "%d found" % found if found else "nothing here"))
        self._tree.resizeColumnToContents(0)

    def _add(self, parent, row, heading=False):
        name, value, code, rows = row
        item = QTreeWidgetItem(parent, [name, value])
        if code:
            item.setToolTip(0, code)
        if heading:
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
        for sub in rows:
            self._add(item, sub)
        item.setExpanded(not heading)
        return item


class PickTool(QgsMapToolEmitPoint):
    """A click on the map: the reports of the S-100 layers there, in the panel."""

    def __init__(self, canvas, panel, warn):
        super().__init__(canvas)
        self._canvas = canvas
        self._panel = panel
        self._warn = warn
        self._marker = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.canvasClicked.connect(self._picked)

    def reports(self, point):
        """[(name of the layer, report)] of the S-100 layers on the map at a point of the map."""
        to_layer = QgsCoordinateTransform(self._canvas.mapSettings().destinationCrs(),
                                          QgsCoordinateReferenceSystem("EPSG:3857"), QgsProject.instance())
        reach = self._canvas.mapUnitsPerPixel() * REACH
        at = to_layer.transform(point)
        beside = to_layer.transform(QgsPointXY(point.x() + reach, point.y()))
        above = to_layer.transform(QgsPointXY(point.x(), point.y() + reach))
        tolerance = max(abs(beside.x() - at.x()), abs(above.y() - at.y()))
        reports = []
        for layer in self._canvas.layers():
            if isinstance(layer, S100Layer) and layer.isValid():
                try:
                    report = layer.pick(at.x(), at.y(), tolerance)
                except BridgeError as error:
                    self._warn("%s: %s" % (layer.name(), error))
                    continue
                if report is not None:
                    reports.append((layer.name(), report))
        return reports

    def _picked(self, point, button):
        if button != Qt.MouseButton.LeftButton:
            return
        if self._marker is None:
            self._marker = QgsVertexMarker(self._canvas)
            self._marker.setIconType(QgsVertexMarker.IconType.ICON_CROSS)
            self._marker.setColor(QColor(255, 0, 255))
            self._marker.setIconSize(17)
            self._marker.setPenWidth(2)
        self._marker.setCenter(point)
        self._panel.show_reports(self.reports(point))
        self._panel.show()
        self._panel.raise_()

    def clear(self):
        if self._marker is not None:
            self._canvas.scene().removeItem(self._marker)
            self._marker = None

    def deactivate(self):
        self.clear()
        super().deactivate()
