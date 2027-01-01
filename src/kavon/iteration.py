"""For-of iteration type checking and LLVM codegen support."""

from __future__ import annotations

from .ast_nodes import Expr, ForOf, Index, MemberAccess, Variable
from .errors import CompileError
from .typesys import (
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
)


class IterationTypeCheckMixin:
    def _for_of_descriptor(
        self, statement: ForOf, scope: dict[str, object]
    ) -> tuple[str, LangType]:
        iterable = statement.iterable
        iter_type = self._check_expr(iterable, scope, consume=False)
        if isinstance(iter_type, ArrayType):
            return "sequence", iter_type.element
        if isinstance(iter_type, (ListType, StackType, QueueType)):
            return "sequence", iter_type.element
        if isinstance(iter_type, SetType):
            return "map_snapshot", iter_type.element
        if isinstance(iter_type, MapType):
            return "map_snapshot", iter_type.key
        if isinstance(iter_type, ObjectType):
            return "map_snapshot", Type.STRING
        if isinstance(iter_type, ClassType):
            info = self._all_classes.get(iter_type.name)
            has_next = info.methods.get("hasNext") if info is not None else None
            next_method = info.methods.get("next") if info is not None else None
            if (
                has_next is not None
                and next_method is not None
                and not has_next.param_types
                and not next_method.param_types
                and has_next.return_type is Type.BOOL
                and next_method.return_type is not Type.VOID
            ):
                is_place = isinstance(
                    iterable, (Variable, MemberAccess, Index)
                )
                if is_place and (has_next.is_rw or next_method.is_rw):
                    self._ensure_mutable_place(iterable, scope, statement.line)
                return "protocol", next_method.return_type
            if info is not None:
                iterator_method = info.methods.get("iterator")
                if (
                    iterator_method is not None
                    and not iterator_method.param_types
                    and isinstance(iterator_method.return_type, ClassType)
                ):
                    iter_info = self._all_classes.get(
                        iterator_method.return_type.name
                    )
                    iter_has_next = (
                        iter_info.methods.get("hasNext")
                        if iter_info is not None
                        else None
                    )
                    iter_next = (
                        iter_info.methods.get("next")
                        if iter_info is not None
                        else None
                    )
                    if (
                        iter_has_next is not None
                        and iter_next is not None
                        and not iter_has_next.param_types
                        and not iter_next.param_types
                        and iter_has_next.return_type is Type.BOOL
                        and iter_next.return_type is not Type.VOID
                    ):
                        is_place = isinstance(
                            iterable, (Variable, MemberAccess, Index)
                        )
                        if is_place and iterator_method.is_rw:
                            self._ensure_mutable_place(
                                iterable, scope, statement.line
                            )
                        statement.iterator_type = iterator_method.return_type
                        return "protocol", iter_next.return_type
            raise CompileError(
                f"type {iter_type.value} is not iterable; expected array/list/set/"
                "stack/queue/map/object or a class with hasNext()/next() "
                "or iterator()",
                line=statement.line,
            )
        raise CompileError(
            f"type {iter_type.value} is not iterable",
            line=statement.line,
        )

    def _check_for_of_statement(
        self, statement: ForOf, scope: dict[str, object], return_type: LangType
    ) -> str | None:
        kind, element_type = self._for_of_descriptor(statement, scope)
        if statement.var_type is not None:
            declared = self._canonicalize_type(
                statement.var_type, statement.line
            )
            if declared != element_type:
                raise CompileError(
                    f"for-of variable '{statement.name}' must have type "
                    f"{element_type.value}, found {declared.value}",
                    line=statement.line,
                )
            statement.var_type = declared
            element_type = declared
        else:
            statement.var_type = element_type
        statement.element_type = element_type
        statement.iterable_kind = kind
        if self._name_taken(statement.name, scope):
            raise CompileError(
                f"'{statement.name}' already declared", line=statement.line
            )
        is_place = isinstance(
            statement.iterable, (Variable, MemberAccess, Index)
        )
        place = (
            self._place_path(statement.iterable, scope)
            if kind != "protocol" and is_place
            else None
        )
        self._borrow_scopes.append([])
        if place is not None:
            self._add_borrow(place, False, "for-of", statement.line)
        try:
            from .typechecker import Symbol

            for_scope = self._clone_scope(scope)
            for_scope[statement.name] = Symbol(
                element_type, mutable=statement.mutable
            )
            frame = self._new_loop_frame()
            self._loop_states.append(frame)
            self._loop_depth += 1
            try:
                _body_term, body_scope = self._check_block(
                    statement.body, for_scope, return_type
                )
            finally:
                self._loop_depth -= 1
                self._loop_states.pop()
            self._merge_loop_result(scope, body_scope, frame)
            return None
        finally:
            self._borrow_scopes.pop()

    @staticmethod
    def _new_loop_frame():
        from .typechecker import LoopFrame

        return LoopFrame()


