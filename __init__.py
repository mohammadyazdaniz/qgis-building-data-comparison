def classFactory(iface):
    from .building_data_comparison import BuildingDataComparisonPlugin

    return BuildingDataComparisonPlugin(iface)
