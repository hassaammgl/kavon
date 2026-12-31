"""The language's type system and numeric helpers."""

from __future__ import annotations

import math as _math
import struct
from dataclasses import dataclass
from enum import Enum
from typing import TypeAlias


class Type(Enum):
    INT = "int"
    INT_64 = "int_64"
    FLOAT = "float"
    FLOAT_64 = "float_64"
    BOOL = "bool"
    STRING = "string"
    VOID = "void"  # internal: result type of io.print, not a declarable type


@dataclass(frozen=True, slots=True)
class ArrayType:
    element: LangType
    length: int | None = None

    @property
    def value(self) -> str:
        return f"{self.element.value}[]"


@dataclass(frozen=True, slots=True)
class ClassType:
    name: str
    type_args: tuple[LangType, ...] = ()

    @property
    def value(self) -> str:
        if self.type_args:
            base = self.name.split("$g$", 1)[0]
            rendered = ", ".join(arg.value for arg in self.type_args)
            return f"{base}<{rendered}>"
        return self.name


@dataclass(frozen=True, slots=True)
class ListType:
    element: LangType

    @property
    def value(self) -> str:
        return f"list<{self.element.value}>"


@dataclass(frozen=True, slots=True)
class MapType:
    key: LangType
    value_type: LangType

    @property
    def value(self) -> str:
        return f"map<{self.key.value}, {self.value_type.value}>"


@dataclass(frozen=True, slots=True)
class SetType:
    element: LangType

    @property
    def value(self) -> str:
        return f"set<{self.element.value}>"


@dataclass(frozen=True, slots=True)
class StackType:
    element: LangType

    @property
    def value(self) -> str:
        return f"stack<{self.element.value}>"


@dataclass(frozen=True, slots=True)
class QueueType:
    element: LangType

    @property
    def value(self) -> str:
        return f"queue<{self.element.value}>"


@dataclass(frozen=True, slots=True)
class ObjectType:
    value_type: LangType

    @property
    def value(self) -> str:
        return f"object<{self.value_type.value}>"


@dataclass(frozen=True, slots=True)
class RefType:
    target: LangType
    mutable: bool
    auto: bool = False
    lifetime: str | None = None

    @property
    def value(self) -> str:
        prefix = ""
        if self.lifetime is not None:
            prefix = f"<{self.lifetime}>"
        if self.auto:
            return (
                f"rw ref{prefix} {self.target.value}"
                if self.mutable
                else f"ref{prefix} {self.target.value}"
            )
        return (
            f"&rw{prefix} {self.target.value}"
            if self.mutable
            else f"&{prefix} {self.target.value}"
        )


LangType: TypeAlias = (
    Type
    | ArrayType
    | ClassType
    | ListType
    | MapType
    | SetType
    | StackType
    | QueueType
    | ObjectType
    | RefType
)

PRIMITIVE_COPY_TYPES = frozenset(
    {Type.INT, Type.INT_64, Type.FLOAT, Type.FLOAT_64, Type.BOOL}
)

TYPE_NAMES = {
    member.value: member for member in Type if member is not Type.VOID
}

INTEGER_TYPES = frozenset({Type.INT, Type.INT_64})
FLOAT_TYPES = frozenset({Type.FLOAT, Type.FLOAT_64})
NUMERIC_TYPES = INTEGER_TYPES | FLOAT_TYPES
PRINTABLE_TYPES = NUMERIC_TYPES | {Type.BOOL, Type.STRING}

BUILTIN_MODULES = frozenset({"math", "string", "io"})
BUILTIN_MODULE_CONSTANTS: dict[str, dict[str, float]] = {
    "math": {"PI": _math.pi, "E": _math.e},
}

BUILTIN_MODULE_FUNCTIONS: dict[str, frozenset[str]] = {
    "math": frozenset(
        {
            "abs",
            "min",
            "max",
            "sqrt",
            "pow",
            "floor",
            "ceil",
            "sin",
            "cos",
            "tan",
        }
    ),
    "string": frozenset(
        {"length", "isEmpty", "compare", "equals", "concat", "charAt", "substring"}
    ),
    "io": frozenset(
        {"print", "input_int", "input_int_64", "input_float", "input_float_64"}
    ),
}

INT_BITS = {Type.INT: 32, Type.INT_64: 64}
INT_BOUNDS = {
    Type.INT: (-(2**31), 2**31 - 1),
    Type.INT_64: (-(2**63), 2**63 - 1),
}


def mangle_type(lang_type: LangType) -> str:
    """Return a deterministic identifier-safe encoding of a concrete type."""
    if isinstance(lang_type, Type):
        return lang_type.value
    if isinstance(lang_type, ClassType):
        escaped = "".join(
            char
            if char.isalnum()
            else "_d"
            if char == "."
            else "_u"
            if char == "_"
            else f"_x{ord(char):x}_"
            for char in lang_type.name
        )
        return f"c{len(lang_type.name)}_{escaped}"
    if isinstance(lang_type, ArrayType):
        length = "dyn" if lang_type.length is None else str(lang_type.length)
        return f"a{length}_{mangle_type(lang_type.element)}"
    if isinstance(lang_type, ListType):
        return f"l_{mangle_type(lang_type.element)}"
    if isinstance(lang_type, MapType):
        return f"m_{mangle_type(lang_type.key)}_{mangle_type(lang_type.value_type)}"
    if isinstance(lang_type, SetType):
        return f"s_{mangle_type(lang_type.element)}"
    if isinstance(lang_type, StackType):
        return f"st_{mangle_type(lang_type.element)}"
    if isinstance(lang_type, QueueType):
        return f"q_{mangle_type(lang_type.element)}"
    if isinstance(lang_type, ObjectType):
        return f"o_{mangle_type(lang_type.value_type)}"
    if isinstance(lang_type, RefType):
        prefix = "rwref" if lang_type.mutable else "ref"
        lifetime = f"_{lang_type.lifetime}" if lang_type.lifetime is not None else ""
        return f"{prefix}{lifetime}_{mangle_type(lang_type.target)}"
    raise ValueError(f"cannot mangle type: {lang_type!r}")


def generic_class_codegen_name(
    module_name: str, name: str, concrete_types: tuple[LangType, ...]
) -> str:
    base = f"{module_name}.{name}" if module_name else name
    suffix = "__".join(mangle_type(lang_type) for lang_type in concrete_types)
    return f"{base}$g${suffix}"


def generic_function_codegen_name(
    module_name: str, name: str, concrete_types: tuple[LangType, ...]
) -> str:
    if module_name:
        base = f"{module_name}.{name}"
    else:
        base = "main" if name == "main" else f"$fn${name}"
    suffix = "__".join(mangle_type(lang_type) for lang_type in concrete_types)
    return f"{base}$g${suffix}"


def wrap_int(value: int, var_type: Type) -> int:
    """Wrap an integer to the signed range of int or int_64 (two's complement)."""
    bits = INT_BITS[var_type]
    modulus = 1 << bits
    value %= modulus
    if value >= 1 << (bits - 1):
        value -= modulus
    return value


def round_float(value: float, var_type: Type) -> float:
    """Round a Python float to the target float type.

    Raises OverflowError if the value is too large for 32-bit ``float``.
    """
    if var_type is Type.FLOAT_64:
        return float(value)
    if var_type is Type.FLOAT:
        return struct.unpack(">f", struct.pack(">f", value))[0]
    raise ValueError(f"not a float type: {var_type}")