class IterationCodegenMixin:
    def _emit_for_of(self, statement: ForOf, scope) -> None:
        import llvmlite.ir as ir
        from .codegen import LoopTargets, VarSlot

        elem_type = statement.element_type
        assert elem_type is not None
        kind = statement.iterable_kind
        line = statement.line
        i32 = ir.IntType(32)
        zero32 = ir.Constant(i32, 0)
        one32 = ir.Constant(i32, 1)

        for_scope = dict(scope)
        loop_base_depth = len(self.cleanup_groups)
        self.cleanup_groups.append([])
        loop_group = self.cleanup_groups[-1]
        loop_group_depth = len(self.cleanup_groups)

        index_slot = self.slot_builder.alloca(i32, name="forof.index")
        self.builder.store(zero32, index_slot)
        limit_slot = None
        data_ptr = None
        receiver_ptr = None
        has_next_fn = None
        next_fn = None

        if kind == "protocol":
            source_type = statement.iterable.ty
            assert isinstance(source_type, ClassType)
            iter_type = statement.iterator_type or source_type
            assert isinstance(iter_type, ClassType)
            if statement.iterator_type is not None:
                if self._is_lvalue_expression(statement.iterable):
                    source_ptr = self._emit_lvalue_pointer(
                        statement.iterable, scope
                    )
                else:
                    value = self._emit_expr(statement.iterable, scope)
                    slot = self.slot_builder.alloca(
                        self._ir_type(source_type), name="forof.source"
                    )
                    self.builder.store(value, slot)
                    if self._is_owning_type(source_type):
                        loop_group.append(
                            (
                                VarSlot(slot, self._ir_type(source_type), False, source_type),
                                source_type,
                            )
                        )
                    source_ptr = slot
                iterator_value = self.builder.call(
                    self.methods[(source_type.name, "iterator")], [source_ptr]
                )
                slot = self.slot_builder.alloca(
                    self._ir_type(iter_type), name="forof.iterator"
                )
                self.builder.store(iterator_value, slot)
                if self._is_owning_type(iter_type):
                    loop_group.append(
                        (
                            VarSlot(slot, self._ir_type(iter_type), False, iter_type),
                            iter_type,
                        )
                    )
                receiver_ptr = slot
            elif self._is_lvalue_expression(statement.iterable):
                receiver_ptr = self._emit_lvalue_pointer(
                    statement.iterable, scope
                )
            else:
                value = self._emit_expr(statement.iterable, scope)
                slot = self.slot_builder.alloca(
                    self._ir_type(iter_type), name="forof.iterator"
                )
                self.builder.store(value, slot)
                if self._is_owning_type(iter_type):
                    loop_group.append(
                        (
                            VarSlot(slot, self._ir_type(iter_type), False, iter_type),
                            iter_type,
                        )
                    )
                receiver_ptr = slot
            has_next_fn = self.methods[(iter_type.name, "hasNext")]
            next_fn = self.methods[(iter_type.name, "next")]
        else:
            source_type = statement.iterable.ty
            if self._is_lvalue_expression(statement.iterable):
                source_ptr = self._emit_lvalue_pointer(
                    statement.iterable, scope
                )
            else:
                value = self._emit_expr(statement.iterable, scope)
                slot = self.slot_builder.alloca(
                    self._ir_type(source_type), name="forof.source"
                )
                self.builder.store(value, slot)
                if self._is_owning_type(source_type):
                    loop_group.append(
                        (
                            VarSlot(slot, self._ir_type(source_type), False, source_type),
                            source_type,
                        )
                    )
                source_ptr = slot
            if kind == "map_snapshot":
                assert isinstance(
                    source_type, (MapType, ObjectType, SetType)
                )
                snapshot = self._emit_map_to_list(
                    source_ptr, source_type, want_key=True, line=line
                )
                list_type = ListType(elem_type)
                snap_slot = self.slot_builder.alloca(
                    self._ir_type(list_type), name="forof.snapshot"
                )
                self.builder.store(snapshot, snap_slot)
                loop_group.append(
                    (
                        VarSlot(
                            snap_slot, self._ir_type(list_type), False, list_type
                        ),
                        list_type,
                    )
                )
                data_ptr, length = self._sequence_parts_from_pointer(
                    snap_slot, list_type
                )
            else:
                data_ptr, length = self._sequence_parts_from_pointer(
                    source_ptr, source_type
                )
            limit_slot = self.slot_builder.alloca(i32, name="forof.limit")
            self.builder.store(length, limit_slot)

        test_block = self.builder.append_basic_block("forof.test")
        body_block = self.builder.append_basic_block("forof.body")
        inc_block = self.builder.append_basic_block("forof.inc")
        end_block = self.builder.append_basic_block("forof.end")
        self.builder.branch(test_block)
        self.builder.position_at_end(test_block)
        if kind == "protocol":
            condition = self.builder.call(has_next_fn, [receiver_ptr])
        else:
            index = self.builder.load(index_slot)
            limit = self.builder.load(limit_slot)
            condition = self.builder.icmp_signed("<", index, limit)
        self.builder.cbranch(condition, body_block, end_block)

        self.builder.position_at_end(body_block)
        if kind == "protocol":
            element_value = self.builder.call(next_fn, [receiver_ptr])
        else:
            index = self.builder.load(index_slot)
            element_ptr = self.builder.gep(data_ptr, [index])
            if self._is_owning_type(elem_type):
                element_value = self._emit_clone_value_from_address(
                    element_ptr, elem_type, line
                )
            else:
                element_value = self.builder.load(element_ptr)

        elem_ir = self._ir_type(elem_type)
        loop_slot = self._declare(
            for_scope,
            statement.name,
            elem_ir,
            element_value,
            elem_type,
        )
        body_group: list[tuple[VarSlot, LangType | None]] = []
        self.cleanup_groups.append(body_group)
        if self._is_owning_type(elem_type):
            body_group.append((loop_slot, elem_type))
        self.loop_stack.append(
            LoopTargets(end_block, inc_block, loop_group_depth, loop_group_depth)
        )
        try:
            for child in statement.body:
                if self.builder.block.is_terminated:
                    raise RuntimeError(
                        "internal compiler error: unreachable statement passed the type checker"
                    )
                self._emit_statement(child, for_scope)
            if not self.builder.block.is_terminated:
                self._emit_drops_for_group(body_group)
        finally:
            self.loop_stack.pop()
            self.cleanup_groups.pop()
        if not self.builder.block.is_terminated:
            self.builder.branch(inc_block)

        self.builder.position_at_end(inc_block)
        index = self.builder.load(index_slot)
        self.builder.store(self.builder.add(index, one32), index_slot)
        self.builder.branch(test_block)

        self.builder.position_at_end(end_block)
        self._emit_drops_for_group(loop_group)
        self.cleanup_groups.pop()
