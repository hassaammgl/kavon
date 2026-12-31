from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_parser_generic_methods_with_type_parameters_and_constraints():
    program = parse(
        tokenize(
            "class C {\n"
            "  int x;\n"
            "  U convert<U>(U extra) where U: Numeric { return extra; }\n"
            "  U id<U>(U extra) { return extra; }\n"
            "}\nint main() { return 0; }\n"
        )
    )
    methods = program.classes[0].methods
    assert methods[0].type_params == ("U",)
    assert methods[0].constraints[0].capabilities == ("Numeric",)
    assert methods[1].type_params == ("U",)


def test_generic_methods_explicit_and_inferred_calls():
    source = dedent(
        """\
        class Converter {
            int base;
            U convert<U>(U extra) { return extra; }
        }
        int main() {
            Converter c = Converter(1);
            int a = c.convert(5);
            int_64 b = c.convert<int_64>(6);
            int_64 c2 = c.convert(7);
            return a + int(b) + int(c2);
        }
        """
    )
    assert run(source) == 18


def test_generic_methods_expected_context_inference_and_self_calls():
    source = dedent(
        """\
        class Factory {
            int base;
            T make<T>() { return 0; }
            U identity<U>(U x) { return x; }
            int run() { return identity(9); }
            T combine<T>(T x) { return identity(x); }
        }
        int main() {
            Factory f = Factory(1);
            int_64 wide = f.make();
            int x = f.combine(8);
            return int(wide) + x + f.run();
        }
        """
    )
    assert run(source) == 17


def test_generic_methods_on_generic_classes_and_recursion():
    source = dedent(
        """\
        class Box<T> {
            T value;
            U pair<U>(U extra) { return extra; }
            U repeat<U>(U extra, int n) {
                if (n <= 0) { return extra; }
                return repeat<U>(extra, n - 1);
            }
            T get() { return value; }
        }
        int main() {
            Box<int> b = Box<int>(3);
            return b.get() + b.pair(4) + b.repeat(5, 2);
        }
        """
    )
    assert run(source) == 12


def test_generic_method_constraints_and_missing_body_capability():
    ok = dedent(
        """\
        class Math {
            int base;
            T addOne<T>(T x) where T: Numeric { return x + 1; }
        }
        int main() {
            Math m = Math(0);
            return m.addOne(4) + m.addOne(2);
        }
        """
    )
    assert run(ok) == 8

    with pytest.raises(CompileError) as info:
        check_source(
            'class Math { int base; T addOne<T>(T x) where T: Numeric { return x + 1; } }\n'
            'int main() { Math m = Math(0); m.addOne<string>("x"); return 0; }\n'
        )
    message = str(info.value)
    assert "type 'string' does not satisfy constraint 'T: Numeric'" in message
    assert "generic method 'addOne'" in message

    with pytest.raises(CompileError) as info:
        check_source(
            "class Math { int base; T addOne<T>(T x) where T: Equatable { return x + 1; } }\n"
            "int main() { Math m = Math(0); return m.addOne(4); }\n"
        )
    assert "type parameter 'T' requires capability 'Numeric'" in str(info.value)


def test_generic_method_shadowing_and_diagnostics():
    with pytest.raises(CompileError) as info:
        check_source(
            "class Box<T> { T value; T foo<T>(T x) { return x; } }\n"
            "int main() { return 0; }\n"
        )
    assert "type parameter 'T' of method 'foo' shadows a class type parameter" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "class C { int x; U id<U>(U v) { return v; } }\n"
            "int main() { C c = C(1); return c.id<int, int>(1); }\n"
        )
    message = str(info.value)
    assert "generic method 'id' expects 1 type argument(s), found 2" in message
    assert "defined at line 1" in message

    with pytest.raises(CompileError) as info:
        check_source(
            "class C { int x; U make<U>() { return 0; } }\n"
            "int main() { C c = C(1); c.make(); return 0; }\n"
        )
    message = str(info.value)
    assert "cannot infer type argument(s) U for generic method 'make'" in message
    assert "defined at line 1" in message


def test_generic_method_cycle_rejected_and_normal_recursion_allowed():
    with pytest.raises(CompileError) as info:
        check_source(
            "class C { int x; void bad<U>(U v) { bad<list<U>>([v]); } }\n"
            "int main() { C c = C(0); c.bad(1); return 0; }\n"
        )
    message = str(info.value)
    assert "cyclic generic method instantiation" in message
    assert "bad<int>" in message
    assert "bad<list<int>>" in message


def test_generic_method_specializations_deduplicated_in_llvm_ir():
    source = dedent(
        """\
        class C {
            int base;
            U id<U>(U x) { return x; }
        }
        int main() {
            C c = C(0);
            int a = c.id(1) + c.id<int>(2);
            int_64 b = c.id<int_64>(3);
            return a + int(b);
        }
        """
    )
    ir = compile_to_llvm(source)
    defines = [line for line in ir.splitlines() if line.startswith("define ")]
    assert len([line for line in defines if '"C.id$g$int"' in line]) == 1
    assert len([line for line in defines if '"C.id$g$int_64"' in line]) == 1

    import llvmlite.binding as llvm

    llvm.parse_assembly(ir).verify()


def test_generic_methods_work_inside_library_classes(tmp_path):
    (tmp_path / "libs").mkdir()
    (tmp_path / "libs" / "methods.kav").write_text(
        dedent(
            """\
            class C {
                int base;
                U id<U>(U x) { return x; }
            }
            int use(int x) {
                C c = C(x);
                return c.id(x) + 1;
            }
            """
        )
    )
    assert run("import methods;\nint main() { return methods.use(5); }", base_dir=tmp_path) == 6


def test_generic_method_ownership_and_lifecycle_interaction():
    source = dedent(
        """\
        import string;
        class Box implements Clone, Drop {
            string name;
            Box clone() { return Box(clone(name)); }
            void drop() { }
            U first<U>(U value) { return value; }
        }
        int main() {
            Box b = Box("a");
            string s = b.first("hello");
            Box copy = clone(b);
            return string.length(s) + string.length(copy.name);
        }
        """
    )
    assert run(source) == 6
