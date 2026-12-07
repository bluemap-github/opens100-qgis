# opens100-qgis

A QGIS plugin that opens IHO S-100 datasets (S-101 cells, GML and HDF5 products) as layers and
draws them with the feature and portrayal catalogues of their product, using
[OpenS100](https://github.com/S-100ExpertTeam/OpenS100).

Status: prototype. Windows x64, QGIS 3.22 to 4.x.

## How it is made

```
bridge/                 s100bridge.dll: the OpenS100 view behind a C interface (s100bridge.h)
plugin/opens100_qgis/   the QGIS plugin (Python); it loads bin/s100bridge.dll with ctypes
tests/                  render_test.py (no QGIS), qgis_test.py (a QGIS map job, no window)
```

A dataset is one layer (`QgsPluginLayer`). When the map is drawn the layer asks the bridge for a
picture of the range and the pixels of the map; OpenS100 runs the portrayal (Lua rules for S-101,
XSLT for the others) and draws with Skia. This is the *raster mode*: the picture is the one the
OpenS100 viewer draws.

The *vector mode* (the drawing instructions turned into QGIS vector layers and symbols, chosen by
the user a layer) is not written yet.

OpenS100 and its dependencies are linked statically into the one DLL: QGIS has its own HDF5,
libxml2 and FreeType in the process.

## Building the bridge

Needs Visual Studio with the C++ tools, CMake, Ninja, vcpkg (`C:\vcpkg`) and a checkout of
OpenS100. The checkout is looked for next to this repository and one directory further up
(`..\OpenS100`, `..\..\OpenS100`); elsewhere, give it with `-OpenS100 <path>` or the environment
variable `OPENS100_ROOT`.

```powershell
.\build.ps1
```

The first build compiles Skia (with clang-cl, which vcpkg fetches) and takes a while. vcpkg does
not see edits of the OpenS100 checkout: after changing it, raise `port-version` in its
`ports/opens100/vcpkg.json` and build again.

## Trying it

With no QGIS:

```powershell
python tests\render_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000 tests\out\cell.png
```

As a layer of a QGIS map, with no window:

```powershell
& "C:\Program Files\QGIS 4.0.0\bin\python-qgis.bat" tests\qgis_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000 tests\out\qgis.png
```

In QGIS: link or copy `plugin\opens100_qgis` into the `python\plugins` directory of the profile,
enable *OpenS100* in the plugin manager, then *Plugins > OpenS100 > Add S-100 dataset...*. The
first time it asks for the folder of the catalogues: a directory with `FC` and `PC`, laid out as
OpenS100's `ProgramData`.

## Limits

- The layer is in EPSG:3857, the Mercator OpenS100 draws in. In a project of that CRS the picture
  is exact. In another CRS the picture is drawn for the range that holds the map and stretched
  over it. A rotated map is not handled.
- The scale OpenS100 counts (for the scale minimum of a feature) is the true scale at the centre
  of the map; QGIS shows the scale of the projection, which is larger away from the equator.
- The product of a dataset is told from its file name (`101...`, `102...`), or from the namespace
  of a GML dataset.
- The display settings of OpenS100 are those of the process, so the bridge draws one layer at a
  time.
- There is no feature information tool yet.

## Licence

A QGIS plugin is under the GNU General Public License, version 2 or later. OpenS100 is under the
Mozilla Public License 2.0, which may be combined with it.
