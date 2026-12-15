"""What a portrayal catalogue has for drawing: the colours, the symbols, the area fills.

Nothing of QGIS or Qt is used here. The symbols of a catalogue are SVG files that name their
colours by a class (class="sl f0 sCHMGD": the stroke is the colour CHMGD of the palette) and
leave the colours to a style sheet beside them; QGIS reads no style sheet. symbol() writes
each symbol once, with the colours of the palette in it, in a directory of its own.
"""
import collections
import glob
import hashlib
import os
import re
import tempfile
import xml.etree.ElementTree as ElementTree

SVG = "http://www.w3.org/2000/svg"
ElementTree.register_namespace("", SVG)

# path: the file with the colours in it. width, height: millimetres. x, y: where the middle of
# the picture is from the pivot of the symbol (the position it is drawn at), y downwards.
Symbol = collections.namedtuple("Symbol", "path width height x y")
# The symbol repeated over an area: v1 and v2 are the steps (x, y) in millimetres.
AreaFill = collections.namedtuple("AreaFill", "symbol v1 v2")

_COLOUR_CLASS = re.compile(r"^([sf])([A-Z0-9]{5})$")
_NOT_DRAWN = ("title", "desc", "metadata")


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _number(text, default=0.0):
    try:
        return float(re.sub(r"[a-z%]+$", "", (text or "").strip()))
    except ValueError:
        return default


class Resources:
    """The colours of a palette and the symbols in those colours, of one portrayal catalogue."""

    def __init__(self, portrayal, palette="Day", cache=None):
        """portrayal: the directory of portrayal_catalogue.xml (or that file)."""
        self.directory = portrayal if os.path.isdir(portrayal) else os.path.dirname(portrayal)
        self.palette = palette
        self._colours = self._read_colours()
        key = hashlib.sha1(os.path.abspath(self.directory).encode("utf-8")).hexdigest()[:12]
        self._cache = os.path.join(cache or os.path.join(tempfile.gettempdir(), "opens100-qgis", "symbols"),
                                   key, palette)
        self._symbols = {}
        self._fills = {}

    # Colours.

    def _read_colours(self):
        colours = {}
        for path in sorted(glob.glob(os.path.join(self.directory, "ColorProfiles", "*.xml"))):
            try:
                root = ElementTree.parse(path).getroot()
            except (ElementTree.ParseError, OSError):
                continue
            for palette in root.iter():
                if _local(palette.tag) != "palette" or palette.get("name") != self.palette:
                    continue
                for item in palette:
                    rgb = next((child for child in item if _local(child.tag) == "srgb"), None)
                    if _local(item.tag) != "item" or rgb is None:
                        continue
                    parts = {_local(part.tag): int(_number(part.text)) for part in rgb}
                    colours[item.get("token")] = "#%02x%02x%02x" % (
                        parts.get("red", 0), parts.get("green", 0), parts.get("blue", 0))
        return colours

    def colour(self, token):
        """"#rrggbb" of a colour token, or None when the palette has not that token."""
        return self._colours.get(token)

    # Symbols.

    def symbol(self, reference):
        """The symbol of that name in the colours of the palette (Symbol), or None."""
        if reference not in self._symbols:
            try:
                self._symbols[reference] = self._write_symbol(reference)
            except (ElementTree.ParseError, OSError, ValueError):
                self._symbols[reference] = None
        return self._symbols[reference]

    def _write_symbol(self, reference):
        source = os.path.join(self.directory, "Symbols", reference + ".svg")
        with open(source, encoding="utf-8-sig") as file:
            text = file.read()
        # Some files have an older copy of the picture in a comment after it.
        end = text.find("</svg>")
        if end < 0:
            raise ValueError("no picture in " + source)
        root = ElementTree.fromstring(text[:end + len("</svg>")])

        self._colour_in(root)
        box = [_number(value) for value in (root.get("viewBox") or "").replace(",", " ").split()]
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            raise ValueError("no viewBox in " + source)
        left, top, width, height = box

        os.makedirs(self._cache, exist_ok=True)
        path = os.path.join(self._cache, reference + ".svg")
        if not os.path.isfile(path) or os.path.getmtime(path) < os.path.getmtime(source):
            ElementTree.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
        return Symbol(path, width, height, left + width / 2.0, top + height / 2.0)

    def _colour_in(self, element):
        """The classes of the elements as attributes; what is only for laying out is taken off."""
        for child in list(element):
            classes = (child.get("class") or "").split()
            if "layout" in classes or _local(child.tag) in _NOT_DRAWN:
                element.remove(child)
                continue
            for name in classes:
                match = _COLOUR_CLASS.match(name)
                if name == "f0":
                    child.set("fill", "none")
                elif name == "sl":
                    child.set("stroke-linecap", "round")
                    child.set("stroke-linejoin", "round")
                elif match and self.colour(match.group(2)):
                    child.set("stroke" if match.group(1) == "s" else "fill", self.colour(match.group(2)))
            if "class" in child.attrib:
                del child.attrib["class"]
            self._colour_in(child)

    def drawing(self, name, width, height, body):
        """A picture made here (a ray, an arc), kept with the symbols: its file.

        width, height: millimetres; the middle of the picture is its pivot, and a unit of the
        body (SVG elements, as text) is a millimetre from there, y downwards.
        """
        os.makedirs(self._cache, exist_ok=True)
        path = os.path.join(self._cache, "made-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:16] + ".svg")
        if not os.path.isfile(path):
            text = ('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="%s" version="1.2" baseProfile="tiny" '
                    'width="%gmm" height="%gmm" viewBox="%g %g %g %g">%s</svg>\n'
                    % (SVG, width, height, -width / 2.0, -height / 2.0, width, height, body))
            with open(path, "w", encoding="utf-8") as file:
                file.write(text)
        return path

    # Area fills.

    def area_fill(self, reference):
        """The area fill of that name (AreaFill), or None when it is not a symbol repeated."""
        if reference not in self._fills:
            self._fills[reference] = self._read_area_fill(reference)
        return self._fills[reference]

    def _read_area_fill(self, reference):
        try:
            root = ElementTree.parse(os.path.join(self.directory, "AreaFills", reference + ".xml")).getroot()
        except (ElementTree.ParseError, OSError):
            return None
        if _local(root.tag) != "symbolFill":
            return None
        symbol = None
        steps = {}
        for child in root:
            name = _local(child.tag)
            if name == "symbol":
                symbol = child.get("reference")
            elif name in ("v1", "v2"):
                values = {_local(part.tag): _number(part.text) for part in child}
                steps[name] = (values.get("x", 0.0), values.get("y", 0.0))
        if not symbol or "v1" not in steps or "v2" not in steps:
            return None
        return AreaFill(symbol, steps["v1"], steps["v2"])
