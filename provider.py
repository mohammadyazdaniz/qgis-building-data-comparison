import os

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .algorithms.multilayer_compare import MultiLayerBuildingComparisonAlgorithm
from .algorithms.raster_compare import RasterHeightComparisonAlgorithm


class BuildingComparisonProvider(QgsProcessingProvider):
    def id(self):
        return "building_data_comparison"

    def name(self):
        return self.tr("Building Data Comparison")

    def longName(self):
        return self.name()

    def icon(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        return QIcon(icon_path)

    def loadAlgorithms(self):
        self.addAlgorithm(MultiLayerBuildingComparisonAlgorithm())
        self.addAlgorithm(RasterHeightComparisonAlgorithm())
