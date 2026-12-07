"""OpenS100 for QGIS: S-100 datasets drawn with their feature and portrayal catalogues."""


def classFactory(iface):
    from .plugin import OpenS100Plugin
    return OpenS100Plugin(iface)
