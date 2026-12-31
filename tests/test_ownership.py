import shutil
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

from mylang import CompileError, build_executable, run
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check

ROOT = Path(__file__).resolve().parents[1]


def check_source(source: str):
    return check(parse(tokenize(source)))


def run_capture(source: str, capfd) -> tuple[int, str]:
    result = run(source)
    return result, capfd.readouterr().out


def test_string_move_and_return_transfer_ownership(capfd):
    source = dedent(
        """\
        import io;
        import string;

        string make() {
            string s = string.concat("hel", "lo");
            return s;
        }

        int consume(string value) {
            return string.length(value);
        }

        int main() {
            string a = make();
            string b = a;
            int n = consume(b);
            io.print(n, clone(a));
            return n;
        }
        """
    )
    # After `string b = a`, `a` is moved; `clone(a)` must be rejected.
    with pytest.raises(CompileError) as info:
        run(source)
    assert str(info.value) == "line 17: use of moved value 'a'"


def test_move_chain_into_function_argument(capfd):
    source = dedent(
        """\
        import io;
        import string;

        string make() {
            string s = string.concat("hel", "lo");
            return s;
        }

        int consume(string value) {
            return string.length(value);
        }

        int main() {
            string a = make();
            string b = a;
            return consume(b);
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 5
    assert output == ""


def test_clone_makes_independent_string_and_keeps_source_usable(capfd):
    source = dedent(
        """\
        import io;
        int main() {
            string a = "hello";
            string b = clone(a);
            rw string c = clone(a);
            c = "bye";
            io.print(a, b, c);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "hello hello bye\n"


def test_const_string_creates_fresh_owned_copies(capfd):
    source = dedent(
        """\
        import io;
        const string C = "hi";
        int main() {
            string a = C;
            string b = C;
            string c = a;
            io.print(b, c, C);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "hi hi hi\n"


def test_copy_types_keep_value_copy_semantics():
    source = dedent(
        """\
        class Point { int x; int y; }
        int main() {
            Point p = Point(3, 4);
            Point q = p;
            int[] a = [1, 2, 3];
            int[] b = a;
            return q.x * 100 + q.y * 10 + b[0] + b[1] + b[2];
        }
        """
    )
    assert run(source) == 3 * 100 + 4 * 10 + 6


def test_string_field_objects_move_clone_and_drop(capfd):
    source = dedent(
        """\
        import io;

        class User {
            rw string name;
            string label() { return clone(name); }
        }

        int main() {
            rw User a = User("Ali");
            User b = clone(a);
            a.name = "Bob";
            User c = a;
            io.print(b.label(), c.label());
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "Ali Bob\n"


def test_string_array_move_clone_and_element_assignment(capfd):
    source = dedent(
        """\
        import io;
        import string;

        int main() {
            rw string[] a = ["x", "y", "z"];
            rw string[] b = clone(a);
            string t = string.concat("a", "b");
            a[1] = t;
            rw string[] c = a;
            io.print(b[0], b[1], c[0], c[1], c[2]);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "x y x ab z\n"


def test_borrowed_string_arguments_do_not_move(capfd):
    source = dedent(
        """\
        import io;
        import string;

        int size(&string value) {
            return string.length(value);
        }

        string wrap(&string value) {
            return clone(value);
        }

        int main() {
            string s = "hello";
            string t = wrap(&s);
            io.print(s, t, size(&s), string.length(s), s == "hello");
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "hello hello 5 5 true\n"


def test_builtin_string_library_borrows_arguments(capfd):
    source = dedent(
        """\
        import io;
        import string;
        int main() {
            string a = "hello";
            string b = string.substring(a, 1, 3);
            io.print(a, b, string.charAt(a, 0), string.compare(a, b));
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "hello ell h 1\n"


def test_readonly_and_mutable_scalar_borrows(capfd):
    source = dedent(
        """\
        import io;

        int add(&int a, &int b) { return a + b; }
        int inc(&rw int value) { value = value + 1; return value; }
        int twice(&rw int value) { return inc(&rw value) + inc(&rw value); }

        int main() {
            rw int v = 1;
            int result = twice(&rw v);
            io.print(result, v, add(&v, &v));
            return v;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 3
    assert output == "5 3 6\n"


def test_array_borrows_with_runtime_length_and_mutation(capfd):
    source = dedent(
        """\
        import io;

        int sum(&int[] values) {
            rw int total = 0;
            for (rw int i = 0; i < values.length; i++) {
                total += values[i];
            }
            return total;
        }

        int bump(&rw int[] values, int index) {
            values[index] = values[index] + 1;
            return values[index];
        }

        int main() {
            rw int[] values = [1, 2, 3];
            int before = sum(&values);
            int changed = bump(&rw values, 1);
            io.print(before, changed, sum(&values), values[1]);
            return sum(&values);
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 7
    assert output == "6 3 7 3\n"


def test_class_borrows_fields_methods_and_mutation(capfd):
    source = dedent(
        """\
        import io;

        class Point {
            rw int x;
            rw int y;
            int sum() { return x + y; }
            rw int bump(int d) { x += d; return x; }
        }

        int total(&Point p) { return p.sum(); }
        int bump_it(&rw Point p) {
            p.x = p.x + 10;
            return p.bump(1);
        }

        int main() {
            rw Point q = Point(3, 4);
            int a = total(&q);
            int b = bump_it(&rw q);
            io.print(a, b, q.sum(), q.x);
            return q.x;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 14
    assert output == "7 14 18 14\n"


def test_borrows_of_fields_and_array_elements(capfd):
    source = dedent(
        """\
        import io;

        class P { rw int x; }
        int inc(&rw int value) { value = value + 1; return value; }
        int read(&int value) { return value * 2; }

        int main() {
            rw P p = P(5);
            rw int[] a = [10, 20];
            inc(&rw p.x);
            inc(&rw a[1]);
            io.print(read(&p.x), read(&a[1]));
            return p.x;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 6
    assert output == "12 42\n"


def test_mutable_string_reference_can_replace_caller_value(capfd):
    source = dedent(
        """\
        import io;
        import string;

        int replace(&rw string dst, &string src) {
            dst = clone(src);
            return string.length(dst);
        }

        int main() {
            rw string a = "old";
            string b = "new";
            int n = replace(&rw a, &b);
            io.print(n, a, b);
            return n;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 3
    assert output == "3 new new\n"


def test_loop_cleanup_handles_continue_break_and_return(capfd):
    source = dedent(
        """\
        import io;
        import string;

        int work(int limit) {
            rw int total = 0;
            for (rw int i = 0; i < limit; i++) {
                if (i == 2) {
                    continue;
                }
                string s = string.concat("a", "b");
                if (i == 5) {
                    return string.length(s);
                }
                total += string.length(s);
            }
            return total;
        }

        int main() {
            io.print(work(10), work(3));
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "2 4\n"


def test_reassigning_in_both_if_branches_makes_value_valid_again(capfd):
    source = dedent(
        """\
        import io;
        int main() {
            rw string s = "start";
            int x = 1;
            if (x == 1) {
                string t = s;
                s = "left";
            } else {
                s = "right";
            }
            io.print(s);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "left\n"


def test_owned_strings_are_freed_each_iteration(tmp_path):
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if compiler is None:
        pytest.skip("no C compiler available to build the measurement launcher")
    runner = tmp_path / "runner"
    built = subprocess.run(
        [compiler, "-O2", str(ROOT / "benchmarks" / "runner.c"), "-o", str(runner)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert built.returncode == 0, built.stderr

    source = dedent(
        """\
        import io;
        import string;
        int main() {
            rw int_64 total = 0;
            for (rw int i = 0; i < 1000000; i++) {
                string s = string.concat("hello", string.concat("wo", "rld"));
                total += int_64(string.length(s));
            }
            io.print(total);
            return 0;
        }
        """
    )
    executable = tmp_path / "churn"
    build_executable(source, executable, opt_level=2)
    metrics = tmp_path / "metrics.txt"
    completed = subprocess.run(
        [str(runner), str(metrics), str(executable)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    assert completed.stdout == "10000000\n"
    _seconds, maxrss_kb, exit_code = metrics.read_text().split()
    assert int(exit_code) == 0
    # If the loop-local string or nested temporary leaked, 1M allocations
    # would push RSS well past this bound. With ownership/drops it stays near
    # the normal process baseline (~2-4 MiB).
    assert int(maxrss_kb) < 20 * 1024


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            'int main() { string a = "x"; string b = a; string c = a; return 0; }\n',
            "line 1: use of moved value 'a'",
        ),
        (
            'int main() { string a = "x"; if (true) { string b = a; } string c = a; return 0; }\n',
            "line 1: use of moved value 'a'",
        ),
        (
            'int main() { rw string a = "x"; a = a; return 0; }\n',
            "line 1: cannot move 'a' into itself; use clone(a)",
        ),
        (
            'class U { string name; }\nint main() { U u = U("a"); string s = u.name; string t = u.name; return 0; }\n',
            "line 2: use of moved value 'u.name'",
        ),
        (
            'int main() { string[] a = ["x", "y"]; int i = 0; string s = a[i]; return 0; }\n',
            "line 1: cannot move out of array element 'a[...]'; use clone(a[...])",
        ),
        (
            'string get(&string s) { return s; }\nint main() { string a = "x"; return 0; }\n',
            "line 1: cannot move out of borrowed reference 's'; use clone(s)",
        ),
        (
            'class U { string name; }\nint main() { U a = clone(U("x")); return 0; }\n',
            "line 2: clone of type U requires a variable, field, or array element",
        ),
        (
            'import io;\nint f(string s) { return 1; }\nint main() { string a = "x"; int n = f(a); io.print(a); return 0; }\n',
            "line 3: use of moved value 'a'",
        ),
        (
            'int f(string s) { return 1; }\nint main() { string a = "x"; return f(&a); }\n',
            "line 2: borrow expressions are only allowed as arguments to reference parameters",
        ),
        (
            'int f(&string s) { return 1; }\nint main() { string a = "x"; return f(a); }\n',
            "line 2: argument 1 of 'f' expects &string; pass a borrow such as '&x' or '&rw x'",
        ),
        (
            "int f(&rw int x) { return x; }\nint main() { rw int v = 1; return f(&v); }\n",
            "line 2: argument 1 of 'f' expects &rw int, found &int",
        ),
        (
            "int f(&int x) { return x; }\nint main() { rw int v = 1; return f(&rw v); }\n",
            "line 2: argument 1 of 'f' expects &int, found &rw int",
        ),
        (
            "int f(&rw int x) { return x; }\nint main() { int v = 1; return f(&rw v); }\n",
            "line 2: cannot mutably borrow 'v', declare it with 'rw'",
        ),
        (
            "int f(&int x) { x = 2; return x; }\nint main() { int v = 1; return f(&v); }\n",
            "line 1: cannot change 'x', it is a read-only reference",
        ),
        (
            "int f(&rw int a, &int b) { return a + b; }\nint main() { rw int v = 1; return f(&rw v, &v); }\n",
            "line 2: cannot borrow 'v' as read-only while it is mutably borrowed in this call",
        ),
        (
            "int f(&rw int a, &rw int b) { return a + b; }\nint main() { rw int v = 1; return f(&rw v, &rw v); }\n",
            "line 2: cannot mutably borrow 'v' because it is already borrowed or moved in this call",
        ),
        (
            'int show(&string s) { return 1; }\nint both(&string a, string b) { return 2; }\nint main() { string s = "x"; return both(&s, s); }\n',
            "line 3: cannot move 's' while it is borrowed in this call",
        ),
        (
            "int f(&int x) { return x; }\nint main() { const int N = 1; return f(&N); }\n",
            "line 2: cannot borrow compile-time constant 'N'",
        ),
        (
            "int f(&int x) { return x; }\nint main() { return f(&5); }\n",
            "line 2: cannot borrow this value; borrow a variable, field, or array element",
        ),
        (
            "int inc(&rw int v) { v = v + 1; return v; }\nclass C {\n    rw int x;\n    int bad() { return inc(&rw x); }\n}\nint main() { return 0; }\n",
            "line 4: cannot mutably borrow field 'x' in a read-only method",
        ),
        (
            "int inc(&rw int v) { v = v + 1; return v; }\nclass C {\n    int x;\n    rw int bad() { return inc(&rw x); }\n}\nint main() { return 0; }\n",
            "line 4: field 'x' is read-only; declare it with 'rw'",
        ),
        (
            "int main() { int x = clone(); return 0; }\n",
            "line 1: bad call to 'clone'",
        ),
        (
            "int clone(int x) { return x; }\nint main() { return 0; }\n",
            "line 1: 'clone' is a reserved builtin name",
        ),
        (
            "class C { int x; int clone() { return x; } }\nint main() { return 0; }\n",
            "line 1: 'clone' is a reserved builtin name",
        ),
        (
            'class U { string name; }\nint main() { U a = U("x"); U b = a; string s = a.name; return 0; }\n',
            "line 2: use of moved value 'a'",
        ),
        (
            'class U { string name; int total() { return 1; } }\nint main() { U a = U("x"); U b = a; int n = a.total(); return 0; }\n',
            "line 2: use of moved value 'a'",
        ),
        (
            'int f(&int[] a) { a[0] = 1; return a[0]; }\nint main() { int[] x = [1, 2]; return f(&x); }\n',
            "line 1: cannot change 'a', declare it with 'rw'",
        ),
    ],
)
def test_ownership_and_borrow_errors(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)

    assert str(info.value) == expected
