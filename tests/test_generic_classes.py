import subprocess
from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.native import build_executable
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_parser_recognizes_generic_class_declarations_and_types():
    program = parse(
        tokenize(
            "class Box<T> { T value; T get() { return value; } }\n"
            "class Pair<K, V> { K key; V value; }\n"
            "class Outer<T> { Box<T> inner; }\n"
            "int main() { Box<int> b = Box<int>(5); return b.get(); }\n"
        )
    )
    box, pair, outer = program.classes
    assert box.type_params == ("T",)
    assert pair.type_params == ("K", "V")
    assert outer.type_params == ("T",)
    assert outer.fields[0].var_type.name == "Box"
    assert len(outer.fields[0].var_type.type_args) == 1
    let = program.functions[0].body[0]
    assert let.var_type.value == "Box<int>"
    assert let.value.type_args == [let.var_type.type_args[0]]


def test_generic_class_explicit_and_inferred_construction_and_fields():
    source = dedent(
        """\
        class Box<T> {
            rw T value;
            T get() { return value; }
        }
        int main() {
            rw Box<int> a = Box<int>(5);
            Box<int> b = Box(7);
            a.value = 8;
            return a.get() + b.get() + a.value;
        }
        """
    )
    assert run(source) == 8 + 7 + 8


def test_generic_class_multiple_params_and_nested_generic_classes():
    source = dedent(
        """\
        class Box<T> {
            T value;
            T get() { return value; }
        }
        class Pair<K, V> {
            K key;
            V value;
            int total() { return key + value; }
        }
        int main() {
            Pair<int, int> p = Pair(3, 4);
            Box<Box<int>> nested = Box(Box(9));
            return p.total() + nested.get().get();
        }
        """
    )
    assert run(source) == 7 + 9


def test_generic_class_methods_self_constructor_and_local_generic_arrays():
    source = dedent(
        """\
        class Box<T> {
            T value;
            Box<T> copy() {
                Box<T> local = Box<T>(value);
                return local;
            }
            int repeated() {
                T[] items = [value, value];
                return int(items.length);
            }
            T get() { return value; }
        }
        int main() {
            Box<int> a = Box<int>(8);
            Box<int> b = a.copy();
            return b.get() + b.repeated();
        }
        """
    )
    assert run(source) == 8 + 2


def test_generic_class_returned_reference_and_ref_parameter():
    source = dedent(
        """\
        class Box<T> {
            T value;
            ref<self> T getRef() { return value; }
            T get() { return value; }
        }
        int readBox(ref Box<int> box) {
            return box.get();
        }
        int main() {
            Box<int> b = Box<int>(6);
            int viaRef = b.getRef();
            return viaRef + readBox(b);
        }
        """
    )
    assert run(source) == 12


def test_generic_class_strings_collections_and_class_type_arguments():
    source = dedent(
        """\
        import string;
        class Box<T> {
            T value;
            T get() { return clone(value); }
        }
        class Point {
            int x;
        }
        class Bag<T> {
            list<T> items;
            int count() { return items.length; }
            T first() { return clone(items[0]); }
        }
        int main() {
            Box<string> text = Box<string>("hello");
            if (string.length(text.get()) != 5) {
                return 0;
            }
            Box<Point> point = Box<Point>(Point(4));
            if (point.get().x != 4) {
                return 0;
            }
            Bag<string> bag = Bag<string>(["a", "b", "c"]);
            return bag.count() + string.length(bag.first());
        }
        """
    )
    assert run(source) == 3 + 1


def test_generic_class_methods_can_call_generic_functions():
    source = dedent(
        """\
        T identity<T>(T value) { return value; }
        class Box<T> {
            T value;
            T get() { return identity(value); }
        }
        int main() {
            Box<int> b = Box<int>(7);
            return b.get();
        }
        """
    )
    assert run(source) == 7


