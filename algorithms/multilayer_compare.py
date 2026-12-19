"""Compare multiple QGIS polygon layers against one chosen reference."""

import csv
import json
import math

from qgis.PyQt.QtCore import QCoreApplication, QVariant
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsFeatureSink,
    QgsGeometry,
    QgsField,
    QgsFields,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterCrs,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
    QgsProcessingParameterVectorLayer,
    QgsSpatialIndex,
    QgsRectangle,
    QgsUnitTypes,
    QgsWkbTypes,
)


from ..compat import enum_value

QGSPROCESSINGPARAMETERDEFINITION_FLAGHIDDEN = enum_value(QgsProcessingParameterDefinition, "Flag", "FlagHidden")
QGSPROCESSINGPARAMETERNUMBER_DOUBLE = enum_value(QgsProcessingParameterNumber, "Type", "Double")
QGSPROCESSING_TYPEVECTORANYGEOMETRY = enum_value(QgsProcessing, "SourceType", "TypeVectorAnyGeometry")
QGSPROCESSING_TYPEVECTORPOLYGON = enum_value(QgsProcessing, "SourceType", "TypeVectorPolygon")
QGSWKBTYPES_POLYGONGEOMETRY = enum_value(QgsWkbTypes, "GeometryType", "PolygonGeometry")
QGSUNITTYPES_DISTANCEMETERS = enum_value(QgsUnitTypes, "DistanceUnit", "DistanceMeters")
QGSFEATURESINK_FASTINSERT = enum_value(QgsFeatureSink, "Flag", "FastInsert")
QGSWKBTYPES_MULTIPOLYGON = enum_value(QgsWkbTypes, "Type", "MultiPolygon")
QGSPROCESSING_TYPEVECTOR = enum_value(QgsProcessing, "SourceType", "TypeVector")
QGSWKBTYPES_NOGEOMETRY = enum_value(QgsWkbTypes, "Type", "NoGeometry")

