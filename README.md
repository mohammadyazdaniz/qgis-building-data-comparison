# Building Data Comparison QGIS plugin

Requires QGIS 3.12 or later (QGIS 3 or 4), with the built-in Processing plugin
enabled. The raster algorithm uses GDAL and NumPy bundled with QGIS; no extra
Python packages are required. The vector dialog and layer selection in version
0.7.1 were checked in QGIS 3.44.7 and QGIS 4.4.0.

This Processing plugin includes reference-based comparison algorithms for
building polygons and height rasters. The vector algorithm uses the
repository's footprint-overlap analysis and supports separate height fields
for each layer; the raster algorithm compares height values on a common grid.

Version 0.7.1 fixes an error in QGIS 4 when **Continue to analysis** opened
the vector Processing dialog. Update from 0.7.0 if you see
`'builtin_function_or_method' object has no attribute 'get'`.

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
By default, the vector comparison uses each layer's `id` field if present and
its QGIS feature IDs otherwise. Leave **Feature ID field** blank to use QGIS
feature IDs for every layer, or enter a custom field shared by all inputs.
These IDs label the output features. Footprint overlap determines the matches.
Inputs are reprojected to a projected CRS in metres, with EPSG:28992 as the
default. Building footprint geometries remain whole in the GIS output.

The matching is pairwise and one-to-one. It is a reusable first version for
two or more datasets; it does not yet include the repository pipeline's more
advanced split/merge grouping or density-stratified analysis.

## Example vector results

The map view shows the comparison output layer and the available Processing
algorithms. Matched footprints are styled by IoU (intersection area divided by
union area): values closer to 1 mean stronger overlap, and darker blue shows a
higher IoU in this example. The attribute table shows the pairwise summary for
a vector run.

![QGIS map showing matched and unmatched building footprints and the Building Data Comparison algorithms in the Processing Toolbox](docs/images/vector-comparison-map.png)

*The matched-footprint color ramp represents IoU; darker blue indicates higher
overlap. The comparison algorithms are visible in the Processing Toolbox.*

The Brielle example matches and styles footprints from
[© 3DBAG by tudelft3d and 3DGI](https://docs.3dbag.nl/en/copyright/)
([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) and
[GlobalBuildingAtlas, Zhu et al. (2025)](https://doi.org/10.5194/essd-17-6647-2025)
([dataset licence notice](https://github.com/zhu-xlab/GlobalBuildingAtlas#license-notice)).
Basemap © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

![QGIS pairwise summary table showing feature counts, IoU, area differences, and height metrics](docs/images/pairwise-summary-table.png)

*The temporary summary table can be opened in QGIS and saved to a file if it
needs to persist after the session.*

## Compare raster height layers

Use **Processing Toolbox → Building Data Comparison → Compare raster height
layers**, or open **Plugins → Building Data Comparison → Compare raster height
layers…** to launch the tool from its own menu item. Choose a reference raster;
each other input raster is compared against it. The coarsest input
pixel dimension, measured in the metric analysis CRS, sets the square output
grid. Finer continuous height rasters are area-averaged onto this grid, and
metrics use only cells where both rasters have valid data.

For WSF3D (about 90 m) and GBA.Height (3 m), this means comparing at the WSF3D
scale and averaging the valid GBA.Height pixels into each coarser cell. The
algorithm reads scale, offset, and NoData values from raster metadata, so the
WSF3D scale factor and GBA.Height no-building cells are handled when the source
files declare them. Choose a local comparison extent before running to avoid
processing a global raster's full coverage. If a raster has no scale metadata,
its stored values are treated as metres.

The outputs are a multiband difference raster (comparison minus reference,
one band per comparison raster) and a non-spatial summary table with valid
cell count, bias, MAE, RMSE, and R². Both default to temporary QGIS outputs;
choose a file destination to keep them after the session. Height values must
resolve to metres after applying the stored scale and offset.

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

1. In QGIS 3 or 4, open **Plugins → Manage and Install Plugins**. Install or
   update **Building Data Comparison** from the plugin repository when version
   0.7.1 is available. To install the release ZIP manually, open **Install from
   ZIP**, choose `building_data_comparison_0.7.1.zip`, and click **Install
   Plugin**. This also updates an existing 0.7.0 installation. For a local
   checkout, copy the plugin files into a folder named
   `building_data_comparison` under your QGIS profile's `python/plugins`
   directory.
2. Restart QGIS if needed. Under **Plugins → Manage and Install Plugins →
   Installed**, confirm that Building Data Comparison is enabled and shows
   version 0.7.1.
3. Open **Plugins → Building Data Comparison → Compare building layers** to
   choose a reference layer, select comparison layers, and review each layer's
   detected height field. **Continue to analysis** opens the Processing dialog,
   where you choose the processing area, output CRS, and output paths before
   running the algorithm. You can also open either algorithm directly from
   **Processing Toolbox → Building Data Comparison**.

The plugin uses QGIS's bundled GDAL and NumPy for raster comparison; it does
not install the repository's GeoPandas or Shapely requirements into QGIS.
