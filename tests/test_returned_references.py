from pathlib import Path
from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_returned_readonly_ref_from_array_elided_parameter_lifetime():
    source = dedent(
        """\
        ref int first(ref int[] values) {
            return values[0];
        }
        int main() {
            rw int[] values = [4, 9];
            int direct = first(values);
            values[0] = 10;
            if (direct != 4 || values[0] != 10) {
                return 0;
            }
            if (true) {
                ref int held = first(values);
                if (held != 10) {
                    return 0;
                }
            }
            values[0] = 12;
            return values[0];
        }
        """
    )
    assert run(source) == 12


def test_returned_ref_binding_borrows_source_until_scope_exit():
    bad = dedent(
        """\
        ref int first(ref int[] values) {
            return values[0];
        }
        int main() {
            rw int[] values = [1, 2];
            if (true) {
                ref int held = first(values);
                values[0] = 9;
                return held;
            }
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad)
    assert str(info.value) == (
        "line 8: cannot change 'values.[0]' while it is borrowed"
    )

    move_bad = dedent(
        """\
        int take(ref int[] values) { return values[0]; }
        ref int first(ref int[] values) { return values[0]; }
        int main() {
            rw int[] values = [1, 2];
            ref int held = first(values);
            int v = take(values);
            return held;
        }
        """
    )
    # Reading through another read-only reference parameter is allowed; the
    # source remains borrowed read-only, not moved.
    assert run(move_bad) == 1


def test_explicit_lifetimes_disambiguate_multiple_reference_parameters():
    source = dedent(
        """\
        ref<a> int pick(ref<a> int a, ref<a> int b) {
            if (a > b) {
                return a;
            }
            return b;
        }
        ref<a> int firstAgainst(ref<a> int[] values, ref int ignored) {
            return values[0];
        }
        int main() {
            rw int[] xs = [2, 7];
            rw int x = 3;
            rw int y = 8;
            if (true) {
                ref int p = pick(x, y);
                if (p != y) {
                    return 0;
                }
            }
            if (true) {
                ref int q = firstAgainst(xs, x);
                if (q != 2) {
                    return 0;
                }
            }
            return pick(xs[0], xs[1]) + x;
        }
        """
    )
    assert run(source) == 10


def test_lifetime_definition_errors_are_line_numbered():
    cases = [
        (
            "ref int choose(ref int a, ref int b) { return a; }\n"
            "int main() { return 0; }\n",
            "line 1: returned reference of function 'choose' is ambiguous; "
            "add a lifetime annotation such as ref<a> T to the return type "
            "and the matching reference parameter",
        ),
        (
            "ref int bad() { return 0; }\n"
            "int main() { return 0; }\n",
            "line 1: returned reference of function 'bad' needs a reference "
            "parameter to borrow from",
        ),
        (
            "ref<a> int bad(ref int x) { return x; }\n"
            "int main() { return 0; }\n",
            "line 1: unknown lifetime 'a' in returned reference of function "
            "'bad'; annotate a reference parameter with ref<a>",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_returned_mutable_ref_mutates_through_binding_and_scope_releases():
    source = dedent(
        """\
        rw ref int first(rw ref int[] values) {
            return values[0];
        }
        int main() {
            rw int[] values = [1, 2];
            if (true) {
                rw ref int held = first(values);
                held = 7;
                held += 2;
            }
            values[1] = 4;
            return values[0] + values[1];
        }
        """
    )
    assert run(source) == 13

    readonly = dedent(
        """\
        rw ref int first(rw ref int[] values) {
            return values[0];
        }
        int main() {
            rw int[] values = [1, 2];
            ref int held = first(values);
            held = 5;
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(readonly)
    assert str(info.value) == (
        "line 7: cannot change 'held', it is a read-only reference"
    )


def test_returned_ref_from_class_field_methods_and_self_lifetime():
    source = dedent(
        """\
        class Box {
            rw int value;
            ref<self> int get() { return value; }
            rw rw ref<self> int getMut() { return value; }
            ref int choose(ref int other) { return other; }
        }
        ref int getBoxValue(ref Box box) {
            return box.get();
        }
        int main() {
            rw Box box = Box(3);
            rw int other = 9;
            if (true) {
                ref int r = box.get();
                if (r != 3) {
                    return 0;
                }
            }
            if (true) {
                rw ref int m = box.getMut();
                m = 8;
            }
            if (true) {
                ref int chosen = box.choose(other);
                if (chosen != 9) {
                    return 0;
                }
            }
            if (true) {
                ref int via = getBoxValue(box);
                if (via != 8) {
                    return 0;
                }
            }
            return box.value;
        }
        """
    )
    assert run(source) == 8


def test_returned_ref_from_temporary_receiver_is_rejected():
    source = dedent(
        """\
        class Box {
            rw int value;
            ref<self> int get() { return value; }
        }
        int main() {
            return Box(5).get();
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == (
        "line 6: cannot return a reference to a temporary method receiver"
    )


def test_returned_ref_across_branches_and_loops():
    source = dedent(
        """\
        ref<a> int pick(ref<a> int a, ref<a> int b, int n) {
            if (n == 0) {
                return a;
            }
            for (rw int i = 0; i < n; i++) {
                if (i == 1) {
                    return b;
                }
            }
            while (n < 0) {
                return a;
            }
            return b;
        }
        int main() {
            rw int a = 2;
            rw int b = 3;
            if (true) {
                if (pick(a, b, 0) != 2) {
                    return 0;
                }
            }
            if (true) {
                if (pick(a, b, 3) != 3) {
                    return 0;
                }
            }
            return pick(a, b, -1);
        }
        """
    )
    assert run(source) == 2


def test_returning_dangling_references_is_rejected():
    cases = [
        (
            "ref int bad(ref int n) { return 5; }\n"
            "int main() { return 0; }\n",
            "line 1: cannot return reference to a temporary value",
        ),
        (
            "ref int bad(ref int x) { int local = 5; return local; }\n"
            "int main() { return 0; }\n",
            "line 1: cannot return reference to local variable 'local' or "
            "its fields/elements",
        ),
        (
            "class P { rw int x; }\n"
            "ref int bad(ref int n) { P p = P(n); return p.x; }\n"
            "int main() { return 0; }\n",
            "line 2: cannot return reference to local variable 'p' or its "
            "fields/elements",
        ),
        (
            "ref int bad(ref int n) {\n"
            "    rw int local = n;\n"
            "    ref int r = local;\n"
            "    return r;\n"
            "}\n"
            "int main() { return 0; }\n",
            "line 4: cannot return reference to local variable 'local' or "
            "its fields/elements",
        ),
        (
            "ref int bad(ref int n) { return n + 1; }\n"
            "int main() { return 0; }\n",
            "line 1: cannot return reference to a temporary value",
        ),
        (
            "rw ref int bad(ref int n) { return n; }\n"
            "int main() { return 0; }\n",
            "line 1: cannot return rw ref int from a read-only place",
        ),
        (
            "ref<a> int bad(ref int x) { return x; }\n"
            "int main() { return 0; }\n",
            "line 1: unknown lifetime 'a' in returned reference of function "
            "'bad'; annotate a reference parameter with ref<a>",
        ),
        (
            "class P { rw int x; ref int bad(ref int a, ref int b) { return a; } }\n"
            "int main() { return 0; }\n",
            "line 1: returned reference of method 'P.bad' is ambiguous; add "
            "a lifetime annotation (ref<self> for the receiver or a matching "
            "ref<name> lifetime on a reference parameter)",
        ),
        (
            "class P { rw int x; ref int bad(ref int other) { return x; } }\n"
            "int main() { return 0; }\n",
            "line 1: cannot return reference to the method receiver; use a "
            "ref<self> return lifetime",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_returned_ref_wrong_lifetime_parameter_mismatch():
    source = dedent(
        """\
        ref<a> int bad(ref<a> int a, ref<b> int b) {
            return b;
        }
        int main() {
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == (
        "line 2: returned reference does not match the declared return "
        "lifetime; tie it to the correct reference parameter or the receiver "
        "with a matching lifetime annotation"
    )


def test_reborrowing_mutable_local_reference_and_child_scope():
    source = dedent(
        """\
        int main() {
            rw int x = 1;
            rw ref int parent = x;
            if (true) {
                rw ref int child = parent;
                child = 5;
            }
            parent = 7;
            return parent;
        }
        """
    )
    assert run(source) == 7

    child_blocks_parent_write = dedent(
        """\
        int main() {
            rw int x = 1;
            rw ref int parent = x;
            if (true) {
                ref int child = parent;
                parent = 2;
            }
            return x;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(child_blocks_parent_write)
    assert str(info.value) == "line 6: cannot change 'x' while it is borrowed"


def test_returned_ref_to_list_element_and_chained_access():
    source = dedent(
        """\
        ref int first(ref list<int> values) {
            return values[0];
        }
        int main() {
            rw list<int> values = [10, 20];
            if (true) {
                ref int r = first(values);
                if (r != 10) {
                    return 0;
                }
            }
            values.push(30);
            int direct = first(values);
            return direct + values.length;
        }
        """
    )
    assert run(source) == 13

    bad = dedent(
        """\
        ref int first(ref list<int> values) {
            return values[0];
        }
        int main() {
            rw list<int> values = [10, 20];
            ref int r = first(values);
            values.push(30);
            return r;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad)
    assert "while it is borrowed" in str(info.value)


def test_returned_references_across_user_library(tmp_path):
    libs = tmp_path / "libs"
    libs.mkdir()
    (libs / "refs.kav").write_text(
        dedent(
            """\
            ref int firstOf(ref int[] values) {
                return values[0];
            }
            ref<a> int pick(ref<a> int a, ref<a> int b) {
                if (a > b) {
                    return a;
                }
                return b;
            }
            """
        )
    )
    source = dedent(
        """\
        import refs;
        int main() {
            rw int[] values = [4, 9];
            rw int a = 3;
            rw int b = 8;
            ref int r = refs.firstOf(values);
            ref int p = refs.pick(a, b);
            return r + p;
        }
        """
    )
    assert run(source, base_dir=tmp_path) == 12


def test_array_reference_reborrow_and_returned_ref_forwarding():
    source = dedent(
        """\
        ref int[] pass(ref int[] values) { return values; }
        ref int first(ref int[] values) { return values[0]; }
        int main() {
            rw int[] values = [1, 2, 3];
            ref int[] r = pass(values);
            ref int[] r2 = r;
            ref int v = first(r2);
            return v + r2.length + pass(values)[2];
        }
        """
    )
    assert run(source) == 7


def test_returned_ref_llvm_valid_and_native_string_drop_safe(capfd):
    import llvmlite.binding as llvm

    source = dedent(
        """\
        import io;
        import string;

        ref string firstName(ref string[] names) {
            return names[0];
        }

        int main() {
            rw string[] names = ["alpha", "beta"];
            if (true) {
                ref string r = firstName(names);
                io.print(string.length(r));
            }
            names[0] = string.concat(names[0], "!");
            io.print(names[0]);
            return 0;
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 0
    captured = capfd.readouterr()
    assert captured.out == "5\nalpha!\n"