class MultiLayerBuildingComparisonAlgorithm(QgsProcessingAlgorithm):
    """Match each comparison layer to a selected reference layer."""

    LAYERS = "LAYERS"
    AREA_MODE = "AREA_MODE"
    AREA_EXTENT = "AREA_EXTENT"
    SELECTION_LAYER = "SELECTION_LAYER"
    ANALYSIS_CRS = "ANALYSIS_CRS"
    REFERENCE_LAYER = "REFERENCE_LAYER"
    ID_FIELD = "ID_FIELD"
    HEIGHT_FIELD_MAP = "HEIGHT_FIELD_MAP"
    MIN_IOU = "MIN_IOU"
    OUTPUT = "OUTPUT"
    SUMMARY_TABLE = "SUMMARY_TABLE"
    SUMMARY = "SUMMARY"

    def tr(self, text):
        return QCoreApplication.translate("MultiLayerBuildingComparison", text)

    def createInstance(self):
        return MultiLayerBuildingComparisonAlgorithm()

    def name(self):
        return "compare_multiple_building_layers"

    def displayName(self):
        return self.tr("Compare multiple building layers")

    def group(self):
        return self.tr("Building Data Comparison")

    def groupId(self):
        return "building_data_comparison"

    def shortHelpString(self):
        return self.tr(
            "Select at least two polygon layers. The algorithm compares every "
            "other layer against the selected reference layer using one-to-one "
            "maximum-IoU matching (blank reference uses the first input layer), "
            "writes matched and unmatched source geometries to a GIS output, "
            "adds a reference-based "
            "summary table to QGIS, and writes the same summary to CSV. Height "
            "fields are detected per layer from common names; use the plugin "
            "menu to select a "
            "different field manually. Height values must be in metres. The "
            "analysis CRS must be "
            "projected in metres; EPSG:28992 is the default for this project. "
            "For large layers, limit processing to an extent: use the current "
            "map canvas extent, enter a custom extent, or derive an extent from "
            "selected features in the input layers. Features intersecting the "
            "extent are compared using their full footprints."
        )

    def initAlgorithm(self, config=None):
        layers_parameter = QgsProcessingParameterMultipleLayers(
            self.LAYERS,
            self.tr("Input building polygon layers (select 2 or more)"),
            layerType=QGSPROCESSING_TYPEVECTORPOLYGON,
        )
        layers_parameter.setMinimumNumberInputs(2)
        self.addParameter(layers_parameter)
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.REFERENCE_LAYER,
                self.tr("Reference / ground-truth polygon layer (optional)"),
                types=[QGSPROCESSING_TYPEVECTORPOLYGON],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.AREA_MODE,
                self.tr("Limit processing area"),
                options=[
                    self.tr("Entire input layers"),
                    self.tr("Current map canvas or custom extent"),
                    self.tr("Extent of selected features in input layers"),
                ],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterExtent(
                self.AREA_EXTENT,
                self.tr("Processing extent (used for the extent option)"),
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterVectorLayer(
                self.SELECTION_LAYER,
                self.tr("Selection source layer (optional)"),
                types=[QGSPROCESSING_TYPEVECTORANYGEOMETRY],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterCrs(
                self.ANALYSIS_CRS,
                self.tr("Metric analysis CRS"),
                defaultValue=QgsCoordinateReferenceSystem("EPSG:28992"),
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.ID_FIELD,
                self.tr("Feature ID field (default: id if present; blank: QGIS feature IDs)"),
                defaultValue="id",
                optional=True,
            )
        )
        height_map_parameter = QgsProcessingParameterString(
            self.HEIGHT_FIELD_MAP,
            self.tr("Per-layer height field mapping (internal)"),
            optional=True,
        )
        height_map_parameter.setFlags(
            height_map_parameter.flags()
            | QGSPROCESSINGPARAMETERDEFINITION_FLAGHIDDEN
        )
        self.addParameter(height_map_parameter)
        self.addParameter(
            QgsProcessingParameterNumber(
                self.MIN_IOU,
                self.tr("Minimum footprint intersection-over-union (IoU)"),
                type=QGSPROCESSINGPARAMETERNUMBER_DOUBLE,
                defaultValue=0.10,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr("Matched and unmatched feature geometries"),
                type=QGSPROCESSING_TYPEVECTORPOLYGON,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.SUMMARY_TABLE,
                self.tr("Pairwise summary table (temporary table added to QGIS)"),
                type=QGSPROCESSING_TYPEVECTOR,
            )
        )
        self.addParameter(
            QgsProcessingParameterFileDestination(
                self.SUMMARY,
                self.tr("Pairwise summary CSV"),
                fileFilter="CSV files (*.csv)",
            )
        )

    @staticmethod
    def _number(value):
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    @staticmethod
    def _feature_id(feature, field_index):
        if field_index >= 0:
            value = feature.attribute(field_index)
            if value is not None and str(value).strip():
                return str(value)
        return str(feature.id())

    @staticmethod
    def detect_height_field(layer):
        """Return the best numeric height field match, or None."""
        candidates = (
            "height_m",
            "building_height_m",
            "heightmeter",
            "heightmeters",
            "building_height",
            "height_mean",
            "mean_height",
            "hgt_m",
            "hoogte_m",
            "bouwhoogte_m",
            "height",
            "h_m",
            "hgt",
            "hoogte",
            "bouwhoogte",
        )

        def normalized(name):
            return "".join(char for char in name.casefold() if char.isalnum())

        fields = layer.fields()
        numeric_fields = [
            (field.name(), normalized(field.name()))
            for field in fields
            if field.isNumeric()
        ]
        by_name = {name: field_name for field_name, name in numeric_fields}
        for candidate in candidates:
            match = by_name.get(normalized(candidate))
            if match:
                return match
        return None

    @staticmethod
    def _selected_features_extent(layers, target_crs, transform_context, feedback):
        selected_extent = None
        selected_count = 0
        for layer in layers:
            selected_ids = layer.selectedFeatureIds()
            if not selected_ids:
                continue
            if not layer.isValid() or not layer.crs().isValid():
                raise QgsProcessingException(
                    "Selected features are in a layer with an invalid CRS."
                )
            transform = QgsCoordinateTransform(
                layer.crs(), target_crs, transform_context
            )
            request = QgsFeatureRequest().setFilterFids(selected_ids)
            for feature in layer.getFeatures(request):
                if feedback.isCanceled():
                    return None, selected_count
                geometry = feature.geometry()
                if geometry.isNull() or geometry.isEmpty():
                    continue
                try:
                    geometry.transform(transform)
                except Exception as exc:
                    raise QgsProcessingException(
                        "Could not calculate the selected-feature extent for "
                        "layer '{}': {}".format(layer.name(), exc)
                    )
                feature_extent = geometry.boundingBox()
                if feature_extent.isNull() or feature_extent.isEmpty():
                    continue
                if selected_extent is None:
                    selected_extent = QgsRectangle(feature_extent)
                else:
                    selected_extent.combineExtentWith(feature_extent)
                selected_count += 1
        return selected_extent, selected_count

    def _read_layer(
        self,
        layer,
        target_crs,
        transform_context,
        id_field,
        height_field,
        feedback,
        area_extent=None,
        area_geometry=None,
    ):
        if not layer.isValid():
            raise QgsProcessingException(self.tr("An input layer is invalid."))
        if QgsWkbTypes.geometryType(layer.wkbType()) != QGSWKBTYPES_POLYGONGEOMETRY:
            raise QgsProcessingException(
                self.tr("Layer '{}' is not a polygon layer.").format(layer.name())
            )
        if not layer.crs().isValid():
            raise QgsProcessingException(
                self.tr("Layer '{}' has no valid CRS.").format(layer.name())
            )

        fields = layer.fields()
        id_index = fields.indexFromName(id_field) if id_field else -1
        height_index = fields.indexFromName(height_field) if height_field else -1
        if id_field == "id" and id_index < 0:
            feedback.pushInfo(
                self.tr("Layer '{}' has no 'id' field. Using QGIS feature IDs for this layer.")
                .format(layer.name())
            )
        elif id_field and id_index < 0:
            raise QgsProcessingException(
                self.tr("Layer '{}' has no '{}' ID field.").format(layer.name(), id_field)
            )
        if height_field and height_index < 0:
            raise QgsProcessingException(
                self.tr("Layer '{}' has no '{}' height field.").format(
                    layer.name(), height_field
                )
            )

        transform = QgsCoordinateTransform(
            layer.crs(), target_crs, transform_context
        )
        request = QgsFeatureRequest()
        if area_extent is not None:
            extent_transform = QgsCoordinateTransform(
                target_crs, layer.crs(), transform_context
            )
            try:
                layer_extent = extent_transform.transformBoundingBox(area_extent)
            except Exception as exc:
                raise QgsProcessingException(
                    self.tr("Could not transform the processing extent for layer '{}': {}")
                    .format(layer.name(), exc)
                )
            request.setFilterRect(layer_extent)
        records = []
        invalid_count = 0
        total = max(1, layer.featureCount())
        for index, feature in enumerate(layer.getFeatures(request)):
            if feedback.isCanceled():
                break
            geometry = feature.geometry()
            if geometry.isNull() or geometry.isEmpty():
                invalid_count += 1
                continue
            if not geometry.isGeosValid():
                geometry = geometry.makeValid()
            if geometry.isNull() or geometry.isEmpty():
                invalid_count += 1
                continue
            if QgsWkbTypes.geometryType(geometry.wkbType()) != QGSWKBTYPES_POLYGONGEOMETRY:
                invalid_count += 1
                continue
            try:
                geometry.transform(transform)
            except Exception as exc:
                raise QgsProcessingException(
                    self.tr("Could not transform features in layer '{}': {}")
                    .format(layer.name(), exc)
                )
            geometry = geometry.convertToType(QGSWKBTYPES_POLYGONGEOMETRY, True)
            if geometry.isNull() or geometry.isEmpty():
                invalid_count += 1
                continue
            if area_geometry is not None and not geometry.intersects(area_geometry):
                continue
            area = geometry.area()
            if area <= 0:
                invalid_count += 1
                continue
            height = (
                self._number(feature.attribute(height_index))
                if height_index >= 0
                else None
            )
            records.append(
                {
                    "id": self._feature_id(feature, id_index),
                    "geometry": geometry,
                    "area": area,
                    "height": height,
                }
            )
            if index % 1000 == 0:
                feedback.setProgress(min(20, int(20 * index / total)))
        feedback.pushInfo(
            self.tr("{}: read {} polygon(s); skipped {} invalid/empty feature(s).")
            .format(layer.name(), len(records), invalid_count)
        )
        return records

    @staticmethod
    def _build_index(records):
        index = QgsSpatialIndex()
        for record_number, record in enumerate(records):
            feature = QgsFeature()
            feature.setId(record_number + 1)
            feature.setGeometry(record["geometry"])
            index.addFeature(feature)
        return index

    @staticmethod
    def _match_pair(records_a, records_b, min_iou, feedback, progress_start, progress_end):
        index_b = MultiLayerBuildingComparisonAlgorithm._build_index(records_b)
        candidates = []
        for index_a, record_a in enumerate(records_a):
            if index_a % 1000 == 0:
                if feedback.isCanceled():
                    return [], set(), set()
                fraction = index_a / max(1, len(records_a))
                feedback.setProgress(
                    int(progress_start + (progress_end - progress_start) * fraction)
                )
            for indexed_id in index_b.intersects(record_a["geometry"].boundingBox()):
                index_b_record = indexed_id - 1
                record_b = records_b[index_b_record]
                geometry_b = record_b["geometry"]
                if not record_a["geometry"].intersects(geometry_b):
                    continue
                intersection = record_a["geometry"].intersection(geometry_b)
                intersection_area = intersection.area()
                if intersection_area <= 0:
                    continue
                union_area = record_a["area"] + record_b["area"] - intersection_area
                if union_area <= 0:
                    continue
                iou = intersection_area / union_area
                if iou < min_iou:
                    continue
                centroid_distance = record_a["geometry"].centroid().distance(
                    geometry_b.centroid()
                )
                candidates.append(
                    (
                        iou,
                        intersection_area,
                        centroid_distance,
                        index_a,
                        index_b_record,
                    )
                )

        candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))
        used_a = set()
        used_b = set()
        matches = []
        for candidate in candidates:
            iou, intersection_area, _distance, index_a, index_b_record = candidate
            if index_a in used_a or index_b_record in used_b:
                continue
            used_a.add(index_a)
            used_b.add(index_b_record)
            matches.append(
                {
                    "index_a": index_a,
                    "index_b": index_b_record,
                    "iou": iou,
                    "intersection_area": intersection_area,
                }
            )
        return matches, used_a, used_b

    @staticmethod
    def _output_fields():
        fields = QgsFields()
        fields.append(QgsField("pair_id", QVariant.String))
        fields.append(QgsField("source_a", QVariant.String))
        fields.append(QgsField("id_a", QVariant.String))
        fields.append(QgsField("source_b", QVariant.String))
        fields.append(QgsField("id_b", QVariant.String))
        fields.append(QgsField("side", QVariant.String))
        fields.append(QgsField("status", QVariant.String))
        fields.append(QgsField("iou", QVariant.Double))
        fields.append(QgsField("intersection_m2", QVariant.Double))
        fields.append(QgsField("sym_diff_m2", QVariant.Double))
        fields.append(QgsField("height_a", QVariant.Double))
        fields.append(QgsField("height_b", QVariant.Double))
        fields.append(QgsField("height_delta_m", QVariant.Double))
        return fields

    @staticmethod
    def _summary_table_fields():
        fields = QgsFields()
        for name in ("source_a", "source_b"):
            fields.append(QgsField(name, QVariant.String))
        for name in (
            "features_a",
            "features_b",
            "matched_pairs",
            "unmatched_a",
            "unmatched_b",
            "height_pairs",
        ):
            fields.append(QgsField(name, QVariant.Int))
        for name in (
            "mean_area_a_m2",
            "mean_area_b_m2",
            "mean_iou",
            "mean_sym_diff_m2",
            "height_bias_b_minus_a_m",
            "height_mae_m",
            "height_rmse_m",
        ):
            fields.append(QgsField(name, QVariant.Double))
        return fields

    @staticmethod
    def _add_output(sink, fields, geometry, values):
        output_geometry = geometry.convertToType(QGSWKBTYPES_POLYGONGEOMETRY, True)
        if output_geometry.isNull() or output_geometry.isEmpty():
            return
        feature = QgsFeature(fields)
        feature.setGeometry(output_geometry)
        feature.setAttributes(values)
        sink.addFeature(feature, QGSFEATURESINK_FASTINSERT)

    def processAlgorithm(self, parameters, context, feedback):
        layers = self.parameterAsLayerList(parameters, self.LAYERS, context)
        if len(layers) < 2:
            raise QgsProcessingException(self.tr("Select at least two input layers."))
        if len({layer.id() for layer in layers}) != len(layers):
            raise QgsProcessingException(self.tr("Each input layer must be selected only once."))
        reference_layer = self.parameterAsVectorLayer(
            parameters, self.REFERENCE_LAYER, context
        )
        if reference_layer is None:
            reference_layer_index = 0
        else:
            reference_layer_index = next(
                (
                    index
                    for index, layer in enumerate(layers)
                    if layer.id() == reference_layer.id()
                ),
                -1,
            )
            if reference_layer_index < 0:
                raise QgsProcessingException(
                    self.tr(
                        "The reference layer must also be included in the input layers."
                    )
                )
        feedback.pushInfo(
            self.tr("Using '{}' as the reference layer.").format(
                layers[reference_layer_index].name()
            )
        )

        analysis_crs = self.parameterAsCrs(parameters, self.ANALYSIS_CRS, context)
        if not analysis_crs.isValid() or analysis_crs.isGeographic():
            raise QgsProcessingException(
                self.tr("Choose a valid projected analysis CRS in metres.")
            )
        if analysis_crs.mapUnits() != QGSUNITTYPES_DISTANCEMETERS:
            raise QgsProcessingException(
                self.tr("Choose a projected analysis CRS whose map units are metres.")
            )

        id_field = self.parameterAsString(parameters, self.ID_FIELD, context).strip()
        raw_height_field_map = self.parameterAsString(
            parameters, self.HEIGHT_FIELD_MAP, context
        ).strip()
        if raw_height_field_map:
            try:
                height_field_map = json.loads(raw_height_field_map)
            except json.JSONDecodeError as exc:
                raise QgsProcessingException(
                    self.tr("The per-layer height field mapping is invalid: {}")
                    .format(exc)
                )
            if not isinstance(height_field_map, dict):
                raise QgsProcessingException(
                    self.tr("The per-layer height field mapping must be an object.")
                )
        else:
            height_field_map = {}
        min_iou = self.parameterAsDouble(parameters, self.MIN_IOU, context)
        area_mode = self.parameterAsEnum(parameters, self.AREA_MODE, context)
        area_extent = None
        area_geometry = None
        if area_mode == 1:
            area_extent = self.parameterAsExtent(
                parameters, self.AREA_EXTENT, context, analysis_crs
            )
            if area_extent is None or area_extent.isNull() or area_extent.isEmpty():
                raise QgsProcessingException(
                    self.tr(
                        "Choose an extent. Use the extent control's menu to copy "
                        "the current map canvas extent, or draw/enter an extent."
                    )
                )
        elif area_mode == 2:
            selection_layer = self.parameterAsVectorLayer(
                parameters, self.SELECTION_LAYER, context
            )
            selection_layers = [selection_layer] if selection_layer else layers
            area_extent, selected_count = self._selected_features_extent(
                selection_layers, analysis_crs, context.transformContext(), feedback
            )
            if feedback.isCanceled():
                return {}
            if area_extent is None or selected_count == 0:
                raise QgsProcessingException(
                    self.tr(
                        "No selected input features were found. Select features "
                        "in one or more input layers, then run again."
                    )
                )
            feedback.pushInfo(
                self.tr("Using the combined extent of {} selected feature(s).")
                .format(selected_count)
            )
        if area_extent is not None:
            area_geometry = QgsGeometry.fromRect(area_extent)
            feedback.pushInfo(
                self.tr("Filtering input layers to the chosen processing extent.")
            )
        records_by_layer = []
        total_layers = len(layers)
        for layer_number, layer in enumerate(layers):
            if feedback.isCanceled():
                return {}
            height_choice = height_field_map.get(layer.id(), "__AUTO__")
            if height_choice == "__AUTO__" or height_choice is None:
                height_field = self.detect_height_field(layer)
                field_selection_mode = "auto-detected"
            elif not str(height_choice).strip():
                height_field = None
                field_selection_mode = "disabled"
            else:
                height_field = str(height_choice).strip()
                field_selection_mode = "manually selected"
                if layer.fields().indexFromName(height_field) < 0:
                    raise QgsProcessingException(
                        self.tr("Layer '{}' does not contain selected height field '{}'.")
                        .format(layer.name(), height_field)
                    )
            if height_field:
                feedback.pushInfo(
                    self.tr("{}: using height field '{}' ({}).")
                    .format(layer.name(), height_field, field_selection_mode)
                )
            else:
                feedback.pushInfo(
                    self.tr(
                        "{}: no height field was selected or detected; height "
                        "statistics will be skipped for this layer."
                    ).format(layer.name())
                )
            feedback.pushInfo(self.tr("Reading layer '{}'.").format(layer.name()))
            records = self._read_layer(
                layer,
                analysis_crs,
                context.transformContext(),
                id_field,
                height_field,
                feedback,
                area_extent,
                area_geometry,
            )
            if feedback.isCanceled():
                return {}
            records_by_layer.append((layer.name(), records))
            feedback.setProgress(min(20, int(20 * (layer_number + 1) / total_layers)))

        pairs = [
            (reference_layer_index, index)
            for index in range(len(records_by_layer))
            if index != reference_layer_index
        ]
        summary_path = self.parameterAsFileOutput(parameters, self.SUMMARY, context)
        summary_table_fields = self._summary_table_fields()
        summary_table_sink, summary_table_id = self.parameterAsSink(
            parameters,
            self.SUMMARY_TABLE,
            context,
            summary_table_fields,
            QGSWKBTYPES_NOGEOMETRY,
            QgsCoordinateReferenceSystem(),
        )
        if summary_table_sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(parameters, self.SUMMARY_TABLE)
            )
        output_fields = self._output_fields()
        sink, output_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            output_fields,
            QGSWKBTYPES_MULTIPOLYGON,
            analysis_crs,
        )
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, self.OUTPUT))

        summary_rows = []
        for pair_number, (layer_index_a, layer_index_b) in enumerate(pairs):
            if feedback.isCanceled():
                return {}
            name_a, records_a = records_by_layer[layer_index_a]
            name_b, records_b = records_by_layer[layer_index_b]
            feedback.pushInfo(
                self.tr("Matching {} feature(s) to {} feature(s): {} / {}.")
                .format(len(records_a), len(records_b), name_a, name_b)
            )
            pair_progress_start = 20 + 75 * pair_number / len(pairs)
            pair_progress_end = 20 + 75 * (pair_number + 1) / len(pairs)
            matches, used_a, used_b = self._match_pair(
                records_a,
                records_b,
                min_iou,
                feedback,
                pair_progress_start,
                pair_progress_end,
            )
            if feedback.isCanceled():
                return {}

            height_deltas = []
            ious = []
            symmetric_differences = []
            for match_number, match in enumerate(matches):
                index_a = match["index_a"]
                index_b = match["index_b"]
                record_a = records_a[index_a]
                record_b = records_b[index_b]
                height_a = record_a["height"]
                height_b = record_b["height"]
                height_delta = (
                    height_b - height_a
                    if height_a is not None and height_b is not None
                    else None
                )
                if height_delta is not None:
                    height_deltas.append(height_delta)
                iou = match["iou"]
                ious.append(iou)
                symmetric_difference = max(
                    0.0,
                    record_a["area"]
                    + record_b["area"]
                    - 2.0 * match["intersection_area"],
                )
                symmetric_differences.append(symmetric_difference)
                pair_id = "{}:{}:{}:{}".format(
                    layer_index_a, layer_index_b, index_a, index_b
                )
                common = [
                    pair_id,
                    name_a,
                    record_a["id"],
                    name_b,
                    record_b["id"],
                    None,
                    "matched",
                    iou,
                    match["intersection_area"],
                    symmetric_difference,
                    height_a,
                    height_b,
                    height_delta,
                ]
                values_a = list(common)
                values_a[5] = "A"
                self._add_output(sink, output_fields, record_a["geometry"], values_a)
                values_b = list(common)
                values_b[5] = "B"
                self._add_output(sink, output_fields, record_b["geometry"], values_b)
                if match_number % 2000 == 0 and feedback.isCanceled():
                    return {}

            for index_a, record_a in enumerate(records_a):
                if index_a in used_a:
                    continue
                values = [
                    "{}:{}:A:{}".format(layer_index_a, layer_index_b, index_a),
                    name_a,
                    record_a["id"],
                    name_b,
                    None,
                    "A",
                    "unmatched_a",
                    None,
                    None,
                    None,
                    record_a["height"],
                    None,
                    None,
                ]
                self._add_output(sink, output_fields, record_a["geometry"], values)

            for index_b, record_b in enumerate(records_b):
                if index_b in used_b:
                    continue
                values = [
                    "{}:{}:B:{}".format(layer_index_a, layer_index_b, index_b),
                    name_a,
                    None,
                    name_b,
                    record_b["id"],
                    "B",
                    "unmatched_b",
                    None,
                    None,
                    None,
                    None,
                    record_b["height"],
                    None,
                ]
                self._add_output(sink, output_fields, record_b["geometry"], values)

            if height_deltas:
                height_bias = sum(height_deltas) / len(height_deltas)
                height_mae = sum(abs(value) for value in height_deltas) / len(height_deltas)
                height_rmse = math.sqrt(
                    sum(value * value for value in height_deltas) / len(height_deltas)
                )
            else:
                height_bias = height_mae = height_rmse = None
            summary_row = {
                "source_a": name_a,
                "source_b": name_b,
                "features_a": len(records_a),
                "features_b": len(records_b),
                "mean_area_a_m2": (
                    sum(record["area"] for record in records_a) / len(records_a)
                    if records_a
                    else None
                ),
                "mean_area_b_m2": (
                    sum(record["area"] for record in records_b) / len(records_b)
                    if records_b
                    else None
                ),
                "matched_pairs": len(matches),
                "unmatched_a": len(records_a) - len(used_a),
                "unmatched_b": len(records_b) - len(used_b),
                "mean_iou": sum(ious) / len(ious) if ious else None,
                "mean_sym_diff_m2": (
                    sum(symmetric_differences) / len(symmetric_differences)
                    if symmetric_differences
                    else None
                ),
                "height_pairs": len(height_deltas),
                "height_bias_b_minus_a_m": height_bias,
                "height_mae_m": height_mae,
                "height_rmse_m": height_rmse,
            }
            summary_rows.append(summary_row)
            summary_feature = QgsFeature(summary_table_fields)
            summary_feature.setAttributes(
                [summary_row[field.name()] for field in summary_table_fields]
            )
            if not summary_table_sink.addFeature(
                summary_feature, QGSFEATURESINK_FASTINSERT
            ):
                raise QgsProcessingException(
                    self.tr("Could not write a row to the pairwise summary table.")
                )
            feedback.setProgress(20 + int(75 * (pair_number + 1) / len(pairs)))

        summary_fields = [
            "source_a",
            "source_b",
            "features_a",
            "features_b",
            "mean_area_a_m2",
            "mean_area_b_m2",
            "matched_pairs",
            "unmatched_a",
            "unmatched_b",
            "mean_iou",
            "mean_sym_diff_m2",
            "height_pairs",
            "height_bias_b_minus_a_m",
            "height_mae_m",
            "height_rmse_m",
        ]
        with open(summary_path, "w", newline="", encoding="utf-8-sig") as summary_file:
            writer = csv.DictWriter(summary_file, fieldnames=summary_fields)
            writer.writeheader()
            writer.writerows(summary_rows)

        # QGIS 3.12 has flushBuffer() but not finalize().
        finalize_sink = getattr(summary_table_sink, "finalize", None)
        if callable(finalize_sink):
            finalize_sink()
        else:
            flush_sink = getattr(summary_table_sink, "flushBuffer", None)
            if callable(flush_sink) and not flush_sink():
                raise QgsProcessingException(
                    self.tr("Could not flush the pairwise summary table to its output.")
                )

        feedback.pushInfo(
            self.tr(
                "Wrote {} pairwise summary row(s) to the QGIS table and CSV."
            )
            .format(len(summary_rows))
        )
        return {
            self.OUTPUT: output_id,
            self.SUMMARY_TABLE: summary_table_id,
            self.SUMMARY: summary_path,
        }
