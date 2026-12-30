from textwrap import dedent

import pytest

from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_accepts_typed_declarations_operations_and_calls():
    check_source(
        dedent(
            """\
            int_64 add64(int_64 a, int_64 b) { return a + b; }
            bool is_positive(int x) { return x > 0; }
            int main() {
                rw int count = 1;
                int_64 total = add64(5000000000, 7);
                float ratio = 1.5;
                float_64 big = 16777217.0;
                bool ok = is_positive(count) && !(ratio > 2.0) && (big == 16777217.0);
                count = count + 1;
                if (ok && total == 5000000007) {
                    return count;
                }
                return 0;
            }
            """
        )
    )


def test_accepts_rw_mutation_of_an_outer_variable_inside_a_nested_block():
    check_source(
        dedent(
            """\
            int main() {
                rw int x = 1;
                if (x == 1) {
                    x = x + 10;
                }
                x = x + 1;
                return x;
            }
            """
        )
    )


def test_calls_may_reference_functions_defined_later():
    check_source(
        dedent(
            """\
            int main() {
                return twice(21);
            }
            int twice(int x) {
                return x + x;
            }
            """
        )
    )


def test_if_else_where_both_branches_return_does_not_need_a_final_return():
    check_source(
        dedent(
            """\
            int main() {
                if (1 == 1) {
                    return 1;
                } else {
                    return 2;
                }
            }
            """
        )
    )


def test_parameters_are_readable_and_calls_must_match_arity():
    check_source(
        dedent(
            """\
            int add(int a, int b) {
                return a + b;
            }
            int main() {
                return add(20, 22);
            }
            """
        )
    )


def test_integer_literal_types_are_taken_from_their_target_context():
    check_source("int main() { return 2147483647; }\n")
    check_source(
        dedent(
            """\
            int_64 f(int_64 a) { return a + 1; }
            int main() {
                int_64 x = 1 + 2;
                int_64 y = 1 + x;
                rw bool ok = 1 < x;
                ok = x > 1;
                if (1 == 1 && x == 3 && y == 4 && f(10) == 11) {
                    return 0;
                }
                return 1;
            }
            """
        )
    )


def test_integer_boundary_literals_are_valid_only_when_negated_and_in_range():
    check_source(
        dedent(
            """\
            const int MIN32 = -2147483648;
            const int MAX32 = 2147483647;
            const int_64 MIN64 = -9223372036854775808;
            const int_64 MAX64 = 9223372036854775807;
            int main() {
                int a = -2147483648;
                int_64 b = -9223372036854775808;
                if (a < MAX32 && b < MAX64) {
                    return 0;
                }
                return 1;
            }
            """
        )
    )


def test_global_and_local_const_declarations_with_constant_expressions():
    check_source(
        dedent(
            """\
            const int N = 2 + 3 * 4;
            const int_64 BIG = 5000000000;
            const float PI = 3.14;
            const float_64 RATIO = 1.0 / 4.0;
            const bool READY = true && (N == 14) && !false;
            int main() {
                const int LOCAL = N + 1;
                if (READY) {
                    const int INNER = LOCAL * 2;
                    if (INNER == 30) {
                        return LOCAL;
                    }
                }
                return 0;
            }
            """
        )
    )


def test_const_logical_operators_short_circuit():
    check_source(
        dedent(
            """\
            const bool NEVER = false && (1 / 0 == 0);
            const bool ALWAYS = true || (1 / 0 == 0);
            const bool REAL = true && (1 == 1);
            int main() {
                if (NEVER || !ALWAYS || !REAL) {
                    return 0;
                }
                return 1;
            }
            """
        )
    )


def test_explicit_casts_between_every_type_are_allowed():
    check_source(
        dedent(
            """\
            int main() {
                int a = int(3.9);
                int b = int(true);
                int_64 c = int_64(a);
                int_64 d = int_64(3.9);
                float e = float(3);
                float f = float(true);
                float_64 g = float_64(e);
                bool h = bool(0);
                bool i = bool(0.0);
                if (h || !i) {
                    return 1;
                }
                return (a + b) + int(c) + int(d) + int(e) + int(f) + int(g);
            }
            """
        )
    )


def test_bool_casts_can_be_used_directly_as_conditions():
    check_source("int main() { if (bool(5) && !bool(0)) { return 1; } return 0; }\n")


