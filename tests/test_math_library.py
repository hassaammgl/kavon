from textwrap import dedent

from mylang import run


def run_math(source: str) -> int:
    return run("import math;\n" + source)


def test_math_constants_and_constant_initializers():
    source = dedent(
        """\
        const float_64 PI_COPY = math.PI;
        const float_64 E_COPY = math.E;
        int main() {
            if (math.PI == PI_COPY && math.E == E_COPY) {
                if (math.PI > 3.14 && math.E > 2.71) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_pow_floor_ceil_sin_cos_tan_with_float_64():
    source = dedent(
        """\
        int main() {
            float_64 p = math.pow(2.0, 10.0);
            float_64 f = math.floor(-2.5);
            float_64 c = math.ceil(-2.5);
            float_64 s = math.sin(0.0);
            float_64 co = math.cos(0.0);
            float_64 t = math.tan(0.0);
            if (p == 1024.0 && f == -3.0 && c == -2.0) {
                if (s == 0.0 && co == 1.0 && t == 0.0) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_math_extra_functions_with_32_bit_float():
    source = dedent(
        """\
        int main() {
            float p = math.pow(2.0, 3.0);
            float r = math.sqrt(2.0);
            float f = math.floor(2.7);
            float c = math.ceil(2.1);
            if (p == 8.0 && f == 2.0 && c == 3.0) {
                if (r > 1.4 && r < 1.5) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_math_argument_types_follow_the_target_and_other_argument():
    source = dedent(
        """\
        int main() {
            float_64 p = math.pow(2.0, 10.0);
            bool b = math.pow(2.0, float_64(3.0)) == 8.0;
            float q = math.sin(0.0);
            float_64 r = math.pow(3.0, 2.0) + math.pow(4.0, 2.0);
            if (p == 1024.0 && b && q == 0.0) {
                if (math.sqrt(r) == 5.0) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1


def test_math_functions_nest_inside_each_other():
    source = dedent(
        """\
        int main() {
            float_64 result = math.sqrt(math.pow(3.0, 2.0) + math.pow(4.0, 2.0));
            if (result == 5.0) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_math(source) == 1
