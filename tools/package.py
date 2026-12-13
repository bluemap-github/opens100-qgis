"""Makes the archive of the plugin that QGIS installs ("Install from ZIP").

    python tools/package.py

It holds plugin/opens100_qgis with the bridge (build.ps1) and the catalogues
(tools/fetch_catalogues.py), and is written to dist/opens100_qgis-<version>.zip.

plugins.xml, at the root of the repository, is written with it: the list of a plugin
repository of QGIS, which says where the archive of this version is (the release v<version>
of the repository of metadata.txt). QGIS reads it when its address is one of the plugin
repositories of the user, and then finds, installs and upgrades the plugin as any other.
"""
import os
import re
import sys
import zipfile
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin", "opens100_qgis")


def metadata():
    """The [general] entries of metadata.txt."""
    with open(os.path.join(PLUGIN, "metadata.txt"), encoding="utf-8") as file:
        return dict(re.findall(r"^(\w+)=(.*)$", file.read(), re.MULTILINE))


def write_repository(about, archive):
    """plugins.xml: this version of the plugin, as the plugin repository of QGIS lists one."""
    version = about["version"].strip()
    plugins = ElementTree.Element("plugins")
    plugin = ElementTree.SubElement(plugins, "pyqgis_plugin", name=about["name"].strip(), version=version)
    entries = [
        ("description", about["description"]),
        ("about", about["about"]),
        ("version", version),
        ("qgis_minimum_version", about["qgisMinimumVersion"]),
        ("qgis_maximum_version", about.get("qgisMaximumVersion", "")),
        ("homepage", about.get("homepage", "")),
        # QGIS takes what is before the first dot as the folder of the plugin, to know the one
        # it has installed: not the name of the archive, which has a hyphen there.
        ("file_name", "%s.%s.zip" % (os.path.basename(PLUGIN), version)),
        ("author_name", about["author"]),
        # The archive is in the release of this version.
        ("download_url", "%s/releases/download/v%s/%s" % (about["repository"].strip().rstrip("/"), version, archive)),
        ("experimental", about.get("experimental", "False")),
        ("deprecated", about.get("deprecated", "False")),
        ("tracker", about.get("tracker", "")),
        ("repository", about["repository"]),
        ("tags", about.get("tags", "")),
        ("server", about.get("server", "False")),
    ]
    for name, value in entries:
        ElementTree.SubElement(plugin, name).text = value.strip()
    ElementTree.indent(plugins, "  ")
    target = os.path.join(ROOT, "plugins.xml")
    with open(target, "w", encoding="utf-8", newline="\n") as file:
        file.write("<?xml version='1.0' encoding='UTF-8'?>\n" + ElementTree.tostring(plugins, encoding="unicode") + "\n")
    return target


def main():
    about = metadata()
    version = about["version"].strip()
    for needed, how in (("bin/s100bridge.dll", "build.ps1"), ("bundled/SOURCES.txt", "tools/fetch_catalogues.py")):
        if not os.path.isfile(os.path.join(PLUGIN, needed)):
            sys.exit("plugin/opens100_qgis/%s is missing: run %s first" % (needed, how))

    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    target = os.path.join(ROOT, "dist", "opens100_qgis-%s.zip" % version)
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for base, directories, files in os.walk(PLUGIN):
            directories[:] = sorted(d for d in directories if d != "__pycache__")
            for name in sorted(files):
                if name.endswith((".pyc", ".pdb", ".lib", ".exp")):
                    continue
                path = os.path.join(base, name)
                archive.write(path, "opens100_qgis/" + os.path.relpath(path, PLUGIN).replace("\\", "/"))
                count += 1
        archive.write(os.path.join(ROOT, "LICENSE"), "opens100_qgis/LICENSE")
    print("%s: %d files, %.1f MB" % (target, count + 1, os.path.getsize(target) / 1e6))
    print("%s: version %s" % (write_repository(about, os.path.basename(target)), version))


if __name__ == "__main__":
    main()
