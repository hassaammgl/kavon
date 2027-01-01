"""The mylang compiler package."""

from .driver import compile_to_llvm, run
from .errors import BuildError, CompileError
from .native import build_executable, build_sanitized_executable, emit_object

__all__ = [
    "BuildError",
    "CompileError",
    "build_executable",
    "compile_to_llvm",
    "emit_object",
    "run",
]
__version__ = "0.22.0"
