"""Abstract syntax tree nodes for the language."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypeAlias

from .typesys import LangType, Type


def _annotation() -> object:
    return field(default=None, init=False, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class TypeConstraint:
    type_param: str
    capabilities: tuple[str, ...]
    line: int


@dataclass(slots=True)
class IntLiteral:
    value: int
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class FloatLiteral:
    value: float
    text: str
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class BoolLiteral:
    value: bool
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class StringLiteral:
    value: str
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class ArrayLiteral:
    elements: list[Expr]
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class Variable:
    name: str
    line: int
    ty: LangType | None = _annotation()
    const_value: int | float | bool | str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    moved_from: bool = field(default=False, init=False, compare=False, repr=False)


@dataclass(slots=True)
class Borrow:
    operand: Expr
    mutable: bool
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class Unary:
    op: str
    operand: Expr
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class Cast:
    target: Type
    value: Expr
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class Call:
    name: str
    args: list[Expr]
    line: int
    ty: LangType | None = _annotation()
    type_args: list[LangType] = field(default_factory=list, compare=False)
    returned_ref_type: LangType | None = field(
        default=None, init=False, compare=False, repr=False
    )
    returned_ref_param_indices: tuple[int, ...] = field(
        default=(), init=False, compare=False, repr=False
    )
    returned_ref_from_self: bool = field(
        default=False, init=False, compare=False, repr=False
    )
    returned_ref_origins: set[str] = field(
        default_factory=set, init=False, compare=False, repr=False
    )
    self_method: bool = field(default=False, init=False, compare=False, repr=False)
    resolved_function: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    constructor_class: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    collection_type: LangType | None = field(
        default=None, init=False, compare=False, repr=False
    )
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )


@dataclass(slots=True)
class MemberAccess:
    object: str
    member: str
    line: int
    ty: LangType | None = _annotation()
    array_length: int | None = field(default=None, init=False, compare=False, repr=False)
    list_length: bool = field(default=False, init=False, compare=False, repr=False)
    object_property: bool = field(default=False, init=False, compare=False, repr=False)
    class_name: str | None = field(default=None, init=False, compare=False, repr=False)
    field_index: int = field(default=-1, init=False, compare=False, repr=False)
    namespace_constant: bool = field(
        default=False, init=False, compare=False, repr=False
    )
    const_value: int | float | bool | str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )
    moved_from: bool = field(default=False, init=False, compare=False, repr=False)


@dataclass(slots=True)
class MemberCall:
    object: str
    method: str
    args: list[Expr]
    line: int
    ty: LangType | None = _annotation()
    type_args: list[LangType] = field(default_factory=list, compare=False)
    returned_ref_type: LangType | None = field(
        default=None, init=False, compare=False, repr=False
    )
    returned_ref_param_indices: tuple[int, ...] = field(
        default=(), init=False, compare=False, repr=False
    )
    returned_ref_from_self: bool = field(
        default=False, init=False, compare=False, repr=False
    )
    returned_ref_origins: set[str] = field(
        default_factory=set, init=False, compare=False, repr=False
    )
    class_name: str | None = field(default=None, init=False, compare=False, repr=False)
    namespace_module: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    resolved_function: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    builtin_call: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    constructor_class: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    collection_method: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )


@dataclass(slots=True)
class Index:
    array: str
    index: Expr
    line: int
    ty: LangType | None = _annotation()
    array_length: int | None = field(default=None, init=False, compare=False, repr=False)
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )
    moved_from: bool = field(default=False, init=False, compare=False, repr=False)


@dataclass(slots=True)
class Binary:
    op: str
    left: Expr
    right: Expr
    line: int
    ty: LangType | None = _annotation()


Expr: TypeAlias = (
    IntLiteral
    | FloatLiteral
    | BoolLiteral
    | StringLiteral
    | ArrayLiteral
    | Variable
    | Borrow
    | Unary
    | Cast
    | Call
    | MemberAccess
    | MemberCall
    | Index
    | Binary
)


@dataclass(slots=True)
class Return:
    value: Expr | None
    line: int


@dataclass(slots=True)
class Let:
    name: str
    var_type: LangType
    mutable: bool
    value: Expr
    line: int


@dataclass(slots=True)
class ConstDecl:
    name: str
    var_type: LangType
    value: Expr
    line: int


@dataclass(slots=True)
class Assign:
    name: str
    value: Expr
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class CompoundAssign:
    name: str
    op: str
    value: Expr
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class IncDec:
    name: str
    op: str
    line: int
    ty: LangType | None = _annotation()


@dataclass(slots=True)
class FieldAssign:
    object: str
    field_name: str
    value: Expr
    line: int
    ty: LangType | None = _annotation()
    class_name: str | None = field(default=None, init=False, compare=False, repr=False)
    field_index: int = field(default=-1, init=False, compare=False, repr=False)
    object_property: bool = field(default=False, init=False, compare=False, repr=False)
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )


@dataclass(slots=True)
class IndexAssign:
    array: str
    index: Expr
    value: Expr
    line: int
    ty: LangType | None = _annotation()
    array_length: int | None = field(default=None, init=False, compare=False, repr=False)
    receiver: Expr | None = field(
        default=None, init=False, compare=False, repr=False
    )


@dataclass(slots=True)
class ExprStmt:
    expression: Expr
    line: int


@dataclass(slots=True)
class Break:
    line: int


@dataclass(slots=True)
class Continue:
    line: int


@dataclass(slots=True)
class If:
    condition: Expr
    then_body: list[Stmt]
    else_body: list[Stmt]
    line: int


@dataclass(slots=True)
class While:
    condition: Expr
    body: list[Stmt]
    line: int


@dataclass(slots=True)
class For:
    init: Stmt | None
    condition: Expr | None
    step: Stmt | None
    body: list[Stmt]
    line: int


@dataclass(slots=True)
class ForOf:
    name: str
    var_type: LangType | None
    mutable: bool
    iterable: Expr
    body: list[Stmt]
    line: int
    element_type: LangType | None = field(
        default=None, init=False, compare=False, repr=False
    )
    iterable_kind: str | None = field(
        default=None, init=False, compare=False, repr=False
    )
    iterator_type: LangType | None = field(
        default=None, init=False, compare=False, repr=False
    )


Stmt: TypeAlias = (
    Return
    | Let
    | ConstDecl
    | Assign
    | CompoundAssign
    | IncDec
    | FieldAssign
    | IndexAssign
    | ExprStmt
    | Break
    | Continue
    | If
    | While
    | For
    | ForOf
)


@dataclass(slots=True)
class Param:
    name: str
    var_type: LangType


@dataclass(slots=True)
class FieldDecl:
    name: str
    var_type: LangType
    mutable: bool
    line: int


@dataclass(slots=True)
class MethodDecl:
    name: str
    return_type: LangType
    params: list[Param]
    body: list[Stmt]
    is_rw: bool
    line: int
    type_params: tuple[str, ...] = ()
    constraints: tuple[TypeConstraint, ...] = ()


@dataclass(slots=True)
class ClassDecl:
    name: str
    fields: list[FieldDecl]
    methods: list[MethodDecl]
    line: int
    traits: tuple[str, ...] = ()
    type_params: tuple[str, ...] = ()
    constraints: tuple[TypeConstraint, ...] = ()


@dataclass(slots=True)
class Function:
    name: str
    return_type: LangType
    params: list[Param]
    body: list[Stmt]
    line: int
    type_params: tuple[str, ...] = ()
    constraints: tuple[TypeConstraint, ...] = ()


@dataclass(slots=True)
class Import:
    name: str
    line: int


@dataclass(slots=True)
class GenericInstance:
    """A monomorphized generic function produced by the type checker."""

    module_key: str
    source_name: str
    codegen_name: str
    concrete_types: tuple[LangType, ...]
    function: Function
    definition_line: int


@dataclass(slots=True)
class GenericClassInstance:
    """A monomorphized generic class produced by the type checker."""

    module_key: str
    source_name: str
    codegen_name: str
    concrete_types: tuple[LangType, ...]
    declaration: ClassDecl
    definition_line: int


@dataclass(slots=True)
class InterfaceMethodDecl:
    name: str
    return_type: LangType
    params: list[Param]
    is_rw: bool
    line: int


@dataclass(slots=True)
class InterfaceDecl:
    name: str
    methods: list[InterfaceMethodDecl]
    line: int


@dataclass(slots=True)
class GenericMethodInstance:
    module_key: str
    class_name: str
    source_name: str
    codegen_method_name: str
    concrete_types: tuple[LangType, ...]
    method: MethodDecl
    definition_line: int


TopLevel: TypeAlias = Function | ConstDecl | ClassDecl | Import | InterfaceDecl


@dataclass(slots=True)
class Program:
    items: list[TopLevel]

    @property
    def functions(self) -> list[Function]:
        return [item for item in self.items if isinstance(item, Function)]

    @property
    def classes(self) -> list[ClassDecl]:
        return [item for item in self.items if isinstance(item, ClassDecl)]
