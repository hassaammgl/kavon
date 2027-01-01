"""Recursive-descent parser: converts tokens into an AST."""

from __future__ import annotations

from typing import NoReturn, Sequence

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
    FieldDecl,
    FloatLiteral,
    For,
    ForOf,
    Function,
    If,
    Import,
    IncDec,
    Index,
    IndexAssign,
    InterfaceDecl,
    InterfaceMethodDecl,
    IntLiteral,
    Let,
    MemberAccess,
    MemberCall,
    MethodDecl,
    Param,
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
from .tokens import Token, TokenKind
from .typesys import (
    TYPE_NAMES,
    ArrayType,
    ClassType,
    LangType,
    RefType,
    Type,
    ListType,
    MapType,
    ObjectType,
    QueueType,
    SetType,
    StackType,
)

COLLECTION_TYPE_KEYWORDS = frozenset(
    {"list", "map", "hashmap", "set", "stack", "queue", "object"}
)

PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "==": 3,
    "!=": 3,
    "<": 4,
    ">": 4,
    "<=": 4,
    ">=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
    "%": 6,
}

COMPOUND_OPERATORS = frozenset({"+=", "-=", "*=", "/=", "%="})


class Parser:
    def __init__(self, tokens: Sequence[Token]) -> None:
        self.tokens = list(tokens)
        self.index = 0

    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    def _peek(self, offset: int = 1) -> Token:
        index = min(self.index + offset, len(self.tokens) - 1)
        return self.tokens[index]

    def _is_keyword(self, text: str) -> bool:
        return self.current.kind is TokenKind.KEYWORD and self.current.text == text

    def _is_operator(self, text: str) -> bool:
        return (
            self.current.kind is TokenKind.OPERATOR
            and self.current.text == text
        )

    def _error(self, message: str) -> NoReturn:
        raise CompileError(message, self.current.line)

    def _accept(self, text: str) -> bool:
        token = self.current
        if token.kind in (TokenKind.OPERATOR, TokenKind.KEYWORD) and token.text == text:
            self.index += 1
            return True
        return False

    def _expect(self, text: str) -> None:
        if not self._accept(text):
            self._error(f"expected '{text}', found '{self.current.text}'")

    def _name(self) -> str:
        token = self.current
        if token.kind is not TokenKind.NAME:
            self._error(f"expected a name, found '{token.text}'")
        self.index += 1
        return token.text

    def _member_name(self) -> str:
        token = self.current
        if token.kind not in (TokenKind.NAME, TokenKind.KEYWORD):
            self._error(f"expected a name, found '{token.text}'")
        self.index += 1
        return token.text

    def _is_collection_type_keyword(self) -> bool:
        return (
            self.current.kind is TokenKind.KEYWORD
            and self.current.text in COLLECTION_TYPE_KEYWORDS
        )

    def _parse_named_type_args(self) -> tuple[LangType, ...]:
        """Parse ``<T, U>`` after an already-consumed class/type name."""
        if not self._accept("<"):
            return ()
        if self._accept(">"):
            self._error("expected a type argument")
        args = [self._parse_type_argument()]
        while self._accept(","):
            args.append(self._parse_type_argument())
        self._expect(">")
        return tuple(args)

    def _parse_qualified_type_name(self) -> str:
        parts = [self._name()]
        while self._accept("."):
            parts.append(self._name())
        return ".".join(parts)

    def _parse_type_argument(self) -> LangType:
        """Parse a type inside generic angle brackets."""
        token = self.current
        if token.kind is TokenKind.KEYWORD and token.text in TYPE_NAMES:
            self.index += 1
            base: LangType = TYPE_NAMES[token.text]
        elif self._is_collection_type_keyword():
            base = self._parse_collection_type()
        elif token.kind is TokenKind.NAME:
            base = ClassType(
                self._parse_qualified_type_name(),
                self._parse_named_type_args(),
            )
        else:
            self._error(f"expected a type, found '{token.text}'")
        while self._is_operator("["):
            self.index += 1
            self._expect("]")
            base = ArrayType(base)
        return base

    def _parse_collection_type(self) -> LangType:
        keyword = self.current.text
        if keyword == "list":
            self._expect("list")
            self._expect("<")
            element = self._parse_type_argument()
            self._expect(">")
            return ListType(element)
        if keyword in ("map", "hashmap"):
            self.index += 1
            self._expect("<")
            key = self._parse_type_argument()
            self._expect(",")
            value = self._parse_type_argument()
            self._expect(">")
            return MapType(key, value)
        if keyword == "set":
            self._expect("set")
            self._expect("<")
            element = self._parse_type_argument()
            self._expect(">")
            return SetType(element)
        if keyword == "stack":
            self._expect("stack")
            self._expect("<")
            element = self._parse_type_argument()
            self._expect(">")
            return StackType(element)
        if keyword == "queue":
            self._expect("queue")
            self._expect("<")
            element = self._parse_type_argument()
            self._expect(">")
            return QueueType(element)
        self._expect("object")
        self._expect("<")
        element = self._parse_type_argument()
        self._expect(">")
        return ObjectType(element)

    def _parse_list_type(self) -> LangType:
        # Backward-compatible helper name.
        return self._parse_collection_type()

    def _parse_type(self) -> LangType:
        token = self.current
        if token.kind is TokenKind.KEYWORD and token.text in TYPE_NAMES:
            self.index += 1
            return TYPE_NAMES[token.text]
        if self._is_collection_type_keyword():
            return self._parse_collection_type()
        self._error(f"expected a type, found '{token.text}'")

    def _parse_reference_target(self) -> LangType:
        """Parse the target type after ``&``/``&rw`` in a parameter."""
        token = self.current
        if token.kind is TokenKind.KEYWORD and token.text in TYPE_NAMES:
            base = TYPE_NAMES[token.text]
            self.index += 1
            if self._is_operator("["):
                self.index += 1
                self._expect("]")
                return ArrayType(base)
            return base
        if self._is_collection_type_keyword():
            base = self._parse_collection_type()
            if self._is_operator("["):
                self.index += 1
                self._expect("]")
                return ArrayType(base)
            return base
        if token.kind is TokenKind.NAME:
            base = ClassType(
                self._parse_qualified_type_name(),
                self._parse_named_type_args(),
            )
            while self._is_operator("["):
                self.index += 1
                self._expect("]")
                base = ArrayType(base)
            return base
        self._error(f"expected a type, found '{token.text}'")

    def _parse_optional_lifetime(self) -> str | None:
        if not self._accept("<"):
            return None
        token = self.current
        if token.kind is not TokenKind.NAME:
            self._error(f"expected a lifetime name, found '{token.text}'")
        self.index += 1
        self._expect(">")
        return token.text

    def _parse_ref_type(self, mutable: bool) -> RefType:
        lifetime = self._parse_optional_lifetime()
        return RefType(
            self._parse_reference_target(), mutable, True, lifetime
        )

    def _parse_return_type(self) -> LangType:
        if self._is_keyword("ref"):
            self.index += 1
            return self._parse_ref_type(False)
        if (
            (self._is_keyword("rw") or self._is_keyword("ro"))
            and self._peek().kind is TokenKind.KEYWORD
            and self._peek().text == "ref"
        ):
            mutable = self.current.text == "rw"
            self.index += 2
            return self._parse_ref_type(mutable)
        if self._is_keyword("void"):
            self.index += 1
            return Type.VOID
        return self._parse_variable_type()

    def _parse_param(self) -> Param:
        if self._is_keyword("ref"):
            self.index += 1
            param_type: LangType = self._parse_ref_type(False)
        elif (
            (self._is_keyword("rw") or self._is_keyword("ro"))
            and self._peek().kind is TokenKind.KEYWORD
            and self._peek().text == "ref"
        ):
            mutable = self.current.text == "rw"
            self.index += 2
            param_type = self._parse_ref_type(mutable)
        else:
            param_type = self._parse_variable_type()
        return Param(self._name(), param_type)

    def _parse_variable_type(self) -> LangType:
        """Parse a local variable type: built-in (or ``T[]``) or a class name."""
        token = self.current
        if token.kind is TokenKind.KEYWORD and token.text in TYPE_NAMES:
            base = TYPE_NAMES[token.text]
            self.index += 1
            if self._is_operator("["):
                self.index += 1
                self._expect("]")
                return ArrayType(base)
            return base
        if self._is_collection_type_keyword():
            collection_type = self._parse_collection_type()
            if self._is_operator("["):
                self.index += 1
                self._expect("]")
                return ArrayType(collection_type)
            return collection_type
        if token.kind is TokenKind.NAME:
            base = ClassType(
                self._parse_qualified_type_name(),
                self._parse_named_type_args(),
            )
            while self._is_operator("["):
                self.index += 1
                self._expect("]")
                base = ArrayType(base)
            if self.current.kind is not TokenKind.NAME:
                raise CompileError(
                    f"expected a type, found '{token.text}'", line=token.line
                )
            return base
        self._error(f"expected a type, found '{token.text}'")

    def _is_type_start(self) -> bool:
        token = self.current
        if token.kind is TokenKind.KEYWORD and (
            token.text in TYPE_NAMES or token.text in COLLECTION_TYPE_KEYWORDS
        ):
            return True
        if token.kind is not TokenKind.NAME:
            return False
        saved = self.index
        try:
            self._parse_variable_type()
            return self.current.kind is TokenKind.NAME
        except CompileError:
            return False
        finally:
            self.index = saved

    def parse_program(self) -> Program:
        items: list[Function | ConstDecl | ClassDecl | Import | InterfaceDecl] = []
        while self.current.kind is not TokenKind.EOF:
            if self._is_keyword("interface"):
                items.append(self._parse_interface())
            elif self._is_keyword("import"):
                items.append(self._parse_import())
            elif self._is_keyword("class"):
                items.append(self._parse_class())
            elif self._is_keyword("const"):
                items.append(self._parse_const())
            else:
                items.append(self._parse_function())
        return Program(items)

    def _parse_import(self) -> Import:
        line = self.current.line
        self._expect("import")
        token = self.current
        if token.kind is TokenKind.NAME or (
            token.kind is TokenKind.KEYWORD and token.text == "string"
        ):
            self.index += 1
            name = token.text
        else:
            name = self._name()  # raises the standard "expected a name" error
        self._expect(";")
        return Import(name, line)

    def _parse_type_parameters(self) -> tuple[str, ...]:
        if not self._accept("<"):
            return ()
        names: list[str] = []
        while True:
            type_param = self._name()
            if type_param in names:
                self._error(f"type parameter '{type_param}' listed twice")
            names.append(type_param)
            if self._accept(">"):
                break
            self._expect(",")
        return tuple(names)

    def _parse_optional_call_type_args(self) -> list[LangType]:
        if not self._is_operator("<"):
            return []
        saved = self.index
        try:
            self.index += 1
            type_args = [self._parse_type_argument()]
            while self._accept(","):
                type_args.append(self._parse_type_argument())
            self._expect(">")
            if not self._is_operator("("):
                self.index = saved
                return []
            return type_args
        except CompileError:
            self.index = saved
            return []

    def _parse_constraints(self) -> tuple[TypeConstraint, ...]:
        if not self._is_keyword("where"):
            return ()
        self.index += 1
        constraints: list[TypeConstraint] = []
        while True:
            line = self.current.line
            type_param = self._name()
            self._expect(":")
            capabilities = [self._name()]
            while self._is_operator(","):
                if (
                    self._peek().kind is TokenKind.NAME
                    and self._peek(2).kind is TokenKind.OPERATOR
                    and self._peek(2).text == ":"
                ):
                    break
                self.index += 1
                capabilities.append(self._name())
            constraints.append(
                TypeConstraint(type_param, tuple(capabilities), line)
            )
            if not self._accept(","):
                break
        return tuple(constraints)

    def _parse_interface(self) -> InterfaceDecl:
        line = self.current.line
        self._expect("interface")
        name = self._name()
        self._expect("{")
        methods: list[InterfaceMethodDecl] = []
        while not self._accept("}"):
            method_line = self.current.line
            is_rw = False
            if self._is_keyword("rw") or self._is_keyword("ro"):
                is_rw = self.current.text == "rw"
                self.index += 1
            return_type = self._parse_return_type()
            method_name = self._name()
            self._expect("(")
            params: list[Param] = []
            while not self._accept(")"):
                if params:
                    self._expect(",")
                params.append(self._parse_param())
            self._expect(";")
            methods.append(
                InterfaceMethodDecl(
                    method_name, return_type, params, is_rw, method_line
                )
            )
        return InterfaceDecl(name, methods, line)

    def _parse_function(self) -> Function:
        line = self.current.line
        return_type = self._parse_return_type()
        name = self._name()
        type_params = self._parse_type_parameters()
        self._expect("(")

        params: list[Param] = []
        while not self._accept(")"):
            if params:
                self._expect(",")
            params.append(self._parse_param())
        constraints = self._parse_constraints()
        return Function(
            name,
            return_type,
            params,
            self._parse_block(),
            line,
            type_params,
            constraints,
        )

    def _parse_class(self) -> ClassDecl:
        line = self.current.line
        self._expect("class")
        name = self._name()
        type_params = self._parse_type_parameters()
        traits: list[str] = []
        if self._accept("implements"):
            while True:
                trait = self._name()
                if trait in traits:
                    self._error(f"trait '{trait}' listed twice")
                traits.append(trait)
                if not self._accept(","):
                    break
        constraints = self._parse_constraints()
        self._expect("{")

        fields: list[FieldDecl] = []
        methods: list[MethodDecl] = []
        while not self._accept("}"):
            member_line = self.current.line
            is_rw = False
            if (
                (self._is_keyword("rw") or self._is_keyword("ro"))
                and not (
                    self._peek().kind is TokenKind.KEYWORD
                    and self._peek().text == "ref"
                )
            ):
                is_rw = self.current.text == "rw"
                self.index += 1

            member_type = self._parse_return_type()
            member_name = self._member_name()
            method_type_params = self._parse_type_parameters()
            if self._accept("("):
                params: list[Param] = []
                while not self._accept(")"):
                    if params:
                        self._expect(",")
                    params.append(self._parse_param())
                method_constraints = self._parse_constraints()
                body = self._parse_block()
                methods.append(
                    MethodDecl(
                        member_name,
                        member_type,
                        params,
                        body,
                        is_rw,
                        member_line,
                        method_type_params,
                        method_constraints,
                    )
                )
            else:
                self._expect(";")
                fields.append(FieldDecl(member_name, member_type, is_rw, member_line))

        return ClassDecl(
            name, fields, methods, line, tuple(traits), type_params, constraints
        )

    def _parse_const(self, expect_semicolon: bool = True) -> ConstDecl:
        line = self.current.line
        self._expect("const")
        var_type = self._parse_type()
        name = self._name()
        self._expect("=")
        value = self._parse_expression()
        if expect_semicolon:
            self._expect(";")
        return ConstDecl(name, var_type, value, line)

    def _parse_let(self, expect_semicolon: bool = True) -> Let:
        line = self.current.line
        mutable = False
        if self._is_keyword("rw") or self._is_keyword("ro"):
            mutable = self.current.text == "rw"
            self.index += 1

        var_type = self._parse_variable_type()
        name = self._name()
        self._expect("=")
        value = self._parse_expression()
        if expect_semicolon:
            self._expect(";")
        return Let(name, var_type, mutable, value, line)

    def _parse_if(self) -> If:
        line = self.current.line
        self._expect("if")
        self._expect("(")
        condition = self._parse_expression()
        self._expect(")")
        then_body = self._parse_block()
        else_body: list[Stmt] = []
        if self._accept("else"):
            if self._is_keyword("if"):
                else_body = [self._parse_if()]
            else:
                else_body = self._parse_block()
        return If(condition, then_body, else_body, line)

    def _parse_while(self) -> While:
        line = self.current.line
        self._expect("while")
        self._expect("(")
        condition = self._parse_expression()
        self._expect(")")
        return While(condition, self._parse_block(), line)

    def _try_parse_for_of(self, line: int) -> ForOf | None:
        saved = self.index
        try:
            mutable = False
            if self._is_keyword("rw") or self._is_keyword("ro"):
                mutable = self.current.text == "rw"
                self.index += 1
            if (
                self.current.kind is TokenKind.NAME
                and self._peek().kind is TokenKind.NAME
                and self._peek().text == "of"
            ):
                name = self._name()
                self.index += 1
                iterable = self._parse_expression()
                self._expect(")")
                body = self._parse_block()
                return ForOf(name, None, mutable, iterable, body, line)
            var_type = self._parse_variable_type()
            name = self._name()
            if not (
                self.current.kind is TokenKind.NAME
                and self.current.text == "of"
            ):
                raise CompileError("not a for-of loop", line=line)
            self.index += 1
            iterable = self._parse_expression()
            self._expect(")")
            body = self._parse_block()
            return ForOf(name, var_type, mutable, iterable, body, line)
        except CompileError:
            self.index = saved
            return None

    def _parse_for(self) -> For | ForOf:
        line = self.current.line
        self._expect("for")
        self._expect("(")
        for_of = self._try_parse_for_of(line)
        if for_of is not None:
            return for_of

        init: Stmt | None = None
        if not self._is_operator(";"):
            init = self._parse_for_init()
        self._expect(";")

        condition: Expr | None = None
        if not self._is_operator(";"):
            condition = self._parse_expression()
        self._expect(";")

        step: Stmt | None = None
        if not self._is_operator(")"):
            step = self._parse_simple_statement(expect_semicolon=False)
        self._expect(")")

        return For(init, condition, step, self._parse_block(), line)

    def _is_ref_let_start(self) -> bool:
        if self._is_keyword("ref"):
            return True
        return (
            self._is_keyword("rw") or self._is_keyword("ro")
        ) and self._peek().kind is TokenKind.KEYWORD and self._peek().text == "ref"

    def _parse_for_init(self) -> Stmt:
        if self._is_keyword("const"):
            return self._parse_const(expect_semicolon=False)
        if self._is_ref_let_start():
            return self._parse_ref_let(expect_semicolon=False)
        if self._is_keyword("rw") or self._is_keyword("ro") or self._is_type_start():
            return self._parse_let(expect_semicolon=False)
        return self._parse_simple_statement(expect_semicolon=False)

    def _parse_ref_let(self, expect_semicolon: bool = True) -> Let:
        line = self.current.line
        mutable = False
        if self._is_keyword("rw") or self._is_keyword("ro"):
            mutable = self.current.text == "rw"
            self.index += 1
        self._expect("ref")
        target = self._parse_reference_target()
        name = self._name()
        self._expect("=")
        value = self._parse_expression()
        borrow = Borrow(value, mutable, line)
        if expect_semicolon:
            self._expect(";")
        return Let(name, RefType(target, mutable, True), False, borrow, line)

    def _parse_block(self) -> list[Stmt]:
        self._expect("{")
        body: list[Stmt] = []
        while not self._accept("}"):
            body.append(self._parse_statement())
        return body

    def _parse_statement(self) -> Stmt:
        line = self.current.line

        if self._is_keyword("return"):
            self.index += 1
            if self._accept(";"):
                return Return(None, line)
            value = self._parse_expression()
            self._expect(";")
            return Return(value, line)

        if self._is_keyword("if"):
            return self._parse_if()

        if self._is_keyword("while"):
            return self._parse_while()

        if self._is_keyword("for"):
            return self._parse_for()

        if self._is_keyword("break"):
            self.index += 1
            self._expect(";")
            return Break(line)

        if self._is_keyword("continue"):
            self.index += 1
            self._expect(";")
            return Continue(line)

        if self._is_keyword("const"):
            return self._parse_const()

        if self._is_ref_let_start():
            return self._parse_ref_let()

        if self._is_keyword("rw") or self._is_keyword("ro") or self._is_type_start():
            return self._parse_let()

        return self._parse_simple_statement(expect_semicolon=True)

    def _parse_simple_statement(self, expect_semicolon: bool = True) -> Stmt:
        line = self.current.line

        if self._is_operator("++") or self._is_operator("--"):
            op = self.current.text
            self.index += 1
            name = self._name()
            node: Stmt = IncDec(name, op, line)
            if expect_semicolon:
                self._expect(";")
            return node

        expression = self._parse_expression()

        if self._is_operator("="):
            self.index += 1
            value = self._parse_expression()
            if isinstance(expression, Variable):
                node = Assign(expression.name, value, line)
            elif isinstance(expression, MemberAccess):
                node = FieldAssign(expression.object, expression.member, value, line)
                node.receiver = expression.receiver
            elif isinstance(expression, Index):
                node = IndexAssign(expression.array, expression.index, value, line)
                node.receiver = expression.receiver
            else:
                raise CompileError("invalid assignment target", line=expression.line)
            if expect_semicolon:
                self._expect(";")
            return node

        if self.current.kind is TokenKind.OPERATOR and self.current.text in COMPOUND_OPERATORS:
            op = self.current.text
            self.index += 1
            if not isinstance(expression, Variable):
                raise CompileError(
                    "compound assignment requires a variable target", line=line
                )
            value = self._parse_expression()
            node = CompoundAssign(expression.name, op, value, line)
            if expect_semicolon:
                self._expect(";")
            return node

        if self._is_operator("++") or self._is_operator("--"):
            op = self.current.text
            self.index += 1
            if not isinstance(expression, Variable):
                raise CompileError(
                    f"operator '{op}' requires a variable target", line=line
                )
            node = IncDec(expression.name, op, line)
            if expect_semicolon:
                self._expect(";")
            return node

        if isinstance(expression, (Call, MemberCall)):
            node = ExprStmt(expression, line)
            if expect_semicolon:
                self._expect(";")
            return node

        self._error(f"expected '=', found '{self.current.text}'")

    def _parse_expression(self, min_precedence: int = 1) -> Expr:
        left = self._parse_primary()

        while True:
            token = self.current
            precedence = PRECEDENCE.get(token.text, 0)
            if (
                token.kind is not TokenKind.OPERATOR
                or precedence == 0
                or precedence < min_precedence
            ):
                break

            self.index += 1
            right = self._parse_expression(precedence + 1)
            left = Binary(token.text, left, right, token.line)

        return left

    def _is_cast_start(self) -> bool:
        token = self.current
        following = self._peek()
        return (
            token.kind is TokenKind.KEYWORD
            and token.text in TYPE_NAMES
            and following.kind is TokenKind.OPERATOR
            and following.text == "("
        )

    def _parse_arguments(self) -> list[Expr]:
        args: list[Expr] = []
        while not self._accept(")"):
            if args:
                self._expect(",")
            args.append(self._parse_expression())
        return args

    def _parse_primary(self) -> Expr:
        token = self.current
        line = token.line

        if token.kind is TokenKind.NUMBER:
            self.index += 1
            return IntLiteral(int(token.text), line)

        if token.kind is TokenKind.FLOAT:
            self.index += 1
            return FloatLiteral(float(token.text), token.text, line)

        if token.kind is TokenKind.STRING:
            self.index += 1
            return StringLiteral(token.text, line)

        if token.kind is TokenKind.KEYWORD and token.text in ("true", "false"):
            self.index += 1
            return BoolLiteral(token.text == "true", line)

        if self._is_cast_start():
            target = self._parse_type()
            self._expect("(")
            value = self._parse_expression()
            self._expect(")")
            return Cast(target, value, line)

        if self._accept("("):
            expression = self._parse_expression()
            self._expect(")")
            return expression

        if self._accept("["):
            elements: list[Expr] = []
            while not self._accept("]"):
                if elements:
                    self._expect(",")
                elements.append(self._parse_expression())
            return ArrayLiteral(elements, line)

        if self._is_collection_type_keyword():
            keyword = token.text
            collection_type = self._parse_collection_type()
            self._expect("(")
            args = self._parse_arguments()
            node = Call(keyword, args, line)
            node.collection_type = collection_type
            return node

        if self._accept("-"):
            return Unary("-", self._parse_primary(), line)

        if self._accept("!"):
            return Unary("!", self._parse_primary(), line)

        # The built-in module ``string`` shares its name with the ``string``
        # type keyword, so allow ``string.member`` in expression position.
        if (
            token.kind is TokenKind.KEYWORD
            and token.text == "string"
            and self._peek().kind is TokenKind.OPERATOR
            and self._peek().text == "."
        ):
            self.index += 1
            name = "string"
        else:
            name = self._name()

        type_args = self._parse_optional_call_type_args()
        if self._accept("("):
            expression: Expr = Call(
                name, self._parse_arguments(), line, type_args=type_args
            )
        else:
            expression = Variable(name, line)

        while True:
            if self._accept("."):
                member = self._member_name()
                member_type_args = self._parse_optional_call_type_args()
                if self._accept("("):
                    arguments = self._parse_arguments()
                    if isinstance(expression, Variable):
                        expression = MemberCall(
                            expression.name,
                            member,
                            arguments,
                            line,
                            type_args=member_type_args,
                        )
                    else:
                        node = MemberCall(
                            "",
                            member,
                            arguments,
                            line,
                            type_args=member_type_args,
                        )
                        node.receiver = expression
                        expression = node
                else:
                    if isinstance(expression, Variable):
                        expression = MemberAccess(
                            expression.name, member, line
                        )
                    else:
                        node = MemberAccess("", member, line)
                        node.receiver = expression
                        expression = node
                continue
            if self._accept("["):
                index = self._parse_expression()
                self._expect("]")
                if isinstance(expression, Variable):
                    expression = Index(expression.name, index, line)
                else:
                    node = Index("", index, line)
                    node.receiver = expression
                    expression = node
                continue
            break
        return expression


def parse(tokens: Sequence[Token]) -> Program:
    """Parse a complete token stream into a program."""
    return Parser(tokens).parse_program()