def test_error_object_exposes_line_and_message():
    with pytest.raises(CompileError) as info:
        check_source("int main() {\n    return missing;\n}\n")

    error = info.value
    assert error.line == 2
    assert error.message == "unknown variable 'missing'"
    assert str(error) == "line 2: unknown variable 'missing'"


def test_program_level_main_error_has_no_source_line():
    with pytest.raises(CompileError) as info:
        check_source("int helper() { return 1; }\n")

    assert info.value.line is None
    assert str(info.value) == "need a function 'int main()'"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Function signatures and main
        ("int helper() { return 1; }\n", "need a function 'int main()'"),
        ("int main(int x) { return x; }\n", "need a function 'int main()'"),
        ("int_64 main() { return 0; }\n", "need a function 'int main()'"),
        ("bool main() { return true; }\n", "need a function 'int main()'"),
        (
            "int f() { return 1; }\nint main() { return 0; }\nint f() { return 2; }\n",
            "line 3: function 'f' defined twice",
        ),
        (
            "int main() { return 0; }\nint main() { return 1; }\n",
            "line 2: function 'main' defined twice",
        ),
        (
            "int f(int a, int a) { return a; }\nint main() { return f(1, 2); }\n",
            "line 1: 'a' already declared",
        ),
        (
            "const int N = 1;\nint f(int N) { return N; }\nint main() { return 0; }\n",
            "line 2: 'N' already declared",
        ),
        # Calls and returns
        ("int main() { return missing(); }\n", "line 1: bad call to 'missing'"),
        (
            "int f(int a) { return a; }\nint main() { return f(); }\n",
            "line 2: bad call to 'f'",
        ),
        (
            "int f(int a) { return a; }\nint main() { return f(1, 2); }\n",
            "line 2: bad call to 'f'",
        ),
        (
            "int f(int a) { return a; }\nint main() { return f(missing); }\n",
            "line 2: unknown variable 'missing'",
        ),
        (
            "int f(float x) { return 1; }\nint main() { return f(1); }\n",
            "line 2: argument 1 of 'f' expects float, found int",
        ),
        (
            "int f(int x) { return x; }\nint main() { int_64 y = 1; return f(y); }\n",
            "line 2: argument 1 of 'f' expects int, found int_64",
        ),
        (
            "int f() { return true; }\nint main() { return 0; }\n",
            "line 1: return type mismatch: expected int, found bool",
        ),
        (
            "int f() { return 1.0; }\nint main() { return 0; }\n",
            "line 1: return type mismatch: expected int, found float",
        ),
        # Declarations, scopes, and mutability
        (
            "int main() {\n    int x = 1;\n    int x = 2;\n    return x;\n}\n",
            "line 3: 'x' already declared",
        ),
        (
            "int main() {\n    int x = 1;\n    int x = missing;\n    return x;\n}\n",
            "line 3: unknown variable 'missing'",
        ),
        (
            "int main() {\n    int x = 1;\n    if (x == 1) {\n        int x = 2;\n    }\n    return x;\n}\n",
            "line 4: 'x' already declared",
        ),
        (
            "int main() {\n    int x = 1;\n    if (x == 1) {\n        int x = x + 1;\n        return x;\n    }\n    return x;\n}\n",
            "line 4: 'x' already declared",
        ),
        (
            "int main() {\n    int x = x;\n    return x;\n}\n",
            "line 2: unknown variable 'x'",
        ),
        (
            "int main() {\n    int x = 1;\n    x = 2;\n    return x;\n}\n",
            "line 3: cannot change 'x', declare it with 'rw'",
        ),
        (
            "int main() {\n    ro int x = 1;\n    x = 2;\n    return x;\n}\n",
            "line 3: cannot change 'x', declare it with 'rw'",
        ),
        (
            "int f(int a) {\n    a = 1;\n    return a;\n}\nint main() { return f(0); }\n",
            "line 2: cannot change 'a', declare it with 'rw'",
        ),
        (
            "int main() {\n    missing = 1;\n    return 0;\n}\n",
            "line 2: unknown variable 'missing'",
        ),
        (
            "int main() {\n    int x = 1;\n    x = missing;\n    return x;\n}\n",
            "line 3: cannot change 'x', declare it with 'rw'",
        ),
        (
            "int main() {\n    return missing;\n}\n",
            "line 2: unknown variable 'missing'",
        ),
        # No implicit conversions in initializers and assignments
        (
            "int main() {\n    int x = 1.0;\n    return x;\n}\n",
            "line 2: cannot initialize 'x' of type int with value of type float",
        ),
        (
            "int main() {\n    float x = 1;\n    return 0;\n}\n",
            "line 2: cannot initialize 'x' of type float with value of type int",
        ),
        (
            "int main() {\n    float_64 x = 1;\n    return 0;\n}\n",
            "line 2: cannot initialize 'x' of type float_64 with value of type int",
        ),
        (
            "int main() {\n    bool x = 1;\n    return 0;\n}\n",
            "line 2: cannot initialize 'x' of type bool with value of type int",
        ),
        (
            "int main() {\n    int x = true;\n    return 0;\n}\n",
            "line 2: cannot initialize 'x' of type int with value of type bool",
        ),
        (
            "int main() {\n    int x = 1;\n    int_64 y = x;\n    return 0;\n}\n",
            "line 3: cannot initialize 'y' of type int_64 with value of type int",
        ),
        (
            "int main() {\n    float x = 1.0;\n    float_64 y = x;\n    return 0;\n}\n",
            "line 3: cannot initialize 'y' of type float_64 with value of type float",
        ),
        (
            "int main() {\n    rw int x = 1;\n    x = 2.0;\n    return x;\n}\n",
            "line 3: cannot assign value of type float to 'x' of type int",
        ),
        (
            "int main() {\n    rw float x = 1.0;\n    x = 2;\n    return 0;\n}\n",
            "line 3: cannot assign value of type int to 'x' of type float",
        ),
        # Conditions must be bool
        (
            "int main() {\n    if (1) {\n        return 1;\n    }\n    return 0;\n}\n",
            "line 2: 'if' condition must be of type bool, found int",
        ),
        (
            "int main() {\n    rw int x = 1;\n    while (x) {\n        x = 0;\n    }\n    return 0;\n}\n",
            "line 3: 'while' condition must be of type bool, found int",
        ),
        (
            "int main() {\n    float x = 1.0;\n    if (x) {\n        return 1;\n    }\n    return 0;\n}\n",
            "line 3: 'if' condition must be of type bool, found float",
        ),
        # Bool operators
        (
            "int main() { bool b = !1; return 0; }\n",
            "line 1: unary '!' requires a bool operand, found int",
        ),
        (
            "int main() { bool b = true && 1; return 0; }\n",
            "line 1: operator '&&' requires bool operands, found int",
        ),
        (
            "int main() { bool b = false || 0.0; return 0; }\n",
            "line 1: operator '||' requires bool operands, found float",
        ),
        (
            "int main() { bool b = true < false; return 0; }\n",
            "line 1: operator '<' is not defined for type bool",
        ),
        (
            "int main() { bool b = true + false; return 0; }\n",
            "line 1: operator '+' is not defined for type bool",
        ),
        (
            "int main() { bool b = -true; return 0; }\n",
            "line 1: unary '-' requires an integer or float operand, found bool",
        ),
        (
            "int main() { bool b = true == 1; return 0; }\n",
            "line 1: operator '==' requires operands of the same type, found bool and int",
        ),
        # Binary operand types must match, and operators must support the type
        (
            "int main() { int x = 1 + 2.0; return 0; }\n",
            "line 1: operator '+' requires operands of the same type, found int and float",
        ),
        (
            "int main() { float x = 1.0 + 2; return 0; }\n",
            "line 1: operator '+' requires operands of the same type, found float and int",
        ),
        (
            "int main() {\n    int x = 1;\n    int_64 y = 2;\n    if (x == y) {\n        return 1;\n    }\n    return 0;\n}\n",
            "line 4: operator '==' requires operands of the same type, found int and int_64",
        ),
        (
            "int main() { bool b = 1 == 1.0; return 0; }\n",
            "line 1: operator '==' requires operands of the same type, found int and float",
        ),
        (
            "int main() { float x = 5.0 % 2.0; return 0; }\n",
            "line 1: operator '%' is not defined for type float",
        ),
        # Literal ranges
        (
            "int main() {\n    return 2147483648;\n}\n",
            "line 2: integer literal 2147483648 is out of range for int",
        ),
        (
            "int main() {\n    int_64 x = 9223372036854775808;\n    return 0;\n}\n",
            "line 2: integer literal 9223372036854775808 is out of range for int_64",
        ),
        (
            "int main() {\n    float x = 1.0e39;\n    return 0;\n}\n",
            "line 2: float literal 1.0e39 is out of range for float",
        ),
        (
            "int main() {\n    float_64 x = 1.0e400;\n    return 0;\n}\n",
            "line 2: float literal 1.0e400 is out of range for float_64",
        ),
        # Constants: compile-time only, typed, and checked
        (
            "int main() {\n    int x = 1;\n    const int N = x + 1;\n    return N;\n}\n",
            "line 3: 'x' is not a compile-time constant",
        ),
        (
            "int f() { return 1; }\nint main() {\n    const int N = f();\n    return N;\n}\n",
            "line 3: function calls are not allowed in compile-time constants",
        ),
        (
            "const int N = 1 / 0;\nint main() { return N; }\n",
            "line 1: division by zero in constant expression",
        ),
        (
            "const int N = -2147483648 / -1;\nint main() { return N; }\n",
            "line 1: integer overflow in constant expression",
        ),
        (
            "const float X = 1.0 / 0.0;\nint main() { return 0; }\n",
            "line 1: division by zero in constant expression",
        ),
        (
            "const float X = 3.0e38 * 2.0;\nint main() { return 0; }\n",
            "line 1: float constant is out of range for float",
        ),
        (
            "const int N = int(1.0e20);\nint main() { return N; }\n",
            "line 1: float-to-int conversion is out of range or NaN in constant expression",
        ),
        (
            "const int N = N + 1;\nint main() { return N; }\n",
            "line 1: unknown variable 'N'",
        ),
        (
            "const int X = 1.0;\nint main() { return 0; }\n",
            "line 1: cannot initialize const 'X' of type int with value of type float",
        ),
        (
            "const int N = 1;\nconst int N = 2;\nint main() { return N; }\n",
            "line 2: 'N' already declared",
        ),
        (
            "const int N = 1;\nint main() {\n    int N = 2;\n    return N;\n}\n",
            "line 3: 'N' already declared",
        ),
        (
            "int main() {\n    const int N = 1;\n    N = 2;\n    return N;\n}\n",
            "line 3: cannot change 'N', it is a compile-time constant",
        ),
        (
            "const int N = 1;\nint main() {\n    N = 2;\n    return N;\n}\n",
            "line 3: cannot change 'N', it is a compile-time constant",
        ),
        (
            "int main() {\n    return N;\n}\nconst int N = 1;\n",
            "line 2: unknown variable 'N'",
        ),
        (
            "const int A = B + 1;\nconst int B = 2;\nint main() { return A; }\n",
            "line 1: unknown variable 'B'",
        ),
        (
            "int main() {\n    if (true) {\n        const int K = 5;\n    }\n    return K;\n}\n",
            "line 5: unknown variable 'K'",
        ),
        # Definite return and unreachable code
        ("int main() {\n}\n", "line 1: 'main' can end without return"),
        (
            "int main() {\n    if (1 == 1) {\n        return 1;\n    }\n}\n",
            "line 1: 'main' can end without return",
        ),
        (
            "int main() {\n    while (1 == 1) {\n        return 1;\n    }\n}\n",
            "line 1: 'main' can end without return",
        ),
        (
            "int main() {\n    return 0;\n    return 1;\n}\n",
            "line 3: code after return",
        ),
        (
            dedent(
                """\
                int main() {
                    if (1 == 1) {
                        return 1;
                    } else {
                        return 2;
                    }
                    return 3;
                }
                """
            ),
            "line 7: code after return",
        ),
        (
            dedent(
                """\
                int main() {
                    if (1 == 1) {
                        return 1;
                        return 2;
                    }
                    return 3;
                }
                """
            ),
            "line 4: code after return",
        ),
        (
            dedent(
                """\
                int main() {
                    if (1 == 1) {
                        return 1;
                    } else {
                        return missing;
                    }
                }
                """
            ),
            "line 5: unknown variable 'missing'",
        ),
    ],
)
def test_rejects_invalid_programs_with_exact_diagnostics(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)

    assert str(info.value) == expected
