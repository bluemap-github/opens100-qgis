"""The vector mode: the drawing instructions of a dataset as vector layers QGIS draws itself.

The portrayal is OpenS100's (bridge.View.instructions): which symbol, line or fill a feature
gets, in which order. QGIS draws them, so a feature can be selected, its attributes read and
the map printed as vectors. A layer for each kind of instruction (areas, lines, points, texts);
a row is an instruction, not a feature: a feature with a symbol and a name has two rows.

This is the first step. Not drawn yet: the symbols along a line, the sectors of the lights
(augmented rays and paths), hatches. Not looked at yet: the display mode, the palette (Day),
the context parameters (those of the catalogue). The four layers are drawn
one over the other, so the drawing priority orders the rows of a layer only.
"""
import os

from qgis.core import (
    Qgis,
    QgsFeature,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsGeometry,
    QgsLineSymbol,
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

from .resources import Resources

COMMON = "&field=feature:string&field=code:string&field=priority:integer&field=viewing_group:integer" \
         "&field=scale_minimum:integer&field=style:string"
# An instruction with a scale minimum is not drawn on a map of a smaller scale.
IN_SCALE = '"scale_minimum" IS NULL OR "scale_minimum" >= @map_scale'
UNKNOWN = "#ff00ff"   # a colour or a symbol the catalogue has not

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
        marker.setDataDefinedAngle(QgsProperty.fromField("rotation"))
        return marker

    def _line_symbol(self, key, instruction):
        line = QgsLineSymbol()
        line.deleteSymbolLayer(0)
        for style in instruction.get("styles") or []:
            if style.get("type") != "lineStyle":
                self._skip("line style " + str(style.get("type")))
                continue
            if style.get("symbols"):
                self._skip("symbols along a line")
            layer = QgsSimpleLineSymbolLayer(self.colour(style.get("color")), float(style.get("width") or 0.32))
            layer.setPenCapStyle(_CAPS.get(style.get("capStyle"), Qt.PenCapStyle.FlatCap))
            layer.setPenJoinStyle(_JOINS.get(style.get("joinStyle"), Qt.PenJoinStyle.MiterJoin))
            pattern = _dashes(style)
            if pattern:
                layer.setUseCustomDashPattern(True)
                layer.setCustomDashVector(pattern)
            line.appendSymbolLayer(layer)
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
        if kind not in self._rows:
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
                                         common + [key, float(symbol.get("rotation") or 0.0)]))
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

    def layers(self):
        """The layers that have rows, in the order they are drawn: areas, lines, points, texts."""
        made = []
        for kind, geometry, more, title in (
                ("area", "Polygon", "", "areas"),
                ("line", "MultiLineString", "", "lines"),
                ("point", "Point", "&field=rotation:double", "points"),
                ("text", "Point", "&field=text:string&field=size:double&field=colour:string"
                                  "&field=quadrant:integer&field=x:double&field=y:double&field=italic:integer", "texts")):
            rows = self._rows[kind]
            if not rows:
                continue
            layer = QgsVectorLayer(geometry + "?crs=EPSG:4326" + COMMON + more, "%s %s" % (self.name, title), "memory")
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
                layer.setLabelsEnabled(True)
            else:
                layer.setRenderer(self._renderer(kind))
            layer.setCustomProperty("opens100/vector", kind)
            made.append(layer)
        return made

    def _renderer(self, kind):
        # A rule for each symbol, under one that looks at the scale.
        root = QgsRuleBasedRenderer.Rule(None)
        scale = QgsRuleBasedRenderer.Rule(None, 0, 0, IN_SCALE, "in scale")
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
    properties.setProperty(_label_property("Show"), QgsProperty.fromExpression(IN_SCALE))
    properties.setProperty(_label_property("OffsetXY"), QgsProperty.fromExpression('array("x", "y")'))
    settings.setDataDefinedProperties(properties)
    return settings


def build(name, instructions, portrayal, palette="Day"):
    """The vector layers of a dataset and what was not drawn ({kind: how many}).

    instructions: bridge.View.instructions(). portrayal: the portrayal catalogue (its
    directory or portrayal_catalogue.xml). The layers are in the order they are drawn.
    """
    builder = Builder(name, Resources(portrayal, palette))
    for item in instructions:
        builder.add(item)
    return builder.layers(), builder.skipped


def dataset_name(path):
    """The name OpenS100 knows a dataset by."""
    return os.path.basename(path)
