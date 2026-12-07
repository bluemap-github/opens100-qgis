"""Which product a dataset is of, and where the catalogues of a product are.

The catalogues are looked for in a directory laid out as OpenS100's ProgramData:
    FC/S-101_FC.xml
    PC/S101_Portrayal/portrayal_catalogue.xml
"""
import os
import re

_IN_TEXT = re.compile(rb"S-?(\d{3})\b")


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


def catalogues_of(root, product):
    """(feature catalogue, portrayal catalogue) of a product under root, or None."""
    features = os.path.join(root, "FC", "S-%s_FC.xml" % product)
    portrayal = os.path.join(root, "PC", "S%s_Portrayal" % product, "portrayal_catalogue.xml")
    if os.path.isfile(features) and os.path.isfile(portrayal):
        return features, portrayal
    return None


def is_catalogue_root(root):
    return bool(root) and os.path.isdir(os.path.join(root, "FC")) and os.path.isdir(os.path.join(root, "PC"))
