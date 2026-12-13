"""An S-100 dataset as a QGIS layer, drawn by OpenS100 with the catalogues of its product.

The layer is in EPSG:3857, the Mercator OpenS100 draws in. In a project of that CRS the picture
is drawn for exactly the range and the pixels of the map; in a project of another CRS the picture
is drawn for the range that holds the map and laid over it, which is right only where the two
projections differ little over the map.
"""
import os

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsMapLayerLegend,
    QgsMapLayerRenderer,
    QgsMessageLog,
    QgsPluginLayer,
    QgsPluginLayerType,
    QgsPointXY,
    QgsRectangle,
    QgsSimpleLegendNode,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QRectF, QSize, Qt
from qgis.PyQt.QtGui import QIcon, QImage

from . import catalogues
from .bridge import MODES, PALETTES, BridgeError, View

LOG = "OpenS100"
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.svg")

# The display settings a layer keeps in the project, and what they are when it is new.
DISPLAY_DEFAULTS = {
    "palette": "Day",
    "mode": "all",
    "text": "true",
    "applyScaleMin": "true",
}


class S100LayerRenderer(QgsMapLayerRenderer):
    """Draws one frame of a layer. Made on the main thread, run on a thread of the map job."""

    def __init__(self, layer, context):
        super().__init__(layer.id(), context)
        # The view is kept by the renderer: the layer may be gone before the frame is drawn.
        self._view = layer.view()
        self._opacity = layer.opacity()

    def render(self):
        if self._view is None:
            return True
        context = self.renderContext()
        painter = context.painter()
        to_pixel = context.mapToPixel()
        transform = context.coordinateTransform()
        ratio = context.devicePixelRatio() if hasattr(context, "devicePixelRatio") else 1.0
        dots_per_inch = context.scaleFactor() * 25.4 * ratio

        if transform.isShortCircuited() and to_pixel.mapRotation() == 0:
            # The map is in the CRS of the layer: the picture is the map, pixel for pixel.
            extent = context.mapExtent()
        else:
            # The range of the layer's CRS that holds the map.
            extent = context.extent()
        if extent.isEmpty() or not extent.isFinite():
            return True

        # Where the range is on the device.
        corners = []
        for x, y in ((extent.xMinimum(), extent.yMaximum()), (extent.xMaximum(), extent.yMinimum())):
            point = QgsPointXY(x, y)
            if not transform.isShortCircuited():
                point = transform.transform(point)
            corners.append(to_pixel.transform(point))
        target = QRectF(corners[0].x(), corners[0].y(), corners[1].x() - corners[0].x(), corners[1].y() - corners[0].y()).normalized()
        if target.width() < 1 or target.height() < 1:
            return True

        width = max(1, min(16384, int(round(target.width() * ratio))))
        # The pixels of the picture are square in the CRS of the layer.
        height = max(1, min(16384, int(round(width * extent.height() / extent.width()))))

        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        if image.isNull():
            return False
        if context.renderingStopped():
            return True
        try:
            self._view.render_into(int(image.bits()), image.bytesPerLine(),
                                   (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()),
                                   width, height, dots_per_inch)
        except BridgeError as error:
            QgsMessageLog.logMessage(str(error), LOG, Qgis.MessageLevel.Warning)
            return False
        if context.renderingStopped():
            return True

        painter.save()
        painter.setOpacity(self._opacity)
        painter.drawImage(target, image)
        painter.restore()
        return True


class S100LegendEntry(QgsSimpleLegendNode):
    """The one entry of the legend of a layer: the icon."""

    def data(self, role):
        if role == Qt.ItemDataRole.DecorationRole:
            # The layer tree takes the picture of an entry shown in the place of the icon of
            # the layer as a pixmap; an icon is not shown.
            return QIcon(ICON).pixmap(QSize(16, 16))
        return super().data(role)


class S100LayerLegend(QgsMapLayerLegend):
    """The picture next to the name of the layer in the layer tree.

    A plugin layer has no legend of its own, and so no icon. One entry with no label is shown
    by QGIS in the place of the icon of the layer.
    """

    def __init__(self):
        super().__init__()
        self._entries = []

    def createLayerTreeModelLegendNodes(self, node):
        entry = S100LegendEntry(node, "")
        entry.setEmbeddedInParent(True)
        # The layer tree owns the entry and deletes it. The Python object is kept as long as
        # that has not happened: without it QGIS would call an entry that is gone.
        sip.transferto(entry, None)
        self._entries = [kept for kept in self._entries if not sip.isdeleted(kept)] + [entry]
        return [entry]


