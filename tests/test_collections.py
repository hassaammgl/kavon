from textwrap import dedent
import subprocess
import sys

import pytest

from mylang import compile_to_llvm, run
from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def run_in_subprocess(source: str) -> subprocess.CompletedProcess[str]:
    script = f"from mylang import run; run({source!r})"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_list_create_push_index_and_pop():
    source = dedent(
        """\
        int main() {
            rw list<int> values = list<int>();
            values.push(10);
            values.push(20);
            values.push(30);
            if (values.length != 3 || values.size() != 3 || values.isEmpty()) {
                return 0;
            }
            if (values[0] != 10 || values.get(1) != 20) {
                return 0;
            }
            values[1] = 25;
            int last = values.pop();
            values.set(0, 7);
            if (last == 30 && values.length == 2) {
                if (values[0] == 7 && values[1] == 25 && values.get(1) == 25) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_list_grows_beyond_initial_capacity():
    source = dedent(
        """\
        int main() {
            rw list<int> values = list<int>();
            for (rw int i = 0; i < 100; i++) {
                values.push(i * 2);
            }
            rw int total = 0;
            for (rw int i = 0; i < values.length; i++) {
                total += values[i];
            }
            return total;  // 2 * (0 + ... + 99) = 9900
        }
        """
    )
    assert run(source) == 9900


def test_list_literal_constructor_and_clear():
    source = dedent(
        """\
        int main() {
            rw list<int> a = [1, 2, 3];
            rw list<int> b = list<int>([]);
            rw list<int> c = list<int>([4, 5]);
            b.push(9);
            if (a.length != 3 || b.length != 1 || c.length != 2) {
                return 0;
            }
            if (a.isEmpty() || b.isEmpty() || c.get(1) != 5) {
                return 0;
            }
            a.clear();
            if (a.length == 0 && a.isEmpty() && c.length == 2) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_list_typed_elements_and_string_ownership():
    source = dedent(
        """\
        int main() {
            rw list<string> names = list<string>();
            string greeting = "hello";
            names.push(greeting);
            names.push(clone("world"));
            names.push("!");
            if (names.length != 3 || names[0] != "hello") {
                return 0;
            }
            if (names.get(1) != "world" || names.pop() != "!") {
                return 0;
            }
            rw list<string> copy = clone(names);
            names.clear();
            if (copy.length == 2 && copy[0] == "hello") {
                if (copy.get(1) == "world" && names.length == 0) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_list_methods_mutate_through_reference_parameters():
    source = dedent(
        """\
        int sum(ref list<int> values) {
            rw int total = 0;
            for (rw int i = 0; i < values.length; i++) {
                total += values[i];
            }
            return total;
        }
        int fill(rw ref list<int> values, int n) {
            for (rw int i = 0; i < n; i++) {
                values.push(i);
            }
            return values.length;
        }
        int main() {
            rw list<int> values = list<int>();
            fill(values, 5);
            int before = sum(values);
            values.pop();
            return before * 10 + sum(values);
        }
        """
    )
    assert run(source) == 106


def test_list_pass_by_value_moves_and_return_returns_ownership():
    source = dedent(
        """\
        list<int> make(int n) {
            rw list<int> values = list<int>();
            for (rw int i = 0; i < n; i++) {
                values.push(i + 1);
            }
            return values;
        }
        int consume(list<int> values) {
            return values.length + values[0];
        }
        int main() {
            list<int> values = make(4);
            return consume(values);
        }
        """
    )
    assert run(source) == 5


def test_nested_lists_copy_and_move_elements():
    source = dedent(
        """\
        int main() {
            rw list<list<int>> grid = [[1, 2], [3]];
            rw list<int> row = clone(grid[0]);
            row.push(9);
            grid[0] = row;
            rw list<list<int>> copy = clone(grid);
            grid.clear();
            if (copy.length != 2) {
                return 0;
            }
            rw list<int> row0 = clone(copy[0]);
            rw list<int> row1 = clone(copy[1]);
            if (row0.length == 3 && row0[2] == 9 && row1[0] == 3) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_list_of_class_values_with_owned_string_fields():
    source = dedent(
        """\
        import io;
        class Box { string name; int value; }
        int main() {
            rw list<Box> boxes = [Box("one", 1), Box("two", 2)];
            boxes.push(Box("three", 3));
            Box second = boxes.get(1);
            Box last = boxes.pop();
            if (boxes.length == 2 && second.name == "two" && last.value == 3) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_list_bounds_and_empty_pop_runtime_errors():
    cases = [
        (
            "int main() {\n    list<int> a = [1, 2];\n    return a[2];\n}",
            "runtime error: line 3: list index out of bounds\n",
        ),
        (
            "int main() {\n    rw list<int> a = [1, 2];\n    a[0 - 1] = 5;\n    return 0;\n}",
            "runtime error: line 3: list index out of bounds\n",
        ),
        (
            "int main() {\n    list<int> a = [1, 2];\n    return a.get(2);\n}",
            "runtime error: line 3: list index out of bounds\n",
        ),
        (
            "int main() {\n    rw list<int> a = [1, 2];\n    a.set(2, 5);\n    return 0;\n}",
            "runtime error: line 3: list index out of bounds\n",
        ),
        (
            "int main() {\n    rw list<int> a = list<int>();\n    return a.pop();\n}",
            "runtime error: line 3: cannot pop from empty list\n",
        ),
    ]
    for source, message in cases:
        result = run_in_subprocess(source)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr == message


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "int main() { list<int> a = [1]; a.push(2); return 0; }\n",
            "line 1: cannot call mutating method 'push' on read-only 'a', declare it with 'rw'",
        ),
        (
            "int main() { list<int> a = [1]; int x = a.pop(); return 0; }\n",
            "line 1: cannot call mutating method 'pop' on read-only 'a', declare it with 'rw'",
        ),
        (
            "int main() { list<int> a = [1]; a[0] = 2; return 0; }\n",
            "line 1: cannot change 'a', declare it with 'rw'",
        ),
        (
            "int main() { rw list<int> a = [1]; a.length = 5; return 0; }\n",
            "line 1: cannot change 'length' of 'a', it is read-only",
        ),
        (
            "int main() { list<int> a = [1]; return a.size1; }\n",
            "line 1: lists only have the 'length' member",
        ),
        (
            "int main() { list<int> a = [1]; return a.nope(); }\n",
            "line 1: list<int> has no method 'nope'",
        ),
        (
            "int main() { rw list<int> a = [1]; a.push(1.5); return 0; }\n",
            "line 1: argument 1 of 'list.push' expects int, found float",
        ),
        (
            "int main() { rw list<int> a = [1]; int_64 i = 0; return a[i]; }\n",
            "line 1: list index must be of type int, found int_64",
        ),
        (
            "int main() { rw list<int> a = [1]; a[0] = 1.0; return 0; }\n",
            "line 1: cannot assign value of type float to a list element of type int",
        ),
        (
            "int main() { list<int> a = [1]; list<int> b = a; return a.length; }\n",
            "line 1: use of moved value 'a'",
        ),
        (
            'int main() { rw list<string> a = ["x"]; int i = 0; string s = a[i]; return 0; }\n',
            "line 1: cannot move out of list element 'a[...]'; use clone(a[...])",
        ),
        (
            'int main() { rw list<string> a = ["x"]; a.push(a[0]); return 0; }\n',
            "line 1: cannot move 'a' while it is borrowed in this call",
        ),
        (
            "int main() { rw list<int> a = [1]; a = a; return 0; }\n",
            "line 1: cannot move 'a' into itself; use clone(a)",
        ),
        (
            "int f(rw ref list<int> x) { x.push(1); return 0; }\n"
            "int main() { list<int> a = [1]; return f(a); }\n",
            "line 2: cannot mutably borrow 'a', declare it with 'rw'",
        ),
        (
            "int f(ref list<int> x) { x.push(1); return 0; }\n"
            "int main() { list<int> a = [1]; return f(a); }\n",
            "line 1: cannot call mutating method 'push' on read-only 'x', declare it with 'rw'",
        ),
        (
            "int main() { int[] a = [1]; list<int> x = a; return 0; }\n",
            "line 1: cannot initialize 'x' of type list<int> with value of type int[]",
        ),
        (
            "int main() { list<int> x = [1, 2.0]; return 0; }\n",
            "line 1: list element 2 must have type int, found float",
        ),
    ],
)
def test_list_type_and_ownership_errors(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == expected


def test_list_compiles_to_valid_llvm_ir_and_runs():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        int main() {
            rw list<int> values = [1, 2, 3];
            values.push(4);
            return values.length;
        }
        """
    )
    code = compile_to_llvm(source)
    module = llvm.parse_assembly(code)
    module.verify()
    assert run(source) == 4
