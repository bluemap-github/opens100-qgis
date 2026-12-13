"""A pick report (bridge.View.pick) as rows to show. Nothing of QGIS or Qt is used here."""


def position_text(report):
    """The place of a report, as 35.1000000° N  129.0000000° E."""
    latitude, longitude = report.get("latitude", 0.0), report.get("longitude", 0.0)
    return "%.7f° %s  %.7f° %s" % (abs(latitude), "N" if latitude >= 0 else "S",
                                    abs(longitude), "E" if longitude >= 0 else "W")


def attribute_rows(attribute):
    """An attribute of a report as (name, value, code, rows of what it carries)."""
    name = attribute.get("name") or attribute.get("code", "")
    if "attributes" in attribute:
        return name, "", attribute.get("code", ""), [attribute_rows(sub) for sub in attribute["attributes"]]
    if attribute.get("unknown"):
        return name, "(unknown)", attribute.get("code", ""), []
    value, label = attribute.get("value", ""), attribute.get("label", "")
    return name, "%s (%s)" % (label, value) if label else value, attribute.get("code", ""), []


def feature_rows(feature):
    """A feature of a report as (name, what it is, rows): its attributes, then what it is associated with."""
    name = feature.get("name") or feature.get("code", "")
    about = "%s, %s" % (feature.get("geometry", ""), feature.get("dataset", ""))
    rows = [attribute_rows(attribute) for attribute in feature.get("attributes", [])]
    for information in feature.get("information", []):
        title = information.get("name") or information.get("code") or information.get("id", "")
        rows.append((title, information.get("role") or information.get("association", ""), information.get("code", ""),
                     [attribute_rows(attribute) for attribute in information.get("attributes", [])]))
    for association in feature.get("associations", []):
        title = association.get("role") or association.get("association", "")
        target = association.get("name") or association.get("code") or ""
        rows.append((title, ("%s (%s)" % (target, association.get("id", ""))).strip(), association.get("association", ""), []))
    return name, about, feature.get("code", ""), rows
