"""Fetches the feature and portrayal catalogues the plugin is distributed with.

    python tools/fetch_catalogues.py [--opens100 <OpenS100 checkout>]

They are the catalogues published in the IHO Geospatial Information Registry
(https://registry.iho.int, Product Specification register), unchanged. Each archive is checked
against the SHA-256 recorded below, so a catalogue that was replaced in the registry is noticed
and not taken silently. They are put in

    plugin/opens100_qgis/bundled/S-<product>/<version>/feature_catalogue.xml
    plugin/opens100_qgis/bundled/S-<product>/<version>/portrayal/portrayal_catalogue.xml ...

The archives are kept in build/catalogues and not fetched twice.

S-104 Edition 2.0.0 defines no portrayal catalogue. With --opens100 the one OpenS100 draws S-104
with is taken from its ProgramData; without it S-104 is left out.
"""
import argparse
import hashlib
import io
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REGISTRY = "https://registry.iho.int/cmm/downLoad.do"

# (product, version, {"fc": (file of the registry, SHA-256), "pc": (file of the registry, SHA-256)})
CATALOGUES = [
    ("101", "2.1.0", {
        "fc": (1137, "ec53bcff2ea3445f617f18c9d9b11d39bfaaae7f6d6aace411fe414db68257f1"),
        "pc": (1138, "33cd0ac8bb883eb4484ab8c7e538f6701247e28ce02abd45326d50412bbbce6c")}),
    ("101", "2.0.0", {
        "fc": (959, "89e752fe026870d21a6dc2bec5822414894937201e77205d85c5415c73549012"),
        "pc": (960, "e78bba829d7a7398ad93dafd23c77f1e29be217e5fe45f3cccd9110526841c46")}),
    ("102", "3.0.0", {
        "fc": (961, "653bb1571cff81f446afb765f22d618cf2e6cec8276d1aa66f33f12b1eba3639"),
        "pc": (962, "01287182549a2248e3d4b0c68907f8a2feac7330eead36f51de96ee109da7647")}),
    ("104", "2.0.0", {
        "fc": (963, "7e7b5490f2d188cae0d29c3ca0eb8a7ecd992cbd223d2a8bbac213ea6ecaf48f"),
        "pc": "PC/S104_Portrayal"}),   # of OpenS100: the registry has none
    ("111", "2.0.0", {
        "fc": (964, "9ee67fa8777fbd3d0c731b21f2f91b703d542b035eaa97017e152d7f126788cc"),
        "pc": (965, "7f90be07663189666eea2551012ca6b6c9b3d01bc01ef428372e7e687feec3e8")}),
    ("124", "2.0.0", {
        "fc": (996, "a73c50e1d32dfe3ead7823e38e78d91a38bd228449dcac1b04a1edb98b63bab4"),
        "pc": (997, "b6a01635de8b58a9d7200b54977dbdb5aa52bc1f6190e7d4784485a02bda408d")}),
    ("128", "2.0.0", {
        "fc": (998, "5bd4b70b424b059a8908c2f73f110d74a2f7baa99a453ab784843748a240795d"),
        "pc": (999, "97a762b64f5f796c14f0b2be0dd7d62e103140a5f2f4d9ff44443ae06f31a3a7")}),
    ("129", "2.0.0", {
        "fc": (966, "9d722150d91a6a406ca67e63f90f7868ae8c61621bec8f3a371abba8a17e98f5"),
        "pc": (967, "01844dfcab60f6f1cd38ff8a0c2008884512c34bda6636246393726f20e978a8")}),
]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "build", "catalogues")
TARGET = os.path.join(ROOT, "plugin", "opens100_qgis", "bundled")


def fetch(number, path):
    """A file of the registry, by its number."""
    body = urllib.parse.urlencode({"idx": str(number)}).encode("ascii")
    try:
        with urllib.request.urlopen(urllib.request.Request(REGISTRY, data=body), timeout=120) as reply:
            data = reply.read()
        with open(path, "wb") as file:
            file.write(data)
        return
    except urllib.error.URLError as error:
        # The registry does not send its intermediate certificate, which Python does not fetch.
        # The curl of Windows verifies with the certificate store of the system, which does.
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        if not os.path.isfile(curl):
            raise SystemExit("cannot fetch file %d of the registry: %s" % (number, error))
    subprocess.run([curl, "-sS", "--fail", "--data", "idx=%d" % number, "-o", path, REGISTRY], check=True)


