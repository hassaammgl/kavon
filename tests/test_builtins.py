from textwrap import dedent

from mylang import run


def run_math(source: str) -> int:
    return run("import math;\n" + source)


def test_abs_works_for_every_numeric_type():
    source = dedent(
        """\
        int main() {
            if (math.abs(-7) == 7 && math.abs(int_64(-5000000000)) == 5000000000) {
                if (math.abs(-2.5) == 2.5 && math.abs(float_64(-3.25)) == 3.25) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_abs_uses_the_target_type_for_integer_literals():
    source = dedent(
        """\
        int main() {
            int_64 x = math.abs(-5000000000);
            if (x == 5000000000) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_min_and_max_work_for_every_numeric_type():
    source = dedent(
        """\
        int main() {
            if (math.min(3, 7) == 3 && math.max(3, 7) == 7) {
                if (math.min(int_64(5000000000), 5000000007) == 5000000000 &&
                    math.max(int_64(5000000000), 5000000007) == 5000000007) {
                    if (math.min(1.5, 2.5) == 1.5 &&
                        math.max(float_64(-1.5), 0.5) == 0.5) {
                        return 1;
                    }
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_min_and_max_infer_literal_types_from_the_other_argument():
    source = dedent(
        """\
        int main() {
            bool a = math.min(1, int_64(2)) == 1;
            bool b = math.max(int_64(2), 1) == 2;
            bool c = math.min(1.0, float_64(2.0)) == 1.0;
            bool d = math.max(float_64(2.0), 1.0) == 2.0;
            if (a && b && c && d) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_min_and_max_can_take_negative_values():
    source = dedent(
        """\
        int main() {
            if (math.min(-5, -2) == -5 && math.max(-5, -2) == -2) {
                if (math.min(-2.5, -1.5) == -2.5 && math.max(-2.5, -1.5) == -1.5) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_sqrt_returns_the_same_float_type():
    source = dedent(
        """\
        int main() {
            float a = math.sqrt(9.0);
            float_64 b = math.sqrt(2.25);
            if (a == 3.0 && b == 1.5) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1
