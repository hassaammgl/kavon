import subprocess
import sys
from textwrap import dedent

import pytest

from mylang import run


def run_strings(source: str) -> int:
    return run("import io;\nimport string;\n" + source)


def test_string_length_is_empty_equals_and_compare():
    source = dedent(
        """\
        int main() {
            string text = "hello";
            if (string.length(text) == 5 && string.length("") == 0) {
                if (!string.isEmpty(text) && string.isEmpty("")) {
                    if (string.equals(text, "hello") && !string.equals(text, "Hello")) {
                        if (string.compare("abc", "abd") == 0 - 1 &&
                            string.compare("abc", "abc") == 0 &&
                            string.compare("abd", "abc") == 1) {
                            return 1;
                        }
                    }
                }
            }
            return 0;
        }
        """
    )
    assert run_strings(source) == 1


def test_concat_char_at_and_substring():
    source = dedent(
        """\
        int main() {
            string joined = string.concat("foo", "bar");
            string sub = string.substring(joined, 1, 4);
            string empty = string.substring(joined, 3, 0);
            string first = string.charAt(joined, 0);
            string last = string.charAt(joined, 5);
            if (string.equals(joined, "foobar") && sub == "ooba") {
                if (empty == "" && first == "f" && last == "r") {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run_strings(source) == 1


def test_concat_with_empty_strings_and_nested_calls():
    source = dedent(
        """\
        int main() {
            string a = string.concat("", "x");
            string b = string.concat(a, "");
            string c = string.concat(b, b);
            string edge = string.substring("abc", 3, 0);
            string first = string.substring("abc", 0, 3);
            if (c == "xx" && edge == "" && first == "abc") {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_strings(source) == 1


def test_string_lengths_are_measured_in_utf8_bytes():
    source = dedent(
        """\
        int main() {
            if (string.length("é") == 2) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run_strings(source) == 1


def test_string_library_results_can_be_printed(capfd):
    source = dedent(
        """\
        int main() {
            io.print(
                string.concat("a", "b"),
                string.length("abc"),
                string.substring("hello", 1, 3),
                string.charAt("xyz", 2)
            );
            return 0;
        }
        """
    )
    result = run_strings(source)
    captured = capfd.readouterr()
    assert result == 0
    assert captured.out == "ab 3 ell z\n"


def _run_in_subprocess(source: str) -> subprocess.CompletedProcess[str]:
    script = f"from mylang import run; run({source!r})"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("source", "line", "reason"),
    [
        (
            'import string;\nint main() {\n    string ch = string.charAt("abc", 3);\n    return 0;\n}',
            3,
            "string.charAt index out of bounds",
        ),
        (
            'import string;\nint main() {\n    int i = 0 - 1;\n    string ch = string.charAt("abc", i);\n    return 0;\n}',
            4,
            "string.charAt index out of bounds",
        ),
        (
            'import string;\nint main() {\n    string ch = string.charAt("", 0);\n    return 0;\n}',
            3,
            "string.charAt index out of bounds",
        ),
        (
            'import string;\nint main() {\n    string s = string.substring("abc", 2, 2);\n    return 0;\n}',
            3,
            "string.substring range out of bounds",
        ),
        (
            'import string;\nint main() {\n    string s = string.substring("abc", 0 - 1, 1);\n    return 0;\n}',
            3,
            "string.substring range out of bounds",
        ),
        (
            'import string;\nint main() {\n    string s = string.substring("abc", 1, 0 - 1);\n    return 0;\n}',
            3,
            "string.substring range out of bounds",
        ),
        (
            'import string;\nint main() {\n    string s = string.substring("abc", 4, 0);\n    return 0;\n}',
            3,
            "string.substring range out of bounds",
        ),
    ],
)
def test_out_of_range_string_operations_fail_with_a_runtime_error(
    source, line, reason
):
    result = _run_in_subprocess(source)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"runtime error: line {line}: {reason}\n"
