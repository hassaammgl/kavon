from textwrap import dedent

import pytest

from mylang.ast_nodes import (
    ArrayLiteral,
    Assign,
    Binary,
    BoolLiteral,
    Break,
    Call,
    Cast,
    ClassDecl,
    CompoundAssign,
    ConstDecl,
    Continue,
    ExprStmt,
    FieldAssign,
    FieldDecl,
    FloatLiteral,
    For,
    Function,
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
    Param,
    Program,
    Return,
    StringLiteral,
    Unary,
    Variable,
    While,
)
from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typesys import ArrayType, ClassType, Type


def parse_source(source: str) -> Program:
    return parse(tokenize(source))


def parse_expression(expression: str):
    source = f"int main() {{\n    return {expression};\n}}\n"
    return parse_source(source).functions[0].body[0].value


# Helpers for expression ASTs that all live on line 2 of the wrapper source.
def num(value: int) -> IntLiteral:
    return IntLiteral(value, 2)


def flt(value: float, text: str) -> FloatLiteral:
    return FloatLiteral(value, text, 2)


def boolean(value: bool) -> BoolLiteral:
    return BoolLiteral(value, 2)


def string(value: str) -> StringLiteral:
    return StringLiteral(value, 2)


def var(name: str) -> Variable:
    return Variable(name, 2)


def op(operator: str, left, right) -> Binary:
    return Binary(operator, left, right, 2)


def unary(operator: str, operand) -> Unary:
    return Unary(operator, operand, 2)


def cast(target: Type, value) -> Cast:
    return Cast(target, value, 2)


def test_parses_function_parameters_and_return():
    program = parse_source(
        dedent(
            """\
            int add(int a, int b) {
                return a + b;
            }
            """
        )
    )

    assert program == Program(
        items=[
            Function(
                name="add",
                return_type=Type.INT,
                params=[Param("a", Type.INT), Param("b", Type.INT)],
                body=[
                    Return(
                        value=Binary(
                            op="+",
                            left=Variable("a", 2),
                            right=Variable("b", 2),
                            line=2,
                        ),
                        line=2,
                    )
                ],
                line=1,
            )
        ]
    )


def test_parses_functions_of_every_type():
    source = dedent(
        """\
        bool is_ready(int_64 count, float ratio, float_64 total, bool flag) {
            return flag;
        }
        """
    )
    function = parse_source(source).functions[0]
    assert function.return_type is Type.BOOL
    assert function.params == [
        Param("count", Type.INT_64),
        Param("ratio", Type.FLOAT),
        Param("total", Type.FLOAT_64),
        Param("flag", Type.BOOL),
    ]


def test_parses_declarations_assignment_while_and_if_else():
    source = dedent(
        """\
        int main() {
            int a = 1;
            ro int_64 b = 2;
            rw int c = 3;
            c = c + int(b);
            while (c > 0) {
                c = c - 1;
            }
            if (c == 0) {
                return a;
            } else {
                return c;
            }
        }
        """
    )

    body = parse_source(source).functions[0].body
    assert body == [
        Let(name="a", var_type=Type.INT, mutable=False, value=IntLiteral(1, 2), line=2),
        Let(name="b", var_type=Type.INT_64, mutable=False, value=IntLiteral(2, 3), line=3),
        Let(name="c", var_type=Type.INT, mutable=True, value=IntLiteral(3, 4), line=4),
        Assign(
            name="c",
            value=Binary(
                "+",
                Variable("c", 5),
                Cast(Type.INT, Variable("b", 5), 5),
                5,
            ),
            line=5,
        ),
        While(
            condition=Binary(">", Variable("c", 6), IntLiteral(0, 6), 6),
            body=[
                Assign(
                    name="c",
                    value=Binary("-", Variable("c", 7), IntLiteral(1, 7), 7),
                    line=7,
                )
            ],
            line=6,
        ),
        If(
            condition=Binary("==", Variable("c", 9), IntLiteral(0, 9), 9),
            then_body=[Return(Variable("a", 10), line=10)],
            else_body=[Return(Variable("c", 12), line=12)],
            line=9,
        ),
    ]


