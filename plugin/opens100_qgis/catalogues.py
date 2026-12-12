"""Which product and edition a dataset is of, and which catalogues it is drawn with.

Catalogues come from two places:

- the ones the plugin is distributed with (tools/fetch_catalogues.py), by product and version:
      bundled/S-101/2.1.0/feature_catalogue.xml
      bundled/S-101/2.1.0/portrayal/portrayal_catalogue.xml
- a directory the user chose, laid out as OpenS100's ProgramData, one version a product:
      FC/S-101_FC.xml
      PC/S101_Portrayal/portrayal_catalogue.xml

A product the plugin has catalogues of is drawn with them: of the version the dataset says it is
of when the plugin has it, else of the newest. Any other product is drawn with the catalogues of
the directory of the user.
"""
import collections
import os
import re

BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bundled")

_IN_TEXT = re.compile(rb"S-?(\d{3})\b")
# The product identifier of a dataset: INT.IHO.S-101.2.0, INT.IHO.S-102.3.0.0.
_IDENTIFIER = re.compile(rb"INT\.IHO\.S-(\d{3})\.(\d+)\.(\d+)")

# features, portrayal: the two files. version: "2.1.0", or "" for the catalogues of the user's
# directory. bundled: whether they are the ones of the plugin.
Catalogue = collections.namedtuple("Catalogue", "features portrayal product version bundled")


def product_of(path):
    """The number of the product of a dataset ("101"), or None when it cannot be told.

    An S-100 dataset is named after its product (101KR005X01NE.000, 102KR00GB5X0001.h5); a GML
    dataset that is not names it in its namespace.
    """
    name = os.path.basename(path)
    if re.match(r"\d{3}", name):
        return name[:3]
    if name.lower().endswith((".gml", ".xml")):
        try:
            with open(path, "rb") as file:
                found = _IN_TEXT.search(file.read(16384))
        except OSError:
            return None
        if found:
            return found.group(1).decode("ascii")
    return None


def edition_of(path, product):
    """(major, minor) of the edition a dataset says it is of, or None when it does not say.

    It is read from the product identifier near the start of the file, which an S-101 cell has
    in its identification record.
    """
    try:
        with open(path, "rb") as file:
            start = file.read(65536)
    except OSError:
        return None
    for found in _IDENTIFIER.finditer(start):
        if found.group(1).decode("ascii") == product:
            return int(found.group(2)), int(found.group(3))
    return None


def _numbers(version):
    return tuple(int(part) if part.isdigit() else 0 for part in version.split("."))


def bundled_versions(product, root=None):
    """The versions of a product the plugin has catalogues of, the newest first."""
    directory = os.path.join(root or BUNDLED, "S-" + product)
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return sorted((name for name in names if bundled(product, name, root) is not None), key=_numbers, reverse=True)


def bundled_products(root=None):
    """The products the plugin has catalogues of."""
    try:
        names = sorted(os.listdir(root or BUNDLED))
    except OSError:
        return []
    return [name[2:] for name in names if name.startswith("S-") and bundled_versions(name[2:], root)]


def bundled(product, version, root=None):
    """The catalogues of a version the plugin has, or None."""
    directory = os.path.join(root or BUNDLED, "S-" + product, version)
    features = os.path.join(directory, "feature_catalogue.xml")
    portrayal = os.path.join(directory, "portrayal", "portrayal_catalogue.xml")
    if os.path.isfile(features) and os.path.isfile(portrayal):
        return Catalogue(features, portrayal, product, version, True)
    return None


def catalogues_of(root, product):
    """The catalogues of a product in a directory laid out as OpenS100's ProgramData, or None."""
    if not root:
        return None
    features = os.path.join(root, "FC", "S-%s_FC.xml" % product)
    portrayal = os.path.join(root, "PC", "S%s_Portrayal" % product, "portrayal_catalogue.xml")
    if os.path.isfile(features) and os.path.isfile(portrayal):
        return Catalogue(features, portrayal, product, "", False)
    return None


def choose(path, product, root="", version="", bundled_root=None):
    """The catalogues a dataset is drawn with, or None when there are none of its product.

    version: a version of the plugin's to use whatever the dataset says ("2.0.0"); "" lets the
    dataset say. root: the directory of the user, for the products the plugin has nothing of.
    """
    versions = bundled_versions(product, bundled_root)
    if versions:
        if version in versions:
            return bundled(product, version, bundled_root)
        edition = edition_of(path, product)
        if edition is not None:
            for candidate in versions:
                if _numbers(candidate)[:2] == edition:
                    return bundled(product, candidate, bundled_root)
        return bundled(product, versions[0], bundled_root)
    return catalogues_of(root, product)


def is_catalogue_root(root):
    return bool(root) and os.path.isdir(os.path.join(root, "FC")) and os.path.isdir(os.path.join(root, "PC"))
