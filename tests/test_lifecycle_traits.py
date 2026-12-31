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


def test_copy_trait_marks_explicit_value_copy_semantics():
    source = dedent(
        """\
        class Counter implements Copy {
            rw int value;
            rw int bump() { value += 1; return value; }
        }
        int main() {
            rw Counter a = Counter(1);
            rw Counter b = a;
            b.bump();
            return a.value + b.value;
        }
        """
    )
    assert run(source) == 3


def test_copy_trait_validation_errors():
    cases = [
        (
            "class Bad implements Copy { string name; }\n"
            "int main() { return 0; }\n",
            "line 1: class 'Bad' cannot implement Copy because field 'name' "
            "has owning type string",
        ),
        (
            "class Bad implements Copy, Drop { int value; }\n"
            "int main() { return 0; }\n",
            "line 1: class 'Bad' cannot implement both Copy and Drop",
        ),
        (
            "class Bad implements Copy, Clone { int value; "
            "Bad clone() { return Bad(value); } }\n"
            "int main() { return 0; }\n",
            "line 1: class 'Bad' implements Copy and cannot define a custom "
            "clone method",
        ),
        (
            "class Bad implements Printable { int value; }\n"
            "int main() { return 0; }\n",
            "line 1: unknown trait 'Printable'; supported traits are Copy, "
            "Clone, and Drop",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_derived_clone_works_for_classes_with_owning_fields():
    source = dedent(
        """\
        import string;
        class Box implements Clone {
            rw int value;
            string name;
        }
        int main() {
            Box a = Box(5, "first");
            rw Box b = clone(a);
            b.value = 9;
            if (a.value != 5 || b.value != 9) {
                return 0;
            }
            if (a.name != "first" || b.name != "first") {
                return 0;
            }
            return a.value + b.value;
        }
        """
    )
    assert run(source) == 14


def test_custom_clone_runs_and_drop_prints_once(capfd):
    source = dedent(
        """\
        import io;
        import string;
        class Box implements Clone, Drop {
            rw int value;
            string name;
            Box clone() {
                return Box(value + 1, string.concat(name, "*"));
            }
            rw void drop() {
                io.print("drop", name);
            }
        }
        int main() {
            Box a = Box(5, "a");
            Box b = clone(a);
            io.print(a.value, b.value, a.name, b.name);
            return a.value + b.value;
        }
        """
    )
    assert run(source) == 11
    assert capfd.readouterr().out == "5 6 a a*\ndrop a*\ndrop a\n"


def test_clone_method_requires_clone_trait_and_valid_signature():
    cases = [
        (
            "class Box { int value; Box clone() { return Box(value); } }\n"
            "int main() { return 0; }\n",
            "line 1: method 'clone' of class 'Box' requires "
            "'class Box implements Clone'",
        ),
        (
            "class Box implements Clone { int value; "
            "Box clone(int n) { return Box(value); } }\n"
            "int main() { return 0; }\n",
            "line 1: clone method of class 'Box' must not take parameters",
        ),
        (
            "class Box implements Clone { int value; "
            "int clone() { return value; } }\n"
            "int main() { return 0; }\n",
            "line 1: clone method of class 'Box' must return Box, found int",
        ),
        (
            "class Box implements Clone { int value; "
            "rw Box clone() { return Box(value); } }\n"
            "int main() { return 0; }\n",
            "line 1: clone method of class 'Box' must be read-only",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_drop_trait_classes_require_clone_for_clone_builtin():
    source = dedent(
        """\
        class Resource implements Drop {
            rw int value;
            void drop() { }
        }
        int main() {
            Resource a = Resource(1);
            Resource b = clone(a);
            return b.value;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == (
        "line 7: class 'Resource' implements Drop; implement Clone to clone it"
    )


def test_custom_drop_scope_exit_overwrite_and_drop_order(capfd):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            rw int value;
            rw void drop() { io.print("drop", value); }
        }
        int main() {
            Resource a = Resource(1);
            if (true) {
                Resource b = Resource(2);
            }
            rw Resource c = Resource(3);
            c = Resource(4);
            io.print("body");
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == (
        "drop 2\ndrop 3\nbody\ndrop 4\ndrop 1\n"
    )


def test_custom_drop_once_on_moves_return_and_by_value_param(capfd):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            rw int value;
            rw void drop() { io.print("drop", value); }
        }
        int consume(Resource r) { return r.value; }
        Resource produce() { return Resource(8); }
        int main() {
            Resource a = Resource(5);
            Resource b = a;
            int v = consume(b);
            int w = produce().value;
            io.print("done", v, w);
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == "drop 5\ndrop 8\ndone 5 8\n"

    moved = dedent(
        """\
        class Resource implements Drop {
            rw int value;
            void drop() { }
        }
        int main() {
            Resource a = Resource(5);
            Resource b = a;
            return a.value;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(moved)
    assert str(info.value) == "line 8: use of moved value 'a'"


def test_custom_drop_for_list_and_array_elements(capfd):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            rw int value;
            rw void drop() { io.print("d", value); }
        }
        int main() {
            rw list<Resource> items = list<Resource>();
            items.push(Resource(1));
            items.push(Resource(2));
            if (true) {
                rw Resource[] arr = [Resource(3), Resource(4)];
                io.print("array", arr.length);
            }
            Resource taken = items.pop();
            io.print("taken", taken.value);
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == (
        "array 2\nd 3\nd 4\ntaken 2\nd 2\nd 1\n"
    )


def test_drop_method_rules_and_explicit_drop_rejection():
    cases = [
        (
            "class Resource implements Drop { int value; void drop() { } }\n"
            "int main() { Resource a = Resource(1); a.drop(); return 0; }\n",
            "line 2: 'drop' is a lifecycle hook called automatically; it "
            "cannot be called directly",
        ),
        (
            "class Resource { int value; void drop() { } }\n"
            "int main() { return 0; }\n",
            "line 1: method 'drop' of class 'Resource' requires "
            "'class Resource implements Drop'",
        ),
        (
            "class Resource implements Drop { int value; "
            "int drop() { return value; } }\n"
            "int main() { return 0; }\n",
            "line 1: drop method of class 'Resource' must return void",
        ),
        (
            "class Resource implements Drop { int value; "
            "void drop(int x) { } }\n"
            "int main() { return 0; }\n",
            "line 1: drop method of class 'Resource' must not take parameters",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert str(info.value) == expected


def test_nested_custom_drop_order_and_derived_clone(capfd):
    source = dedent(
        """\
        import io;
        class Inner implements Clone, Drop {
            rw int id;
            rw void drop() { io.print("inner", id); }
        }
        class Outer implements Clone, Drop {
            Inner first;
            Inner second;
            rw void drop() { io.print("outer"); }
        }
        int main() {
            if (true) {
                Outer o = Outer(Inner(1), Inner(2));
            }
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == "outer\ninner 1\ninner 2\n"

    clone_source = dedent(
        """\
        import io;
        class Inner implements Clone, Drop {
            rw int id;
            rw void drop() { io.print("inner", id); }
        }
        class Outer implements Clone, Drop {
            rw Inner first;
            rw Inner second;
            rw void drop() { io.print("outer"); }
        }
        int main() {
            Outer original = Outer(Inner(1), Inner(2));
            rw Outer copied = clone(original);
            copied.first.id = 9;
            if (original.first.id != 1 || copied.first.id != 9) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(clone_source) == 1
    assert capfd.readouterr().out == (
        "outer\ninner 9\ninner 2\n"
        "outer\ninner 1\ninner 2\n"
    )


def test_custom_clone_dispatches_in_collections_and_nested_fields():
    source = dedent(
        """\
        class Box implements Clone, Drop {
            rw int value;
            Box clone() { return Box(value + 10); }
            rw void drop() { }
        }
        class Wrapper implements Clone {
            rw Box box;
        }
        int main() {
            rw list<Box> boxes = [Box(1), Box(2)];
            rw list<Box> copied = clone(boxes);
            if (copied[0].value != 11 || copied[1].value != 12) {
                return 0;
            }
            Wrapper wrapper = Wrapper(Box(3));
            Wrapper copy = clone(wrapper);
            if (copy.box.value != 13) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_custom_drop_map_values_and_fixed_array_field_rejection(capfd):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            rw int id;
            rw void drop() { io.print("mapdrop", id); }
        }
        int main() {
            rw map<string, Resource> items = map<string, Resource>();
            items.set("a", Resource(1));
            items.set("b", Resource(2));
            io.print("size", items.size());
            return 0;
        }
        """
    )
    assert run(source) == 0
    output = capfd.readouterr().out
    assert output.startswith("size 2\n")
    assert sorted(output.splitlines()[1:]) == ["mapdrop 1", "mapdrop 2"]

    bad = "class C { int[] xs; }\nint main() { return 0; }\n"
    with pytest.raises(CompileError) as info:
        check_source(bad)
    assert str(info.value) == "line 1: fixed-array fields are not supported yet"


def test_void_functions_early_return_and_void_methods(capfd):
    source = dedent(
        """\
        import io;
        void greet(int n) {
            if (n > 0) {
                io.print("positive");
                return;
            }
            io.print("zero");
        }
        class Logger implements Drop {
            rw int id;
            rw void drop() { greet(id); }
        }
        int main() {
            if (true) {
                Logger log = Logger(0);
            }
            greet(2);
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == "zero\npositive\n"

    bad_void = "void bad() { return 5; }\nint main() { return 0; }\n"
    with pytest.raises(CompileError) as info:
        check_source(bad_void)
    assert str(info.value) == "line 1: a void function cannot return a value"

    missing_void = "int bad() { return; }\nint main() { return 0; }\n"
    with pytest.raises(CompileError) as info:
        check_source(missing_void)
    assert str(info.value) == "line 1: return type mismatch: expected int, found no value"


def test_lifecycle_traits_llvm_valid_and_native_binary_clean(tmp_path):
    import llvmlite.binding as llvm

    source = dedent(
        """\
        import io;
        import string;
        class Handle implements Clone, Drop {
            rw int id;
            string label;
            Handle clone() { return Handle(id + 1, clone(label)); }
            rw void drop() { io.print("close", id, label); }
        }
        int main() {
            Handle a = Handle(1, "one");
            Handle b = clone(a);
            io.print("open", a.id, b.id);
            return 0;
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()

    executable = tmp_path / "lifecycle"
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
    assert result.stdout == (
        "open 1 2\nclose 2 one\nclose 1 one\n"
    )