def test_generic_class_constructor_with_unresolved_type_parameter_requires_explicit_args():
    source = dedent(
        """\
        class Hidden<T> {
            int x;
        }
        int main() {
            Hidden(1);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    message = str(info.value)
    assert "line 5:" in message
    assert "cannot infer type argument(s) T for generic class 'Hidden'" in message
    assert "defined at line 1" in message

    inferred = dedent(
        """\
        class Hidden<T> {
            int x;
        }
        int main() {
            Hidden<int> h = Hidden(1);
            return h.x;
        }
        """
    )
    assert run(inferred) == 1


def test_generic_class_inference_conflict_and_diagnostics():
    conflict = dedent(
        """\
        class Duo<T> {
            T a;
            T b;
        }
        int main() {
            Duo<int> d = Duo(1, "x");
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(conflict)
    message = str(info.value)
    assert "line 6:" in message
    assert "cannot infer type arguments for generic class 'Duo'" in message
    assert "argument 2" in message
    assert "defined at line 1" in message

    bad_arity = dedent(
        """\
        class Box<T> {
            T value;
        }
        int main() {
            Box<int, int> b = Box<int, int>(1);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad_arity)
    message = str(info.value)
    assert "line 5:" in message
    assert "generic class 'Box' expects 1 type argument(s), found 2" in message
    assert "defined at line 1" in message

    bare = "class Box<T> { T value; }\nint main() { Box b = Box(1); return 0; }\n"
    with pytest.raises(CompileError) as info:
        check_source(bare)
    assert "line 2: generic class 'Box' requires type arguments" in str(info.value)


def test_generic_class_body_and_field_errors_include_definition_and_use_site():
    unknown_field = dedent(
        """\
        class Box<T> {
            Nope value;
        }
        int main() {
            Box<int> b = Box<int>(1);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(unknown_field)
    message = str(info.value)
    assert "line 2:" in message
    assert "unknown type 'Nope'" in message
    assert "while instantiating generic class 'Box<int>'" in message
    assert "defined at line 1" in message
    assert "use at line 5" in message

    bad_method = dedent(
        """\
        class Box<T> {
            T value;
            T get() { return "wrong"; }
        }
        int main() {
            Box<int> b = Box<int>(1);
            return b.get();
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad_method)
    message = str(info.value)
    assert "line 3:" in message
    assert "return type mismatch" in message
    assert "Box<int>" in message
    assert "defined at line 1" in message
    assert "use at line 6" in message


def test_generic_class_copy_validation_is_per_instantiation():
    ok = dedent(
        """\
        class Box<T> implements Copy {
            rw T value;
        }
        int main() {
            rw Box<int> a = Box<int>(3);
            rw Box<int> b = a;
            b.value = 9;
            return a.value + b.value;
        }
        """
    )
    assert run(ok) == 12

    bad = dedent(
        """\
        class Box<T> implements Copy {
            T value;
        }
        int main() {
            Box<string> b = Box<string>("x");
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad)
    message = str(info.value)
    assert (
        "class 'Box<string>' cannot implement Copy because field 'value' has owning type string"
        in message
    )
    assert "while instantiating generic class 'Box<string>'" in message


def test_generic_class_derived_and_custom_clone_and_ownership_moves():
    derived = dedent(
        """\
        import string;
        class Box<T> implements Clone {
            T value;
        }
        int main() {
            Box<string> a = Box<string>("hello");
            Box<string> b = clone(a);
            return string.length(a.value) + string.length(b.value);
        }
        """
    )
    assert run(derived) == 10

    custom = dedent(
        """\
        import string;
        class Box<T> implements Clone {
            T value;
            Box<T> clone() {
                return Box<T>(clone(value));
            }
        }
        int main() {
            Box<string> a = Box<string>("abc");
            Box<string> b = clone(a);
            return string.length(b.value);
        }
        """
    )
    assert run(custom) == 3

    moved = dedent(
        """\
        import string;
        class Box<T> {
            T value;
        }
        int main() {
            Box<string> a = Box<string>("owned");
            Box<string> b = a;
            return string.length(b.value);
        }
        """
    )
    assert run(moved) == 5


def test_generic_class_custom_drop_runs_once_in_native_build(tmp_path):
    source = dedent(
        """\
        import io;
        class Box<T> implements Clone, Drop {
            T value;
            void drop() { io.print("drop", value); }
        }
        int main() {
            Box<int> a = Box<int>(7);
            Box<int> b = clone(a);
            io.print("body", a.value, b.value);
            return 0;
        }
        """
    )
    executable = tmp_path / "generic_class_drop"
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
    assert result.stdout == "body 7 7\ndrop 7\ndrop 7\n"


def test_generic_class_specializations_are_deduplicated_in_llvm_ir():
    source = dedent(
        """\
        class Box<T> {
            T value;
            T get() { return value; }
        }
        int main() {
            Box<int> a = Box<int>(1);
            Box<int> b = Box(2);
            Box<int_64> c = Box<int_64>(3);
            return a.get() + b.get() + int(c.get());
        }
        """
    )
    ir = compile_to_llvm(source)
    defines = [line for line in ir.splitlines() if line.startswith("define ")]
    box_int_methods = [
        line for line in defines if '"Box$g$int.get"' in line
    ]
    box_wide_methods = [
        line for line in defines if '"Box$g$int_64.get"' in line
    ]
    assert len(box_int_methods) == 1
    assert len(box_wide_methods) == 1

    import llvmlite.binding as llvm

    llvm.parse_assembly(ir).verify()


def test_generic_classes_work_inside_user_library_modules(tmp_path):
    (tmp_path / "libs").mkdir()
    (tmp_path / "libs" / "boxes.kav").write_text(
        dedent(
            """\
            class Box<T> {
                T value;
                T get() { return value; }
                Box<T> replace(T next) { return Box<T>(next); }
            }
            class Pair<K, V> {
                K first;
                V second;
            }
            T unbox<T>(Box<T> box) { return box.get(); }
            int useBox(int x) {
                Box<int> b = Box<int>(x);
                Box<int> c = b.replace(x + 1);
                return unbox(c);
            }
            class Holder<T> {
                Box<T> inner;
                T read() { return inner.get(); }
            }
            int useNested(int x) {
                Box<Box<int>> nested = Box<Box<int>>(Box<int>(x));
                Pair<int, int> pair = Pair(2, 3);
                Holder<int> holder = Holder<int>(Box<int>(4));
                return nested.get().get() + pair.first + pair.second + holder.read();
            }
            """
        )
    )
    assert run("import boxes;\nint main() { return boxes.useBox(9); }", base_dir=tmp_path) == 10
    assert run("import boxes;\nint main() { return boxes.useNested(1); }", base_dir=tmp_path) == 10


def test_generic_class_cyclic_instantiation_is_rejected():
    direct = dedent(
        """\
        class Node<T> {
            Node<T> next;
        }
        int main() {
            Node<int> node = Node<int>(node);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(direct)
    message = str(info.value)
    assert "cyclic generic class instantiation" in message
    assert "Node<int>" in message
    assert "defined at line 1" in message

    growing = dedent(
        """\
        class Grow<T> {
            Grow<list<T>> next;
        }
        int main() {
            Grow<int> g = Grow<int>(g);
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(growing)
    message = str(info.value)
    assert "cyclic generic class instantiation" in message
    assert "Grow<int>" in message
    assert "Grow<list<int>>" in message


def test_generic_class_constructor_type_args_reject_non_generic_class():
    with pytest.raises(CompileError) as info:
        check_source(
            "class Plain { int x; }\n"
            "int main() { Plain p = Plain<int>(1); return 0; }\n"
        )
    assert "line 2: class 'Plain' is not generic" in str(info.value)
