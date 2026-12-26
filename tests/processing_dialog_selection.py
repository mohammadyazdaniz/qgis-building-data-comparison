"""Smoke check the vector Processing layer picker in QGIS 3 and QGIS 4.

Run with the installation's python-qgis.bat in a headless Qt environment.
"""

import importlib.util
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
plugin_dir = os.path.dirname(os.path.dirname(__file__))
spec = importlib.util.spec_from_file_location(
    "building_data_comparison",
    os.path.join(plugin_dir, "__init__.py"),
    submodule_search_locations=[plugin_dir],
)
module = importlib.util.module_from_spec(spec)
sys.modules["building_data_comparison"] = module
spec.loader.exec_module(module)

import qgis
sys.path.insert(0, os.path.join(os.path.dirname(qgis.__file__), "..", "plugins"))

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer

if Qgis.QGIS_VERSION_INT >= 40000:
    from processing.gui.algorithm_widget import AlgorithmWidget
else:
    from processing.gui.AlgorithmDialog import AlgorithmDialog as AlgorithmWidget

from building_data_comparison.provider import BuildingComparisonProvider
from building_data_comparison.building_data_comparison import BuildingDataComparisonPlugin

app = QgsApplication([], True)
app.initQgis()
provider = BuildingComparisonProvider()
QgsApplication.processingRegistry().addProvider(provider)
layer_a = QgsVectorLayer("Polygon?crs=EPSG:28992", "A", "memory")
layer_b = QgsVectorLayer("Polygon?crs=EPSG:28992", "B", "memory")
QgsProject.instance().addMapLayer(layer_a)
QgsProject.instance().addMapLayer(layer_b)
algorithm = QgsApplication.processingRegistry().algorithmById(
    "building_data_comparison:compare_multiple_building_layers"
)
dialog = AlgorithmWidget(algorithm)
widget = dialog.mainWidget()
wrapper = (
    widget.wrapper("LAYERS")
    if Qgis.QGIS_VERSION_INT >= 40000
    else widget.wrappers["LAYERS"]
)
dialog.setParameters({"LAYERS": [layer_a, layer_b]})
assert BuildingDataComparisonPlugin._preselect_layers(dialog, [layer_a, layer_b])
assert len(wrapper.parameterValue()) == 2
context = (
    widget.processingContext()
    if Qgis.QGIS_VERSION_INT >= 40000
    else dialog.processingContext()
)
wrapper.setParameterValue([], context)
assert BuildingDataComparisonPlugin._preselect_layers(dialog, [layer_a, layer_b])
assert len(wrapper.parameterValue()) == 2
print("QGIS {} layer selection passed".format(Qgis.QGIS_VERSION), flush=True)
