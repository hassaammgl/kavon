from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_parser_interfaces_and_where_clauses():
    program = parse(
        tokenize(
            "interface Show { int show(); rw void bump(int n); }\n"
            "T add<T>(T a, T b) where T: Numeric, Ordered { return a; }\n"
            "class Box<T> implements Show where T: Clone { T v; int show() { return 1; } rw void bump(int n) { } }\n"
            "int main() { return 0; }\n"
        )
    )
    interface = program.items[0]
    assert interface.name == "Show"
    assert [method.name for method in interface.methods] == ["show", "bump"]
    assert interface.methods[1].is_rw is True
    function = program.functions[0]
    assert function.type_params == ("T",)
    assert function.constraints[0].capabilities == ("Numeric", "Ordered")
    cls = program.classes[0]
    assert cls.constraints[0].capabilities == ("Clone",)


def test_interface_structural_conformance_and_static_dispatch():
    source = dedent(
        """\
        interface Show {
            int show();
        }
        class Counter implements Show {
            int value;
            int show() { return value; }
        }
        int printValue<T>(ref T value) where T: Show {
            return value.show();
        }
        int main() {
            Counter c = Counter(7);
            return printValue(c);
        }
        """
    )
    assert run(source) == 7
    import llvmlite.binding as llvm

    llvm.parse_assembly(compile_to_llvm(source)).verify()


def test_interface_structural_errors_receiver_params_and_return():
    base = "interface Show { int show(); }\n"
    cases = [
        (
            base + "class C implements Show { int x; }\nint main() { return 0; }\n",
            "class 'C' does not implement interface 'Show': missing method 'show'",
        ),
        (
            base + 'class C implements Show { int x; string show() { return "x"; } }\nint main() { return 0; }\n',
            "method 'show' of class 'C' must return int, found string",
        ),
        (
            "interface Bump { rw int bump(int d); }\n"
            "class C implements Bump { int x; int bump(int d) { return x; } }\n"
            "int main() { return 0; }\n",
            "method 'bump' of class 'C' must be rw",
        ),
        (
            "interface Take { int take(int x); }\n"
            "class C implements Take { int x; int take(string s) { return x; } }\n"
            "int main() { return 0; }\n",
            "argument 1 of method 'take' of class 'C' must have type int, found string",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert expected in str(info.value)


def test_builtin_capabilities_satisfied_and_violated():
    source = dedent(
        """\
        T add<T>(T a, T b) where T: Numeric { return a + b; }
        T maxv<T>(T a, T b) where T: Ordered { if (a > b) { return a; } return b; }
        bool same<T>(T a, T b) where T: Equatable { return a == b; }
        T dup<T>(T x) where T: Clone { return clone(x); }
        int main() {
            if (!same("x", "x")) { return 0; }
            string s = dup("hello");
            return add(3, 4) + maxv(2, 9);
        }
        """
    )
    assert run(source) == 16

    bad_cases = [
        (
            "T add<T>(T a, T b) where T: Numeric { return a + b; }\nint main() { return add(\"a\", \"b\"); }\n",
            "type 'string' does not satisfy constraint 'T: Numeric'",
        ),
        (
            "bool same<T>(T a, T b) where T: Equatable { return a == b; }\nclass C { int x; }\nint main() { C c = C(1); return same(c, c); }\n",
            "type 'C' does not satisfy constraint 'T: Equatable'",
        ),
        (
            "void take<T>(T x) where T: Drop { }\nint main() { take(1); return 0; }\n",
            "type 'int' does not satisfy constraint 'T: Drop'",
        ),
        (
            "T dup<T>(T x) where T: Clone { return clone(x); }\nclass C { string s; }\nint main() { C c = C(\"x\"); C d = dup(c); return 0; }\n",
            "type 'C' does not satisfy constraint 'T: Clone'",
        ),
    ]
    for source, expected in bad_cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert expected in str(info.value)


def test_printable_and_drop_constraints_work_with_io_and_resources(capfd):
    source = dedent(
        """\
        import io;
        class Resource implements Drop {
            int id;
            void drop() { io.print("drop", id); }
        }
        void show<T>(T value) where T: Printable { io.print(value); }
        void release<T>(T value) where T: Drop { }
        int main() {
            show(5);
            show("hi");
            Resource resource = Resource(3);
            release(resource);
            return 0;
        }
        """
    )
    assert run(source) == 0
    assert capfd.readouterr().out == "5\nhi\ndrop 3\n"


def test_constraint_checking_reports_missing_body_capability_at_definition():
    source = dedent(
        """\
        T add<T>(T a, T b) where T: Equatable {
            return a + b;
        }
        int main() {
            return add(1, 2);
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    message = str(info.value)
    assert "type parameter 'T' requires capability 'Numeric' for operator '+'" in message
    assert "generic function 'add'" in message
    assert "line 2" in message


def test_user_interface_constraint_missing_method_and_missing_interface_fail():
    missing_method = dedent(
        """\
        interface Show { int show(); }
        int call<T>(T x) where T: Show {
            return x.other();
        }
        int main() { return 0; }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(missing_method)
    assert "type parameter 'T' requires an interface providing method 'other'" in str(info.value)

    bad_impl = dedent(
        """\
        interface Show { int show(); }
        class C { int x; int show() { return x; } }
        int call<T>(T x) where T: Show { return x.show(); }
        int main() { C c = C(1); return call(c); }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(bad_impl)
    message = str(info.value)
    assert "type 'C' does not satisfy constraint 'T: Show'" in message
    assert "while instantiating generic function 'call<C>'" in message


def test_generic_class_constraints_and_interface_implementation_per_instantiation():
    source = dedent(
        """\
        interface Show { int show(); }
        class Box<T> implements Show where T: Clone {
            T value;
            int show() { return 1; }
        }
        int main() {
            Box<int> b = Box<int>(4);
            Box<string> s = Box<string>("x");
            return b.show() + s.show();
        }
        """
    )
    assert run(source) == 2

    with pytest.raises(CompileError) as info:
        check_source(
            "class Box<T> where T: Numeric { T value; }\n"
            "int main() { Box<string> b = Box<string>(\"x\"); return 0; }\n"
        )
    assert "type 'string' does not satisfy constraint 'T: Numeric'" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "interface Show { int show(); }\n"
            "class Box<T> implements Show { T value; T show() { return value; } }\n"
            "int main() { Box<string> b = Box<string>(\"x\"); return 0; }\n"
        )
    message = str(info.value)
    assert "method 'show' of class 'Box<string>' must return int, found string" in message
    assert "while instantiating generic class 'Box<string>'" in message


def test_unknown_constraint_capability_and_type_parameter_are_rejected():
    with pytest.raises(CompileError) as info:
        check_source(
            "T f<T>(T x) where T: Magic { return x; }\nint main() { return 0; }\n"
        )
    assert "unknown constraint capability 'Magic'" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "T f<T>(T x) where U: Copy { return x; }\nint main() { return 0; }\n"
        )
    assert "constraint type parameter 'U' is not declared" in str(info.value)


def test_nested_constrained_generic_calls_and_ownership():
    source = dedent(
        """\
        interface Show { int show(); }
        class Value implements Show {
            int x;
            int show() { return x; }
        }
        T pass<T>(T value) where T: Clone { return clone(value); }
        int showPassed<T>(ref T value) where T: Show {
            T copy = pass(value);
            return copy.show();
        }
        int main() {
            Value v = Value(11);
            return showPassed(v);
        }
        """
    )
    assert run(source) == 11
