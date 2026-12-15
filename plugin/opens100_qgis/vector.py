"""The vector mode: the drawing instructions of a dataset as vector layers QGIS draws itself.

The portrayal is OpenS100's (bridge.View.instructions): which symbol, line or fill a feature
gets, in which order. QGIS draws them, so a feature can be selected, its attributes read and
the map printed as vectors. A layer for each kind of instruction (areas, lines, points, texts);
a row is an instruction, not a feature: a feature with a symbol and a name has two rows.

What the layers are of is kept on their group of the layer tree (remember, remembered): the
dataset, the catalogues, the palette, the context parameters that were changed. The layers are
memory layers, which a project keeps without their rows: with what the group says they are
filled again (build with the layers there are) when the project is read, and when the palette
or a context parameter is changed.

Not drawn yet: hatches, the rays and arcs of a length on the ground (the full sectors of the
lights). The four layers are drawn one over the other, so the drawing priority orders the rows
of a layer only.
"""
import json
import math
import os
import re

from qgis.core import (
    Qgis,
    QgsFeature,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsGeometry,
    QgsExpressionContextUtils,
    QgsLineSymbol,
    QgsMarkerLineSymbolLayer,
    QgsMarkerSymbol,
    QgsNullSymbolRenderer,
    QgsPalLayerSettings,
    QgsPointPatternFillSymbolLayer,
    QgsPointXY,
    QgsProperty,
    QgsRuleBasedRenderer,
    QgsSimpleFillSymbolLayer,
    QgsSimpleLineSymbolLayer,
    QgsSimpleMarkerSymbolLayer,
    QgsSvgMarkerSymbolLayer,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QPointF, Qt
from qgis.PyQt.QtGui import QColor

from . import catalogues
from .bridge import BridgeError, View
from .resources import Resources

COMMON = "&field=feature:string&field=code:string&field=priority:integer&field=viewing_group:integer" \
         "&field=scale_minimum:integer&field=style:string"
# An instruction with a scale minimum is not drawn on a map of a smaller scale; one of a viewing
# group beyond the display mode of the layer (a variable of the layer) is not drawn.
LIMIT = "opens100_viewing_limit"
LIMITS = {"base": 20000, "standard": 30000, "all": None}
SHOWN = '("scale_minimum" IS NULL OR "scale_minimum" >= @map_scale)' \
        ' AND ("viewing_group" IS NULL OR @%s IS NULL OR "viewing_group" < @%s)' % (LIMIT, LIMIT)
# The angle of a symbol. QGIS takes an angle that comes from the rows as one from north and adds
# the rotation of the map to it: that is taken off again for a symbol turned from up the screen.
ANGLE = 'coalesce("rotation", 0) - if("north" = 1, 0, coalesce(@map_rotation, 0))'
UNKNOWN = "#ff00ff"   # a colour or a symbol the catalogue has not
# The layers, in the order they are drawn: kind, geometry, the fields of that kind, title.
KINDS = (
    ("area", "Polygon", "", "areas"),
    ("line", "MultiLineString", "", "lines"),
    ("point", "Point", "&field=rotation:double&field=north:integer", "points"),
    ("text", "Point", "&field=text:string&field=size:double&field=colour:string"
                      "&field=quadrant:integer&field=x:double&field=y:double&field=italic:integer", "texts"),
)
KIND = "opens100/vector"     # of a layer: which of KINDS it is
# Of a group of the layer tree: what its layers are of.
DATASET = "opens100/dataset"

_CAPS = {"Butt": Qt.PenCapStyle.FlatCap, "Round": Qt.PenCapStyle.RoundCap, "Square": Qt.PenCapStyle.SquareCap}
_JOINS = {"Miter": Qt.PenJoinStyle.MiterJoin, "Round": Qt.PenJoinStyle.RoundJoin, "Bevel": Qt.PenJoinStyle.BevelJoin}
# The quadrant of a label about its point: rows above, over, below; columns left, over, right.
_ROWS = {"Bottom": 0, "Center": 1, "Top": 2}
_COLUMNS = {"End": 0, "Center": 1, "Start": 2}


def _label_property(name):
    """QgsPalLayerSettings.Property.Size (QGIS 3.30 and later) or QgsPalLayerSettings.Size."""
    return getattr(getattr(QgsPalLayerSettings, "Property", QgsPalLayerSettings), name)


def _over_point():
    placement = getattr(Qgis, "LabelPlacement", None)
    return placement.OverPoint if placement is not None else QgsPalLayerSettings.OverPoint


class Builder:
    """The layers of one dataset, from its drawing instructions."""

    def __init__(self, name, resources):
        self.name = name
        self.resources = resources
        self.skipped = {}          # what is not drawn yet: kind -> how many
        self._symbols = {"area": {}, "line": {}, "point": {}}
        self._rows = {"area": [], "line": [], "point": [], "text": []}

    # Colours and symbols.

    def colour(self, colour):
        """A QColor of {"token": ..., "transparency": ...}."""
        token = (colour or {}).get("token", "")
        made = QColor(self.resources.colour(token) or UNKNOWN)
        made.setAlphaF(max(0.0, min(1.0, 1.0 - float((colour or {}).get("transparency") or 0))))
        return made

    def marker(self, reference, scale=1.0):
        """A marker of a symbol of the catalogue: its pivot is at the point."""
        symbol = self.resources.symbol(reference)
        if symbol is None:
            self._skip("symbol " + reference)
            layer = QgsSimpleMarkerSymbolLayer()
            layer.setColor(QColor(UNKNOWN))
            layer.setSize(2.0)
        else:
            layer = QgsSvgMarkerSymbolLayer(symbol.path)
            layer.setSize(symbol.width * scale)
            layer.setOffset(QPointF(symbol.x * scale, symbol.y * scale))
        marker = QgsMarkerSymbol()
        marker.changeSymbolLayer(0, layer)
        return marker

    def _point_symbol(self, key, instruction):
        symbol = instruction.get("symbol") or {}
        marker = self.marker(symbol.get("reference", ""), float(symbol.get("scaleFactor") or 1.0))
        marker.setDataDefinedAngle(QgsProperty.fromExpression(ANGLE))
        return marker

    def _made_symbol(self, key, size, body):
        """A marker of a picture made here (resources.Resources.drawing), turned as the row says."""
        layer = QgsSvgMarkerSymbolLayer(self.resources.drawing(key + self.resources.palette, size, size, body))
        layer.setSize(size)
        marker = QgsMarkerSymbol()
        marker.changeSymbolLayer(0, layer)
        marker.setDataDefinedAngle(QgsProperty.fromExpression(ANGLE))
        return marker

    def _pens(self, styles):
        """The pens of line styles as attributes of SVG elements, and the widest of them."""
        pens = []
        for style in styles or []:
            if style.get("type") != "lineStyle":
                continue   # OpenS100 draws those only
            colour = self.colour(style.get("color"))
            width = float(style.get("width") or 0.32)
            pen = 'fill="none" stroke="%s" stroke-opacity="%g" stroke-width="%g"' % (
                colour.name(), colour.alphaF(), width)
            dashes = style.get("dashes") or []
            interval = float(style.get("intervalLength") or 0)
            if dashes and interval > float(dashes[0].get("length") or 0) > 0:
                # As OpenS100 draws them: the first dash, then the rest of the interval.
                length = float(dashes[0]["length"])
                pen += ' stroke-dasharray="%g %g"' % (length, interval - length)
            pens.append((pen, width))
        return pens

    def _ray(self, length, style):
        """A line upwards from the pivot as SVG: a filled bar for every dash.

        Not a stroked line: QGIS draws nothing of an upright line when the marker is turned
        (a picture with no width).
        """
        colour = self.colour(style.get("color"))
        width = float(style.get("width") or 0.32)
        dashes = style.get("dashes") or []
        interval = float(style.get("intervalLength") or 0)
        dash = float(dashes[0].get("length") or 0) if dashes else 0
        if not 0 < dash < interval:
            dash, interval = length, length   # a full line
        bars = []
        start = 0.0
        while start < length:
            end = min(start + dash, length)
            bars.append('<rect x="%g" y="%g" width="%g" height="%g" fill="%s" fill-opacity="%g" stroke="none"/>'
                        % (-width / 2, -end, width, end - start, colour.name(), colour.alphaF()))
            start += interval
        return "".join(bars)

    def _add_ray(self, instruction, shape, common):
        """A line from the point, of a length on the paper, in a direction from north."""
        length = float(instruction.get("length") or 0)
        pens = self._pens(instruction.get("styles"))
        if length <= 0 or not pens:
            self._skip("augmentedRay")
            return
        key = "ray %g %s" % (length, _style_key("line", instruction))
        if key not in self._symbols["point"]:
            size = 2 * (length + max(width for _, width in pens))
            body = "".join(self._ray(length, style) for style in instruction.get("styles") or []
                           if style.get("type") == "lineStyle")
            self._symbols["point"][key] = self._made_symbol(key, size, body)
        for position in shape["parts"][0]:
            self._rows["point"].append((QgsGeometry.fromPointXY(QgsPointXY(*position)),
                                        common + [key, float(instruction.get("direction") or 0.0), 1]))

    def _add_path(self, instruction, shape, common):
        """Arcs about the point, of a radius on the paper, from an angle from north."""
        pens = self._pens(instruction.get("styles"))
        path = instruction.get("path") or {}
        arcs = [arc for arc in path.get("arcByRadius") or [] if arc.get("sector") and float(arc.get("radius") or 0) > 0]
        if path.get("polylines") or path.get("arc3Points") or path.get("annulus"):
            self._skip("augmentedPath of lines or rings")
        if not arcs or not pens:
            self._skip("augmentedPath")
            return
        for arc in arcs:
            radius = float(arc["radius"])
            extent = float(arc["sector"].get("angularDistance") or 0)
            key = "arc %g %g %s" % (radius, extent, _style_key("line", instruction))
            if key not in self._symbols["point"]:
                size = 2 * (radius + max(width for _, width in pens))
                if abs(extent) >= 360:
                    shape_text = '<circle cx="0" cy="0" r="%g" %%s/>' % radius
                else:
                    # From north (up), clockwise for a positive extent.
                    end = math.radians(extent)
                    shape_text = '<path d="M 0,%g A %g,%g 0 %d %d %g,%g" %%s/>' % (
                        -radius, radius, radius, 1 if abs(extent) > 180 else 0, 1 if extent >= 0 else 0,
                        radius * math.sin(end), -radius * math.cos(end))
                body = "".join(shape_text % pen for pen, _ in pens)
                self._symbols["point"][key] = self._made_symbol(key, size, body)
            for position in shape["parts"][0]:
                self._rows["point"].append((QgsGeometry.fromPointXY(QgsPointXY(*position)),
                                            common + [key, float(arc["sector"].get("startAngle") or 0.0), 1]))

    def _line_symbol(self, key, instruction):
        line = QgsLineSymbol()
        line.deleteSymbolLayer(0)
        for style in instruction.get("styles") or []:
            if style.get("type") != "lineStyle":
                self._skip("line style " + str(style.get("type")))
                continue
            layer = QgsSimpleLineSymbolLayer(self.colour(style.get("color")), float(style.get("width") or 0.32))
            layer.setPenCapStyle(_CAPS.get(style.get("capStyle"), Qt.PenCapStyle.FlatCap))
            layer.setPenJoinStyle(_JOINS.get(style.get("joinStyle"), Qt.PenJoinStyle.MiterJoin))
            pattern = _dashes(style)
            if pattern:
                layer.setUseCustomDashPattern(True)
                layer.setCustomDashVector(pattern)
                layer.setDashPatternOffset(-float(sorted(
                    dash.get("start") or 0 for dash in style["dashes"])[0]))
            line.appendSymbolLayer(layer)
            # The symbols of the style: each once an interval, at its place in it, turned with the line.
            interval = float(style.get("intervalLength") or 0)
            for placed in style.get("symbols") or []:
                if interval <= 0:
                    self._skip("symbols along a line with no interval")
                    break
                marker = self.marker(placed.get("reference", ""), float(placed.get("scaleFactor") or 1.0))
                marker.setAngle(float(placed.get("rotation") or 0.0))
                along = QgsMarkerLineSymbolLayer(True, interval)
                along.setOffsetAlongLine(float(placed.get("position") or 0.0))
                along.setSubSymbol(marker)
                line.appendSymbolLayer(along)
        return line if line.symbolLayerCount() else None

    def _area_symbol(self, key, instruction):
        fill = instruction.get("fill") or {}
        kind = fill.get("type")
        if kind == "colorFill":
            layer = QgsSimpleFillSymbolLayer(self.colour(fill.get("color")))
            layer.setStrokeStyle(Qt.PenStyle.NoPen)
        elif kind == "areaFillReference" and self.resources.area_fill(fill.get("reference", "")):
            pattern = self.resources.area_fill(fill["reference"])
            layer = QgsPointPatternFillSymbolLayer()
            layer.setDistanceX(abs(pattern.v1[0]) or abs(pattern.v2[0]) or 10.0)
            layer.setDistanceY(abs(pattern.v2[1]) or abs(pattern.v1[1]) or 10.0)
            layer.setSubSymbol(self.marker(pattern.symbol))
        else:
            self._skip("area fill " + str(fill.get("reference") or kind))
            return None
        symbol = QgsFillSymbol()
        symbol.changeSymbolLayer(0, layer)
        return symbol

    def _skip(self, what):
        self.skipped[what] = self.skipped.get(what, 0) + 1

    # Rows.

    def add(self, item):
        """One instruction of bridge.View.instructions."""
        instruction = item.get("instruction") or {}
        shape = item.get("shape")
        kind = instruction.get("type")
        if kind not in self._rows and kind not in ("augmentedRay", "augmentedPath"):
            if kind != "null":
                self._skip(str(kind))
            return
        if not shape or not any(shape.get("parts") or []):
            return
        groups = instruction.get("viewingGroups") or []
        common = [instruction.get("featureReference", ""), item.get("code", ""),
                  int(instruction.get("drawingPriority") or 0), groups[0] if groups else None,
                  _scale(instruction.get("scaleMinimum"))]

        if kind == "text":
            self._add_text(instruction, shape, common)
            return
        if kind == "augmentedRay":
            self._add_ray(instruction, shape, common)
            return
        if kind == "augmentedPath":
            self._add_path(instruction, shape, common)
            return
        key = _style_key(kind, instruction)
        symbols = self._symbols[kind]
        if key not in symbols:
            make = {"area": self._area_symbol, "line": self._line_symbol, "point": self._point_symbol}[kind]
            symbols[key] = make(key, instruction)
        if symbols[key] is None:
            return
        if kind == "point":
            symbol = instruction.get("symbol") or {}
            for position in shape["parts"][0]:
                self._rows[kind].append((QgsGeometry.fromPointXY(QgsPointXY(*position)),
                                         common + [key, float(symbol.get("rotation") or 0.0),
                                                   1 if symbol.get("rotationCRS") == "GeographicCRS" else 0]))
        elif kind == "line":
            lines = [[QgsPointXY(*position) for position in part] for part in shape["parts"] if len(part) > 1]
            if lines:
                self._rows[kind].append((QgsGeometry.fromMultiPolylineXY(lines), common + [key]))
        else:
            rings = [[QgsPointXY(*position) for position in part] for part in shape["parts"] if len(part) > 2]
            if rings:
                self._rows[kind].append((QgsGeometry.fromPolygonXY(rings), common + [key]))

    def _add_text(self, instruction, shape, common):
        point = instruction.get("textPoint") or {}
        elements = point.get("elements") or []
        if not elements or not elements[0].get("text"):
            return
        element = elements[0]   # OpenS100 draws the first one
        offset = point.get("offset") or {}
        quadrant = _ROWS.get(point.get("verticalAlignment"), 1) * 3 + _COLUMNS.get(point.get("horizontalAlignment"), 2)
        values = common + ["text", element["text"], float(element.get("bodySize") or 10.0),
                           self.colour(element.get("fontColor") or {"token": "CHBLK"}).name(), quadrant,
                           float(offset.get("x") or 0.0), -float(offset.get("y") or 0.0),
                           1 if element.get("fontSlant") not in (None, "Upright") else 0]
        for position in shape["parts"][0]:
            self._rows["text"].append((QgsGeometry.fromPointXY(QgsPointXY(*position)), values))

    # Layers.

    def layers(self, existing=None):
        """The layers, in the order they are drawn: areas, lines, points, texts.

        existing: {kind: layer} of layers made here before; those are filled again (their rows,
        their symbols) and stay what they are in the project. A kind with no layer yet gets a
        new one when it has rows.
        """
        made = []
        for kind, geometry, more, title in KINDS:
            rows = self._rows[kind]
            source = geometry + "?crs=EPSG:4326" + COMMON + more
            layer = (existing or {}).get(kind)
            if layer is not None and not _usable(layer, source):
                layer = None
            if layer is None:
                if not rows:
                    continue
                layer = QgsVectorLayer(source, "%s %s" % (self.name, title), "memory")
                layer.setCustomProperty(KIND, kind)
                if kind == "text":
                    layer.setLabelsEnabled(True)
            else:
                layer.dataProvider().truncate()
            features = []
            for shape, values in rows:
                feature = QgsFeature(layer.fields())
                feature.setGeometry(shape)
                feature.setAttributes(values)
                features.append(feature)
            layer.dataProvider().addFeatures(features)
            layer.updateExtents()
            if kind == "text":
                layer.setRenderer(QgsNullSymbolRenderer())
                layer.setLabeling(QgsVectorLayerSimpleLabeling(_labels()))
            else:
                layer.setRenderer(self._renderer(kind))
            layer.triggerRepaint()
            made.append(layer)
        return made

    def _renderer(self, kind):
        # A rule for each symbol, under one that looks at the scale.
        root = QgsRuleBasedRenderer.Rule(None)
        scale = QgsRuleBasedRenderer.Rule(None, 0, 0, SHOWN, "shown")
        root.appendChild(scale)
        for key, symbol in sorted(self._symbols[kind].items()):
            if symbol is not None:
                scale.appendChild(QgsRuleBasedRenderer.Rule(
                    symbol, 0, 0, '"style" = \'%s\'' % key.replace("'", "''"), key))
        renderer = QgsRuleBasedRenderer(root)
        # Within the layer, in the order of the drawing priority.
        renderer.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause("priority", True)]))
        renderer.setOrderByEnabled(True)
        return renderer


