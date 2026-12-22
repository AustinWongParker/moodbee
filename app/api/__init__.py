"""JSON API. Every module in this folder with a Blueprint named `bp` is registered automatically,
so a new feature adds its own file (e.g. `entries.py` with url_prefix "/api/entries") without editing others."""
import importlib
import pkgutil


def register(app):
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{__name__}.{info.name}")
        bp = getattr(module, "bp", None)
        if bp is not None:
            app.register_blueprint(bp)
