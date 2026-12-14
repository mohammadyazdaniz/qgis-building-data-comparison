# Building Data Comparison QGIS plugin

This Processing plugin compares two or more building polygon layers. It uses
the repository's footprint-overlap and height analysis as a starting point,
but runs inside QGIS and supports separate height fields for each layer.

## First algorithm

**Compare multiple building layers** compares each selected polygon layer to
one chosen reference layer using one-to-one greedy maximum
intersection-over-union (IoU) matching. It writes:

- a polygon output layer with both geometries for each matched pair and the
  unmatched geometries, including source IDs, IoU, symmetric-difference area,
  and height difference;
- a non-spatial pairwise summary table, returned as a temporary QGIS layer by
  default and added to the project;
- a CSV with feature counts, average footprint areas, matched/unmatched
  counts, mean IoU, average symmetric-difference area, height bias, MAE, and
  RMSE.

The chosen reference is treated as ground truth for that run. Each summary row
compares the reference (`source_a`) with one other input (`source_b`), and the
height bias is calculated as `B − A`. When using the Processing Toolbox
directly, choose a reference layer; leaving it blank uses the first input
layer. Save the summary table output to a GeoPackage or another supported
vector format if you want to keep it between QGIS sessions; the CSV output is
also available as a file.

Choose the reference layer above the input table. Its checkbox is enabled
automatically, and the algorithm compares each other checked layer to it.
Height fields are detected separately for each layer using common names such
as `height_m`, `height`, `building_height`, `hgt_m`, and `hoogte`. For manual
control, open **Plugins → Building Data Comparison → Compare building layers**.
Its layer table shows a height-field drop-down for every polygon layer; detected
fields are preselected, and any other field can be chosen from the list without
typing. Choose **Skip height statistics** for a layer with no usable height
field. The drop-down includes all layer fields, so users can select text fields
whose values contain numbers too.

The Processing Toolbox algorithm also auto-detects height fields per layer.
Its ID field defaults to `id`; leave that field blank to use QGIS feature IDs.
Inputs are reprojected to a projected CRS in metres, with EPSG:28992 as the
default. Building footprint geometries remain whole in the GIS output.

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
3. Open **Plugins → Building Data Comparison → Compare building layers** to
   choose a reference layer, select comparison layers, and review each layer's
   detected height field. Continue to
   **Processing Toolbox → Building Data Comparison → Compare multiple building
   layers** to choose the processing area, output CRS, and output paths, then
   run the algorithm.

The plugin uses PyQGIS only; it does not install the repository's GeoPandas,
Shapely, or NumPy requirements into QGIS.
