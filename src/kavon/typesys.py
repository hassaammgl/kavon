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

    @property
    def value(self) -> str:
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
