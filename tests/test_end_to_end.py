import re
import subprocess
import sys
from textwrap import dedent

import llvmlite.binding as llvm
import pytest

from mylang import compile_to_llvm, run


def run_expr(expression: str) -> int:
    return run(f"int main() {{ return {expression}; }}")


def run_condition(expression: str) -> int:
    return run(
        f"int main() {{ if ({expression}) {{ return 1; }} else {{ return 0; }} }}"
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("0", 0),
        ("42", 42),
        ("2147483647", 2147483647),
        ("-1", -1),
        ("-2147483648", -2147483648),
    ],
)
def test_int_literals(expression, expected):
    assert run_expr(expression) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2 + 3 * 4", 14),
        ("(2 + 3) * 4", 20),
        ("20 / 3", 6),
        ("20 % 3", 2),
        ("10 - 3 - 2", 5),
        ("100 / 5 / 2", 10),
        ("2 + 3 * 4 - 10 / 2 + 7 % 4", 12),
        ("1 + (2 + 3) * (4 + 5)", 46),
    ],
)
def test_arithmetic(expression, expected):
    assert run_expr(expression) == expected


def test_int_arithmetic_wraps_at_32_bits():
    source = dedent(
        """\
        int main() {
            rw int x = 2147483647;
            x = x + 1;
            if (x == -2147483648) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_int_64_literals_functions_and_arithmetic():
    source = dedent(
        """\
        int_64 max64() { return 9223372036854775807; }
        int_64 min64() { return -9223372036854775808; }
        int main() {
            rw int_64 x = 2147483647;
            x = x + 1;
            if (x == 2147483648 && 1 + x == 2147483649) {
                if (max64() == 9223372036854775807 && min64() == -9223372036854775808) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("-7 + 10", 3),
        ("-(2 + 3)", -5),
        ("- -5", 5),
        ("-7 / 2", -3),
        ("-7 % 2", -1),
        ("7 / -2", -3),
        ("7 % -2", 1),
        ("-7 / -2", 3),
        ("-7 % -2", -1),
    ],
)
def test_unary_minus_and_signed_division(expression, expected):
    assert run_expr(expression) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("3 < 5", 1),
        ("5 < 3", 0),
        ("5 <= 5", 1),
        ("5 >= 6", 0),
        ("4 == 4", 1),
        ("4 != 4", 0),
        ("4 > 9", 0),
        ("1 + 2 * 3 == 7", 1),
        ("2 == 3 == false", 1),
        ("3 == 3 == true", 1),
        ("1 < 2 && 2 < 3", 1),
        ("1 > 2 || 3 == 3", 1),
        ("!(1 == 2)", 1),
    ],
)
def test_comparisons_produce_bool(expression, expected):
    assert run_condition(expression) == expected


def test_bool_can_be_cast_to_int_explicitly():
    expression = (
        "int(3 < 5) + int(5 <= 5) + int(3 >= 3) + int(4 == 4) + int(4 != 5) + int(4 > 5)"
    )
    assert run_expr(expression) == 5


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("int(true)", 1),
        ("int(false)", 0),
        ("int(!true)", 0),
        ("int(!false)", 1),
        ("int(true && false)", 0),
        ("int(true || false)", 1),
        ("int(false || !false && true)", 1),
        ("int(!(1 == 2) && bool(5) && !bool(0))", 1),
        ("int(bool(0)) * 10 + int(bool(5))", 1),
        ("int(bool(0.0)) * 10 + int(bool(-2.5))", 1),
        ("int(true) + int(false) + int(true)", 2),
    ],
)
def test_bool_logic_and_bool_casts(expression, expected):
    assert run_expr(expression) == expected


