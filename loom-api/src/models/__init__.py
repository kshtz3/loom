"""ORM models, one module per table group. `register_all_tables` registers every table."""
import importlib
import pkgutil


def register_all_tables() -> None:
    """Import every model module so each table is present on Base.metadata."""
    for info in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{info.name}")
