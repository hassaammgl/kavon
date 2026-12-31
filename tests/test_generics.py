import subprocess
from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.native import build_executable
from kavon.parser import parse
from kavon.typechecker import check
from kavon.typesys import Type


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_parser_recognizes_generic_function_type_parameters_and_call_type_args():
    program = parse(
        tokenize("T identity<T>(T value) { return value; }\n")
    )
    function = program.functions[0]
    assert function.type_params == ("T",)
    assert function.name == "identity"

    program = parse(
        tokenize("int main() { return identity<int>(5); }\n")
    )
    call = program.functions[0].body[0].value
    assert call.type_args == [Type.INT]

    program = parse(
        tokenize(
            "import util;\nint main() { return util.identity<string>(x); }\n"
        )
    )
    member_call = program.functions[0].body[0].value
    assert member_call.type_args == [Type.STRING]


def test_generic_function_explicit_and_inferred_multiple_instantiations():
    source = dedent(
        """\
        T identity<T>(T value) {
            return value;
        }
        T pick<T, U>(T first, U second) {
            return first;
        }
        int main() {
            int a = identity<int>(5);
            int b = identity(7);
            int c = pick<int, string>(9, "x");
            int d = pick(11, "y");
            int_64 e = identity<int_64>(13);
            return a + b + c + d + int(e);
        }
        """
    )
    assert run(source) == 5 + 7 + 9 + 11 + 13


def test_generic_function_explicit_type_argument_overrides_inference():
    source = dedent(
        """\
        T identity<T>(T value) {
            return value;
        }
        int main() {
            int_64 wide = identity<int_64>(5);
            return int(wide);
        }
        """
    )
    assert run(source) == 5


def test_generic_function_body_operations_checked_per_concrete_type():
    source = dedent(
        """\
        T add<T>(T a, T b) {
            return a + b;
        }
        int main() {
            int whole = add(2, 3);
            float part = add(1.5, 2.5);
            return whole + int(part);
        }
        """
    )
    assert run(source) == 9

    with pytest.raises(CompileError) as info:
        check_source(
            dedent(
                """\
                T add<T>(T a, T b) {
                    return a + b;
                }
                int main() {
                    string s = add("a", "b");
                    return 0;
                }
                """
            )
        )
    message = str(info.value)
    assert "operator '+' is not defined for type string" in message
    assert "while instantiating generic function 'add<string>'" in message
    assert "defined at line 1" in message
    assert "call at line 5" in message


def test_generic_function_locals_arrays_collections_refs_and_classes():
    source = dedent(
        """\
        import string;
        class Point {
            int x;
        }
        int readX<T>(T point) {
            return point.x;
        }
        int localArray<T>(T a, T b) {
            T[] items = [a, b];
            return int(items.length);
        }
        T firstOf<T>(list<T> values) {
            return values[0];
        }
        T readRef<T>(ref T value) {
            return value;
        }
        void writeRef<T>(rw ref T target, T value) {
            target = value;
        }
        T duplicate<T>(T value) {
            return clone(value);
        }
        int main() {
            Point point = Point(6);
            if (readX(point) != 6) {
                return 0;
            }
            if (localArray(1, 2) != 2) {
                return 0;
            }
            list<int> nums = [3, 4];
            if (firstOf(nums) != 3) {
                return 0;
            }
            rw int cell = 8;
            if (readRef(cell) != 8) {
                return 0;
            }
            writeRef(cell, 12);
            if (cell != 12) {
                return 0;
            }
            string text = duplicate("hello");
            return string.length(text) + cell + localArray(1, 2);
        }
        """
    )
    assert run(source) == 5 + 12 + 2


def test_generic_function_infers_collection_element_type_from_literal():
    source = dedent(
        """\
        T firstOf<T>(list<T> values) {
            return values[0];
        }
        int main() {
            return firstOf([21, 22]);
        }
        """
    )
    assert run(source) == 21


def test_generic_function_ownership_instantiates_copy_and_move_rules():
    source = dedent(
        """\
        T copyBack<T>(T x) {
            T y = x;
            return x;
        }
        int main() {
            return copyBack(17);
        }
        """
    )
    assert run(source) == 17

    with pytest.raises(CompileError) as info:
        check_source(
            dedent(
                """\
                T copyBack<T>(T x) {
                    T y = x;
                    return x;
                }
                int main() {
                    string s = "owned";
                    string t = copyBack(s);
                    return 0;
                }
                """
            )
        )
    message = str(info.value)
    assert "use of moved value 'x'" in message
    assert "copyBack<string>" in message
    assert "defined at line 1" in message
    assert "call at line 7" in message


def test_generic_function_returned_reference_with_lifetime():
    source = dedent(
        """\
        ref<a> T choose<T>(ref<a> T first, ref<a> T second, bool left) {
            if (left) {
                return first;
            }
            return second;
        }
        int main() {
            int a = 4;
            int b = 9;
            return choose(a, b, true);
        }
        """
    )
    assert run(source) == 4


