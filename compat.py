"""Resolve scoped enums while supporting older QGIS 3 Python bindings."""


def enum_value(owner, scope, member):
    """Prefer the Qt6 enum scope, falling back to legacy QGIS bindings."""
    scoped_enum = getattr(owner, scope, None)
    if scoped_enum is not None and hasattr(scoped_enum, member):
        return getattr(scoped_enum, member)
    return getattr(owner, member)