def _usable(layer, source):
    """Whether a layer of the project is a memory layer with the fields of that source."""
    return (isinstance(layer, QgsVectorLayer) and layer.isValid() and layer.providerType() == "memory"
            and [field.name() for field in layer.fields()] == re.findall(r"field=(\w+):", source))


def _scale(value):
    """A scale minimum, or None for none: the rules give the largest number for "at every scale"."""
    return int(value) if value and 0 < int(value) < 2147483647 else None


def _dashes(style):
    """The dashes of a line style as lengths drawn and not drawn, from the first dash; [] for a full line."""
    dashes = sorted(style.get("dashes") or [], key=lambda dash: dash.get("start") or 0)
    interval = float(style.get("intervalLength") or 0)
    if not dashes or interval <= 0:
        return []
    pattern = []
    for index, dash in enumerate(dashes):
        start = float(dash.get("start") or 0)
        length = float(dash.get("length") or 0)
        following = float(dashes[index + 1].get("start") or 0) if index + 1 < len(dashes) \
            else interval + float(dashes[0].get("start") or 0)
        gap = following - start - length
        if length <= 0 or gap <= 0:
            return []
        pattern += [length, gap]
    return pattern


def _style_key(kind, instruction):
    """What tells one symbol of a layer from another; it is the label of the legend too."""
    if kind == "point":
        symbol = instruction.get("symbol") or {}
        scale = float(symbol.get("scaleFactor") or 1.0)
        return symbol.get("reference", "") + ("" if scale == 1.0 else " x%g" % scale)
    if kind == "area":
        fill = instruction.get("fill") or {}
        if fill.get("type") == "colorFill":
            colour = fill.get("color") or {}
            transparency = float(colour.get("transparency") or 0)
            return colour.get("token", "") + ("" if not transparency else " %g%%" % (100 * (1 - transparency)))
        return str(fill.get("reference") or fill.get("type"))
    parts = []
    for style in instruction.get("styles") or []:
        colour = style.get("color") or {}
        part = "%s %g" % (colour.get("token", ""), float(style.get("width") or 0))
        if style.get("name"):
            part = style["name"] + " " + part
        if style.get("dashes"):
            part += " dashed %g:" % float(style.get("intervalLength") or 0) + ",".join(
                "%g+%g" % (float(dash.get("start") or 0), float(dash.get("length") or 0)) for dash in style["dashes"])
        if style.get("capStyle") not in (None, "Butt") or style.get("joinStyle") not in (None, "Miter"):
            part += " %s/%s" % (style.get("capStyle"), style.get("joinStyle"))
        parts.append(part)
    return " | ".join(parts)


