from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_local_readonly_and_mutable_references_to_scalars():
    source = dedent(
        """\
        int add10(ref int value) {
            return value + 10;
        }
        int main() {
            rw int total = 5;
            if (true) {
                ref int read_only = total;
                if (read_only != 5 || add10(read_only) != 15) {
                    return 0;
                }
            }
            if (true) {
                rw ref int writable = total;
                writable = 10;
                writable += 5;
                writable++;
                if (add10(writable) != 26) {
                    return 0;
                }
            }
            return total;
        }
        """
    )
    assert run(source) == 16


def test_local_references_string_mutation_and_clone(capfd):
    source = dedent(
        """\
        import io;
        import string;
        int main() {
            rw string text = "hello";
            if (true) {
                rw ref string reference = text;
                reference = string.concat(reference, " world");
                string copy = clone(reference);
                io.print(copy, string.length(copy));
            }
            ref string final_reference = text;
            return string.length(final_reference);
        }
        """
    )
    assert run(source) == 11
    captured = capfd.readouterr()
    assert captured.out == "hello world 11\n"


def test_local_reference_scope_release_and_nested_blocks():
    source = dedent(
        """\
        int main() {
            rw int x = 1;
            if (true) {
                rw ref int r = x;
                r = 4;
            }
            x = 7;
            if (true) {
                ref int r = x;
                if (r != 7) { return 0; }
            }
            return x;
        }
        """
    )
    assert run(source) == 7


def test_local_reference_branch_and_loop_scopes():
    source = dedent(
        """\
        int main() {
            rw int x = 1;
            for (rw int i = 0; i < 3; i++) {
                rw ref int r = x;
                r += 1;
            }
            if (x != 4) { return 0; }
            if (true) {
                rw ref int inner = x;
                inner = 10;
            } else {
                rw ref int other = x;
                other = 20;
            }
            x = 11;
            return x;
        }
        """
    )
    assert run(source) == 11


def test_outer_reference_blocks_mutation_inside_loop_and_branch():
    sources = [
        dedent(
            """\
            int main() {
                rw int x = 1;
                rw ref int r = x;
                for (rw int i = 0; i < 2; i++) {
                    x = 3;
                }
                return r;
            }
            """
        ),
        dedent(
            """\
            int main() {
                rw int x = 1;
                rw ref int r = x;
                if (true) {
                    x = 3;
                }
                return r;
            }
            """
        ),
    ]
    for source in sources:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert "cannot change 'x' while it is borrowed" in str(info.value)


def test_local_references_to_class_fields_and_elements():
    source = dedent(
        """\
        class Point {
            rw int x;
            rw int y;
        }
        int main() {
            rw Point p = Point(1, 2);
            rw list<int> values = [10, 20, 30];
            if (true) {
                rw ref int px = p.x;
                px = 5;
                // Disjoint field access is allowed while p.x is borrowed.
                p.y = 7;
            }
            if (true) {
                ref int second = values[1];
                if (second != 20) { return 0; }
            }
            if (true) {
                rw ref int second = values[1];
                second = 25;
            }
            if (p.x != 5 || p.y != 7 || values[1] != 25) {
                return 0;
            }
            return p.x + p.y + values[1];
        }
        """
    )
    assert run(source) == 37


def test_local_reference_to_fixed_array_and_collection():
    source = dedent(
        """\
        int main() {
            rw int[] nums = [1, 2, 3];
            if (true) {
                rw ref int[] reference = nums;
                reference[1] = 9;
                if (reference.length != 3) { return 0; }
            }
            rw list<int> values = [1, 2];
            if (true) {
                rw ref list<int> reference = values;
                reference.push(3);
                reference[0] = 7;
                int first = reference[0];
                if (first != 7) { return 0; }
            }
            if (nums[1] != 9 || values.length != 3 || values[0] != 7) {
                return 0;
            }
            return nums[1] + values.length + values[0];
        }
        """
    )
    assert run(source) == 19


def test_local_reference_to_class_and_method_mutation():
    source = dedent(
        """\
        class Counter {
            rw int value;
            rw int bump() {
                value++;
                return value;
            }
        }
        int main() {
            rw Counter counter = Counter(1);
            if (true) {
                rw ref Counter reference = counter;
                reference.bump();
                reference.value = reference.value + 5;
            }
            ref Counter read_only = counter;
            if (read_only.value != 7) { return 0; }
            return counter.value;
        }
        """
    )
    assert run(source) == 7


def test_local_reference_call_borrow_forwarding():
    source = dedent(
        """\
        int get(ref int value) {
            return value;
        }
        int main() {
            rw int x = 3;
            if (true) {
                rw ref int r = x;
                if (get(r) != 3) { return 0; }
            }
            int y = x;
            if (true) {
                ref int r2 = y;
                ref int r3 = r2;
                if (get(r2) != 3 || get(r3) != 3) { return 0; }
            }
            return y;
        }
        """
    )
    assert run(source) == 3


