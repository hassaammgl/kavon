"""Ahead-of-time native compilation: LLVM IR -> object file -> executable."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import llvmlite.binding as llvm

from .driver import compile_to_llvm
from .errors import BuildError
from .optimizer import optimize_module

DEFAULT_OPT_LEVEL = 2
LINKERS = ("clang", "cc", "gcc")


def _initialize_native_target() -> None:
    try:
        llvm.initialize()
    except RuntimeError:
        pass  # newer llvmlite initializes itself
    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()


def _find_linker() -> str:
    for name in LINKERS:
        path = shutil.which(name)
        if path is not None:
            return path
    raise BuildError(
        "no system linker driver found (install clang, cc, or gcc)"
    )


def emit_object(
    source: str,
    base_dir: str | Path | None = None,
    opt_level: int = DEFAULT_OPT_LEVEL,
) -> bytes:
    """Compile source to a native object file and return its bytes."""
    if opt_level not in (0, 1, 2, 3):
        raise BuildError(f"invalid optimization level: {opt_level}")
    ir_text = compile_to_llvm(source, base_dir=base_dir)
    _initialize_native_target()
    try:
        module = llvm.parse_assembly(ir_text)
        module.verify()
        target = llvm.Target.from_default_triple()
        # PIC + small code model produce clean PIE objects on modern Linux
        # linkers, so no DT_TEXTREL relocations are needed.
        machine = target.create_target_machine(
            opt=opt_level, reloc="pic", codemodel="small"
        )
        optimize_module(module, machine, opt_level)
        module.verify()
        return bytes(machine.emit_object(module))
    except RuntimeError as error:
        raise BuildError(f"LLVM object emission failed: {error}") from None


def build_sanitized_executable(
    source: str,
    output: str | Path,
    base_dir: str | Path | None = None,
    opt_level: int = 1,
    sanitizers: tuple[str, ...] = ("address", "undefined"),
) -> Path:
    """Compile and link a native binary with clang memory/UB sanitizers."""
    if opt_level not in (0, 1, 2, 3):
        raise BuildError(f"invalid optimization level: {opt_level}")
    output_path = Path(output)
    if output_path.exists() and output_path.is_dir():
        raise BuildError(f"output path is a directory: {output_path}")
    clang = shutil.which("clang")
    if clang is None:
        raise BuildError(
            "clang is required for sanitizer builds (install clang)"
        )
    ir_text = compile_to_llvm(source, base_dir=base_dir)
    with tempfile.TemporaryDirectory(prefix="mylang-sanitize-") as temp_dir:
        ir_path = Path(temp_dir) / "program.ll"
        ir_path.write_text(ir_text)
        command = [
            clang,
            f"-O{opt_level}",
            "-g",
            "-fno-omit-frame-pointer",
            f"-fsanitize={','.join(sanitizers)}",
            "-Wno-override-module",
            str(ir_path),
            "-o",
            str(output_path),
            "-lm",
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except OSError as error:
            raise BuildError(
                f"could not run sanitizer compiler '{clang}': "
                f"{error.strerror or error}"
            ) from None
        except subprocess.TimeoutExpired:
            raise BuildError("sanitizer compiler timed out") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        suffix = f": {detail}" if detail else ""
        raise BuildError(f"sanitizer build failed{suffix}")
    if not output_path.is_file():
        raise BuildError(
            "sanitizer build did not produce the output file: "
            f"{output_path}"
        )
    return output_path


def build_executable(
    source: str,
    output: str | Path,
    base_dir: str | Path | None = None,
    opt_level: int = DEFAULT_OPT_LEVEL,
) -> Path:
    """Compile source and link it into a standalone native executable."""
    if opt_level not in (0, 1, 2, 3):
        raise BuildError(f"invalid optimization level: {opt_level}")

    output_path = Path(output)
    if output_path.exists() and output_path.is_dir():
        raise BuildError(f"output path is a directory: {output_path}")

    linker = _find_linker()
    object_bytes = emit_object(source, base_dir=base_dir, opt_level=opt_level)

    with tempfile.TemporaryDirectory(prefix="mylang-build-") as temp_dir:
        object_path = Path(temp_dir) / "program.o"
        object_path.write_bytes(object_bytes)
        command = [linker, str(object_path), "-o", str(output_path), "-lm"]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except OSError as error:
            raise BuildError(
                f"could not run linker '{linker}': {error.strerror or error}"
            ) from None
        except subprocess.TimeoutExpired:
            raise BuildError(f"linker '{linker}' timed out") from None

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        suffix = f": {detail}" if detail else ""
        raise BuildError(f"linking failed ({Path(linker).name}){suffix}")
    if not output_path.is_file():
        raise BuildError(
            f"linker '{linker}' did not produce the output file: {output_path}"
        )
    return output_path