def _labels():
    """The texts: each as its row says (size, colour, where it is about its point)."""
    settings = QgsPalLayerSettings()
    settings.fieldName = "text"
    settings.placement = _over_point()
    text = QgsTextFormat()
    text.setSize(10.0)
    settings.setFormat(text)
    properties = settings.dataDefinedProperties()
    properties.setProperty(_label_property("Size"), QgsProperty.fromField("size"))
    properties.setProperty(_label_property("Color"), QgsProperty.fromField("colour"))
    properties.setProperty(_label_property("Italic"), QgsProperty.fromField("italic"))
    properties.setProperty(_label_property("OffsetQuad"), QgsProperty.fromField("quadrant"))
    properties.setProperty(_label_property("Show"), QgsProperty.fromExpression(SHOWN))
    properties.setProperty(_label_property("OffsetXY"), QgsProperty.fromExpression('array("x", "y")'))
    settings.setDataDefinedProperties(properties)
    return settings


def build(name, instructions, portrayal, palette="Day", existing=None):
    """The vector layers of a dataset and what was not drawn ({kind: how many}).

    instructions: bridge.View.instructions(). portrayal: the portrayal catalogue (its
    directory or portrayal_catalogue.xml). existing: {kind: layer} of layers made here before,
    which are filled again. The layers are in the order they are drawn.
    """
    builder = Builder(name, Resources(portrayal, palette))
    for item in instructions:
        builder.add(item)
    return builder.layers(existing), builder.skipped


