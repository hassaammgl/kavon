"""Backward-compatible shim for the former ``mylang`` package name.

New code should import :mod:`kavon` directly.
"""

import importlib
import sys

from kavon import *  # noqa: F401,F403
from kavon import __all__, __version__  # noqa: F401

for _module_name in (
    "ast_nodes",
    "cli",
    "codegen",
    "driver",
    "errors",
    "lexer",
    "loader",
    "native",
    "optimizer",
    "parser",
    "tokens",
    "typechecker",
    "typesys",
):
    _module = importlib.import_module(f"kavon.{_module_name}")
    sys.modules[f"{__name__}.{_module_name}"] = _module
    globals()[_module_name] = _module