def test_parses_const_at_global_and_local_scope_in_source_order():
    source = dedent(
        """\
        const int LIMIT = 2 + 3 * 4;
        int helper() {
            const float_64 RATE = 1.5e0;
            return int(RATE);
        }
        const bool ENABLED = true;
        int main() {
            const int LOCAL = LIMIT + 1;
            return LOCAL;
        }
        """
    )
    program = parse_source(source)

    assert [type(item).__name__ for item in program.items] == [
        "ConstDecl",
        "Function",
        "ConstDecl",
        "Function",
    ]
    first = program.items[0]
    assert first == ConstDecl(
        name="LIMIT",
        var_type=Type.INT,
        value=Binary(
            "+", IntLiteral(2, 1), Binary("*", IntLiteral(3, 1), IntLiteral(4, 1), 1), 1
        ),
        line=1,
    )

    helper = program.items[1]
    assert helper.body[0] == ConstDecl(
        name="RATE",
        var_type=Type.FLOAT_64,
        value=FloatLiteral(1.5, "1.5e0", 3),
        line=3,
    )
    assert helper.body[1] == Return(Cast(Type.INT, Variable("RATE", 4), 4), line=4)
    assert program.items[2] == ConstDecl(
        name="ENABLED", var_type=Type.BOOL, value=BoolLiteral(True, 6), line=6
    )
    main = program.items[3]
    assert main.body[0] == ConstDecl(
        name="LOCAL",
        var_type=Type.INT,
        value=Binary("+", Variable("LIMIT", 8), IntLiteral(1, 8), 8),
        line=8,
    )


def test_if_without_else_gets_an_empty_else_body():
    source = dedent(
        """\
        int main() {
            if (true) {
                return 1;
            }
            return 0;
        }
        """
    )
    body = parse_source(source).functions[0].body
    assert body[0] == If(
        condition=BoolLiteral(True, 2),
        then_body=[Return(IntLiteral(1, 3), line=3)],
        else_body=[],
        line=2,
    )
    assert body[1] == Return(IntLiteral(0, 5), line=5)


def test_literals_and_types_are_parsed():
    assert parse_expression("true") == boolean(True)
    assert parse_expression("false") == boolean(False)
    assert parse_expression("3.14") == flt(3.14, "3.14")
    assert parse_expression("1.5e3") == flt(1500.0, "1.5e3")
    assert parse_expression("42") == num(42)


def test_multiplication_binds_tighter_than_addition_and_subtraction_is_left_associative():
    assert parse_expression("1 + 2 * 3 - 4") == op(
        "-", op("+", num(1), op("*", num(2), num(3))), num(4)
    )
    assert parse_expression("10 - 3 - 2") == op("-", op("-", num(10), num(3)), num(2))
    assert parse_expression("24 / 6 / 2") == op("/", op("/", num(24), num(6)), num(2))
    assert parse_expression("7 % 4 * 2") == op("*", op("%", num(7), num(4)), num(2))


def test_arithmetic_binds_tighter_than_comparison():
    assert parse_expression("1 + 2 * 3 == 7") == op(
        "==", op("+", num(1), op("*", num(2), num(3))), num(7)
    )
    assert parse_expression("1 < 2 + 3") == op("<", num(1), op("+", num(2), num(3)))


def test_comparisons_bind_tighter_than_logical_operators():
    assert parse_expression("x < 1 && y == 2 || !done") == op(
        "||",
        op(
            "&&",
            op("<", var("x"), num(1)),
            op("==", var("y"), num(2)),
        ),
        unary("!", var("done")),
    )
    assert parse_expression("a || b && c") == op(
        "||", var("a"), op("&&", var("b"), var("c"))
    )
    assert parse_expression("(a || b) && c") == op(
        "&&", op("||", var("a"), var("b")), var("c")
    )


def test_comparisons_are_left_associative():
    assert parse_expression("2 == 3 == 0") == op(
        "==", op("==", num(2), num(3)), num(0)
    )
    assert parse_expression("1 < 2 < 3") == op("<", op("<", num(1), num(2)), num(3))


def test_parentheses_override_precedence():
    assert parse_expression("(7 + 3) * (10 - 4)") == op(
        "*", op("+", num(7), num(3)), op("-", num(10), num(4))
    )
    assert parse_expression("1 + (2 + 3) * 4") == op(
        "+", num(1), op("*", op("+", num(2), num(3)), num(4))
    )


def test_unary_minus_and_bang_are_prefix_operators():
    assert parse_expression("-x") == unary("-", var("x"))
    assert parse_expression("-5") == unary("-", num(5))
    assert parse_expression("!flag") == unary("!", var("flag"))
    assert parse_expression("-x + 3") == op("+", unary("-", var("x")), num(3))
    assert parse_expression("-(1 + 2) * 3") == op(
        "*", unary("-", op("+", num(1), num(2))), num(3)
    )
    assert parse_expression("!!flag") == unary("!", unary("!", var("flag")))
    assert parse_expression("!a && b") == op("&&", unary("!", var("a")), var("b"))
    assert parse_expression("- -x") == unary("-", unary("-", var("x")))


def test_parses_casts():
    assert parse_expression("int(x)") == cast(Type.INT, var("x"))
    assert parse_expression("int_64(a + 1)") == cast(
        Type.INT_64, op("+", var("a"), num(1))
    )
    assert parse_expression("float_64(3.14)") == cast(
        Type.FLOAT_64, flt(3.14, "3.14")
    )
    assert parse_expression("bool(true)") == cast(Type.BOOL, boolean(True))
    assert parse_expression("int_64(a + 1) * 2") == op(
        "*", cast(Type.INT_64, op("+", var("a"), num(1))), num(2)
    )


