"""Makes the archive of the plugin that QGIS installs ("Install from ZIP").

    python tools/package.py

It holds plugin/opens100_qgis with the bridge (build.ps1) and the catalogues
(tools/fetch_catalogues.py), and is written to dist/opens100_qgis-<version>.zip.
"""
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin", "opens100_qgis")


def main():
    with open(os.path.join(PLUGIN, "metadata.txt"), encoding="utf-8") as file:
        version = re.search(r"^version=(.+)$", file.read(), re.MULTILINE).group(1).strip()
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


if __name__ == "__main__":
    main()