def portray(dataset, catalogue, context=None):
    """The drawing instructions of a dataset with context parameters. Raises BridgeError.

    (instructions, parameters, refused): bridge.View.instructions(), every context parameter
    of the catalogue with its value, and {name: why} of those of context the catalogue did not take.
    """
    refused = {}
    view = View()
    try:
        view.add_catalogue(catalogue.features, catalogue.portrayal)
        for name, value in sorted((context or {}).items()):
            try:
                view.set_context(name, value)
            except BridgeError as error:
                refused[name] = str(error)
        view.add_dataset(dataset)
        return view.instructions(dataset_name(dataset)), view.context(), refused
    finally:
        view.close()


def dataset_name(path):
    """The name OpenS100 knows a dataset by."""
    return os.path.basename(path)


def is_vector(layer):
    """Whether a layer of the project is one made here."""
    return bool(layer.customProperty(KIND))


def set_display(layer, name, value):
    """A display setting of the plugin for a layer made here: "mode" (base, standard, all) or "text"."""
    if name == "mode" and value in LIMITS:
        QgsExpressionContextUtils.setLayerVariable(layer, LIMIT, LIMITS[value])
        layer.triggerRepaint()
    elif name == "text" and layer.customProperty(KIND) == "text":
        layer.setLabelsEnabled(value in (True, "true"))
        layer.triggerRepaint()


