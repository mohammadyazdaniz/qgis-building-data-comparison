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

    @staticmethod
    def _preselect_layers(algorithm_dialog, requested_layers):
        """Check or restore the layer selection across QGIS Processing APIs."""
        main_widget = algorithm_dialog.mainWidget()
        wrapper_lookup = getattr(main_widget, "wrapper", None)
        if callable(wrapper_lookup):
            layers_wrapper = wrapper_lookup("LAYERS")
        else:
            layers_wrapper = getattr(main_widget, "wrappers", {}).get("LAYERS")
        if layers_wrapper is None:
            return False

        def selection_matches():
            current = layers_wrapper.parameterValue() or []
            if len(current) != len(requested_layers):
                return False
            for value, layer in zip(current, requested_layers):
                if isinstance(value, str):
                    if value not in (layer.id(), layer.source()):
                        return False
                elif (
                    not callable(getattr(value, "id", None))
                    or value.id() != layer.id()
                ):
                    return False
            return True

        if selection_matches():
            return True

        set_parameter = getattr(layers_wrapper, "setParameterValue", None)
        context_getter = getattr(main_widget, "processingContext", None)
        if not callable(context_getter):
            context_getter = getattr(algorithm_dialog, "processingContext", None)
        if callable(set_parameter) and callable(context_getter):
            try:
                set_parameter(requested_layers, context_getter())
                if selection_matches():
                    return True
            except Exception as exc:
                QgsMessageLog.logMessage(
                    "Could not preselect Processing layers: {}".format(exc),
                    "Building Data Comparison",
                    QGIS_WARNING,
                )

        layers_widget = getattr(layers_wrapper, "widget", None)
        if callable(layers_widget):
            layers_widget = layers_widget()
        if layers_widget is not None:
            for method_name in (
                "setSelectedItems",
                "setSelectedLayers",
                "setLayers",
                "setValue",
            ):
                setter = getattr(layers_widget, method_name, None)
                if not callable(setter):
                    continue
                try:
                    setter(requested_layers)
                    if selection_matches():
                        return True
                except Exception as exc:
                    QgsMessageLog.logMessage(
                        "Could not preselect layers using {}: {}".format(
                            method_name, exc
                        ),
                        "Building Data Comparison",
                        QGIS_WARNING,
                    )
        return False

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

            layers_preselected = self._preselect_layers(
                algorithm_dialog, dialog.parameters["LAYERS"]
            )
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
