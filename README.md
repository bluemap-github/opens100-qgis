# opens100-qgis

A QGIS plugin that opens IHO S-100 datasets (S-101 cells, GML and HDF5 products) as layers and
draws them with the feature and portrayal catalogues of their product, using
[OpenS100](https://github.com/S-100ExpertTeam/OpenS100).

![An S-101 chart as a layer of QGIS](docs/images/s101-day.png)

The chart is the one an S-100 viewer shows: OpenS100 runs the portrayal rules of the catalogue
(Lua for S-101, XSLT for the other products) and draws the result, symbols, light sectors,
soundings and texts included. In QGIS it is a layer like any other: it is moved and zoomed with
the map, lies over and under other layers, and is kept in the project.

Status: prototype. Windows x64. Tried with QGIS 4.0; written for 3.22 and later.

## What it does

**Several products over one another.** Each dataset is a layer, so the layer tree decides what
is on top and each layer has its opacity. Here surface currents (S-111) over the chart, and a
bathymetric surface (S-102) over it at 75 %:

| S-111 over S-101 | S-102 over S-101 |
|---|---|
| ![Surface currents over the chart](docs/images/s111-over-s101.png) | ![A bathymetric surface over the chart](docs/images/s102-over-s101.png) |

**The display of a chart.** The palettes Day, Dusk and Night, the display category (base,
standard, all), texts, the sizes of symbols and texts, from the menu *OpenS100* for all layers
or in the properties of one layer:

| Night palette | Properties of the layer: display |
|---|---|
| ![The chart with the night palette](docs/images/s101-night.png) | ![The display page of the layer properties](docs/images/properties-display.png) |

**The context parameters of the portrayal catalogue.** The safety contour, the safety depth,
simplified symbols and the others the catalogue defines are set a layer, and the rules run
again:

![The context parameters of the S-101 portrayal catalogue](docs/images/properties-context.png)

**The pick report.** With the tool *Pick report*, a click on the map lists what the S-100 layers
have there, the topmost layer first: the features with their attributes (the names of the feature
catalogue, an enumeration with its listed value), the information types and the features they
are associated with; for a grid (S-102, S-104, S-111) the values under the point. The feature
chosen in the list is shown on the map: its points, its lines or its area, in magenta.

**Catalogues that come with the plugin.** S-101 (2.1.0 and 2.0.0), S-102, S-104, S-111, S-124,
S-128 and S-129, as published in the IHO registry; an S-101 cell is drawn with the catalogues
of its edition. See [Catalogues](#catalogues).

The pictures show S-100 test datasets of Australia (Port Phillip Heads); they are not for
navigation. `docs/pictures.py` takes them.

## Using it

The plugin is for Windows, 64-bit. It is not in the plugin repository of QGIS (which takes no
plugin with a compiled library), so QGIS is told where it is, once:

1. *Plugins > Manage and Install Plugins > Settings*: tick *Show also Experimental Plugins*, and
   under *Plugin Repositories* press *Add* with a name (`OpenS100`) and the address
   `https://raw.githubusercontent.com/bluemap-github/opens100-qgis/main/plugins.xml`
2. In *All*, look for *OpenS100* and install it. A newer version is then offered as an upgrade,
   as for any plugin.

Or download the archive (`opens100_qgis-<version>.zip`) from the
[releases](https://github.com/bluemap-github/opens100-qgis/releases) and install it with
*Install from ZIP*. Then:

1. *Plugins > OpenS100 > Add S-100 dataset...* and choose a dataset (`.000`, `.gml`, `.h5`).
   Its name begins with the number of its product (`101...`).
2. For a product the plugin has no catalogues of, it asks once for a folder with `FC` and `PC`
   (laid out as OpenS100's `ProgramData`).
3. Right-click the layer > *Properties...* for the display and the context parameters.
4. *Plugins > OpenS100 > Pick report* (also in the toolbar, and the *Pick report* button of the
   panel turns the tool on and off), then click on the map: the panel
   *S-100 pick report* lists what is there, and the feature chosen in the list is shown on
   the map in magenta.

The archive is made with `tools/package.py`, see
[The archive QGIS installs](#the-archive-qgis-installs).

## How it is made

```
bridge/                 s100bridge.dll: the OpenS100 view behind a C interface (s100bridge.h)
plugin/opens100_qgis/   the QGIS plugin (Python); it loads bin/s100bridge.dll with ctypes
tools/                  fetch_catalogues.py, package.py
tests/                  render_test.py, pick_test.py, old_runtime_test.py (no QGIS), qgis_test.py, vector_test.py (a QGIS map job, no window)
```

A dataset is one layer (`QgsPluginLayer`). When the map is drawn the layer asks the bridge for a
picture of the range and the pixels of the map; OpenS100 runs the portrayal (Lua rules for S-101,
XSLT for the others) and draws with Skia. This is the *raster mode*: the picture is the one the
OpenS100 viewer draws.

The pick report is asked of the bridge for a point of EPSG:3857 and comes as JSON
(`s100q_pick` in `s100bridge.h`): the bridge looks through the features of the datasets, as the
OpenS100 viewer does, and reads the names in the feature catalogue. The shape of a feature
of the list comes the same way when it is chosen (`s100q_geometry`, in degrees of WGS 84), and
QGIS draws it over the map as a rubber band.

The *vector mode* is for S-101 so far: *OpenS100 > Add S-100 dataset as vector layers...*.
The portrayal is still OpenS100's: the bridge gives the drawing instructions of the dataset with
the shape each is drawn on (`s100q_instructions`, as JSON), and the plugin makes vector layers
of them (areas, lines, points, texts, in a group of the layer tree) that QGIS draws, so a
feature can be selected, its attributes read and the map printed as vectors. A row of a layer is
an instruction, not a feature. The symbols are those of the portrayal catalogue, written once
with the colours of the palette in them (the SVG files of a catalogue leave the colours to a
style sheet, which QGIS does not read). The symbols of a line style are put along the line.
The sectors of the lights (rays and arcs of a length on the paper) are rows of the points, drawn
with pictures made for them. The scale minimum of an instruction is kept, *Display mode* and
*Texts* of the menu are followed, and on a turned map a symbol stays upright or turns with
north as its instruction says.

What the layers are of is kept on their group of the layer tree (custom properties: the dataset,
the catalogues, the palette, the context parameters that were changed), and the layers are
filled again from it, staying the layers they are in the project:

- *OpenS100 > Palette* writes the symbols and the rows in the colours of the palette;
- *OpenS100 > Context parameters of vector layers...* (for the dataset of the layer chosen in
  the layer tree) sets the safety contour and the other parameters of the portrayal catalogue:
  OpenS100 portrays the dataset again;
- a project keeps memory layers without their rows: when it is read, the dataset is portrayed
  again with what the group says. The dataset must still be where it was (or beside the project
  as it was, when the project keeps its paths so).

Not in the vector mode yet: hatches, the full sectors of the lights (a length on the ground);
another version of the catalogues for a dataset already added (*S-101 catalogue* of the menu
is for the raster layers). The four layers are drawn one over the other, so the
drawing priority orders the rows within a layer only. The coverages (S-102, S-104, S-111) have
no drawing instructions and stay in the raster mode.

OpenS100 and its dependencies are linked statically into the one DLL: QGIS has its own HDF5,
libxml2 and FreeType in the process. The C++ runtime is linked in as well (`/MT`): QGIS has its
own `msvcp140.dll` too, and the one of QGIS 3 is older than the compiler allows.

## Catalogues

The plugin is distributed with the feature and portrayal catalogues of the products of the first
phase of S-100 ECDIS, as published in the
[IHO Geospatial Information Registry](https://registry.iho.int) and unchanged:

| Product | Versions |
|---|---|
| S-101 Electronic Navigational Chart | 2.1.0, 2.0.0 |
| S-102 Bathymetric Surface | 3.0.0 |
| S-104 Water Level Information | 2.0.0 (the registry has no portrayal catalogue: the one of OpenS100) |
| S-111 Surface Currents | 2.0.0 |
| S-124 Navigational Warnings | 2.0.0 |
| S-128 Catalogue of Nautical Products | 2.0.0 |
| S-129 Under Keel Clearance Management | 2.0.0 |

They are not in this repository. `tools/fetch_catalogues.py` fetches them into
`plugin/opens100_qgis/bundled` and checks each archive against a recorded SHA-256;
`bundled/SOURCES.txt` says where each file is from.

```powershell
python tools\fetch_catalogues.py --opens100 <OpenS100>
```

A dataset is drawn with the version it says it is of (an S-101 cell of edition 2.0 with 2.0.0),
or with the newest when the plugin has not that version. *OpenS100 > S-101 catalogue* draws all
S-101 layers with one version instead. A dataset of any other product is drawn with the
catalogues of a folder the user gives (*Catalogue folder...*), laid out as OpenS100's
`ProgramData`.

## The archive QGIS installs

After `build.ps1` and `fetch_catalogues.py`:

```powershell
python tools\package.py
```

writes `dist\opens100_qgis-<version>.zip` (the plugin, the bridge and the catalogues), for
*Plugins > Manage and Install Plugins > Install from ZIP*. It is what a release has: the tag is
`v<version>`, with the version of `metadata.txt`.

It also writes `plugins.xml`, the list QGIS reads as a plugin repository: it gives this version
and the address of its archive in the release. A new version is published in this order, since
the list must not point at an archive that is not there yet:

1. the version of `metadata.txt`, then `build.ps1` and `tools\package.py`;
2. the release `v<version>` with the archive;
3. `plugins.xml` committed and pushed.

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

The pick report of the middle of a dataset, or of a position (`--at <longitude> <latitude>`):

```powershell
python tests\pick_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000
```

Beside an old C++ runtime, as in QGIS 3 (any 64-bit `msvcp140.dll` older than 14.40 is loaded
first; the test after it, when one is given, runs in the same process):

```powershell
& "C:\Program Files\QGIS 4.0.0\apps\Python312\python.exe" tests\old_runtime_test.py <an old msvcp140.dll> tests\pick_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000
```

As a layer of a QGIS map, with no window (the picture, then the pick report of its middle):

```powershell
& "C:\Program Files\QGIS 4.0.0\bin\python-qgis.bat" tests\qgis_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000 tests\out\qgis.png
```

The vector mode the same way (`--raster` draws the same range in the raster mode, to compare):

```powershell
& "C:\Program Files\QGIS 4.0.0\bin\python-qgis.bat" tests\vector_test.py <OpenS100>\ProgramData <OpenS100>\SampleData\101KR005X01NE.000 tests\out\vector.png --raster tests\out\raster.png
```

In the QGIS window, driven by a script (the menu, the pick report, zooming, the palettes, a project saved and
read again; it uses an empty profile and writes pictures of the window to `tests\out`):

```powershell
.\tests\gui_test.ps1 -Catalogues <OpenS100>\ProgramData -Dataset <OpenS100>\SampleData\101KR005X01NE.000
```

By hand in QGIS: link or copy `plugin\opens100_qgis` into the `python\plugins` directory of the profile,
enable *OpenS100* in the plugin manager, then *Plugins > OpenS100 > Add S-100 dataset...*. For a
product the plugin has no catalogues of, it asks once for the folder of the catalogues: a
directory with `FC` and `PC`, laid out as OpenS100's `ProgramData`.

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
- The pick report lists the features of the dataset at the point, also those the display
  category or their scale minimum hide. A point or a line is picked within 5 pixels of the click.

## Licence

A QGIS plugin is under the GNU General Public License, version 2 or later. OpenS100 is under the
Mozilla Public License 2.0, which may be combined with it.