class S100Layer(QgsPluginLayer):
    LAYER_TYPE = "opens100"

    def __init__(self, name="S-100"):
        super().__init__(S100Layer.LAYER_TYPE, name)
        self.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
        self._view = None
        self._dataset = ""
        self._catalogue = None
        self._display = dict(DISPLAY_DEFAULTS)
        self._context = {}
        self.setLegend(S100LayerLegend())
        self.setValid(False)

    # What the layer shows.

    def open(self, dataset, catalogue):
        """Opens the dataset with catalogues of its product (catalogues.Catalogue). Raises BridgeError.

        Called again with other catalogues, the layer is drawn with those.
        """
        view = View()
        view.add_catalogue(catalogue.features, catalogue.portrayal)
        for name, value in self._display.items():
            view.set_display(name, value)
        for name, value in self._context.items():
            try:
                view.set_context(name, value)
            except BridgeError:
                pass   # a parameter of another version of the catalogue
        view.add_dataset(dataset)
        xmin, ymin, xmax, ymax = view.extent()

        self._view = view
        self._dataset = dataset
        self._catalogue = catalogue
        self.setExtent(QgsRectangle(xmin, ymin, xmax, ymax))
        self.setValid(True)
        self.triggerRepaint()

    def view(self):
        return self._view

    def dataset(self):
        return self._dataset

    def catalogue(self):
        """The catalogues the layer is drawn with (catalogues.Catalogue), or None."""
        return self._catalogue

    def display(self, name):
        return self._display.get(name)

    def set_display(self, name, value):
        """A display setting of bridge.View.set_display; the layer is drawn again."""
        value = "true" if value is True else "false" if value is False else str(value)
        if self._view is not None:
            self._view.set_display(name, value)
        self._display[name] = value
        self.triggerRepaint()

    def context_parameters(self):
        return self._view.context() if self._view is not None else {}

    def set_context(self, name, value):
        """A context parameter of the portrayal catalogue; the rules run again."""
        if self._view is not None:
            self._view.set_context(name, value)
            self._view.portray()
        self._context[name] = str(value)
        self.triggerRepaint()

    def pick(self, x, y, tolerance):
        """The pick report (bridge.View.pick) of a point of EPSG:3857, or None with no dataset."""
        return self._view.pick(x, y, tolerance) if self._view is not None else None

    def geometry(self, dataset, feature):
        """The shape (bridge.View.geometry) of a feature of the pick report, or None with no dataset."""
        return self._view.geometry(dataset, feature) if self._view is not None else None

    # QgsMapLayer.

    def createMapRenderer(self, context):
        return S100LayerRenderer(self, context)

    def setTransformContext(self, context):
        pass

    def clone(self):
        layer = S100Layer(self.name())
        layer._display = dict(self._display)
        layer._context = dict(self._context)
        if self._dataset:
            try:
                layer.open(self._dataset, self._catalogue)
            except BridgeError as error:
                QgsMessageLog.logMessage(str(error), LOG, Qgis.MessageLevel.Warning)
        return layer

    def writeXml(self, node, document, context):
        element = node.toElement()
        element.setAttribute("type", "plugin")
        element.setAttribute("name", S100Layer.LAYER_TYPE)
        element.setAttribute("dataset", context.pathResolver().writePath(self._dataset))
        if self._catalogue is not None:
            # Catalogues of the plugin are kept by product and version: the plugin may be
            # somewhere else when the project is read.
            element.setAttribute("product", self._catalogue.product)
            if self._catalogue.bundled:
                element.setAttribute("catalogueVersion", self._catalogue.version)
            else:
                element.setAttribute("featureCatalogue", context.pathResolver().writePath(self._catalogue.features))
                element.setAttribute("portrayalCatalogue", context.pathResolver().writePath(self._catalogue.portrayal))
        for name, value in self._display.items():
            element.setAttribute("display-" + name, value)
        for name, value in self._context.items():
            element.setAttribute("context-" + name, value)
        return True

    def readXml(self, node, context):
        element = node.toElement()
        attributes = element.attributes()
        for i in range(attributes.count()):
            attribute = attributes.item(i).toAttr()
            if attribute.name().startswith("display-"):
                self._display[attribute.name()[len("display-"):]] = attribute.value()
            elif attribute.name().startswith("context-"):
                self._context[attribute.name()[len("context-"):]] = attribute.value()
        dataset = context.pathResolver().readPath(element.attribute("dataset"))
        product = element.attribute("product") or catalogues.product_of(dataset) or ""
        version = element.attribute("catalogueVersion")
        if version:
            # A version the plugin no longer has: the one the dataset says, or the newest.
            catalogue = catalogues.bundled(product, version) or catalogues.choose(dataset, product)
        else:
            catalogue = catalogues.Catalogue(
                context.pathResolver().readPath(element.attribute("featureCatalogue")),
                context.pathResolver().readPath(element.attribute("portrayalCatalogue")), product, "", False)
        try:
            if catalogue is None:
                raise BridgeError("the plugin has no catalogues of S-%s" % product)
            self.open(dataset, catalogue)
        except BridgeError as error:
            QgsMessageLog.logMessage("%s: %s" % (os.path.basename(dataset), error), LOG, Qgis.MessageLevel.Warning)
            self.setValid(False)
        return True


class S100LayerType(QgsPluginLayerType):
    """Makes the layers of a project that is read."""

    def __init__(self):
        super().__init__(S100Layer.LAYER_TYPE)

    def createLayer(self, uri=None):
        return S100Layer()

    def showLayerProperties(self, layer):
        from qgis.utils import iface

        from .properties import S100LayerProperties
        dialog = S100LayerProperties(layer, iface.mainWindow() if iface is not None else None,
                                     iface.mapCanvas() if iface is not None else None)
        dialog.exec()
        return True


__all__ = ["S100Layer", "S100LayerType", "S100LayerRenderer", "PALETTES", "MODES"]
