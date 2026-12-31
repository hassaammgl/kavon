"""Command-line interface for the compiler."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

from .driver import run
from .errors import BuildError, CompileError
from .native import DEFAULT_OPT_LEVEL, build_executable

USAGE = (
    "usage: kavon build <program.kav> [-o <output>] [-O0|-O1|-O2|-O3]\n"
    "       kavon run <program.kav>\n"
    "       kavon <program.kav>\n"
)


def _read_source(path: Path) -> str:
    try:
        return path.read_text()
    except OSError as error:
        raise SystemExit(
            f"error: cannot read '{path}': {error.strerror or error}"
        ) from None


def _require_kav_source(path: Path) -> None:
    if path.suffix != ".kav":
        raise SystemExit(
            f"error: source file must have the '.kav' extension: {path}"
        )


def _run_file(program: str) -> None:
    source_path = Path(program)
    _require_kav_source(source_path)
    source = _read_source(source_path)
    try:
        print(run(source, base_dir=source_path.resolve().parent))
    except CompileError as error:
        raise SystemExit(f"error: {error}") from None


def _parse_build_args(args: Sequence[str]) -> tuple[str, str | None, int]:
    program: str | None = None
    output: str | None = None
    opt_level = DEFAULT_OPT_LEVEL
    index = 0

    while index < len(args):
        argument = args[index]
        if argument in ("-o", "--output"):
            if index + 1 >= len(args):
                raise SystemExit(USAGE.rstrip("\n"))
            output = args[index + 1]
            index += 2
        elif argument.startswith("--output="):
            output = argument.split("=", 1)[1]
            index += 1
        elif argument.startswith("-o") and len(argument) > 2:
            output = argument[2:]
            index += 1
        elif argument in ("-O0", "-O1", "-O2", "-O3"):
            opt_level = int(argument[2])
            index += 1
        elif argument.startswith("-"):
            raise SystemExit(USAGE.rstrip("\n"))
        else:
            if program is not None:
                raise SystemExit(USAGE.rstrip("\n"))
            program = argument
            index += 1

    if program is None or output == "":
        raise SystemExit(USAGE.rstrip("\n"))
    return program, output, opt_level


def _build(args: Sequence[str]) -> None:
    program, output, opt_level = _parse_build_args(args)
    source_path = Path(program)
    _require_kav_source(source_path)
    output_path = Path(output) if output is not None else Path("a.out")

    source = _read_source(source_path)
    try:
        if output_path.resolve() == source_path.resolve():
            raise BuildError("output file must not be the source file")
        build_executable(
            source,
            output_path,
            base_dir=source_path.resolve().parent,
            opt_level=opt_level,
        )
    except (BuildError, CompileError) as error:
        raise SystemExit(f"error: {error}") from None


def main(argv: Sequence[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else list(argv)

    if not args:
        raise SystemExit(USAGE.rstrip("\n"))

    if args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return

    if args[0] == "build":
        _build(args[1:])
        return

    if args[0] == "run":
        if len(args) != 2:
            raise SystemExit(USAGE.rstrip("\n"))
        _run_file(args[1])
        return

    # Backward-compatible shorthand: `kavon program.kav` JIT-runs the program.
    if len(args) != 1 or args[0].startswith("-"):
        raise SystemExit(USAGE.rstrip("\n"))
    _run_file(args[0])
