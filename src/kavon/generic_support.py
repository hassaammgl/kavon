"""Interfaces, constraints, and generic-method support for the type checker.

Kept in a separate module so the main type checker stays focused and small.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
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
    GenericMethodInstance,
    If,
    IncDec,
    Index,
    IndexAssign,
    IntLiteral,
    InterfaceDecl,
    Let,
    MemberAccess,
    MemberCall,
    MethodDecl,
    Program,
    Return,
    Stmt,
    StringLiteral,
    TypeConstraint,
    Unary,
    Variable,
    While,
)
from .errors import CompileError
from .generics import substitute_ast, substitute_type
from .typesys import (
    ArrayType,
    ClassType,
    LangType,
    ListType,
    MapType,
    NUMERIC_TYPES,
    ObjectType,
    PRINTABLE_TYPES,
    QueueType,
    RefType,
    SetType,
    StackType,
    Type,
    Type as ScalarType,
    mangle_type,
)

BUILTIN_CAPABILITIES = frozenset(
    {"Copy", "Clone", "Drop", "Equatable", "Ordered", "Numeric", "Printable"}
)


@dataclass(slots=True)
class InterfaceMethodInfo:
    name: str
    return_type: LangType
    param_types: tuple[LangType, ...]
    is_rw: bool
    line: int


@dataclass(slots=True)
class InterfaceInfo:
    name: str
    canonical_name: str
    declaration: InterfaceDecl
    module_key: str
    file: str | None
    methods: dict[str, InterfaceMethodInfo] = field(default_factory=dict)
    line: int = 0


@dataclass(slots=True)
class GenericMethodInfo:
    module_key: str
    owner_class_name: str
    name: str
    declaration: MethodDecl
    type_params: tuple[str, ...]
    constraints: dict[str, tuple[str, ...]]
    line: int
    file: str | None
    global_scope: dict = field(default_factory=dict)
    kind: str = "method"


@dataclass(frozen=True, slots=True)
class SpecializedGenericMethod:
    codegen_method_name: str
    concrete_types: tuple[LangType, ...]
    return_type: LangType
    param_types: tuple[LangType, ...]
    ref_return: object | None
    method_info: object


class GenericSupportMixin:
    # ------------------------------------------------------------------
    # Interfaces and implementations
    # ------------------------------------------------------------------

    def _collect_interface_declarations(self, program: Program) -> None:
        self._interfaces = {}
        self._interface_decls = {}
        for item in program.items:
            if not isinstance(item, InterfaceDecl):
                continue
            if item.name in self._interfaces:
                raise CompileError(
                    f"interface '{item.name}' defined twice", line=item.line
                )
            names: set[str] = set()
            for method in item.methods:
                if method.name in names:
                    raise CompileError(
                        f"'{method.name}' already declared", line=method.line
                    )
                names.add(method.name)
            canonical = (
                item.name
                if self._module_key == ""
                else f"{self._module_key}.{item.name}"
            )
            info = InterfaceInfo(
                item.name,
                canonical,
                item,
                self._module_key,
                self._current_file,
                line=item.line,
            )
            self._interfaces[item.name] = info
            self._interface_decls[item.name] = item

    def _finalize_interfaces(self) -> None:
        for name, info in self._interfaces.items():
            declaration = info.declaration
            methods: dict[str, InterfaceMethodInfo] = {}
            for method in declaration.methods:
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
                methods[method.name] = InterfaceMethodInfo(
                    method.name,
                    return_type,
                    param_types,
                    method.is_rw,
                    method.line,
                )
            info.methods = methods
            self._all_interfaces[info.canonical_name] = info

    def _split_implementations(
        self, declaration: ClassDecl
    ) -> tuple[frozenset[str], frozenset[str]]:
        traits: set[str] = set()
        interfaces: set[str] = set()
        for name in declaration.traits:
            if name in {"Copy", "Clone", "Drop"}:
                traits.add(name)
            elif name in self._interfaces:
                interfaces.add(self._interfaces[name].canonical_name)
            else:
                raise CompileError(
                    f"unknown trait '{name}'; supported traits are Copy, "
                    "Clone, and Drop",
                    line=declaration.line,
                )
        return frozenset(traits), frozenset(interfaces)

    def _validate_class_interfaces(
        self, info, declaration: ClassDecl
    ) -> None:
        label = self._class_label(info)
        for interface_name in info.interfaces:
            interface = self._all_interfaces.get(interface_name)
            if interface is None:
                continue
            for method_name, required in interface.methods.items():
                actual = info.methods.get(method_name)
                if actual is None:
                    raise CompileError(
                        f"class '{label}' does not implement interface "
                        f"'{interface.name}': missing method '{method_name}'",
                        line=declaration.line,
                    )
                if actual.is_rw != required.is_rw:
                    raise CompileError(
                        f"method '{method_name}' of class '{label}' must be "
                        f"{'rw' if required.is_rw else 'read-only'} to implement "
                        f"interface '{interface.name}'",
                        line=actual.line,
                    )
                if actual.return_type != required.return_type:
                    raise CompileError(
                        f"method '{method_name}' of class '{label}' must return "
                        f"{required.return_type.value}, found "
                        f"{actual.return_type.value} to implement interface "
                        f"'{interface.name}'",
                        line=actual.line,
                    )
                if len(actual.param_types) != len(required.param_types):
                    raise CompileError(
                        f"method '{method_name}' of class '{label}' has the "
                        f"wrong parameter count for interface '{interface.name}'",
                        line=actual.line,
                    )
                for index, (actual_type, required_type) in enumerate(
                    zip(actual.param_types, required.param_types), start=1
                ):
                    if actual_type != required_type:
                        raise CompileError(
                            f"argument {index} of method '{method_name}' of "
                            f"class '{label}' must have type "
                            f"{required_type.value}, found {actual_type.value} "
                            f"to implement interface '{interface.name}'",
                            line=actual.line,
                        )

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------

    def _capability_known(self, capability: str) -> bool:
        return capability in BUILTIN_CAPABILITIES or capability in self._interfaces

    def _normalize_constraints(
        self,
        constraints: Sequence[TypeConstraint],
        allowed_type_params: Sequence[str],
        owner_kind: str,
        owner_name: str,
        owner_line: int,
    ) -> dict[str, tuple[str, ...]]:
        result: dict[str, tuple[str, ...]] = {}
        for constraint in constraints:
            if constraint.type_param not in allowed_type_params:
                raise CompileError(
                    f"constraint type parameter '{constraint.type_param}' is "
                    f"not declared in generic {owner_kind} '{owner_name}' "
                    f"(defined at line {owner_line})",
                    line=constraint.line,
                )
            capabilities: list[str] = []
            for capability in constraint.capabilities:
                if not self._capability_known(capability):
                    raise CompileError(
                        f"unknown constraint capability '{capability}' in "
                        f"generic {owner_kind} '{owner_name}' (defined at line "
                        f"{owner_line})",
                        line=constraint.line,
                    )
                if capability not in capabilities:
                    capabilities.append(capability)
            existing = result.get(constraint.type_param, ())
            result[constraint.type_param] = existing + tuple(
                capability
                for capability in capabilities
                if capability not in existing
            )
        return result

    def _interface_for_capability(self, capability: str):
        return self._interfaces.get(capability)

    def _type_satisfies_capability(
        self, capability: str, lang_type: LangType
    ) -> tuple[bool, str]:
        if lang_type is ScalarType.VOID:
            return False, "void is not a value type"
        if capability == "Copy":
            return self._is_copy_type(lang_type), "type is not Copy"
        if capability == "Clone":
            if isinstance(lang_type, ScalarType):
                return True, ""
            if isinstance(lang_type, (ArrayType, ListType, MapType, SetType, StackType, QueueType, ObjectType)):
                return True, ""
            if isinstance(lang_type, ClassType):
                info = self._all_classes.get(lang_type.name)
                if info is not None and (
                    "Clone" in info.traits or self._is_copy_type(lang_type)
                ):
                    return True, ""
                return False, "class must implement Clone"
            return False, "type cannot be cloned"
        if capability == "Drop":
            if lang_type is ScalarType.STRING:
                return True, ""
            if isinstance(lang_type, ClassType):
                info = self._all_classes.get(lang_type.name)
                if info is not None and "Drop" in info.traits:
                    return True, ""
                return False, "class must implement Drop"
            if isinstance(lang_type, (ArrayType, ListType, MapType, SetType, StackType, QueueType, ObjectType)):
                return True, ""
            return False, "type has no Drop capability"
        if capability == "Equatable":
            return (
                isinstance(lang_type, ScalarType)
                and lang_type in (NUMERIC_TYPES | {ScalarType.BOOL, ScalarType.STRING}),
                "type does not support == / !=",
            )
        if capability == "Ordered":
            return (
                isinstance(lang_type, ScalarType)
                and lang_type in NUMERIC_TYPES,
                "type does not support ordering comparisons",
            )
        if capability == "Numeric":
            return (
                isinstance(lang_type, ScalarType)
                and lang_type in NUMERIC_TYPES,
                "type is not numeric",
            )
        if capability == "Printable":
            return lang_type in PRINTABLE_TYPES, "type is not printable"
        interface = self._interface_for_capability(capability)
        if interface is None:
            return False, f"unknown interface '{capability}'"
        if isinstance(lang_type, ClassType):
            info = self._all_classes.get(lang_type.name)
            if info is not None and interface.canonical_name in info.interfaces:
                return True, ""
            return False, f"class does not implement interface '{capability}'"
        return False, f"type does not implement interface '{capability}'"

    def _check_constraint_satisfaction(
        self,
        constraints: dict[str, tuple[str, ...]],
        mapping: dict[str, LangType],
        owner_kind: str,
        owner_name: str,
        owner_line: int,
        use_line: int,
        file: str | None = None,
    ) -> None:
        for type_param, capabilities in constraints.items():
            concrete = mapping.get(type_param)
            if concrete is None:
                continue
            for capability in capabilities:
                ok, _reason = self._type_satisfies_capability(
                    capability, concrete
                )
                if not ok:
                    raise CompileError(
                        f"type '{concrete.value}' does not satisfy constraint "
                        f"'{type_param}: {capability}' required by generic "
                        f"{owner_kind} '{owner_name}' (defined at line "
                        f"{owner_line})",
                        line=use_line,
                        file=file,
                    )

    # ------------------------------------------------------------------
    # Symbolic body constraint checking
    # ------------------------------------------------------------------

    @staticmethod
    def _is_type_param_type(
        lang_type: LangType | None, type_params: set[str]
    ) -> str | None:
        if (
            isinstance(lang_type, ClassType)
            and not lang_type.type_args
            and lang_type.name in type_params
        ):
            return lang_type.name
        return None

    def _check_generic_body_constraints(
        self,
        body: Sequence[Stmt],
        env: dict[str, LangType],
        type_params: set[str],
        constraints: dict[str, tuple[str, ...]],
        owner_kind: str,
        owner_name: str,
        owner_line: int,
        file: str | None,
    ) -> None:
        checker = _ConstraintBodyChecker(
            self,
            body,
            env,
            type_params,
            constraints,
            owner_kind,
            owner_name,
            owner_line,
            file,
        )
        checker.run()

    # ------------------------------------------------------------------
    # Generic methods
    # ------------------------------------------------------------------

    def _validate_generic_method_declarations(
        self,
        declaration: ClassDecl,
        class_type_params: Sequence[str],
        owner_kind: str,
        owner_name: str,
        owner_line: int,
        file: str | None,
        global_constraints: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        fields = {field.name: field.var_type for field in declaration.fields}
        for method in declaration.methods:
            if not method.type_params:
                if method.constraints:
                    raise CompileError(
                        f"method '{method.name}' of {owner_kind} '{owner_name}' "
                        "has a where clause but no type parameters",
                        line=method.line,
                        file=file,
                    )
                continue
            for type_param in method.type_params:
                if type_param in class_type_params:
                    raise CompileError(
                        f"type parameter '{type_param}' of method "
                        f"'{method.name}' shadows a {owner_kind} type parameter",
                        line=method.line,
                        file=file,
                    )
            method_constraints = self._normalize_constraints(
                method.constraints,
                method.type_params,
                "method",
                method.name,
                method.line,
            )
            combined = dict(global_constraints or {})
            combined.update(method_constraints)
            all_type_params = set(class_type_params) | set(method.type_params)
            env = dict(fields)
            for param in method.params:
                env[param.name] = param.var_type
            self._check_generic_body_constraints(
                method.body,
                env,
                all_type_params,
                combined,
                owner_kind,
                owner_name,
                owner_line,
                file,
            )

    def _register_class_generic_methods(
        self,
        class_info,
        declaration: ClassDecl,
        class_type_params: Sequence[str],
        module_key: str,
        file: str | None,
        global_scope: dict,
    ) -> None:
        class_info.generic_methods = {}
        for method in declaration.methods:
            if not method.type_params:
                continue
            if (
                method.name in class_info.methods
                or method.name in class_info.field_index
                or method.name in class_info.generic_methods
            ):
                raise CompileError(
                    f"'{method.name}' already declared",
                    line=method.line,
                    file=file,
                )
            constraints = self._normalize_constraints(
                method.constraints,
                method.type_params,
                "method",
                method.name,
                method.line,
            )
            class_info.generic_methods[method.name] = GenericMethodInfo(
                module_key,
                class_info.name,
                method.name,
                method,
                method.type_params,
                constraints,
                method.line,
                file,
                dict(global_scope),
            )
            env = {field.name: field.var_type for field in class_info.fields}
            for param in method.params:
                env[param.name] = param.var_type
            self._check_generic_body_constraints(
                method.body,
                env,
                set(method.type_params),
                constraints,
                "method",
                method.name,
                method.line,
                file,
            )

    def _generic_method_display(
        self, info: GenericMethodInfo, concrete_types: tuple[LangType, ...]
    ) -> str:
        rendered = ", ".join(item.value for item in concrete_types)
        return f"{info.name}<{rendered}>"

    def _check_generic_method_call(
        self,
        expression,
        class_info,
        info: GenericMethodInfo,
        scope: dict[str, object],
        consume: bool,
        expected: LangType | None,
        *,
        self_call: bool = False,
        receiver_expr: Expr | None = None,
        symbol=None,
    ) -> LangType:
        line = expression.line
        if len(expression.args) != len(info.declaration.params):
            raise CompileError(
                f"bad call to '{info.name}': expects "
                f"{len(info.declaration.params)} argument(s), found "
                f"{len(expression.args)} (generic method defined at line "
                f"{info.line})",
                line=line,
            )
        concrete_types: list[LangType]
        if expression.type_args:
            if len(expression.type_args) != len(info.type_params):
                raise CompileError(
                    f"generic method '{info.name}' expects "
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
                        f"method '{info.name}' (defined at line {info.line})",
                        line=error.line,
                        file=error.file,
                    ) from None
                if canonical is Type.VOID:
                    raise CompileError(
                        f"cannot use void as type argument {index} of generic "
                        f"method '{info.name}' (defined at line {info.line})",
                        line=line,
                    )
                concrete_types.append(canonical)
        else:
            inferred: dict[str, LangType] = {}
            if (
                self._allow_expected_inference
                and expected is not None
                and not isinstance(expected, RefType)
            ):
                self._unify_generic_pattern(
                    info,
                    info.declaration.return_type,
                    expected,
                    inferred,
                    0,
                    line,
                )
            for index, (arg, param) in enumerate(
                zip(expression.args, info.declaration.params), start=1
            ):
                hint = None
                if inferred:
                    candidate = substitute_type(param.var_type, inferred)
                    if not self._type_contains_param(
                        candidate, info.type_params
                    ):
                        hint = candidate
                self._infer_generic_argument(
                    info,
                    param.var_type,
                    arg,
                    scope,
                    inferred,
                    index,
                    line,
                    expected_hint=hint,
                )
            missing = [
                name for name in info.type_params if name not in inferred
            ]
            if missing:
                joined = ", ".join(missing)
                raise CompileError(
                    f"cannot infer type argument(s) {joined} for generic method "
                    f"'{info.name}'; specify explicit type arguments (defined "
                    f"at line {info.line})",
                    line=line,
                )
            concrete_types = [inferred[name] for name in info.type_params]

        concrete_tuple = tuple(concrete_types)
        spec = self._instantiate_generic_method(
            info, class_info, concrete_tuple, line
        )
        method_info = spec.method_info
        method_name = info.name
        if method_name == "drop" and "Drop" in class_info.traits:
            raise CompileError(
                "'drop' is a lifecycle hook called automatically; it cannot "
                "be called directly",
                line=line,
            )
        display = f"{info.name}<" + ", ".join(
            item.value for item in concrete_tuple
        ) + ">"
        receiver_borrow: dict[str, set[str]] = {}
        receiver_for_ref: Expr | None = None
        if self_call:
            if method_info.is_rw and (
                self._current_method is None or not self._current_method.is_rw
            ):
                current = self._current_method.name if self._current_method else "?"
                raise CompileError(
                    f"cannot call mutating method '{info.name}' inside "
                    f"read-only method '{current}'; declare the method with 'rw'",
                    line=line,
                )
            self._place_borrow_check(
                ("self",), "write" if method_info.is_rw else "read", line
            )
        elif receiver_expr is not None:
            if method_info.is_rw:
                self._ensure_mutable_place(receiver_expr, scope, line)
            self._check_receiver_access(
                expression,
                None,
                receiver_expr,
                "write" if method_info.is_rw else "read",
                scope,
            )
            roots = self._place_root_names(receiver_expr)
            receiver_borrow = (
                {"initial_rw": roots}
                if method_info.is_rw
                else {"initial_ro": roots}
            )
            receiver_for_ref = receiver_expr
        else:
            if method_info.is_rw and not symbol.mutable:
                raise CompileError(
                    f"cannot call mutating method '{info.name}' on read-only "
                    f"'{expression.object}', declare it with 'rw'",
                    line=line,
                )
            self._check_receiver_access(
                expression,
                symbol,
                None,
                "write" if method_info.is_rw else "read",
                scope,
            )
            receiver_borrow = (
                {"initial_rw": {expression.object}}
                if method_info.is_rw
                else {"initial_ro": {expression.object}}
            )
            receiver_for_ref = Variable(expression.object, line)
        try:
            self._check_call_arguments(
                display,
                expression.args,
                spec.param_types,
                scope,
                line,
                **receiver_borrow,
            )
        except CompileError as error:
            raise CompileError(
                f"{error.message} (generic method '{info.name}' defined at "
                f"line {info.line})",
                line=error.line,
                file=error.file,
            ) from None
        expression.type_args = list(concrete_tuple)
        expression.ty = spec.return_type
        if isinstance(expression, Call):
            expression.self_method = True
            expression.name = spec.codegen_method_name
        else:
            expression.class_name = class_info.name
            expression.method = spec.codegen_method_name
        return self._finish_reference_call(
            expression,
            spec.return_type,
            spec.ref_return,
            receiver_for_ref if not self_call else None,
            scope,
            consume,
        )

    def _instantiate_generic_method(
        self,
        info: GenericMethodInfo,
        class_info,
        concrete_types: tuple[LangType, ...],
        call_line: int,
    ) -> SpecializedGenericMethod:
        key = (
            info.module_key,
            info.owner_class_name,
            info.name,
            concrete_types,
        )
        cached = self._generic_method_cache.get(key)
        if cached is not None:
            return cached
        display = self._generic_method_display(info, concrete_types)
        for active_key, _active in self._generic_method_stack:
            if (
                active_key[0] == info.module_key
                and active_key[1] == info.owner_class_name
                and active_key[2] == info.name
            ):
                chain = " -> ".join(
                    [item for _, item in self._generic_method_stack] + [display]
                )
                raise CompileError(
                    f"cyclic generic method instantiation: {chain} (defined at "
                    f"line {info.line})",
                    line=call_line,
                )
        mapping = {
            name: value for name, value in zip(info.type_params, concrete_types)
        }
        declaration = copy.deepcopy(info.declaration)
        substitute_ast(declaration, mapping)
        declaration.type_params = ()
        declaration.constraints = ()
        method_key = (
            f"{info.name}$g$"
            + "__".join(mangle_type(item) for item in concrete_types)
        )
        declaration.name = method_key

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
        same_module = info.module_key == self._module_key
        if same_module:
            target_scope = info.global_scope or self._current_global_scope
        else:
            self._module_key = info.module_key
            self._current_file = info.file
            self._imported_names = self._module_imports.get(
                info.module_key, set()
            )
            self._functions = self._module_functions.get(info.module_key, {})
            self._generics = self._module_generics.get(info.module_key, {})
            self._generic_classes = self._module_generic_classes.get(
                info.module_key, {}
            )
            self._classes = self._module_classes.get(info.module_key, {})
            self._interfaces = self._module_interfaces.get(info.module_key, {})
            target_scope = info.global_scope or self._module_consts.get(
                info.module_key, {}
            )
        self._current_global_scope = target_scope
        spec: SpecializedGenericMethod | None = None
        try:
            self._generic_method_stack.append((key, display))
            try:
                self._check_constraint_satisfaction(
                    info.constraints,
                    mapping,
                    "method",
                    info.name,
                    info.line,
                    call_line,
                    info.file,
                )
                return_type = self._canonicalize_type(
                    declaration.return_type, declaration.line
                )
                if isinstance(return_type, ArrayType) and return_type.length is None:
                    raise CompileError(
                        "fixed-array return types must use ref int[]",
                        line=declaration.line,
                    )
                param_types = tuple(
                    self._canonicalize_param_type(param.var_type, declaration.line)
                    for param in declaration.params
                )
                declaration.return_type = return_type
                for param, param_type in zip(declaration.params, param_types):
                    param.var_type = param_type
                ref_return = self._resolve_ref_return(
                    return_type,
                    param_types,
                    True,
                    info.line,
                    f"method '{display}'",
                )
            except CompileError as error:
                raise CompileError(
                    f"{error.message} [while instantiating generic method "
                    f"'{display}' (defined at line {info.line}) from call at "
                    f"line {call_line}]",
                    line=error.line,
                    file=error.file or info.file,
                ) from None
            method_info = self._make_method_info(
                method_key,
                return_type,
                param_types,
                declaration.is_rw,
                declaration.line,
                ref_return,
            )
            spec = SpecializedGenericMethod(
                method_key,
                concrete_types,
                return_type,
                param_types,
                ref_return,
                method_info,
            )
            self._generic_method_cache[key] = spec
            try:
                self._check_method(
                    class_info, method_info, declaration, target_scope
                )
            except CompileError as error:
                self._generic_method_cache.pop(key, None)
                if "[while instantiating generic method" in error.message:
                    raise
                raise CompileError(
                    f"{error.message} [while instantiating generic method "
                    f"'{display}' (defined at line {info.line}) from call at "
                    f"line {call_line}]",
                    line=error.line,
                    file=error.file or info.file,
                ) from None
            self.compilation.generic_method_instances.append(
                GenericMethodInstance(
                    info.module_key,
                    class_info.name,
                    info.name,
                    method_key,
                    concrete_types,
                    declaration,
                    info.line,
                )
            )
        finally:
            if self._generic_method_stack and self._generic_method_stack[-1][0] == key:
                self._generic_method_stack.pop()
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

    @staticmethod
    def _make_method_info(
        name: str,
        return_type: LangType,
        param_types: tuple[LangType, ...],
        is_rw: bool,
        line: int,
        ref_return,
    ):
        from .typechecker import MethodInfo

        return MethodInfo(
            name, return_type, param_types, is_rw, line, ref_return
        )


class _ConstraintBodyChecker:
    def __init__(
        self,
        tc,
        body: Sequence[Stmt],
        env: dict[str, LangType],
        type_params: set[str],
        constraints: dict[str, tuple[str, ...]],
        owner_kind: str,
        owner_name: str,
        owner_line: int,
        file: str | None,
    ) -> None:
        self.tc = tc
        self.body = body
        self.env = env
        self.type_params = type_params
        self.constraints = constraints
        self.owner_kind = owner_kind
        self.owner_name = owner_name
        self.owner_line = owner_line
        self.file = file

    def _error(self, message: str, line: int) -> CompileError:
        return CompileError(
            f"{message} in generic {self.owner_kind} '{self.owner_name}' "
            f"(defined at line {self.owner_line})",
            line=line,
            file=self.file,
        )

    def _tp(self, lang_type: LangType | None) -> str | None:
        return GenericSupportMixin._is_type_param_type(
            lang_type, self.type_params
        )

    def _require(self, lang_type: LangType | None, capability: str, line: int, usage: str) -> None:
        tp = self._tp(lang_type)
        if tp is None:
            return
        if tp not in self.constraints:
            return
        caps = self.constraints[tp]
        if capability not in caps:
            raise self._error(
                f"type parameter '{tp}' requires capability '{capability}' "
                f"for {usage}",
                line,
            )

    def run(self) -> None:
        for statement in self.body:
            self._stmt(statement, dict(self.env))

    def _stmt(self, stmt: Stmt, env: dict[str, LangType]) -> None:
        if isinstance(stmt, Let):
            self._expr(stmt.value, env)
            env[stmt.name] = stmt.var_type
        elif isinstance(stmt, ConstDecl):
            self._expr(stmt.value, env)
        elif isinstance(stmt, Assign):
            self._expr(stmt.value, env)
        elif isinstance(stmt, CompoundAssign):
            target = env.get(stmt.name)
            self._require(target, "Numeric", stmt.line, f"operator '{stmt.op}'")
            self._expr(stmt.value, env)
        elif isinstance(stmt, IncDec):
            self._require(env.get(stmt.name), "Numeric", stmt.line, f"operator '{stmt.op}'")
        elif isinstance(stmt, FieldAssign):
            self._expr(stmt.value, env)
        elif isinstance(stmt, IndexAssign):
            self._expr(stmt.index, env)
            self._expr(stmt.value, env)
        elif isinstance(stmt, ExprStmt):
            self._expr(stmt.expression, env)
        elif isinstance(stmt, Return):
            if stmt.value is not None:
                self._expr(stmt.value, env)
        elif isinstance(stmt, If):
            self._expr(stmt.condition, env)
            for item in stmt.then_body:
                self._stmt(item, dict(env))
            for item in stmt.else_body:
                self._stmt(item, dict(env))
        elif isinstance(stmt, While):
            self._expr(stmt.condition, env)
            for item in stmt.body:
                self._stmt(item, dict(env))
        elif isinstance(stmt, For):
            child = dict(env)
            if stmt.init is not None:
                self._stmt(stmt.init, child)
            if stmt.condition is not None:
                self._expr(stmt.condition, child)
            if stmt.step is not None:
                self._stmt(stmt.step, child)
            for item in stmt.body:
                self._stmt(item, dict(child))

    def _expr(self, expr: Expr, env: dict[str, LangType]) -> LangType | None:
        if isinstance(expr, Variable):
            return env.get(expr.name)
        if isinstance(expr, IntLiteral):
            return Type.INT
        if isinstance(expr, FloatLiteral):
            return Type.FLOAT
        if isinstance(expr, BoolLiteral):
            return Type.BOOL
        if isinstance(expr, StringLiteral):
            return Type.STRING
        if isinstance(expr, ArrayLiteral):
            element = None
            for item in expr.elements:
                element = self._expr(item, env) or element
            return ListType(element) if element is not None else None
        if isinstance(expr, Borrow):
            return self._expr(expr.operand, env)
        if isinstance(expr, Unary):
            operand = self._expr(expr.operand, env)
            if expr.op == "-":
                self._require(operand, "Numeric", expr.line, "unary '-'")
            return operand
        if isinstance(expr, Cast):
            self._expr(expr.value, env)
            return expr.target
        if isinstance(expr, Binary):
            left = self._expr(expr.left, env)
            if expr.op in ("+", "-", "*", "/", "%"):
                self._require(left, "Numeric", expr.line, f"operator '{expr.op}'")
            elif expr.op in ("<", ">", "<=", ">="):
                self._require(left, "Ordered", expr.line, f"operator '{expr.op}'")
            elif expr.op in ("==", "!="):
                self._require(left, "Equatable", expr.line, f"operator '{expr.op}'")
            self._expr(expr.right, env)
            return Type.BOOL if expr.op in COMPARISON_OPS else left
        if isinstance(expr, Call):
            if expr.name == "clone" and len(expr.args) == 1:
                arg_type = self._expr(expr.args[0], env)
                self._require(arg_type, "Clone", expr.line, "clone(x)")
                return arg_type
            for arg in expr.args:
                self._expr(arg, env)
            return None
        if isinstance(expr, MemberAccess):
            if expr.receiver is not None:
                self._expr(expr.receiver, env)
            else:
                obj_type = env.get(expr.object)
                tp = self._tp(obj_type)
                if tp is not None and tp in self.constraints:
                    raise self._error(
                        f"type parameter '{tp}' has no field "
                        f"'{expr.member}' under its constraints",
                        expr.line,
                    )
            return None
        if isinstance(expr, Index):
            if expr.receiver is not None:
                container_type = self._expr(expr.receiver, env)
            else:
                container_type = env.get(expr.array)
            self._expr(expr.index, env)
            if isinstance(container_type, RefType):
                container_type = container_type.target
            if isinstance(container_type, ArrayType):
                return container_type.element
            if isinstance(container_type, (ListType, StackType, QueueType)):
                return container_type.element
            return None
        if isinstance(expr, MemberCall):
            if expr.object in self.tc._imported_names and expr.object == "io" and expr.method == "print":
                for arg in expr.args:
                    arg_type = self._expr(arg, env)
                    self._require(arg_type, "Printable", expr.line, "io.print")
                return Type.VOID
            receiver_type = None
            if expr.receiver is not None:
                receiver_type = self._expr(expr.receiver, env)
            else:
                receiver_type = env.get(expr.object)
            tp = self._tp(receiver_type)
            if tp is not None and tp in self.constraints:
                caps = self.constraints[tp]
                interface_method = None
                for capability in caps:
                    interface = self.tc._interface_for_capability(capability)
                    if interface is not None and expr.method in interface.methods:
                        interface_method = interface.methods[expr.method]
                        break
                if interface_method is None:
                    raise self._error(
                        f"type parameter '{tp}' requires an interface providing "
                        f"method '{expr.method}'",
                        expr.line,
                    )
                if len(expr.args) != len(interface_method.param_types):
                    raise self._error(
                        f"method '{expr.method}' of type parameter '{tp}' "
                        f"expects {len(interface_method.param_types)} argument(s), "
                        f"found {len(expr.args)}",
                        expr.line,
                    )
                for arg in expr.args:
                    self._expr(arg, env)
                return interface_method.return_type
            for arg in expr.args:
                self._expr(arg, env)
            return None
        return None


COMPARISON_OPS = frozenset({"==", "!=", "<", ">", "<=", ">="})