# The group of the layer tree the layers of a dataset are in.

def remember(group, project, dataset=None, catalogue=None, palette=None, context=None):
    """Keeps on a group what its layers are of; what is None stays as it was.

    The project keeps the properties of a group. The dataset is kept as the project writes a
    path too (beside the project, when it keeps its paths so): see saved_paths.
    """
    if dataset is not None:
        group.setCustomProperty(DATASET, dataset)
        group.setCustomProperty(DATASET + "Saved", project.writePath(dataset))
    if catalogue is not None:
        # As layer.S100Layer.writeXml: the catalogues of the plugin by product and version.
        group.setCustomProperty("opens100/product", catalogue.product)
        group.setCustomProperty("opens100/catalogueVersion", catalogue.version if catalogue.bundled else "")
        group.setCustomProperty("opens100/featureCatalogue", "" if catalogue.bundled else catalogue.features)
        group.setCustomProperty("opens100/portrayalCatalogue", "" if catalogue.bundled else catalogue.portrayal)
    if palette is not None:
        group.setCustomProperty("opens100/palette", palette)
    if context is not None:
        group.setCustomProperty("opens100/context", json.dumps(context, sort_keys=True))


def saved_paths(project):
    """The datasets of the groups as the project writes paths now (it has another file name)."""
    for group in groups(project):
        group.setCustomProperty(DATASET + "Saved", project.writePath(group.customProperty(DATASET)))


