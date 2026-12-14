"""Reference and layer picker with per-layer height field selectors."""

import json

from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes

from .algorithms.multilayer_compare import MultiLayerBuildingComparisonAlgorithm


from .compat import enum_value

QGSWKBTYPES_POLYGONGEOMETRY = enum_value(QgsWkbTypes, "GeometryType", "PolygonGeometry")

class HeightFieldMappingDialog(QDialog):
    """Select a reference layer, comparison layers, and height fields."""

    AUTO_DETECT = "__AUTO__"

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.parameters = None
        self.layer_rows = []
        self.setWindowTitle("Compare building layers")
        self.setMinimumSize(760, 480)
        self.setSizeGripEnabled(True)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Choose the reference layer, then select the other polygon layers "
            "to compare with it. The reference is included automatically. "
            "Height fields are detected independently for each layer when "
            "possible. Use each Height field drop-down to choose a different "
            "field, or skip height statistics for that layer. Height values "
            "should be in metres."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        reference_row = QHBoxLayout()
        reference_row.addWidget(QLabel("Reference / ground-truth layer", self))
        self.reference_combo = QComboBox(self)
        self.reference_combo.setMinimumWidth(360)
        reference_row.addWidget(self.reference_combo, 1)
        layout.addLayout(reference_row)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(
            ["Include", "Input polygon layer", "Height field"]
        )
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(1, 300)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        # Qt 5.11 (QGIS 3.12) exposes these enums on QAbstractItemView itself,
        # while newer Qt versions also expose the scoped enum classes.
        selection_behavior = getattr(
            QAbstractItemView, "SelectionBehavior", QAbstractItemView
        )
        edit_trigger = getattr(QAbstractItemView, "EditTrigger", QAbstractItemView)
        self.table.setSelectionBehavior(selection_behavior.SelectRows)
        self.table.setEditTriggers(edit_trigger.NoEditTriggers)
        layout.addWidget(self.table, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.cancel_button = QPushButton("Cancel", self)
        self.continue_button = QPushButton("Continue to analysis", self)
        self.continue_button.setDefault(True)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.continue_button)
        layout.addLayout(button_row)

        self.cancel_button.clicked.connect(self.reject)
        self.continue_button.clicked.connect(self._prepare_parameters)
        self._populate_layers()

    def _populate_layers(self):
        project_layers = [
            layer
            for layer in QgsProject.instance().mapLayers().values()
            if isinstance(layer, QgsVectorLayer)
            and layer.isValid()
            and QgsWkbTypes.geometryType(layer.wkbType())
            == QGSWKBTYPES_POLYGONGEOMETRY
        ]
        self.table.setRowCount(len(project_layers))

        try:
            selected_layer_ids = {
                layer.id() for layer in self.iface.layerTreeView().selectedLayers()
            }
        except Exception:
            selected_layer_ids = set()

        for layer in project_layers:
            self.reference_combo.addItem(layer.name(), layer.id())
            self.reference_combo.setItemData(
                self.reference_combo.count() - 1, layer.source(), 3
            )
        selected_reference_index = next(
            (
                index
                for index, layer in enumerate(project_layers)
                if layer.id() in selected_layer_ids
            ),
            0,
        )
        if project_layers:
            self.reference_combo.setCurrentIndex(selected_reference_index)
        else:
            self.reference_combo.setEnabled(False)

        for row, layer in enumerate(project_layers):
            use_layer = QCheckBox(self.table)
            use_layer.setChecked(layer.id() in selected_layer_ids)
            self.table.setCellWidget(row, 0, use_layer)

            layer_item = QTableWidgetItem(layer.name())
            layer_item.setToolTip(layer.source())
            self.table.setItem(row, 1, layer_item)

            height_combo = QComboBox(self.table)
            detected_field = MultiLayerBuildingComparisonAlgorithm.detect_height_field(
                layer
            )
            if detected_field:
                height_combo.addItem(
                    "Auto-detect: {}".format(detected_field), self.AUTO_DETECT
                )
            else:
                height_combo.addItem("Auto-detect (no match found)", self.AUTO_DETECT)
            height_combo.addItem("Skip height statistics", "")
            for field in layer.fields():
                height_combo.addItem(
                    "{} ({})".format(field.name(), field.typeName()), field.name()
                )
            self.table.setCellWidget(row, 2, height_combo)
            self.layer_rows.append((layer, use_layer, height_combo))

        if not project_layers:
            self.table.setRowCount(1)
            message = QTableWidgetItem("Load polygon layers into the QGIS project first.")
            self.table.setItem(0, 1, message)
            self.continue_button.setEnabled(False)

    def _prepare_parameters(self):
        reference_layer_id = self.reference_combo.currentData()
        reference_row = next(
            (
                (layer, use_layer, height_combo)
                for layer, use_layer, height_combo in self.layer_rows
                if layer.id() == reference_layer_id
            ),
            None,
        )
        if reference_row is None:
            QMessageBox.warning(
                self,
                "Choose a reference layer",
                "Select a polygon reference layer from the drop-down.",
            )
            return
        # The chosen reference is always part of the comparison, even if its
        # checkbox was previously cleared.
        reference_row[1].setChecked(True)
        selected_rows = [
            (layer, height_combo)
            for layer, use_layer, height_combo in self.layer_rows
            if use_layer.isChecked()
        ]
        if len(selected_rows) < 2:
            QMessageBox.warning(
                self,
                "Choose input layers",
                "Select at least two polygon layers to compare.",
            )
            return

        height_map = {
            layer.id(): height_combo.currentData()
            for layer, height_combo in selected_rows
        }
        self.parameters = {
            MultiLayerBuildingComparisonAlgorithm.LAYERS: [
                layer for layer, _height_combo in selected_rows
            ],
            MultiLayerBuildingComparisonAlgorithm.REFERENCE_LAYER: reference_row[0],
            MultiLayerBuildingComparisonAlgorithm.ID_FIELD: "id",
            MultiLayerBuildingComparisonAlgorithm.HEIGHT_FIELD_MAP: json.dumps(
                height_map
            ),
        }
        self.accept()
