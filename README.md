# Building Data Comparison QGIS plugin

This Processing plugin compares two or more building polygon layers. It uses
the repository's shared `height_m` schema and footprint-overlap analysis as a
starting point, but runs inside QGIS and accepts any polygon layers with a
common optional height field.

## First algorithm

**Compare multiple building layers** matches every pair of input layers by
one-to-one greedy maximum intersection-over-union (IoU). It writes:

- a polygon output layer with both geometries for each matched pair and the
  unmatched geometries, including source IDs, IoU, symmetric-difference area,
  and height difference;
- a CSV with feature counts, average footprint areas, matched/unmatched
  counts, mean IoU, average symmetric-difference area, height bias, MAE, and
  RMSE.

Input height and ID fields must have the same names in all layers. Defaults
are `height_m` and `id`; leave either blank to skip height analysis or use
QGIS feature IDs. Inputs are reprojected to a projected CRS in metres, with
EPSG:28992 as the default. Building footprint geometries remain whole in the
GIS output.

The matching is pairwise and one-to-one. It is a reusable first version for
two or more datasets; it does not yet include the repository pipeline's more
advanced split/merge grouping or density-stratified analysis.

## Limit processing to a smaller area

Use **Limit processing area** to avoid reading every feature from very large
layers:

- **Entire input layers** processes the full contents (the default).
- **Current map canvas or custom extent** limits the inputs to buildings that
  intersect the chosen rectangle. In **Processing extent**, open the extent
  control menu (`…`) and choose **Use map canvas extent**, or draw/enter a
  custom extent.
- **Extent of selected features in input layers** takes the combined bounding
  rectangle of features currently selected in one or more of the input layers.
  Select those features on the map first, then run the algorithm. Leave
  **Selection source layer** blank to use selections from all input layers, or
  choose a separate selection layer (such as an AOI boundary) to use only its
  selected features. All buildings intersecting the resulting rectangle are
  compared; the selected features only define the area.

For extent-limited runs, the algorithm applies a spatial filter to each input
layer and then checks exact intersection with the requested rectangle. Buildings
that cross the rectangle edge are included with their full footprints, so the
matching and area statistics use complete building geometries.

The filter is passed to the layer's data provider. Providers with a spatial
index can skip features outside the area; a very large GeoJSON may still need a
file scan. For repeated work on large files, save the layers as GeoPackage and
create a spatial index when exporting.

## Install in QGIS

1. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**
   and select the packaged `building_data_comparison.zip`. You can also copy
   the `building_data_comparison` folder into your QGIS profile's
   `python/plugins` directory.
2. Restart QGIS if needed and enable **Building Data Comparison** under
   **Plugins → Manage and Install Plugins → Installed**.
3. Open **Processing Toolbox → Building Data Comparison → Compare multiple
   building layers**.
4. Choose at least two polygon layers, processing area, output CRS, optional
   fields, and output paths, then run the algorithm.

The plugin uses PyQGIS only; it does not install the repository's GeoPandas,
Shapely, or NumPy requirements into QGIS.
