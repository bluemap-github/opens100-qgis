"""The OpenS100 view (bin/s100bridge.dll) for Python. Nothing of QGIS or Qt is used here."""
import ctypes
import json
import os
import sys
import tempfile

API_VERSION = 4

PALETTES = ("Day", "Dusk", "Night")
MODES = ("base", "standard", "all")


class BridgeError(RuntimeError):
    """What the bridge could not do, in its own words."""


_library = None


def library_path():
    """bin/ of the plugin; OPENS100_BRIDGE names another one (a build not yet put there)."""
    if os.environ.get("OPENS100_BRIDGE"):
        return os.environ["OPENS100_BRIDGE"]
    name = "s100bridge.dll" if sys.platform == "win32" else "libs100bridge.so"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", name)


def library():
    """The bridge, loaded once a process."""
    global _library
    if _library is not None:
        return _library
    path = library_path()
    if not os.path.isfile(path):
        raise BridgeError("the bridge is not built: there is no " + path)
    lib = ctypes.CDLL(path)

    view = ctypes.c_void_p
    text = ctypes.c_char_p
    double = ctypes.c_double
    out = ctypes.POINTER(ctypes.c_double)
    lib.s100q_api_version.restype = ctypes.c_int
    # Before the functions are named: an older bridge does not have them all.
    if lib.s100q_api_version() != API_VERSION:
        raise BridgeError("the bridge in %s is version %d, the plugin needs %d: build it again"
                          % (path, lib.s100q_api_version(), API_VERSION))
    lib.s100q_error.restype = text
    lib.s100q_set_work_directory.argtypes = [text]
    lib.s100q_open.restype = view
    lib.s100q_close.argtypes = [view]
    lib.s100q_close.restype = None
    lib.s100q_add_catalogue.argtypes = [view, text, text]
    lib.s100q_set_context.argtypes = [view, text, text]
    lib.s100q_context.argtypes = [view]
    lib.s100q_context.restype = text
    lib.s100q_portray.argtypes = [view]
    lib.s100q_add_dataset.argtypes = [view, text]
    lib.s100q_extent.argtypes = [view, out, out, out, out]
    lib.s100q_set_display.argtypes = [view, text, text]
    lib.s100q_render.argtypes = [view, double, double, double, double, ctypes.c_int, ctypes.c_int, double,
                                 ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int)]
    lib.s100q_pick.argtypes = [view, double, double, double]
    lib.s100q_pick.restype = text
    lib.s100q_geometry.argtypes = [view, text, text]
    lib.s100q_geometry.restype = text
    lib.s100q_instructions.argtypes = [view, text]
    lib.s100q_instructions.restype = text

    work = os.path.join(tempfile.gettempdir(), "opens100-qgis")
    if not lib.s100q_set_work_directory(_utf8(work)):
        raise BridgeError(_error(lib))
    _library = lib
    return lib


def _utf8(value):
    return str(value).encode("utf-8")


def _error(lib):
    message = lib.s100q_error()
    return message.decode("utf-8", "replace") if message else "the bridge gave no reason"


def _value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class View:
    """Datasets of S-100 products with their catalogues, drawn on pixels."""

    def __init__(self):
        self._lib = library()
        self._handle = self._lib.s100q_open()
        if not self._handle:
            raise BridgeError(_error(self._lib))

    def close(self):
        if getattr(self, "_handle", None):
            self._lib.s100q_close(self._handle)
            self._handle = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _check(self, done):
        if not done:
            raise BridgeError(_error(self._lib))
        return done

    def add_catalogue(self, feature_catalogue, portrayal_catalogue):
        self._check(self._lib.s100q_add_catalogue(self._handle, _utf8(feature_catalogue), _utf8(portrayal_catalogue)))

    def add_dataset(self, path):
        self._check(self._lib.s100q_add_dataset(self._handle, _utf8(path)))

    def set_context(self, name, value):
        """Sets a context parameter; portray() runs the rules again over the datasets."""
        return self._check(self._lib.s100q_set_context(self._handle, _utf8(name), _utf8(_value(value))))

    def context(self):
        """The context parameters of the catalogues and their values."""
        lines = self._lib.s100q_context(self._handle).decode("utf-8", "replace").splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    def portray(self):
        self._check(self._lib.s100q_portray(self._handle))

    def set_display(self, name, value):
        self._check(self._lib.s100q_set_display(self._handle, _utf8(name), _utf8(_value(value))))

    def extent(self):
        """(xmin, ymin, xmax, ymax) of the datasets, EPSG:3857."""
        sides = [ctypes.c_double() for _ in range(4)]
        self._check(self._lib.s100q_extent(self._handle, *[ctypes.byref(side) for side in sides]))
        return tuple(side.value for side in sides)

    def render_into(self, address, row_bytes, extent, width, height, dots_per_inch=96.0):
        """Draws extent (EPSG:3857) on the pixels at address; returns the scale drawn.

        The pixels are height rows of row_bytes bytes, blue, green, red, alpha, premultiplied
        (QImage.Format_ARGB32_Premultiplied).
        """
        scale = ctypes.c_int(0)
        xmin, ymin, xmax, ymax = extent
        self._check(self._lib.s100q_render(self._handle, xmin, ymin, xmax, ymax, int(width), int(height),
                                           float(dots_per_inch), ctypes.c_void_p(address), row_bytes,
                                           ctypes.byref(scale)))
        return scale.value

    def render_bytes(self, extent, width, height, dots_per_inch=96.0):
        """As render_into, on pixels of its own: (bytes of 4 * width a row, scale)."""
        pixels = ctypes.create_string_buffer(width * height * 4)
        scale = self.render_into(ctypes.addressof(pixels), width * 4, extent, width, height, dots_per_inch)
        return pixels.raw, scale

    def pick(self, x, y, tolerance=0.0):
        """The pick report of a point of EPSG:3857, as s100bridge.h says it.

        A dictionary with "longitude", "latitude", "features" (those within tolerance of the
        point, with their attributes) and "coverages" (the values of the grids under it).
        """
        report = self._lib.s100q_pick(self._handle, float(x), float(y), float(tolerance))
        if report is None:
            raise BridgeError(_error(self._lib))
        return json.loads(report.decode("utf-8", "replace"))

    def geometry(self, dataset, feature):
        """The shape of a feature, by the "dataset" and the "id" of the pick report.

        {"type": "point" | "line" | "polygon", "parts": [[[longitude, latitude], ...], ...]}.
        """
        shape = self._lib.s100q_geometry(self._handle, _utf8(dataset), _utf8(feature))
        if shape is None:
            raise BridgeError(_error(self._lib))
        return json.loads(shape.decode("utf-8", "replace"))

    def instructions(self, dataset):
        """The drawing instructions of a dataset (not of a coverage), in the order they are drawn.

        [{"code": feature type, "instruction": {...}, "shape": {...} or None}, ...]: the
        instruction as OpenS100 writes it (type, featureReference, viewingGroups,
        drawingPriority, symbol, fill, lineStyle, textPoint ...), the shape as of geometry().
        """
        text = self._lib.s100q_instructions(self._handle, _utf8(dataset))
        if text is None:
            raise BridgeError(_error(self._lib))
        return json.loads(text.decode("utf-8", "replace"))
