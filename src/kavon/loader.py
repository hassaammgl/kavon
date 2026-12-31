"""Loading of source files and their imported libraries."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .ast_nodes import GenericClassInstance, GenericInstance, GenericMethodInstance, Import, Program
from .errors import CompileError
from .lexer import tokenize
from .parser import parse
from .typesys import BUILTIN_MODULES

STDLIB_SOURCE_MODULES = frozenset({"collections"})
STDLIB_DIR = Path(__file__).parent / "stdlib"


@dataclass(slots=True)
class ModuleUnit:
    name: str | None  # None for the root program
    file: str | None  # display path; None for the root program
    program: Program
    imports: tuple[str, ...]


@dataclass(slots=True)
class Compilation:
    root: ModuleUnit
    modules: dict[str, ModuleUnit]
    order: list[str]  # user modules in dependency order
    generic_instances: list[GenericInstance] = field(default_factory=list)
    generic_class_instances: list[GenericClassInstance] = field(default_factory=list)
    generic_method_instances: list[GenericMethodInstance] = field(default_factory=list)


def _import_names(program: Program) -> tuple[str, ...]:
    names: dict[str, None] = {}
    for item in program.items:
        if isinstance(item, Import):
            names.setdefault(item.name, None)
    return tuple(names)


def _import_line(program: Program, name: str) -> int:
    for item in program.items:
        if isinstance(item, Import) and item.name == name:
            return item.line
    raise AssertionError(f"import '{name}' not found")


def load_compilation(
    source: str, base_dir: str | Path | None = None
) -> Compilation:
    """Parse the root source and load any imported user libraries.

    User libraries are looked up in ``<base_dir>/libs/<name>.kav``. If no file
    exists, names in ``BUILTIN_MODULES`` resolve to compiler-provided standard
    libraries. Missing libraries and import cycles are compile errors.
    """
    base = Path(base_dir).resolve() if base_dir is not None else None
    modules: dict[str, ModuleUnit] = {}
    order: list[str] = []
    loading: list[str] = []

    def parse_unit(name: str, display: str, text: str) -> Program:
        try:
            return parse(tokenize(text))
        except CompileError as error:
            raise CompileError(error.message, line=error.line, file=display) from None

    def resolve(name: str, importer: ModuleUnit, line: int) -> None:
        if name in loading:
            raise CompileError(
                f"circular import involving '{name}'",
                line=line,
                file=importer.file,
            )
        if name in modules:
            return

        if base is not None:
            path = base / "libs" / f"{name}.kav"
            display = f"libs/{name}.kav"
            if path.is_file():
                try:
                    text = path.read_text()
                except OSError as error:
                    raise CompileError(
                        f"cannot read library '{name}': {error.strerror or error}",
                        line=line,
                        file=importer.file,
                    ) from None
                program = parse_unit(name, display, text)
                unit = ModuleUnit(name, display, program, ())
                names = _import_names(program)
                loading.append(name)
                try:
                    for imported in names:
                        resolve(imported, unit, _import_line(program, imported))
                finally:
                    loading.pop()
                unit.imports = names
                modules[name] = unit
                order.append(name)
                return

        if name in STDLIB_SOURCE_MODULES:
            path = STDLIB_DIR / f"{name}.kav"
            display = f"stdlib/{name}.kav"
            try:
                text = path.read_text()
            except OSError as error:
                raise CompileError(
                    f"cannot read standard library '{name}': "
                    f"{error.strerror or error}",
                    line=line,
                    file=importer.file,
                ) from None
            program = parse_unit(name, display, text)
            unit = ModuleUnit(name, display, program, ())
            names = _import_names(program)
            loading.append(name)
            try:
                for imported in names:
                    resolve(imported, unit, _import_line(program, imported))
            finally:
                loading.pop()
            unit.imports = names
            modules[name] = unit
            order.append(name)
            return

        if name in BUILTIN_MODULES:
            return

        raise CompileError(
            f"cannot find library '{name}'", line=line, file=importer.file
        )

    root_program = parse(tokenize(source))
    root = ModuleUnit(None, None, root_program, ())
    names = _import_names(root_program)
    for name in names:
        resolve(name, root, _import_line(root_program, name))

    root.imports = names
    return Compilation(root=root, modules=modules, order=order)


def single_module(program: Program) -> Compilation:
    """Wrap an already-parsed program as a root-only compilation."""
    root = ModuleUnit(None, None, program, _import_names(program))
    return Compilation(root=root, modules={}, order=[])
