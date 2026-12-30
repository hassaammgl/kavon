"""Compilation pipeline and in-process JIT execution."""

from ctypes import CFUNCTYPE, c_int32
from pathlib import Path

import llvmlite.binding as llvm

from .codegen import generate
from .loader import load_compilation
from .optimizer import optimize_module
from .typechecker import TypeChecker


def compile_to_llvm(
    source: str, base_dir: str | Path | None = None
) -> str:
    """Compile source text to LLVM IR.

    ``base_dir`` is the project directory whose ``libs/`` folder is searched
    for user libraries. Without it only built-in libraries are available.
    """
    compilation = load_compilation(source, base_dir=base_dir)
    TypeChecker(compilation).check()
    return generate(compilation)


def run(source: str, base_dir: str | Path | None = None) -> int:
    """Compile source text and execute its main() function, returning its result."""
    code = compile_to_llvm(source, base_dir=base_dir)

    try:
        llvm.initialize()
    except RuntimeError:
        pass  # newer llvmlite initializes itself

    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()

    module = llvm.parse_assembly(code)
    module.verify()

    machine = llvm.Target.from_default_triple().create_target_machine(opt=3)
    optimize_module(module, machine, 3)
    module.verify()
    engine = llvm.create_mcjit_compiler(module, machine)
    engine.finalize_object()
    return CFUNCTYPE(c_int32)(engine.get_function_address("main"))()
