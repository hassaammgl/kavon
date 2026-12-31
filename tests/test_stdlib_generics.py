import subprocess
from textwrap import dedent

import pytest

from kavon import run
from kavon.errors import CompileError
from kavon.native import build_executable


def test_collections_stdlib_generic_algorithms_on_int_lists():
    source = dedent(
        """\
        import collections;
        int main() {
            rw list<int> xs = [3, 9, 5];
            if (collections.firstOr(xs, 0) != 3) { return 0; }
            int target = 9;
            if (collections.indexOf(xs, target) != 1) { return 0; }
            if (!collections.contains(xs, target)) { return 0; }
            if (collections.sumWith(xs, 0) != 17) { return 0; }
            if (collections.maxValue(xs) != 9) { return 0; }
            collections.reverse(xs);
            return xs[0] * 10 + xs[2];
        }
        """
    )
    assert run(source) == 53


def test_collections_stdlib_generic_algorithms_on_strings_and_floats():
    source = dedent(
        """\
        import collections;
        import string;
        int main() {
            list<string> words = ["a", "b", "c"];
            string fallback = "z";
            string first = collections.firstOr(words, fallback);
            string target = "c";
            int at = collections.indexOf(words, target);
            list<float> vals = [1.5, 2.5];
            int total = int(collections.sumWith(vals, 0.0));
            return string.length(first) + at + total;
        }
        """
    )
    assert run(source) == 1 + 2 + 4


def test_collections_stdlib_constraints_reject_incompatible_types():
    with pytest.raises(CompileError) as info:
        run(
            'import collections;\n'
            'int main() { list<string> xs = ["a"]; return collections.sumWith(xs, "x"); }\n'
        )
    assert "does not satisfy constraint 'T: Numeric'" in str(info.value)

    with pytest.raises(CompileError) as info:
        run(
            'import collections;\n'
            'int main() { rw list<string> xs = ["a"]; collections.reverse(xs); return 0; }\n'
        )
    assert "does not satisfy constraint 'T: Copy'" in str(info.value)


def test_collections_stdlib_native_build_clean(tmp_path):
    source = dedent(
        """\
        import collections;
        int main() {
            list<int> xs = [4, 1, 7];
            return collections.sumWith(xs, 0) + collections.maxValue(xs);
        }
        """
    )
    executable = tmp_path / "std_generic"
    build_executable(source, executable, opt_level=2)
    result = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin", "MALLOC_CHECK_": "3"},
    )
    assert result.returncode == 19
    assert result.stderr == ""


def test_collections_stdlib_generic_map_stack_and_queue_helpers():
    source = dedent(
        """\
        import collections;
        int main() {
            rw map<string, int> table = map<string, int>();
            string key = "missing";
            if (collections.mapContains(table, key)) { return 0; }
            int got = collections.mapGetOr(table, key, 7);
            rw stack<int> st = stack<int>();
            int top = collections.stackPeekOr(st, 5);
            rw queue<int> q = queue<int>();
            int front = collections.queuePeekOr(q, 6);
            return got + top + front;
        }
        """
    )
    assert run(source) == 18
