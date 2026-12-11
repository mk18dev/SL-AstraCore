"""Language adapters and the registry that selects one per file.

`UniversalParser` is the only name this package exports for callers, and it
pulls in the whole structural model (`astra.models`). The dashboard never uses
it: it parses through `astra.parser.registry`. Importing the package for the
registry therefore paid for the model layer at import time — measured at
~600 ms of `-X importtime` under `dashboard_app` — so the name is resolved on
first access here, the same way `astra.storage` defers its backends.
"""

from __future__ import annotations

__all__ = ["UniversalParser"]


def __getattr__(name):
    if name == "UniversalParser":
        from astra.parser.universal_parser import UniversalParser

        return UniversalParser
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