def remembered(group, project):
    """{"dataset", "catalogue" (catalogues.Catalogue or None), "palette", "context"} of a group, or None."""
    dataset = group.customProperty(DATASET) or ""
    if not dataset:
        return None
    # A project moved with its datasets: the path from where the project is now.
    saved = group.customProperty(DATASET + "Saved") or ""
    beside = project.readPath(saved) if saved else ""
    if beside and os.path.isfile(beside):
        dataset = beside
    product = group.customProperty("opens100/product") or catalogues.product_of(dataset) or ""
    version = group.customProperty("opens100/catalogueVersion") or ""
    if version:
        # A version the plugin no longer has: the one the dataset says, or the newest.
        catalogue = catalogues.bundled(product, version) or catalogues.choose(dataset, product)
    elif group.customProperty("opens100/portrayalCatalogue"):
        catalogue = catalogues.Catalogue(group.customProperty("opens100/featureCatalogue") or "",
                                         group.customProperty("opens100/portrayalCatalogue"), product, "", False)
    else:
        catalogue = None
    try:
        context = dict(json.loads(group.customProperty("opens100/context") or "{}"))
    except ValueError:
        context = {}
    return {"dataset": dataset, "catalogue": catalogue, "context": context,
            "palette": group.customProperty("opens100/palette") or "Day"}