def test_parses_calls_with_zero_and_many_arguments():
    assert parse_expression("f()") == Call(name="f", args=[], line=2)
    assert parse_expression("f(1, g(2 + 3), -x)") == Call(
        name="f",
        args=[
            num(1),
            Call(name="g", args=[op("+", num(2), num(3))], line=2),
            unary("-", var("x")),
        ],
        line=2,
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("void main() {}", "line 1: expected a type, found 'void'"),
        ("int 123() {}", "line 1: expected a name, found '123'"),
        ("int main() {\n    return 1\n}\n", "line 3: expected ';', found '}'"),
        (
            "int main() {\n    foo;\n    return 0;\n}\n",
            "line 2: expected '=', found ';'",
        ),
        ("int main() { return 1.; }", "line 1: expected ';', found '.'"),
        ("int main() { return .5; }", "line 1: expected a name, found '.'"),
        ("class C { int[] x; }", "line 1: expected a name, found '['"),
        ("int f(Point p) { return 0; }", "line 1: expected a type, found 'Point'"),
        ("class C { x() { } }", "line 1: expected a type, found 'x'"),
        (
            "int main() {\n    for (rw int i = 0 i < 3; i++) { }\n    return 0;\n}\n",
            "line 2: expected ';', found 'i'",
        ),
        (
            "int main() {\n    int[] a = [1,];\n    return 0;\n}\n",
            "line 2: expected a name, found ']'",
        ),
        (
            "int main() {\n    import math;\n    return 0;\n}\n",
            "line 2: expected a name, found 'import'",
        ),
        ("import math", "line 1: expected ';', found 'end of file'"),
        ("import 123;", "line 1: expected a name, found '123'"),
        (
            "int main() {\n    return 0;\n",
            "line 3: expected a name, found 'end of file'",
        ),
        (
            "int main() { if (true) { return 1; } else return 0; }",
            "line 1: expected '{', found 'return'",
        ),
        ("int f(int a,) { return a; }", "line 1: expected a type, found ')'"),
        (
            "int main() { const N = 1; return 0; }",
            "line 1: expected a type, found 'N'",
        ),
        (
            "int main() { ro x = 1; return 0; }",
            "line 1: expected a type, found 'x'",
        ),
        ("ro int x = 1;", "line 1: expected a type, found 'ro'"),
        (
            "int main() { int_64 x = 10 }",
            "line 1: expected ';', found '}'",
        ),
    ],
)
def test_syntax_errors_report_the_expected_message_and_line(source, expected):
    with pytest.raises(CompileError) as info:
        parse_source(source)

    assert str(info.value) == expected


def test_parses_imports_as_top_level_items_in_source_order():
    source = dedent(
        """\
        import math;
        const int N = 1;
        import io;
        int main() {
            io.print(math.PI);
            return 0;
        }
        """
    )
    program = parse_source(source)
    assert program.items[:3] == [
        Import("math", 1),
        ConstDecl("N", Type.INT, IntLiteral(1, 2), 2),
        Import("io", 3),
    ]
    body = program.functions[0].body
    assert body[0] == ExprStmt(
        MemberCall(
            "io",
            "print",
            [MemberAccess("math", "PI", 5)],
            5,
        ),
        line=5,
    )


def test_parses_string_literals_and_namespaced_io_print_calls():
    source = dedent(
        """\
        import io;
        import string;
        int main() {
            io.print(1, "two", true);
            io.print();
            string s = string.concat("a", "b");
            return 0;
        }
        """
    )
    program = parse_source(source)
    assert program.items[:2] == [Import("io", 1), Import("string", 2)]
    body = program.functions[0].body
    assert body[0] == ExprStmt(
        MemberCall(
            "io",
            "print",
            [IntLiteral(1, 4), StringLiteral("two", 4), BoolLiteral(True, 4)],
            4,
        ),
        line=4,
    )
    assert body[1] == ExprStmt(MemberCall("io", "print", [], 5), line=5)
    assert body[2] == Let(
        "s",
        Type.STRING,
        False,
        MemberCall(
            "string",
            "concat",
            [StringLiteral("a", 6), StringLiteral("b", 6)],
            6,
        ),
        6,
    )
    assert parse_expression('"hello"') == string("hello")


