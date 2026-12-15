/* s100bridge: a C interface to the OpenS100 view, for the QGIS plugin.
 *
 * A view holds the catalogues of its products and the datasets opened with them. It is drawn on
 * pixels the caller owns, for a range given in EPSG:3857 (the Mercator of OpenS100 is the
 * spherical one, its world unit a radian of the sphere).
 *
 * Every text is UTF-8. A function that returns int returns 1 when it did what it was asked and
 * 0 when it did not; s100q_error() then tells why. The functions may be called from any thread:
 * one call runs at a time, as the display settings of OpenS100 are those of the process.
 */
#ifndef S100BRIDGE_H
#define S100BRIDGE_H

#include <stddef.h>
#include <stdint.h>

#if defined(_WIN32)
#  if defined(S100Q_BUILD)
#    define S100Q_API __declspec(dllexport)
#  else
#    define S100Q_API __declspec(dllimport)
#  endif
#else
#  define S100Q_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct s100q_view s100q_view;

/* The version of this interface; it changes when a function changes. */
S100Q_API int s100q_api_version(void);

/* Why the last call of this thread failed. Holds until the next call of the thread. */
S100Q_API const char* s100q_error(void);

/* A directory the portrayal may write its working files in (the XSLT rules need one). */
S100Q_API int s100q_set_work_directory(const char* directory);

S100Q_API s100q_view* s100q_open(void);
S100Q_API void s100q_close(s100q_view* view);

/* The feature catalogue and the portrayal catalogue (portrayal_catalogue.xml) of one product.
 * Give them before the datasets of that product. */
S100Q_API int s100q_add_catalogue(s100q_view* view, const char* feature_catalogue, const char* portrayal_catalogue);

/* A context parameter of the portrayal catalogues that have it (SafetyContour, SafetyDepth ...).
 * Returns how many catalogues took it. The datasets already opened are portrayed again by
 * s100q_portray(). */
S100Q_API int s100q_set_context(s100q_view* view, const char* name, const char* value);

/* The names of the context parameters of the catalogues, one a line, as "name=value". */
S100Q_API const char* s100q_context(s100q_view* view);

/* Runs the portrayal rules again over the datasets of the view. */
S100Q_API int s100q_portray(s100q_view* view);

/* Opens a dataset (.000, .gml, .h5) as the next layer and runs the portrayal rules over it. */
S100Q_API int s100q_add_dataset(s100q_view* view, const char* path);

/* The range that holds the datasets, EPSG:3857, metres. */
S100Q_API int s100q_extent(s100q_view* view, double* xmin, double* ymin, double* xmax, double* ymax);

/* A display setting of the view:
 *   palette          Day | Dusk | Night
 *   mode             base | standard | all
 *   text             true | false
 *   fullSectors      true | false
 *   applyScaleMin    true | false
 *   safetyContour, shallowContour, deepContour   metres
 *   symbolScale      size of symbols
 *   fontSize         size of texts
 *   fontName         font asked of the system
 */
S100Q_API int s100q_set_display(s100q_view* view, const char* name, const char* value);

/* Draws the range (EPSG:3857, metres) on width x height pixels. The pixels are the caller's:
 * height rows of row_bytes bytes (at least 4 * width), blue, green, red, alpha, the colours
 * multiplied by alpha, the top row first, transparent where nothing is drawn (QImage's
 * Format_ARGB32_Premultiplied). dots_per_inch is that of the device: the scale of the picture
 * and the scale minimum of a feature are counted with it. The scale drawn is left in *scale
 * when it is not null. */
S100Q_API int s100q_render(s100q_view* view, double xmin, double ymin, double xmax, double ymax,
	int width, int height, double dots_per_inch, uint8_t* pixels, size_t row_bytes, int* scale);

/* The pick report of a point (EPSG:3857, metres): the features of the datasets of the view that
 * are within tolerance metres of it (a surface: that holds it), and the values of the grids
 * under it. The text is JSON and holds until the next pick of the view; null when the pick
 * failed.
 *
 *   { "longitude": degrees, "latitude": degrees,
 *     "features":  [ { "dataset", "product", "id", "code", "name", "geometry",
 *                      "attributes":   [ attribute ... ],
 *                      "information":  [ { "association", "role", "id", "code", "name", "attributes" } ... ],
 *                      "associations": [ { "association", "role", "id", "code", "name" } ... ] } ... ],
 *     "coverages": [ { "dataset", "product", "title", "rows": [ [ name, value ] ... ] } ... ] }
 *
 * An attribute is { "code", "name", "value", "label" } (label: the listed value of an
 * enumeration; with "unknown": true and no value when the dataset says the value is not known)
 * or, when it is complex, { "code", "name", "attributes": [ attribute ... ] }. The
 * names are those of the feature catalogue. The features are listed points first, then curves,
 * then surfaces from the smallest. */
S100Q_API const char* s100q_pick(s100q_view* view, double x, double y, double tolerance);

/* The shape of a feature of a dataset of the view, by the "dataset" and the "id" of the pick
 * report, to show where it is. The text is JSON and holds until the next shape of the view;
 * null when there is no such feature.
 *
 *   { "type": "point" | "line" | "polygon", "parts": [ [ [ longitude, latitude ] ... ] ... ] }
 *
 * Degrees of WGS 84. The parts of a point are its positions; of a line, the curves it is made
 * of; of a polygon, its rings, the outer one first. */
S100Q_API const char* s100q_geometry(s100q_view* view, const char* dataset, const char* id);

/* The drawing instructions of a dataset (the result of the portrayal) with the shape each is
 * drawn on, as JSON: [ { "code": "<feature type>", "instruction": {...}, "shape": {...} | null } ... ]
 * in the order they are drawn (by drawing priority and kind). "instruction" is what OpenS100
 * writes (GISLibrary/DisplayListJson.h): type, featureReference, viewingGroups, drawingPriority,
 * scaleMinimum, scaleMaximum, symbol, fill, lineStyle, textPoint ... "shape" is as of
 * s100q_geometry: the positions of a point or a text, the curves of a line, the surface of an
 * area, the point an augmented ray or path is drawn about; null for what has none (a null
 * instruction).
 * Neither the display mode nor the scale is looked at: every instruction is given.
 * A dataset of a coverage has none (NULL). The text is of the view until the next call. */
S100Q_API const char* s100q_instructions(s100q_view* view, const char* dataset);

#ifdef __cplusplus
}
#endif

#endif