def groups(project):
    """The groups of the layer tree of a project that are of a dataset."""
    found = []

    def look(node):
        for child in node.children():
            if hasattr(child, "findGroups"):   # a group
                if child.customProperty(DATASET):
                    found.append(child)
                look(child)

    look(project.layerTreeRoot())
    return found


def group_of(layer, project):
    """The group of a dataset a layer is in, or None."""
    node = project.layerTreeRoot().findLayer(layer.id()) if layer is not None else None
    parent = node.parent() if node is not None else None
    return parent if parent is not None and parent.customProperty(DATASET) else None


def layers_of(group):
    """{kind: layer} of the layers made here that are in a group."""
    found = {}
    for node in group.findLayers():
        layer = node.layer()
        if layer is not None and node.parent() is group and is_vector(layer):
            found.setdefault(layer.customProperty(KIND), layer)
    return found


def draw(group, project, instructions):
    """Fills the layers of a group from drawing instructions, in the palette of the group.

    The layers there are stay what they are in the project (their place, whether they are shown,
    the display mode); a kind with rows and no layer gets one. What was not drawn ({kind: how many}).
    """
    state = remembered(group, project)
    before = layers_of(group)
    name = os.path.splitext(os.path.basename(state["dataset"]))[0]
    layers, skipped = build(name, instructions, state["catalogue"].portrayal, state["palette"], before)
    # The first of a group is drawn over the others.
    position = 0
    limit = next((QgsExpressionContextUtils.layerScope(layer).variable(LIMIT) for layer in before.values()), None)
    for layer in reversed(layers):
        node = group.findLayer(layer.id())
        if node is None:
            if before and limit is not None:
                QgsExpressionContextUtils.setLayerVariable(layer, LIMIT, limit)
            project.addMapLayer(layer, False)
            node = group.insertLayer(position, layer)
        position = group.children().index(node) + 1
    for kind, layer in before.items():
        if layer not in layers:   # not a layer that could be filled: there is a new one in its place
            project.removeMapLayer(layer.id())
    return skipped
