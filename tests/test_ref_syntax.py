from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_ref_params_auto_borrow_and_rw_ref_mutation():
    source = dedent(
        """\
        int add(ref int a, ref int b) {
            return a + b;
        }
        int inc(rw ref int value) {
            value += 1;
            return value;
        }
        int bumpTwice(rw ref int value) {
            value = value + 2;
            return value;
        }
        int main() {
            rw int x = 10;
            int y = 5;
            if (add(x, y) != 15) {
                return 0;
            }
            if (inc(x) != 11 || bumpTwice(x) != 13) {
                return 0;
            }
            return x;
        }
        """
    )
    assert run(source) == 13


def test_ref_local_declarations_and_calls():
    source = dedent(
        """\
        import string;
        int first(ref list<int> values) {
            return values[0];
        }
        int lengthOf(ref string text) {
            return string.length(text);
        }
        int main() {
            rw int x = 10;
            if (true) {
                ref int read_ref = x;
                if (read_ref != 10) {
                    return 0;
                }
            }
            if (true) {
                rw ref int write_ref = x;
                write_ref = 20;
                if (write_ref != 20) {
                    return 0;
                }
            }
            rw list<int> nums = [1, 2, 3];
            if (true) {
                rw ref list<int> list_ref = nums;
                list_ref.push(4);
            }
            if (first(nums) != 1 || nums.length != 4) {
                return 0;
            }
            rw string text = "hello";
            if (true) {
                ref string text_ref = text;
                if (lengthOf(text_ref) != 5) {
                    return 0;
                }
            }
            if (true) {
                rw ref string mutable_text = text;
                mutable_text = "new";
            }
            return string.length(text) + x;
        }
        """
    )
    assert run(source) == 23


def test_ref_params_methods_fields_and_arrays():
    source = dedent(
        """\
        class Counter {
            rw int value;
            rw int addFrom(ref int amount, rw ref int mirror) {
                mirror = mirror + amount;
                value = value + mirror;
                return value;
            }
        }
        int main() {
            rw Counter counter = Counter(1);
            rw int extra = 2;
            rw int amount = 5;
            if (true) {
                rw ref int mirror = extra;
                if (counter.addFrom(amount, mirror) != 8) {
                    return 0;
                }
                if (mirror != 7) {
                    return 0;
                }
            }
            if (extra != 7) {
                return 0;
            }
            rw int[] arr = [1, 2, 3];
            if (true) {
                rw ref int[] arr_ref = arr;
                arr_ref[1] = 9;
            }
            if (arr[1] != 9) {
                return 0;
            }
            return counter.value + extra + arr[1];
        }
        """
    )
    assert run(source) == 24


def test_ref_syntax_errors_and_mutability_rules():
    cases = [
        (
            "int f(ref int x) { return x; }\n"
            "int main() { f(5); return 0; }\n",
            "line 2: cannot borrow this value; borrow a variable, field, or array element",
        ),
        (
            "int inc(rw ref int x) { x += 1; return x; }\n"
            "int main() { int x = 1; return inc(x); }\n",
            "line 2: cannot mutably borrow 'x', declare it with 'rw'",
        ),
        (
            "int main() { int x = 1; rw ref int r = x; return 0; }\n",
            "line 1: cannot mutably borrow 'x', declare it with 'rw'",
        ),
        (
            "int f(ref string s) { return 0; }\n"
            "int main() { int x = 1; f(x); return 0; }\n",
            "line 2: argument 1 of 'f' expects ref string, found ref int",
        ),
        (
            "int f(rw ref int x) { x += 1; return x; }\n"
            "int main() { int x = 1; return f(x); }\n",
            "line 2: cannot mutably borrow 'x', declare it with 'rw'",
        ),
        (
            "int main() { int x = 1; ref int r = &x; return 0; }\n",
            "line 1: use a plain place after '=' for ref declarations (for example: ref int r = x;)",
        ),
        (
            "int main() { rw int x = 1; rw ref int r = x; int y = x; return r; }\n",
            "line 1: cannot use 'x' while it is mutably borrowed",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_new_ref_locals_borrow_conflicts_and_scopes():
    source = dedent(
        """\
        int main() {
            rw int x = 1;
            if (true) {
                rw ref int r = x;
                r = 5;
            }
            x = 9;
            if (true) {
                ref int r = x;
                if (r != 9) { return 0; }
            }
            return x;
        }
        """
    )
    assert run(source) == 9
    bad = dedent(
        """\
        int main() {
            rw int x = 1;
            ref int r = x;
            x = 2;
            return r;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad)
    assert str(info.value) == "line 4: cannot change 'x' while it is borrowed"


def test_new_ref_syntax_llvm_valid():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        int inc(rw ref int x) { x += 1; return x; }
        int read(ref int x) { return x; }
        int main() {
            rw int x = 1;
            inc(x);
            return read(x);
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 2
