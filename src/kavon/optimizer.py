"""LLVM IR optimization pipeline (new pass manager) shared by JIT and AOT."""

from __future__ import annotations

import llvmlite.binding as llvm

VALID_OPT_LEVELS = (0, 1, 2, 3)


def optimize_module(
    module: llvm.ModuleRef,
    target_machine: llvm.TargetMachine,
    opt_level: int,
) -> None:
    """Run LLVM's default per-module pipeline at ``opt_level`` in place.

    This is the middle-end optimization pipeline used by clang-style drivers:
    mem2reg/SROA, inlining, GVN, loop simplification/rotation/unrolling,
    bounds-check elimination via scalar evolution, loop/SLP vectorization, etc.
    """
    if opt_level not in VALID_OPT_LEVELS:
        raise ValueError(f"invalid optimization level: {opt_level}")
    tuning = llvm.create_pipeline_tuning_options(speed_level=opt_level)
    pass_builder = llvm.create_pass_builder(target_machine, tuning)
    manager = pass_builder.getModulePassManager()
    manager.run(module, pass_builder)
