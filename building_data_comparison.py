import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import Qgis, QgsApplication, QgsMessageLog
from qgis.PyQt.QtWidgets import QMessageBox

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from .provider import BuildingComparisonProvider
from .height_field_dialog import HeightFieldMappingDialog


from .compat import enum_value

QGIS_WARNING = enum_value(Qgis, "MessageLevel", "Warning")

class BuildingDataComparisonPlugin:
    """Register the comparison algorithms in QGIS Processing Toolbox."""

    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.action = None
        self.raster_action = None

    def initProcessing(self):
        if self.provider is None:
            self.provider = BuildingComparisonProvider()
            QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        self.initProcessing()
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        self.action = QAction(
            QIcon(icon_path),
            self.tr("Compare building layers…"),
            self.iface.mainWindow(),
        )
        self.action.triggered.connect(self._open_comparison)
        self.iface.addPluginToMenu("Building Data Comparison", self.action)
        self.iface.addToolBarIcon(self.action)

        raster_icon_path = os.path.join(os.path.dirname(__file__), "raster_icon.svg")
        self.raster_action = QAction(
            QIcon(raster_icon_path),
            self.tr("Compare raster height layers…"),
            self.iface.mainWindow(),
        )
        self.raster_action.triggered.connect(self._open_raster_comparison)
        self.iface.addPluginToMenu("Building Data Comparison", self.raster_action)

    def tr(self, text):
        return QCoreApplication.translate("BuildingDataComparisonPlugin", text)

    def _open_comparison(self):
        dialog = HeightFieldMappingDialog(self.iface, self.iface.mainWindow())
        execute_dialog = getattr(dialog, "exec", None)
        if execute_dialog is None:
            execute_dialog = dialog.exec_
        accepted_code = getattr(dialog, "Accepted", None)
        if accepted_code is None:
            accepted_code = dialog.DialogCode.Accepted
        if execute_dialog() != accepted_code or dialog.parameters is None:
            return

        try:
            try:
                from qgis.processing import createAlgorithmDialog
            except ImportError:
                from processing.tools.general import createAlgorithmDialog

            algorithm_dialog = createAlgorithmDialog(
                "building_data_comparison:compare_multiple_building_layers",
                dialog.parameters,
            )
            if algorithm_dialog is None:
                raise RuntimeError(self.tr("The comparison algorithm is unavailable."))

            # QGIS's Processing multi-layer widget does not preselect values
            # passed to createAlgorithmDialog(). Set the selected project
            # layers directly so the per-layer height mapping stays aligned.
            layers_wrapper = algorithm_dialog.mainWidget().wrappers.get("LAYERS")
            layers_widget = getattr(layers_wrapper, "widget", None)
            layers_preselected = False
            requested_layers = dialog.parameters["LAYERS"]
            requested_layer_ids = [layer.id() for layer in requested_layers]
            if layers_widget is not None:
                for method_name in (
                    "setSelectedItems",
                    "setSelectedLayers",
                    "setLayers",
                    "setValue",
                ):
                    setter = getattr(layers_widget, method_name, None)
                    if setter is None:
                        continue
                    try:
                        setter(requested_layers)
                        current_value = layers_wrapper.parameterValue()
                        current_layer_ids = [
                            value.id()
                            if callable(getattr(value, "id", None))
                            else str(value)
                            for value in (current_value or [])
                        ]
                    except Exception as exc:
                        QgsMessageLog.logMessage(
                            self.tr("Could not preselect layers using {}: {}")
                            .format(method_name, exc),
                            "Building Data Comparison",
                            QGIS_WARNING,
                        )
                        continue
                    if current_layer_ids == requested_layer_ids:
                        layers_preselected = True
                        break

            if not layers_preselected:
                QMessageBox.information(
                    self.iface.mainWindow(),
                    self.tr("Select the input layers"),
                    self.tr(
                        "This QGIS version cannot prefill the Processing layer list. "
                        "In the next dialog, select the same layers again. Your "
                        "per-layer height field choices are saved."
                    ),
                )

            canvas = self.iface.mapCanvas()
            previous_map_tool = canvas.mapTool()
            algorithm_dialog.show()
            execute_algorithm_dialog = getattr(algorithm_dialog, "exec", None)
            if execute_algorithm_dialog is None:
                execute_algorithm_dialog = algorithm_dialog.exec_
            execute_algorithm_dialog()
            if canvas.mapTool() != previous_map_tool:
                try:
                    canvas.mapTool().reset()
                except Exception as exc:
                    QgsMessageLog.logMessage(
                        self.tr("Could not reset the temporary map tool: {}")
                        .format(exc),
                        "Building Data Comparison",
                        QGIS_WARNING,
                    )
                canvas.setMapTool(previous_map_tool)
            algorithm_dialog.results()
            algorithm_dialog.close()
        except Exception as exc:
            QMessageBox.critical(
                self.iface.mainWindow(),
                self.tr("Could not open comparison tool"),
                self.tr("Could not open the Processing dialog: {}")
                .format(exc),
            )

    def _open_raster_comparison(self):
        try:
            try:
                from qgis.processing import createAlgorithmDialog
            except ImportError:
                from processing.tools.general import createAlgorithmDialog

            algorithm_dialog = createAlgorithmDialog(
                "building_data_comparison:compare_raster_height_layers", {}
            )
            if algorithm_dialog is None:
                raise RuntimeError(self.tr("The raster comparison algorithm is unavailable."))

            canvas = self.iface.mapCanvas()
            previous_map_tool = canvas.mapTool()
            algorithm_dialog.show()
            execute_dialog = getattr(algorithm_dialog, "exec", None)
            if execute_dialog is None:
                execute_dialog = algorithm_dialog.exec_
            execute_dialog()
            if canvas.mapTool() != previous_map_tool:
                try:
                    canvas.mapTool().reset()
                except Exception as exc:
                    QgsMessageLog.logMessage(
                        self.tr("Could not reset the temporary map tool: {}")
                        .format(exc),
                        "Building Data Comparison",
                        QGIS_WARNING,
                    )
                canvas.setMapTool(previous_map_tool)
            algorithm_dialog.results()
            algorithm_dialog.close()
        except Exception as exc:
            QMessageBox.critical(
                self.iface.mainWindow(),
                self.tr("Could not open raster comparison tool"),
                self.tr("Could not open the Processing dialog: {}")
                .format(exc),
            )

    def unload(self):
        if self.raster_action is not None:
            self.iface.removePluginMenu("Building Data Comparison", self.raster_action)
            self.raster_action = None
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("Building Data Comparison", self.action)
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
