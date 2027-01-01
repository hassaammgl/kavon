"""Type checker, semantic analysis, and compile-time constant evaluation."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field, replace
from typing import Sequence

from .ast_nodes import (
    ArrayLiteral,
    Assign,
    Binary,
    BoolLiteral,
    Borrow,
    Break,
    Call,
    Cast,
    ClassDecl,
    CompoundAssign,
    ConstDecl,
    Continue,
    Expr,
    ExprStmt,
    FieldAssign,
    FloatLiteral,
    For,
    ForOf,
    Function,
    GenericClassInstance,
    GenericInstance,
    InterfaceDecl,
    If,
    Import,
    IncDec,
    Index,
    IndexAssign,
    IntLiteral,
    Let,
    MemberAccess,
    MemberCall,
    MethodDecl,
    Program,
    Return,
    Stmt,
    StringLiteral,
    Unary,
    Variable,
    While,
)
from .errors import CompileError
from .loader import Compilation, ModuleUnit, single_module
from .typesys import (
    BUILTIN_MODULES,
    BUILTIN_MODULE_CONSTANTS,
    BUILTIN_MODULE_FUNCTIONS,
    FLOAT_TYPES,
    INT_BOUNDS,
    INTEGER_TYPES,
    NUMERIC_TYPES,
    PRIMITIVE_COPY_TYPES,
    PRINTABLE_TYPES,
    ArrayType,
    ClassType,
    LangType,
    ListType,
    MapType,
    ObjectType,
    QueueType,
    RefType,
    SetType,
    StackType,
    Type,
    generic_class_codegen_name,
    generic_function_codegen_name,
    round_float,
    wrap_int,
)
from .generics import substitute_ast, substitute_type
from .generic_support import (
    GenericMethodInfo,
    GenericSupportMixin,
    InterfaceInfo,
)
from .iteration import IterationTypeCheckMixin

ConstValue = int | float | bool | str
Termination = str | None


@dataclass(slots=True)
class Symbol:
    var_type: LangType
    mutable: bool
    is_const: bool = False
    const_value: ConstValue | None = None
    moved: bool = False
    is_ref: bool = False
    ref_mutable: bool = False
    borrow_id: int | None = None
    extra_borrow_ids: tuple[int, ...] = ()
    ancestor_borrow_ids: tuple[int, ...] = ()
    ref_origins: set[str] = field(default_factory=set)
    ref_place: tuple[str, ...] | None = None
    moved_paths: set[tuple[str, ...]] = field(default_factory=set)


@dataclass(slots=True)
class LoopFrame:
    exit_moved: dict[str, bool] = field(default_factory=dict)
    exit_paths: dict[str, set[tuple[str, ...]]] = field(default_factory=dict)


@dataclass(slots=True)
class BorrowRecord:
    id: int
    place: tuple[str, ...]
    mutable: bool
    owner: str
    line: int


@dataclass(frozen=True, slots=True)
class RefReturnInfo:
    param_indices: tuple[int, ...] = ()
    from_self: bool = False


@dataclass(frozen=True, slots=True)
class FunctionSignature:
    return_type: LangType
    param_types: tuple[LangType, ...]
    ref_return: RefReturnInfo | None = None


@dataclass(slots=True)
class GenericFunctionInfo:
    module_key: str
    name: str
    declaration: Function
    type_params: tuple[str, ...]
    return_type: LangType
    param_types: tuple[LangType, ...]
    line: int
    file: str | None
    kind: str = "function"
    item_index: int = -1
    global_scope: dict[str, Symbol] = field(default_factory=dict)
    constraints: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(slots=True)
class GenericClassInfo:
    module_key: str
    name: str
    canonical_base: str
    declaration: ClassDecl
    type_params: tuple[str, ...]
    line: int
    file: str | None
    kind: str = "class"
    item_index: int = -1
    global_scope: dict[str, Symbol] = field(default_factory=dict)
    constraints: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(slots=True)
class SpecializedClass:
    codegen_name: str
    concrete_types: tuple[LangType, ...]
    class_info: ClassInfo


@dataclass(frozen=True, slots=True)
class SpecializedGeneric:
    codegen_name: str
    concrete_types: tuple[LangType, ...]
    return_type: LangType
    param_types: tuple[LangType, ...]
    ref_return: RefReturnInfo | None


@dataclass(frozen=True, slots=True)
class FieldInfo:
    name: str
    var_type: LangType
    mutable: bool
    line: int


@dataclass(frozen=True, slots=True)
class MethodInfo:
    name: str
    return_type: LangType
    param_types: tuple[LangType, ...]
    is_rw: bool
    line: int
    ref_return: RefReturnInfo | None = None


@dataclass(slots=True)
class ClassInfo:
    name: str  # canonical name (prefixed by module for library classes)
    fields: tuple[FieldInfo, ...]
    field_index: dict[str, int]
    methods: dict[str, MethodInfo]
    traits: frozenset[str] = frozenset()
    has_custom_clone: bool = False
    has_custom_drop: bool = False
    line: int = 0
    type_args: tuple[LangType, ...] = ()
    display_name: str | None = None
    interfaces: frozenset[str] = frozenset()
    generic_methods: dict[str, GenericMethodInfo] = field(default_factory=dict)


INPUT_RETURN_TYPES = {
    "input_int": Type.INT,
    "input_int_64": Type.INT_64,
    "input_float": Type.FLOAT,
    "input_float_64": Type.FLOAT_64,
}

FLOAT_UNARY_BUILTINS = frozenset({"sqrt", "floor", "ceil", "sin", "cos", "tan"})


def function_codegen_name(module_name: str, name: str) -> str:
    if module_name != "":
        return f"{module_name}.{name}"
    # Keep "main" as the entry point. Mangle other root functions so that user
    # functions named like C library symbols (sin, printf, malloc, ...) cannot
    # collide with declarations emitted for the runtime.
    return "main" if name == "main" else f"$fn${name}"


class TypeChecker(GenericSupportMixin, IterationTypeCheckMixin):
    def __init__(self, compilation: Compilation) -> None:
        self.compilation = compilation

        # Interfaces of already-checked modules, keyed by module name ("" is root).
        self._module_functions: dict[str, dict[str, FunctionSignature]] = {}
        self._module_consts: dict[str, dict[str, Symbol]] = {}
        self._all_classes: dict[str, ClassInfo] = {}

        # Per-module state.
        self._module_key = ""
        self._current_file: str | None = None
        self._imported_names: set[str] = set()
        self._functions: dict[str, FunctionSignature] = {}
        self._generics: dict[str, GenericFunctionInfo] = {}
        self._generic_classes: dict[str, GenericClassInfo] = {}
        self._interfaces: dict[str, InterfaceInfo] = {}
        self._module_interfaces: dict[str, dict[str, InterfaceInfo]] = {}
        self._all_interfaces: dict[str, InterfaceInfo] = {}
        self._interface_decls: dict[str, InterfaceDecl] = {}
        self._module_generics: dict[str, dict[str, GenericFunctionInfo]] = {}
        self._module_generic_classes: dict[str, dict[str, GenericClassInfo]] = {}
        self._all_generic_classes: dict[str, GenericClassInfo] = {}
        self._module_classes: dict[str, dict[str, ClassInfo]] = {}
        self._module_imports: dict[str, set[str]] = {}
        self._current_global_scope: dict[str, Symbol] = {}
        self._generic_cache: dict[
            tuple[str, str, tuple[LangType, ...]], SpecializedGeneric
        ] = {}
        self._generic_stack: list[
            tuple[tuple[str, str, tuple[LangType, ...]], str]
        ] = []
        self._generic_class_cache: dict[
            tuple[str, str, tuple[LangType, ...]], SpecializedClass
        ] = {}
        self._generic_class_stack: list[
            tuple[tuple[str, str, tuple[LangType, ...]], str]
        ] = []
        self._generic_method_cache: dict[tuple, object] = {}
        self._generic_method_stack: list[tuple[tuple, str]] = []
        self._allow_expected_inference = True
        self._pending_generic_class_checks: list[
            tuple[GenericClassInfo, SpecializedClass, ClassDecl, int]
        ] = []
        self._defer_generic_class_bodies = False
        self._classes: dict[str, ClassInfo] = {}  # bare name -> canonical info
        self._current_class: ClassInfo | None = None
        self._current_method: MethodInfo | None = None
        self._loop_depth = 0
        self._loop_move_effects: list[set[str]] = []
        self._loop_states: list[LoopFrame] = []
        self._borrow_scopes: list[list[BorrowRecord]] = []
        self._next_borrow_id = 0
        self._return_ref_info: RefReturnInfo | None = None
        self._allowed_return_origins: set[str] = set()

    # ------------------------------------------------------------------
    # Ownership helpers
    # ------------------------------------------------------------------

    def _is_copy_type(self, var_type: LangType) -> bool:
        """Copy types: primitives, plus classes/arrays made only of copies."""
        if isinstance(var_type, Type):
            return var_type in PRIMITIVE_COPY_TYPES
        if isinstance(var_type, RefType):
            return False
        if isinstance(
            var_type,
            (ListType, MapType, SetType, StackType, QueueType, ObjectType),
        ):
            # Collections own a heap buffer and are always move-only, even
            # when their elements are Copy values.
            return False
        if isinstance(var_type, ArrayType):
            return self._is_copy_type(var_type.element)
        if isinstance(var_type, ClassType):
            info = self._all_classes.get(var_type.name)
            if info is None:
                return False
            if (
                info.has_custom_drop
                or info.has_custom_clone
                or "Drop" in info.traits
            ):
                return False
            return all(self._is_copy_type(field.var_type) for field in info.fields)
        return False

    def _is_owning_type(self, var_type: LangType) -> bool:
        return not isinstance(var_type, RefType) and not self._is_copy_type(var_type)

    def _is_hashable_key_type(self, var_type: LangType) -> bool:
        return var_type in (Type.STRING, Type.INT, Type.INT_64, Type.BOOL)

    def _hashable_name(self, kind: str) -> str:
        return f"{kind} element type must be string, int, int_64, or bool"

    @staticmethod
    def _class_label(info: ClassInfo) -> str:
        return info.display_name or info.name

    @staticmethod
    def _class_type(info: ClassInfo) -> ClassType:
        return ClassType(info.name, info.type_args)

    def _find_generic_class_info(
        self, name: str, line: int
    ) -> GenericClassInfo:
        info = self._generic_classes.get(name)
        if info is None:
            info = self._all_generic_classes.get(name)
        if info is not None:
            return info
        if name in self._classes or name in self._all_classes:
            raise CompileError(
                f"class '{name}' is not generic", line=line
            )
        raise CompileError(f"unknown type '{name}'", line=line)

    def _canonicalize_type(self, var_type: LangType, line: int) -> LangType:
        if isinstance(var_type, RefType):
            return RefType(
                self._canonicalize_type(var_type.target, line),
                var_type.mutable,
                var_type.auto,
                var_type.lifetime,
            )
        if isinstance(var_type, ListType):
            return ListType(self._canonicalize_type(var_type.element, line))
        if isinstance(var_type, MapType):
            key = self._canonicalize_type(var_type.key, line)
            if not self._is_hashable_key_type(key):
                raise CompileError(
                    "map key type must be string, int, int_64, or bool, "
                    f"found {key.value}",
                    line=line,
                )
            value = self._canonicalize_type(var_type.value_type, line)
            return MapType(key, value)
        if isinstance(var_type, SetType):
            element = self._canonicalize_type(var_type.element, line)
            if not self._is_hashable_key_type(element):
                raise CompileError(
                    "set element type must be string, int, int_64, or bool, "
                    f"found {element.value}",
                    line=line,
                )
            return SetType(element)
        if isinstance(var_type, StackType):
            return StackType(self._canonicalize_type(var_type.element, line))
        if isinstance(var_type, QueueType):
            return QueueType(self._canonicalize_type(var_type.element, line))
        if isinstance(var_type, ObjectType):
            return ObjectType(
                self._canonicalize_type(var_type.value_type, line)
            )
        if isinstance(var_type, ArrayType):
            return ArrayType(
                self._canonicalize_type(var_type.element, line), var_type.length
            )
        if isinstance(var_type, ClassType):
            if var_type.type_args:
                if (
                    var_type.name in self._all_classes
                    and "$g$" in var_type.name
                ):
                    return var_type
                info_generic = self._find_generic_class_info(
                    var_type.name, line
                )
                args = tuple(
                    self._canonicalize_type(arg, line)
                    for arg in var_type.type_args
                )
                if len(args) != len(info_generic.type_params):
                    raise CompileError(
                        f"generic class '{info_generic.name}' expects "
                        f"{len(info_generic.type_params)} type argument(s), "
                        f"found {len(args)} (defined at line "
                        f"{info_generic.line})",
                        line=line,
                    )
                spec = self._instantiate_generic_class(
                    info_generic, args, line
                )
                return ClassType(spec.codegen_name, spec.concrete_types)
            info = self._classes.get(var_type.name)
            if info is not None:
                return self._class_type(info)
            if var_type.name in self._all_classes:
                info = self._all_classes[var_type.name]
                return self._class_type(info)
            if (
                var_type.name in self._generic_classes
                or var_type.name in self._all_generic_classes
            ):
                info_generic = (
                    self._generic_classes.get(var_type.name)
                    or self._all_generic_classes[var_type.name]
                )
                raise CompileError(
                    f"generic class '{info_generic.name}' requires type "
                    f"arguments (defined at line {info_generic.line})",
                    line=line,
                )
            raise CompileError(f"unknown type '{var_type.name}'", line=line)
        return var_type

    def _canonicalize_param_type(self, var_type: LangType, line: int) -> LangType:
        resolved = self._canonicalize_type(var_type, line)
        if isinstance(resolved, ArrayType) and resolved.length is None:
            raise CompileError(
                "fixed-array parameters must use a reference type such as "
                "ref int[]; fixed-array values are not supported by value",
                line=line,
            )
        return resolved

    @staticmethod
    def _type_contains_param(var_type: LangType, type_params: Sequence[str]) -> bool:
        if isinstance(var_type, ClassType):
            return var_type.name in type_params
        if isinstance(var_type, RefType):
            return TypeChecker._type_contains_param(var_type.target, type_params)
        if isinstance(var_type, ArrayType):
            return TypeChecker._type_contains_param(var_type.element, type_params)
        if isinstance(var_type, (ListType, SetType, StackType, QueueType, ObjectType)):
            return TypeChecker._type_contains_param(var_type.element, type_params)
        if isinstance(var_type, MapType):
            return TypeChecker._type_contains_param(
                var_type.key, type_params
            ) or TypeChecker._type_contains_param(var_type.value_type, type_params)
        return False

    def _canonicalize_generic_type(
        self, var_type: LangType, line: int, type_params: Sequence[str]
    ) -> LangType:
        if isinstance(var_type, ClassType):
            if var_type.name in type_params:
                if var_type.type_args:
                    raise CompileError(
                        f"type parameter '{var_type.name}' cannot take type "
                        "arguments",
                        line=line,
                    )
                return var_type
            if var_type.type_args:
                args = tuple(
                    self._canonicalize_generic_type(arg, line, type_params)
                    for arg in var_type.type_args
                )
                info = self._find_generic_class_info(var_type.name, line)
                if len(args) != len(info.type_params):
                    raise CompileError(
                        f"generic class '{info.name}' expects "
                        f"{len(info.type_params)} type argument(s), found "
                        f"{len(args)} (defined at line {info.line})",
                        line=line,
                    )
                return ClassType(info.canonical_base, args)
            return self._canonicalize_type(var_type, line)
        if isinstance(var_type, RefType):
            return RefType(
                self._canonicalize_generic_type(var_type.target, line, type_params),
                var_type.mutable,
                var_type.auto,
                var_type.lifetime,
            )
        if isinstance(var_type, ArrayType):
            return ArrayType(
                self._canonicalize_generic_type(var_type.element, line, type_params),
                var_type.length,
            )
        if isinstance(var_type, ListType):
            return ListType(
                self._canonicalize_generic_type(var_type.element, line, type_params)
            )
        if isinstance(var_type, MapType):
            key = self._canonicalize_generic_type(var_type.key, line, type_params)
            if (
                not self._type_contains_param(key, type_params)
                and not self._is_hashable_key_type(key)
            ):
                raise CompileError(
                    "map key type must be string, int, int_64, or bool, "
                    f"found {key.value}",
                    line=line,
                )
            value = self._canonicalize_generic_type(
                var_type.value_type, line, type_params
            )
            return MapType(key, value)
        if isinstance(var_type, SetType):
            element = self._canonicalize_generic_type(
                var_type.element, line, type_params
            )
            if (
                not self._type_contains_param(element, type_params)
                and not self._is_hashable_key_type(element)
            ):
                raise CompileError(
                    "set element type must be string, int, int_64, or bool, "
                    f"found {element.value}",
                    line=line,
                )
            return SetType(element)
        if isinstance(var_type, StackType):
            return StackType(
                self._canonicalize_generic_type(var_type.element, line, type_params)
            )
        if isinstance(var_type, QueueType):
            return QueueType(
                self._canonicalize_generic_type(var_type.element, line, type_params)
            )
        if isinstance(var_type, ObjectType):
            return ObjectType(
                self._canonicalize_generic_type(var_type.value_type, line, type_params)
            )
        return var_type

    def _canonicalize_generic_param_type(
        self, var_type: LangType, line: int, type_params: Sequence[str]
    ) -> LangType:
        resolved = self._canonicalize_generic_type(var_type, line, type_params)
        if isinstance(resolved, ArrayType) and resolved.length is None:
            raise CompileError(
                "fixed-array parameters must use a reference type such as "
                "ref int[]; fixed-array values are not supported by value",
                line=line,
            )
        return resolved

    def _place_path_name(
        self, name: str, scope: dict[str, Symbol]
    ) -> tuple[str, ...] | None:
        field = self._get_field(name)
        if field is not None:
            return ("self", name)
        symbol = scope.get(name)
        if symbol is None:
            return None
        if symbol.is_ref and symbol.ref_place is not None:
            return symbol.ref_place
        return (name,)

    @staticmethod
    def _index_place_token(index: Expr) -> str:
        if isinstance(index, IntLiteral):
            return f"[{index.value}]"
        if isinstance(index, StringLiteral):
            return f"[{index.value!r}]"
        return "[]"

    def _place_path(
        self, expression: Expr, scope: dict[str, Symbol]
    ) -> tuple[str, ...] | None:
        if isinstance(expression, Variable):
            return self._place_path_name(expression.name, scope)
        if isinstance(expression, MemberAccess):
            if expression.namespace_constant:
                return None
            if expression.receiver is not None:
                base = self._place_path(expression.receiver, scope)
            else:
                base = self._place_path_name(expression.object, scope)
            if base is None:
                return None
            if expression.object_property:
                return base + (expression.member,)
            if expression.class_name is not None or expression.field_index >= 0:
                return base + (expression.member,)
            return base
        if isinstance(expression, Index):
            if expression.receiver is not None:
                base = self._place_path(expression.receiver, scope)
            else:
                base = self._place_path_name(expression.array, scope)
            if base is None:
                return None
            return base + (self._index_place_token(expression.index),)
        return None

    @staticmethod
    def _places_overlap(
        first: tuple[str, ...], second: tuple[str, ...]
    ) -> bool:
        shorter = min(len(first), len(second))
        return first[:shorter] == second[:shorter]

    @staticmethod
    def _place_display(place: tuple[str, ...]) -> str:
        if place and place[0] == "self":
            return ".".join(place[1:]) or "self"
        return ".".join(place)

    def _active_borrows(self) -> list[BorrowRecord]:
        records: list[BorrowRecord] = []
        for scope in self._borrow_scopes:
            records.extend(scope)
        return records

    def _place_borrow_check(
        self,
        place: tuple[str, ...],
        mode: str,
        line: int,
        *,
        exclude_borrow_id: int | None = None,
        exclude_borrow_ids: set[int] | None = None,
    ) -> None:
        display = self._place_display(place)
        excluded = set(exclude_borrow_ids or ())
        if exclude_borrow_id is not None:
            excluded.add(exclude_borrow_id)
        for record in self._active_borrows():
            if record.id in excluded:
                continue
            if not self._places_overlap(place, record.place):
                continue
            conflict = False
            if mode in ("read", "borrow_ro"):
                conflict = record.mutable
            else:
                conflict = True
            if not conflict:
                continue
            if mode == "read":
                message = f"cannot use '{display}' while it is mutably borrowed"
            elif mode == "move":
                message = f"cannot move '{display}' while it is borrowed"
            elif mode == "write":
                message = f"cannot change '{display}' while it is borrowed"
            elif mode == "borrow_ro":
                message = (
                    f"cannot borrow '{display}' as read-only while it is "
                    "mutably borrowed"
                )
            else:
                message = (
                    f"cannot mutably borrow '{display}' while it is already "
                    "borrowed"
                )
            raise CompileError(message, line=line)

    def _add_borrow(
        self, place: tuple[str, ...], mutable: bool, owner: str, line: int
    ) -> int:
        borrow_id = self._next_borrow_id
        self._next_borrow_id += 1
        record = BorrowRecord(borrow_id, place, mutable, owner, line)
        if not self._borrow_scopes:
            self._borrow_scopes.append([])
        self._borrow_scopes[-1].append(record)
        return borrow_id

    @staticmethod
    def _root_variable_name(expression: Expr) -> str | None:
        if isinstance(expression, Variable):
            return expression.name
        if isinstance(expression, MemberAccess):
            if expression.receiver is not None:
                return TypeChecker._root_variable_name(expression.receiver)
            return expression.object or None
        if isinstance(expression, Index):
            if expression.receiver is not None:
                return TypeChecker._root_variable_name(expression.receiver)
            return expression.array or None
        return None

    def _symbol_borrow_chain_ids(
        self, symbol: Symbol | None
    ) -> set[int]:
        if symbol is None or not symbol.is_ref:
            return set()
        ids: set[int] = set()
        if symbol.borrow_id is not None:
            ids.add(symbol.borrow_id)
        ids.update(symbol.extra_borrow_ids)
        ids.update(symbol.ancestor_borrow_ids)
        return ids

    def _root_ref_borrow_ids(
        self, expression: Expr, scope: dict[str, Symbol]
    ) -> set[int]:
        root_name = self._root_variable_name(expression)
        if root_name is None:
            return set()
        return self._symbol_borrow_chain_ids(scope.get(root_name))

    # ------------------------------------------------------------------
    # Returned references and lifetime origins
    # ------------------------------------------------------------------

    def _resolve_ref_return(
        self,
        return_type: LangType,
        param_types: Sequence[LangType],
        is_method: bool,
        line: int,
        owner: str,
    ) -> RefReturnInfo | None:
        if not isinstance(return_type, RefType):
            return None
        if return_type.lifetime is not None:
            label = return_type.lifetime
            if is_method and label == "self":
                return RefReturnInfo((), True)
            matching = tuple(
                index
                for index, param_type in enumerate(param_types)
                if isinstance(param_type, RefType)
                and param_type.lifetime == label
            )
            if not matching:
                raise CompileError(
                    f"unknown lifetime '{label}' in returned reference of "
                    f"{owner}; annotate a reference parameter with "
                    f"ref<{label}>",
                    line=line,
                )
            return RefReturnInfo(matching, False)
        ref_indices = [
            index
            for index, param_type in enumerate(param_types)
            if isinstance(param_type, RefType)
        ]
        if is_method:
            if not ref_indices:
                return RefReturnInfo((), True)
            if len(ref_indices) == 1:
                return RefReturnInfo((ref_indices[0],), False)
            raise CompileError(
                f"returned reference of {owner} is ambiguous; add a lifetime "
                "annotation (ref<self> for the receiver or a matching "
                "ref<name> lifetime on a reference parameter)",
                line=line,
            )
        if not ref_indices:
            raise CompileError(
                f"returned reference of {owner} needs a reference parameter "
                "to borrow from",
                line=line,
            )
        if len(ref_indices) > 1:
            raise CompileError(
                f"returned reference of {owner} is ambiguous; add a lifetime "
                "annotation such as ref<a> T to the return type and the "
                "matching reference parameter",
                line=line,
            )
        return RefReturnInfo((ref_indices[0],), False)

    def _expression_origin_tokens(
        self, expression: Expr, scope: dict[str, Symbol]
    ) -> set[str]:
        if isinstance(expression, Variable):
            field = self._get_field(expression.name)
            if field is not None:
                return {"self"}
            symbol = scope.get(expression.name)
            if symbol is None or symbol.is_const:
                return {"temporary"}
            if symbol.is_ref:
                return set(symbol.ref_origins) or {
                    f"param:{expression.name}"
                }
            return {f"local:{expression.name}"}
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.array_length is not None
                or expression.list_length
                or expression.object_property
            ):
                return {"temporary"}
            if expression.receiver is not None:
                return self._expression_origin_tokens(
                    expression.receiver, scope
                )
            if self._get_field(expression.object) is not None:
                return {"self"}
            return self._expression_origin_tokens(
                Variable(expression.object, expression.line), scope
            )
        if isinstance(expression, Index):
            if expression.receiver is not None:
                if isinstance(expression.receiver.ty, ObjectType):
                    return {"temporary"}
                return self._expression_origin_tokens(
                    expression.receiver, scope
                )
            symbol = scope.get(expression.array)
            if symbol is not None and isinstance(symbol.var_type, ObjectType):
                return {"temporary"}
            if self._get_field(expression.array) is not None:
                field = self._get_field(expression.array)
                if field is not None and isinstance(field.var_type, ObjectType):
                    return {"temporary"}
                return {"self"}
            return self._expression_origin_tokens(
                Variable(expression.array, expression.line), scope
            )
        if isinstance(expression, (Call, MemberCall)):
            if expression.returned_ref_type is not None:
                return set(expression.returned_ref_origins) or {"temporary"}
            return {"temporary"}
        return {"temporary"}

    def _expression_ref_mutable(
        self, expression: Expr, scope: dict[str, Symbol]
    ) -> bool:
        if isinstance(expression, (Call, MemberCall)):
            return (
                isinstance(expression.returned_ref_type, RefType)
                and expression.returned_ref_type.mutable
            )
        if isinstance(expression, Variable):
            field = self._get_field(expression.name)
            if field is not None:
                return (
                    field.mutable
                    and self._current_method is not None
                    and self._current_method.is_rw
                )
            symbol = scope.get(expression.name)
            if symbol is None or symbol.is_const:
                return False
            if symbol.is_ref:
                return symbol.ref_mutable
            return symbol.mutable
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.array_length is not None
                or expression.list_length
                or expression.object_property
                or expression.class_name is None
                or expression.field_index < 0
            ):
                return False
            class_info = self._all_classes[expression.class_name]
            field = class_info.fields[expression.field_index]
            if not field.mutable:
                return False
            if expression.receiver is not None:
                return self._expression_ref_mutable(
                    expression.receiver, scope
                )
            if self._get_field(expression.object) is not None:
                return (
                    self._get_field(expression.object).mutable  # type: ignore[union-attr]
                    and self._current_method is not None
                    and self._current_method.is_rw
                )
            return self._expression_ref_mutable(
                Variable(expression.object, expression.line), scope
            )
        if isinstance(expression, Index):
            if expression.receiver is not None:
                if isinstance(expression.receiver.ty, ObjectType):
                    return False
                return self._expression_ref_mutable(
                    expression.receiver, scope
                )
            symbol = scope.get(expression.array)
            if symbol is not None:
                if isinstance(symbol.var_type, ObjectType):
                    return False
                if symbol.is_ref:
                    return symbol.ref_mutable
                return symbol.mutable
            field = self._get_field(expression.array)
            if field is not None:
                if isinstance(field.var_type, ObjectType):
                    return False
                return (
                    field.mutable
                    and self._current_method is not None
                    and self._current_method.is_rw
                )
            return False
        return False

    def _instantiate_ref_origins(
        self,
        ref_info: RefReturnInfo | None,
        args: Sequence[Expr],
        receiver: Expr | None,
        scope: dict[str, Symbol],
    ) -> set[str]:
        if ref_info is None:
            return {"temporary"}
        origins: set[str] = set()
        if ref_info.from_self:
            if receiver is not None:
                origins.update(
                    self._expression_origin_tokens(receiver, scope)
                )
            else:
                origins.add("self")
        for index in ref_info.param_indices:
            if index >= len(args):
                continue
            arg = args[index]
            if isinstance(arg, Borrow):
                arg = arg.operand
            origins.update(self._expression_origin_tokens(arg, scope))
        return origins or {"temporary"}

    def _check_place_access(
        self,
        expression: Expr,
        mode: str,
        scope: dict[str, Symbol],
        line: int,
    ) -> None:
        place = self._place_path(expression, scope)
        if place is None:
            return
        exclude = self._root_ref_borrow_ids(expression, scope)
        self._place_borrow_check(
            place, mode, line, exclude_borrow_ids=exclude
        )

    def _check_place_access_extra(
        self,
        expression: Expr,
        extra: tuple[str, ...],
        mode: str,
        scope: dict[str, Symbol],
        line: int,
    ) -> None:
        place = self._place_path(expression, scope)
        if place is None:
            return
        exclude = self._root_ref_borrow_ids(expression, scope)
        self._place_borrow_check(
            place + extra, mode, line, exclude_borrow_ids=exclude
        )

    def _check_named_place(
        self,
        name: str,
        scope: dict[str, Symbol],
        extra: tuple[str, ...],
        mode: str,
        line: int,
    ) -> None:
        place = self._place_path_name(name, scope)
        if place is None:
            return
        symbol = scope.get(name)
        exclude = self._symbol_borrow_chain_ids(symbol)
        self._place_borrow_check(
            place + extra, mode, line, exclude_borrow_ids=exclude
        )

    def _move_path_info(
        self, expression: Expr, scope: dict[str, Symbol]
    ) -> tuple[str, Symbol, tuple[str, ...]] | None:
        if isinstance(expression, Variable):
            if self._get_field(expression.name) is not None:
                return None
            symbol = scope.get(expression.name)
            if symbol is None or symbol.is_const or symbol.is_ref:
                return None
            return expression.name, symbol, ()
        if isinstance(expression, MemberAccess):
            if expression.namespace_constant or expression.object_property:
                return None
            if expression.list_length or expression.array_length is not None:
                if expression.receiver is not None:
                    return self._move_path_info(expression.receiver, scope)
                if self._get_field(expression.object) is not None:
                    return None
                symbol = scope.get(expression.object)
                if symbol is None or symbol.is_const or symbol.is_ref:
                    return None
                return expression.object, symbol, ()
            if expression.class_name is None or expression.field_index < 0:
                return None
            if expression.receiver is not None:
                base = self._move_path_info(expression.receiver, scope)
                if base is None:
                    return None
                root, symbol, path = base
                return root, symbol, path + (expression.member,)
            if self._get_field(expression.object) is not None:
                return None
            symbol = scope.get(expression.object)
            if symbol is None or symbol.is_const or symbol.is_ref:
                return None
            return expression.object, symbol, (expression.member,)
        if isinstance(expression, Index):
            if expression.receiver is not None:
                receiver_type = expression.receiver.ty
                if isinstance(receiver_type, ObjectType):
                    return None
                base = self._move_path_info(expression.receiver, scope)
                if base is None:
                    return None
            else:
                symbol = scope.get(expression.array)
                if (
                    symbol is None
                    or symbol.is_const
                    or symbol.is_ref
                    or not isinstance(symbol.var_type, (ArrayType, ListType))
                ):
                    return None
                base = (expression.array, symbol, ())
            if (
                not isinstance(expression.index, IntLiteral)
                or expression.index.value < 0
            ):
                return None
            root, symbol, path = base
            return root, symbol, path + (f"[{expression.index.value}]",)
        return None

    @staticmethod
    def _moved_token_match(first: str, second: str) -> bool:
        return first == second or first == "[]" or second == "[]"

    def _moved_paths_overlap(
        self, first: tuple[str, ...], second: tuple[str, ...]
    ) -> bool:
        shorter = min(len(first), len(second))
        for index in range(shorter):
            if not self._moved_token_match(first[index], second[index]):
                return False
        return True

    def _check_moved_use(
        self, expression: Expr, scope: dict[str, Symbol], line: int
    ) -> None:
        info = self._move_path_info(expression, scope)
        if info is None:
            return
        root, symbol, path = info
        if symbol.moved:
            raise CompileError(f"use of moved value '{root}'", line=line)
        for moved_path in symbol.moved_paths:
            if self._moved_paths_overlap(path, moved_path):
                if path == ():
                    raise CompileError(
                        f"use of partially moved value '{root}'", line=line
                    )
                display = self._display_expression(expression)
                raise CompileError(
                    f"use of moved value '{display}'", line=line
                )

    def _try_partial_move(
        self, expression: Expr, scope: dict[str, Symbol], line: int
    ) -> bool:
        info = self._move_path_info(expression, scope)
        if info is None:
            return False
        root, symbol, path = info
        if symbol.moved:
            raise CompileError(f"use of moved value '{root}'", line=line)
        for moved_path in symbol.moved_paths:
            if self._moved_paths_overlap(path, moved_path):
                display = self._display_expression(expression)
                raise CompileError(
                    f"use of moved value '{display}'", line=line
                )
        self._check_place_access(expression, "move", scope, line)
        expression.moved_from = True  # type: ignore[attr-defined]
        symbol.moved_paths.add(path)
        return True

    def _assignment_target_info(
        self, statement: Stmt, scope: dict[str, Symbol]
    ) -> tuple[Symbol, tuple[str, ...]] | None:
        if isinstance(statement, FieldAssign):
            if statement.object_property or statement.class_name is None:
                return None
            if statement.receiver is not None:
                base = self._move_path_info(statement.receiver, scope)
                if base is None:
                    return None
                _root, symbol, path = base
                return symbol, path + (statement.field_name,)
            symbol = scope.get(statement.object)
            if symbol is None or symbol.is_const or symbol.is_ref:
                return None
            return symbol, (statement.field_name,)
        if isinstance(statement, IndexAssign):
            if statement.receiver is not None:
                if not isinstance(
                    statement.receiver.ty, (ArrayType, ListType)
                ):
                    return None
                base = self._move_path_info(statement.receiver, scope)
                if base is None:
                    return None
                _root, symbol, path = base
            else:
                symbol = scope.get(statement.array)
                if (
                    symbol is None
                    or symbol.is_const
                    or symbol.is_ref
                    or not isinstance(symbol.var_type, (ArrayType, ListType))
                ):
                    return None
                path = ()
            if (
                not isinstance(statement.index, IntLiteral)
                or statement.index.value < 0
            ):
                return None
            return symbol, path + (f"[{statement.index.value}]",)
        return None

    def _prepare_assignment_target(
        self, statement: Stmt, scope: dict[str, Symbol]
    ) -> tuple[Symbol, tuple[str, ...]] | None:
        info = self._assignment_target_info(statement, scope)
        if info is None:
            return None
        symbol, path = info
        if symbol.moved:
            raise CompileError(
                f"use of moved value '{self._place_display(path)}'",
                line=statement.line,
            )
        for moved_path in symbol.moved_paths:
            if len(moved_path) < len(path) and (
                self._moved_paths_overlap(
                    path[: len(moved_path)], moved_path
                )
            ):
                raise CompileError(
                    f"use of moved value '{self._place_display(moved_path)}'",
                    line=statement.line,
                )
        return info

    def _finish_assignment_reinit(
        self, statement: Stmt, scope: dict[str, Symbol]
    ) -> None:
        info = self._prepare_assignment_target(statement, scope)
        self._apply_assignment_reinit(info)

    def _apply_assignment_reinit(
        self, info: tuple[Symbol, tuple[str, ...]] | None
    ) -> None:
        if info is None:
            return
        symbol, path = info
        symbol.moved_paths = {
            moved_path
            for moved_path in symbol.moved_paths
            if not (
                len(moved_path) >= len(path)
                and moved_path[: len(path)] == path
            )
        }

    def _is_place_expression(self, expression: Expr) -> bool:
        if isinstance(expression, (Call, MemberCall)):
            return isinstance(expression.returned_ref_type, RefType)
        if isinstance(expression, Variable):
            return True
        if isinstance(expression, Index):
            if expression.receiver is None:
                return True
            return self._is_place_expression(expression.receiver)
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.list_length
                or expression.array_length is not None
            ):
                return False
            if expression.receiver is not None:
                return self._is_place_expression(expression.receiver)
            return True
        return False

    def _place_root_names(self, expression: Expr) -> set[str]:
        if isinstance(expression, Variable):
            return {expression.name}
        if isinstance(expression, Index):
            if expression.receiver is not None:
                return self._place_root_names(expression.receiver)
            return {expression.array} if expression.array else set()
        if isinstance(expression, MemberAccess):
            if expression.receiver is not None:
                return self._place_root_names(expression.receiver)
            return {expression.object} if expression.object else set()
        return set()

    def _ensure_mutable_place(
        self, expression: Expr, scope: dict[str, Symbol], line: int
    ) -> None:
        if isinstance(expression, Variable):
            self._lookup_write(expression.name, scope, line)
            return
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.list_length
                or expression.array_length is not None
            ):
                raise CompileError(
                    "cannot change this value; it is read-only", line=line
                )
            if expression.object_property:
                if expression.receiver is not None:
                    self._ensure_mutable_place(expression.receiver, scope, line)
                else:
                    self._lookup_write(expression.object, scope, line)
                return
            if expression.class_name is not None:
                if expression.receiver is not None:
                    self._ensure_mutable_place(expression.receiver, scope, line)
                else:
                    self._lookup_write(expression.object, scope, line)
                class_info = self._all_classes[expression.class_name]
                field = class_info.fields[expression.field_index]
                if not field.mutable:
                    raise CompileError(
                        f"field '{expression.member}' of class "
                        f"'{self._class_label(class_info)}' is read-only; declare it with 'rw'",
                        line=line,
                    )
                return
            raise CompileError("cannot change a temporary value", line=line)
        if isinstance(expression, Index):
            if expression.receiver is not None:
                self._ensure_mutable_place(expression.receiver, scope, line)
            else:
                symbol = scope.get(expression.array)
                if symbol is None:
                    field = self._get_field(expression.array)
                    if field is None:
                        raise CompileError(
                            f"unknown variable '{expression.array}'", line=line
                        )
                    self._lookup_write(expression.array, scope, line)
                else:
                    self._lookup_write(expression.array, scope, line)
            return
        raise CompileError("cannot change a temporary value", line=line)

    def _record_move_effect(self, name: str) -> None:
        if self._loop_move_effects:
            self._loop_move_effects[-1].add(name)

    def _record_loop_exit(self, scope: dict[str, Symbol]) -> None:
        if not self._loop_states:
            return
        frame = self._loop_states[-1]
        for name, symbol in scope.items():
            if symbol.is_const:
                continue
            if symbol.moved:
                frame.exit_moved[name] = True
            frame.exit_paths.setdefault(name, set()).update(
                symbol.moved_paths
            )

    def _merge_loop_result(
        self,
        scope: dict[str, Symbol],
        result_scope: dict[str, Symbol],
        frame: LoopFrame,
    ) -> None:
        for name, symbol in scope.items():
            if symbol.is_const:
                continue
            result_symbol = result_scope.get(name)
            moved = (
                symbol.moved
                or frame.exit_moved.get(name, False)
                or (result_symbol.moved if result_symbol is not None else False)
            )
            paths = set(symbol.moved_paths)
            paths.update(frame.exit_paths.get(name, set()))
            if result_symbol is not None:
                paths.update(result_symbol.moved_paths)
            symbol.moved = moved
            symbol.moved_paths = paths

    def _clone_scope(self, scope: dict[str, Symbol]) -> dict[str, Symbol]:
        return {
            name: replace(symbol, moved_paths=set(symbol.moved_paths))
            for name, symbol in scope.items()
        }

    def _merge_fallthrough_state(
        self,
        base_scope: dict[str, Symbol],
        branches: list[tuple[Termination, dict[str, Symbol]]],
    ) -> None:
        """Merge move states of branches that can fall through into base_scope."""
        falling = [state for termination, state in branches if termination is None]
        if not falling:
            return
        for name, symbol in base_scope.items():
            if symbol.is_const:
                continue
            moved_states = [
                state[name].moved if name in state else symbol.moved
                for state in falling
            ]
            symbol.moved = any(moved_states)
            paths: set[tuple[str, ...]] = set(symbol.moved_paths)
            for state in falling:
                if name in state:
                    paths.update(state[name].moved_paths)
            symbol.moved_paths = paths

    # ------------------------------------------------------------------
    # Module checking
    # ------------------------------------------------------------------

    def check(self) -> Program:
        """Validate all modules and return the root program."""
        for name in self.compilation.order:
            self._check_module(self.compilation.modules[name], is_root=False)
        self._check_module(self.compilation.root, is_root=True)
        return self.compilation.root.program

    def _check_module(self, unit: ModuleUnit, is_root: bool) -> None:
        self._module_key = "" if unit.name is None else unit.name
        self._current_file = unit.file
        try:
            self._check_module_body(unit, is_root)
        except CompileError as error:
            if unit.file is not None and error.file is None:
                raise CompileError(
                    error.message, line=error.line, file=unit.file
                ) from None
            raise

    def _check_not_imported(self, name: str, line: int) -> None:
        if name in self._imported_names:
            raise CompileError(f"'{name}' is an imported library name", line=line)

    def _validate_class_lifecycle(self, info: ClassInfo) -> None:
        label = self._class_label(info)
        class_type = self._class_type(info)
        for method in info.methods.values():
            if method.name == "clone":
                if "Clone" not in info.traits:
                    raise CompileError(
                        f"method 'clone' of class '{label}' requires "
                        f"'class {label} implements Clone'",
                        line=method.line,
                    )
                if method.param_types:
                    raise CompileError(
                        f"clone method of class '{label}' must not take "
                        "parameters",
                        line=method.line,
                    )
                if method.is_rw:
                    raise CompileError(
                        f"clone method of class '{label}' must be read-only",
                        line=method.line,
                    )
                if method.return_type != class_type:
                    raise CompileError(
                        f"clone method of class '{label}' must return "
                        f"{class_type.value}, found {method.return_type.value}",
                        line=method.line,
                    )
            if method.name == "drop":
                if "Drop" not in info.traits:
                    raise CompileError(
                        f"method 'drop' of class '{label}' requires "
                        f"'class {label} implements Drop'",
                        line=method.line,
                    )
                if method.param_types:
                    raise CompileError(
                        f"drop method of class '{label}' must not take "
                        "parameters",
                        line=method.line,
                    )
                if method.return_type is not Type.VOID:
                    raise CompileError(
                        f"drop method of class '{label}' must return void",
                        line=method.line,
                    )
        info.has_custom_clone = "clone" in info.methods
        info.has_custom_drop = "drop" in info.methods
        if "Copy" in info.traits:
            if "Drop" in info.traits or info.has_custom_drop:
                raise CompileError(
                    f"class '{label}' cannot implement both Copy and Drop",
                    line=info.line,
                )
            if info.has_custom_clone:
                raise CompileError(
                    f"class '{label}' implements Copy and cannot define a "
                    "custom clone method",
                    line=info.line,
                )
            for field in info.fields:
                if not self._is_copy_type(field.var_type):
                    raise CompileError(
                        f"class '{label}' cannot implement Copy because "
                        f"field '{field.name}' has owning type "
                        f"{field.var_type.value}",
                        line=info.line,
                    )

    def _check_module_body(self, unit: ModuleUnit, is_root: bool) -> None:
        program = unit.program
        self._current_class = None
        self._current_method = None
        self._generics = {}
        self._generic_classes = {}
        self._collect_interface_declarations(program)
        self._defer_generic_class_bodies = True
        self._pending_generic_class_checks = []
        self._loop_depth = 0

        for imported in unit.imports:
            if (
                imported not in self.compilation.modules
                and imported not in BUILTIN_MODULES
            ):
                line = next(
                    item.line
                    for item in program.items
                    if isinstance(item, Import) and item.name == imported
                )
                raise CompileError(f"cannot find library '{imported}'", line=line)
        self._imported_names = set(unit.imports)

        class_names: set[str] = set()
        function_names: set[str] = set()
        for item in program.items:
            if isinstance(item, ClassDecl):
                if item.name in class_names:
                    raise CompileError(
                        f"class '{item.name}' defined twice", line=item.line
                    )
                if item.name in function_names:
                    raise CompileError(
                        f"'{item.name}' is already used as a function name",
                        line=item.line,
                    )
                self._check_not_imported(item.name, item.line)
                if item.name == "clone":
                    raise CompileError(
                        "'clone' is a reserved builtin name", line=item.line
                    )
                class_names.add(item.name)
            elif isinstance(item, Function):
                if item.name in function_names:
                    raise CompileError(
                        f"function '{item.name}' defined twice", line=item.line
                    )
                if item.name in class_names:
                    raise CompileError(
                        f"'{item.name}' is already used as a class name",
                        line=item.line,
                    )
                self._check_not_imported(item.name, item.line)
                if item.name == "clone":
                    raise CompileError(
                        "'clone' is a reserved builtin name", line=item.line
                    )
                function_names.add(item.name)
            elif isinstance(item, InterfaceDecl):
                if item.name in class_names or item.name in function_names:
                    raise CompileError(
                        f"'{item.name}' is already used as a name",
                        line=item.line,
                    )
                self._check_not_imported(item.name, item.line)

        # Collect raw generic classes first so generic and non-generic
        # signatures can resolve ``Box<int>``-style class types.
        self._classes = {}
        for index, item in enumerate(program.items):
            if isinstance(item, ClassDecl) and item.type_params:
                self._collect_generic_class(item, is_root, index)

        for item in program.items:
            if isinstance(item, ClassDecl) and not item.type_params:
                canonical = (
                    item.name
                    if is_root
                    else f"{self._module_key}.{item.name}"
                )
                info = self._build_class_info(item, canonical)
                self._classes[item.name] = info
                self._all_classes[canonical] = info

        self._finalize_interfaces()

        for item in program.items:
            if not isinstance(item, ClassDecl) or item.type_params:
                continue
            info = self._classes[item.name]
            canonical_fields: list[FieldInfo] = []
            field_index: dict[str, int] = {}
            for field_decl, field_info in zip(item.fields, info.fields):
                field_type = self._canonicalize_type(
                    field_info.var_type, field_info.line
                )
                field_decl.var_type = field_type
                field_index[field_info.name] = len(canonical_fields)
                canonical_fields.append(
                    FieldInfo(
                        field_info.name,
                        field_type,
                        field_info.mutable,
                        field_info.line,
                    )
                )
            info.fields = tuple(canonical_fields)
            info.field_index = field_index
            rebuilt_methods: dict[str, MethodInfo] = {}
            for method_decl in item.methods:
                if method_decl.type_params:
                    continue
                return_type = self._canonicalize_type(
                    method_decl.return_type, method_decl.line
                )
                if isinstance(return_type, ArrayType) and return_type.length is None:
                    raise CompileError(
                        "fixed-array return types must use ref int[]",
                        line=method_decl.line,
                    )
                param_types = tuple(
                    self._canonicalize_param_type(param.var_type, method_decl.line)
                    for param in method_decl.params
                )
                method_decl.return_type = return_type
                for param, param_type in zip(method_decl.params, param_types):
                    param.var_type = param_type
                ref_return = self._resolve_ref_return(
                    return_type,
                    param_types,
                    True,
                    method_decl.line,
                    f"method '{info.name}.{method_decl.name}'",
                )
                rebuilt_methods[method_decl.name] = MethodInfo(
                    method_decl.name,
                    return_type,
                    param_types,
                    method_decl.is_rw,
                    method_decl.line,
                    ref_return,
                )
            info.methods = rebuilt_methods
            self._register_class_generic_methods(
                info,
                item,
                item.type_params,
                self._module_key,
                self._current_file,
                {},
            )

        for item in program.items:
            if isinstance(item, ClassDecl) and not item.type_params:
                info = self._classes[item.name]
                self._validate_class_lifecycle(info)
                self._validate_class_interfaces(info, item)

        self._functions = {}
        for item in program.items:
            if isinstance(item, Function) and not item.type_params:
                return_type = self._canonicalize_type(
                    item.return_type, item.line
                )
                if isinstance(return_type, ArrayType) and return_type.length is None:
                    raise CompileError(
                        "fixed-array return types must use ref int[]",
                        line=item.line,
                    )
                param_types = tuple(
                    self._canonicalize_param_type(param.var_type, item.line)
                    for param in item.params
                )
                item.return_type = return_type
                for param, param_type in zip(item.params, param_types):
                    param.var_type = param_type
                ref_return = self._resolve_ref_return(
                    return_type,
                    param_types,
                    False,
                    item.line,
                    f"function '{item.name}'",
                )
                self._functions[item.name] = FunctionSignature(
                    return_type, param_types, ref_return
                )

        for index, item in enumerate(program.items):
            if isinstance(item, Function) and item.type_params:
                self._collect_generic_function(item, index)

        if is_root:
            main = self._functions.get("main")
            if main is None or main.return_type != Type.INT or main.param_types:
                raise CompileError("need a function 'int main()'")

        const_scope: dict[str, Symbol] = {}
        scope_before_item: dict[int, dict[str, Symbol]] = {}
        for index, item in enumerate(program.items):
            scope_before_item[index] = dict(const_scope)
            if isinstance(item, Function) and item.type_params:
                self._generics[item.name].global_scope = dict(const_scope)
            elif isinstance(item, ClassDecl) and item.type_params:
                self._generic_classes[item.name].global_scope = dict(const_scope)
            elif isinstance(item, ClassDecl) and not item.type_params:
                for generic_method in self._classes[item.name].generic_methods.values():
                    generic_method.global_scope = dict(const_scope)
            if isinstance(item, ConstDecl):
                self._check_not_imported(item.name, item.line)
                self._current_global_scope = const_scope
                self._check_const_decl(item, const_scope)

        for info in self._generics.values():
            info.global_scope = dict(scope_before_item[info.item_index])
        for info in self._generic_classes.values():
            info.global_scope = dict(scope_before_item[info.item_index])

        self._defer_generic_class_bodies = False
        self._current_global_scope = const_scope
        self._flush_pending_generic_class_checks()

        for index, item in enumerate(program.items):
            scope = scope_before_item[index]
            if isinstance(item, ConstDecl):
                continue
            if isinstance(item, Function):
                if item.type_params:
                    continue
                self._current_global_scope = scope
                self._check_function(item, scope)
            elif isinstance(item, ClassDecl):
                if item.type_params:
                    continue
                self._current_global_scope = scope
                self._check_class_methods(item, scope)

        self._module_functions[self._module_key] = dict(self._functions)
        self._module_consts[self._module_key] = dict(const_scope)
        self._module_generics[self._module_key] = dict(self._generics)
        self._module_generic_classes[self._module_key] = dict(
            self._generic_classes
        )
        self._module_interfaces[self._module_key] = dict(self._interfaces)
        self._module_classes[self._module_key] = dict(self._classes)
        self._module_imports[self._module_key] = set(self._imported_names)

    def _collect_generic_class(
        self, declaration: ClassDecl, is_root: bool, item_index: int
    ) -> None:
        if not declaration.fields:
            raise CompileError(
                f"class '{declaration.name}' must declare at least one field",
                line=declaration.line,
            )
        field_names: set[str] = set()
        for field in declaration.fields:
            if field.name in field_names:
                raise CompileError(
                    f"'{field.name}' already declared", line=field.line
                )
            field_names.add(field.name)
            if isinstance(field.var_type, RefType):
                raise CompileError(
                    "reference fields are not supported yet", line=field.line
                )
            if field.var_type is Type.VOID:
                raise CompileError(
                    "a field cannot have type void", line=field.line
                )
            if (
                isinstance(field.var_type, ArrayType)
                and field.var_type.length is None
            ):
                raise CompileError(
                    "fixed-array fields are not supported yet", line=field.line
                )
        self._split_implementations(declaration)
        method_names: set[str] = set()
        for method in declaration.methods:
            if method.name in field_names or method.name in method_names:
                raise CompileError(
                    f"'{method.name}' already declared", line=method.line
                )
            method_names.add(method.name)
        canonical_base = (
            declaration.name
            if is_root
            else f"{self._module_key}.{declaration.name}"
        )
        info = GenericClassInfo(
            self._module_key,
            declaration.name,
            canonical_base,
            declaration,
            declaration.type_params,
            declaration.line,
            self._current_file,
            item_index=item_index,
        )
        self._generic_classes[declaration.name] = info
        self._all_generic_classes[canonical_base] = info
        info.constraints = self._normalize_constraints(
            declaration.constraints,
            info.type_params,
            "class",
            declaration.name,
            declaration.line,
        )
        fields = {field.name: field.var_type for field in declaration.fields}
        for method in declaration.methods:
            if not method.type_params:
                env = dict(fields)
                for param in method.params:
                    env[param.name] = param.var_type
                self._check_generic_body_constraints(
                    method.body,
                    env,
                    set(info.type_params),
                    info.constraints,
                    "class",
                    declaration.name,
                    declaration.line,
                    self._current_file,
                )
        self._validate_generic_method_declarations(
            declaration,
            info.type_params,
            "class",
            declaration.name,
            declaration.line,
            self._current_file,
            info.constraints,
        )

    def _build_class_info(
        self, declaration: ClassDecl, canonical_name: str
    ) -> ClassInfo:
        if not declaration.fields:
            raise CompileError(
                f"class '{declaration.name}' must declare at least one field",
                line=declaration.line,
            )

        fields: list[FieldInfo] = []
        field_index: dict[str, int] = {}
        for field in declaration.fields:
            if field.name in field_index:
                raise CompileError(f"'{field.name}' already declared", line=field.line)
            if isinstance(field.var_type, RefType):
                raise CompileError(
                    "reference fields are not supported yet", line=field.line
                )
            if field.var_type is Type.VOID:
                raise CompileError(
                    "a field cannot have type void", line=field.line
                )
            if (
                isinstance(field.var_type, ArrayType)
                and field.var_type.length is None
            ):
                raise CompileError(
                    "fixed-array fields are not supported yet", line=field.line
                )
            field_index[field.name] = len(fields)
            fields.append(
                FieldInfo(field.name, field.var_type, field.mutable, field.line)
            )

        lifecycle_traits, interface_names = self._split_implementations(declaration)
        methods: dict[str, MethodInfo] = {}
        for method in declaration.methods:
            if method.name in field_index or method.name in methods:
                raise CompileError(f"'{method.name}' already declared", line=method.line)
            if method.type_params:
                continue
            methods[method.name] = MethodInfo(
                method.name,
                method.return_type,
                tuple(param.var_type for param in method.params),
                method.is_rw,
                method.line,
            )

        return ClassInfo(
            canonical_name,
            tuple(fields),
            field_index,
            methods,
            traits=lifecycle_traits,
            line=declaration.line,
            interfaces=interface_names,
        )

    def _collect_generic_function(
        self, function: Function, item_index: int
    ) -> None:
        if function.name == "main":
            raise CompileError(
                "function 'main' cannot be generic", line=function.line
            )
        type_params = function.type_params
        return_type = self._canonicalize_generic_type(
            function.return_type, function.line, type_params
        )
        if isinstance(return_type, ArrayType) and return_type.length is None:
            raise CompileError(
                "fixed-array return types must use ref int[]",
                line=function.line,
            )
        param_types = tuple(
            self._canonicalize_generic_param_type(
                param.var_type, function.line, type_params
            )
            for param in function.params
        )
        function.return_type = return_type
        for param, param_type in zip(function.params, param_types):
            param.var_type = param_type
        constraints = self._normalize_constraints(
            function.constraints,
            type_params,
            "function",
            function.name,
            function.line,
        )
        env = {param.name: param.var_type for param in function.params}
        self._check_generic_body_constraints(
            function.body,
            env,
            set(type_params),
            constraints,
            "function",
            function.name,
            function.line,
            self._current_file,
        )
        self._generics[function.name] = GenericFunctionInfo(
            self._module_key,
            function.name,
            function,
            type_params,
            return_type,
            param_types,
            function.line,
            self._current_file,
            item_index=item_index,
            constraints=constraints,
        )

    def _check_function(
        self,
        function: Function,
        global_scope: dict[str, Symbol],
        signature: FunctionSignature | SpecializedGeneric | None = None,
        display_name: str | None = None,
    ) -> None:
        self._current_class = None
        self._current_method = None
        self._loop_depth = 0
        self._loop_states = []
        self._borrow_scopes = []
        self._next_borrow_id = 0

        self._loop_move_effects = []
        if signature is None:
            signature = self._functions[function.name]
        shown_name = display_name or function.name
        self._return_ref_info = signature.ref_return
        self._allowed_return_origins = set()
        if signature.ref_return is not None:
            for index in signature.ref_return.param_indices:
                self._allowed_return_origins.add(
                    f"param:{function.params[index].name}"
                )
            if signature.ref_return.from_self:
                self._allowed_return_origins.add("self")
        try:
            scope = self._clone_scope(global_scope)
            for param, param_type in zip(function.params, signature.param_types):
                self._check_not_imported(param.name, function.line)
                if param.name in scope:
                    raise CompileError(f"'{param.name}' already declared", line=function.line)
                scope[param.name] = self._param_symbol(
                    param_type, param.name
                )

            termination, _ = self._check_block(
                function.body, scope, signature.return_type
            )
            if not termination and signature.return_type is not Type.VOID:
                raise CompileError(
                    f"'{shown_name}' can end without return", line=function.line
                )
        finally:
            self._return_ref_info = None
            self._allowed_return_origins = set()

    def _check_class_methods(
        self, declaration: ClassDecl, global_scope: dict[str, Symbol]
    ) -> None:
        class_info = self._classes[declaration.name]
        for method in declaration.methods:
            if method.type_params:
                continue
            self._check_method(
                class_info, class_info.methods[method.name], method, global_scope
            )

    def _check_method(
        self,
        class_info: ClassInfo,
        method_info: MethodInfo,
        declaration: MethodDecl,
        global_scope: dict[str, Symbol],
    ) -> None:
        self._current_class = class_info
        self._current_method = method_info
        self._loop_depth = 0
        self._loop_states = []
        self._borrow_scopes = []
        self._next_borrow_id = 0
        self._return_ref_info = method_info.ref_return
        self._allowed_return_origins = set()
        if method_info.ref_return is not None:
            for index in method_info.ref_return.param_indices:
                self._allowed_return_origins.add(
                    f"param:{declaration.params[index].name}"
                )
            if method_info.ref_return.from_self:
                self._allowed_return_origins.add("self")
        try:
            self._loop_move_effects = []
            scope = self._clone_scope(global_scope)
            for param, param_type in zip(declaration.params, method_info.param_types):
                self._check_not_imported(param.name, declaration.line)
                if param.name in scope or param.name in class_info.field_index:
                    raise CompileError(
                        f"'{param.name}' already declared", line=declaration.line
                    )
                scope[param.name] = self._param_symbol(
                    param_type, param.name
                )

            termination, _ = self._check_block(
                declaration.body, scope, method_info.return_type
            )
            if not termination and method_info.return_type is not Type.VOID:
                raise CompileError(
                    f"'{self._class_label(class_info)}.{method_info.name}' can end without return",
                    line=declaration.line,
                )
        finally:
            self._current_class = None
            self._current_method = None
            self._loop_depth = 0
            self._return_ref_info = None
            self._allowed_return_origins = set()

    def _param_symbol(
        self, param_type: LangType, name: str = ""
    ) -> Symbol:
        if isinstance(param_type, RefType):
            return Symbol(
                param_type.target,
                mutable=param_type.mutable,
                is_ref=True,
                ref_mutable=param_type.mutable,
                ref_origins={f"param:{name}"},
            )
        return Symbol(param_type, mutable=False)

    def _get_field(self, name: str) -> FieldInfo | None:
        if self._current_class is None:
            return None
        index = self._current_class.field_index.get(name)
        if index is None:
            return None
        return self._current_class.fields[index]

    def _name_taken(self, name: str, scope: dict[str, Symbol]) -> bool:
        return name in scope or self._get_field(name) is not None

    def _lookup_read(
        self, name: str, scope: dict[str, Symbol], line: int
    ) -> tuple[Symbol, FieldInfo | None]:
        # Inside a method, fields hide globals of the same name. Locals and
        # parameters are not allowed to share a field's name.
        field = self._get_field(name)
        if field is not None:
            return Symbol(field.var_type, mutable=field.mutable), field
        symbol = scope.get(name)
        if symbol is not None:
            return symbol, None
        raise CompileError(f"unknown variable '{name}'", line=line)

    def _lookup_write(
        self, name: str, scope: dict[str, Symbol], line: int
    ) -> tuple[LangType, FieldInfo | None]:
        field = self._get_field(name)
        if field is not None:
            if self._current_method is None or not self._current_method.is_rw:
                method_name = (
                    self._current_method.name if self._current_method else "?"
                )
                raise CompileError(
                    f"cannot change field '{name}' in read-only method "
                    f"'{method_name}'; declare the method with 'rw'",
                    line=line,
                )
            if not field.mutable:
                raise CompileError(
                    f"field '{name}' is read-only; declare it with 'rw'", line=line
                )
            return field.var_type, field

        symbol = scope.get(name)
        if symbol is not None:
            if symbol.is_const:
                raise CompileError(
                    f"cannot change '{name}', it is a compile-time constant",
                    line=line,
                )
            if symbol.is_ref and not symbol.ref_mutable:
                raise CompileError(
                    f"cannot change '{name}', it is a read-only reference",
                    line=line,
                )
            if not symbol.mutable:
                raise CompileError(
                    f"cannot change '{name}', declare it with 'rw'", line=line
                )
            return symbol.var_type, None

        raise CompileError(f"unknown variable '{name}'", line=line)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    @staticmethod
    def _unreachable_message(termination: Termination) -> str:
        return "code after return" if termination == "return" else "unreachable code"

    @staticmethod
    def _combine_termination(first: Termination, second: Termination) -> Termination:
        if first is None or second is None:
            return None
        return first if first == second else "mixed"

    def _check_block(
        self,
        body: Sequence[Stmt],
        outer: dict[str, Symbol],
        return_type: LangType,
    ) -> tuple[Termination, dict[str, Symbol]]:
        """Check a block in a child scope; return how control leaves it and state."""
        scope = self._clone_scope(outer)
        termination: Termination = None
        self._borrow_scopes.append([])
        try:
            for statement in body:
                if termination is not None:
                    raise CompileError(
                        self._unreachable_message(termination), line=statement.line
                    )
                termination = self._check_statement(statement, scope, return_type)
            return termination, scope
        finally:
            self._borrow_scopes.pop()

    def _check_const_decl(self, declaration: ConstDecl, scope: dict[str, Symbol]) -> None:
        # Match the v0.1 diagnostic order: check the initializer before the
        # duplicate-declaration check.
        actual = self._check_expr(declaration.value, scope, expected=declaration.var_type)
        expected = declaration.var_type
        if actual != expected:
            raise CompileError(
                f"cannot initialize const '{declaration.name}' of type "
                f"{expected.value} with value of type {actual.value}",
                line=declaration.line,
            )

        value = self._evaluate_const(declaration.value, scope)
        if self._name_taken(declaration.name, scope):
            raise CompileError(
                f"'{declaration.name}' already declared", line=declaration.line
            )
        scope[declaration.name] = Symbol(
            expected, mutable=False, is_const=True, const_value=value
        )

    @staticmethod
    def _ref_targets_match(actual: LangType, expected: LangType) -> bool:
        if isinstance(actual, ArrayType) and isinstance(expected, ArrayType):
            if actual.element != expected.element:
                return False
            if expected.length is None:
                return True
            return actual.length == expected.length
        return actual == expected

    def _ref_call_source_expressions(
        self, expression: Call | MemberCall, scope: dict[str, Symbol]
    ) -> list[Expr]:
        sources: list[Expr] = []
        if expression.returned_ref_from_self:
            if isinstance(expression, MemberCall):
                if expression.receiver is not None:
                    sources.append(expression.receiver)
                elif expression.object:
                    sources.append(
                        Variable(expression.object, expression.line)
                    )
            else:
                # Self-method call inside a method; receiver is 'self'.
                sources.append(Variable("self", expression.line))
        for index in expression.returned_ref_param_indices:
            if index >= len(expression.args):
                continue
            arg = expression.args[index]
            if isinstance(arg, Borrow):
                arg = arg.operand
            sources.append(arg)
        return sources

    def _collect_returned_ref_sources(
        self,
        expression: Call | MemberCall,
        scope: dict[str, Symbol],
    ) -> list[tuple[Expr, tuple[str, ...], set[int]]]:
        result: list[tuple[Expr, tuple[str, ...], set[int]]] = []
        for source in self._ref_call_source_expressions(expression, scope):
            if isinstance(source, (Call, MemberCall)) and source.returned_ref_type is not None:
                result.extend(
                    self._collect_returned_ref_sources(source, scope)
                )
                continue
            place = self._place_path(source, scope)
            if place is None:
                raise CompileError(
                    "cannot bind a reference returned from a temporary value",
                    line=expression.line,
                )
            exclude_ids = self._root_ref_borrow_ids(source, scope)
            result.append((source, place, exclude_ids))
        return result

    def _check_ref_let(
        self, statement: Let, declared: RefType, scope: dict[str, Symbol]
    ) -> None:
        value = statement.value
        if not isinstance(value, Borrow):
            raise CompileError(
                f"reference '{statement.name}' must be initialized with a "
                "borrow such as 'x'",
                line=statement.line,
            )
        operand = value.operand
        if isinstance(operand, (Call, MemberCall)):
            actual_type = self._check_expr(operand, scope, consume=False)
            ref_type = operand.returned_ref_type
            if not isinstance(ref_type, RefType):
                raise CompileError(
                    f"cannot initialize reference '{statement.name}' of type "
                    f"{declared.value} with value of type {actual_type.value}",
                    line=statement.line,
                )
            if not self._ref_targets_match(ref_type.target, declared.target):
                raise CompileError(
                    f"cannot initialize reference '{statement.name}' of type "
                    f"{declared.value} with {ref_type.value}",
                    line=statement.line,
                )
            if declared.mutable and not ref_type.mutable:
                raise CompileError(
                    f"cannot initialize reference '{statement.name}' of type "
                    f"{declared.value} with {ref_type.value}",
                    line=statement.line,
                )
            if self._name_taken(statement.name, scope):
                raise CompileError(
                    f"'{statement.name}' already declared", line=statement.line
                )
            sources = self._collect_returned_ref_sources(operand, scope)
            if not sources:
                raise CompileError(
                    "cannot bind a reference returned without a borrowable "
                    "source",
                    line=statement.line,
                )
            mode = "borrow_rw" if declared.mutable else "borrow_ro"
            borrow_ids: list[int] = []
            places: list[tuple[str, ...]] = []
            ancestor_ids: set[int] = set()
            for _source, place, exclude_ids in sources:
                self._place_borrow_check(
                    place,
                    mode,
                    statement.line,
                    exclude_borrow_ids=exclude_ids,
                )
                borrow_ids.append(
                    self._add_borrow(
                        place, declared.mutable, statement.name, statement.line
                    )
                )
                places.append(place)
                ancestor_ids.update(exclude_ids)
            primary = borrow_ids[0]
            extra = tuple(borrow_ids[1:])
            scope[statement.name] = Symbol(
                declared.target,
                mutable=declared.mutable,
                is_ref=True,
                ref_mutable=declared.mutable,
                borrow_id=primary,
                extra_borrow_ids=extra,
                ancestor_borrow_ids=tuple(sorted(ancestor_ids)),
                ref_origins=set(operand.returned_ref_origins)
                or {"temporary"},
                ref_place=places[0],
            )
            value.ty = RefType(
                declared.target, declared.mutable, declared.auto
            )
            return

        expected = RefType(declared.target, declared.mutable, declared.auto)
        operand_type, _base_name, place = self._check_borrow_operand(
            value, expected, scope, from_local_ref=True
        )
        actual_ref = RefType(operand_type, value.mutable, declared.auto)
        if not self._ref_types_match(actual_ref, expected):
            raise CompileError(
                f"cannot initialize reference '{statement.name}' of type "
                f"{declared.value} with {actual_ref.value}",
                line=statement.line,
            )
        if self._name_taken(statement.name, scope):
            raise CompileError(
                f"'{statement.name}' already declared", line=statement.line
            )
        ancestor_ids = self._root_ref_borrow_ids(operand, scope)
        borrow_id = self._add_borrow(
            place, declared.mutable, statement.name, statement.line
        )
        scope[statement.name] = Symbol(
            declared.target,
            mutable=declared.mutable,
            is_ref=True,
            ref_mutable=declared.mutable,
            borrow_id=borrow_id,
            ancestor_borrow_ids=tuple(sorted(ancestor_ids)),
            ref_origins=self._expression_origin_tokens(operand, scope),
            ref_place=place,
        )
        value.ty = expected

    def _check_return_reference(
        self,
        statement: Return,
        return_type: RefType,
        scope: dict[str, Symbol],
    ) -> None:
        expression = statement.value
        if expression is None:
            raise CompileError(
                f"return type mismatch: expected {return_type.value}, "
                "found no value",
                line=statement.line,
            )
        actual_type = self._check_expr(expression, scope, consume=False)
        if isinstance(expression, (Call, MemberCall)) and isinstance(
            expression.returned_ref_type, RefType
        ):
            actual_target: LangType = expression.returned_ref_type.target
            source_mutable = expression.returned_ref_type.mutable
            origins = set(expression.returned_ref_origins) or {"temporary"}
        else:
            actual_target = actual_type
            source_mutable = self._expression_ref_mutable(
                expression, scope
            )
            origins = self._expression_origin_tokens(expression, scope)
        if not self._ref_targets_match(actual_target, return_type.target):
            raise CompileError(
                f"return type mismatch: expected {return_type.value}, "
                f"found {actual_target.value}",
                line=statement.line,
            )
        if return_type.mutable and not source_mutable:
            raise CompileError(
                f"cannot return {return_type.value} from a read-only place",
                line=statement.line,
            )
        local_origins = sorted(
            origin for origin in origins if origin.startswith("local:")
        )
        if local_origins:
            local_name = local_origins[0].split(":", 1)[1]
            raise CompileError(
                f"cannot return reference to local variable '{local_name}' or "
                "its fields/elements",
                line=statement.line,
            )
        if "temporary" in origins:
            raise CompileError(
                "cannot return reference to a temporary value",
                line=statement.line,
            )
        if "self" in origins and not (
            self._return_ref_info is not None
            and self._return_ref_info.from_self
        ):
            raise CompileError(
                "cannot return reference to the method receiver; use a "
                "ref<self> return lifetime",
                line=statement.line,
            )
        unmatched = origins - self._allowed_return_origins
        if unmatched:
            raise CompileError(
                "returned reference does not match the declared return "
                "lifetime; tie it to the correct reference parameter or the "
                "receiver with a matching lifetime annotation",
                line=statement.line,
            )
        expression.ty = return_type

    def _check_statement(
        self,
        statement: Stmt,
        scope: dict[str, Symbol],
        return_type: LangType,
    ) -> Termination:
        if isinstance(statement, Return):
            if return_type is Type.VOID:
                if statement.value is not None:
                    raise CompileError(
                        "a void function cannot return a value",
                        line=statement.line,
                    )
                return "return"
            if statement.value is None:
                raise CompileError(
                    f"return type mismatch: expected {return_type.value}, "
                    "found no value",
                    line=statement.line,
                )
            if isinstance(return_type, RefType):
                self._check_return_reference(
                    statement, return_type, scope
                )
                return "return"
            actual = self._check_expr(statement.value, scope, expected=return_type)
            if actual != return_type:
                raise CompileError(
                    f"return type mismatch: expected {return_type.value}, "
                    f"found {actual.value}",
                    line=statement.line,
                )
            return "return"

        if isinstance(statement, Let):
            self._check_not_imported(statement.name, statement.line)
            declared = self._canonicalize_type(statement.var_type, statement.line)
            statement.var_type = declared
            if isinstance(declared, RefType):
                self._check_ref_let(statement, declared, scope)
                return None

            actual = self._check_expr(statement.value, scope, expected=declared)
            bound_type = declared
            if isinstance(declared, ArrayType) and declared.length is None:
                if not isinstance(actual, ArrayType) or actual.element != declared.element:
                    raise CompileError(
                        f"cannot initialize '{statement.name}' of type "
                        f"{declared.value} with value of type {actual.value}",
                        line=statement.line,
                    )
                bound_type = actual
            elif actual != declared:
                raise CompileError(
                    f"cannot initialize '{statement.name}' of type "
                    f"{declared.value} with value of type {actual.value}",
                    line=statement.line,
                )

            if self._name_taken(statement.name, scope):
                raise CompileError(
                    f"'{statement.name}' already declared", line=statement.line
                )
            statement.var_type = bound_type
            scope[statement.name] = Symbol(bound_type, mutable=statement.mutable)
            return None

        if isinstance(statement, ConstDecl):
            self._check_not_imported(statement.name, statement.line)
            self._check_const_decl(statement, scope)
            return None

        if isinstance(statement, Assign):
            target_type, field = self._lookup_write(
                statement.name, scope, statement.line
            )
            self._check_named_place(
                statement.name, scope, (), "write", statement.line
            )
            target_symbol = scope.get(statement.name) if field is None else None
            if (
                target_symbol is not None
                and not target_symbol.is_ref
                and self._is_owning_type(target_type)
                and isinstance(statement.value, Variable)
                and statement.value.name == statement.name
            ):
                raise CompileError(
                    f"cannot move '{statement.name}' into itself; "
                    f"use clone({statement.name})",
                    line=statement.line,
                )
            actual = self._check_expr(statement.value, scope, expected=target_type)
            if actual != target_type:
                raise CompileError(
                    f"cannot assign value of type {actual.value} to "
                    f"'{statement.name}' of type {target_type.value}",
                    line=statement.line,
                )
            if target_symbol is not None and not target_symbol.is_ref:
                target_symbol.moved = False
                target_symbol.moved_paths.clear()
            statement.ty = target_type
            self._finish_assignment_reinit(statement, scope)
            return None

        if isinstance(statement, CompoundAssign):
            target_type, _ = self._lookup_write(statement.name, scope, statement.line)
            self._check_named_place(
                statement.name, scope, (), "write", statement.line
            )
            op = statement.op[0]
            if target_type not in NUMERIC_TYPES or (
                op == "%" and target_type in FLOAT_TYPES
            ):
                raise CompileError(
                    f"operator '{statement.op}' is not defined for type "
                    f"{target_type.value}",
                    line=statement.line,
                )
            actual = self._check_expr(statement.value, scope, expected=target_type)
            if actual != target_type:
                raise CompileError(
                    f"operator '{statement.op}' requires a value of type "
                    f"{target_type.value}, found {actual.value}",
                    line=statement.line,
                )
            statement.ty = target_type
            self._finish_assignment_reinit(statement, scope)
            return None

        if isinstance(statement, IncDec):
            target_type, _ = self._lookup_write(statement.name, scope, statement.line)
            self._check_named_place(
                statement.name, scope, (), "write", statement.line
            )
            if target_type not in NUMERIC_TYPES:
                raise CompileError(
                    f"operator '{statement.op}' is not defined for type "
                    f"{target_type.value}",
                    line=statement.line,
                )
            statement.ty = target_type
            self._finish_assignment_reinit(statement, scope)
            return None

        if isinstance(statement, FieldAssign):
            if statement.receiver is not None:
                obj_type = self._check_expr(
                    statement.receiver,
                    scope,
                    consume=False,
                    navigation=True,
                )
                self._ensure_mutable_place(
                    statement.receiver, scope, statement.line
                )
                self._check_place_access_extra(
                    statement.receiver,
                    (statement.field_name,),
                    "write",
                    scope,
                    statement.line,
                )
                if isinstance(obj_type, ObjectType):
                    if statement.field_name == "length":
                        raise CompileError(
                            "cannot change 'length' of object, it is read-only",
                            line=statement.line,
                        )
                    actual = self._check_expr(
                        statement.value, scope, expected=obj_type.value_type
                    )
                    if actual != obj_type.value_type:
                        raise CompileError(
                            f"cannot assign value of type {actual.value} to "
                            f"object property '{statement.field_name}' of type "
                            f"{obj_type.value_type.value}",
                            line=statement.line,
                        )
                    statement.object_property = True
                    statement.ty = obj_type.value_type
                    self._finish_assignment_reinit(statement, scope)
                    return None
                if isinstance(obj_type, ClassType):
                    class_info = self._all_classes[obj_type.name]
                    if statement.field_name not in class_info.field_index:
                        if statement.field_name in class_info.methods:
                            raise CompileError(
                                f"'{statement.field_name}' is a method of "
                                f"class '{self._class_label(class_info)}', not a field",
                                line=statement.line,
                            )
                        raise CompileError(
                            f"class '{self._class_label(class_info)}' has no field "
                            f"'{statement.field_name}'",
                            line=statement.line,
                        )
                    index = class_info.field_index[statement.field_name]
                    field = class_info.fields[index]
                    if not field.mutable:
                        raise CompileError(
                            f"field '{statement.field_name}' of class "
                            f"'{self._class_label(class_info)}' is read-only; declare it "
                            "with 'rw'",
                            line=statement.line,
                        )
                    actual = self._check_expr(
                        statement.value, scope, expected=field.var_type
                    )
                    if actual != field.var_type:
                        raise CompileError(
                            f"cannot assign value of type {actual.value} to "
                            f"field '{statement.field_name}' of type "
                            f"{field.var_type.value}",
                            line=statement.line,
                        )
                    statement.class_name = class_info.name
                    statement.field_index = index
                    statement.ty = field.var_type
                    self._finish_assignment_reinit(statement, scope)
                    return None
                raise CompileError(
                    f"type {obj_type.value} has no fields",
                    line=statement.line,
                )
            symbol = scope.get(statement.object)
            if symbol is None:
                field_info = self._get_field(statement.object)
                if field_info is None:
                    raise CompileError(
                        f"unknown variable '{statement.object}'",
                        line=statement.line,
                    )
                mutable_allowed = (
                    field_info.mutable
                    and self._current_method is not None
                    and self._current_method.is_rw
                )
                symbol = Symbol(field_info.var_type, mutable=mutable_allowed)
            if symbol.moved:
                raise CompileError(
                    f"use of moved value '{statement.object}'", line=statement.line
                )
            self._check_named_place(
                statement.object,
                scope,
                (statement.field_name,),
                "write",
                statement.line,
            )
            obj_type = symbol.var_type
            if isinstance(
                obj_type,
                (ArrayType, ListType, MapType, SetType, StackType, QueueType, ObjectType),
            ) and statement.field_name == "length":
                raise CompileError(
                    f"cannot change 'length' of '{statement.object}', it is read-only",
                    line=statement.line,
                )
            if isinstance(obj_type, ObjectType):
                if not symbol.mutable:
                    raise CompileError(
                        f"cannot change field '{statement.field_name}' of "
                        f"'{statement.object}', declare it with 'rw'",
                        line=statement.line,
                    )
                actual = self._check_expr(
                    statement.value, scope, expected=obj_type.value_type
                )
                if actual != obj_type.value_type:
                    raise CompileError(
                        f"cannot assign value of type {actual.value} to object "
                        f"property '{statement.field_name}' of type "
                        f"{obj_type.value_type.value}",
                        line=statement.line,
                    )
                statement.object_property = True
                statement.ty = obj_type.value_type
                self._finish_assignment_reinit(statement, scope)
                return None
            if not isinstance(obj_type, ClassType):
                raise CompileError(
                    f"type {obj_type.value} has no fields", line=statement.line
                )
            class_info = self._all_classes[obj_type.name]
            if statement.field_name not in class_info.field_index:
                if statement.field_name in class_info.methods:
                    raise CompileError(
                        f"'{statement.field_name}' is a method of class "
                        f"'{self._class_label(class_info)}', not a field",
                        line=statement.line,
                    )
                raise CompileError(
                    f"class '{self._class_label(class_info)}' has no field "
                    f"'{statement.field_name}'",
                    line=statement.line,
                )
            index = class_info.field_index[statement.field_name]
            field = class_info.fields[index]
            if not symbol.mutable:
                raise CompileError(
                    f"cannot change field '{statement.field_name}' of "
                    f"'{statement.object}', declare it with 'rw'",
                    line=statement.line,
                )
            if not field.mutable:
                raise CompileError(
                    f"field '{statement.field_name}' of class '{self._class_label(class_info)}' "
                    f"is read-only; declare it with 'rw'",
                    line=statement.line,
                )
            actual = self._check_expr(statement.value, scope, expected=field.var_type)
            if actual != field.var_type:
                raise CompileError(
                    f"cannot assign value of type {actual.value} to field "
                    f"'{statement.field_name}' of type {field.var_type.value}",
                    line=statement.line,
                )
            statement.class_name = class_info.name
            statement.field_index = index
            statement.ty = field.var_type
            self._finish_assignment_reinit(statement, scope)
            return None

        if isinstance(statement, IndexAssign):
            if statement.receiver is not None:
                receiver_type = self._check_expr(
                    statement.receiver,
                    scope,
                    consume=False,
                    navigation=True,
                )
                self._ensure_mutable_place(
                    statement.receiver, scope, statement.line
                )
                self._check_place_access_extra(
                    statement.receiver,
                    (self._index_place_token(statement.index),),
                    "write",
                    scope,
                    statement.line,
                )
                if isinstance(receiver_type, ObjectType):
                    key_type = self._check_expr(
                        statement.index,
                        scope,
                        expected=Type.STRING,
                        consume=False,
                    )
                    if key_type != Type.STRING:
                        raise CompileError(
                            "object key must be of type string, found "
                            f"{key_type.value}",
                            line=statement.index.line,
                        )
                    value_type = self._check_expr(
                        statement.value,
                        scope,
                        expected=receiver_type.value_type,
                    )
                    if value_type != receiver_type.value_type:
                        raise CompileError(
                            f"cannot assign value of type {value_type.value} "
                            "to an object property of type "
                            f"{receiver_type.value_type.value}",
                            line=statement.line,
                        )
                    statement.ty = receiver_type.value_type
                    self._finish_assignment_reinit(statement, scope)
                    return None
                is_list = isinstance(receiver_type, ListType)
                if not isinstance(receiver_type, (ArrayType, ListType)):
                    if isinstance(
                        receiver_type,
                        (MapType, SetType, StackType, QueueType),
                    ):
                        raise CompileError(
                            f"type {receiver_type.value} does not support "
                            "indexing; use its methods",
                            line=statement.line,
                        )
                    raise CompileError(
                        f"type {receiver_type.value} does not support indexing",
                        line=statement.line,
                    )
                index_type = self._check_expr(
                    statement.index, scope, expected=Type.INT
                )
                if index_type != Type.INT:
                    kind = "list" if is_list else "array"
                    raise CompileError(
                        f"{kind} index must be of type int, found "
                        f"{index_type.value}",
                        line=statement.index.line,
                    )
                element_type = receiver_type.element
                actual = self._check_expr(
                    statement.value, scope, expected=element_type
                )
                if actual != element_type:
                    article = "a" if is_list else "an"
                    kind = "list" if is_list else "array"
                    raise CompileError(
                        f"cannot assign value of type {actual.value} to "
                        f"{article} {kind} element of type "
                        f"{element_type.value}",
                        line=statement.line,
                    )
                if isinstance(receiver_type, ArrayType):
                    statement.array_length = receiver_type.length
                statement.ty = element_type
                self._finish_assignment_reinit(statement, scope)
                return None
            symbol = scope.get(statement.array)
            if symbol is None:
                field = self._get_field(statement.array)
                if field is None:
                    raise CompileError(
                        f"unknown variable '{statement.array}'",
                        line=statement.line,
                    )
                mutable_allowed = (
                    field.mutable
                    and self._current_method is not None
                    and self._current_method.is_rw
                )
                symbol = Symbol(field.var_type, mutable=mutable_allowed)
            if symbol.moved:
                raise CompileError(
                    f"use of moved value '{statement.array}'", line=statement.line
                )
            if symbol.moved:
                raise CompileError(
                    f"use of moved value '{statement.array}'", line=statement.line
                )
            self._check_named_place(
                statement.array,
                scope,
                (self._index_place_token(statement.index),),
                "write",
                statement.line,
            )
            if isinstance(symbol.var_type, ObjectType):
                if not symbol.mutable:
                    raise CompileError(
                        f"cannot change '{statement.array}', declare it with 'rw'",
                        line=statement.line,
                    )
                key_type = self._check_expr(
                    statement.index,
                    scope,
                    expected=Type.STRING,
                    consume=False,
                )
                if key_type != Type.STRING:
                    raise CompileError(
                        "object key must be of type string, found "
                        f"{key_type.value}",
                        line=statement.index.line,
                    )
                if (
                    isinstance(statement.index, Variable)
                    and isinstance(statement.value, Variable)
                    and statement.index.name == statement.value.name
                    and self._is_owning_type(symbol.var_type.value_type)
                ):
                    raise CompileError(
                        f"cannot move '{statement.value.name}' while it is "
                        "borrowed as an object key",
                        line=statement.line,
                    )
                value_type = self._check_expr(
                    statement.value, scope, expected=symbol.var_type.value_type
                )
                if value_type != symbol.var_type.value_type:
                    raise CompileError(
                        f"cannot assign value of type {value_type.value} to an "
                        f"object property of type {symbol.var_type.value_type.value}",
                        line=statement.line,
                    )
                statement.ty = symbol.var_type.value_type
                self._finish_assignment_reinit(statement, scope)
                return None
            is_list = isinstance(symbol.var_type, ListType)
            if not isinstance(symbol.var_type, (ArrayType, ListType)):
                if isinstance(
                    symbol.var_type, (MapType, SetType, StackType, QueueType)
                ):
                    raise CompileError(
                        f"type {symbol.var_type.value} does not support indexing; "
                        "use its methods",
                        line=statement.line,
                    )
                raise CompileError(
                    f"'{statement.array}' is not an array", line=statement.line
                )
            if not symbol.mutable:
                raise CompileError(
                    f"cannot change '{statement.array}', declare it with 'rw'",
                    line=statement.line,
                )
            index_type = self._check_expr(statement.index, scope, expected=Type.INT)
            if index_type != Type.INT:
                kind = "list" if is_list else "array"
                raise CompileError(
                    f"{kind} index must be of type int, found {index_type.value}",
                    line=statement.index.line,
                )
            element_type = symbol.var_type.element
            actual = self._check_expr(statement.value, scope, expected=element_type)
            if actual != element_type:
                article = "a" if is_list else "an"
                kind = "list" if is_list else "array"
                raise CompileError(
                    f"cannot assign value of type {actual.value} to {article} {kind} "
                    f"element of type {element_type.value}",
                    line=statement.line,
                )
            if isinstance(symbol.var_type, ArrayType):
                statement.array_length = symbol.var_type.length
            statement.ty = element_type
            self._finish_assignment_reinit(statement, scope)
            return None

        if isinstance(statement, ExprStmt):
            self._check_expr(statement.expression, scope)
            return None

        if isinstance(statement, Break):
            if self._loop_depth == 0:
                raise CompileError("'break' outside a loop", line=statement.line)
            self._record_loop_exit(scope)
            return "break"

        if isinstance(statement, Continue):
            if self._loop_depth == 0:
                raise CompileError("'continue' outside a loop", line=statement.line)
            self._record_loop_exit(scope)
            return "continue"

        if isinstance(statement, If):
            self._check_condition(statement.condition, scope, "if", statement.line)
            then_termination, then_scope = self._check_block(
                statement.then_body, scope, return_type
            )
            else_termination, else_scope = self._check_block(
                statement.else_body, scope, return_type
            )
            self._merge_fallthrough_state(
                scope,
                [
                    (then_termination, then_scope),
                    (else_termination, else_scope),
                ],
            )
            return self._combine_termination(then_termination, else_termination)

        if isinstance(statement, While):
            self._check_condition(statement.condition, scope, "while", statement.line)
            frame = LoopFrame()
            self._loop_states.append(frame)
            self._loop_depth += 1
            try:
                _body_termination, body_scope = self._check_block(
                    statement.body, scope, return_type
                )
            finally:
                self._loop_depth -= 1
                self._loop_states.pop()
            self._merge_loop_result(scope, body_scope, frame)
            return None

        if isinstance(statement, ForOf):
            return self._check_for_of_statement(statement, scope, return_type)

        if isinstance(statement, For):
            for_scope = self._clone_scope(scope)
            self._borrow_scopes.append([])
            try:
                if statement.init is not None:
                    self._check_statement(statement.init, for_scope, return_type)
                    for name, symbol in scope.items():
                        if name in for_scope:
                            symbol.moved = for_scope[name].moved
                            symbol.moved_paths = set(
                                for_scope[name].moved_paths
                            )
                frame = LoopFrame()
                self._loop_states.append(frame)
                if statement.condition is not None:
                    self._check_condition(
                        statement.condition, for_scope, "for", statement.line
                    )
                self._loop_depth += 1
                try:
                    _body_termination, body_scope = self._check_block(
                        statement.body, for_scope, return_type
                    )
                    if statement.step is not None:
                        self._check_statement(
                            statement.step, body_scope, return_type
                        )
                finally:
                    self._loop_depth -= 1
                    self._loop_states.pop()
                self._merge_loop_result(scope, body_scope, frame)
                return None
            finally:
                self._borrow_scopes.pop()

        raise AssertionError(f"unknown statement node: {statement!r}")

    def _check_condition(
        self,
        condition: Expr,
        scope: dict[str, Symbol],
        keyword: str,
        line: int,
    ) -> None:
        actual = self._check_expr(condition, scope, expected=Type.BOOL)
        if actual != Type.BOOL:
            raise CompileError(
                f"'{keyword}' condition must be of type bool, found {actual.value}",
                line=line,
            )

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _check_expr(
        self,
        expression: Expr,
        scope: dict[str, Symbol],
        expected: LangType | None = None,
        negated_literal: bool = False,
        consume: bool = True,
        navigation: bool = False,
    ) -> LangType:
        if isinstance(expression, IntLiteral):
            var_type = expected if expected in INTEGER_TYPES else Type.INT
            _, maximum = INT_BOUNDS[var_type]
            limit = maximum + (1 if negated_literal else 0)
            if expression.value > limit:
                raise CompileError(
                    f"integer literal {expression.value} is out of range for "
                    f"{var_type.value}",
                    line=expression.line,
                )
            expression.ty = var_type
            return var_type

        if isinstance(expression, FloatLiteral):
            var_type = expected if expected in FLOAT_TYPES else Type.FLOAT
            try:
                value = round_float(expression.value, var_type)
            except OverflowError:
                value = math.inf
            if not math.isfinite(value):
                raise CompileError(
                    f"float literal {expression.text} is out of range for "
                    f"{var_type.value}",
                    line=expression.line,
                )
            expression.value = value
            expression.ty = var_type
            return var_type

        if isinstance(expression, BoolLiteral):
            expression.ty = Type.BOOL
            return Type.BOOL

        if isinstance(expression, StringLiteral):
            expression.ty = Type.STRING
            return Type.STRING

        if isinstance(expression, ArrayLiteral):
            if isinstance(expected, (ListType, SetType, StackType, QueueType)):
                element_type = expected.element
                kind = {
                    ListType: "list",
                    SetType: "set",
                    StackType: "stack",
                    QueueType: "queue",
                }[type(expected)]
                for index, element in enumerate(expression.elements, start=1):
                    actual = self._check_expr(element, scope, expected=element_type)
                    if actual != element_type:
                        raise CompileError(
                            f"{kind} element {index} must have type "
                            f"{element_type.value}, found {actual.value}",
                            line=element.line,
                        )
                expression.ty = expected
                return expected
            if not isinstance(expected, ArrayType):
                raise CompileError(
                    "array literal is only allowed when initializing an array",
                    line=expression.line,
                )
            if not expression.elements:
                raise CompileError(
                    "array literal must contain at least one element",
                    line=expression.line,
                )
            element_type = expected.element
            for index, element in enumerate(expression.elements, start=1):
                actual = self._check_expr(element, scope, expected=element_type)
                if actual != element_type:
                    raise CompileError(
                        f"array element {index} must have type "
                        f"{element_type.value}, found {actual.value}",
                        line=element.line,
                    )
            length = len(expression.elements)
            if expected.length is not None and length != expected.length:
                raise CompileError(
                    f"array literal has {length} elements, expected {expected.length}",
                    line=expression.line,
                )
            actual_type = ArrayType(element_type, length)
            expression.ty = actual_type
            return actual_type

        if isinstance(expression, Variable):
            symbol, field = self._lookup_read(
                expression.name, scope, expression.line
            )
            expression.ty = symbol.var_type
            if symbol.is_const:
                expression.const_value = symbol.const_value
            var_type = symbol.var_type
            if field is not None:
                if consume and self._is_owning_type(var_type):
                    raise CompileError(
                        f"cannot move out of field '{expression.name}'; "
                        f"use clone({expression.name})",
                        line=expression.line,
                    )
                self._check_place_access(
                    expression, "read", scope, expression.line
                )
                return var_type
            if symbol.is_const:
                return var_type
            if symbol.moved:
                raise CompileError(
                    f"use of moved value '{expression.name}'",
                    line=expression.line,
                )
            self._check_moved_use(expression, scope, expression.line)
            if symbol.is_ref and isinstance(var_type, ArrayType) and consume:
                raise CompileError(
                    f"cannot use array reference '{expression.name}' as a value; "
                    "use indexing or .length",
                    line=expression.line,
                )
            if self._is_owning_type(var_type) and consume:
                if symbol.is_ref:
                    raise CompileError(
                        f"cannot move out of borrowed reference '{expression.name}'; "
                        f"use clone({expression.name})",
                        line=expression.line,
                    )
                self._check_place_access(
                    expression, "move", scope, expression.line
                )
                symbol.moved = True
                expression.moved_from = True
                self._record_move_effect(expression.name)
            else:
                self._check_place_access(
                    expression, "read", scope, expression.line
                )
            return var_type

        if isinstance(expression, Borrow):
            raise CompileError(
                "borrow expressions are only allowed as arguments to reference parameters",
                line=expression.line,
            )

        if isinstance(expression, Call):
            if expression.collection_type is not None:
                return self._check_collection_constructor(expression, scope)
            if expression.name == "clone":
                return self._check_clone_call(expression, scope)
            if self._current_class is not None:
                generic_method = self._current_class.generic_methods.get(
                    expression.name
                )
                if generic_method is not None:
                    return self._check_generic_method_call(
                        expression,
                        self._current_class,
                        generic_method,
                        scope,
                        consume,
                        expected,
                        self_call=True,
                    )
            if (
                self._current_class is not None
                and expression.name in self._current_class.methods
            ):
                return self._check_self_method_call(
                    expression, scope, consume
                )
            if expression.name in self._generic_classes:
                return self._check_generic_constructor_call(
                    expression, scope, expected
                )
            if expression.name in self._classes:
                return self._check_constructor_call(expression, scope)
            if expression.name in self._generics:
                return self._check_generic_call(
                    expression,
                    self._generics[expression.name],
                    scope,
                    consume,
                    expected=expected,
                )
            return self._check_function_call(expression, scope, consume)

        if isinstance(expression, Cast):
            if expression.target is Type.STRING:
                raise CompileError(
                    "cannot cast a value to string", line=expression.line
                )
            previous_inference = self._allow_expected_inference
            self._allow_expected_inference = False
            try:
                operand_type = self._check_expr(
                    expression.value, scope, expected=expression.target
                )
            finally:
                self._allow_expected_inference = previous_inference
            if not isinstance(operand_type, Type) or operand_type is Type.STRING:
                raise CompileError(
                    f"cannot cast value of type {operand_type.value} to "
                    f"{expression.target.value}",
                    line=expression.line,
                )
            expression.ty = expression.target
            return expression.target

        if isinstance(expression, Unary):
            return self._check_unary(expression, scope, expected)

        if isinstance(expression, Binary):
            return self._check_binary(expression, scope, expected)

        if isinstance(expression, MemberAccess):
            return self._check_member_access(
                expression, scope, consume, navigation
            )

        if isinstance(expression, MemberCall):
            return self._check_member_call(
                expression, scope, expected, consume
            )

        if isinstance(expression, Index):
            return self._check_index(expression, scope, consume, navigation)

        raise AssertionError(f"unknown expression node: {expression!r}")

    @staticmethod
    def _ref_types_match(actual: RefType, expected: RefType) -> bool:
        if actual.mutable != expected.mutable:
            return False
        if isinstance(actual.target, ArrayType) and isinstance(
            expected.target, ArrayType
        ):
            if actual.target.element != expected.target.element:
                return False
            if expected.target.length is None:
                return True
            return actual.target.length == expected.target.length
        return actual.target == expected.target

    def _check_clone_call(
        self, expression: Call, scope: dict[str, Symbol]
    ) -> LangType:
        if len(expression.args) != 1:
            raise CompileError("bad call to 'clone'", line=expression.line)
        argument = expression.args[0]
        if isinstance(argument, Borrow):
            raise CompileError(
                "borrow expressions are only allowed as arguments to reference parameters",
                line=argument.line,
            )
        arg_type = self._check_expr(argument, scope, consume=False)
        if isinstance(arg_type, RefType) or arg_type is Type.VOID:
            raise CompileError(
                f"cannot clone value of type {arg_type.value}",
                line=expression.line,
            )
        if isinstance(arg_type, ArrayType) and arg_type.length is None:
            raise CompileError(
                "cannot clone an array reference; pass the original array",
                line=expression.line,
            )
        if isinstance(arg_type, ClassType):
            class_info = self._all_classes.get(arg_type.name)
            if class_info is not None:
                if (
                    "Drop" in class_info.traits
                    and "Clone" not in class_info.traits
                ):
                    raise CompileError(
                        f"class '{self._class_label(class_info)}' implements Drop; implement "
                        "Clone to clone it",
                        line=expression.line,
                    )
        allowed_place = isinstance(argument, (Variable, MemberAccess, Index))
        if isinstance(argument, (Call, MemberCall)) and isinstance(
            argument.returned_ref_type, RefType
        ):
            allowed_place = True
        if (
            self._is_owning_type(arg_type)
            and not isinstance(arg_type, Type)
            and not allowed_place
        ):
            raise CompileError(
                f"clone of type {arg_type.value} requires a variable, field, "
                "or array element",
                line=expression.line,
            )
        expression.ty = arg_type
        return arg_type

    def _check_call_arguments(
        self,
        full_name: str,
        args: list[Expr],
        param_types: Sequence[LangType],
        scope: dict[str, Symbol],
        line: int,
        *,
        initial_ro: set[str] | None = None,
        initial_rw: set[str] | None = None,
    ) -> None:
        borrow_ro: set[str] = set(initial_ro or ())
        borrow_rw: set[str] = set(initial_rw or ())
        moved_in_call: set[str] = set()

        for index, (arg, param_type) in enumerate(zip(args, param_types), start=1):
            if isinstance(param_type, RefType):
                if not isinstance(arg, Borrow):
                    synthetic = Borrow(
                        arg, param_type.mutable, getattr(arg, "line", line)
                    )
                    args[index - 1] = synthetic
                    arg = synthetic
                target_type, base_name, _place = self._check_borrow_operand(
                    arg, param_type, scope
                )
                actual_ref = RefType(
                    target_type, arg.mutable, param_type.auto
                )
                if not self._ref_types_match(actual_ref, param_type):
                    raise CompileError(
                        f"argument {index} of '{full_name}' expects "
                        f"{param_type.value}, found {actual_ref.value}",
                        line=line,
                    )
                arg.ty = param_type
                if arg.mutable:
                    if (
                        base_name in borrow_ro
                        or base_name in borrow_rw
                        or base_name in moved_in_call
                    ):
                        raise CompileError(
                            f"cannot mutably borrow '{base_name}' because it is "
                            "already borrowed or moved in this call",
                            line=line,
                        )
                    borrow_rw.add(base_name)
                else:
                    if base_name in borrow_rw:
                        raise CompileError(
                            f"cannot borrow '{base_name}' as read-only while it "
                            "is mutably borrowed in this call",
                            line=line,
                        )
                    borrow_ro.add(base_name)
                continue

            if isinstance(arg, Borrow):
                raise CompileError(
                    "borrow expressions are only allowed as arguments to "
                    "reference parameters",
                    line=arg.line,
                )
            if isinstance(arg, Variable):
                symbol, field = self._lookup_read(arg.name, scope, arg.line)
                owns = field is None and not symbol.is_const and not symbol.is_ref
                if (
                    owns
                    and not symbol.moved
                    and self._is_owning_type(symbol.var_type)
                ):
                    if arg.name in borrow_ro or arg.name in borrow_rw:
                        raise CompileError(
                            f"cannot move '{arg.name}' while it is borrowed in "
                            "this call",
                            line=line,
                        )
                    moved_in_call.add(arg.name)
            actual = self._check_expr(arg, scope, expected=param_type)
            if actual != param_type:
                raise CompileError(
                    f"argument {index} of '{full_name}' expects "
                    f"{param_type.value}, found {actual.value}",
                    line=line,
                )
            root_name = self._root_variable_name(arg)
            if (
                root_name is not None
                and (root_name in borrow_ro or root_name in borrow_rw)
                and self._is_owning_type(actual)
            ):
                raise CompileError(
                    f"cannot move '{root_name}' while it is borrowed in this call",
                    line=line,
                )

    def _check_borrow_operand(
        self,
        borrow: Borrow,
        expected: RefType,
        scope: dict[str, Symbol],
        *,
        from_local_ref: bool = False,
    ) -> tuple[LangType, str, tuple[str, ...]]:
        operand = borrow.operand
        if isinstance(operand, (Call, MemberCall)):
            self._check_expr(operand, scope, consume=False)
            ref_type = operand.returned_ref_type
            if not isinstance(ref_type, RefType):
                raise CompileError(
                    "cannot borrow this value; borrow a variable, field, or array element",
                    line=borrow.line,
                )
            if borrow.mutable and not ref_type.mutable:
                raise CompileError(
                    "cannot mutably borrow a read-only returned reference",
                    line=borrow.line,
                )
            sources = self._collect_returned_ref_sources(operand, scope)
            if not sources:
                raise CompileError(
                    "cannot borrow a reference returned without a borrowable source",
                    line=borrow.line,
                )
            mode = "borrow_rw" if borrow.mutable else "borrow_ro"
            base_name = "returned reference"
            place = sources[0][1]
            for source, source_place, exclude_ids in sources:
                self._place_borrow_check(
                    source_place,
                    mode,
                    borrow.line,
                    exclude_borrow_ids=exclude_ids,
                )
                root = self._root_variable_name(source)
                if root is not None:
                    base_name = root
                    place = source_place
            borrow.ty = RefType(
                ref_type.target, borrow.mutable, expected.auto, expected.lifetime
            )
            return ref_type.target, base_name, place
        if not isinstance(operand, (Variable, MemberAccess, Index)):
            raise CompileError(
                "cannot borrow this value; borrow a variable, field, or array element",
                line=borrow.line,
            )
        operand_type = self._check_expr(operand, scope, consume=False)
        reborrow_array_ref = False
        if isinstance(operand, Variable):
            operand_symbol = scope.get(operand.name)
            reborrow_array_ref = (
                operand_symbol is not None
                and operand_symbol.is_ref
                and isinstance(operand_symbol.var_type, ArrayType)
                and operand_symbol.var_type.length is None
            )
        if (
            isinstance(operand_type, ArrayType)
            and operand_type.length is None
            and not reborrow_array_ref
        ):
            raise CompileError(
                "cannot borrow an array reference; pass the original array",
                line=borrow.line,
            )

        if isinstance(operand, Variable):
            symbol, field = self._lookup_read(operand.name, scope, operand.line)
            if field is not None:
                if borrow.mutable:
                    if self._current_method is None or not self._current_method.is_rw:
                        raise CompileError(
                            f"cannot mutably borrow field '{operand.name}' in a "
                            "read-only method",
                            line=borrow.line,
                        )
                    if not field.mutable:
                        raise CompileError(
                            f"field '{operand.name}' is read-only; declare it with 'rw'",
                            line=borrow.line,
                        )
                base_name = f"field:{operand.name}"
            else:
                if symbol.is_const:
                    raise CompileError(
                        f"cannot borrow compile-time constant '{operand.name}'",
                        line=borrow.line,
                    )
                if symbol.moved:
                    raise CompileError(
                        f"use of moved value '{operand.name}'", line=borrow.line
                    )
                if borrow.mutable:
                    if symbol.is_ref and not symbol.ref_mutable:
                        raise CompileError(
                            f"cannot mutably borrow read-only reference "
                            f"'{operand.name}'",
                            line=borrow.line,
                        )
                    if not symbol.mutable:
                        raise CompileError(
                            f"cannot mutably borrow '{operand.name}', declare it "
                            "with 'rw'",
                            line=borrow.line,
                        )
                base_name = operand.name
        elif isinstance(operand, MemberAccess):
            if (
                operand.namespace_constant
                or operand.array_length is not None
                or operand.list_length
                or operand.object_property
            ):
                raise CompileError(
                    "cannot borrow this value; borrow a variable, field, or "
                    "array element",
                    line=borrow.line,
                )
            symbol = scope.get(operand.object)
            if symbol is None:
                raise CompileError(
                    f"unknown variable '{operand.object}'", line=operand.line
                )
            class_info = self._all_classes[symbol.var_type.name]  # type: ignore[union-attr]
            field = class_info.fields[operand.field_index]
            if borrow.mutable:
                if not symbol.mutable:
                    raise CompileError(
                        f"cannot mutably borrow field '{operand.member}' of "
                        f"'{operand.object}', declare it with 'rw'",
                        line=borrow.line,
                    )
                if not field.mutable:
                    raise CompileError(
                        f"field '{operand.member}' of class '{self._class_label(class_info)}' "
                        "is read-only; declare it with 'rw'",
                        line=borrow.line,
                    )
            base_name = operand.object
        else:  # Index
            assert isinstance(operand, Index)
            symbol = scope.get(operand.array)
            if symbol is None:
                raise CompileError(
                    f"unknown variable '{operand.array}'", line=operand.line
                )
            if isinstance(symbol.var_type, ObjectType):
                raise CompileError(
                    "cannot borrow an object property; object properties are "
                    "looked up dynamically",
                    line=borrow.line,
                )
            if borrow.mutable and not symbol.mutable:
                raise CompileError(
                    f"cannot mutably borrow '{operand.array}', declare it with 'rw'",
                    line=borrow.line,
                )
            base_name = operand.array

        place = self._place_path(operand, scope)
        if place is None:
            place = ("field:" + base_name,)
        exclude_ids = self._root_ref_borrow_ids(operand, scope)
        self._place_borrow_check(
            place,
            "borrow_rw" if borrow.mutable else "borrow_ro",
            borrow.line,
            exclude_borrow_ids=exclude_ids,
        )
        borrow.ty = RefType(
            operand_type, borrow.mutable, expected.auto, expected.lifetime
        )
        return operand_type, base_name, place

    def _finish_reference_call(
        self,
        expression: Call | MemberCall,
        result_type: LangType,
        ref_info: RefReturnInfo | None,
        receiver: Expr | None,
        scope: dict[str, Symbol],
        consume: bool,
    ) -> LangType:
        if not isinstance(result_type, RefType):
            return result_type
        if (
            ref_info is not None
            and ref_info.from_self
            and receiver is not None
            and not self._is_place_expression(receiver)
        ):
            raise CompileError(
                "cannot return a reference to a temporary method receiver",
                line=expression.line,
            )
        origins = self._instantiate_ref_origins(
            ref_info, expression.args, receiver, scope
        )
        expression.returned_ref_type = result_type
        expression.returned_ref_param_indices = (
            ref_info.param_indices if ref_info is not None else ()
        )
        expression.returned_ref_from_self = bool(
            ref_info is not None and ref_info.from_self
        )
        expression.returned_ref_origins = origins
        if consume and self._is_owning_type(result_type.target):
            raise CompileError(
                "cannot move out of a returned reference; use clone(...)",
                line=expression.line,
            )
        expression.ty = result_type.target
        return result_type.target

    def _check_self_method_call(
        self, expression: Call, scope: dict[str, Symbol], consume: bool = True
    ) -> LangType:
        assert self._current_class is not None
        if expression.type_args:
            raise CompileError(
                f"method '{expression.name}' is not generic",
                line=expression.line,
            )
        method = self._current_class.methods[expression.name]
        if expression.name == "drop" and "Drop" in self._current_class.traits:
            raise CompileError(
                "'drop' is a lifecycle hook called automatically; it cannot "
                "be called directly",
                line=expression.line,
            )
        if len(expression.args) != len(method.param_types):
            raise CompileError(f"bad call to '{expression.name}'", line=expression.line)
        if method.is_rw:
            if self._current_method is None or not self._current_method.is_rw:
                method_name = (
                    self._current_method.name if self._current_method else "?"
                )
                raise CompileError(
                    f"cannot call mutating method '{expression.name}' inside "
                    f"read-only method '{method_name}'; declare the method with 'rw'",
                    line=expression.line,
                )
        self._place_borrow_check(
            ("self",),
            "write" if method.is_rw else "read",
            expression.line,
        )
        self._check_call_arguments(
            expression.name,
            expression.args,
            method.param_types,
            scope,
            expression.line,
        )
        expression.self_method = True
        expression.ty = method.return_type
        return self._finish_reference_call(
            expression,
            method.return_type,
            method.ref_return,
            None,
            scope,
            consume,
        )

    def _check_collection_constructor(
        self, expression: Call, scope: dict[str, Symbol]
    ) -> LangType:
        collection_type = self._canonicalize_type(
            expression.collection_type, expression.line  # type: ignore[arg-type]
        )
        expression.collection_type = collection_type
        if isinstance(collection_type, (MapType, ObjectType)):
            if expression.args:
                raise CompileError(
                    f"bad call to '{collection_type.value}'",
                    line=expression.line,
                )
        elif isinstance(
            collection_type, (ListType, SetType, StackType, QueueType)
        ):
            if len(expression.args) > 1:
                raise CompileError(
                    f"bad call to '{collection_type.value}'",
                    line=expression.line,
                )
            if expression.args:
                argument = expression.args[0]
                if not isinstance(argument, ArrayLiteral):
                    raise CompileError(
                        f"bad call to '{collection_type.value}'",
                        line=expression.line,
                    )
                actual = self._check_expr(
                    argument, scope, expected=collection_type
                )
                if actual != collection_type:
                    raise CompileError(
                        f"bad call to '{collection_type.value}'",
                        line=expression.line,
                    )
        else:
            raise CompileError(
                f"bad call to '{collection_type.value}'",
                line=expression.line,
            )
        expression.ty = collection_type
        return collection_type

    def _check_borrowed_argument(
        self,
        full_name: str,
        arg_index: int,
        arg: Expr,
        expected_type: LangType,
        scope: dict[str, Symbol],
        line: int,
    ) -> None:
        if isinstance(arg, Borrow):
            raise CompileError(
                "borrow expressions are only allowed as arguments to "
                "reference parameters",
                line=arg.line,
            )
        actual = self._check_expr(
            arg, scope, expected=expected_type, consume=False
        )
        if actual != expected_type:
            raise CompileError(
                f"argument {arg_index} of '{full_name}' expects "
                f"{expected_type.value}, found {actual.value}",
                line=line,
            )

    def _check_owned_argument(
        self,
        full_name: str,
        arg_index: int,
        arg: Expr,
        expected_type: LangType,
        scope: dict[str, Symbol],
        line: int,
        *,
        initial_ro: set[str] | None = None,
        initial_rw: set[str] | None = None,
    ) -> None:
        if isinstance(arg, Borrow):
            raise CompileError(
                "borrow expressions are only allowed as arguments to "
                "reference parameters",
                line=arg.line,
            )
        borrow_ro = set(initial_ro or ())
        borrow_rw = set(initial_rw or ())
        if isinstance(arg, Variable):
            symbol, field = self._lookup_read(arg.name, scope, arg.line)
            owns = field is None and not symbol.is_const and not symbol.is_ref
            if (
                owns
                and not symbol.moved
                and self._is_owning_type(symbol.var_type)
                and (arg.name in borrow_ro or arg.name in borrow_rw)
            ):
                raise CompileError(
                    f"cannot move '{arg.name}' while it is borrowed in this call",
                    line=line,
                )
        actual = self._check_expr(arg, scope, expected=expected_type)
        if actual != expected_type:
            raise CompileError(
                f"argument {arg_index} of '{full_name}' expects "
                f"{expected_type.value}, found {actual.value}",
                line=line,
            )
        root_name = self._root_variable_name(arg)
        if (
            root_name is not None
            and (root_name in borrow_ro or root_name in borrow_rw)
            and self._is_owning_type(actual)
        ):
            raise CompileError(
                f"cannot move '{root_name}' while it is borrowed in this call",
                line=line,
            )

    def _check_receiver_access(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        receiver_expression: Expr | None,
        mode: str,
        scope: dict[str, Symbol],
    ) -> None:
        if receiver_expression is not None:
            self._check_moved_use(
                receiver_expression, scope, expression.line
            )
            self._check_place_access(
                receiver_expression, mode, scope, expression.line
            )
            return
        if receiver is not None:
            root_name = expression.object
            if receiver.moved:
                raise CompileError(
                    f"use of moved value '{root_name}'",
                    line=expression.line,
                )
            if receiver.moved_paths:
                raise CompileError(
                    f"use of partially moved value '{root_name}'",
                    line=expression.line,
                )
        place = self._place_path_name(expression.object, scope)
        if place is None:
            return
        exclude = self._symbol_borrow_chain_ids(receiver)
        self._place_borrow_check(
            place, mode, expression.line, exclude_borrow_ids=exclude
        )

    def _require_mutable_receiver(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        method: str,
        scope: dict[str, Symbol],
        receiver_expression: Expr | None,
    ) -> None:
        if receiver_expression is not None:
            self._ensure_mutable_place(
                receiver_expression, scope, expression.line
            )
            self._check_receiver_access(
                expression,
                receiver,
                receiver_expression,
                "write",
                scope,
            )
            return
        assert receiver is not None
        if not receiver.mutable:
            raise CompileError(
                f"cannot call mutating method '{method}' on read-only "
                f"'{expression.object}', declare it with 'rw'",
                line=expression.line,
            )
        self._check_receiver_access(
            expression, receiver, receiver_expression, "write", scope
        )

    def _receiver_borrow_names(
        self, expression: MemberCall, receiver_expression: Expr | None
    ) -> set[str]:
        if receiver_expression is not None:
            return self._place_root_names(receiver_expression)
        return {expression.object}

    def _check_collection_method_call(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        collection_type: LangType,
        scope: dict[str, Symbol],
        *,
        receiver_expression: Expr | None = None,
    ) -> LangType:
        if isinstance(collection_type, ListType):
            return self._check_list_method_call(
                expression,
                receiver,
                collection_type,
                scope,
                receiver_expression=receiver_expression,
            )
        if isinstance(collection_type, (StackType, QueueType)):
            return self._check_stack_queue_method_call(
                expression,
                receiver,
                collection_type,
                scope,
                receiver_expression=receiver_expression,
            )
        if isinstance(collection_type, SetType):
            return self._check_set_method_call(
                expression,
                receiver,
                collection_type,
                scope,
                receiver_expression=receiver_expression,
            )
        if isinstance(collection_type, (MapType, ObjectType)):
            return self._check_map_method_call(
                expression,
                receiver,
                collection_type,
                scope,
                receiver_expression=receiver_expression,
            )
        raise AssertionError(f"unknown collection type {collection_type!r}")

    def _check_list_method_call(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        list_type: ListType,
        scope: dict[str, Symbol],
        *,
        receiver_expression: Expr | None = None,
    ) -> LangType:
        method = expression.method
        line = expression.line
        full_name = f"list.{method}"
        known = {
            "push",
            "pop",
            "clear",
            "get",
            "set",
            "isEmpty",
            "size",
        }
        if method not in known:
            raise CompileError(
                f"list<{list_type.element.value}> has no method '{method}'",
                line=line,
            )
        arity = {"push": 1, "pop": 0, "clear": 0, "get": 1, "set": 2,
                 "isEmpty": 0, "size": 0}[method]
        if len(expression.args) != arity:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        mutating = method in ("push", "pop", "clear", "set")
        if mutating:
            self._require_mutable_receiver(
                expression, receiver, method, scope, receiver_expression
            )
        else:
            self._check_receiver_access(
                expression, receiver, receiver_expression, "read", scope
            )
        element_type = list_type.element
        names = self._receiver_borrow_names(expression, receiver_expression)
        receiver_rw = names if mutating else None
        receiver_ro = None if mutating else names
        if method == "push":
            self._check_owned_argument(
                full_name, 1, expression.args[0], element_type, scope, line,
                initial_rw=receiver_rw,
            )
            result_type: LangType = Type.VOID
        elif method == "pop":
            result_type = element_type
        elif method == "clear":
            result_type = Type.VOID
        elif method == "get":
            self._check_owned_argument(
                full_name, 1, expression.args[0], Type.INT, scope, line,
                initial_ro=receiver_ro,
            )
            result_type = element_type
        elif method == "set":
            self._check_owned_argument(
                full_name, 1, expression.args[0], Type.INT, scope, line,
                initial_rw=receiver_rw,
            )
            self._check_owned_argument(
                full_name, 2, expression.args[1], element_type, scope, line,
                initial_rw=receiver_rw,
            )
            result_type = Type.VOID
        elif method == "isEmpty":
            result_type = Type.BOOL
        else:  # size
            result_type = Type.INT
        expression.collection_method = method
        expression.ty = result_type
        return result_type

    def _check_stack_queue_method_call(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        collection_type: StackType | QueueType,
        scope: dict[str, Symbol],
        *,
        receiver_expression: Expr | None = None,
    ) -> LangType:
        kind = "stack" if isinstance(collection_type, StackType) else "queue"
        method = expression.method
        line = expression.line
        if kind == "stack":
            aliases = {
                "push": "push",
                "pop": "pop",
                "peek": "peek",
                "top": "peek",
                "clear": "clear",
                "isEmpty": "isEmpty",
                "size": "size",
            }
        else:
            aliases = {
                "enqueue": "enqueue",
                "push": "enqueue",
                "dequeue": "dequeue",
                "pop": "dequeue",
                "peek": "peek",
                "front": "peek",
                "clear": "clear",
                "isEmpty": "isEmpty",
                "size": "size",
            }
        if method not in aliases:
            raise CompileError(
                f"{collection_type.value} has no method '{method}'",
                line=line,
            )
        normalized = aliases[method]
        full_name = f"{kind}.{method}"
        arity = {
            "push": 1,
            "enqueue": 1,
            "pop": 0,
            "dequeue": 0,
            "peek": 0,
            "clear": 0,
            "isEmpty": 0,
            "size": 0,
        }[normalized]
        if len(expression.args) != arity:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        mutating = normalized in ("push", "enqueue", "pop", "dequeue", "clear")
        if mutating:
            self._require_mutable_receiver(
                expression, receiver, method, scope, receiver_expression
            )
        else:
            self._check_receiver_access(
                expression, receiver, receiver_expression, "read", scope
            )
        element_type = collection_type.element
        names = self._receiver_borrow_names(expression, receiver_expression)
        if normalized in ("push", "enqueue"):
            self._check_owned_argument(
                full_name, 1, expression.args[0], element_type, scope, line,
                initial_rw=names,
            )
            result_type: LangType = Type.VOID
        elif normalized in ("pop", "dequeue", "peek"):
            result_type = element_type
        elif normalized == "clear":
            result_type = Type.VOID
        elif normalized == "isEmpty":
            result_type = Type.BOOL
        else:
            result_type = Type.INT
        expression.collection_method = normalized
        expression.ty = result_type
        return result_type

    def _check_set_method_call(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        set_type: SetType,
        scope: dict[str, Symbol],
        *,
        receiver_expression: Expr | None = None,
    ) -> LangType:
        method = expression.method
        line = expression.line
        aliases = {
            "add": "add",
            "insert": "add",
            "contains": "contains",
            "has": "contains",
            "remove": "remove",
            "delete": "remove",
            "clear": "clear",
            "toList": "toList",
            "values": "toList",
            "isEmpty": "isEmpty",
            "size": "size",
        }
        if method not in aliases:
            raise CompileError(
                f"{set_type.value} has no method '{method}'", line=line
            )
        normalized = aliases[method]
        full_name = f"set.{method}"
        arity = {
            "add": 1,
            "contains": 1,
            "remove": 1,
            "clear": 0,
            "toList": 0,
            "isEmpty": 0,
            "size": 0,
        }[normalized]
        if len(expression.args) != arity:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        mutating = normalized in ("add", "remove", "clear")
        if mutating:
            self._require_mutable_receiver(
                expression, receiver, method, scope, receiver_expression
            )
        else:
            self._check_receiver_access(
                expression, receiver, receiver_expression, "read", scope
            )
        element_type = set_type.element
        names = self._receiver_borrow_names(expression, receiver_expression)
        if normalized == "add":
            self._check_owned_argument(
                full_name, 1, expression.args[0], element_type, scope, line,
                initial_rw=names,
            )
            result_type: LangType = Type.BOOL
        elif normalized in ("contains", "remove"):
            self._check_borrowed_argument(
                full_name, 1, expression.args[0], element_type, scope, line
            )
            result_type = Type.BOOL
        elif normalized == "clear":
            result_type = Type.VOID
        elif normalized == "toList":
            result_type = ListType(element_type)
        elif normalized == "isEmpty":
            result_type = Type.BOOL
        else:
            result_type = Type.INT
        expression.collection_method = normalized
        expression.ty = result_type
        return result_type

    def _check_map_method_call(
        self,
        expression: MemberCall,
        receiver: Symbol | None,
        collection_type: MapType | ObjectType,
        scope: dict[str, Symbol],
        *,
        receiver_expression: Expr | None = None,
    ) -> LangType:
        is_object = isinstance(collection_type, ObjectType)
        kind = "object" if is_object else "map"
        key_type: LangType = (
            Type.STRING if is_object else collection_type.key  # type: ignore[union-attr]
        )
        value_type = collection_type.value_type
        method = expression.method
        line = expression.line
        aliases = {
            "set": "set",
            "put": "set",
            "get": "get",
            "has": "has",
            "contains": "has",
            "containsKey": "has",
            "remove": "remove",
            "delete": "remove",
            "erase": "remove",
            "clear": "clear",
            "keys": "keys",
            "values": "values",
            "isEmpty": "isEmpty",
            "size": "size",
        }
        if method not in aliases:
            raise CompileError(
                f"{collection_type.value} has no method '{method}'", line=line
            )
        normalized = aliases[method]
        full_name = f"{kind}.{method}"
        arity = {
            "set": 2,
            "get": 1,
            "has": 1,
            "remove": 1,
            "clear": 0,
            "keys": 0,
            "values": 0,
            "isEmpty": 0,
            "size": 0,
        }[normalized]
        if len(expression.args) != arity:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        mutating = normalized in ("set", "remove", "clear")
        if mutating:
            self._require_mutable_receiver(
                expression, receiver, method, scope, receiver_expression
            )
        else:
            self._check_receiver_access(
                expression, receiver, receiver_expression, "read", scope
            )
        names = self._receiver_borrow_names(expression, receiver_expression)
        args = expression.args
        if normalized == "set":
            self._check_borrowed_argument(
                full_name, 1, args[0], key_type, scope, line
            )
            key_name = args[0].name if isinstance(args[0], Variable) else None
            self._check_owned_argument(
                full_name,
                2,
                args[1],
                value_type,
                scope,
                line,
                initial_ro={key_name} if key_name is not None else None,
                initial_rw=names,
            )
            result_type: LangType = Type.VOID
        elif normalized in ("get", "has", "remove"):
            self._check_borrowed_argument(
                full_name, 1, args[0], key_type, scope, line
            )
            if normalized == "get":
                result_type = value_type
            else:
                result_type = Type.BOOL
        elif normalized == "clear":
            result_type = Type.VOID
        elif normalized == "keys":
            result_type = ListType(key_type)
        elif normalized == "values":
            result_type = ListType(value_type)
        elif normalized == "isEmpty":
            result_type = Type.BOOL
        else:
            result_type = Type.INT
        expression.collection_method = normalized
        expression.ty = result_type
        return result_type

    def _check_constructor_call(
        self,
        expression: Call | MemberCall,
        scope: dict[str, Symbol],
        class_info: ClassInfo | None = None,
    ) -> LangType:
        if class_info is None:
            class_info = self._classes[expression.name]
        if expression.type_args:
            raise CompileError(
                f"class '{self._class_label(class_info)}' is not generic",
                line=expression.line,
            )
        if len(expression.args) != len(class_info.fields):
            raise CompileError(
                f"bad call to '{self._class_label(class_info)}'",
                line=expression.line,
            )
        self._check_call_arguments(
            self._class_label(class_info),
            expression.args,
            [field.var_type for field in class_info.fields],
            scope,
            expression.line,
        )
        class_type = self._class_type(class_info)
        expression.ty = class_type
        expression.constructor_class = class_info.name
        return class_type

    def _check_function_call(
        self, expression: Call, scope: dict[str, Symbol], consume: bool = True
    ) -> LangType:
        if expression.type_args:
            raise CompileError(
                f"function '{expression.name}' is not generic",
                line=expression.line,
            )
        signature = self._functions.get(expression.name)
        if signature is None or len(signature.param_types) != len(expression.args):
            raise CompileError(f"bad call to '{expression.name}'", line=expression.line)
        self._check_call_arguments(
            expression.name,
            expression.args,
            signature.param_types,
            scope,
            expression.line,
        )
        expression.ty = signature.return_type
        expression.resolved_function = function_codegen_name(
            self._module_key, expression.name
        )
        return self._finish_reference_call(
            expression,
            signature.return_type,
            signature.ref_return,
            None,
            scope,
            consume,
        )

    def _unify_generic_pattern(
        self,
        info: GenericFunctionInfo | GenericClassInfo,
        pattern: LangType,
        actual: LangType,
        inferred: dict[str, LangType],
        arg_index: int,
        line: int,
    ) -> None:
        kind = getattr(info, "kind", "function")
        if isinstance(pattern, ClassType) and pattern.name in info.type_params:
            if actual is Type.VOID:
                raise CompileError(
                    f"cannot use void as type argument '{pattern.name}' for "
                    f"generic {kind} '{info.name}' (defined at line {info.line})",
                    line=line,
                )
            previous = inferred.get(pattern.name)
            if previous is None:
                inferred[pattern.name] = actual
            elif previous != actual:
                raise CompileError(
                    f"cannot infer type arguments for generic {kind} "
                    f"'{info.name}': argument {arg_index} has type "
                    f"{actual.value}, inconsistent with {previous.value} "
                    f"(defined at line {info.line})",
                    line=line,
                )
            return
        if isinstance(pattern, ClassType) and pattern.type_args:
            if isinstance(actual, ClassType) and actual.type_args:
                pattern_base = pattern.name
                actual_base = actual.name.split("$g$", 1)[0]
                if pattern_base == actual_base or actual_base.endswith(
                    "." + pattern_base
                ):
                    for pattern_arg, actual_arg in zip(
                        pattern.type_args, actual.type_args
                    ):
                        self._unify_generic_pattern(
                            info,
                            pattern_arg,
                            actual_arg,
                            inferred,
                            arg_index,
                            line,
                        )
            return
        if isinstance(pattern, RefType):
            target_actual = (
                actual.target if isinstance(actual, RefType) else actual
            )
            self._unify_generic_pattern(
                info, pattern.target, target_actual, inferred, arg_index, line
            )
            return
        if isinstance(pattern, ListType) and isinstance(actual, ListType):
            self._unify_generic_pattern(
                info, pattern.element, actual.element, inferred, arg_index, line
            )
            return
        if isinstance(pattern, SetType) and isinstance(actual, SetType):
            self._unify_generic_pattern(
                info, pattern.element, actual.element, inferred, arg_index, line
            )
            return
        if isinstance(pattern, StackType) and isinstance(actual, StackType):
            self._unify_generic_pattern(
                info, pattern.element, actual.element, inferred, arg_index, line
            )
            return
        if isinstance(pattern, QueueType) and isinstance(actual, QueueType):
            self._unify_generic_pattern(
                info, pattern.element, actual.element, inferred, arg_index, line
            )
            return
        if isinstance(pattern, ObjectType) and isinstance(actual, ObjectType):
            self._unify_generic_pattern(
                info, pattern.value_type, actual.value_type, inferred, arg_index, line
            )
            return
        if isinstance(pattern, MapType) and isinstance(actual, MapType):
            self._unify_generic_pattern(
                info, pattern.key, actual.key, inferred, arg_index, line
            )
            self._unify_generic_pattern(
                info,
                pattern.value_type,
                actual.value_type,
                inferred,
                arg_index,
                line,
            )
            return
        if isinstance(pattern, ArrayType) and isinstance(actual, ArrayType):
            self._unify_generic_pattern(
                info, pattern.element, actual.element, inferred, arg_index, line
            )

    def _infer_generic_argument(
        self,
        info: GenericFunctionInfo | GenericClassInfo,
        pattern: LangType,
        arg: Expr,
        scope: dict[str, Symbol],
        inferred: dict[str, LangType],
        arg_index: int,
        line: int,
        expected_hint: LangType | None = None,
    ) -> None:
        if isinstance(arg, ArrayLiteral) and isinstance(
            pattern, (ListType, SetType, StackType, QueueType)
        ):
            for element in arg.elements:
                self._infer_generic_argument(
                    info,
                    pattern.element,
                    element,
                    scope,
                    inferred,
                    arg_index,
                    line,
                )
            return
        if isinstance(arg, ArrayLiteral) and isinstance(pattern, ArrayType):
            for element in arg.elements:
                self._infer_generic_argument(
                    info,
                    pattern.element,
                    element,
                    scope,
                    inferred,
                    arg_index,
                    line,
                )
            return
        actual = self._check_expr(
            arg, scope, expected=expected_hint, consume=False
        )
        self._unify_generic_pattern(
            info, pattern, actual, inferred, arg_index, line
        )

    def _infer_generic_call_types(
        self,
        info: GenericFunctionInfo | GenericClassInfo,
        args: Sequence[Expr],
        patterns: Sequence[LangType],
        return_type: LangType,
        scope: dict[str, Symbol],
        expected: LangType | None,
        line: int,
    ) -> dict[str, LangType]:
        def run(use_expected: bool) -> dict[str, LangType]:
            inferred: dict[str, LangType] = {}
            if (
                use_expected
                and self._allow_expected_inference
                and expected is not None
                and not isinstance(expected, RefType)
            ):
                self._unify_generic_pattern(
                    info, return_type, expected, inferred, 0, line
                )
            for index, (arg, pattern) in enumerate(
                zip(args, patterns), start=1
            ):
                hint = None
                if inferred:
                    candidate = substitute_type(pattern, inferred)
                    if not self._type_contains_param(
                        candidate, info.type_params
                    ):
                        hint = candidate
                self._infer_generic_argument(
                    info,
                    pattern,
                    arg,
                    scope,
                    inferred,
                    index,
                    line,
                    expected_hint=hint,
                )
            return inferred
        if (
            self._allow_expected_inference
            and expected is not None
            and not isinstance(expected, RefType)
        ):
            try:
                return run(True)
            except CompileError:
                return run(False)
        return run(False)

    def _check_generic_call(
        self,
        expression: Call | MemberCall,
        info: GenericFunctionInfo,
        scope: dict[str, Symbol],
        consume: bool,
        namespace_module: str | None = None,
        expected: LangType | None = None,
    ) -> LangType:
        line = expression.line
        if len(expression.args) != len(info.param_types):
            raise CompileError(
                f"bad call to '{info.name}': expects {len(info.param_types)} "
                f"argument(s), found {len(expression.args)} (generic function "
                f"defined at line {info.line})",
                line=line,
            )
        concrete_types: list[LangType]
        if expression.type_args:
            if len(expression.type_args) != len(info.type_params):
                raise CompileError(
                    f"generic function '{info.name}' expects "
                    f"{len(info.type_params)} type argument(s), found "
                    f"{len(expression.type_args)} (defined at line {info.line})",
                    line=line,
                )
            concrete_types = []
            for index, type_arg in enumerate(expression.type_args, start=1):
                try:
                    canonical = self._canonicalize_type(type_arg, line)
                except CompileError as error:
                    raise CompileError(
                        f"{error.message} in type argument {index} of generic "
                        f"function '{info.name}' (defined at line {info.line})",
                        line=error.line,
                        file=error.file,
                    ) from None
                if canonical is Type.VOID:
                    raise CompileError(
                        f"cannot use void as type argument {index} of generic "
                        f"function '{info.name}' (defined at line {info.line})",
                        line=line,
                    )
                concrete_types.append(canonical)
        else:
            inferred = self._infer_generic_call_types(
                info,
                expression.args,
                info.param_types,
                info.return_type,
                scope,
                expected,
                line,
            )
            missing = [
                name for name in info.type_params if name not in inferred
            ]
            if missing:
                joined = ", ".join(missing)
                raise CompileError(
                    f"cannot infer type argument(s) {joined} for generic "
                    f"function '{info.name}'; specify explicit type arguments "
                    f"(defined at line {info.line})",
                    line=line,
                )
            concrete_types = [inferred[name] for name in info.type_params]

        concrete_tuple = tuple(concrete_types)
        display = (
            f"{info.name}<"
            + ", ".join(item.value for item in concrete_tuple)
            + ">"
        )
        spec = self._instantiate_generic(info, concrete_tuple, line)
        try:
            self._check_call_arguments(
                display,
                expression.args,
                spec.param_types,
                scope,
                line,
            )
        except CompileError as error:
            raise CompileError(
                f"{error.message} (generic function '{info.name}' defined at "
                f"line {info.line})",
                line=error.line,
                file=error.file,
            ) from None
        expression.type_args = list(concrete_tuple)
        expression.ty = spec.return_type
        expression.resolved_function = spec.codegen_name
        if namespace_module is not None:
            assert isinstance(expression, MemberCall)
            expression.namespace_module = namespace_module
        return self._finish_reference_call(
            expression,
            spec.return_type,
            spec.ref_return,
            None,
            scope,
            consume,
        )

    def _instantiate_generic(
        self,
        info: GenericFunctionInfo,
        concrete_types: tuple[LangType, ...],
        call_line: int,
    ) -> SpecializedGeneric:
        key = (info.module_key, info.name, concrete_types)
        cached = self._generic_cache.get(key)
        if cached is not None:
            return cached
        display = (
            f"{info.name}<"
            + ", ".join(item.value for item in concrete_types)
            + ">"
        )
        for active_key, _active_display in self._generic_stack:
            if (
                active_key[0] == info.module_key
                and active_key[1] == info.name
                and active_key != key
            ):
                chain = " -> ".join(
                    [item for _, item in self._generic_stack] + [display]
                )
                raise CompileError(
                    f"cyclic generic instantiation: {chain} (generic function "
                    f"'{info.name}' defined at line {info.line})",
                    line=call_line,
                )

        mapping = {
            name: value for name, value in zip(info.type_params, concrete_types)
        }
        declaration = copy.deepcopy(info.declaration)
        substitute_ast(declaration, mapping)
        declaration.type_params = ()
        codegen_name = generic_function_codegen_name(
            info.module_key, info.name, concrete_types
        )

        saved_context = (
            self._module_key,
            self._current_file,
            self._imported_names,
            self._functions,
            self._generics,
            self._generic_classes,
            self._classes,
            self._interfaces,
            self._current_global_scope,
        )
        saved_analysis = (
            self._current_class,
            self._current_method,
            self._loop_depth,
            self._loop_move_effects,
            self._loop_states,
            self._borrow_scopes,
            self._next_borrow_id,
            self._return_ref_info,
            self._allowed_return_origins,
        )
        same_module = (
            info.module_key == self._module_key
            and self._generics.get(info.name) is info
        )
        if same_module:
            target_functions = self._functions
            target_generics = self._generics
            target_generic_classes = self._generic_classes
            target_classes = self._classes
            target_interfaces = self._interfaces
            target_imports = self._imported_names
            target_scope = info.global_scope or self._current_global_scope
        else:
            target_functions = self._module_functions.get(info.module_key, {})
            target_generics = self._module_generics.get(info.module_key, {})
            target_generic_classes = self._module_generic_classes.get(
                info.module_key, {}
            )
            target_classes = self._module_classes.get(info.module_key, {})
            target_interfaces = self._module_interfaces.get(info.module_key, {})
            target_imports = self._module_imports.get(info.module_key, set())
            target_scope = info.global_scope or self._module_consts.get(
                info.module_key, {}
            )
        self._module_key = info.module_key
        self._current_file = info.file
        self._imported_names = target_imports
        self._functions = target_functions
        self._generics = target_generics
        self._generic_classes = target_generic_classes
        self._classes = target_classes
        self._interfaces = target_interfaces
        self._current_global_scope = target_scope
        spec: SpecializedGeneric | None = None
        try:
            self._generic_stack.append((key, display))
            try:
                self._check_constraint_satisfaction(
                    info.constraints,
                    mapping,
                    "function",
                    info.name,
                    info.line,
                    call_line,
                    info.file,
                )
                return_type = substitute_type(info.return_type, mapping)
                return_type = self._canonicalize_type(return_type, info.line)
                if isinstance(return_type, ArrayType) and return_type.length is None:
                    raise CompileError(
                        "fixed-array return types must use ref int[]",
                        line=info.line,
                    )
                param_types = tuple(
                    self._canonicalize_param_type(
                        substitute_type(param_type, mapping), info.line
                    )
                    for param_type in info.param_types
                )
                ref_return = self._resolve_ref_return(
                    return_type,
                    param_types,
                    False,
                    info.line,
                    f"generic function '{display}'",
                )
            except CompileError as error:
                raise CompileError(
                    f"{error.message} [while instantiating generic function "
                    f"'{display}' (defined at line {info.line}) from call at "
                    f"line {call_line}]",
                    line=error.line,
                    file=error.file or info.file,
                ) from None
            declaration.return_type = return_type
            for param, param_type in zip(declaration.params, param_types):
                param.var_type = param_type
            spec = SpecializedGeneric(
                codegen_name, concrete_types, return_type, param_types, ref_return
            )
            self._generic_cache[key] = spec
            try:
                self._check_function(
                    declaration,
                    target_scope,
                    signature=spec,
                    display_name=display,
                )
            except CompileError as error:
                self._generic_cache.pop(key, None)
                raise CompileError(
                    f"{error.message} [while instantiating generic function "
                    f"'{display}' (defined at line {info.line}) from call at "
                    f"line {call_line}]",
                    line=error.line,
                    file=error.file or info.file,
                ) from None
            self.compilation.generic_instances.append(
                GenericInstance(
                    info.module_key,
                    info.name,
                    codegen_name,
                    concrete_types,
                    declaration,
                    info.line,
                )
            )
        finally:
            if self._generic_stack and self._generic_stack[-1][0] == key:
                self._generic_stack.pop()
            (
                self._module_key,
                self._current_file,
                self._imported_names,
                self._functions,
                self._generics,
                self._generic_classes,
                self._classes,
                self._interfaces,
                self._current_global_scope,
            ) = saved_context
            (
                self._current_class,
                self._current_method,
                self._loop_depth,
                self._loop_move_effects,
                self._loop_states,
                self._borrow_scopes,
                self._next_borrow_id,
                self._return_ref_info,
                self._allowed_return_origins,
            ) = saved_analysis
        assert spec is not None
        return spec

    def _check_generic_class_bodies(
        self,
        info: GenericClassInfo,
        spec: SpecializedClass,
        declaration: ClassDecl,
        call_line: int,
        target_scope: dict[str, Symbol],
    ) -> None:
        display = (
            f"{info.name}<"
            + ", ".join(item.value for item in spec.concrete_types)
            + ">"
        )
        for method in declaration.methods:
            if method.type_params:
                continue
            method_info = spec.class_info.methods[method.name]
            try:
                self._check_method(
                    spec.class_info, method_info, method, target_scope
                )
            except CompileError as error:
                if "[while instantiating generic class" in error.message:
                    raise
                raise CompileError(
                    f"{error.message} [while instantiating generic class "
                    f"'{display}' (defined at line {info.line}) from use at "
                    f"line {call_line}]",
                    line=error.line,
                    file=error.file or info.file,
                ) from None

    def _flush_pending_generic_class_checks(self) -> None:
        if not self._pending_generic_class_checks:
            return
        saved_analysis = (
            self._current_class,
            self._current_method,
            self._loop_depth,
            self._loop_move_effects,
            self._loop_states,
            self._borrow_scopes,
            self._next_borrow_id,
            self._return_ref_info,
            self._allowed_return_origins,
        )
        try:
            while self._pending_generic_class_checks:
                info, spec, declaration, call_line = (
                    self._pending_generic_class_checks.pop(0)
                )
                self._current_global_scope = (
                    info.global_scope or self._current_global_scope
                )
                self._check_generic_class_bodies(
                    info,
                    spec,
                    declaration,
                    call_line,
                    self._current_global_scope,
                )
        finally:
            (
                self._current_class,
                self._current_method,
                self._loop_depth,
                self._loop_move_effects,
                self._loop_states,
                self._borrow_scopes,
                self._next_borrow_id,
                self._return_ref_info,
                self._allowed_return_origins,
            ) = saved_analysis

    def _instantiate_generic_class(
        self,
        info: GenericClassInfo,
        concrete_types: tuple[LangType, ...],
        call_line: int,
    ) -> SpecializedClass:
        key = (info.module_key, info.name, concrete_types)
        cached = self._generic_class_cache.get(key)
        if cached is not None:
            return cached
        display = (
            f"{info.name}<"
            + ", ".join(item.value for item in concrete_types)
            + ">"
        )
        for active_key, _active_display in self._generic_class_stack:
            if (
                active_key[0] == info.module_key
                and active_key[1] == info.name
            ):
                chain = " -> ".join(
                    [item for _, item in self._generic_class_stack] + [display]
                )
                raise CompileError(
                    f"cyclic generic class instantiation: {chain} (generic "
                    f"class '{info.name}' defined at line {info.line})",
                    line=call_line,
                )
        mapping = {
            name: value for name, value in zip(info.type_params, concrete_types)
        }
        declaration = copy.deepcopy(info.declaration)
        substitute_ast(declaration, mapping)
        declaration.type_params = ()
        codegen_name = generic_class_codegen_name(
            info.module_key, info.name, concrete_types
        )

        saved_context = (
            self._module_key,
            self._current_file,
            self._imported_names,
            self._functions,
            self._generics,
            self._generic_classes,
            self._classes,
            self._interfaces,
            self._current_global_scope,
        )
        saved_analysis = (
            self._current_class,
            self._current_method,
            self._loop_depth,
            self._loop_move_effects,
            self._loop_states,
            self._borrow_scopes,
            self._next_borrow_id,
            self._return_ref_info,
            self._allowed_return_origins,
        )
        same_module = (
            info.module_key == self._module_key
            and self._generic_classes.get(info.name) is info
        )
        if same_module:
            target_functions = self._functions
            target_generics = self._generics
            target_generic_classes = self._generic_classes
            target_classes = self._classes
            target_interfaces = self._interfaces
            target_imports = self._imported_names
            target_scope = info.global_scope or self._current_global_scope
        else:
            target_functions = self._module_functions.get(info.module_key, {})
            target_generics = self._module_generics.get(info.module_key, {})
            target_generic_classes = self._module_generic_classes.get(
                info.module_key, {}
            )
            target_classes = self._module_classes.get(info.module_key, {})
            target_interfaces = self._module_interfaces.get(info.module_key, {})
            target_imports = self._module_imports.get(info.module_key, set())
            target_scope = info.global_scope or self._module_consts.get(
                info.module_key, {}
            )
        self._module_key = info.module_key
        self._current_file = info.file
        self._imported_names = target_imports
        self._functions = target_functions
        self._generics = target_generics
        self._generic_classes = target_generic_classes
        self._classes = target_classes
        self._interfaces = target_interfaces
        self._current_global_scope = target_scope
        pushed = False
        appended = False
        spec: SpecializedClass | None = None
        try:
            self._generic_class_stack.append((key, display))
            pushed = True
            self._check_constraint_satisfaction(
                info.constraints,
                mapping,
                "class",
                info.name,
                info.line,
                call_line,
                info.file,
            )
            fields: list[FieldInfo] = []
            field_index: dict[str, int] = {}
            for field in declaration.fields:
                field_type = self._canonicalize_type(
                    field.var_type, field.line
                )
                if isinstance(field_type, RefType):
                    raise CompileError(
                        "reference fields are not supported yet",
                        line=field.line,
                    )
                if field_type is Type.VOID:
                    raise CompileError(
                        "a field cannot have type void", line=field.line
                    )
                if (
                    isinstance(field_type, ArrayType)
                    and field_type.length is None
                ):
                    raise CompileError(
                        "fixed-array fields are not supported yet",
                        line=field.line,
                    )
                field.var_type = field_type
                if field.name in field_index:
                    raise CompileError(
                        f"'{field.name}' already declared", line=field.line
                    )
                field_index[field.name] = len(fields)
                fields.append(
                    FieldInfo(
                        field.name, field_type, field.mutable, field.line
                    )
                )
            lifecycle_traits, interface_names = self._split_implementations(
                declaration
            )
            class_info = ClassInfo(
                codegen_name,
                tuple(fields),
                field_index,
                {},
                traits=lifecycle_traits,
                line=info.line,
                type_args=concrete_types,
                display_name=ClassType(
                    codegen_name, concrete_types
                ).value,
                interfaces=interface_names,
            )
            spec = SpecializedClass(codegen_name, concrete_types, class_info)
            self._generic_class_cache[key] = spec
            self._all_classes[codegen_name] = class_info
            self.compilation.generic_class_instances.append(
                GenericClassInstance(
                    info.module_key,
                    info.name,
                    codegen_name,
                    concrete_types,
                    declaration,
                    info.line,
                )
            )
            appended = True
            rebuilt_methods: dict[str, MethodInfo] = {}
            for method in declaration.methods:
                if method.type_params:
                    continue
                return_type = self._canonicalize_type(
                    method.return_type, method.line
                )
                if isinstance(return_type, ArrayType) and return_type.length is None:
                    raise CompileError(
                        "fixed-array return types must use ref int[]",
                        line=method.line,
                    )
                param_types = tuple(
                    self._canonicalize_param_type(param.var_type, method.line)
                    for param in method.params
                )
                method.return_type = return_type
                for param, param_type in zip(method.params, param_types):
                    param.var_type = param_type
                ref_return = self._resolve_ref_return(
                    return_type,
                    param_types,
                    True,
                    method.line,
                    f"method '{display}.{method.name}'",
                )
                rebuilt_methods[method.name] = MethodInfo(
                    method.name,
                    return_type,
                    param_types,
                    method.is_rw,
                    method.line,
                    ref_return,
                )
            class_info.methods = rebuilt_methods
            self._register_class_generic_methods(
                class_info,
                declaration,
                info.type_params,
                info.module_key,
                info.file,
                target_scope,
            )
            self._validate_class_lifecycle(class_info)
            self._validate_class_interfaces(class_info, declaration)
            if self._defer_generic_class_bodies:
                self._pending_generic_class_checks.append(
                    (info, spec, declaration, call_line)
                )
            else:
                self._check_generic_class_bodies(
                    info, spec, declaration, call_line, target_scope
                )
        except CompileError as error:
            self._generic_class_cache.pop(key, None)
            self._all_classes.pop(codegen_name, None)
            if appended:
                for index in range(
                    len(self.compilation.generic_class_instances) - 1, -1, -1
                ):
                    instance = self.compilation.generic_class_instances[index]
                    if instance.codegen_name == codegen_name:
                        del self.compilation.generic_class_instances[index]
                        break
            if "[while instantiating generic class" in error.message:
                raise
            raise CompileError(
                f"{error.message} [while instantiating generic class "
                f"'{display}' (defined at line {info.line}) from use at line "
                f"{call_line}]",
                line=error.line,
                file=error.file or info.file,
            ) from None
        finally:
            if pushed and self._generic_class_stack:
                self._generic_class_stack.pop()
            (
                self._module_key,
                self._current_file,
                self._imported_names,
                self._functions,
                self._generics,
                self._generic_classes,
                self._classes,
                self._interfaces,
                self._current_global_scope,
            ) = saved_context
            (
                self._current_class,
                self._current_method,
                self._loop_depth,
                self._loop_move_effects,
                self._loop_states,
                self._borrow_scopes,
                self._next_borrow_id,
                self._return_ref_info,
                self._allowed_return_origins,
            ) = saved_analysis
        assert spec is not None
        return spec

    def _check_generic_constructor_call(
        self,
        expression: Call | MemberCall,
        scope: dict[str, Symbol],
        expected: LangType | None = None,
        info: GenericClassInfo | None = None,
    ) -> LangType:
        if info is None:
            info = self._generic_classes.get(expression.name)
        if info is None:
            info = self._all_generic_classes.get(expression.name)
        if info is None:
            self._find_generic_class_info(expression.name, expression.line)
            raise AssertionError("unreachable")
        line = expression.line
        field_count = len(info.declaration.fields)
        if len(expression.args) != field_count:
            raise CompileError(
                f"bad call to '{info.name}': expects {field_count} "
                f"argument(s), found {len(expression.args)} (generic class "
                f"defined at line {info.line})",
                line=line,
            )
        concrete_types: list[LangType]
        if expression.type_args:
            if len(expression.type_args) != len(info.type_params):
                raise CompileError(
                    f"generic class '{info.name}' expects "
                    f"{len(info.type_params)} type argument(s), found "
                    f"{len(expression.type_args)} (defined at line {info.line})",
                    line=line,
                )
            concrete_types = []
            for index, type_arg in enumerate(expression.type_args, start=1):
                try:
                    canonical = self._canonicalize_type(type_arg, line)
                except CompileError as error:
                    raise CompileError(
                        f"{error.message} in type argument {index} of generic "
                        f"class '{info.name}' (defined at line {info.line})",
                        line=error.line,
                        file=error.file,
                    ) from None
                if canonical is Type.VOID:
                    raise CompileError(
                        f"cannot use void as type argument {index} of generic "
                        f"class '{info.name}' (defined at line {info.line})",
                        line=line,
                    )
                concrete_types.append(canonical)
        else:
            inferred: dict[str, LangType] = {}
            for index, (arg, field) in enumerate(
                zip(expression.args, info.declaration.fields), start=1
            ):
                self._infer_generic_argument(
                    info, field.var_type, arg, scope, inferred, index, line
                )
            missing = [
                name for name in info.type_params if name not in inferred
            ]
            if (
                missing
                and self._allow_expected_inference
                and isinstance(expected, ClassType)
                and expected.type_args
            ):
                pattern = ClassType(
                    info.name,
                    tuple(ClassType(name) for name in info.type_params),
                )
                self._unify_generic_pattern(
                    info, pattern, expected, inferred, 0, line
                )
                missing = [
                    name for name in info.type_params if name not in inferred
                ]
            if missing:
                joined = ", ".join(missing)
                raise CompileError(
                    f"cannot infer type argument(s) {joined} for generic "
                    f"class '{info.name}'; specify explicit type arguments "
                    f"(defined at line {info.line})",
                    line=line,
                )
            concrete_types = [inferred[name] for name in info.type_params]

        concrete_tuple = tuple(concrete_types)
        display = (
            f"{info.name}<"
            + ", ".join(item.value for item in concrete_tuple)
            + ">"
        )
        spec = self._instantiate_generic_class(info, concrete_tuple, line)
        try:
            self._check_call_arguments(
                display,
                expression.args,
                [field.var_type for field in spec.class_info.fields],
                scope,
                line,
            )
        except CompileError as error:
            raise CompileError(
                f"{error.message} (generic class '{info.name}' defined at line "
                f"{info.line})",
                line=error.line,
                file=error.file,
            ) from None
        expression.type_args = list(concrete_tuple)
        class_type = self._class_type(spec.class_info)
        expression.ty = class_type
        expression.constructor_class = spec.class_info.name
        return class_type

    def _check_builtin_namespace_call(
        self,
        module: str,
        expression: MemberCall,
        scope: dict[str, Symbol],
        expected: LangType | None,
    ) -> LangType:
        name = expression.method
        if expression.type_args:
            raise CompileError(
                f"function '{module}.{name}' is not generic",
                line=expression.line,
            )
        args = expression.args
        line = expression.line
        full_name = f"{module}.{name}"

        valid_functions = BUILTIN_MODULE_FUNCTIONS.get(module, frozenset())
        if name not in valid_functions:
            if name in BUILTIN_MODULE_CONSTANTS.get(module, {}):
                raise CompileError(
                    f"'{full_name}' is a constant, not a function", line=line
                )
            raise CompileError(
                f"library '{module}' has no function '{name}'", line=line
            )

        expression.namespace_module = module

        if module == "io":
            if name == "print":
                for value in args:
                    actual = self._check_expr(value, scope, consume=False)
                    if actual not in PRINTABLE_TYPES:
                        raise CompileError(
                            f"cannot print value of type {actual.value}", line=line
                        )
                expression.builtin_call = full_name
                expression.ty = Type.VOID
                return Type.VOID
            if args:
                raise CompileError(f"bad call to '{full_name}'", line=line)
            result_type = INPUT_RETURN_TYPES[name]
            expression.builtin_call = full_name
            expression.ty = result_type
            return result_type

        if module == "math":
            if name in ("abs", "min", "max"):
                return self._check_math_core_builtin(
                    expression, name, full_name, scope, expected
                )
            if name == "pow":
                return self._check_math_pow_builtin(
                    expression, full_name, scope, expected
                )
            # sqrt, floor, ceil, sin, cos, tan
            return self._check_float_unary_builtin(
                expression, name, full_name, scope, expected
            )

        # module == "string"
        return self._check_string_builtin(expression, name, full_name, scope)

    def _check_math_core_builtin(
        self,
        expression: MemberCall,
        name: str,
        full_name: str,
        scope: dict[str, Symbol],
        expected: LangType | None,
    ) -> LangType:
        args = expression.args
        line = expression.line
        if name == "abs":
            if len(args) != 1:
                raise CompileError(f"bad call to '{full_name}'", line=line)
            hint = expected if expected in NUMERIC_TYPES else None
            arg_type = self._check_expr(args[0], scope, expected=hint)
            if arg_type not in NUMERIC_TYPES:
                raise CompileError(
                    f"'{full_name}' requires a numeric argument, found "
                    f"{arg_type.value}",
                    line=line,
                )
            expression.builtin_call = full_name
            expression.ty = arg_type
            return arg_type

        if len(args) != 2:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        hint = expected if expected in NUMERIC_TYPES else None
        first_type, second_type = self._check_pair(args[0], args[1], scope, hint)
        if first_type != second_type:
            raise CompileError(
                f"'{full_name}' requires arguments of the same numeric type, "
                f"found {first_type.value} and {second_type.value}",
                line=line,
            )
        if first_type not in NUMERIC_TYPES:
            raise CompileError(
                f"'{full_name}' is not defined for type {first_type.value}",
                line=line,
            )
        expression.builtin_call = full_name
        expression.ty = first_type
        return first_type

    def _check_float_unary_builtin(
        self,
        expression: MemberCall,
        name: str,
        full_name: str,
        scope: dict[str, Symbol],
        expected: LangType | None,
    ) -> LangType:
        args = expression.args
        line = expression.line
        if len(args) != 1:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        hint = expected if expected in FLOAT_TYPES else None
        arg_type = self._check_expr(args[0], scope, expected=hint)
        if arg_type not in FLOAT_TYPES:
            raise CompileError(
                f"'{full_name}' requires a float or float_64 argument, found "
                f"{arg_type.value}",
                line=line,
            )
        expression.builtin_call = full_name
        expression.ty = arg_type
        return arg_type

    def _check_math_pow_builtin(
        self,
        expression: MemberCall,
        full_name: str,
        scope: dict[str, Symbol],
        expected: LangType | None,
    ) -> LangType:
        args = expression.args
        line = expression.line
        if len(args) != 2:
            raise CompileError(f"bad call to '{full_name}'", line=line)
        hint = expected if expected in FLOAT_TYPES else None
        first_type, second_type = self._check_pair(args[0], args[1], scope, hint)
        if first_type != second_type:
            raise CompileError(
                f"'{full_name}' requires arguments of the same float type, "
                f"found {first_type.value} and {second_type.value}",
                line=line,
            )
        if first_type not in FLOAT_TYPES:
            raise CompileError(
                f"'{full_name}' requires float or float_64 arguments, found "
                f"{first_type.value}",
                line=line,
            )
        expression.builtin_call = full_name
        expression.ty = first_type
        return first_type

    def _check_string_builtin(
        self,
        expression: MemberCall,
        name: str,
        full_name: str,
        scope: dict[str, Symbol],
    ) -> LangType:
        args = expression.args
        line = expression.line
        arity = {
            "length": 1,
            "isEmpty": 1,
            "compare": 2,
            "equals": 2,
            "concat": 2,
            "charAt": 2,
            "substring": 3,
        }[name]
        if len(args) != arity:
            raise CompileError(f"bad call to '{full_name}'", line=line)

        def require_string(index: int) -> None:
            actual = self._check_expr(args[index], scope, consume=False)
            if actual != Type.STRING:
                raise CompileError(
                    f"argument {index + 1} of '{full_name}' must be string, "
                    f"found {actual.value}",
                    line=line,
                )

        def require_int(index: int) -> None:
            actual = self._check_expr(args[index], scope, expected=Type.INT)
            if actual != Type.INT:
                raise CompileError(
                    f"argument {index + 1} of '{full_name}' must be int, "
                    f"found {actual.value}",
                    line=line,
                )

        require_string(0)
        if name in ("length", "isEmpty"):
            result_type = Type.INT if name == "length" else Type.BOOL
        elif name in ("compare", "equals"):
            require_string(1)
            result_type = Type.INT if name == "compare" else Type.BOOL
        elif name == "concat":
            require_string(1)
            result_type = Type.STRING
        elif name == "charAt":
            require_int(1)
            result_type = Type.STRING
        else:  # substring
            require_int(1)
            require_int(2)
            result_type = Type.STRING

        expression.builtin_call = full_name
        expression.ty = result_type
        return result_type

    def _check_member_access(
        self,
        expression: MemberAccess,
        scope: dict[str, Symbol],
        consume: bool = True,
        navigation: bool = False,
    ) -> LangType:
        if expression.object in self._imported_names:
            module = expression.object
            if module in self.compilation.modules:
                symbol = self._module_consts.get(module, {}).get(expression.member)
                if symbol is None:
                    if expression.member in self._module_functions.get(module, {}):
                        raise CompileError(
                            f"'{module}.{expression.member}' is a function; "
                            "call it with '()'",
                            line=expression.line,
                        )
                    raise CompileError(
                        f"library '{module}' has no constant '{expression.member}'",
                        line=expression.line,
                    )
                expression.namespace_constant = True
                expression.const_value = symbol.const_value
                expression.ty = symbol.var_type
                return symbol.var_type

            constants = BUILTIN_MODULE_CONSTANTS.get(module, {})
            if expression.member in constants:
                value = float(constants[expression.member])
                expression.namespace_constant = True
                expression.const_value = value
                expression.ty = Type.FLOAT_64
                return Type.FLOAT_64
            if expression.member in BUILTIN_MODULE_FUNCTIONS.get(module, frozenset()):
                raise CompileError(
                    f"'{module}.{expression.member}' is a function; call it with '()'",
                    line=expression.line,
                )
            raise CompileError(
                f"library '{module}' has no constant '{expression.member}'",
                line=expression.line,
            )

        if expression.receiver is not None:
            receiver_type = self._check_expr(
                expression.receiver,
                scope,
                consume=False,
                navigation=navigation,
            )
            display = self._display_expression(expression.receiver)
            result = self._resolve_member_access_type(
                expression, receiver_type, consume, display
            )
            self._finish_member_access(
                expression, result, scope, consume, navigation
            )
            return result

        symbol = scope.get(expression.object)
        if symbol is None:
            field = self._get_field(expression.object)
            if field is None:
                raise CompileError(
                    f"unknown variable '{expression.object}'", line=expression.line
                )
            symbol = Symbol(field.var_type, mutable=field.mutable)
        if symbol.moved:
            raise CompileError(
                f"use of moved value '{expression.object}'", line=expression.line
            )

        result = self._resolve_member_access_type(
            expression, symbol.var_type, consume, expression.object
        )
        self._finish_member_access(
            expression, result, scope, consume, navigation
        )
        return result

    def _finish_member_access(
        self,
        expression: MemberAccess,
        result: LangType,
        scope: dict[str, Symbol],
        consume: bool,
        navigation: bool = False,
    ) -> None:
        if navigation:
            return
        self._check_moved_use(expression, scope, expression.line)
        if (
            consume
            and self._is_owning_type(result)
            and expression.class_name is not None
            and not expression.object_property
        ):
            if self._try_partial_move(expression, scope, expression.line):
                return
            place = self._display_expression(expression)
            raise CompileError(
                f"cannot move out of field '{place}'; use clone({place})",
                line=expression.line,
            )
        self._check_place_access(expression, "read", scope, expression.line)

    @staticmethod
    def _display_expression(expression: Expr) -> str:
        if isinstance(expression, Variable):
            return expression.name
        if isinstance(expression, MemberAccess):
            if expression.receiver is not None:
                return f"{TypeChecker._display_expression(expression.receiver)}.{expression.member}"
            if expression.object:
                return f"{expression.object}.{expression.member}"
            return expression.member
        if isinstance(expression, Index):
            if expression.receiver is not None:
                return f"{TypeChecker._display_expression(expression.receiver)}[...]"
            return f"{expression.array}[...]"
        return "value"

    def _resolve_member_access_type(
        self,
        expression: MemberAccess,
        var_type: LangType,
        consume: bool,
        display: str,
    ) -> LangType:
        if isinstance(var_type, ArrayType):
            if expression.member != "length":
                raise CompileError(
                    "arrays only have the 'length' member", line=expression.line
                )
            expression.array_length = var_type.length
            expression.ty = Type.INT
            return Type.INT

        if isinstance(
            var_type, (ListType, MapType, SetType, StackType, QueueType)
        ):
            if expression.member != "length":
                kind = {
                    ListType: "lists",
                    MapType: "maps",
                    SetType: "sets",
                    StackType: "stacks",
                    QueueType: "queues",
                }[type(var_type)]
                raise CompileError(
                    f"{kind} only have the 'length' member", line=expression.line
                )
            expression.list_length = True
            expression.ty = Type.INT
            return Type.INT

        if isinstance(var_type, ObjectType):
            if expression.member == "length":
                expression.list_length = True
                expression.ty = Type.INT
                return Type.INT
            expression.object_property = True
            expression.ty = var_type.value_type
            return var_type.value_type

        if isinstance(var_type, ClassType):
            class_info = self._all_classes[var_type.name]
            if expression.member in class_info.field_index:
                index = class_info.field_index[expression.member]
                field = class_info.fields[index]
                expression.class_name = class_info.name
                expression.field_index = index
                expression.ty = field.var_type
                return field.var_type
            if expression.member in class_info.methods:
                raise CompileError(
                    f"'{expression.member}' is a method of class "
                    f"'{self._class_label(class_info)}'; call it with '()'",
                    line=expression.line,
                )
            raise CompileError(
                f"class '{self._class_label(class_info)}' has no field '{expression.member}'",
                line=expression.line,
            )

        raise CompileError(
            f"type {var_type.value} has no fields", line=expression.line
        )

    def _check_member_call(
        self,
        expression: MemberCall,
        scope: dict[str, Symbol],
        expected: LangType | None,
        consume: bool = True,
    ) -> LangType:
        if expression.object in self._imported_names:
            module = expression.object
            if module in self.compilation.modules:
                module_generic_class = self._module_generic_classes.get(
                    module, {}
                ).get(expression.method)
                if module_generic_class is None:
                    module_generic_class = self._all_generic_classes.get(
                        f"{module}.{expression.method}"
                    )
                if module_generic_class is not None:
                    result_type = self._check_generic_constructor_call(
                        expression,
                        scope,
                        expected,
                        info=module_generic_class,
                    )
                    expression.namespace_module = module
                    return result_type
                module_class = self._module_classes.get(module, {}).get(
                    expression.method
                )
                if module_class is not None:
                    result_type = self._check_constructor_call(
                        expression, scope, class_info=module_class
                    )
                    expression.namespace_module = module
                    return result_type
                signature = self._module_functions.get(module, {}).get(
                    expression.method
                )
                full_name = f"{module}.{expression.method}"
                generic_info = self._module_generics.get(module, {}).get(
                    expression.method
                )
                if generic_info is not None:
                    return self._check_generic_call(
                        expression,
                        generic_info,
                        scope,
                        consume,
                        namespace_module=module,
                        expected=expected,
                    )
                if signature is None:
                    if expression.method in self._module_consts.get(module, {}):
                        raise CompileError(
                            f"'{full_name}' is a constant, not a function",
                            line=expression.line,
                        )
                    raise CompileError(
                        f"library '{module}' has no function '{expression.method}'",
                        line=expression.line,
                    )
                if expression.type_args:
                    raise CompileError(
                        f"function '{full_name}' is not generic",
                        line=expression.line,
                    )
                if len(expression.args) != len(signature.param_types):
                    raise CompileError(
                        f"bad call to '{full_name}'", line=expression.line
                    )
                self._check_call_arguments(
                    full_name,
                    expression.args,
                    signature.param_types,
                    scope,
                    expression.line,
                )
                expression.namespace_module = module
                expression.resolved_function = function_codegen_name(
                    module, expression.method
                )
                expression.ty = signature.return_type
                return self._finish_reference_call(
                    expression,
                    signature.return_type,
                    signature.ref_return,
                    None,
                    scope,
                    consume,
                )
            return self._check_builtin_namespace_call(
                module, expression, scope, expected
            )

        if expression.receiver is not None:
            receiver_type = self._check_expr(
                expression.receiver, scope, consume=False
            )
            if isinstance(
                receiver_type,
                (ListType, MapType, SetType, StackType, QueueType, ObjectType),
            ):
                if expression.type_args:
                    raise CompileError(
                        f"method '{expression.method}' is not generic",
                        line=expression.line,
                    )
                return self._check_collection_method_call(
                    expression,
                    None,
                    receiver_type,
                    scope,
                    receiver_expression=expression.receiver,
                )
            if not isinstance(receiver_type, ClassType):
                raise CompileError(
                    f"type {receiver_type.value} has no methods",
                    line=expression.line,
                )
            class_info = self._all_classes[receiver_type.name]
            generic_method = class_info.generic_methods.get(expression.method)
            if generic_method is not None:
                return self._check_generic_method_call(
                    expression,
                    class_info,
                    generic_method,
                    scope,
                    consume,
                    expected,
                    receiver_expr=expression.receiver,
                )
            method = class_info.methods.get(expression.method)
            if method is None:
                if expression.method in class_info.field_index:
                    raise CompileError(
                        f"'{expression.method}' is a field of class "
                        f"'{self._class_label(class_info)}', not a method",
                        line=expression.line,
                    )
                raise CompileError(
                    f"class '{self._class_label(class_info)}' has no method "
                    f"'{expression.method}'",
                    line=expression.line,
                )
            if expression.type_args:
                raise CompileError(
                    f"method '{expression.method}' is not generic",
                    line=expression.line,
                )
            if len(expression.args) != len(method.param_types):
                raise CompileError(
                    f"bad call to '{expression.method}'", line=expression.line
                )
            if expression.method == "drop" and "Drop" in class_info.traits:
                raise CompileError(
                    "'drop' is a lifecycle hook called automatically; it "
                    "cannot be called directly",
                    line=expression.line,
                )
            if method.is_rw:
                self._ensure_mutable_place(
                    expression.receiver, scope, expression.line
                )
            self._check_receiver_access(
                expression,
                None,
                expression.receiver,
                "write" if method.is_rw else "read",
                scope,
            )
            roots = self._place_root_names(expression.receiver)
            receiver_borrow = (
                {"initial_rw": roots}
                if method.is_rw
                else {"initial_ro": roots}
            )
            self._check_call_arguments(
                expression.method,
                expression.args,
                method.param_types,
                scope,
                expression.line,
                **receiver_borrow,
            )
            expression.class_name = class_info.name
            expression.ty = method.return_type
            return self._finish_reference_call(
                expression,
                method.return_type,
                method.ref_return,
                expression.receiver,
                scope,
                consume,
            )

        symbol = scope.get(expression.object)
        if symbol is None:
            field = self._get_field(expression.object)
            if field is None:
                raise CompileError(
                    f"unknown variable '{expression.object}'", line=expression.line
                )
            mutable_allowed = (
                field.mutable
                and self._current_method is not None
                and self._current_method.is_rw
            )
            symbol = Symbol(field.var_type, mutable=mutable_allowed)
        if symbol.moved:
            raise CompileError(
                f"use of moved value '{expression.object}'", line=expression.line
            )

        var_type = symbol.var_type
        if isinstance(
            var_type,
            (ListType, MapType, SetType, StackType, QueueType, ObjectType),
        ):
            if expression.type_args:
                raise CompileError(
                    f"method '{expression.method}' is not generic",
                    line=expression.line,
                )
            return self._check_collection_method_call(
                expression, symbol, var_type, scope
            )
        if not isinstance(var_type, ClassType):
            raise CompileError(
                f"type {var_type.value} has no methods", line=expression.line
            )
        class_info = self._all_classes[var_type.name]
        generic_method = class_info.generic_methods.get(expression.method)
        if generic_method is not None:
            return self._check_generic_method_call(
                expression,
                class_info,
                generic_method,
                scope,
                consume,
                expected,
                symbol=symbol,
            )
        method = class_info.methods.get(expression.method)
        if method is None:
            if expression.method in class_info.field_index:
                raise CompileError(
                    f"'{expression.method}' is a field of class "
                    f"'{self._class_label(class_info)}', not a method",
                    line=expression.line,
                )
            raise CompileError(
                f"class '{self._class_label(class_info)}' has no method '{expression.method}'",
                line=expression.line,
            )
        if expression.type_args:
            raise CompileError(
                f"method '{expression.method}' is not generic",
                line=expression.line,
            )
        if len(expression.args) != len(method.param_types):
            raise CompileError(
                f"bad call to '{expression.method}'", line=expression.line
            )
        if expression.method == "drop" and "Drop" in class_info.traits:
            raise CompileError(
                "'drop' is a lifecycle hook called automatically; it cannot "
                "be called directly",
                line=expression.line,
            )
        if method.is_rw and not symbol.mutable:
            raise CompileError(
                f"cannot call mutating method '{expression.method}' on read-only "
                f"'{expression.object}', declare it with 'rw'",
                line=expression.line,
            )
        self._check_receiver_access(
            expression,
            symbol,
            None,
            "write" if method.is_rw else "read",
            scope,
        )
        receiver_borrow = (
            {"initial_rw": {expression.object}}
            if method.is_rw
            else {"initial_ro": {expression.object}}
        )
        self._check_call_arguments(
            expression.method,
            expression.args,
            method.param_types,
            scope,
            expression.line,
            **receiver_borrow,
        )
        expression.class_name = class_info.name
        expression.ty = method.return_type
        receiver_expr = Variable(expression.object, expression.line)
        return self._finish_reference_call(
            expression,
            method.return_type,
            method.ref_return,
            receiver_expr,
            scope,
            consume,
        )

    def _check_index(
        self,
        expression: Index,
        scope: dict[str, Symbol],
        consume: bool = True,
        navigation: bool = False,
    ) -> LangType:
        if expression.receiver is not None:
            receiver_type = self._check_expr(
                expression.receiver,
                scope,
                consume=False,
                navigation=navigation,
            )
            if isinstance(receiver_type, ObjectType):
                key_type = self._check_expr(
                    expression.index,
                    scope,
                    expected=Type.STRING,
                    consume=False,
                )
                if key_type != Type.STRING:
                    raise CompileError(
                        "object key must be of type string, found "
                        f"{key_type.value}",
                        line=expression.index.line,
                    )
                expression.ty = receiver_type.value_type
                if not navigation:
                    self._check_place_access(
                        expression, "read", scope, expression.line
                    )
                return receiver_type.value_type
            is_list = isinstance(receiver_type, ListType)
            if not isinstance(receiver_type, (ArrayType, ListType)):
                if isinstance(
                    receiver_type, (MapType, SetType, StackType, QueueType)
                ):
                    raise CompileError(
                        f"type {receiver_type.value} does not support indexing; "
                        "use its methods",
                        line=expression.line,
                    )
                raise CompileError(
                    f"type {receiver_type.value} does not support indexing",
                    line=expression.line,
                )
            index_type = self._check_expr(
                expression.index, scope, expected=Type.INT
            )
            if index_type != Type.INT:
                kind = "list" if is_list else "array"
                raise CompileError(
                    f"{kind} index must be of type int, found {index_type.value}",
                    line=expression.index.line,
                )
            element_type = receiver_type.element
            expression.ty = element_type
            if not navigation:
                self._check_moved_use(expression, scope, expression.line)
            if consume and self._is_owning_type(element_type):
                if self._is_place_expression(expression.receiver):
                    if self._try_partial_move(
                        expression, scope, expression.line
                    ):
                        return element_type
                    kind = "list" if is_list else "array"
                    display = self._display_expression(expression.receiver)
                    raise CompileError(
                        f"cannot move out of {kind} element '{display}[...]'; "
                        f"use clone({display}[...])",
                        line=expression.line,
                    )
                # Owned temporary containers return an owned cloned element.
                return element_type
            if not navigation:
                self._check_place_access(
                    expression, "read", scope, expression.line
                )
            return element_type
        symbol = scope.get(expression.array)
        if symbol is None:
            field = self._get_field(expression.array)
            if field is None:
                raise CompileError(
                    f"unknown variable '{expression.array}'", line=expression.line
                )
            symbol = Symbol(field.var_type, mutable=field.mutable)
        if symbol.moved:
            raise CompileError(
                f"use of moved value '{expression.array}'", line=expression.line
            )
        if isinstance(symbol.var_type, ObjectType):
            key_type = self._check_expr(
                expression.index,
                scope,
                expected=Type.STRING,
                consume=False,
            )
            if key_type != Type.STRING:
                raise CompileError(
                    f"object key must be of type string, found {key_type.value}",
                    line=expression.index.line,
                )
            expression.ty = symbol.var_type.value_type
            if not navigation:
                self._check_place_access(
                    expression, "read", scope, expression.line
                )
            return symbol.var_type.value_type
        is_list = isinstance(symbol.var_type, ListType)
        if not isinstance(symbol.var_type, (ArrayType, ListType)):
            if isinstance(
                symbol.var_type, (MapType, SetType, StackType, QueueType)
            ):
                raise CompileError(
                    f"type {symbol.var_type.value} does not support indexing; "
                    "use its methods",
                    line=expression.line,
                )
            raise CompileError(
                f"'{expression.array}' is not an array", line=expression.line
            )
        index_type = self._check_expr(expression.index, scope, expected=Type.INT)
        if index_type != Type.INT:
            kind = "list" if is_list else "array"
            raise CompileError(
                f"{kind} index must be of type int, found {index_type.value}",
                line=expression.index.line,
            )
        if isinstance(symbol.var_type, ArrayType):
            expression.array_length = symbol.var_type.length
        element_type = symbol.var_type.element
        expression.ty = element_type
        if not navigation:
            self._check_moved_use(expression, scope, expression.line)
        if consume and self._is_owning_type(element_type):
            if self._try_partial_move(expression, scope, expression.line):
                return element_type
            kind = "list" if is_list else "array"
            raise CompileError(
                f"cannot move out of {kind} element '{expression.array}[...]'; "
                f"use clone({expression.array}[...])",
                line=expression.line,
            )
        if not navigation:
            self._check_place_access(expression, "read", scope, expression.line)
        return element_type

    def _check_unary(
        self, expression: Unary, scope: dict[str, Symbol], expected: LangType | None
    ) -> LangType:
        if expression.op == "-":
            hint = expected if expected in NUMERIC_TYPES else None
            operand_type = self._check_expr(
                expression.operand,
                scope,
                expected=hint,
                negated_literal=isinstance(expression.operand, IntLiteral),
            )
            if operand_type not in NUMERIC_TYPES:
                raise CompileError(
                    f"unary '-' requires an integer or float operand, "
                    f"found {operand_type.value}",
                    line=expression.line,
                )
            expression.ty = operand_type
            return operand_type

        if expression.op == "!":
            operand_type = self._check_expr(
                expression.operand, scope, expected=Type.BOOL
            )
            if operand_type != Type.BOOL:
                raise CompileError(
                    f"unary '!' requires a bool operand, found {operand_type.value}",
                    line=expression.line,
                )
            expression.ty = Type.BOOL
            return Type.BOOL

        raise AssertionError(f"unknown unary operator: {expression.op!r}")

    def _check_binary(
        self, expression: Binary, scope: dict[str, Symbol], expected: LangType | None
    ) -> LangType:
        op = expression.op

        if op in ("&&", "||"):
            left_type = self._check_expr(expression.left, scope, expected=Type.BOOL)
            if left_type != Type.BOOL:
                raise CompileError(
                    f"operator '{op}' requires bool operands, found {left_type.value}",
                    line=expression.line,
                )
            right_type = self._check_expr(expression.right, scope, expected=Type.BOOL)
            if right_type != Type.BOOL:
                raise CompileError(
                    f"operator '{op}' requires bool operands, found {right_type.value}",
                    line=expression.line,
                )
            expression.ty = Type.BOOL
            return Type.BOOL

        if op in ("+", "-", "*", "/", "%"):
            hint = expected if expected in NUMERIC_TYPES else None
            left_type, right_type = self._check_pair(
                expression.left, expression.right, scope, hint
            )
            self._require_same_operand_types(expression, left_type, right_type)
            if left_type not in NUMERIC_TYPES or (
                op == "%" and left_type in FLOAT_TYPES
            ):
                raise CompileError(
                    f"operator '{op}' is not defined for type {left_type.value}",
                    line=expression.line,
                )
            expression.ty = left_type
            return left_type

        left_type, right_type = self._check_pair(
            expression.left,
            expression.right,
            scope,
            hint=None,
            consume=False,
        )
        self._require_same_operand_types(expression, left_type, right_type)
        if op not in ("==", "!=") and left_type not in NUMERIC_TYPES:
            raise CompileError(
                f"operator '{op}' is not defined for type {left_type.value}",
                line=expression.line,
            )
        if (
            op in ("==", "!=")
            and left_type not in NUMERIC_TYPES
            and left_type not in (Type.BOOL, Type.STRING)
        ):
            raise CompileError(
                f"operator '{op}' is not defined for type {left_type.value}",
                line=expression.line,
            )
        expression.ty = Type.BOOL
        return Type.BOOL

    def _require_same_operand_types(
        self, expression: Binary, left_type: LangType, right_type: LangType
    ) -> None:
        if left_type != right_type:
            raise CompileError(
                f"operator '{expression.op}' requires operands of the same type, "
                f"found {left_type.value} and {right_type.value}",
                line=expression.line,
            )

    def _check_pair(
        self,
        left: Expr,
        right: Expr,
        scope: dict[str, Symbol],
        hint: LangType | None,
        consume: bool = True,
    ) -> tuple[LangType, LangType]:
        if hint is not None:
            left_type = self._check_expr(left, scope, expected=hint, consume=consume)
            right_type = self._check_expr(
                right, scope, expected=left_type, consume=consume
            )
            return left_type, right_type

        left_literal = self._is_literal_like(left)
        right_literal = self._is_literal_like(right)

        if left_literal and not right_literal:
            right_type = self._check_expr(right, scope, consume=consume)
            left_type = self._check_expr(
                left, scope, expected=right_type, consume=consume
            )
            return left_type, right_type

        left_type = self._check_expr(left, scope, consume=consume)
        right_type = self._check_expr(
            right, scope, expected=left_type, consume=consume
        )
        return left_type, right_type

    def _is_literal_like(self, expression: Expr) -> bool:
        if isinstance(expression, (IntLiteral, FloatLiteral, BoolLiteral)):
            return True
        if isinstance(expression, Unary) and expression.op == "-":
            return self._is_literal_like(expression.operand)
        return False

    # ------------------------------------------------------------------
    # Compile-time constant evaluation
    # ------------------------------------------------------------------

    def _evaluate_const(self, expression: Expr, scope: dict[str, Symbol]) -> ConstValue:
        if isinstance(expression, IntLiteral):
            assert isinstance(expression.ty, Type)
            return wrap_int(expression.value, expression.ty)

        if isinstance(expression, FloatLiteral):
            return expression.value

        if isinstance(expression, BoolLiteral):
            return expression.value

        if isinstance(expression, StringLiteral):
            return expression.value

        if isinstance(expression, ArrayLiteral):
            raise CompileError(
                "array literals are not compile-time constants", line=expression.line
            )

        if isinstance(expression, Variable):
            if self._get_field(expression.name) is not None:
                raise CompileError(
                    f"'{expression.name}' is not a compile-time constant",
                    line=expression.line,
                )
            symbol = scope.get(expression.name)
            if symbol is None:
                raise CompileError(
                    f"unknown variable '{expression.name}'", line=expression.line
                )
            if not symbol.is_const:
                raise CompileError(
                    f"'{expression.name}' is not a compile-time constant",
                    line=expression.line,
                )
            assert symbol.const_value is not None
            return symbol.const_value

        if isinstance(expression, Call):
            raise CompileError(
                "function calls are not allowed in compile-time constants",
                line=expression.line,
            )

        if isinstance(expression, Cast):
            assert isinstance(expression.ty, Type)
            assert isinstance(expression.value.ty, Type)
            value = self._evaluate_const(expression.value, scope)
            return self._const_cast(
                value, expression.value.ty, expression.ty, expression.line
            )

        if isinstance(expression, Unary):
            assert isinstance(expression.ty, Type)
            value = self._evaluate_const(expression.operand, scope)
            if expression.op == "!":
                return not bool(value)
            if expression.op == "-":
                if expression.ty in INTEGER_TYPES:
                    return wrap_int(-int(value), expression.ty)
                return -float(value)
            raise AssertionError(f"unknown unary operator: {expression.op!r}")

        if isinstance(expression, Binary):
            assert isinstance(expression.ty, Type)
            return self._evaluate_const_binary(expression, scope)

        if isinstance(expression, MemberAccess):
            if expression.namespace_constant:
                assert expression.const_value is not None
                return expression.const_value
            if expression.array_length is not None:
                return expression.array_length
            raise CompileError(
                "field access is not a compile-time constant", line=expression.line
            )

        if isinstance(expression, MemberCall):
            raise CompileError(
                "function calls are not allowed in compile-time constants",
                line=expression.line,
            )

        if isinstance(expression, Index):
            raise CompileError(
                "expression is not a compile-time constant", line=expression.line
            )

        raise AssertionError(f"unknown expression node: {expression!r}")

    def _evaluate_const_binary(
        self, expression: Binary, scope: dict[str, Symbol]
    ) -> ConstValue:
        op = expression.op
        var_type = expression.ty
        assert isinstance(var_type, Type)

        if op in ("&&", "||"):
            left = bool(self._evaluate_const(expression.left, scope))
            # Short-circuit, matching run-time evaluation.
            if op == "&&" and not left:
                return False
            if op == "||" and left:
                return True
            return bool(self._evaluate_const(expression.right, scope))

        left = self._evaluate_const(expression.left, scope)
        right = self._evaluate_const(expression.right, scope)
        line = expression.line

        if op in ("==", "!=", "<", ">", "<=", ">="):
            comparisons = {
                "==": left == right,
                "!=": left != right,
                "<": left < right,
                ">": left > right,
                "<=": left <= right,
                ">=": left >= right,
            }
            return bool(comparisons[op])

        if var_type in INTEGER_TYPES:
            return self._const_int_binary(op, int(left), int(right), var_type, line)

        if var_type in FLOAT_TYPES:
            return self._const_float_binary(
                op, float(left), float(right), var_type, line
            )

        raise AssertionError(f"invalid constant binary operation: {op!r}")

    def _const_int_binary(
        self, op: str, left: int, right: int, var_type: Type, line: int
    ) -> int:
        if op in ("/", "%"):
            if right == 0:
                raise CompileError("division by zero in constant expression", line=line)
            minimum, _ = INT_BOUNDS[var_type]
            if left == minimum and right == -1:
                raise CompileError(
                    "integer overflow in constant expression", line=line
                )
            quotient = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                quotient = -quotient
            if op == "/":
                return wrap_int(quotient, var_type)
            return wrap_int(left - quotient * right, var_type)

        if op == "+":
            raw = left + right
        elif op == "-":
            raw = left - right
        elif op == "*":
            raw = left * right
        else:
            raise AssertionError(f"unknown integer operator: {op!r}")
        return wrap_int(raw, var_type)

    def _const_float_binary(
        self, op: str, left: float, right: float, var_type: Type, line: int
    ) -> float:
        if op == "/" and right == 0.0:
            raise CompileError("division by zero in constant expression", line=line)

        if op == "+":
            raw = left + right
        elif op == "-":
            raw = left - right
        elif op == "*":
            raw = left * right
        elif op == "/":
            raw = left / right
        else:
            raise AssertionError(f"unknown float operator: {op!r}")

        return self._checked_float_constant(raw, var_type, line)

    def _checked_float_constant(
        self, value: float, var_type: Type, line: int
    ) -> float:
        if not math.isfinite(value):
            raise CompileError(
                f"float constant is out of range for {var_type.value}", line=line
            )
        try:
            rounded = round_float(value, var_type)
        except OverflowError:
            raise CompileError(
                f"float constant is out of range for {var_type.value}", line=line
            ) from None
        if not math.isfinite(rounded):
            raise CompileError(
                f"float constant is out of range for {var_type.value}", line=line
            )
        return rounded

    def _const_cast(
        self, value: ConstValue, source: Type, target: Type, line: int
    ) -> ConstValue:
        if source == target:
            return value

        if target is Type.BOOL:
            if source in INTEGER_TYPES:
                return int(value) != 0
            if source in FLOAT_TYPES:
                return float(value) != 0.0
            raise AssertionError(f"invalid bool cast source: {source}")

        if source is Type.BOOL:
            if target in INTEGER_TYPES:
                return 1 if bool(value) else 0
            if target in FLOAT_TYPES:
                return 1.0 if bool(value) else 0.0
            raise AssertionError(f"invalid bool cast target: {target}")

        if source in INTEGER_TYPES and target in INTEGER_TYPES:
            return wrap_int(int(value), target)

        if source in INTEGER_TYPES and target in FLOAT_TYPES:
            return self._checked_float_constant(float(int(value)), target, line)

        if source in FLOAT_TYPES and target in INTEGER_TYPES:
            number = float(value)
            if not math.isfinite(number):
                raise CompileError(
                    "float-to-int conversion is out of range or NaN in "
                    "constant expression",
                    line=line,
                )
            truncated = math.trunc(number)
            minimum, maximum = INT_BOUNDS[target]
            if truncated < minimum or truncated > maximum:
                raise CompileError(
                    "float-to-int conversion is out of range or NaN in "
                    "constant expression",
                    line=line,
                )
            return truncated

        if source in FLOAT_TYPES and target in FLOAT_TYPES:
            return self._checked_float_constant(float(value), target, line)

        raise AssertionError(f"invalid cast from {source} to {target}")


def check(program: Program) -> Program:
    """Validate and annotate a root-only program using a fresh type checker."""
    return TypeChecker(single_module(program)).check()