def test_parses_for_break_continue_and_else_if():
    source = dedent(
        """\
        int main() {
            rw int sum = 0;
            for (rw int i = 0; i < 10; i++) {
                if (i == 5) {
                    continue;
                } else if (i == 8) {
                    break;
                } else {
                    sum += i;
                }
            }
            return sum;
        }
        """
    )
    body = parse_source(source).functions[0].body

    loop = body[1]
    assert loop == For(
        init=Let("i", Type.INT, True, IntLiteral(0, 3), 3),
        condition=Binary("<", Variable("i", 3), IntLiteral(10, 3), 3),
        step=IncDec("i", "++", 3),
        body=[
            If(
                condition=Binary("==", Variable("i", 4), IntLiteral(5, 4), 4),
                then_body=[Continue(5)],
                else_body=[
                    If(
                        condition=Binary(
                            "==", Variable("i", 6), IntLiteral(8, 6), 6
                        ),
                        then_body=[Break(7)],
                        else_body=[
                            CompoundAssign("sum", "+=", Variable("i", 9), 9)
                        ],
                        line=6,
                    )
                ],
                line=4,
            )
        ],
        line=3,
    )


def test_parses_prefix_and_postfix_increment_and_compound_assignment():
    source = dedent(
        """\
        int main() {
            rw int x = 1;
            rw int i = 0;
            ++i;
            --i;
            i++;
            i--;
            x += 2;
            x -= 3;
            x *= 4;
            x /= 5;
            x %= 6;
            return x;
        }
        """
    )
    body = parse_source(source).functions[0].body
    assert body[2:11] == [
        IncDec("i", "++", 4),
        IncDec("i", "--", 5),
        IncDec("i", "++", 6),
        IncDec("i", "--", 7),
        CompoundAssign("x", "+=", IntLiteral(2, 8), 8),
        CompoundAssign("x", "-=", IntLiteral(3, 9), 9),
        CompoundAssign("x", "*=", IntLiteral(4, 10), 10),
        CompoundAssign("x", "/=", IntLiteral(5, 11), 11),
        CompoundAssign("x", "%=", IntLiteral(6, 12), 12),
    ]


def test_parses_call_statements_and_for_clauses_that_are_empty():
    source = dedent(
        """\
        int main() {
            p.bump(1);
            foo(2 + 3);
            for (;;) {
                break;
            }
            return 0;
        }
        """
    )
    body = parse_source(source).functions[0].body
    assert body[0] == ExprStmt(
        MemberCall("p", "bump", [IntLiteral(1, 2)], 2), line=2
    )
    assert body[1] == ExprStmt(
        Call(
            "foo",
            [Binary("+", IntLiteral(2, 3), IntLiteral(3, 3), 3)],
            3,
        ),
        line=3,
    )
    assert body[2] == For(None, None, None, [Break(5)], 4)


def test_parses_classes_with_fields_read_only_and_rw_methods():
    source = dedent(
        """\
        class Point {
            rw int x;
            int y;
            int sum() { return x + y; }
            rw int bump(int d) { x += d; return x; }
        }
        """
    )
    program = parse_source(source)
    assert program == Program(
        items=[
            ClassDecl(
                name="Point",
                fields=[
                    FieldDecl("x", Type.INT, True, 2),
                    FieldDecl("y", Type.INT, False, 3),
                ],
                methods=[
                    MethodDecl(
                        "sum",
                        Type.INT,
                        [],
                        [
                            Return(
                                Binary(
                                    "+",
                                    Variable("x", 4),
                                    Variable("y", 4),
                                    4,
                                ),
                                4,
                            )
                        ],
                        False,
                        4,
                    ),
                    MethodDecl(
                        "bump",
                        Type.INT,
                        [Param("d", Type.INT)],
                        [
                            CompoundAssign("x", "+=", Variable("d", 5), 5),
                            Return(Variable("x", 5), 5),
                        ],
                        True,
                        5,
                    ),
                ],
                line=1,
            )
        ]
    )


def test_parses_class_typed_locals_member_access_and_arrays():
    source = dedent(
        """\
        class Point { int x; }
        int main() {
            rw Point p = Point(1);
            p.x = 2;
            int y = p.x;
            rw int[] a = [1, 2, 3];
            a[0] = a[2] + 1;
            return a.length;
        }
        """
    )
    program = parse_source(source)
    body = program.functions[0].body
    assert body == [
        Let(
            "p",
            ClassType("Point"),
            True,
            Call("Point", [IntLiteral(1, 3)], 3),
            3,
        ),
        FieldAssign("p", "x", IntLiteral(2, 4), 4),
        Let("y", Type.INT, False, MemberAccess("p", "x", 5), 5),
        Let(
            "a",
            ArrayType(Type.INT),
            True,
            ArrayLiteral([IntLiteral(1, 6), IntLiteral(2, 6), IntLiteral(3, 6)], 6),
            6,
        ),
        IndexAssign(
            "a",
            IntLiteral(0, 7),
            Binary(
                "+",
                Index("a", IntLiteral(2, 7), 7),
                IntLiteral(1, 7),
                7,
            ),
            7,
        ),
        Return(MemberAccess("a", "length", 8), 8),
    ]
