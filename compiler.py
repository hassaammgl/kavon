#!/usr/bin/env python3
"""Compatibility entry point for the Kavon compiler.

Run ``kavon run program.kav`` / ``kavon build program.kav -o program`` via the
installed CLI, or invoke this script directly with the same arguments. For
example::

    python compiler.py run program.kav
    python compiler.py build program.kav -o program
"""

from __future__ import annotations

import sys

if __package__ in (None, "") and sys.path and sys.path[0]:
    # Running as a script keeps ``src`` on the path when not installed.
    pass

from kavon import (
    BuildError,
    CompileError,
    __version__,
    build_executable,
    compile_to_llvm,
    emit_object,
    run,
)
from kavon.cli import main

__all__ = [
    "BuildError",
    "CompileError",
    "build_executable",
    "compile_to_llvm",
    "emit_object",
    "run",
    "main",
    "__version__",
]

if __name__ == "__main__":
    main()
