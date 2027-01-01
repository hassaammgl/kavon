"""LLVM IR code generation for type-checked programs and libraries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import llvmlite.ir as ir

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
    If,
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
from .loader import Compilation, ModuleUnit
from .iteration import IterationCodegenMixin
from .typesys import (
    FLOAT_TYPES,
    INT_BITS,
    INT_BOUNDS,
    INTEGER_TYPES,
    PRIMITIVE_COPY_TYPES,
    ArrayType,
    ClassType,
    LangType,
    RefType,
    SetType,
    StackType,
    Type,
    ListType,
    MapType,
    ObjectType,
    QueueType,
    wrap_int,
)

I8 = ir.IntType(8)
I32 = ir.IntType(32)
I64 = ir.IntType(64)
I8PTR = ir.PointerType(I8)
BOOL = ir.IntType(1)

IR_TYPES = {
    Type.INT: I32,
    Type.INT_64: I64,
    Type.FLOAT: ir.FloatType(),
    Type.FLOAT_64: ir.DoubleType(),
    Type.BOOL: BOOL,
    Type.STRING: I8PTR,
    Type.VOID: ir.VoidType(),
}
COMPARISON_OPERATORS = {"==", "!=", "<", ">", "<=", ">="}
INPUT_FORMATS = {
    "io.input_int": (Type.INT, "%d"),
    "io.input_int_64": (Type.INT_64, "%lld"),
    "io.input_float": (Type.FLOAT, "%f"),
    "io.input_float_64": (Type.FLOAT_64, "%lf"),
}
LIBM_FUNCTIONS = {
    # (double name, float name)
    "pow": ("pow", "powf"),
    "floor": ("floor", "floorf"),
    "ceil": ("ceil", "ceilf"),
    "sin": ("sin", "sinf"),
    "cos": ("cos", "cosf"),
    "tan": ("tan", "tanf"),
}


@dataclass(slots=True)
class CodegenClass:
    name: str
    struct_type: ir.Type
    field_indices: dict[str, int]
    field_types: list[LangType]
    traits: frozenset[str] = frozenset()
    has_custom_clone: bool = False
    has_custom_drop: bool = False
    alive_index: int | None = None


@dataclass(slots=True)
class VarSlot:
    """A local variable or reference parameter.

    ``storage`` always points to the slot's memory. For a normal variable it
    holds the value itself; for a reference parameter ``storage`` is an alloca
    holding the incoming pointer to the caller's value.
    """

    storage: ir.Value
    value_type: ir.Type
    is_ref: bool = False
    lang_type: LangType | None = None


@dataclass(slots=True)
class LoopTargets:
    break_block: ir.Block
    continue_block: ir.Block
    break_keep_depth: int
    continue_keep_depth: int


class Codegen(IterationCodegenMixin):
    def __init__(self) -> None:
        self.module = ir.Module(name="main")
        self.functions: dict[str, ir.Function] = {}
        self.methods: dict[tuple[str, str], ir.Function] = {}
        self.classes: dict[str, CodegenClass] = {}
        self.current_class_name: str | None = None
        self.current_this: ir.Value | None = None
        self.loop_stack: list[LoopTargets] = []
        self.cleanup_groups: list[list[tuple[VarSlot, LangType]]] = []
        self._owned_temps: list[ir.Value] = []
        self._string_cache: dict[str, ir.Constant] = {}
        self._externals: dict[str, ir.Function] = {}
        self.slot_builder: ir.IRBuilder
        self.builder: ir.IRBuilder

    # ------------------------------------------------------------------
    # Module and function setup
    # ------------------------------------------------------------------

    def _units(self, compilation: Compilation) -> list[ModuleUnit]:
        return [compilation.root] + [
            compilation.modules[name] for name in compilation.order
        ]

    @staticmethod
    def _unit_is_root(unit: ModuleUnit) -> bool:
        return unit.name is None

    @staticmethod
    def _class_name(unit: ModuleUnit, name: str) -> str:
        return name if unit.name is None else f"{unit.name}.{name}"

    @staticmethod
    def _function_name(unit: ModuleUnit, name: str) -> str:
        if unit.name is not None:
            return f"{unit.name}.{name}"
        # Keep "main" as the entry point. Other root functions are mangled so
        # that names like sin/printf/malloc cannot collide with C runtime symbols.
        return "main" if name == "main" else f"$fn${name}"

    def _resolve_unit_type(
        self, unit: ModuleUnit, lang_type: LangType
    ) -> LangType:
        if isinstance(lang_type, RefType):
            return RefType(
                self._resolve_unit_type(unit, lang_type.target),
                lang_type.mutable,
                lang_type.auto,
                lang_type.lifetime,
            )
        if isinstance(lang_type, ArrayType):
            return ArrayType(
                self._resolve_unit_type(unit, lang_type.element),
                lang_type.length,
            )
        if isinstance(lang_type, ClassType):
            type_args = tuple(
                self._resolve_unit_type(unit, arg)
                for arg in lang_type.type_args
            )
            if "." in lang_type.name or "$g$" in lang_type.name:
                return ClassType(lang_type.name, type_args)
            return ClassType(
                self._class_name(unit, lang_type.name), type_args
            )
        if isinstance(lang_type, ListType):
            return ListType(self._resolve_unit_type(unit, lang_type.element))
        if isinstance(lang_type, MapType):
            return MapType(
                self._resolve_unit_type(unit, lang_type.key),
                self._resolve_unit_type(unit, lang_type.value_type),
            )
        if isinstance(lang_type, (SetType, StackType, QueueType)):
            return type(lang_type)(
                self._resolve_unit_type(unit, lang_type.element)
            )
        if isinstance(lang_type, ObjectType):
            return ObjectType(
                self._resolve_unit_type(unit, lang_type.value_type)
            )
        return lang_type

    def _normalize_ast_types(self, units: Sequence[ModuleUnit]) -> None:
        for unit in units:
            for item in unit.program.items:
                if isinstance(item, Function) and not item.type_params:
                    item.return_type = self._resolve_unit_type(
                        unit, item.return_type
                    )
                    for param in item.params:
                        param.var_type = self._resolve_unit_type(
                            unit, param.var_type
                        )
                elif isinstance(item, ClassDecl) and not item.type_params:
                    for field in item.fields:
                        field.var_type = self._resolve_unit_type(
                            unit, field.var_type
                        )
                    for method in item.methods:
                        if method.type_params:
                            continue
                        method.return_type = self._resolve_unit_type(
                            unit, method.return_type
                        )
                        for param in method.params:
                            param.var_type = self._resolve_unit_type(
                                unit, param.var_type
                            )

    def compile(self, compilation: Compilation) -> str:
        """Generate LLVM IR for a checked compilation."""
        units = self._units(compilation)
        function_decls: dict[int, ir.Function] = {}
        method_decls: dict[int, ir.Function] = {}
        self._normalize_ast_types(units)

        class_decls: dict[str, ClassDecl] = {}
        for unit in units:
            for item in unit.program.items:
                if isinstance(item, ClassDecl) and not item.type_params:
                    class_decls[self._class_name(unit, item.name)] = item
        for instance in compilation.generic_class_instances:
            class_decls[instance.codegen_name] = instance.declaration

        building: set[str] = set()

        def ensure_class_type(lang_type: LangType) -> None:
            if isinstance(lang_type, ClassType):
                ensure_class(lang_type.name)
                return
            if isinstance(lang_type, RefType):
                ensure_class_type(lang_type.target)
                return
            if isinstance(lang_type, ArrayType):
                ensure_class_type(lang_type.element)
                return
            if isinstance(
                lang_type,
                (ListType, MapType, SetType, StackType, QueueType, ObjectType),
            ):
                if isinstance(lang_type, MapType):
                    ensure_class_type(lang_type.key)
                    ensure_class_type(lang_type.value_type)
                elif isinstance(lang_type, ObjectType):
                    ensure_class_type(lang_type.value_type)
                else:
                    ensure_class_type(lang_type.element)

        def ensure_class(canonical: str) -> None:
            if canonical in self.classes:
                return
            if canonical in building:
                raise RuntimeError(
                    f"internal compiler error: cyclic class layout '{canonical}'"
                )
            declaration = class_decls.get(canonical)
            if declaration is None:
                raise RuntimeError(
                    f"internal compiler error: unknown class '{canonical}'"
                )
            building.add(canonical)
            for field in declaration.fields:
                ensure_class_type(field.var_type)
            traits = frozenset(declaration.traits)
            has_custom_clone = "Clone" in traits and any(
                method.name == "clone" for method in declaration.methods
            )
            has_custom_drop = "Drop" in traits and any(
                method.name == "drop" for method in declaration.methods
            )
            elements = [
                self._ir_type(field.var_type) for field in declaration.fields
            ]
            alive_index = None
            if has_custom_drop:
                alive_index = len(elements)
                elements.append(I8)
            struct_type = ir.LiteralStructType(elements)
            self.classes[canonical] = CodegenClass(
                name=canonical,
                struct_type=struct_type,
                field_indices={
                    field.name: index
                    for index, field in enumerate(declaration.fields)
                },
                field_types=[field.var_type for field in declaration.fields],
                traits=traits,
                has_custom_clone=has_custom_clone,
                has_custom_drop=has_custom_drop,
                alive_index=alive_index,
            )
            building.remove(canonical)

        for canonical in list(class_decls):
            ensure_class(canonical)

        for unit in units:
            for item in unit.program.items:
                if isinstance(item, Function) and not item.type_params:
                    ftype = ir.FunctionType(
                        self._ir_type(item.return_type),
                        [self._param_ir_type(param.var_type) for param in item.params],
                    )
                    name = self._function_name(unit, item.name)
                    func = ir.Function(self.module, ftype, name=name)
                    self.functions[name] = func
                    function_decls[id(item)] = func

        for instance in compilation.generic_instances:
            function = instance.function
            ftype = ir.FunctionType(
                self._ir_type(function.return_type),
                [
                    self._param_ir_type(param.var_type)
                    for param in function.params
                ],
            )
            func = ir.Function(
                self.module, ftype, name=instance.codegen_name
            )
            self.functions[instance.codegen_name] = func
            function_decls[id(function)] = func

        for canonical, declaration in class_decls.items():
            struct_ptr = ir.PointerType(self.classes[canonical].struct_type)
            for method in declaration.methods:
                if method.type_params:
                    continue
                ftype = ir.FunctionType(
                    self._ir_type(method.return_type),
                    [struct_ptr]
                    + [
                        self._param_ir_type(param.var_type)
                        for param in method.params
                    ],
                )
                func = ir.Function(
                    self.module, ftype, name=f"{canonical}.{method.name}"
                )
                self.methods[(canonical, method.name)] = func
                method_decls[id(method)] = func

        for instance in compilation.generic_method_instances:
            method = instance.method
            struct_ptr = ir.PointerType(
                self.classes[instance.class_name].struct_type
            )
            ftype = ir.FunctionType(
                self._ir_type(method.return_type),
                [struct_ptr]
                + [
                    self._param_ir_type(param.var_type)
                    for param in method.params
                ],
            )
            func = ir.Function(
                self.module,
                ftype,
                name=f"{instance.class_name}.{method.name}",
            )
            self.methods[(instance.class_name, method.name)] = func
            method_decls[id(method)] = func

        for unit in units:
            for item in unit.program.items:
                if isinstance(item, Function) and not item.type_params:
                    self._emit_function(item, function_decls[id(item)])

        for instance in compilation.generic_instances:
            self._emit_function(
                instance.function, function_decls[id(instance.function)]
            )

        for canonical, declaration in class_decls.items():
            for method in declaration.methods:
                if method.type_params:
                    continue
                self._emit_method(
                    canonical, method, method_decls[id(method)]
                )

        for instance in compilation.generic_method_instances:
            self._emit_method(
                instance.class_name,
                instance.method,
                method_decls[id(instance.method)],
            )

        return str(self.module)

    def _emit_function(self, function: Function, func: ir.Function) -> None:
        self.current_class_name = None
        self.current_this = None
        self.loop_stack = []
        self.cleanup_groups = []
        self._owned_temps = []

        # "entry" holds only stack slots; the code starts in "body".
        self.slot_builder = ir.IRBuilder(func.append_basic_block("entry"))
        start = func.append_basic_block("body")
        self.builder = ir.IRBuilder(start)

        scope: dict[str, VarSlot] = {}
        self.cleanup_groups.append([])
        self._declare_params(scope, function.params, func.args)
        if not self._emit_block(function.body, scope):
            if function.return_type is Type.VOID:
                if not self.builder.block.is_terminated:
                    self._emit_drops_to_depth(0)
                    self.builder.ret_void()
            else:
                raise RuntimeError(
                    f"internal compiler error: '{function.name}' has no return on all paths"
                )

        self.slot_builder.branch(start)
        self.cleanup_groups = []

    def _emit_method(
        self, canonical_class: str, method: MethodDecl, func: ir.Function
    ) -> None:
        self.current_class_name = canonical_class
        self.current_this = func.args[0]
        self.loop_stack = []
        self.cleanup_groups = []
        self._owned_temps = []

        self.slot_builder = ir.IRBuilder(func.append_basic_block("entry"))
        start = func.append_basic_block("body")
        self.builder = ir.IRBuilder(start)

        scope: dict[str, VarSlot] = {}
        self.cleanup_groups.append([])
        self._declare_params(scope, method.params, func.args[1:])
        if not self._emit_block(method.body, scope):
            if method.return_type is Type.VOID:
                if not self.builder.block.is_terminated:
                    self._emit_drops_to_depth(0)
                    self.builder.ret_void()
            else:
                raise RuntimeError(
                    f"internal compiler error: '{canonical_class}.{method.name}' "
                    "has no return on all paths"
                )

        self.slot_builder.branch(start)
        self.current_class_name = None
        self.current_this = None
        self.loop_stack = []
        self.cleanup_groups = []

    def _declare_params(
        self,
        scope: dict[str, VarSlot],
        params: Sequence,
        args: Sequence[ir.Value],
    ) -> None:
        group = self.cleanup_groups[-1]
        for param, arg in zip(params, args):
            if isinstance(param.var_type, RefType):
                target = param.var_type.target
                if isinstance(target, ArrayType) and target.length is None:
                    fat_type = self._array_ref_struct_type(target)
                    storage = self.slot_builder.alloca(fat_type, name=param.name)
                    self.builder.store(arg, storage)
                    scope[param.name] = VarSlot(storage, fat_type, False, target)
                else:
                    target_type = self._ir_type(target)
                    self._declare_ref(
                        scope,
                        param.name,
                        target_type,
                        arg,
                        target,
                    )
            else:
                llvm_type = self._ir_type(param.var_type)
                slot = self._declare(
                    scope, param.name, llvm_type, arg, param.var_type
                )
                if self._is_owning_type(param.var_type):
                    group.append((slot, param.var_type))

    @staticmethod
    def _is_sequence_type(lang_type: LangType) -> bool:
        return isinstance(lang_type, (ListType, StackType, QueueType))

    @staticmethod
    def _sequence_element(lang_type: LangType) -> LangType:
        return lang_type.element  # type: ignore[union-attr]

    @staticmethod
    def _is_map_like_type(lang_type: LangType) -> bool:
        return isinstance(lang_type, (MapType, ObjectType, SetType))

    @staticmethod
    def _map_key_value_types(lang_type: LangType) -> tuple[LangType, LangType]:
        if isinstance(lang_type, MapType):
            return lang_type.key, lang_type.value_type
        if isinstance(lang_type, ObjectType):
            return Type.STRING, lang_type.value_type
        if isinstance(lang_type, SetType):
            return lang_type.element, Type.BOOL
        raise RuntimeError(
            f"internal compiler error: {lang_type} is not map-like"
        )

    def _map_entry_ir_type(self, lang_type: LangType) -> ir.LiteralStructType:
        key_type, value_type = self._map_key_value_types(lang_type)
        return ir.LiteralStructType(
            [self._ir_type(key_type), self._ir_type(value_type), I8]
        )

    def _ir_type(self, lang_type: LangType) -> ir.Type:
        if isinstance(lang_type, ArrayType):
            if lang_type.length is None:
                raise RuntimeError("internal compiler error: unsized array type")
            return ir.ArrayType(self._ir_type(lang_type.element), lang_type.length)
        if self._is_sequence_type(lang_type):
            return ir.LiteralStructType(
                [
                    ir.PointerType(self._ir_type(self._sequence_element(lang_type))),
                    I32,
                    I32,
                ]
            )
        if self._is_map_like_type(lang_type):
            entry_type = self._map_entry_ir_type(lang_type)
            return ir.LiteralStructType(
                [ir.PointerType(entry_type), I32, I32, I32]
            )
        if isinstance(lang_type, ClassType):
            return self.classes[lang_type.name].struct_type
        if isinstance(lang_type, RefType):
            target = lang_type.target
            if isinstance(target, ArrayType) and target.length is None:
                return self._array_ref_struct_type(target)
            return ir.PointerType(self._ir_type(target))
        return IR_TYPES[lang_type]

    def _array_ref_struct_type(self, array_type: ArrayType) -> ir.LiteralStructType:
        return ir.LiteralStructType(
            [ir.PointerType(self._ir_type(array_type.element)), I32]
        )

    def _param_ir_type(self, lang_type: LangType) -> ir.Type:
        if isinstance(lang_type, RefType):
            target = lang_type.target
            if isinstance(target, ArrayType) and target.length is None:
                return self._array_ref_struct_type(target)
            return ir.PointerType(self._ir_type(target))
        return self._ir_type(lang_type)

    def _array_parts(
        self, scope: dict[str, VarSlot], name: str, known_length: int | None
    ) -> tuple[ir.Value, ir.Value]:
        """Return (element pointer, runtime length i32) for an array or list."""
        slot = scope.get(name)
        if slot is None:
            raise RuntimeError(f"internal compiler error: no array '{name}'")
        lang_type = slot.lang_type
        if isinstance(lang_type, (ListType, StackType, QueueType)):
            base = self._local_slot(scope, name)
            data_ptr = self.builder.gep(
                base, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            length_ptr = self.builder.gep(
                base, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            return self.builder.load(data_ptr), self.builder.load(length_ptr)
        if isinstance(lang_type, ArrayType) and lang_type.length is None:
            fat = self.builder.load(slot.storage)
            data = self.builder.extract_value(fat, 0)
            length = self.builder.extract_value(fat, 1)
            return data, length
        base = self._local_slot(scope, name)
        data = self.builder.gep(
            base, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        length_value = known_length
        if length_value is None and isinstance(lang_type, ArrayType):
            length_value = lang_type.length
        if length_value is None:
            raise RuntimeError("internal compiler error: missing array length")
        return data, ir.Constant(I32, length_value)

    def _simple_receiver(
        self, scope: dict[str, VarSlot], name: str
    ) -> tuple[ir.Value, LangType]:
        slot = scope.get(name)
        if slot is not None:
            if slot.lang_type is None:
                raise RuntimeError(
                    "internal compiler error: receiver has no type"
                )
            return self._local_slot(scope, name), slot.lang_type
        if self.current_class_name is not None and self.current_this is not None:
            info = self.classes[self.current_class_name]
            index = info.field_indices.get(name)
            if index is not None:
                pointer = self.builder.gep(
                    self.current_this,
                    [ir.Constant(I32, 0), ir.Constant(I32, index)],
                )
                return pointer, info.field_types[index]
        raise RuntimeError(f"internal compiler error: no receiver '{name}'")

    def _is_lvalue_expression(self, expression: Expr) -> bool:
        if isinstance(expression, (Call, MemberCall)):
            return isinstance(expression.returned_ref_type, RefType)
        if isinstance(expression, Variable):
            return True
        if isinstance(expression, Index):
            if expression.receiver is None:
                return True
            return self._is_lvalue_expression(expression.receiver)
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.list_length
                or expression.array_length is not None
            ):
                return False
            if expression.receiver is not None:
                return self._is_lvalue_expression(expression.receiver)
            return True
        return False

    def _emit_object_property_pointer(
        self,
        object_ptr: ir.Value,
        object_type: ObjectType,
        key_value: ir.Value,
        line: int,
        message: str,
    ) -> ir.Value:
        found, entry_ptr = self._emit_map_find(
            object_ptr, key_value, object_type
        )
        not_found = self.builder.xor(found, ir.Constant(BOOL, 1))
        with self.builder.if_then(not_found, likely=False):
            self._emit_runtime_error(message)
        return self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )

    def _sequence_parts_from_pointer(
        self, pointer: ir.Value, lang_type: LangType
    ) -> tuple[ir.Value, ir.Value]:
        if isinstance(lang_type, ArrayType):
            if lang_type.length is None:
                fat = self.builder.load(pointer)
                data = self.builder.extract_value(fat, 0)
                length = self.builder.extract_value(fat, 1)
                return data, length
            data = self.builder.gep(
                pointer, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            return data, ir.Constant(I32, lang_type.length)
        if self._is_sequence_type(lang_type):
            data_ptr = self.builder.gep(
                pointer, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            length_ptr = self.builder.gep(
                pointer, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            return self.builder.load(data_ptr), self.builder.load(length_ptr)
        raise RuntimeError(
            f"internal compiler error: non-sequence type {lang_type}"
        )

    def _emit_lvalue_pointer(
        self, expression: Expr, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if isinstance(expression, (Call, MemberCall)) and isinstance(
            expression.returned_ref_type, RefType
        ):
            raw = self._emit_ref_call_value(expression, scope)
            target = expression.returned_ref_type.target
            if isinstance(target, ArrayType) and target.length is None:
                fat_type = self._array_ref_struct_type(target)
                temp = self.slot_builder.alloca(fat_type, name="ref.array.temp")
                self.builder.store(raw, temp)
                return temp
            return raw
        if isinstance(expression, Variable):
            return self._variable_slot(scope, expression.name)
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.list_length
                or expression.array_length is not None
            ):
                raise RuntimeError(
                    "internal compiler error: member is not an lvalue"
                )
            if expression.receiver is None:
                base, base_type = self._simple_receiver(
                    scope, expression.object
                )
            else:
                base = self._emit_lvalue_pointer(expression.receiver, scope)
                base_type = expression.receiver.ty
                if base_type is None:
                    raise RuntimeError(
                        "internal compiler error: receiver has no type"
                    )
            if expression.object_property:
                if not isinstance(base_type, ObjectType):
                    raise RuntimeError(
                        "internal compiler error: object property on non-object"
                    )
                key_ptr = self._string_ptr(expression.member)
                return self._emit_object_property_pointer(
                    base,
                    base_type,
                    key_ptr,
                    expression.line,
                    f"runtime error: line {expression.line}: object has no "
                    f"property '{expression.member}'\n",
                )
            if expression.class_name is None or expression.field_index < 0:
                raise RuntimeError(
                    "internal compiler error: member is not an lvalue"
                )
            return self.builder.gep(
                base,
                [ir.Constant(I32, 0), ir.Constant(I32, expression.field_index)],
            )
        if isinstance(expression, Index):
            if expression.receiver is None:
                slot = scope.get(expression.array)
                if slot is None:
                    base, base_type = self._simple_receiver(
                        scope, expression.array
                    )
                else:
                    base_type = slot.lang_type
                    if base_type is None:
                        raise RuntimeError(
                            "internal compiler error: index receiver type"
                        )
                    if isinstance(base_type, ObjectType):
                        key, mark = self._emit_read_borrowed(
                            expression.index, scope
                        )
                        base = self._local_slot(scope, expression.array)
                        pointer = self._emit_object_property_pointer(
                            base,
                            base_type,
                            key,
                            expression.line,
                            f"runtime error: line {expression.line}: object "
                            "has no matching property\n",
                        )
                        self._release_temps(mark)
                        return pointer
                    data, length = self._array_parts(
                        scope, expression.array, expression.array_length
                    )
                    index = self._emit_expr(expression.index, scope)
                    self._emit_bounds_check(
                        index,
                        length,
                        expression.line,
                        self._index_kind(scope, expression.array),
                    )
                    return self.builder.gep(data, [index])
                if isinstance(base_type, ObjectType):
                    key, mark = self._emit_read_borrowed(
                        expression.index, scope
                    )
                    pointer = self._emit_object_property_pointer(
                        base,
                        base_type,
                        key,
                        expression.line,
                        f"runtime error: line {expression.line}: object has "
                        "no matching property\n",
                    )
                    self._release_temps(mark)
                    return pointer
                data, length = self._sequence_parts_from_pointer(
                    base, base_type
                )
                index = self._emit_expr(expression.index, scope)
                self._emit_bounds_check(
                    index,
                    length,
                    expression.line,
                    "list" if isinstance(base_type, ListType) else "array",
                )
                return self.builder.gep(data, [index])
            receiver_type = expression.receiver.ty
            if receiver_type is None:
                raise RuntimeError(
                    "internal compiler error: receiver has no type"
                )
            if isinstance(receiver_type, ObjectType):
                base = self._emit_lvalue_pointer(expression.receiver, scope)
                key, mark = self._emit_read_borrowed(expression.index, scope)
                pointer = self._emit_object_property_pointer(
                    base,
                    receiver_type,
                    key,
                    expression.line,
                    f"runtime error: line {expression.line}: object has no "
                    "matching property\n",
                )
                self._release_temps(mark)
                return pointer
            base = self._emit_lvalue_pointer(expression.receiver, scope)
            data, length = self._sequence_parts_from_pointer(
                base, receiver_type
            )
            index = self._emit_expr(expression.index, scope)
            self._emit_bounds_check(
                index,
                length,
                expression.line,
                "list" if isinstance(receiver_type, ListType) else "array",
            )
            return self.builder.gep(data, [index])
        raise RuntimeError("internal compiler error: expression is not an lvalue")

    def _is_copy_type(self, lang_type: LangType) -> bool:
        if isinstance(lang_type, Type):
            return lang_type in PRIMITIVE_COPY_TYPES
        if isinstance(lang_type, RefType):
            return False
        if isinstance(
            lang_type,
            (ListType, MapType, SetType, StackType, QueueType, ObjectType),
        ):
            return False
        if isinstance(lang_type, ArrayType):
            return self._is_copy_type(lang_type.element)
        if isinstance(lang_type, ClassType):
            info = self.classes.get(lang_type.name)
            if info is None:
                return False
            if (
                info.has_custom_drop
                or info.has_custom_clone
                or "Drop" in info.traits
            ):
                return False
            return all(self._is_copy_type(field) for field in info.field_types)
        return False

    def _is_owning_type(self, lang_type: LangType) -> bool:
        return not isinstance(lang_type, RefType) and not self._is_copy_type(lang_type)

    def _addr_of(self, slot: VarSlot) -> ir.Value:
        if slot.is_ref:
            return self.builder.load(slot.storage)
        return slot.storage

    def _load_slot(self, slot: VarSlot) -> ir.Value:
        return self.builder.load(self._addr_of(slot))

    def _store_slot(self, slot: VarSlot, value: ir.Value) -> None:
        self.builder.store(value, self._addr_of(slot))

    def _zero_value(self, llvm_type: ir.Type) -> ir.Value:
        if isinstance(llvm_type, ir.PointerType):
            return ir.Constant(llvm_type, None)
        if isinstance(llvm_type, ir.IntType):
            return ir.Constant(llvm_type, 0)
        if isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
            return ir.Constant(llvm_type, 0.0)
        if isinstance(llvm_type, ir.LiteralStructType):
            return ir.Constant(
                llvm_type, [self._zero_value(elem) for elem in llvm_type.elements]
            )
        if isinstance(llvm_type, ir.ArrayType):
            return ir.Constant(
                llvm_type, [self._zero_value(llvm_type.element)] * llvm_type.count
            )
        raise RuntimeError(f"internal compiler error: no zero for {llvm_type}")

    def _declare(
        self,
        scope: dict[str, VarSlot],
        name: str,
        llvm_type: ir.Type,
        value: ir.Value,
        lang_type: LangType | None = None,
    ) -> VarSlot:
        storage = self.slot_builder.alloca(llvm_type, name=name)
        self.builder.store(value, storage)
        slot = VarSlot(storage, llvm_type, False, lang_type)
        scope[name] = slot
        return slot

    def _declare_ref(
        self,
        scope: dict[str, VarSlot],
        name: str,
        value_type: ir.Type,
        pointer: ir.Value,
        target_type: LangType,
    ) -> None:
        storage = self.slot_builder.alloca(ir.PointerType(value_type), name=name)
        self.builder.store(pointer, storage)
        scope[name] = VarSlot(storage, value_type, True, target_type)

    def _local_slot(self, scope: dict[str, VarSlot], name: str) -> ir.Value:
        slot = scope.get(name)
        if slot is None:
            raise RuntimeError(
                f"internal compiler error: no local storage for '{name}'"
            )
        return self._addr_of(slot)

    def _variable_slot(self, scope: dict[str, VarSlot], name: str) -> ir.Value:
        slot = scope.get(name)
        if slot is not None:
            return self._addr_of(slot)
        if self.current_class_name is not None and self.current_this is not None:
            index = self.classes[self.current_class_name].field_indices.get(name)
            if index is not None:
                return self.builder.gep(
                    self.current_this,
                    [ir.Constant(I32, 0), ir.Constant(I32, index)],
                )
        raise RuntimeError(
            f"internal compiler error: no storage for '{name}'"
        )

    # ------------------------------------------------------------------
    # Runtime helpers and constants
    # ------------------------------------------------------------------

    def _extern(self, name: str, ftype: ir.FunctionType) -> ir.Function:
        function = self._externals.get(name)
        if function is None:
            function = ir.Function(self.module, ftype, name=name)
            self._externals[name] = function
        return function

    def _printf(self) -> ir.Function:
        return self._extern("printf", ir.FunctionType(I32, [I8PTR], var_arg=True))

    def _scanf(self) -> ir.Function:
        return self._extern("scanf", ir.FunctionType(I32, [I8PTR], var_arg=True))

    def _string_ptr(self, text: str) -> ir.Constant:
        cached = self._string_cache.get(text)
        if cached is not None:
            return cached

        data = list(text.encode("utf-8")) + [0]
        array_type = ir.ArrayType(I8, len(data))
        name = f".str.{len(self._string_cache)}"
        global_value = ir.GlobalVariable(self.module, array_type, name=name)
        global_value.global_constant = True
        global_value.linkage = "private"
        global_value.initializer = ir.Constant(
            array_type, [ir.Constant(I8, byte) for byte in data]
        )
        pointer = global_value.gep(
            [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        self._string_cache[text] = pointer
        return pointer

    def _constant(
        self, var_type: LangType, value: int | float | bool | str
    ) -> ir.Constant:
        if var_type is Type.STRING:
            return self._string_ptr(str(value))
        if not isinstance(var_type, Type) or var_type is Type.VOID:
            raise RuntimeError(
                f"internal compiler error: constant of non-scalar type {var_type}"
            )
        ir_type = IR_TYPES[var_type]
        if var_type is Type.BOOL:
            return ir.Constant(ir_type, 1 if value else 0)
        if var_type in INTEGER_TYPES:
            return ir.Constant(ir_type, wrap_int(int(value), var_type))
        return ir.Constant(ir_type, float(value))

    def _emit_trap(self) -> None:
        trap = self.module.declare_intrinsic(
            "llvm.trap", fnty=ir.FunctionType(ir.VoidType(), [])
        )
        self.builder.call(trap, [])
        self.builder.unreachable()

    def _emit_runtime_error(self, message: str) -> None:
        message_ptr = self._string_ptr(message)
        write = self._extern(
            "write", ir.FunctionType(I64, [I32, I8PTR, I64])
        )
        exit_function = self._extern("exit", ir.FunctionType(ir.VoidType(), [I32]))
        self.builder.call(
            write,
            [
                ir.Constant(I32, 2),
                message_ptr,
                ir.Constant(I64, len(message.encode("utf-8"))),
            ],
        )
        self.builder.call(exit_function, [ir.Constant(I32, 1)])
        self.builder.unreachable()

    def _emit_alloc(self, size: ir.Value, error_message: str) -> ir.Value:
        malloc = self._extern("malloc", ir.FunctionType(I8PTR, [I64]))
        pointer = self.builder.call(malloc, [size])
        failed = self.builder.icmp_signed(
            "==", pointer, ir.Constant(I8PTR, None)
        )
        with self.builder.if_then(failed, likely=False):
            self._emit_runtime_error(error_message)
        return pointer

    def _emit_memcpy(self, destination: ir.Value, source: ir.Value, size: ir.Value) -> None:
        memcpy = self._extern(
            "memcpy", ir.FunctionType(I8PTR, [I8PTR, I8PTR, I64])
        )
        self.builder.call(memcpy, [destination, source, size])

    def _emit_bounds_check(
        self,
        index: ir.Value,
        length: int | ir.Value | None,
        line: int,
        kind: str = "array",
    ) -> None:
        if length is None:
            raise RuntimeError("internal compiler error: missing array length")
        if isinstance(length, int):
            length_value: ir.Value = ir.Constant(I32, length)
        else:
            length_value = length
        too_low = self.builder.icmp_signed("<", index, ir.Constant(I32, 0))
        too_high = self.builder.icmp_signed(">=", index, length_value)
        out_of_bounds = self.builder.or_(too_low, too_high)
        with self.builder.if_then(out_of_bounds, likely=False):
            self._emit_runtime_error(
                f"runtime error: line {line}: {kind} index out of bounds\n"
            )

    def _index_kind(self, scope: dict[str, VarSlot], name: str) -> str:
        slot = scope.get(name)
        if slot is not None and isinstance(slot.lang_type, ListType):
            return "list"
        return "array"

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Ownership: cleanup groups, drops, and temporaries
    # ------------------------------------------------------------------

    def _emit_free_value(self, pointer: ir.Value) -> None:
        free = self._extern("free", ir.FunctionType(ir.VoidType(), [I8PTR]))
        if pointer.type != I8PTR:
            pointer = self.builder.bitcast(pointer, I8PTR)
        self.builder.call(free, [pointer])

    def _emit_drop_list_elements(
        self, data: ir.Value, length: ir.Value, element_type: LangType
    ) -> None:
        if not self._is_owning_type(element_type):
            return
        index_slot = self.slot_builder.alloca(I32, name="list.drop.index")
        self.builder.store(ir.Constant(I32, 0), index_slot)
        test = self.builder.append_basic_block("list.drop.test")
        body = self.builder.append_basic_block("list.drop.body")
        end = self.builder.append_basic_block("list.drop.end")
        self.builder.branch(test)
        self.builder.position_at_end(test)
        index = self.builder.load(index_slot)
        condition = self.builder.icmp_signed("<", index, length)
        self.builder.cbranch(condition, body, end)
        self.builder.position_at_end(body)
        element_ptr = self.builder.gep(data, [index])
        self._emit_drop_address(element_ptr, element_type)
        next_index = self.builder.add(index, ir.Constant(I32, 1))
        self.builder.store(next_index, index_slot)
        self.builder.branch(test)
        self.builder.position_at_end(end)

    def _emit_drop_map_entries(
        self, entries: ir.Value, capacity: ir.Value, map_type: LangType
    ) -> None:
        key_type, value_type = self._map_key_value_types(map_type)
        if not (
            self._is_owning_type(key_type) or self._is_owning_type(value_type)
        ):
            return
        index_slot = self.slot_builder.alloca(I32, name="map.drop.index")
        self.builder.store(ir.Constant(I32, 0), index_slot)
        test = self.builder.append_basic_block("map.drop.test")
        body = self.builder.append_basic_block("map.drop.body")
        end = self.builder.append_basic_block("map.drop.end")
        self.builder.branch(test)
        self.builder.position_at_end(test)
        index = self.builder.load(index_slot)
        condition = self.builder.icmp_signed("<", index, capacity)
        self.builder.cbranch(condition, body, end)
        self.builder.position_at_end(body)
        entry_ptr = self.builder.gep(
            entries, [index]
        )
        state_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        state = self.builder.load(state_ptr)
        occupied = self.builder.icmp_signed("==", state, ir.Constant(I8, 1))
        with self.builder.if_then(occupied, likely=False):
            if self._is_owning_type(key_type):
                key_ptr = self.builder.gep(
                    entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
                )
                self._emit_drop_address(key_ptr, key_type)
            if self._is_owning_type(value_type):
                value_ptr = self.builder.gep(
                    entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
                )
                self._emit_drop_address(value_ptr, value_type)
        next_index = self.builder.add(index, ir.Constant(I32, 1))
        self.builder.store(next_index, index_slot)
        self.builder.branch(test)
        self.builder.position_at_end(end)

    def _emit_drop_address(self, address: ir.Value, lang_type: LangType) -> None:
        if not self._is_owning_type(lang_type):
            return
        if lang_type is Type.STRING:
            pointer = self.builder.load(address)
            non_null = self.builder.icmp_signed(
                "!=", pointer, ir.Constant(I8PTR, None)
            )
            with self.builder.if_then(non_null, likely=False):
                self._emit_free_value(pointer)
            self.builder.store(ir.Constant(I8PTR, None), address)
            return
        if self._is_sequence_type(lang_type):
            data_ptr = self.builder.gep(
                address, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            length_ptr = self.builder.gep(
                address, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            data = self.builder.load(data_ptr)
            length = self.builder.load(length_ptr)
            self._emit_drop_list_elements(
                data, length, self._sequence_element(lang_type)
            )
            non_null = self.builder.icmp_signed(
                "!=", data, ir.Constant(data.type, None)
            )
            with self.builder.if_then(non_null, likely=False):
                self._emit_free_value(data)
            self.builder.store(self._zero_value(self._ir_type(lang_type)), address)
            return
        if self._is_map_like_type(lang_type):
            entries_ptr = self.builder.gep(
                address, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            capacity_ptr = self.builder.gep(
                address, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            entries = self.builder.load(entries_ptr)
            capacity = self.builder.load(capacity_ptr)
            self._emit_drop_map_entries(entries, capacity, lang_type)
            non_null = self.builder.icmp_signed(
                "!=", entries, ir.Constant(entries.type, None)
            )
            with self.builder.if_then(non_null, likely=False):
                self._emit_free_value(entries)
            self.builder.store(self._zero_value(self._ir_type(lang_type)), address)
            return
        if isinstance(lang_type, ArrayType):
            if not self._is_owning_type(lang_type.element):
                return
            for index in range(lang_type.length or 0):
                element_ptr = self.builder.gep(
                    address, [ir.Constant(I32, 0), ir.Constant(I32, index)]
                )
                self._emit_drop_address(element_ptr, lang_type.element)
            return
        if isinstance(lang_type, ClassType):
            info = self.classes[lang_type.name]
            if info.has_custom_drop and info.alive_index is not None:
                alive_ptr = self.builder.gep(
                    address,
                    [ir.Constant(I32, 0), ir.Constant(I32, info.alive_index)],
                )
                alive = self.builder.load(alive_ptr)
                live = self.builder.icmp_signed(
                    "!=", alive, ir.Constant(I8, 0)
                )
                with self.builder.if_then(live, likely=False):
                    self.builder.store(ir.Constant(I8, 0), alive_ptr)
                    func = self.methods[(info.name, "drop")]
                    self.builder.call(func, [address])
            for index, field_type in enumerate(info.field_types):
                if self._is_owning_type(field_type):
                    field_ptr = self.builder.gep(
                        address, [ir.Constant(I32, 0), ir.Constant(I32, index)]
                    )
                    self._emit_drop_address(field_ptr, field_type)
            return

    def _emit_drop_slot(self, slot: VarSlot, lang_type: LangType | None) -> None:
        if lang_type is None or not self._is_owning_type(lang_type):
            return
        if slot.is_ref:
            self._emit_drop_address(self._addr_of(slot), lang_type)
        else:
            self._emit_drop_address(slot.storage, lang_type)

    def _emit_drops_for_group(
        self, group: list[tuple[VarSlot, LangType | None]]
    ) -> None:
        for slot, lang_type in reversed(group):
            self._emit_drop_slot(slot, lang_type)

    def _emit_drops_to_depth(self, keep_depth: int) -> None:
        for group_index in range(len(self.cleanup_groups) - 1, keep_depth - 1, -1):
            self._emit_drops_for_group(self.cleanup_groups[group_index])

    def _release_temps(self, mark: int) -> None:
        while len(self._owned_temps) > mark:
            pointer = self._owned_temps.pop()
            self._emit_free_value(pointer)

    def _drop_owned_value(self, value: ir.Value, lang_type: LangType) -> None:
        if not self._is_owning_type(lang_type):
            return
        if lang_type is Type.STRING:
            self._emit_free_value(value)
            return
        temp = self.slot_builder.alloca(self._ir_type(lang_type), name="discard")
        self.builder.store(value, temp)
        self._emit_drop_address(temp, lang_type)

    def _target_lang_type(self, scope: dict[str, VarSlot], name: str) -> LangType:
        slot = scope.get(name)
        if slot is not None:
            if slot.lang_type is None:
                raise RuntimeError("internal compiler error: missing target type")
            return slot.lang_type
        if self.current_class_name is not None and self.current_this is not None:
            info = self.classes[self.current_class_name]
            index = info.field_indices.get(name)
            if index is not None:
                return info.field_types[index]
        raise RuntimeError(f"internal compiler error: no target type for '{name}'")

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _emit_block(self, body: Sequence[Stmt], outer: dict[str, VarSlot]) -> bool:
        """Emit a block in a child scope; return True if it always terminates."""
        scope = dict(outer)
        group: list[tuple[VarSlot, LangType | None]] = []
        self.cleanup_groups.append(group)
        try:
            for statement in body:
                if self.builder.block.is_terminated:
                    raise RuntimeError(
                        "internal compiler error: unreachable statement passed the type checker"
                    )
                self._emit_statement(statement, scope)
            if not self.builder.block.is_terminated:
                self._emit_drops_for_group(group)
        finally:
            self.cleanup_groups.pop()
        return self.builder.block.is_terminated

    def _emit_statement(self, statement: Stmt, scope: dict[str, VarSlot]) -> None:
        if isinstance(statement, ConstDecl):
            # Compile-time constants generate no run-time storage or code.
            return

        if isinstance(statement, Return):
            if statement.value is None:
                self._emit_drops_to_depth(0)
                self.builder.ret_void()
                return
            if isinstance(statement.value.ty, RefType):
                value = self._emit_return_ref_value(
                    statement.value, scope
                )
            else:
                value = self._emit_expr(statement.value, scope)
            self._emit_drops_to_depth(0)
            self.builder.ret(value)
            return

        if isinstance(statement, Let):
            if isinstance(statement.var_type, RefType):
                target_type = statement.var_type.target
                if not isinstance(statement.value, Borrow):
                    raise RuntimeError(
                        "internal compiler error: reference without borrow"
                    )
                operand = statement.value.operand
                if isinstance(operand, (Call, MemberCall)) and isinstance(
                    operand.returned_ref_type, RefType
                ):
                    value = self._emit_ref_call_value(operand, scope)
                    if (
                        isinstance(target_type, ArrayType)
                        and target_type.length is None
                    ):
                        self._declare(
                            scope,
                            statement.name,
                            self._array_ref_struct_type(target_type),
                            value,
                            target_type,
                        )
                    else:
                        self._declare_ref(
                            scope,
                            statement.name,
                            self._ir_type(target_type),
                            value,
                            target_type,
                        )
                    return
                if (
                    isinstance(target_type, ArrayType)
                    and target_type.length is None
                ):
                    value = self._emit_borrow_argument(
                        statement.value, scope
                    )
                    self._declare(
                        scope,
                        statement.name,
                        self._array_ref_struct_type(target_type),
                        value,
                        target_type,
                    )
                else:
                    pointer = self._emit_borrow_argument(
                        statement.value, scope
                    )
                    self._declare_ref(
                        scope,
                        statement.name,
                        self._ir_type(target_type),
                        pointer,
                        target_type,
                    )
                return
            value = self._emit_expr(statement.value, scope)
            slot = self._declare(
                scope,
                statement.name,
                self._ir_type(statement.var_type),
                value,
                statement.var_type,
            )
            if self._is_owning_type(statement.var_type):
                self.cleanup_groups[-1].append((slot, statement.var_type))
            return

        if isinstance(statement, Assign):
            value = self._emit_expr(statement.value, scope)
            address = self._variable_slot(scope, statement.name)
            target_type = self._target_lang_type(scope, statement.name)
            self._emit_drop_address(address, target_type)
            self.builder.store(value, address)
            return

        if isinstance(statement, CompoundAssign):
            slot = self._variable_slot(scope, statement.name)
            left = self.builder.load(slot)
            right = self._emit_expr(statement.value, scope)
            result = self._emit_arithmetic(
                statement.op[0], left, right, statement.ty
            )
            self.builder.store(result, slot)
            return

        if isinstance(statement, IncDec):
            slot = self._variable_slot(scope, statement.name)
            left = self.builder.load(slot)
            target_type = statement.ty
            if not isinstance(target_type, Type):
                raise RuntimeError("internal compiler error: bad inc/dec type")
            ir_type = IR_TYPES[target_type]
            if target_type in INTEGER_TYPES:
                one = ir.Constant(ir_type, 1)
                result = (
                    self.builder.add(left, one)
                    if statement.op == "++"
                    else self.builder.sub(left, one)
                )
            else:
                one = ir.Constant(ir_type, 1.0)
                result = (
                    self.builder.fadd(left, one)
                    if statement.op == "++"
                    else self.builder.fsub(left, one)
                )
            self.builder.store(result, slot)
            return

        if isinstance(statement, FieldAssign):
            if statement.receiver is not None:
                value = self._emit_expr(statement.value, scope)
                if statement.object_property:
                    receiver_type = statement.receiver.ty
                    if not isinstance(receiver_type, ObjectType):
                        raise RuntimeError(
                            "internal compiler error: object assignment receiver"
                        )
                    base = self._emit_lvalue_pointer(statement.receiver, scope)
                    key_ptr = self._string_ptr(statement.field_name)
                    self._emit_map_set(
                        base,
                        key_ptr,
                        value,
                        receiver_type,
                        statement.line,
                        clone_key=True,
                    )
                    return
                base = self._emit_lvalue_pointer(statement.receiver, scope)
                pointer = self.builder.gep(
                    base,
                    [ir.Constant(I32, 0), ir.Constant(I32, statement.field_index)],
                )
                if statement.ty is not None:
                    self._emit_drop_address(pointer, statement.ty)
                self.builder.store(value, pointer)
                return
            if statement.object_property:
                value = self._emit_expr(statement.value, scope)
                receiver, receiver_type = self._simple_receiver(
                    scope, statement.object
                )
                if not isinstance(receiver_type, ObjectType):
                    raise RuntimeError(
                        "internal compiler error: object property assignment"
                    )
                key_ptr = self._string_ptr(statement.field_name)
                self._emit_map_set(
                    receiver,
                    key_ptr,
                    value,
                    receiver_type,
                    statement.line,
                    clone_key=True,
                )
                return
            value = self._emit_expr(statement.value, scope)
            receiver, _receiver_type = self._simple_receiver(
                scope, statement.object
            )
            pointer = self.builder.gep(
                receiver,
                [ir.Constant(I32, 0), ir.Constant(I32, statement.field_index)],
            )
            info = self.classes[statement.class_name]  # type: ignore[index]
            self._emit_drop_address(pointer, info.field_types[statement.field_index])
            self.builder.store(value, pointer)
            return

        if isinstance(statement, IndexAssign):
            if statement.receiver is not None:
                receiver_type = statement.receiver.ty
                if receiver_type is None:
                    raise RuntimeError(
                        "internal compiler error: index assignment receiver"
                    )
                if isinstance(receiver_type, ObjectType):
                    key, mark = self._emit_read_borrowed(
                        statement.index, scope
                    )
                    value = self._emit_expr(statement.value, scope)
                    base = self._emit_lvalue_pointer(
                        statement.receiver, scope
                    )
                    self._emit_map_set(
                        base,
                        key,
                        value,
                        receiver_type,
                        statement.line,
                        clone_key=True,
                    )
                    self._release_temps(mark)
                    return
                if not isinstance(receiver_type, (ArrayType, ListType)):
                    raise RuntimeError(
                        "internal compiler error: index assignment receiver"
                    )
                value = self._emit_expr(statement.value, scope)
                base = self._emit_lvalue_pointer(statement.receiver, scope)
                data, length = self._sequence_parts_from_pointer(
                    base, receiver_type
                )
                index = self._emit_expr(statement.index, scope)
                self._emit_bounds_check(
                    index,
                    length,
                    statement.line,
                    "list"
                    if isinstance(receiver_type, ListType)
                    else "array",
                )
                pointer = self.builder.gep(data, [index])
                if statement.ty is not None:
                    self._emit_drop_address(pointer, statement.ty)
                self.builder.store(value, pointer)
                return
            slot = scope.get(statement.array)
            if slot is None or isinstance(slot.lang_type, ObjectType):
                if slot is None:
                    receiver, receiver_type = self._simple_receiver(
                        scope, statement.array
                    )
                else:
                    receiver_type = slot.lang_type
                    receiver = self._local_slot(scope, statement.array)
                if isinstance(receiver_type, ObjectType):
                    key, mark = self._emit_read_borrowed(
                        statement.index, scope
                    )
                    value = self._emit_expr(statement.value, scope)
                    self._emit_map_set(
                        receiver,
                        key,
                        value,
                        receiver_type,
                        statement.line,
                        clone_key=True,
                    )
                    self._release_temps(mark)
                    return
                value = self._emit_expr(statement.value, scope)
                data, length = self._sequence_parts_from_pointer(
                    receiver, receiver_type
                )
                index = self._emit_expr(statement.index, scope)
                self._emit_bounds_check(
                    index,
                    length,
                    statement.line,
                    "list"
                    if isinstance(receiver_type, ListType)
                    else "array",
                )
                pointer = self.builder.gep(data, [index])
                if statement.ty is not None:
                    self._emit_drop_address(pointer, statement.ty)
                self.builder.store(value, pointer)
                return
            value = self._emit_expr(statement.value, scope)
            data, length = self._array_parts(
                scope, statement.array, statement.array_length
            )
            index = self._emit_expr(statement.index, scope)
            self._emit_bounds_check(
                index,
                length,
                statement.line,
                self._index_kind(scope, statement.array),
            )
            pointer = self.builder.gep(data, [index])
            if statement.ty is not None:
                self._emit_drop_address(pointer, statement.ty)
            self.builder.store(value, pointer)
            return

        if isinstance(statement, ExprStmt):
            expression = statement.expression
            if (
                isinstance(expression, MemberCall)
                and expression.builtin_call == "io.print"
            ):
                self._emit_print_call(expression.args, scope)
            else:
                value = self._emit_expr(expression, scope)
                if (
                    expression.ty is not None
                    and expression.ty is not Type.VOID
                    and isinstance(expression, (Call, MemberCall))
                ):
                    self._drop_owned_value(value, expression.ty)
            return

        if isinstance(statement, Break):
            if not self.loop_stack:
                raise RuntimeError("internal compiler error: break outside loop")
            loop = self.loop_stack[-1]
            self._emit_drops_to_depth(loop.break_keep_depth)
            self.builder.branch(loop.break_block)
            return

        if isinstance(statement, Continue):
            if not self.loop_stack:
                raise RuntimeError("internal compiler error: continue outside loop")
            loop = self.loop_stack[-1]
            self._emit_drops_to_depth(loop.continue_keep_depth)
            self.builder.branch(loop.continue_block)
            return

        if isinstance(statement, If):
            self._emit_if(statement, scope)
            return

        if isinstance(statement, While):
            self._emit_while(statement, scope)
            return

        if isinstance(statement, ForOf):
            self._emit_for_of(statement, scope)
            return

        if isinstance(statement, For):
            self._emit_for(statement, scope)
            return

        raise AssertionError(f"unknown statement node: {statement!r}")

    def _emit_if(self, statement: If, scope: dict[str, VarSlot]) -> None:
        condition = self._emit_expr(statement.condition, scope)
        then_block = self.builder.append_basic_block("then")
        else_block = self.builder.append_basic_block("else")
        self.builder.cbranch(condition, then_block, else_block)

        open_ends: list[ir.Block] = []
        for start, body in (
            (then_block, statement.then_body),
            (else_block, statement.else_body),
        ):
            self.builder.position_at_end(start)
            self._emit_block(body, scope)
            if not self.builder.block.is_terminated:
                open_ends.append(self.builder.block)

        if open_ends:
            end = self.builder.append_basic_block("endif")
            for block in open_ends:
                self.builder.position_at_end(block)
                self.builder.branch(end)
            self.builder.position_at_end(end)

    def _emit_while(self, statement: While, scope: dict[str, VarSlot]) -> None:
        test = self.builder.append_basic_block("test")
        loop = self.builder.append_basic_block("loop")
        end = self.builder.append_basic_block("endwhile")

        self.builder.branch(test)
        self.builder.position_at_end(test)
        self.builder.cbranch(self._emit_expr(statement.condition, scope), loop, end)

        keep_depth = len(self.cleanup_groups)
        self.builder.position_at_end(loop)
        self.loop_stack.append(LoopTargets(end, test, keep_depth, keep_depth))
        try:
            self._emit_block(statement.body, scope)
        finally:
            self.loop_stack.pop()
        if not self.builder.block.is_terminated:
            self.builder.branch(test)

        self.builder.position_at_end(end)

    def _emit_for(self, statement: For, scope: dict[str, VarSlot]) -> None:
        for_scope = dict(scope)
        init_keep_depth = len(self.cleanup_groups)
        self.cleanup_groups.append([])
        if statement.init is not None:
            self._emit_statement(statement.init, for_scope)

        test = self.builder.append_basic_block("for.test")
        body = self.builder.append_basic_block("for.body")
        step = self.builder.append_basic_block("for.step")
        end = self.builder.append_basic_block("for.end")

        self.builder.branch(test)
        self.builder.position_at_end(test)
        if statement.condition is not None:
            self.builder.cbranch(
                self._emit_expr(statement.condition, for_scope), body, end
            )
        else:
            self.builder.branch(body)

        continue_keep_depth = len(self.cleanup_groups)
        self.builder.position_at_end(body)
        self.loop_stack.append(
            LoopTargets(end, step, init_keep_depth, continue_keep_depth)
        )
        try:
            self._emit_block(statement.body, for_scope)
        finally:
            self.loop_stack.pop()
        if not self.builder.block.is_terminated:
            self.builder.branch(step)

        self.builder.position_at_end(step)
        if statement.step is not None:
            self._emit_statement(statement.step, for_scope)
        self.builder.branch(test)

        self.builder.position_at_end(end)
        self._emit_drops_for_group(self.cleanup_groups[-1])
        self.cleanup_groups.pop()

    # ------------------------------------------------------------------
    # Strings, cloning, borrows, and read-only temporaries
    # ------------------------------------------------------------------

    def _emit_owned_string_literal(self, text: str, line: int) -> ir.Value:
        static_ptr = self._string_ptr(text)
        size = len(text.encode("utf-8")) + 1
        pointer = self._emit_alloc(
            ir.Constant(I64, size),
            f"runtime error: line {line}: out of memory while copying string\n",
        )
        self._emit_memcpy(pointer, static_ptr, ir.Constant(I64, size))
        return pointer

    def _emit_clone_string(self, source: ir.Value, line: int) -> ir.Value:
        strlen = self._extern("strlen", ir.FunctionType(I64, [I8PTR]))
        length = self.builder.call(strlen, [source])
        size = self.builder.add(length, ir.Constant(I64, 1))
        pointer = self._emit_alloc(
            size,
            f"runtime error: line {line}: out of memory while cloning string\n",
        )
        self._emit_memcpy(pointer, source, size)
        return pointer

    def _emit_string_read(
        self, expression: Expr, scope: dict[str, VarSlot]
    ) -> ir.Value:
        """Evaluate a string in a borrowing context without moving/freeing it.

        Newly produced owned strings (calls/clone) are recorded for later
        cleanup via ``_release_temps``.
        """
        if isinstance(expression, StringLiteral):
            return self._string_ptr(expression.value)
        if isinstance(expression, (Call, MemberCall)) and isinstance(
            expression.returned_ref_type, RefType
        ):
            raw = self._emit_ref_call_value(expression, scope)
            if isinstance(expression.returned_ref_type.target, ArrayType):
                raise RuntimeError(
                    "internal compiler error: string read from array ref"
                )
            return self.builder.load(raw)
        if isinstance(expression, Variable):
            if expression.const_value is not None:
                return self._string_ptr(str(expression.const_value))
            address = self._variable_slot(scope, expression.name)
            return self.builder.load(address)
        if isinstance(expression, MemberAccess):
            if expression.namespace_constant:
                return self._string_ptr(str(expression.const_value))
            if expression.object_property:
                value = self._emit_expr(expression, scope)
                self._owned_temps.append(value)
                return value
            if expression.receiver is not None:
                if self._is_lvalue_expression(expression.receiver):
                    pointer = self._emit_lvalue_pointer(expression, scope)
                    return self.builder.load(pointer)
                value = self._emit_expr(expression, scope)
                self._owned_temps.append(value)
                return value
            receiver, _base_type = self._simple_receiver(
                scope, expression.object
            )
            pointer = self.builder.gep(
                receiver,
                [ir.Constant(I32, 0), ir.Constant(I32, expression.field_index)],
            )
            return self.builder.load(pointer)
        if isinstance(expression, Index):
            if expression.receiver is not None:
                receiver_type = expression.receiver.ty
                if isinstance(receiver_type, ObjectType):
                    value = self._emit_expr(expression, scope)
                    self._owned_temps.append(value)
                    return value
                if self._is_lvalue_expression(expression.receiver):
                    pointer = self._emit_lvalue_pointer(expression, scope)
                    return self.builder.load(pointer)
                value = self._emit_expr(expression, scope)
                self._owned_temps.append(value)
                return value
            slot = scope.get(expression.array)
            if slot is not None and isinstance(slot.lang_type, ObjectType):
                value = self._emit_expr(expression, scope)
                self._owned_temps.append(value)
                return value
            if slot is None:
                _base, base_type = self._simple_receiver(
                    scope, expression.array
                )
                if isinstance(base_type, ObjectType):
                    value = self._emit_expr(expression, scope)
                    self._owned_temps.append(value)
                    return value
                pointer = self._emit_lvalue_pointer(expression, scope)
                return self.builder.load(pointer)
            data, length = self._array_parts(
                scope, expression.array, expression.array_length
            )
            index = self._emit_expr(expression.index, scope)
            self._emit_bounds_check(
                index,
                length,
                expression.line,
                self._index_kind(scope, expression.array),
            )
            pointer = self.builder.gep(data, [index])
            return self.builder.load(pointer)
        value = self._emit_expr(expression, scope)
        self._owned_temps.append(value)
        return value

    def _emit_read_expr(self, expression: Expr, scope: dict[str, VarSlot]) -> ir.Value:
        if expression.ty is Type.STRING:
            return self._emit_string_read(expression, scope)
        return self._emit_expr(expression, scope)

    def _emit_place_pointer(
        self, expression: Expr, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if isinstance(expression, (Call, MemberCall)) and isinstance(
            expression.returned_ref_type, RefType
        ):
            return self._emit_lvalue_pointer(expression, scope)
        if isinstance(expression, Variable):
            return self._variable_slot(scope, expression.name)
        if isinstance(expression, MemberAccess):
            if (
                expression.namespace_constant
                or expression.array_length is not None
                or expression.list_length
            ):
                raise RuntimeError("internal compiler error: borrowed non-place")
            return self._emit_lvalue_pointer(expression, scope)
        if isinstance(expression, Index):
            return self._emit_lvalue_pointer(expression, scope)
        raise RuntimeError("internal compiler error: expression is not a place")

    def _emit_return_ref_value(
        self, expression: Expr, scope: dict[str, VarSlot]
    ) -> ir.Value:
        ref_type = expression.ty
        if not isinstance(ref_type, RefType):
            raise RuntimeError(
                "internal compiler error: return ref without ref type"
            )
        target = ref_type.target
        if isinstance(expression, (Call, MemberCall)) and isinstance(
            expression.returned_ref_type, RefType
        ):
            return self._emit_ref_call_value(expression, scope)
        if isinstance(expression, Variable):
            slot = scope.get(expression.name)
            if (
                slot is not None
                and isinstance(target, ArrayType)
                and target.length is None
                and not slot.is_ref
                and isinstance(slot.lang_type, ArrayType)
                and slot.lang_type.length is None
            ):
                return self._load_slot(slot)
        return self._emit_lvalue_pointer(expression, scope)

    def _emit_borrow_pointer(
        self, operand: Expr, scope: dict[str, VarSlot]
    ) -> ir.Value:
        return self._emit_place_pointer(operand, scope)

    def _emit_borrow_argument(
        self, borrow: Borrow, scope: dict[str, VarSlot]
    ) -> ir.Value:
        expected = borrow.ty
        operand = borrow.operand
        if isinstance(operand, (Call, MemberCall)) and isinstance(
            operand.returned_ref_type, RefType
        ):
            return self._emit_ref_call_value(operand, scope)
        if (
            isinstance(expected, RefType)
            and isinstance(expected.target, ArrayType)
            and expected.target.length is None
        ):
            if isinstance(operand, Variable):
                slot = scope.get(operand.name)
                if (
                    slot is not None
                    and not slot.is_ref
                    and isinstance(slot.lang_type, ArrayType)
                    and slot.lang_type.length is None
                ):
                    return self._load_slot(slot)
            operand_type = operand.ty
            if not isinstance(operand_type, ArrayType) or operand_type.length is None:
                if isinstance(operand_type, ArrayType):
                    base = self._emit_place_pointer(operand, scope)
                    fat_type = self._array_ref_struct_type(expected.target)
                    fat = self.builder.load(base) if isinstance(base.type, ir.PointerType) and isinstance(base.type.pointee, ir.LiteralStructType) else None
                    if fat is not None:
                        return fat
                raise RuntimeError(
                    "internal compiler error: bad array borrow operand"
                )
            base = self._emit_place_pointer(operand, scope)
            data = self.builder.gep(
                base, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            fat_type = self._array_ref_struct_type(expected.target)
            result = self._zero_value(fat_type)
            result = self.builder.insert_value(result, data, 0)
            result = self.builder.insert_value(
                result, ir.Constant(I32, operand_type.length), 1
            )
            return result
        return self._emit_borrow_pointer(operand, scope)

    def _emit_call_args(
        self, args: Sequence[Expr], scope: dict[str, VarSlot]
    ) -> list[ir.Value]:
        values: list[ir.Value] = []
        for arg in args:
            if isinstance(arg, Borrow):
                values.append(self._emit_borrow_argument(arg, scope))
            else:
                values.append(self._emit_expr(arg, scope))
        return values

    def _llvm_type_size_i64(self, llvm_type: ir.Type) -> ir.Value:
        pointer = ir.Constant(ir.PointerType(llvm_type), None)
        end = self.builder.gep(pointer, [ir.Constant(I32, 1)])
        return self.builder.ptrtoint(end, I64)

    def _type_size_i64(self, lang_type: LangType) -> ir.Value:
        return self._llvm_type_size_i64(self._ir_type(lang_type))

    def _emit_memset_zero(self, pointer: ir.Value, size: ir.Value) -> None:
        memset = self._extern(
            "memset", ir.FunctionType(I8PTR, [I8PTR, I32, I64])
        )
        pointer_i8 = (
            pointer
            if pointer.type == I8PTR
            else self.builder.bitcast(pointer, I8PTR)
        )
        self.builder.call(memset, [pointer_i8, ir.Constant(I32, 0), size])

    def _emit_clone_value_from_address(
        self, address: ir.Value, lang_type: LangType, line: int
    ) -> ir.Value:
        if lang_type is Type.STRING:
            source = self.builder.load(address)
            return self._emit_clone_string(source, line)
        if isinstance(lang_type, ClassType):
            info = self.classes[lang_type.name]
            if info.has_custom_clone:
                func = self.methods[(info.name, "clone")]
                return self.builder.call(func, [address])
        if self._is_owning_type(lang_type):
            return self._emit_clone_address(address, lang_type, line)
        return self.builder.load(address)

    def _emit_clone_list(
        self, address: ir.Value, list_type: LangType, line: int
    ) -> ir.Value:
        list_ir = self._ir_type(list_type)
        result_slot = self.slot_builder.alloca(list_ir, name="list.clone")
        self.builder.store(self._zero_value(list_ir), result_slot)

        data_ptr = self.builder.gep(
            address, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        length_ptr = self.builder.gep(
            address, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        source_data = self.builder.load(data_ptr)
        length = self.builder.load(length_ptr)

        positive = self.builder.icmp_signed(">", length, ir.Constant(I32, 0))
        with self.builder.if_then(positive, likely=False):
            element_type = self._sequence_element(list_type)
            element_ptr_type = ir.PointerType(self._ir_type(element_type))
            element_size = self._type_size_i64(element_type)
            length64 = self.builder.zext(length, I64)
            size = self.builder.mul(length64, element_size)
            raw = self._emit_alloc(
                size,
                f"runtime error: line {line}: out of memory while cloning list\n",
            )
            new_data = (
                raw
                if raw.type == element_ptr_type
                else self.builder.bitcast(raw, element_ptr_type)
            )
            self.builder.store(
                new_data,
                self.builder.gep(
                    result_slot, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
                ),
            )
            self.builder.store(
                length,
                self.builder.gep(
                    result_slot, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
                ),
            )
            self.builder.store(
                length,
                self.builder.gep(
                    result_slot, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
                ),
            )

            index_slot = self.slot_builder.alloca(I32, name="list.clone.index")
            self.builder.store(ir.Constant(I32, 0), index_slot)
            test = self.builder.append_basic_block("list.clone.test")
            body = self.builder.append_basic_block("list.clone.body")
            end = self.builder.append_basic_block("list.clone.end")
            self.builder.branch(test)
            self.builder.position_at_end(test)
            index = self.builder.load(index_slot)
            condition = self.builder.icmp_signed("<", index, length)
            self.builder.cbranch(condition, body, end)
            self.builder.position_at_end(body)
            source_element = self.builder.gep(source_data, [index])
            value = self._emit_clone_value_from_address(
                source_element, element_type, line
            )
            destination = self.builder.gep(new_data, [index])
            self.builder.store(value, destination)
            next_index = self.builder.add(index, ir.Constant(I32, 1))
            self.builder.store(next_index, index_slot)
            self.builder.branch(test)
            self.builder.position_at_end(end)

        return self.builder.load(result_slot)

    def _emit_clone_address(
        self, address: ir.Value, lang_type: LangType, line: int
    ) -> ir.Value:
        if isinstance(lang_type, ArrayType):
            llvm_type = self._ir_type(lang_type)
            result: ir.Value = self._zero_value(llvm_type)
            for index in range(lang_type.length or 0):
                element_ptr = self.builder.gep(
                    address, [ir.Constant(I32, 0), ir.Constant(I32, index)]
                )
                element = self._emit_clone_value_from_address(
                    element_ptr, lang_type.element, line
                )
                result = self.builder.insert_value(result, element, index)
            return result
        if isinstance(lang_type, ClassType):
            info = self.classes[lang_type.name]
            result = self._zero_value(info.struct_type)
            for index, field_type in enumerate(info.field_types):
                field_ptr = self.builder.gep(
                    address, [ir.Constant(I32, 0), ir.Constant(I32, index)]
                )
                field = self._emit_clone_value_from_address(
                    field_ptr, field_type, line
                )
                result = self.builder.insert_value(result, field, index)
            if info.alive_index is not None:
                result = self.builder.insert_value(
                    result, ir.Constant(I8, 1), info.alive_index
                )
            return result
        if self._is_sequence_type(lang_type):
            return self._emit_clone_list(address, lang_type, line)
        if self._is_map_like_type(lang_type):
            return self._emit_clone_map(address, lang_type, line)
        raise RuntimeError(
            f"internal compiler error: cannot clone aggregate type {lang_type}"
        )

    def _emit_clone(
        self, expression: Call, scope: dict[str, VarSlot]
    ) -> ir.Value:
        argument = expression.args[0]
        arg_type = argument.ty
        if arg_type is None:
            raise RuntimeError("internal compiler error: clone without type")
        if isinstance(arg_type, ClassType):
            info = self.classes[arg_type.name]
            if info.has_custom_clone:
                func = self.methods[(info.name, "clone")]
                if self._is_lvalue_expression(argument):
                    address = self._emit_place_pointer(argument, scope)
                else:
                    value = self._emit_expr(argument, scope)
                    temp = self.slot_builder.alloca(
                        info.struct_type, name="clone.self"
                    )
                    self.builder.store(value, temp)
                    address = temp
                return self.builder.call(func, [address])
        if arg_type is Type.STRING:
            mark = len(self._owned_temps)
            source = self._emit_string_read(argument, scope)
            result = self._emit_clone_string(source, expression.line)
            self._release_temps(mark)
            return result
        if not self._is_owning_type(arg_type):
            return self._emit_expr(argument, scope)
        if isinstance(argument, MemberAccess) and argument.object_property:
            return self._emit_expr(argument, scope)
        if isinstance(argument, Index):
            slot = scope.get(argument.array)
            if slot is not None and isinstance(slot.lang_type, ObjectType):
                return self._emit_expr(argument, scope)
        address = self._emit_place_pointer(argument, scope)
        return self._emit_clone_address(address, arg_type, expression.line)

    # ------------------------------------------------------------------
    # Hash maps, sets, and objects
    # ------------------------------------------------------------------

    def _emit_map_hash(self, key_type: LangType, key_value: ir.Value) -> ir.Value:
        if key_type is Type.STRING:
            hash_slot = self.slot_builder.alloca(I64, name="map.hash")
            ptr_slot = self.slot_builder.alloca(I8PTR, name="map.hash.ptr")
            self.builder.store(
                ir.Constant(I64, 14695981039346656037), hash_slot
            )
            self.builder.store(key_value, ptr_slot)
            test = self.builder.append_basic_block("map.hash.test")
            body = self.builder.append_basic_block("map.hash.body")
            end = self.builder.append_basic_block("map.hash.end")
            self.builder.branch(test)
            self.builder.position_at_end(test)
            pointer = self.builder.load(ptr_slot)
            byte = self.builder.load(pointer)
            is_null = self.builder.icmp_signed(
                "==", byte, ir.Constant(I8, 0)
            )
            self.builder.cbranch(is_null, end, body)
            self.builder.position_at_end(body)
            byte64 = self.builder.zext(byte, I64)
            current = self.builder.load(hash_slot)
            mixed = self.builder.xor(current, byte64)
            multiplied = self.builder.mul(
                mixed, ir.Constant(I64, 1099511628211)
            )
            self.builder.store(multiplied, hash_slot)
            next_pointer = self.builder.gep(pointer, [ir.Constant(I32, 1)])
            self.builder.store(next_pointer, ptr_slot)
            self.builder.branch(test)
            self.builder.position_at_end(end)
            return self.builder.load(hash_slot)

        if key_type is Type.INT_64:
            value64 = key_value
        elif key_type is Type.INT:
            value64 = self.builder.zext(key_value, I64)
        elif key_type is Type.BOOL:
            value64 = self.builder.zext(key_value, I64)
        else:
            raise RuntimeError(
                f"internal compiler error: unhashable key type {key_type}"
            )
        return self.builder.mul(value64, ir.Constant(I64, 11400714819323198485))

    def _emit_map_key_equals(
        self,
        key_type: LangType,
        entry_key_ptr: ir.Value,
        key_value: ir.Value,
    ) -> ir.Value:
        stored_key = self.builder.load(entry_key_ptr)
        if key_type is Type.STRING:
            strcmp = self._extern(
                "strcmp", ir.FunctionType(I32, [I8PTR, I8PTR])
            )
            result = self.builder.call(strcmp, [stored_key, key_value])
            return self.builder.icmp_signed(
                "==", result, ir.Constant(I32, 0)
            )
        return self.builder.icmp_signed("==", stored_key, key_value)

    def _emit_map_find(
        self,
        map_ptr: ir.Value,
        key_value: ir.Value,
        map_type: LangType,
    ) -> tuple[ir.Value, ir.Value]:
        key_type, _value_type = self._map_key_value_types(map_type)
        entry_ir = self._map_entry_ir_type(map_type)
        entry_ptr_ir = ir.PointerType(entry_ir)
        entries_ptr_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        capacity_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )

        hash_value = self._emit_map_hash(key_type, key_value)
        capacity = self.builder.load(capacity_ptr)
        mask = self.builder.sub(capacity, ir.Constant(I32, 1))
        hash32 = self.builder.trunc(hash_value, I32)
        start_index = self.builder.and_(hash32, mask)

        index_slot = self.slot_builder.alloca(I32, name="map.find.index")
        self.builder.store(start_index, index_slot)
        found_slot = self.slot_builder.alloca(BOOL, name="map.find.found")
        self.builder.store(ir.Constant(BOOL, 0), found_slot)
        entry_slot = self.slot_builder.alloca(
            entry_ptr_ir, name="map.find.entry"
        )
        self.builder.store(ir.Constant(entry_ptr_ir, None), entry_slot)

        test_block = self.builder.append_basic_block("map.find.test")
        done_block = self.builder.append_basic_block("map.find.done")
        capacity_zero = self.builder.icmp_signed(
            "==", capacity, ir.Constant(I32, 0)
        )
        self.builder.cbranch(capacity_zero, done_block, test_block)

        self.builder.position_at_end(test_block)
        entries = self.builder.load(entries_ptr_ptr)
        index = self.builder.load(index_slot)
        entry_ptr = self.builder.gep(
            entries, [index]
        )
        state_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        state = self.builder.load(state_ptr)
        is_empty = self.builder.icmp_signed("==", state, ir.Constant(I8, 0))
        check_block = self.builder.append_basic_block("map.find.check")
        self.builder.cbranch(is_empty, done_block, check_block)

        self.builder.position_at_end(check_block)
        occupied = self.builder.icmp_signed("==", state, ir.Constant(I8, 1))
        compare_block = self.builder.append_basic_block("map.find.compare")
        probe_block = self.builder.append_basic_block("map.find.probe")
        self.builder.cbranch(occupied, compare_block, probe_block)

        self.builder.position_at_end(compare_block)
        entry_key_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        equal = self._emit_map_key_equals(key_type, entry_key_ptr, key_value)
        found_block = self.builder.append_basic_block("map.find.found")
        self.builder.cbranch(equal, found_block, probe_block)

        self.builder.position_at_end(found_block)
        self.builder.store(ir.Constant(BOOL, 1), found_slot)
        self.builder.store(entry_ptr, entry_slot)
        self.builder.branch(done_block)

        self.builder.position_at_end(probe_block)
        current_index = self.builder.load(index_slot)
        next_index = self.builder.add(current_index, ir.Constant(I32, 1))
        masked = self.builder.and_(next_index, mask)
        self.builder.store(masked, index_slot)
        self.builder.branch(test_block)

        self.builder.position_at_end(done_block)
        return self.builder.load(found_slot), self.builder.load(entry_slot)

    def _emit_map_raw_insert(
        self,
        entries: ir.Value,
        capacity: ir.Value,
        key_value: ir.Value,
        value_value: ir.Value,
        map_type: LangType,
    ) -> None:
        key_type, _value_type = self._map_key_value_types(map_type)
        hash_value = self._emit_map_hash(key_type, key_value)
        mask = self.builder.sub(capacity, ir.Constant(I32, 1))
        hash32 = self.builder.trunc(hash_value, I32)
        start_index = self.builder.and_(hash32, mask)
        index_slot = self.slot_builder.alloca(I32, name="map.insert.index")
        self.builder.store(start_index, index_slot)

        test_block = self.builder.append_basic_block("map.insert.test")
        probe_block = self.builder.append_basic_block("map.insert.probe")
        empty_block = self.builder.append_basic_block("map.insert.empty")
        self.builder.branch(test_block)

        self.builder.position_at_end(test_block)
        index = self.builder.load(index_slot)
        entry_ptr = self.builder.gep(
            entries, [index]
        )
        state_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        state = self.builder.load(state_ptr)
        is_empty = self.builder.icmp_signed("==", state, ir.Constant(I8, 0))
        self.builder.cbranch(is_empty, empty_block, probe_block)

        self.builder.position_at_end(probe_block)
        current = self.builder.load(index_slot)
        next_index = self.builder.add(current, ir.Constant(I32, 1))
        masked = self.builder.and_(next_index, mask)
        self.builder.store(masked, index_slot)
        self.builder.branch(test_block)

        self.builder.position_at_end(empty_block)
        key_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        value_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        self.builder.store(key_value, key_ptr)
        self.builder.store(value_value, value_ptr)
        self.builder.store(ir.Constant(I8, 1), state_ptr)

    def _emit_map_insert_new_entry(
        self,
        map_ptr: ir.Value,
        key_value: ir.Value,
        value_value: ir.Value,
        map_type: LangType,
        line: int,
        *,
        clone_key: bool,
    ) -> None:
        key_type, _value_type = self._map_key_value_types(map_type)
        entries_ptr_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        capacity_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        entries = self.builder.load(entries_ptr_ptr)
        capacity = self.builder.load(capacity_ptr)
        key_to_store: ir.Value = key_value
        if clone_key and key_type is Type.STRING:
            key_to_store = self._emit_clone_string(key_value, line)
        self._emit_map_raw_insert(
            entries, capacity, key_to_store, value_value, map_type
        )
        length_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        length = self.builder.load(length_ptr)
        self.builder.store(
            self.builder.add(length, ir.Constant(I32, 1)), length_ptr
        )
        used_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 3)]
        )
        used = self.builder.load(used_ptr)
        self.builder.store(
            self.builder.add(used, ir.Constant(I32, 1)), used_ptr
        )

    def _emit_map_rehash(
        self,
        map_ptr: ir.Value,
        map_type: LangType,
        new_capacity: ir.Value,
        line: int,
    ) -> None:
        entries_ptr_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        capacity_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        used_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 3)]
        )
        old_entries = self.builder.load(entries_ptr_ptr)
        old_capacity = self.builder.load(capacity_ptr)
        entry_ir = self._map_entry_ir_type(map_type)
        entry_ptr_ir = ir.PointerType(entry_ir)
        entry_size = self._llvm_type_size_i64(entry_ir)
        capacity64 = self.builder.zext(new_capacity, I64)
        bytes_needed = self.builder.mul(capacity64, entry_size)
        raw = self._emit_alloc(
            bytes_needed,
            f"runtime error: line {line}: out of memory while growing map\n",
        )
        new_entries = (
            raw
            if raw.type == entry_ptr_ir
            else self.builder.bitcast(raw, entry_ptr_ir)
        )
        self._emit_memset_zero(new_entries, bytes_needed)

        index_slot = self.slot_builder.alloca(I32, name="map.rehash.index")
        self.builder.store(ir.Constant(I32, 0), index_slot)
        test_block = self.builder.append_basic_block("map.rehash.test")
        body_block = self.builder.append_basic_block("map.rehash.body")
        end_block = self.builder.append_basic_block("map.rehash.end")
        self.builder.branch(test_block)

        self.builder.position_at_end(test_block)
        index = self.builder.load(index_slot)
        condition = self.builder.icmp_signed("<", index, old_capacity)
        self.builder.cbranch(condition, body_block, end_block)

        self.builder.position_at_end(body_block)
        old_entry_ptr = self.builder.gep(
            old_entries, [index]
        )
        state_ptr = self.builder.gep(
            old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        state = self.builder.load(state_ptr)
        occupied = self.builder.icmp_signed("==", state, ir.Constant(I8, 1))
        with self.builder.if_then(occupied, likely=False):
            key_ptr = self.builder.gep(
                old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            value_ptr = self.builder.gep(
                old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            key_value = self.builder.load(key_ptr)
            value_value = self.builder.load(value_ptr)
            self._emit_map_raw_insert(
                new_entries,
                new_capacity,
                key_value,
                value_value,
                map_type,
            )
        current = self.builder.load(index_slot)
        self.builder.store(
            self.builder.add(current, ir.Constant(I32, 1)), index_slot
        )
        self.builder.branch(test_block)

        self.builder.position_at_end(end_block)
        non_null = self.builder.icmp_signed(
            "!=", old_entries, ir.Constant(old_entries.type, None)
        )
        with self.builder.if_then(non_null, likely=False):
            self._emit_free_value(old_entries)
        self.builder.store(new_entries, entries_ptr_ptr)
        self.builder.store(new_capacity, capacity_ptr)
        length = self.builder.load(length_ptr)
        self.builder.store(length, used_ptr)

    def _emit_map_ensure_capacity(
        self, map_ptr: ir.Value, map_type: LangType, line: int
    ) -> None:
        capacity_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        used_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 3)]
        )
        capacity = self.builder.load(capacity_ptr)
        used = self.builder.load(used_ptr)
        capacity_zero = self.builder.icmp_signed(
            "==", capacity, ir.Constant(I32, 0)
        )
        doubled = self.builder.mul(capacity, ir.Constant(I32, 2))
        new_capacity = self.builder.select(
            capacity_zero, ir.Constant(I32, 8), doubled
        )
        used_plus_one = self.builder.add(used, ir.Constant(I32, 1))
        lhs = self.builder.mul(used_plus_one, ir.Constant(I32, 4))
        rhs = self.builder.mul(capacity, ir.Constant(I32, 3))
        too_full = self.builder.icmp_signed(">=", lhs, rhs)
        need_grow = self.builder.or_(capacity_zero, too_full)
        with self.builder.if_then(need_grow, likely=False):
            overflow = self.builder.icmp_signed(
                "<", new_capacity, ir.Constant(I32, 0)
            )
            with self.builder.if_then(overflow, likely=False):
                self._emit_runtime_error(
                    f"runtime error: line {line}: map capacity overflow\n"
                )
            self._emit_map_rehash(map_ptr, map_type, new_capacity, line)

    def _emit_map_set(
        self,
        map_ptr: ir.Value,
        key_value: ir.Value,
        value_value: ir.Value,
        map_type: LangType,
        line: int,
        *,
        clone_key: bool = True,
    ) -> None:
        key_type, value_type = self._map_key_value_types(map_type)
        entry_ir = self._map_entry_ir_type(map_type)
        found, entry_ptr = self._emit_map_find(map_ptr, key_value, map_type)
        update_block = self.builder.append_basic_block("map.set.update")
        insert_block = self.builder.append_basic_block("map.set.insert")
        end_block = self.builder.append_basic_block("map.set.end")
        self.builder.cbranch(found, update_block, insert_block)

        self.builder.position_at_end(update_block)
        value_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        self._emit_drop_address(value_ptr, value_type)
        self.builder.store(value_value, value_ptr)
        self.builder.branch(end_block)

        self.builder.position_at_end(insert_block)
        self._emit_map_ensure_capacity(map_ptr, map_type, line)
        self._emit_map_insert_new_entry(
            map_ptr, key_value, value_value, map_type, line, clone_key=clone_key
        )
        self.builder.branch(end_block)

        self.builder.position_at_end(end_block)

    def _emit_map_get(
        self,
        map_ptr: ir.Value,
        key_value: ir.Value,
        map_type: LangType,
        line: int,
        *,
        missing_message: str | None = None,
    ) -> ir.Value:
        _key_type, value_type = self._map_key_value_types(map_type)
        found, entry_ptr = self._emit_map_find(map_ptr, key_value, map_type)
        not_found = self.builder.xor(found, ir.Constant(BOOL, 1))
        message = missing_message or (
            f"runtime error: line {line}: map key not found\n"
        )
        with self.builder.if_then(not_found, likely=False):
            self._emit_runtime_error(message)
        value_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        if self._is_owning_type(value_type):
            return self._emit_clone_value_from_address(
                value_ptr, value_type, line
            )
        return self.builder.load(value_ptr)

    def _emit_map_has(
        self, map_ptr: ir.Value, key_value: ir.Value, map_type: LangType
    ) -> ir.Value:
        found, _entry_ptr = self._emit_map_find(map_ptr, key_value, map_type)
        return found

    def _emit_map_remove(
        self, map_ptr: ir.Value, key_value: ir.Value, map_type: LangType
    ) -> ir.Value:
        key_type, value_type = self._map_key_value_types(map_type)
        found, entry_ptr = self._emit_map_find(map_ptr, key_value, map_type)
        with self.builder.if_then(found, likely=False):
            key_ptr = self.builder.gep(
                entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
            )
            value_ptr = self.builder.gep(
                entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
            )
            self._emit_drop_address(key_ptr, key_type)
            self._emit_drop_address(value_ptr, value_type)
            state_ptr = self.builder.gep(
                entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
            )
            self.builder.store(ir.Constant(I8, 2), state_ptr)
            length_ptr = self.builder.gep(
                map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
            )
            length = self.builder.load(length_ptr)
            self.builder.store(
                self.builder.sub(length, ir.Constant(I32, 1)), length_ptr
            )
        return found

    def _emit_map_clear(self, map_ptr: ir.Value, map_type: LangType) -> None:
        self._emit_drop_address(map_ptr, map_type)

    def _emit_map_to_list(
        self,
        map_ptr: ir.Value,
        map_type: LangType,
        *,
        want_key: bool,
        line: int,
    ) -> ir.Value:
        key_type, value_type = self._map_key_value_types(map_type)
        element_type = key_type if want_key else value_type
        list_type = ListType(element_type)
        list_ir = self._ir_type(list_type)
        result_slot = self.slot_builder.alloca(list_ir, name="map.tolist")
        self.builder.store(self._zero_value(list_ir), result_slot)
        entries_ptr_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        capacity_ptr = self.builder.gep(
            map_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        entries = self.builder.load(entries_ptr_ptr)
        capacity = self.builder.load(capacity_ptr)
        index_slot = self.slot_builder.alloca(I32, name="map.tolist.index")
        self.builder.store(ir.Constant(I32, 0), index_slot)
        test_block = self.builder.append_basic_block("map.tolist.test")
        body_block = self.builder.append_basic_block("map.tolist.body")
        end_block = self.builder.append_basic_block("map.tolist.end")
        self.builder.branch(test_block)

        self.builder.position_at_end(test_block)
        index = self.builder.load(index_slot)
        condition = self.builder.icmp_signed("<", index, capacity)
        self.builder.cbranch(condition, body_block, end_block)

        self.builder.position_at_end(body_block)
        entry_ptr = self.builder.gep(
            entries, [index]
        )
        state_ptr = self.builder.gep(
            entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        state = self.builder.load(state_ptr)
        occupied = self.builder.icmp_signed("==", state, ir.Constant(I8, 1))
        with self.builder.if_then(occupied, likely=False):
            field_ptr = self.builder.gep(
                entry_ptr,
                [ir.Constant(I32, 0), ir.Constant(I32, 0 if want_key else 1)],
            )
            value = self._emit_clone_value_from_address(
                field_ptr, element_type, line
            )
            self._emit_list_push(
                result_slot, value, element_type, line
            )
        current = self.builder.load(index_slot)
        self.builder.store(
            self.builder.add(current, ir.Constant(I32, 1)), index_slot
        )
        self.builder.branch(test_block)

        self.builder.position_at_end(end_block)
        return self.builder.load(result_slot)

    def _emit_clone_map(
        self, address: ir.Value, map_type: LangType, line: int
    ) -> ir.Value:
        map_ir = self._ir_type(map_type)
        result_slot = self.slot_builder.alloca(map_ir, name="map.clone")
        self.builder.store(self._zero_value(map_ir), result_slot)
        _key_type, value_type = self._map_key_value_types(map_type)
        entries_ptr_ptr = self.builder.gep(
            address, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        capacity_ptr = self.builder.gep(
            address, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length_ptr = self.builder.gep(
            address, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        old_entries = self.builder.load(entries_ptr_ptr)
        old_capacity = self.builder.load(capacity_ptr)
        old_length = self.builder.load(length_ptr)
        positive = self.builder.icmp_signed(">", old_length, ir.Constant(I32, 0))
        with self.builder.if_then(positive, likely=False):
            entry_ir = self._map_entry_ir_type(map_type)
            entry_ptr_ir = ir.PointerType(entry_ir)
            entry_size = self._llvm_type_size_i64(entry_ir)
            capacity64 = self.builder.zext(old_capacity, I64)
            bytes_needed = self.builder.mul(capacity64, entry_size)
            raw = self._emit_alloc(
                bytes_needed,
                f"runtime error: line {line}: out of memory while cloning map\n",
            )
            new_entries = (
                raw
                if raw.type == entry_ptr_ir
                else self.builder.bitcast(raw, entry_ptr_ir)
            )
            self._emit_memset_zero(new_entries, bytes_needed)
            self.builder.store(
                new_entries,
                self.builder.gep(
                    result_slot, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
                ),
            )
            self.builder.store(
                old_capacity,
                self.builder.gep(
                    result_slot, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
                ),
            )
            index_slot = self.slot_builder.alloca(I32, name="map.clone.index")
            self.builder.store(ir.Constant(I32, 0), index_slot)
            test_block = self.builder.append_basic_block("map.clone.test")
            body_block = self.builder.append_basic_block("map.clone.body")
            end_block = self.builder.append_basic_block("map.clone.end")
            self.builder.branch(test_block)
            self.builder.position_at_end(test_block)
            index = self.builder.load(index_slot)
            condition = self.builder.icmp_signed("<", index, old_capacity)
            self.builder.cbranch(condition, body_block, end_block)
            self.builder.position_at_end(body_block)
            old_entry_ptr = self.builder.gep(
                old_entries, [index]
            )
            state_ptr = self.builder.gep(
                old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
            )
            state = self.builder.load(state_ptr)
            occupied = self.builder.icmp_signed("==", state, ir.Constant(I8, 1))
            with self.builder.if_then(occupied, likely=False):
                key_ptr = self.builder.gep(
                    old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
                )
                value_ptr = self.builder.gep(
                    old_entry_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
                )
                key_value = self.builder.load(key_ptr)
                value_value = self._emit_clone_value_from_address(
                    value_ptr, value_type, line
                )
                self._emit_map_insert_new_entry(
                    result_slot,
                    key_value,
                    value_value,
                    map_type,
                    line,
                    clone_key=True,
                )
            current = self.builder.load(index_slot)
            self.builder.store(
                self.builder.add(current, ir.Constant(I32, 1)), index_slot
            )
            self.builder.branch(test_block)
            self.builder.position_at_end(end_block)
        return self.builder.load(result_slot)

    def _emit_set_add(
        self,
        set_ptr: ir.Value,
        value: ir.Value,
        set_type: SetType,
        line: int,
    ) -> ir.Value:
        element_type = set_type.element
        found, _entry_ptr = self._emit_map_find(set_ptr, value, set_type)
        found_block = self.builder.append_basic_block("set.add.found")
        insert_block = self.builder.append_basic_block("set.add.insert")
        end_block = self.builder.append_basic_block("set.add.end")
        result_slot = self.slot_builder.alloca(BOOL, name="set.add.result")
        self.builder.cbranch(found, found_block, insert_block)

        self.builder.position_at_end(found_block)
        self._drop_owned_value(value, element_type)
        self.builder.store(ir.Constant(BOOL, 0), result_slot)
        self.builder.branch(end_block)

        self.builder.position_at_end(insert_block)
        self._emit_map_ensure_capacity(set_ptr, set_type, line)
        self._emit_map_insert_new_entry(
            set_ptr,
            value,
            ir.Constant(BOOL, 0),
            set_type,
            line,
            clone_key=False,
        )
        self.builder.store(ir.Constant(BOOL, 1), result_slot)
        self.builder.branch(end_block)

        self.builder.position_at_end(end_block)
        return self.builder.load(result_slot)

    # ------------------------------------------------------------------
    # Dynamic lists
    # ------------------------------------------------------------------

    def _emit_list_push(
        self,
        list_ptr: ir.Value,
        value: ir.Value,
        element_type: LangType,
        line: int,
    ) -> None:
        data_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        length_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        capacity_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 2)]
        )
        length = self.builder.load(length_ptr)
        capacity = self.builder.load(capacity_ptr)
        need_grow = self.builder.icmp_signed("==", length, capacity)
        with self.builder.if_then(need_grow, likely=False):
            zero_capacity = self.builder.icmp_signed(
                "==", capacity, ir.Constant(I32, 0)
            )
            doubled = self.builder.mul(capacity, ir.Constant(I32, 2))
            new_capacity = self.builder.select(
                zero_capacity, ir.Constant(I32, 4), doubled
            )
            overflow = self.builder.icmp_signed(
                "<", new_capacity, ir.Constant(I32, 0)
            )
            with self.builder.if_then(overflow, likely=False):
                self._emit_runtime_error(
                    f"runtime error: line {line}: list capacity overflow\n"
                )
            old_data = self.builder.load(data_ptr)
            old_data_i8 = (
                old_data
                if old_data.type == I8PTR
                else self.builder.bitcast(old_data, I8PTR)
            )
            element_size = self._type_size_i64(element_type)
            capacity64 = self.builder.zext(new_capacity, I64)
            size = self.builder.mul(capacity64, element_size)
            realloc = self._extern(
                "realloc", ir.FunctionType(I8PTR, [I8PTR, I64])
            )
            raw = self.builder.call(realloc, [old_data_i8, size])
            is_null = self.builder.icmp_signed(
                "==", raw, ir.Constant(I8PTR, None)
            )
            with self.builder.if_then(is_null, likely=False):
                self._emit_runtime_error(
                    f"runtime error: line {line}: out of memory while growing "
                    "list\n"
                )
            element_ptr_type = ir.PointerType(self._ir_type(element_type))
            new_data = (
                raw
                if raw.type == element_ptr_type
                else self.builder.bitcast(raw, element_ptr_type)
            )
            self.builder.store(new_data, data_ptr)
            self.builder.store(new_capacity, capacity_ptr)

        data = self.builder.load(data_ptr)
        element_ptr = self.builder.gep(data, [length])
        self.builder.store(value, element_ptr)
        new_length = self.builder.add(length, ir.Constant(I32, 1))
        self.builder.store(new_length, length_ptr)

    def _emit_list_pop(
        self,
        list_ptr: ir.Value,
        line: int,
        kind: str = "list",
    ) -> ir.Value:
        length_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        empty = self.builder.icmp_signed("<=", length, ir.Constant(I32, 0))
        with self.builder.if_then(empty, likely=False):
            self._emit_runtime_error(
                f"runtime error: line {line}: cannot pop from empty {kind}\n"
            )
        new_length = self.builder.sub(length, ir.Constant(I32, 1))
        self.builder.store(new_length, length_ptr)
        data_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        element_ptr = self.builder.gep(data, [new_length])
        return self.builder.load(element_ptr)

    def _emit_sequence_peek(
        self,
        sequence_ptr: ir.Value,
        element_type: LangType,
        line: int,
        empty_message: str,
    ) -> ir.Value:
        length_ptr = self.builder.gep(
            sequence_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        empty = self.builder.icmp_signed("<=", length, ir.Constant(I32, 0))
        with self.builder.if_then(empty, likely=False):
            self._emit_runtime_error(empty_message)
        index = self.builder.sub(length, ir.Constant(I32, 1))
        data_ptr = self.builder.gep(
            sequence_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        element_ptr = self.builder.gep(data, [index])
        if self._is_owning_type(element_type):
            return self._emit_clone_value_from_address(
                element_ptr, element_type, line
            )
        return self.builder.load(element_ptr)

    def _emit_queue_front(
        self,
        queue_ptr: ir.Value,
        element_type: LangType,
        line: int,
        empty_message: str,
    ) -> ir.Value:
        length_ptr = self.builder.gep(
            queue_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        empty = self.builder.icmp_signed("<=", length, ir.Constant(I32, 0))
        with self.builder.if_then(empty, likely=False):
            self._emit_runtime_error(empty_message)
        data_ptr = self.builder.gep(
            queue_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        if self._is_owning_type(element_type):
            return self._emit_clone_value_from_address(
                data, element_type, line
            )
        return self.builder.load(data)

    def _emit_queue_dequeue(
        self,
        queue_ptr: ir.Value,
        line: int,
    ) -> ir.Value:
        length_ptr = self.builder.gep(
            queue_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        empty = self.builder.icmp_signed("<=", length, ir.Constant(I32, 0))
        with self.builder.if_then(empty, likely=False):
            self._emit_runtime_error(
                f"runtime error: line {line}: cannot dequeue from empty queue\n"
            )
        data_ptr = self.builder.gep(
            queue_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        result = self.builder.load(data)
        last_index = self.builder.sub(length, ir.Constant(I32, 1))
        index_slot = self.slot_builder.alloca(I32, name="queue.shift.index")
        self.builder.store(ir.Constant(I32, 0), index_slot)
        test = self.builder.append_basic_block("queue.shift.test")
        body = self.builder.append_basic_block("queue.shift.body")
        end = self.builder.append_basic_block("queue.shift.end")
        self.builder.branch(test)
        self.builder.position_at_end(test)
        index = self.builder.load(index_slot)
        condition = self.builder.icmp_signed("<", index, last_index)
        self.builder.cbranch(condition, body, end)
        self.builder.position_at_end(body)
        next_index = self.builder.add(index, ir.Constant(I32, 1))
        source_ptr = self.builder.gep(data, [next_index])
        destination_ptr = self.builder.gep(data, [index])
        shifted = self.builder.load(source_ptr)
        self.builder.store(shifted, destination_ptr)
        self.builder.store(next_index, index_slot)
        self.builder.branch(test)
        self.builder.position_at_end(end)
        self.builder.store(last_index, length_ptr)
        return result

    def _emit_list_clear(
        self,
        list_ptr: ir.Value,
        element_type: LangType,
    ) -> None:
        data_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        length_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        data = self.builder.load(data_ptr)
        length = self.builder.load(length_ptr)
        self._emit_drop_list_elements(data, length, element_type)
        self.builder.store(ir.Constant(I32, 0), length_ptr)

    def _emit_list_get(
        self,
        list_ptr: ir.Value,
        index: ir.Value,
        element_type: LangType,
        line: int,
    ) -> ir.Value:
        length_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        self._emit_bounds_check(index, length, line, "list")
        data_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        element_ptr = self.builder.gep(data, [index])
        if self._is_owning_type(element_type):
            return self._emit_clone_value_from_address(
                element_ptr, element_type, line
            )
        return self.builder.load(element_ptr)

    def _emit_list_set(
        self,
        list_ptr: ir.Value,
        index: ir.Value,
        value: ir.Value,
        element_type: LangType,
        line: int,
    ) -> None:
        length_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 1)]
        )
        length = self.builder.load(length_ptr)
        self._emit_bounds_check(index, length, line, "list")
        data_ptr = self.builder.gep(
            list_ptr, [ir.Constant(I32, 0), ir.Constant(I32, 0)]
        )
        data = self.builder.load(data_ptr)
        element_ptr = self.builder.gep(data, [index])
        self._emit_drop_address(element_ptr, element_type)
        self.builder.store(value, element_ptr)

    def _emit_read_borrowed(
        self, expression: Expr, scope: dict[str, VarSlot]
    ) -> tuple[ir.Value, int]:
        mark = len(self._owned_temps)
        value = self._emit_read_expr(expression, scope)
        return value, mark

    def _emit_collection_method_call(
        self,
        expression: MemberCall,
        scope: dict[str, VarSlot],
        receiver_ptr: ir.Value,
        collection_type: LangType,
    ) -> ir.Value:
        method = expression.collection_method
        args = expression.args
        line = expression.line

        if self._is_sequence_type(collection_type):
            element_type = self._sequence_element(collection_type)
            if method == "push" or method == "enqueue":
                value = self._emit_expr(args[0], scope)
                self._emit_list_push(
                    receiver_ptr, value, element_type, line
                )
                return ir.Constant(I32, 0)
            if method == "pop":
                kind = "stack" if isinstance(collection_type, StackType) else "list"
                return self._emit_list_pop(receiver_ptr, line, kind)
            if method == "dequeue":
                return self._emit_queue_dequeue(receiver_ptr, line)
            if method == "peek":
                if isinstance(collection_type, StackType):
                    return self._emit_sequence_peek(
                        receiver_ptr,
                        element_type,
                        line,
                        f"runtime error: line {line}: cannot peek empty stack\n",
                    )
                return self._emit_queue_front(
                    receiver_ptr,
                    element_type,
                    line,
                    f"runtime error: line {line}: cannot peek empty queue\n",
                )
            if method == "clear":
                self._emit_list_clear(receiver_ptr, element_type)
                return ir.Constant(I32, 0)
            if method == "get":
                index = self._emit_expr(args[0], scope)
                return self._emit_list_get(
                    receiver_ptr, index, element_type, line
                )
            if method == "set":
                index = self._emit_expr(args[0], scope)
                value = self._emit_expr(args[1], scope)
                self._emit_list_set(
                    receiver_ptr, index, value, element_type, line
                )
                return ir.Constant(I32, 0)
            if method == "size":
                return self._load_collection_length(
                    receiver_ptr, collection_type
                )
            if method == "isEmpty":
                length = self._load_collection_length(
                    receiver_ptr, collection_type
                )
                return self.builder.icmp_signed(
                    "==", length, ir.Constant(I32, 0)
                )
            raise RuntimeError(
                f"internal compiler error: unknown sequence method {method!r}"
            )

        if isinstance(collection_type, SetType):
            if method == "add":
                value = self._emit_expr(args[0], scope)
                return self._emit_set_add(
                    receiver_ptr, value, collection_type, line
                )
            if method in ("contains", "remove"):
                key, mark = self._emit_read_borrowed(args[0], scope)
                if method == "contains":
                    result = self._emit_map_has(
                        receiver_ptr, key, collection_type
                    )
                else:
                    result = self._emit_map_remove(
                        receiver_ptr, key, collection_type
                    )
                self._release_temps(mark)
                return result
            if method == "clear":
                self._emit_map_clear(receiver_ptr, collection_type)
                return ir.Constant(I32, 0)
            if method == "toList":
                return self._emit_map_to_list(
                    receiver_ptr, collection_type, want_key=True, line=line
                )
            if method == "size":
                return self._load_collection_length(
                    receiver_ptr, collection_type
                )
            if method == "isEmpty":
                length = self._load_collection_length(
                    receiver_ptr, collection_type
                )
                return self.builder.icmp_signed(
                    "==", length, ir.Constant(I32, 0)
                )
            raise RuntimeError(
                f"internal compiler error: unknown set method {method!r}"
            )

        if self._is_map_like_type(collection_type):
            if method == "set":
                key, mark = self._emit_read_borrowed(args[0], scope)
                value = self._emit_expr(args[1], scope)
                self._emit_map_set(
                    receiver_ptr,
                    key,
                    value,
                    collection_type,
                    line,
                    clone_key=True,
                )
                self._release_temps(mark)
                return ir.Constant(I32, 0)
            if method in ("get", "has", "remove"):
                key, mark = self._emit_read_borrowed(args[0], scope)
                if method == "get":
                    missing = None
                    if isinstance(collection_type, ObjectType):
                        missing = (
                            f"runtime error: line {line}: object property not found\n"
                        )
                    result = self._emit_map_get(
                        receiver_ptr,
                        key,
                        collection_type,
                        line,
                        missing_message=missing,
                    )
                elif method == "has":
                    result = self._emit_map_has(
                        receiver_ptr, key, collection_type
                    )
                else:
                    result = self._emit_map_remove(
                        receiver_ptr, key, collection_type
                    )
                self._release_temps(mark)
                return result
            if method == "clear":
                self._emit_map_clear(receiver_ptr, collection_type)
                return ir.Constant(I32, 0)
            if method == "keys":
                return self._emit_map_to_list(
                    receiver_ptr, collection_type, want_key=True, line=line
                )
            if method == "values":
                return self._emit_map_to_list(
                    receiver_ptr, collection_type, want_key=False, line=line
                )
            if method == "size":
                return self._load_collection_length(
                    receiver_ptr, collection_type
                )
            if method == "isEmpty":
                length = self._load_collection_length(
                    receiver_ptr, collection_type
                )
                return self.builder.icmp_signed(
                    "==", length, ir.Constant(I32, 0)
                )
            raise RuntimeError(
                f"internal compiler error: unknown map method {method!r}"
            )
        raise RuntimeError(
            "internal compiler error: method call on non-collection receiver"
        )

    def _load_collection_length(
        self, receiver_ptr: ir.Value, collection_type: LangType
    ) -> ir.Value:
        if self._is_sequence_type(collection_type):
            field = 1
        elif self._is_map_like_type(collection_type):
            field = 2
        else:
            raise RuntimeError(
                f"internal compiler error: no length for {collection_type}"
            )
        length_ptr = self.builder.gep(
            receiver_ptr, [ir.Constant(I32, 0), ir.Constant(I32, field)]
        )
        return self.builder.load(length_ptr)

    # ------------------------------------------------------------------
    # Print and expressions
    # ------------------------------------------------------------------

    def _emit_print_call(
        self, values: Sequence[Expr], scope: dict[str, VarSlot]
    ) -> None:
        printf = self._printf()
        mark = len(self._owned_temps)
        for index, argument in enumerate(values):
            if index > 0:
                self.builder.call(printf, [self._string_ptr(" ")])
            self._emit_print_value(argument, scope, printf)
        self.builder.call(printf, [self._string_ptr("\n")])
        self._release_temps(mark)
        fflush = self._extern("fflush", ir.FunctionType(I32, [I8PTR]))
        self.builder.call(fflush, [ir.Constant(I8PTR, None)])

    def _emit_print_value(
        self, expression: Expr, scope: dict[str, VarSlot], printf: ir.Function
    ) -> None:
        value_type = expression.ty
        if value_type is Type.STRING:
            value = self._emit_string_read(expression, scope)
            self.builder.call(printf, [self._string_ptr("%s"), value])
            return
        value = self._emit_expr(expression, scope)
        if value_type is Type.INT:
            self.builder.call(printf, [self._string_ptr("%d"), value])
        elif value_type is Type.INT_64:
            self.builder.call(printf, [self._string_ptr("%lld"), value])
        elif value_type is Type.FLOAT:
            promoted = self.builder.fpext(value, IR_TYPES[Type.FLOAT_64])
            self.builder.call(printf, [self._string_ptr("%g"), promoted])
        elif value_type is Type.FLOAT_64:
            self.builder.call(printf, [self._string_ptr("%g"), value])
        elif value_type is Type.BOOL:
            selected = self.builder.select(
                value, self._string_ptr("true"), self._string_ptr("false")
            )
            self.builder.call(printf, [self._string_ptr("%s"), selected])
        else:
            raise RuntimeError(
                f"internal compiler error: cannot print value of type {value_type}"
            )

    def _emit_call_raw(
        self, expression: Call, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if expression.collection_type is not None:
            if expression.args:
                return self._emit_array_literal(expression.args[0], scope)
            return self._zero_value(self._ir_type(expression.collection_type))
        if expression.name == "clone":
            return self._emit_clone(expression, scope)
        if expression.self_method:
            if self.current_class_name is None or self.current_this is None:
                raise RuntimeError(
                    "internal compiler error: self method call outside a method"
                )
            func = self.methods[(self.current_class_name, expression.name)]
            args = [self.current_this] + self._emit_call_args(
                expression.args, scope
            )
            return self.builder.call(func, args)
        if expression.constructor_class is not None:
            return self._emit_constructor(expression, scope)
        if expression.resolved_function is None:
            raise RuntimeError(
                f"internal compiler error: unresolved function '{expression.name}'"
            )
        func = self.functions[expression.resolved_function]
        args = self._emit_call_args(expression.args, scope)
        return self.builder.call(func, args)

    def _emit_ref_call_value(
        self, expression: Call | MemberCall, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if not isinstance(expression.returned_ref_type, RefType):
            raise RuntimeError(
                "internal compiler error: call does not return a reference"
            )
        if isinstance(expression, Call):
            return self._emit_call_raw(expression, scope)
        return self._emit_member_call_raw(expression, scope)

    def _load_returned_ref_value(
        self,
        raw: ir.Value,
        ref_type: RefType,
        expression: Expr,
    ) -> ir.Value:
        target = ref_type.target
        if isinstance(target, ArrayType) and target.length is None:
            raise RuntimeError(
                "internal compiler error: cannot use unsized returned array "
                "reference as a value"
            )
        return self.builder.load(raw)

    def _emit_expr(self, expression: Expr, scope: dict[str, VarSlot]) -> ir.Value:
        expr_type = expression.ty
        if expr_type is None:
            raise RuntimeError(
                "internal compiler error: expression has no type; run the type checker"
            )

        if isinstance(expression, IntLiteral):
            return self._constant(expr_type, expression.value)

        if isinstance(expression, FloatLiteral):
            return self._constant(expr_type, expression.value)

        if isinstance(expression, BoolLiteral):
            return self._constant(expr_type, expression.value)

        if isinstance(expression, StringLiteral):
            return self._emit_owned_string_literal(expression.value, expression.line)

        if isinstance(expression, ArrayLiteral):
            return self._emit_array_literal(expression, scope)

        if isinstance(expression, Variable):
            if expression.const_value is not None:
                if expr_type is Type.STRING:
                    return self._emit_owned_string_literal(
                        str(expression.const_value), expression.line
                    )
                return self._constant(expr_type, expression.const_value)
            slot = scope.get(expression.name)
            if slot is not None:
                value = self._load_slot(slot)
                if expression.moved_from:
                    self._store_slot(
                        slot, self._zero_value(self._ir_type(expr_type))
                    )
                return value
            address = self._variable_slot(scope, expression.name)
            return self.builder.load(address)

        if isinstance(expression, Call):
            result = self._emit_call_raw(expression, scope)
            if isinstance(expression.returned_ref_type, RefType):
                return self._load_returned_ref_value(
                    result, expression.returned_ref_type, expression
                )
            return result

        if isinstance(expression, Cast):
            return self._emit_cast(expression, scope)

        if isinstance(expression, Unary):
            return self._emit_unary(expression, expr_type, scope)

        if isinstance(expression, Binary):
            return self._emit_binary(expression, expr_type, scope)

        if isinstance(expression, MemberAccess):
            return self._emit_member_access(expression, scope)

        if isinstance(expression, MemberCall):
            return self._emit_member_call(expression, scope)

        if isinstance(expression, Index):
            return self._emit_index(expression, scope)

        raise AssertionError(f"unknown expression node: {expression!r}")

    def _emit_array_literal(
        self, expression: ArrayLiteral, scope: dict[str, VarSlot]
    ) -> ir.Value:
        array_type = expression.ty
        if self._is_sequence_type(array_type):
            temp = self.slot_builder.alloca(
                self._ir_type(array_type), name="list.literal"
            )
            self.builder.store(
                self._zero_value(self._ir_type(array_type)), temp
            )
            element_type = self._sequence_element(array_type)
            for element in expression.elements:
                value = self._emit_expr(element, scope)
                self._emit_list_push(
                    temp, value, element_type, expression.line
                )
            return self.builder.load(temp)
        if isinstance(array_type, SetType):
            temp = self.slot_builder.alloca(
                self._ir_type(array_type), name="set.literal"
            )
            self.builder.store(
                self._zero_value(self._ir_type(array_type)), temp
            )
            for element in expression.elements:
                value = self._emit_expr(element, scope)
                self._emit_set_add(temp, value, array_type, expression.line)
            return self.builder.load(temp)
        if not isinstance(array_type, ArrayType) or array_type.length is None:
            raise RuntimeError("internal compiler error: bad array literal type")
        temp = self.slot_builder.alloca(self._ir_type(array_type), name="array.literal")
        for index, element in enumerate(expression.elements):
            value = self._emit_expr(element, scope)
            pointer = self.builder.gep(
                temp, [ir.Constant(I32, 0), ir.Constant(I32, index)]
            )
            self.builder.store(value, pointer)
        return self.builder.load(temp)

    def _emit_constructor(
        self, expression: Call | MemberCall, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if expression.constructor_class is None:
            raise RuntimeError("internal compiler error: missing constructor class")
        info = self.classes[expression.constructor_class]
        temp = self.slot_builder.alloca(info.struct_type, name="ctor")
        self.builder.store(self._zero_value(info.struct_type), temp)
        for index, argument in enumerate(expression.args):
            value = self._emit_expr(argument, scope)
            pointer = self.builder.gep(
                temp, [ir.Constant(I32, 0), ir.Constant(I32, index)]
            )
            self.builder.store(value, pointer)
        if info.alive_index is not None:
            alive_ptr = self.builder.gep(
                temp,
                [ir.Constant(I32, 0), ir.Constant(I32, info.alive_index)],
            )
            self.builder.store(ir.Constant(I8, 1), alive_ptr)
        return self.builder.load(temp)

    def _emit_load_maybe_move(
        self,
        pointer: ir.Value,
        lang_type: LangType,
        moved_from: bool,
    ) -> ir.Value:
        value = self.builder.load(pointer)
        if moved_from and self._is_owning_type(lang_type):
            self.builder.store(
                self._zero_value(self._ir_type(lang_type)), pointer
            )
        return value

    def _emit_member_access(
        self, expression: MemberAccess, scope: dict[str, VarSlot]
    ) -> ir.Value:
        expr_type = expression.ty
        if expression.namespace_constant:
            if expression.const_value is None:
                raise RuntimeError("internal compiler error: missing constant value")
            if expr_type is Type.STRING:
                return self._emit_owned_string_literal(
                    str(expression.const_value), expression.line
                )
            return self._constant(expr_type, expression.const_value)
        if expression.receiver is not None:
            receiver_type = expression.receiver.ty
            if receiver_type is None:
                raise RuntimeError(
                    "internal compiler error: member receiver has no type"
                )
            temp_slot: ir.Value | None = None
            drop_after = False
            if self._is_lvalue_expression(expression.receiver):
                base = self._emit_lvalue_pointer(expression.receiver, scope)
            else:
                base_value = self._emit_expr(expression.receiver, scope)
                temp_slot = self.slot_builder.alloca(
                    self._ir_type(receiver_type), name="member.receiver"
                )
                self.builder.store(base_value, temp_slot)
                base = temp_slot
                drop_after = self._is_owning_type(receiver_type)

            if expression.list_length:
                length = self._load_collection_length(base, receiver_type)
                if drop_after and temp_slot is not None:
                    self._emit_drop_address(temp_slot, receiver_type)
                return length
            if expression.object_property:
                if not isinstance(receiver_type, ObjectType):
                    raise RuntimeError(
                        "internal compiler error: object property on non-object"
                    )
                key_ptr = self._string_ptr(expression.member)
                result = self._emit_map_get(
                    base,
                    key_ptr,
                    receiver_type,
                    expression.line,
                    missing_message=(
                        f"runtime error: line {expression.line}: object has no "
                        f"property '{expression.member}'\n"
                    ),
                )
                if drop_after and temp_slot is not None:
                    self._emit_drop_address(temp_slot, receiver_type)
                return result
            if not isinstance(receiver_type, ClassType):
                raise RuntimeError(
                    "internal compiler error: bad member receiver type"
                )
            field_type = self.classes[receiver_type.name].field_types[
                expression.field_index
            ]
            pointer = self.builder.gep(
                base,
                [ir.Constant(I32, 0), ir.Constant(I32, expression.field_index)],
            )
            if expression.moved_from:
                result = self._emit_load_maybe_move(
                    pointer, field_type, True
                )
            elif self._is_owning_type(field_type):
                result = self._emit_clone_value_from_address(
                    pointer, field_type, expression.line
                )
            else:
                result = self.builder.load(pointer)
            if drop_after and temp_slot is not None:
                self._emit_drop_address(temp_slot, receiver_type)
            return result

        if expression.list_length:
            base, base_type = self._simple_receiver(scope, expression.object)
            return self._load_collection_length(base, base_type)
        if expression.object_property:
            base, base_type = self._simple_receiver(scope, expression.object)
            if not isinstance(base_type, ObjectType):
                raise RuntimeError(
                    "internal compiler error: object property access"
                )
            key_ptr = self._string_ptr(expression.member)
            return self._emit_map_get(
                base,
                key_ptr,
                base_type,
                expression.line,
                missing_message=(
                    f"runtime error: line {expression.line}: object has no "
                    f"property '{expression.member}'\n"
                ),
            )
        if expression.array_length is not None:
            return ir.Constant(I32, expression.array_length)
        slot = scope.get(expression.object)
        if slot is not None and isinstance(slot.lang_type, ArrayType):
            _, length = self._array_parts(scope, expression.object, None)
            return length
        receiver, _base_type = self._simple_receiver(scope, expression.object)
        pointer = self.builder.gep(
            receiver,
            [ir.Constant(I32, 0), ir.Constant(I32, expression.field_index)],
        )
        return self._emit_load_maybe_move(
            pointer, expression.ty, expression.moved_from  # type: ignore[arg-type]
        )

    def _emit_member_call(
        self, expression: MemberCall, scope: dict[str, VarSlot]
    ) -> ir.Value:
        result = self._emit_member_call_raw(expression, scope)
        if isinstance(expression.returned_ref_type, RefType):
            return self._load_returned_ref_value(
                result, expression.returned_ref_type, expression
            )
        return result

    def _emit_member_call_raw(
        self, expression: MemberCall, scope: dict[str, VarSlot]
    ) -> ir.Value:
        if expression.namespace_module is not None:
            if expression.constructor_class is not None:
                return self._emit_constructor(expression, scope)
            if expression.builtin_call is not None:
                return self._emit_builtin_call(expression, scope)
            if expression.resolved_function is None:
                raise RuntimeError(
                    f"internal compiler error: unresolved library call "
                    f"'{expression.namespace_module}.{expression.method}'"
                )
            func = self.functions[expression.resolved_function]
            args = self._emit_call_args(expression.args, scope)
            return self.builder.call(func, args)

        if expression.receiver is not None:
            receiver_type = expression.receiver.ty
            if receiver_type is None:
                raise RuntimeError(
                    "internal compiler error: receiver has no type"
                )
            drop_after = False
            temp_slot: ir.Value | None = None
            if self._is_lvalue_expression(expression.receiver):
                receiver_ptr = self._emit_lvalue_pointer(
                    expression.receiver, scope
                )
            else:
                value = self._emit_expr(expression.receiver, scope)
                temp_slot = self.slot_builder.alloca(
                    self._ir_type(receiver_type), name="receiver"
                )
                self.builder.store(value, temp_slot)
                receiver_ptr = temp_slot
                drop_after = self._is_owning_type(receiver_type)
            if expression.collection_method is not None:
                result = self._emit_collection_method_call(
                    expression, scope, receiver_ptr, receiver_type
                )
            elif expression.class_name is not None:
                func = self.methods[(expression.class_name, expression.method)]
                args = [receiver_ptr] + self._emit_call_args(
                    expression.args, scope
                )
                result = self.builder.call(func, args)
            else:
                raise RuntimeError(
                    "internal compiler error: missing method class"
                )
            if drop_after and temp_slot is not None:
                self._emit_drop_address(temp_slot, receiver_type)
            return result

        receiver, receiver_type = self._simple_receiver(scope, expression.object)
        if expression.collection_method is not None:
            return self._emit_collection_method_call(
                expression, scope, receiver, receiver_type
            )
        if expression.class_name is None:
            raise RuntimeError("internal compiler error: missing method class")
        func = self.methods[(expression.class_name, expression.method)]
        args = [receiver] + self._emit_call_args(expression.args, scope)
        return self.builder.call(func, args)

    def _emit_index(self, expression: Index, scope: dict[str, VarSlot]) -> ir.Value:
        if expression.receiver is not None:
            receiver_type = expression.receiver.ty
            if receiver_type is None:
                raise RuntimeError(
                    "internal compiler error: index receiver has no type"
                )
            if isinstance(receiver_type, ObjectType):
                key, mark = self._emit_read_borrowed(expression.index, scope)
                temp_slot: ir.Value | None = None
                drop_after = False
                if self._is_lvalue_expression(expression.receiver):
                    receiver = self._emit_lvalue_pointer(
                        expression.receiver, scope
                    )
                else:
                    value = self._emit_expr(expression.receiver, scope)
                    temp_slot = self.slot_builder.alloca(
                        self._ir_type(receiver_type), name="index.receiver"
                    )
                    self.builder.store(value, temp_slot)
                    receiver = temp_slot
                    drop_after = self._is_owning_type(receiver_type)
                result = self._emit_map_get(
                    receiver,
                    key,
                    receiver_type,
                    expression.line,
                    missing_message=(
                        f"runtime error: line {expression.line}: object has no "
                        "matching property\n"
                    ),
                )
                self._release_temps(mark)
                if drop_after and temp_slot is not None:
                    self._emit_drop_address(temp_slot, receiver_type)
                return result
            if not isinstance(receiver_type, (ArrayType, ListType)):
                raise RuntimeError(
                    "internal compiler error: bad index receiver type"
                )
            kind = "list" if isinstance(receiver_type, ListType) else "array"
            if self._is_lvalue_expression(expression.receiver):
                receiver = self._emit_lvalue_pointer(expression.receiver, scope)
                data, length = self._sequence_parts_from_pointer(
                    receiver, receiver_type
                )
                index = self._emit_expr(expression.index, scope)
                self._emit_bounds_check(index, length, expression.line, kind)
                pointer = self.builder.gep(data, [index])
                return self._emit_load_maybe_move(
                    pointer, receiver_type.element, expression.moved_from
                )
            value = self._emit_expr(expression.receiver, scope)
            temp_slot = self.slot_builder.alloca(
                self._ir_type(receiver_type), name="index.receiver"
            )
            self.builder.store(value, temp_slot)
            data, length = self._sequence_parts_from_pointer(
                temp_slot, receiver_type
            )
            index = self._emit_expr(expression.index, scope)
            self._emit_bounds_check(index, length, expression.line, kind)
            pointer = self.builder.gep(data, [index])
            element_type = receiver_type.element
            if self._is_owning_type(element_type):
                result = self._emit_clone_value_from_address(
                    pointer, element_type, expression.line
                )
            else:
                result = self.builder.load(pointer)
            self._emit_drop_address(temp_slot, receiver_type)
            return result

        slot = scope.get(expression.array)
        if slot is None:
            base, base_type = self._simple_receiver(scope, expression.array)
            if isinstance(base_type, ObjectType):
                key, mark = self._emit_read_borrowed(expression.index, scope)
                result = self._emit_map_get(
                    base,
                    key,
                    base_type,
                    expression.line,
                    missing_message=(
                        f"runtime error: line {expression.line}: object has no "
                        "matching property\n"
                    ),
                )
                self._release_temps(mark)
                return result
            data, length = self._sequence_parts_from_pointer(base, base_type)
            index = self._emit_expr(expression.index, scope)
            self._emit_bounds_check(
                index,
                length,
                expression.line,
                "list" if isinstance(base_type, ListType) else "array",
            )
            pointer = self.builder.gep(data, [index])
            return self._emit_load_maybe_move(
                pointer, base_type.element, expression.moved_from
            )
        if isinstance(slot.lang_type, ObjectType):
            key, mark = self._emit_read_borrowed(expression.index, scope)
            receiver = self._local_slot(scope, expression.array)
            result = self._emit_map_get(
                receiver,
                key,
                slot.lang_type,
                expression.line,
                missing_message=(
                    f"runtime error: line {expression.line}: object has no "
                    "matching property\n"
                ),
            )
            self._release_temps(mark)
            return result
        data, length = self._array_parts(
            scope, expression.array, expression.array_length
        )
        index = self._emit_expr(expression.index, scope)
        self._emit_bounds_check(
            index,
            length,
            expression.line,
            self._index_kind(scope, expression.array),
        )
        pointer = self.builder.gep(data, [index])
        if expression.moved_from:
            return self._emit_load_maybe_move(
                pointer, expression.ty, True  # type: ignore[arg-type]
            )
        return self.builder.load(pointer)

    def _emit_unary(
        self, expression: Unary, expr_type: LangType, scope: dict[str, ir.Value]
    ) -> ir.Value:
        if expression.op == "!":
            operand = self._emit_expr(expression.operand, scope)
            return self.builder.xor(operand, ir.Constant(BOOL, 1))

        if not isinstance(expr_type, Type):
            raise RuntimeError("internal compiler error: bad unary minus type")

        operand = expression.operand
        # A literal may be exactly one past the type's maximum (for example
        # -2147483648), so fold the negated literal directly into a constant.
        if isinstance(operand, IntLiteral):
            return self._constant(expr_type, wrap_int(-operand.value, expr_type))
        if isinstance(operand, FloatLiteral):
            return self._constant(expr_type, -operand.value)

        value = self._emit_expr(operand, scope)
        if expr_type in INTEGER_TYPES:
            return self.builder.sub(ir.Constant(IR_TYPES[expr_type], 0), value)
        return self.builder.fneg(value)

    def _emit_binary(
        self, expression: Binary, expr_type: LangType, scope: dict[str, ir.Value]
    ) -> ir.Value:
        op = expression.op

        if op in ("&&", "||"):
            return self._emit_logical(expression, scope)

        if op in COMPARISON_OPERATORS and expression.left.ty is Type.STRING:
            mark = len(self._owned_temps)
            left = self._emit_string_read(expression.left, scope)
            right = self._emit_string_read(expression.right, scope)
            strcmp = self._extern("strcmp", ir.FunctionType(I32, [I8PTR, I8PTR]))
            result = self.builder.call(strcmp, [left, right])
            comparison = self.builder.icmp_signed(op, result, ir.Constant(I32, 0))
            self._release_temps(mark)
            return comparison

        left = self._emit_expr(expression.left, scope)
        right = self._emit_expr(expression.right, scope)

        if op in COMPARISON_OPERATORS:
            operand_type = expression.left.ty
            if operand_type in FLOAT_TYPES:
                if op == "!=":
                    return self.builder.fcmp_unordered("!=", left, right)
                return self.builder.fcmp_ordered(op, left, right)
            return self.builder.icmp_signed(op, left, right)

        if not isinstance(expr_type, Type):
            raise RuntimeError("internal compiler error: bad arithmetic type")
        return self._emit_arithmetic(op, left, right, expr_type)

    def _emit_arithmetic(
        self, op: str, left: ir.Value, right: ir.Value, var_type: LangType
    ) -> ir.Value:
        if not isinstance(var_type, Type):
            raise RuntimeError("internal compiler error: bad arithmetic type")
        if var_type in INTEGER_TYPES:
            return self._emit_int_arithmetic(op, left, right, var_type)
        return self._emit_float_arithmetic(op, left, right, var_type)

    def _emit_int_arithmetic(
        self, op: str, left: ir.Value, right: ir.Value, var_type: Type
    ) -> ir.Value:
        if op == "+":
            return self.builder.add(left, right)
        if op == "-":
            return self.builder.sub(left, right)
        if op == "*":
            return self.builder.mul(left, right)

        ir_type = IR_TYPES[var_type]
        zero = self.builder.icmp_signed("==", right, ir.Constant(ir_type, 0))
        minimum, _ = INT_BOUNDS[var_type]
        overflow = self.builder.and_(
            self.builder.icmp_signed("==", left, ir.Constant(ir_type, minimum)),
            self.builder.icmp_signed("==", right, ir.Constant(ir_type, -1)),
        )
        with self.builder.if_then(self.builder.or_(zero, overflow), likely=False):
            self._emit_trap()

        if op == "/":
            return self.builder.sdiv(left, right)
        return self.builder.srem(left, right)

    def _emit_float_arithmetic(
        self, op: str, left: ir.Value, right: ir.Value, var_type: Type
    ) -> ir.Value:
        if op == "+":
            return self.builder.fadd(left, right)
        if op == "-":
            return self.builder.fsub(left, right)
        if op == "*":
            return self.builder.fmul(left, right)

        ir_type = IR_TYPES[var_type]
        is_zero = self.builder.fcmp_ordered(
            "==", right, ir.Constant(ir_type, 0.0)
        )
        with self.builder.if_then(is_zero, likely=False):
            self._emit_trap()
        return self.builder.fdiv(left, right)

    def _emit_logical(
        self, expression: Binary, scope: dict[str, ir.Value]
    ) -> ir.Value:
        left = self._emit_expr(expression.left, scope)
        rhs_block = self.builder.append_basic_block("logic.rhs")
        short_block = self.builder.append_basic_block("logic.short")
        end_block = self.builder.append_basic_block("logic.end")

        if expression.op == "&&":
            self.builder.cbranch(left, rhs_block, short_block)
            short_value = 0
        else:
            self.builder.cbranch(left, short_block, rhs_block)
            short_value = 1

        self.builder.position_at_end(short_block)
        self.builder.branch(end_block)

        self.builder.position_at_end(rhs_block)
        right = self._emit_expr(expression.right, scope)
        rhs_end = self.builder.block
        self.builder.branch(end_block)

        self.builder.position_at_end(end_block)
        result = self.builder.phi(BOOL)
        result.add_incoming(ir.Constant(BOOL, short_value), short_block)
        result.add_incoming(right, rhs_end)
        return result

    def _emit_builtin_call(
        self, expression: MemberCall, scope: dict[str, ir.Value]
    ) -> ir.Value:
        full_name = expression.builtin_call
        if full_name is None:
            raise RuntimeError("internal compiler error: missing builtin name")
        args = expression.args

        if full_name in INPUT_FORMATS:
            target_type, scan_format = INPUT_FORMATS[full_name]
            return self._emit_input(expression, target_type, scan_format)

        if full_name.startswith("math."):
            return self._emit_math_builtin(
                full_name[len("math.") :], expression, scope
            )
        if full_name.startswith("string."):
            return self._emit_string_builtin(
                full_name[len("string.") :], expression, scope
            )
        if full_name == "io.print":
            raise RuntimeError(
                "internal compiler error: io.print used as an expression value"
            )
        raise RuntimeError(f"internal compiler error: unknown builtin {full_name}")

    def _emit_math_builtin(
        self, name: str, expression: MemberCall, scope: dict[str, ir.Value]
    ) -> ir.Value:
        args = expression.args

        if name == "sqrt":
            value = self._emit_expr(args[0], scope)
            arg_type = args[0].ty
            if not isinstance(arg_type, Type):
                raise RuntimeError("internal compiler error: bad sqrt type")
            intrinsic = self.module.declare_intrinsic(
                "llvm.sqrt", [IR_TYPES[arg_type]]
            )
            return self.builder.call(intrinsic, [value])

        if name == "abs":
            value = self._emit_expr(args[0], scope)
            arg_type = args[0].ty
            if not isinstance(arg_type, Type):
                raise RuntimeError("internal compiler error: bad abs type")
            ir_type = IR_TYPES[arg_type]
            if arg_type in INTEGER_TYPES:
                minimum, _ = INT_BOUNDS[arg_type]
                is_minimum = self.builder.icmp_signed(
                    "==", value, ir.Constant(ir_type, minimum)
                )
                with self.builder.if_then(is_minimum, likely=False):
                    self._emit_trap()
                is_negative = self.builder.icmp_signed(
                    "<", value, ir.Constant(ir_type, 0)
                )
                negated = self.builder.sub(ir.Constant(ir_type, 0), value)
                return self.builder.select(is_negative, negated, value)

            is_negative = self.builder.fcmp_ordered(
                "<", value, ir.Constant(ir_type, 0.0)
            )
            negated = self.builder.fneg(value)
            return self.builder.select(is_negative, negated, value)

        if name in ("min", "max"):
            left = self._emit_expr(args[0], scope)
            right = self._emit_expr(args[1], scope)
            arg_type = args[0].ty
            if not isinstance(arg_type, Type):
                raise RuntimeError("internal compiler error: bad min/max type")
            operator = "<" if name == "min" else ">"
            if arg_type in INTEGER_TYPES:
                condition = self.builder.icmp_signed(operator, left, right)
            else:
                condition = self.builder.fcmp_ordered(operator, left, right)
            return self.builder.select(condition, left, right)

        if name in LIBM_FUNCTIONS:
            values = [self._emit_expr(arg, scope) for arg in args]
            arg_type = args[0].ty
            if not isinstance(arg_type, Type):
                raise RuntimeError("internal compiler error: bad libm type")
            double_name, float_name = LIBM_FUNCTIONS[name]
            c_name = double_name if arg_type is Type.FLOAT_64 else float_name
            ir_type = IR_TYPES[arg_type]
            func = self._extern(
                c_name, ir.FunctionType(ir_type, [ir_type] * len(args))
            )
            return self.builder.call(func, values)

        raise RuntimeError(f"internal compiler error: unknown math builtin {name}")

    def _emit_string_builtin(
        self, name: str, expression: MemberCall, scope: dict[str, VarSlot]
    ) -> ir.Value:
        args = expression.args
        line = expression.line
        strlen = self._extern("strlen", ir.FunctionType(I64, [I8PTR]))
        mark = len(self._owned_temps)

        if name == "length":
            value = self._emit_string_read(args[0], scope)
            result = self.builder.trunc(self.builder.call(strlen, [value]), I32)
            self._release_temps(mark)
            return result

        if name == "isEmpty":
            value = self._emit_string_read(args[0], scope)
            length = self.builder.call(strlen, [value])
            result = self.builder.icmp_signed("==", length, ir.Constant(I64, 0))
            self._release_temps(mark)
            return result

        if name in ("equals", "compare"):
            left = self._emit_string_read(args[0], scope)
            right = self._emit_string_read(args[1], scope)
            strcmp = self._extern("strcmp", ir.FunctionType(I32, [I8PTR, I8PTR]))
            result = self.builder.call(strcmp, [left, right])
            zero = ir.Constant(I32, 0)
            if name == "equals":
                output = self.builder.icmp_signed("==", result, zero)
            else:
                is_negative = self.builder.icmp_signed("<", result, zero)
                is_positive = self.builder.icmp_signed(">", result, zero)
                sign = self.builder.select(
                    is_positive, ir.Constant(I32, 1), zero
                )
                output = self.builder.select(
                    is_negative, ir.Constant(I32, -1), sign
                )
            self._release_temps(mark)
            return output

        if name == "concat":
            left = self._emit_string_read(args[0], scope)
            right = self._emit_string_read(args[1], scope)
            left_length = self.builder.call(strlen, [left])
            right_length = self.builder.call(strlen, [right])
            total = self.builder.add(left_length, right_length)
            size = self.builder.add(total, ir.Constant(I64, 1))
            result = self._emit_alloc(
                size,
                f"runtime error: line {line}: out of memory in string.concat\n",
            )
            self._emit_memcpy(result, left, left_length)
            right_dest = self.builder.gep(result, [left_length])
            self._emit_memcpy(
                right_dest, right, self.builder.add(right_length, ir.Constant(I64, 1))
            )
            self._release_temps(mark)
            return result

        if name == "charAt":
            value = self._emit_string_read(args[0], scope)
            index = self._emit_expr(args[1], scope)
            length = self.builder.call(strlen, [value])
            index64 = self.builder.sext(index, I64)
            too_low = self.builder.icmp_signed("<", index, ir.Constant(I32, 0))
            too_high = self.builder.icmp_signed(">=", index64, length)
            with self.builder.if_then(
                self.builder.or_(too_low, too_high), likely=False
            ):
                self._emit_runtime_error(
                    f"runtime error: line {line}: string.charAt index out of bounds\n"
                )
            character = self.builder.load(self.builder.gep(value, [index64]))
            result = self._emit_alloc(
                ir.Constant(I64, 2),
                f"runtime error: line {line}: out of memory in string.charAt\n",
            )
            self.builder.store(character, self.builder.gep(result, [ir.Constant(I64, 0)]))
            self.builder.store(
                ir.Constant(I8, 0), self.builder.gep(result, [ir.Constant(I64, 1)])
            )
            self._release_temps(mark)
            return result

        if name == "substring":
            value = self._emit_string_read(args[0], scope)
            start = self._emit_expr(args[1], scope)
            take = self._emit_expr(args[2], scope)
            total = self.builder.call(strlen, [value])
            start64 = self.builder.sext(start, I64)
            take64 = self.builder.sext(take, I64)
            end = self.builder.add(start64, take64)
            negative_start = self.builder.icmp_signed(
                "<", start, ir.Constant(I32, 0)
            )
            negative_take = self.builder.icmp_signed(
                "<", take, ir.Constant(I32, 0)
            )
            too_far = self.builder.icmp_signed(">", end, total)
            invalid = self.builder.or_(
                self.builder.or_(negative_start, negative_take), too_far
            )
            with self.builder.if_then(invalid, likely=False):
                self._emit_runtime_error(
                    f"runtime error: line {line}: string.substring range out of bounds\n"
                )
            size = self.builder.add(take64, ir.Constant(I64, 1))
            result = self._emit_alloc(
                size,
                f"runtime error: line {line}: out of memory in string.substring\n",
            )
            source = self.builder.gep(value, [start64])
            self._emit_memcpy(result, source, take64)
            self.builder.store(
                ir.Constant(I8, 0), self.builder.gep(result, [take64])
            )
            self._release_temps(mark)
            return result

        raise RuntimeError(f"internal compiler error: unknown string builtin {name}")

    def _emit_input(
        self, expression: MemberCall, target_type: Type, scan_format: str
    ) -> ir.Value:
        ir_type = IR_TYPES[target_type]
        slot = self.slot_builder.alloca(ir_type, name=f"input.{expression.method}")
        count = self.builder.call(
            self._scanf(), [self._string_ptr(scan_format), slot]
        )
        ok = self.builder.icmp_signed("==", count, ir.Constant(I32, 1))
        failed = self.builder.xor(ok, ir.Constant(BOOL, 1))
        with self.builder.if_then(failed, likely=False):
            self._emit_runtime_error(
                f"runtime error: line {expression.line}: invalid input for "
                f"io.{expression.method}\n"
            )
        return self.builder.load(slot)

    def _emit_cast(self, expression: Cast, scope: dict[str, ir.Value]) -> ir.Value:
        source = expression.value.ty
        target = expression.ty
        if not isinstance(source, Type) or not isinstance(target, Type):
            raise RuntimeError("internal compiler error: bad cast type")

        value = self._emit_expr(expression.value, scope)
        if source is target:
            return value

        source_ir = IR_TYPES[source]
        target_ir = IR_TYPES[target]

        if target is Type.BOOL:
            if source in INTEGER_TYPES:
                return self.builder.icmp_signed(
                    "!=", value, ir.Constant(source_ir, 0)
                )
            if source in FLOAT_TYPES:
                return self.builder.fcmp_unordered(
                    "!=", value, ir.Constant(source_ir, 0.0)
                )

        if source is Type.BOOL:
            if target in INTEGER_TYPES:
                return self.builder.zext(value, target_ir)
            if target in FLOAT_TYPES:
                return self.builder.uitofp(value, target_ir)

        if source in INTEGER_TYPES and target in INTEGER_TYPES:
            if INT_BITS[target] > INT_BITS[source]:
                return self.builder.sext(value, target_ir)
            return self.builder.trunc(value, target_ir)

        if source in INTEGER_TYPES and target in FLOAT_TYPES:
            return self.builder.sitofp(value, target_ir)

        if source in FLOAT_TYPES and target in INTEGER_TYPES:
            return self._emit_float_to_int(value, source, target)

        if source in FLOAT_TYPES and target in FLOAT_TYPES:
            if target is Type.FLOAT_64:
                return self.builder.fpext(value, target_ir)
            return self.builder.fptrunc(value, target_ir)

        raise AssertionError(f"invalid cast from {source} to {target}")

    def _emit_float_to_int(
        self, value: ir.Value, source: Type, target: Type
    ) -> ir.Value:
        double_ir = IR_TYPES[Type.FLOAT_64]
        number = value if source is Type.FLOAT_64 else self.builder.fpext(
            value, double_ir
        )

        # These bounds describe exactly the values whose truncation toward
        # zero fits in the target integer type. NaN fails both comparisons.
        if target is Type.INT:
            lower = self.builder.fcmp_ordered(
                ">", number, ir.Constant(double_ir, -2147483649.0)
            )
            upper = self.builder.fcmp_ordered(
                "<", number, ir.Constant(double_ir, 2147483648.0)
            )
        else:
            lower = self.builder.fcmp_ordered(
                ">=", number, ir.Constant(double_ir, -9223372036854775808.0)
            )
            upper = self.builder.fcmp_ordered(
                "<", number, ir.Constant(double_ir, 9223372036854775808.0)
            )

        in_range = self.builder.and_(lower, upper)
        not_in_range = self.builder.xor(in_range, ir.Constant(BOOL, 1))
        with self.builder.if_then(not_in_range, likely=False):
            self._emit_trap()

        return self.builder.fptosi(number, IR_TYPES[target])


def generate(compilation: Compilation) -> str:
    """Generate LLVM IR for a checked compilation."""
    return Codegen().compile(compilation)