def test_local_reference_declaration_in_for_init():
    source = dedent(
        """\
        int main() {
            rw int x = 0;
            for (rw ref int r = x; r < 3; r++) {
                // loop step mutates x through the for-scoped reference
            }
            return x;
        }
        """
    )
    assert run(source) == 3


def test_local_reference_inside_class_method_bare_field():
    source = dedent(
        """\
        class Box {
            rw int value;
            rw int bump() {
                if (true) {
                    rw ref int r = value;
                    r = r + 5;
                }
                return value;
            }
        }
        int main() {
            rw Box b = Box(1);
            return b.bump();
        }
        """
    )
    assert run(source) == 6


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "int main() { int x = 1; ref int r = x; r = 2; return x; }\n",
            "line 1: cannot change 'r', it is a read-only reference",
        ),
        (
            "int main() { int x = 1; rw ref int r = x; return x; }\n",
            "line 1: cannot mutably borrow 'x', declare it with 'rw'",
        ),
        (
            "int main() { rw int x = 1; rw ref int r = x; x = 2; return r; }\n",
            "line 1: cannot change 'x' while it is borrowed",
        ),
        (
            "int main() { rw int x = 1; rw ref int r = x; return x + r; }\n",
            "line 1: cannot use 'x' while it is mutably borrowed",
        ),
        (
            "int main() { rw int x = 1; ref int r = x; rw ref int m = x; return r; }\n",
            "line 1: cannot mutably borrow 'x' while it is already borrowed",
        ),
        (
            "int main() { rw int x = 1; rw ref int r = x; ref int m = x; return r; }\n",
            "line 1: cannot use 'x' while it is mutably borrowed",
        ),
        (
            'import string;\nint main() { string s = "a"; ref string r = s; string t = s; return 0; }\n',
            "line 2: cannot move 's' while it is borrowed",
        ),
        (
            'import string;\nint take(string s) { return 1; }\nint main() { string s = "a"; ref string r = s; return take(s); }\n',
            "line 3: cannot move 's' while it is borrowed",
        ),
        (
            "int mutate(rw ref list<int> values) { values.push(1); return 0; }\n"
            "int main() { rw list<int> a = [1]; ref int r = a[0]; return mutate(a); }\n",
            "line 2: cannot mutably borrow 'a' while it is already borrowed",
        ),
        (
            "int main() { rw list<int> a = [1, 2]; ref int r = a[0]; a.push(3); return r; }\n",
            "line 1: cannot change 'a' while it is borrowed",
        ),
        (
            "int main() { rw list<int> a = [1, 2]; rw ref int r = a[0]; a[0] = 5; return r; }\n",
            "line 1: cannot change 'a.[0]' while it is borrowed",
        ),
        (
            "class P { rw int x; rw int y; }\n"
            "int main() { rw P p = P(1, 2); rw ref int r = p.x; p.x = 3; return r; }\n",
            "line 2: cannot change 'p.x' while it is borrowed",
        ),
        (
            "class P { rw int x; rw int y; }\n"
            "int main() { rw P p = P(1, 2); rw ref int r = p.x; return p.x + r; }\n",
            "line 2: cannot use 'p.x' while it is mutably borrowed",
        ),
        (
            "int main() { rw int x = 1; ref int r = x; int y = r + x; return y; }\n",
            "2",
        ),
        (
            "int main() { ref int r = 5; return 0; }\n",
            "line 1: cannot borrow this value; borrow a variable, field, or array element",
        ),
        (
            "int main() { const int N = 1; ref int r = N; return r; }\n",
            "line 1: cannot borrow compile-time constant 'N'",
        ),
        (
            "int main() { int x = 1; ref Int r = x; return 0; }\n",
            "line 1: unknown type 'Int'",
        ),
        (
            "int main() { int x = 1; rw ref int r = x; return 0; }\n",
            "line 1: cannot mutably borrow 'x', declare it with 'rw'",
        ),
        (
            "int main() { rw int x = 1; ref int r = x; ref int m = r; rw ref int w = x; return r; }\n",
            "line 1: cannot mutably borrow 'x' while it is already borrowed",
        ),
    ],
)
def test_local_reference_errors(source, expected):
    if expected.isdigit():
        assert run(source) == int(expected)
        return
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == expected


def test_local_reference_llvm_valid_and_native_drops_safe():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        import string;
        int main() {
            rw string s = "abc";
            if (true) {
                rw ref string r = s;
                r = string.concat(r, "def");
            }
            return string.length(s);
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 6