def archive(name, number, sha256):
    path = os.path.join(CACHE, name + ".zip")
    if not os.path.isfile(path):
        print("fetching %s (file %d)" % (name, number))
        fetch(number, path)
    with open(path, "rb") as file:
        data = file.read()
    found = hashlib.sha256(data).hexdigest()
    if found != sha256:
        raise SystemExit("%s is not the file that was recorded (SHA-256 %s, recorded %s).\n"
                         "The registry may have replaced it: look at it, then record the new one "
                         "in tools/fetch_catalogues.py." % (path, found, sha256))
    return data


def catalogue_file(data):
    """(name, content) of the one file under CATALOGUES of a signed catalogue archive."""
    with zipfile.ZipFile(io.BytesIO(data)) as outer:
        names = [n for n in outer.namelist()
                 if "/CATALOGUES/" in n.replace("\\", "/").upper() and not n.replace("\\", "/").endswith("/")]
        if len(names) != 1:
            raise SystemExit("expected one catalogue in the archive, found %s" % names)
        return names[0].replace("\\", "/").split("/")[-1], outer.read(names[0])


def unpack_portrayal(data, target):
    """The directory of portrayal_catalogue.xml of a portrayal catalogue archive, as target."""
    with zipfile.ZipFile(io.BytesIO(data)) as inner:
        names = [n for n in inner.namelist() if not n.endswith("/")]
        main = [n for n in names if n.replace("\\", "/").split("/")[-1].lower() == "portrayal_catalogue.xml"]
        if len(main) != 1:
            raise SystemExit("expected one portrayal_catalogue.xml, found %s" % main)
        prefix = main[0][:len(main[0]) - len("portrayal_catalogue.xml")]
        count = 0
        for name in names:
            if not name.startswith(prefix) or name.lower().endswith(".bak"):
                continue
            relative = name[len(prefix):].replace("\\", "/")
            path = os.path.normpath(os.path.join(target, relative))
            if not path.startswith(os.path.normpath(target) + os.sep):
                raise SystemExit("a path of the archive leaves it: %s" % name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as file:
                file.write(inner.read(name))
            count += 1
        return count


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--opens100", default=os.environ.get("OPENS100_ROOT", ""),
                        help="an OpenS100 checkout, for the portrayal catalogue the registry lacks")
    arguments = parser.parse_args()

    os.makedirs(CACHE, exist_ok=True)
    if os.path.isdir(TARGET):
        shutil.rmtree(TARGET)
    sources = ["The catalogues of this directory, and where each is from.", "",
               "From the IHO Geospatial Information Registry (https://registry.iho.int, Product",
               "Specification register), unchanged; (c) International Hydrographic Organization.", ""]

    for product, version, parts in CATALOGUES:
        label = "S-%s %s" % (product, version)
        directory = os.path.join(TARGET, "S-" + product, version)
        portrayal = parts["pc"]
        if isinstance(portrayal, str):
            source = os.path.join(arguments.opens100, "ProgramData", portrayal) if arguments.opens100 else ""
            if not os.path.isfile(os.path.join(source, "portrayal_catalogue.xml")):
                print("%s: left out (the registry has no portrayal catalogue; give --opens100)" % label)
                continue

        name, content = catalogue_file(archive("%s-%s-FC" % (product, version), *parts["fc"]))
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "feature_catalogue.xml"), "wb") as file:
            file.write(content)
        sources.append("%s feature catalogue: %s (registry file %d, SHA-256 of the archive %s)" % (
            label, name, parts["fc"][0], parts["fc"][1]))

        if isinstance(portrayal, str):
            shutil.copytree(source, os.path.join(directory, "portrayal"),
                            ignore=shutil.ignore_patterns("Temp", "temp", "*.bak"))
            sources.append("%s portrayal catalogue: of OpenS100 (ProgramData/%s); the registry has none" % (
                label, portrayal))
            count = sum(len(files) for _, _, files in os.walk(os.path.join(directory, "portrayal")))
        else:
            name, content = catalogue_file(archive("%s-%s-PC" % (product, version), *portrayal))
            count = unpack_portrayal(content, os.path.join(directory, "portrayal"))
            sources.append("%s portrayal catalogue: %s (registry file %d, SHA-256 of the archive %s)" % (
                label, name, portrayal[0], portrayal[1]))
        print("%s: feature catalogue, portrayal catalogue of %d files" % (label, count))

    with open(os.path.join(TARGET, "SOURCES.txt"), "w", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(sources) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