def test_generic_function_calls_other_generic_functions_and_recurses():
    source = dedent(
        """\
        T identity<T>(T value) {
            return value;
        }
        T reduce<T>(T value, int steps) {
            if (steps <= 0) {
                return value;
            }
            return identity(reduce<T>(value, steps - 1));
        }
        int main() {
            return reduce(42, 3);
        }
        """
    )
    assert run(source) == 42


def test_generic_function_deduplicates_specializations_in_llvm_ir():
    source = dedent(
        """\
        T identity<T>(T value) {
            return value;
        }
        int main() {
            int a = identity(1) + identity<int>(2);
            int_64 b = identity<int_64>(3);
            return a + int(b);
        }
        """
    )
    ir = compile_to_llvm(source)
    defines = [line for line in ir.splitlines() if line.startswith("define ")]
    int_defs = [
        line for line in defines if '"$fn$identity$g$int"' in line
    ]
    wide_defs = [
        line for line in defines if '"$fn$identity$g$int_64"' in line
    ]
    assert len(int_defs) == 1
    assert len(wide_defs) == 1

    import llvmlite.binding as llvm

    llvm.parse_assembly(ir).verify()


def test_generic_class_argument_with_drop_hook_runs_once_in_native_build(tmp_path):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            int id;
            void drop() {
                io.print("drop", id);
            }
        }
        T passThrough<T>(T value) {
            return value;
        }
        int main() {
            Resource resource = Resource(7);
            Resource moved = passThrough(resource);
            io.print("alive", moved.id);
            return 0;
        }
        """
    )
    executable = tmp_path / "generic_native"
    build_executable(source, executable, opt_level=2)
    result = subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin", "MALLOC_CHECK_": "3"},
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == "alive 7\ndrop 7\n"


def test_generic_functions_work_across_user_library_modules(tmp_path):
    (tmp_path / "libs").mkdir()
    (tmp_path / "libs" / "generic_util.kav").write_text(
        dedent(
            """\
            T identity<T>(T value) {
                return value;
            }
            int addOne(int value) {
                return identity(value) + 1;
            }
            class Pair {
                int a;
                int b;
                int total() {
                    return a + b;
                }
            }
            int pairTotal<T>(T ignored) {
                Pair pair = Pair(3, 4);
                return pair.total();
            }
            """
        )
    )
    source = dedent(
        """\
        import generic_util;
        int main() {
            int a = generic_util.identity<int>(4);
            int b = generic_util.identity(5);
            int c = generic_util.identity(b);
            int d = generic_util.addOne(c);
            int e = generic_util.pairTotal("x");
            return a + b + d + e;
        }
        """
    )
    assert run(source, base_dir=tmp_path) == 4 + 5 + 6 + 7


def test_generic_diagnostics_include_definition_and_call_sites():
    base = "T identity<T>(T value) {\n    return value;\n}\nint main() {\n"
    cases = [
        (
            base + '    return identity<int, int>(5);\n}\n',
            "generic function 'identity' expects 1 type argument(s), found 2 (defined at line 1)",
        ),
        (
            base + '    return identity<int>("x");\n}\n',
            "argument 1 of 'identity<int>' expects int, found string (generic function 'identity' defined at line 1)",
        ),
        (
            base + "    return identity<Nope>(5);\n}\n",
            "unknown type 'Nope' in type argument 1 of generic function 'identity' (defined at line 1)",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        message = str(info.value)
        assert "line 5:" in message
        assert expected in message

    no_infer = dedent(
        """\
        T make<T>() {
            return 0;
        }
        int main() {
            make();
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(no_infer)
    message = str(info.value)
    assert "line 5:" in message
    assert "cannot infer type argument(s) T for generic function 'make'" in message
    assert "defined at line 1" in message

    conflict = dedent(
        """\
        T pick<T>(T a, T b) {
            return a;
        }
        int main() {
            return pick(1, "x");
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(conflict)
    message = str(info.value)
    assert "line 5:" in message
    assert "cannot infer type arguments for generic function 'pick'" in message
    assert "argument 2" in message
    assert "defined at line 1" in message


def test_generic_diagnostics_reject_explicit_type_args_on_non_generic_callables():
    with pytest.raises(CompileError) as info:
        check_source(
            "int f(int x) { return x; }\nint main() { return f<int>(1); }\n"
        )
    assert "line 2: function 'f' is not generic" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "class Box { int x; }\nint main() { Box b = Box<int>(1); return 0; }\n"
        )
    assert "line 2: class 'Box' is not generic" in str(info.value)


def test_generic_cyclic_instantiation_is_rejected_but_recursion_is_allowed():
    cyclic = dedent(
        """\
        void grow<T>(T value) {
            grow<list<T>>([value]);
        }
        int main() {
            grow(1);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(cyclic)
    message = str(info.value)
    assert "cyclic generic instantiation" in message
    assert "grow<int>" in message
    assert "grow<list<int>>" in message
    assert "defined at line 1" in message


def test_generic_function_expected_context_inference_in_return_and_assignment():
    source = dedent(
        """\
        T make<T>(T fallback) {
            return fallback;
        }
        int_64 produce() {
            return make(5);
        }
        int main() {
            int_64 x = make(7);
            return int(x) + int(produce());
        }
        """
    )
    assert run(source) == 12
