import os

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import QCoreApplication
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QMessageBox

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from .provider import BuildingComparisonProvider
from .height_field_dialog import HeightFieldMappingDialog


class BuildingDataComparisonPlugin:
    """Register the comparison algorithms in QGIS Processing Toolbox."""

    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.action = None

    def initGui(self):
        self.provider = BuildingComparisonProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        self.action = QAction(
            QIcon(icon_path),
            self.tr("Compare building layers…"),
            self.iface.mainWindow(),
        )
        self.action.triggered.connect(self._open_comparison)
        self.iface.addPluginToMenu("Building Data Comparison", self.action)
        self.iface.addToolBarIcon(self.action)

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
            if layers_widget is None or not hasattr(layers_widget, "setSelectedItems"):
                algorithm_dialog.close()
                raise RuntimeError(
                    self.tr("Could not preselect the input layers in the Processing dialog.")
                )
            layers_widget.setSelectedItems(
                dialog.parameters["LAYERS"]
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
                except Exception:
                    pass
                canvas.setMapTool(previous_map_tool)
            algorithm_dialog.results()
            algorithm_dialog.close()
        except Exception as exc:
            QMessageBox.critical(
                self.iface.mainWindow(),
                self.tr("Could not open comparison tool"),
                self.tr("{}\n\nMake sure the QGIS Processing plugin is enabled.")
                .format(exc),
            )

    def unload(self):
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("Building Data Comparison", self.action)
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
