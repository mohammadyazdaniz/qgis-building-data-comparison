"""Compare continuous building-height raster layers on a common grid."""

import math
import os
import tempfile

from qgis.PyQt.QtCore import QCoreApplication, QVariant
from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsPointXY,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterCrs,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer,
    QgsRasterLayer,
    QgsRectangle,
    QgsUnitTypes,
    QgsWkbTypes,
)


from ..compat import enum_value

QGSPROCESSINGPARAMETERNUMBER_INTEGER = enum_value(QgsProcessingParameterNumber, "Type", "Integer")
QGSUNITTYPES_DISTANCEMETERS = enum_value(QgsUnitTypes, "DistanceUnit", "DistanceMeters")
QGSFEATURESINK_FASTINSERT = enum_value(QgsFeatureSink, "Flag", "FastInsert")
QGSPROCESSING_TYPEVECTOR = enum_value(QgsProcessing, "SourceType", "TypeVector")
QGSPROCESSING_TYPERASTER = enum_value(QgsProcessing, "SourceType", "TypeRaster")
QGSWKBTYPES_NOGEOMETRY = enum_value(QgsWkbTypes, "Type", "NoGeometry")

class RasterHeightComparisonAlgorithm(QgsProcessingAlgorithm):
    """Compare each height raster against one selected reference raster."""

    RASTERS = "RASTERS"
    REFERENCE_RASTER = "REFERENCE_RASTER"
    BAND = "BAND"
    ANALYSIS_CRS = "ANALYSIS_CRS"
    EXTENT = "EXTENT"
    DIFFERENCE_RASTER = "DIFFERENCE_RASTER"
    SUMMARY_TABLE = "SUMMARY_TABLE"

    NODATA = -9999.0
    BLOCK_SIZE = 512

    def tr(self, text):
        return QCoreApplication.translate("RasterHeightComparisonAlgorithm", text)

    def createInstance(self):
        return RasterHeightComparisonAlgorithm()

    def name(self):
        return "compare_raster_height_layers"

    def displayName(self):
        return self.tr("Compare raster height layers")

    def group(self):
        return self.tr("Building Data Comparison")

    def groupId(self):
        return "building_data_comparison"

    def icon(self):
        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "raster_icon.svg"
        )
        return QIcon(icon_path)

    def shortHelpString(self):
        return self.tr(
            "Compare each input height raster against one reference raster. "
            "The coarsest input pixel size determines the common square grid; "
            "finer continuous height rasters are area-averaged onto it. The "
            "algorithm writes a difference raster for each comparison layer "
            "(comparison minus reference) and a table of bias, MAE, RMSE, R², "
            "and valid-cell counts. Scale, offset, and NoData values stored in "
            "the raster metadata are applied automatically. Choose a local "
            "extent because global height rasters can cover very large areas. "
            "Height values must resolve to metres after applying scale and offset."
        )

    def initAlgorithm(self, config=None):
        rasters_parameter = QgsProcessingParameterMultipleLayers(
            self.RASTERS,
            self.tr("Input height rasters (select 2 or more)"),
            layerType=QGSPROCESSING_TYPERASTER,
        )
        rasters_parameter.setMinimumNumberInputs(2)
        self.addParameter(rasters_parameter)
        self.addParameter(
            QgsProcessingParameterRasterLayer(
                self.REFERENCE_RASTER,
                self.tr("Reference / ground-truth raster (optional)"),
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.BAND,
                self.tr("Height band (used for every raster)"),
                type=QGSPROCESSINGPARAMETERNUMBER_INTEGER,
                defaultValue=1,
                minValue=1,
            )
        )
        self.addParameter(
            QgsProcessingParameterCrs(
                self.ANALYSIS_CRS,
                self.tr("Projected metric analysis CRS"),
                defaultValue=QgsCoordinateReferenceSystem("EPSG:28992"),
            )
        )
        self.addParameter(
            QgsProcessingParameterExtent(
                self.EXTENT,
                self.tr("Comparison extent (required for large rasters)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.DIFFERENCE_RASTER,
                self.tr("Difference raster bands (comparison minus reference)"),
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.SUMMARY_TABLE,
                self.tr("Raster comparison summary table"),
                type=QGSPROCESSING_TYPEVECTOR,
            )
        )

    @staticmethod
    def _summary_fields():
        fields = QgsFields()
        fields.append(QgsField("reference", QVariant.String))
        fields.append(QgsField("comparison", QVariant.String))
        fields.append(QgsField("valid_cells", QVariant.LongLong))
        for name in (
            "mean_reference_m",
            "mean_comparison_m",
            "bias_comparison_minus_reference_m",
            "mae_m",
            "rmse_m",
            "r2",
        ):
            fields.append(QgsField(name, QVariant.Double))
        return fields

    @staticmethod
    def _pixel_size_in_crs(layer, target_crs, target_center, transform_context):
        to_source = QgsCoordinateTransform(
            target_crs, layer.crs(), transform_context
        )
        to_target = QgsCoordinateTransform(
            layer.crs(), target_crs, transform_context
        )
        center = to_source.transform(target_center)
        origin = to_target.transform(center)
        pixel_x = layer.rasterUnitsPerPixelX()
        pixel_y = layer.rasterUnitsPerPixelY()
        point_x = to_target.transform(QgsPointXY(center.x() + pixel_x, center.y()))
        point_y = to_target.transform(QgsPointXY(center.x(), center.y() - pixel_y))
        resolution_x = math.hypot(point_x.x() - origin.x(), point_x.y() - origin.y())
        resolution_y = math.hypot(point_y.x() - origin.x(), point_y.y() - origin.y())
        return max(resolution_x, resolution_y)

    @staticmethod
    def _source_path(layer):
        source = layer.source().split("|", 1)[0]
        return os.path.expandvars(os.path.expanduser(source))

    def processAlgorithm(self, parameters, context, feedback):
        try:
            import numpy as np
            from osgeo import gdal
        except ImportError as exc:
            raise QgsProcessingException(
                self.tr("This QGIS installation needs its bundled GDAL and NumPy modules: {}")
                .format(exc)
            )

        gdal.UseExceptions()
        rasters = self.parameterAsLayerList(parameters, self.RASTERS, context)
        if len(rasters) < 2:
            raise QgsProcessingException(
                self.tr("Select at least two input height rasters.")
            )
        if any(not isinstance(layer, QgsRasterLayer) or not layer.isValid() for layer in rasters):
            raise QgsProcessingException(self.tr("All input rasters must be valid."))
        if len({layer.id() for layer in rasters}) != len(rasters):
            raise QgsProcessingException(
                self.tr("Each input raster must be selected only once.")
            )

        reference_layer = self.parameterAsRasterLayer(
            parameters, self.REFERENCE_RASTER, context
        )
        if reference_layer is None:
            reference_index = 0
        else:
            reference_index = next(
                (
                    index
                    for index, layer in enumerate(rasters)
                    if layer.id() == reference_layer.id()
                ),
                -1,
            )
            if reference_index < 0:
                raise QgsProcessingException(
                    self.tr(
                        "The reference raster must also be included in the input rasters."
                    )
                )

        band_number = self.parameterAsInt(parameters, self.BAND, context)
        analysis_crs = self.parameterAsCrs(parameters, self.ANALYSIS_CRS, context)
        if (
            not analysis_crs.isValid()
            or analysis_crs.isGeographic()
            or analysis_crs.mapUnits() != QGSUNITTYPES_DISTANCEMETERS
        ):
            raise QgsProcessingException(
                self.tr("Choose a projected analysis CRS whose map units are metres.")
            )
        requested_extent = self.parameterAsExtent(
            parameters, self.EXTENT, context, analysis_crs
        )
        if (
            requested_extent is None
            or requested_extent.isNull()
            or requested_extent.isEmpty()
        ):
            raise QgsProcessingException(
                self.tr("Choose a valid comparison extent, such as the map canvas extent.")
            )

        transform_context = context.transformContext()
        center = requested_extent.center()
        pixel_sizes = []
        for layer in rasters:
            if not layer.crs().isValid():
                raise QgsProcessingException(
                    self.tr("Raster '{}' has no valid CRS.").format(layer.name())
                )
            if band_number < 1 or band_number > layer.bandCount():
                raise QgsProcessingException(
                    self.tr("Raster '{}' has no band {}.").format(
                        layer.name(), band_number
                    )
                )
            try:
                pixel_sizes.append(
                    self._pixel_size_in_crs(
                        layer, analysis_crs, center, transform_context
                    )
                )
            except Exception as exc:
                raise QgsProcessingException(
                    self.tr("Could not measure pixels in raster '{}': {}")
                    .format(layer.name(), exc)
                )
        resolution = max(pixel_sizes)
        if not math.isfinite(resolution) or resolution <= 0:
            raise QgsProcessingException(
                self.tr("Could not determine a valid common grid size.")
            )

        # Snap to a stable metric grid at the coarsest input pixel dimension.
        xmin = math.floor(requested_extent.xMinimum() / resolution) * resolution
        xmax = math.ceil(requested_extent.xMaximum() / resolution) * resolution
        ymin = math.floor(requested_extent.yMinimum() / resolution) * resolution
        ymax = math.ceil(requested_extent.yMaximum() / resolution) * resolution
        columns = int(round((xmax - xmin) / resolution))
        rows = int(round((ymax - ymin) / resolution))
        if columns < 1 or rows < 1:
            raise QgsProcessingException(self.tr("The chosen extent is too small."))

        output_path = self.parameterAsOutputLayer(
            parameters, self.DIFFERENCE_RASTER, context
        )
        if not output_path:
            raise QgsProcessingException(
                self.tr("Choose a destination for the difference raster.")
            )
        summary_fields = self._summary_fields()
        summary_sink, summary_id = self.parameterAsSink(
            parameters,
            self.SUMMARY_TABLE,
            context,
            summary_fields,
            QGSWKBTYPES_NOGEOMETRY,
            QgsCoordinateReferenceSystem(),
        )
        if summary_sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.SUMMARY_TABLE)
            )

        comparison_indices = [
            index for index in range(len(rasters)) if index != reference_index
        ]
        temp_directory = tempfile.TemporaryDirectory(prefix="qgis_height_compare_")
        aligned_datasets = []
        output_dataset = None
        output_bands = []
        open_datasets = []
        bands = []
        summary_rows = []
        try:
            for index, layer in enumerate(rasters):
                if feedback.isCanceled():
                    return {}
                source_path = self._source_path(layer)
                source_dataset = gdal.Open(source_path, gdal.GA_ReadOnly)
                if source_dataset is None:
                    raise QgsProcessingException(
                        self.tr("Could not open raster '{}'. Use a GDAL-readable file.")
                        .format(layer.name())
                    )
                source_band = source_dataset.GetRasterBand(band_number)
                if source_band is None:
                    source_dataset = None
                    raise QgsProcessingException(
                        self.tr("Raster '{}' does not contain band {}.").format(
                            layer.name(), band_number
                        )
                    )
                source_scale = source_band.GetScale()
                source_offset = source_band.GetOffset()
                source_nodata = source_band.GetNoDataValue()
                scale = 1.0 if source_scale is None else float(source_scale)
                offset = 0.0 if source_offset is None else float(source_offset)
                selected_band_path = os.path.join(
                    temp_directory.name, "selected_band_{:03d}.tif".format(index)
                )
                selected_dataset = gdal.Translate(
                    selected_band_path,
                    source_dataset,
                    options=gdal.TranslateOptions(
                        format="GTiff",
                        bandList=[band_number],
                        creationOptions=["TILED=YES", "COMPRESS=DEFLATE"],
                    ),
                )
                if selected_dataset is None:
                    source_dataset = None
                    raise QgsProcessingException(
                        self.tr("Could not extract band {} from '{}'.").format(
                            band_number, layer.name()
                        )
                    )
                selected_dataset.FlushCache()
                selected_dataset = None
                source_dataset = None

                aligned_path = os.path.join(
                    temp_directory.name, "aligned_{:03d}.tif".format(index)
                )
                warp_options = gdal.WarpOptions(
                    format="GTiff",
                    outputBounds=(xmin, ymin, xmax, ymax),
                    width=columns,
                    height=rows,
                    dstSRS=analysis_crs.toWkt(),
                    resampleAlg="average",
                    srcNodata=source_nodata,
                    dstNodata=self.NODATA,
                    outputType=gdal.GDT_Float32,
                    multithread=True,
                    warpMemoryLimit=256,
                    creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3"],
                )
                warped_dataset = gdal.Warp(
                    aligned_path, selected_band_path, options=warp_options
                )
                if warped_dataset is None:
                    raise QgsProcessingException(
                        self.tr("Could not align raster '{}' to the comparison grid.")
                        .format(layer.name())
                    )
                warped_dataset.FlushCache()
                warped_dataset = None
                aligned_datasets.append(
                    {
                        "layer": layer,
                        "path": aligned_path,
                        "scale": scale,
                        "offset": offset,
                    }
                )
                feedback.setProgress(int(5 + 20 * (index + 1) / len(rasters)))

            driver = gdal.GetDriverByName("GTiff")
            output_dataset = driver.Create(
                output_path,
                columns,
                rows,
                len(comparison_indices),
                gdal.GDT_Float32,
                options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3"],
            )
            if output_dataset is None:
                raise QgsProcessingException(
                    self.tr("Could not create the difference raster output.")
                )
            output_dataset.SetGeoTransform((xmin, resolution, 0, ymax, 0, -resolution))
            output_dataset.SetProjection(analysis_crs.toWkt())
            output_dataset.SetMetadataItem(
                "REFERENCE_RASTER", rasters[reference_index].name()
            )
            for output_band_number, comparison_index in enumerate(
                comparison_indices, start=1
            ):
                output_band = output_dataset.GetRasterBand(output_band_number)
                output_band.SetNoDataValue(self.NODATA)
                output_band.SetDescription(
                    "{} minus {}".format(
                        rasters[comparison_index].name(),
                        rasters[reference_index].name(),
                    )
                )
                output_bands.append(output_band)

            open_datasets = [
                gdal.Open(item["path"], gdal.GA_ReadOnly)
                for item in aligned_datasets
            ]
            if any(dataset is None for dataset in open_datasets):
                raise QgsProcessingException(
                    self.tr("Could not read an aligned raster from temporary storage.")
                )
            bands = [dataset.GetRasterBand(1) for dataset in open_datasets]
            reference_data = aligned_datasets[reference_index]
            reference_band = bands[reference_index]
            total_blocks = math.ceil(columns / self.BLOCK_SIZE) * math.ceil(
                rows / self.BLOCK_SIZE
            )
            block_number = 0
            accumulators = [
                {
                    "count": 0,
                    "sum_reference": 0.0,
                    "sum_comparison": 0.0,
                    "sum_difference": 0.0,
                    "sum_absolute_difference": 0.0,
                    "sum_squared_difference": 0.0,
                    "sum_squared_reference": 0.0,
                }
                for _index in comparison_indices
            ]

            for row_offset in range(0, rows, self.BLOCK_SIZE):
                height = min(self.BLOCK_SIZE, rows - row_offset)
                for column_offset in range(0, columns, self.BLOCK_SIZE):
                    if feedback.isCanceled():
                        return {}
                    width = min(self.BLOCK_SIZE, columns - column_offset)
                    reference_raw = reference_band.ReadAsArray(
                        column_offset, row_offset, width, height
                    ).astype(np.float64, copy=False)
                    reference_values = (
                        reference_raw * reference_data["scale"]
                        + reference_data["offset"]
                    )
                    valid_reference = (reference_raw != self.NODATA) & np.isfinite(
                        reference_values
                    )

                    for output_index, comparison_index in enumerate(
                        comparison_indices
                    ):
                        comparison_data = aligned_datasets[comparison_index]
                        comparison_raw = bands[comparison_index].ReadAsArray(
                            column_offset, row_offset, width, height
                        ).astype(np.float64, copy=False)
                        comparison_values = (
                            comparison_raw * comparison_data["scale"]
                            + comparison_data["offset"]
                        )
                        valid = (
                            valid_reference
                            & (comparison_raw != self.NODATA)
                            & np.isfinite(comparison_values)
                        )
                        differences = comparison_values - reference_values
                        difference_block = np.full(
                            (height, width), self.NODATA, dtype=np.float32
                        )
                        difference_block[valid] = differences[valid].astype(
                            np.float32, copy=False
                        )
                        output_bands[output_index].WriteArray(
                            difference_block, column_offset, row_offset
                        )

                        values = differences[valid]
                        reference_valid = reference_values[valid]
                        comparison_valid = comparison_values[valid]
                        accumulator = accumulators[output_index]
                        accumulator["count"] += int(values.size)
                        accumulator["sum_reference"] += float(
                            np.sum(reference_valid, dtype=np.float64)
                        )
                        accumulator["sum_comparison"] += float(
                            np.sum(comparison_valid, dtype=np.float64)
                        )
                        accumulator["sum_difference"] += float(
                            np.sum(values, dtype=np.float64)
                        )
                        accumulator["sum_absolute_difference"] += float(
                            np.sum(np.abs(values), dtype=np.float64)
                        )
                        accumulator["sum_squared_difference"] += float(
                            np.sum(values * values, dtype=np.float64)
                        )
                        accumulator["sum_squared_reference"] += float(
                            np.sum(reference_valid * reference_valid, dtype=np.float64)
                        )

                    block_number += 1
                    feedback.setProgress(
                        min(99, 25 + int(74 * block_number / max(1, total_blocks)))
                    )

            for output_index, comparison_index in enumerate(comparison_indices):
                accumulator = accumulators[output_index]
                count = accumulator["count"]
                if count:
                    mean_reference = accumulator["sum_reference"] / count
                    mean_comparison = accumulator["sum_comparison"] / count
                    bias = accumulator["sum_difference"] / count
                    mae = accumulator["sum_absolute_difference"] / count
                    rmse = math.sqrt(accumulator["sum_squared_difference"] / count)
                    reference_sst = (
                        accumulator["sum_squared_reference"]
                        - accumulator["sum_reference"] * mean_reference
                    )
                    r2 = (
                        1.0 - accumulator["sum_squared_difference"] / reference_sst
                        if reference_sst > 0
                        else None
                    )
                else:
                    mean_reference = mean_comparison = bias = mae = rmse = r2 = None
                summary_row = {
                    "reference": rasters[reference_index].name(),
                    "comparison": rasters[comparison_index].name(),
                    "valid_cells": count,
                    "mean_reference_m": mean_reference,
                    "mean_comparison_m": mean_comparison,
                    "bias_comparison_minus_reference_m": bias,
                    "mae_m": mae,
                    "rmse_m": rmse,
                    "r2": r2,
                }
                feature = QgsFeature(summary_fields)
                feature.setAttributes(
                    [summary_row[field.name()] for field in summary_fields]
                )
                if not summary_sink.addFeature(feature, QGSFEATURESINK_FASTINSERT):
                    raise QgsProcessingException(
                        self.tr("Could not write a raster comparison summary row.")
                    )
                summary_rows.append(summary_row)
                feedback.pushInfo(
                    self.tr(
                        "{} vs {}: {} valid grid cell(s), bias {} m, MAE {} m, RMSE {} m."
                    ).format(
                        summary_row["comparison"],
                        summary_row["reference"],
                        count,
                        "n/a" if bias is None else "{:.3f}".format(bias),
                        "n/a" if mae is None else "{:.3f}".format(mae),
                        "n/a" if rmse is None else "{:.3f}".format(rmse),
                    )
                )

            for dataset in open_datasets:
                dataset = None
            for band in output_bands:
                band.FlushCache()
            output_dataset.FlushCache()
            output_dataset = None
            # QGIS 3.12 has flushBuffer() but not finalize().
            finalize_sink = getattr(summary_sink, "finalize", None)
            if callable(finalize_sink):
                finalize_sink()
            else:
                flush_sink = getattr(summary_sink, "flushBuffer", None)
                if callable(flush_sink) and not flush_sink():
                    raise QgsProcessingException(
                        self.tr("Could not flush the raster summary table to its output.")
                    )
            if not any(row["valid_cells"] for row in summary_rows):
                raise QgsProcessingException(
                    self.tr(
                        "No valid overlapping height cells were found. Check the extent, "
                        "NoData metadata, and selected raster bands."
                    )
                )
            feedback.pushInfo(
                self.tr(
                    "Used a {:.3f} m grid (the coarsest input pixel dimension) over {} × {} cells."
                ).format(resolution, columns, rows)
            )
        finally:
            bands = []
            open_datasets = []
            output_bands = []
            output_dataset = None
            temp_directory.cleanup()

        return {
            self.DIFFERENCE_RASTER: output_path,
            self.SUMMARY_TABLE: summary_id,
        }
