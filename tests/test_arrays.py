import subprocess
import sys
from textwrap import dedent

import pytest

from mylang import run


def test_array_literal_length_and_indexing():
    source = dedent(
        """\
        int main() {
            int[] a = [10, 20, 30];
            return a.length * 100 + a[0] + a[2];
        }
        """
    )
    assert run(source) == 340


def test_rw_array_elements_and_element_type_inference():
    source = dedent(
        """\
        int main() {
            rw int_64[] big = [1, 5000000000, 3];
            rw float_64[] fs = [1.5, 2.25, 0.1];
            big[0] = 7000000000;
            fs[2] = fs[2] + 0.2;
            if (big.length == 3 && big[0] == 7000000000 && big[1] == 5000000000) {
                if (fs[1] == 2.25 && fs[2] != 0.3 && fs[2] > 0.3) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_arrays_have_value_copy_semantics():
    source = dedent(
        """\
        int main() {
            rw int[] a = [1, 2, 3];
            rw int[] b = a;
            a[0] = 99;

            rw int[] c = [4, 5, 6];
            c = b;
            b[1] = 77;

            if (a[0] == 99 && a[1] == 2 && b[0] == 1 && b[1] == 77) {
                if (c[0] == 1 && c[1] == 2) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_arrays_of_strings_and_bools():
    source = dedent(
        """\
        int main() {
            string[] names = ["a", "bb", "ccc"];
            bool[] flags = [true, false, true];
            if (names.length == 3 && names[2] == "ccc") {
                if (flags[0] && !flags[1] && flags[2]) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_array_index_can_be_a_computed_int_expression():
    source = dedent(
        """\
        int main() {
            int[] a = [1, 2, 3];
            const int N = a.length;
            rw int i = 1;
            if (N == 3 && a[i + 1] == 3 && a[0] == 1) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_array_elements_can_be_updated_in_a_loop():
    source = dedent(
        """\
        int main() {
            rw int[] values = [2, 4, 6, 8];
            rw int total = 0;
            for (rw int i = 0; i < values.length; i++) {
                total += values[i];
                values[i] = values[i] + 1;
            }
            return total + values[3];
        }
        """
    )
    assert run(source) == 29


def _run_in_subprocess(source: str) -> subprocess.CompletedProcess[str]:
    script = f"from mylang import run; run({source!r})"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("source", "line"),
    [
        (
            "int main() {\n    int[] a = [1, 2, 3];\n    int i = 3;\n    return a[i];\n}",
            4,
        ),
        (
            "int main() {\n    int[] a = [1, 2, 3];\n    int i = 0 - 1;\n    return a[i];\n}",
            4,
        ),
        (
            "int main() {\n    rw int[] a = [1, 2, 3];\n    a[3] = 9;\n    return 0;\n}",
            3,
        ),
        (
            "int main() {\n    rw int[] a = [1, 2, 3];\n    int i = 0 - 1;\n    a[i] = 9;\n    return 0;\n}",
            4,
        ),
    ],
)
def test_out_of_bounds_array_access_fails_with_a_runtime_error(source, line):
    result = _run_in_subprocess(source)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"runtime error: line {line}: array index out of bounds\n"