def test_bool_variables_and_mutation():
    source = dedent(
        """\
        int main() {
            rw bool ready = false;
            if (!ready) {
                ready = true;
            }
            if (ready) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("int(false && (1 / 0 == 0))", 0),
        ("int(true || (1 / 0 == 0))", 1),
        ("int(true && (1 == 1))", 1),
        ("int(false || (1 == 1))", 1),
    ],
)
def test_logical_operators_short_circuit(expression, expected):
    assert run_expr(expression) == expected


def test_float_arithmetic_and_comparisons():
    source = dedent(
        """\
        int main() {
            float a = 1.5;
            float b = 2.25;
            bool ok = a + b == 3.75 && a * b == 3.375 && b / a == 1.5 && b - a == 0.75;
            if (ok && a < b && b > a && a <= 1.5 && b >= 2.25 && a != b) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_float_is_32_bit_and_float_64_is_64_bit():
    source = dedent(
        """\
        int main() {
            float small = 16777217.0;
            float_64 large = 16777217.0;
            if (small == 16777216.0) {
                if (large == 16777217.0) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_float_64_keeps_double_precision_results():
    source = dedent(
        """\
        int main() {
            float_64 a = 0.1;
            float_64 b = 0.2;
            if (a + b != 0.3) {
                if (a + b > 0.3) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("int(3.9)", 3),
        ("int(-3.9)", -3),
        ("int(float_64(3.9))", 3),
        ("int(float_64(-3.9))", -3),
        ("int(float_64(2147483647.9))", 2147483647),
        ("int(float_64(-2147483648.9))", -2147483648),
        ("int(int_64(5000000000))", 705032704),
        ("int(float(3) == 3.0)", 1),
        ("int(float(16777217) == 16777216.0)", 1),
        ("int(float(float_64(16777217.0)) == 16777216.0)", 1),
        ("int(float(true) == 1.0)", 1),
        ("int(float_64(false) == 0.0)", 1),
    ],
)
def test_explicit_numeric_and_float_casts(expression, expected):
    assert run_expr(expression) == expected


def test_int_64_cast_sign_extends_and_accepts_the_minimum_value():
    source = dedent(
        """\
        int main() {
            int a = -1;
            int_64 b = int_64(a);
            int_64 low = int_64(float_64(-9223372036854775808.0));
            if (b == -1 && low == -9223372036854775808) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_global_and_local_constants_work_end_to_end():
    source = dedent(
        """\
        const int BASE = 2 + 3 * 4;
        const int_64 BIG = 5000000000;
        const float HALF = 1.0 / 2.0;
        const float_64 RATIO = 3.0 / 4.0;
        const bool READY = true && (BASE == 14) && !false;
        const int MIN = -2147483648;
        int main() {
            const int LOCAL = BASE + 1;
            if (READY) {
                const int INNER = LOCAL * 2;
                if (INNER == 30 && int(HALF == 0.5) == 1 && int(RATIO == 0.75) == 1) {
                    if (BIG == 5000000000 && MIN == -2147483648) {
                        return LOCAL;
                    }
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 15


def test_local_const_can_be_used_inside_a_loop():
    source = dedent(
        """\
        int main() {
            const int LIMIT = 5;
            rw int total = 0;
            rw int i = 1;
            while (i <= LIMIT) {
                total = total + i;
                i = i + 1;
            }
            return total;
        }
        """
    )
    assert run(source) == 15


def test_const_logical_operators_short_circuit_at_compile_time():
    source = dedent(
        """\
        const bool NEVER = false && (1 / 0 == 0);
        const bool ALWAYS = true || (1 / 0 == 0);
        int main() {
            if (NEVER || !ALWAYS) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_if_else_mutates_only_the_selected_branch():
    source = dedent(
        """\
        int main() {
            rw int x = 10;
            if (x > 5) {
                x = x + 5;
            } else {
                x = 0;
            }
            return x;
        }
        """
    )
    assert run(source) == 15

    source = dedent(
        """\
        int main() {
            rw int x = 3;
            if (x > 5) {
                x = 100;
            } else {
                x = x - 1;
            }
            return x;
        }
        """
    )
    assert run(source) == 2


def test_while_loop_sums_one_to_one_hundred():
    source = dedent(
        """\
        int main() {
            rw int total = 0;
            rw int i = 1;
            while (i <= 100) {
                total = total + i;
                i = i + 1;
            }
            return total;
        }
        """
    )
    assert run(source) == 5050


def test_while_loop_can_run_zero_times():
    source = dedent(
        """\
        int main() {
            rw int i = 5;
            while (i < 5) {
                i = i + 1;
            }
            return i;
        }
        """
    )
    assert run(source) == 5


def test_nested_loops_reinitialize_loop_local_variables():
    source = dedent(
        """\
        int main() {
            rw int total = 0;
            rw int i = 1;
            while (i <= 3) {
                rw int j = 1;
                while (j <= 4) {
                    total = total + i * j;
                    j = j + 1;
                }
                i = i + 1;
            }
            return total;
        }
        """
    )
    assert run(source) == 60


def test_recursive_function():
    source = dedent(
        """\
        int fact(int n) {
            if (n <= 1) {
                return 1;
            } else {
                return n * fact(n - 1);
            }
        }
        int main() {
            return fact(10);
        }
        """
    )
    assert run(source) == 3628800


def test_forward_call_and_nested_calls():
    source = dedent(
        """\
        int main() {
            return twice(21);
        }
        int twice(int x) {
            return x + x;
        }
        """
    )
    assert run(source) == 42

    source = dedent(
        """\
        int add(int a, int b) {
            return a + b;
        }
        int mul(int a, int b) {
            return a * b;
        }
        int main() {
            return add(mul(2, 3), add(4, 5));
        }
        """
    )
    assert run(source) == 15


def test_function_arguments_are_passed_by_value():
    source = dedent(
        """\
        int bump(int x) {
            return x + 1;
        }
        int main() {
            int a = 5;
            return bump(a) * 10 + a;
        }
        """
    )
    assert run(source) == 65


def test_outer_rw_mutation_inside_a_nested_block_persists():
    source = dedent(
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
    assert run(source) == 12


def test_mutation_in_one_if_branch_does_not_run_the_other_branch():
    source = dedent(
        """\
        int main() {
            rw int seen = 0;
            if (1 == 1) {
                if (2 == 2) {
                    seen = 7;
                } else {
                    seen = 99;
                }
            } else {
                seen = 100;
            }
            return seen;
        }
        """
    )
    assert run(source) == 7


def test_repeated_runs_do_not_share_jit_state():
    first = "int main() { return 7; }"
    second = "int main() { return 35; }"
    assert run(first) == 7
    assert run(second) == 35
    assert run(first) == 7


def test_generated_llvm_ir_is_valid_for_mixed_types():
    source = dedent(
        """\
        int add(int a, int b) { return a + b; }
        float addf(float a, float b) { return a + b; }
        int_64 add64(int_64 a, int_64 b) { return a + b; }
        bool both(bool a, bool b) { return a && b; }
        int main() {
            if (add(20, 22) == 42 && addf(1.5, 2.25) == 3.75 && add64(1, 2) == 3) {
                if (both(true, true)) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    ir_text = compile_to_llvm(source)

    assert re.search(r'define i32 @"?\$fn\$add"?\(i32', ir_text)
    assert re.search(r'define float @"?\$fn\$addf"?\(float', ir_text)
    assert re.search(r'define i64 @"?\$fn\$add64"?\(i64', ir_text)
    assert re.search(r'define i1 @"?\$fn\$both"?\(i1', ir_text)
    assert re.search(r'define i32 @"?main"?\(\)', ir_text)

    try:
        llvm.initialize()
    except RuntimeError:
        pass
    llvm.initialize_native_target()
    module = llvm.parse_assembly(ir_text)
    module.verify()


def _run_source_in_subprocess(source: str) -> subprocess.CompletedProcess[str]:
    script = f"from mylang import run; run({source!r})"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "source",
    [
        "int main() { return 1 / 0; }",
        "int main() { return 1 % 0; }",
        "int main() { return -2147483648 / -1; }",
        "int main() { return -2147483648 % -1; }",
        (
            "int_64 bad(int_64 x, int_64 y) { return x / y; }\n"
            "int main() { return int(bad(-9223372036854775808, -1)); }"
        ),
        "int main() { float x = 1.0 / 0.0; return 0; }",
        "int main() { float x = 1.0 / -0.0; return 0; }",
        "int main() { float_64 x = 1.0 / 0.0; return 0; }",
        "int main() { int x = int(float_64(1.0e20)); return 0; }",
        "int main() { int x = int(float_64(2147483648.0)); return 0; }",
        "int main() { int_64 x = int_64(float_64(9223372036854775808.0)); return 0; }",
        "import math;\nint main() { return math.abs(-2147483648); }",
        "import math;\nint main() { int_64 x = math.abs(-9223372036854775808); return int(x); }",
        "int main() { rw int x = 1; x /= 0; return 0; }",
        "int main() { rw int x = 1; x %= 0; return 0; }",
        "int main() { rw float x = 1.0; x /= 0.0; return 0; }",
        "int main() { rw int_64 x = 5000000000; x /= int_64(0); return 0; }",
        (
            "int main() {\n"
            "    float huge = 3.0e38 * 2.0;\n"
            "    float nan = huge - huge;\n"
            "    int bad = int(nan);\n"
            "    return 0;\n"
            "}"
        ),
    ],
)
def test_division_and_invalid_cast_boundaries_trap(source):
    result = _run_source_in_subprocess(source)
    assert result.returncode != 0
