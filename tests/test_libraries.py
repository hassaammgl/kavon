import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from mylang import CompileError, run

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "compiler.py"


def write_project(base: Path, files: dict[str, str]) -> Path:
    for relative, content in files.items():
        path = base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(content))
    return base


def test_user_library_functions_constants_and_calls_as_statements(tmp_path, capfd):
    write_project(
        tmp_path,
        {
            "libs/greet.kav": """\
                import io;
                const string PREFIX = "Hello";
                int add(int a, int b) {
                    return a + b;
                }
                int greet(string name) {
                    io.print(PREFIX, name);
                    return 1;
                }
                """
        },
    )
    source = dedent(
        """\
        import greet;
        import io;
        const string LOCAL = greet.PREFIX;
        int main() {
            greet.greet("Ali");
            io.print(greet.add(2, 3), greet.PREFIX, LOCAL);
            return greet.add(20, 22);
        }
        """
    )
    result = run(source, base_dir=tmp_path)
    captured = capfd.readouterr()
    assert result == 42
    assert captured.out == "Hello Ali\n5 Hello Hello\n"


def test_nested_and_diamond_imports(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/c.kav": """\
                int base() { return 5; }
                """,
            "libs/b.kav": """\
                import c;
                int value() { return c.base() + 5; }
                """,
            "libs/a.kav": """\
                import b;
                import c;
                int value() { return b.value() + c.base(); }
                """,
        },
    )
    source = dedent(
        """\
        import a;
        import b;
        import c;
        int main() {
            return a.value() + b.value() + c.base();
        }
        """
    )
    assert run(source, base_dir=tmp_path) == 30


def test_library_can_use_builtin_libraries(tmp_path, capfd):
    write_project(
        tmp_path,
        {
            "libs/calc.kav": """\
                import io;
                import math;
                import string;
                int show(string label, float_64 value) {
                    io.print(label, math.sqrt(value), string.length(label));
                    return int(math.sqrt(value));
                }
                """
        },
    )
    source = dedent(
        """\
        import calc;
        int main() {
            return calc.show("demo", 9.0);
        }
        """
    )
    result = run(source, base_dir=tmp_path)
    captured = capfd.readouterr()
    assert result == 3
    assert captured.out == "demo 3 4\n"


def test_classes_defined_in_a_library_can_be_used_internally(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/shapes.kav": """\
                class Pair {
                    int a;
                    int b;
                    int sum() { return a + b; }
                }
                int total(int x, int y) {
                    Pair p = Pair(x, y);
                    return p.sum();
                }
                """
        },
    )
    source = dedent(
        """\
        import shapes;
        int main() {
            return shapes.total(4, 5);
        }
        """
    )
    assert run(source, base_dir=tmp_path) == 9


def test_project_library_overrides_the_builtin_math_module(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/math.kav": """\
                int double(int x) { return x + x; }
                """
        },
    )
    assert run("import math;\nint main() { return math.double(21); }", base_dir=tmp_path) == 42

    with pytest.raises(CompileError) as info:
        run(
            "import math;\nint main() { float x = math.sqrt(9.0); return 0; }\n",
            base_dir=tmp_path,
        )
    assert str(info.value) == "line 2: library 'math' has no function 'sqrt'"


def test_duplicate_imports_are_allowed(tmp_path):
    source = dedent(
        """\
        import math;
        import math;
        int main() {
            return int(math.sqrt(9.0));
        }
        """
    )
    assert run(source) == 3


def test_cli_resolves_project_libs_next_to_the_source_file(tmp_path):
    project = write_project(
        tmp_path / "project",
        {
            "libs/util.kav": """\
                import io;
                int answer() { return 42; }
                int show(int value) {
                    io.print("value", value);
                    return value;
                }
                """,
            "main.kav": """\
                import io;
                import util;
                int main() {
                    io.print(util.show(util.answer()));
                    return util.answer();
                }
                """,
        },
    )
    result = subprocess.run(
        [sys.executable, str(COMPILER), str(project / "main.kav")],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tmp_path,
    )
    assert result.returncode == 0
    assert result.stdout == "value 42\n42\n42\n"
    assert result.stderr == ""


def test_missing_library_reports_the_import_line(tmp_path):
    with pytest.raises(CompileError) as info:
        run("import missing;\nint main() { return 0; }\n", base_dir=tmp_path)
    assert str(info.value) == "line 1: cannot find library 'missing'"
    assert info.value.file is None


def test_errors_inside_library_files_include_the_file_name(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/bad.kav": """\
                int broken() {
                    return missing;
                }
                """,
            "libs/syntax.kav": "int broken( {\n",
            "libs/outer.kav": """\
                import missing;
                int f() { return 1; }
                """,
        },
    )
    cases = [
        (
            "import bad;\nint main() { return 0; }\n",
            "libs/bad.kav: line 2: unknown variable 'missing'",
        ),
        (
            "import syntax;\nint main() { return 0; }\n",
            "libs/syntax.kav: line 1: expected a type, found '{'",
        ),
        (
            "import outer;\nint main() { return 0; }\n",
            "libs/outer.kav: line 1: cannot find library 'missing'",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            run(source, base_dir=tmp_path)
        assert str(info.value) == expected
        assert info.value.file is not None


def test_circular_imports_are_rejected(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/a.kav": "import b;\nint fa() { return b.fb() + 1; }\n",
            "libs/b.kav": "import a;\nint fb() { return 2; }\n",
        },
    )
    with pytest.raises(CompileError) as info:
        run("import a;\nint main() { return 0; }\n", base_dir=tmp_path)
    assert str(info.value) == "libs/b.kav: line 1: circular import involving 'a'"


def test_library_member_errors_and_unqualified_calls(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/greet.kav": """\
                const string PREFIX = "Hello";
                int add(int a, int b) { return a + b; }
                """
        },
    )
    cases = [
        (
            "import greet;\nint main() { return greet.nope(); }\n",
            "line 2: library 'greet' has no function 'nope'",
        ),
        (
            "import greet;\nint main() { return add(1, 2); }\n",
            "line 2: bad call to 'add'",
        ),
        (
            "import greet;\nint main() { return greet.add; }\n",
            "line 2: 'greet.add' is a function; call it with '()'",
        ),
        (
            "import greet;\nint main() { return greet.PREFIX(); }\n",
            "line 2: 'greet.PREFIX' is a constant, not a function",
        ),
        (
            "import greet;\nint main() { int x = greet.PREFIX; return x; }\n",
            "line 2: cannot initialize 'x' of type int with value of type string",
        ),
        (
            "import greet;\nconst int X = greet.NOPE;\nint main() { return X; }\n",
            "line 2: library 'greet' has no constant 'NOPE'",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            run(source, base_dir=tmp_path)
        assert str(info.value) == expected


def test_imported_module_names_cannot_be_redeclared(tmp_path):
    write_project(tmp_path, {"libs/greet.kav": "int f() { return 1; }\n"})
    cases = [
        (
            "import greet;\nint main() { int greet = 1; return 0; }\n",
            "line 2: 'greet' is an imported library name",
        ),
        (
            "import greet;\nint greet() { return 1; }\nint main() { return 0; }\n",
            "line 2: 'greet' is an imported library name",
        ),
        (
            "import greet;\nconst int greet = 1;\nint main() { return greet; }\n",
            "line 2: 'greet' is an imported library name",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            run(source, base_dir=tmp_path)
        assert str(info.value) == expected


def test_kav_libraries_are_resolved_and_legacy_my_files_are_ignored(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/preferred.kav": "int value() { return 42; }\n",
            "libs/legacy.my": "int answer() { return 7; }\n",
        },
    )
    source = dedent(
        """\
        import preferred;
        int main() {
            return preferred.value();
        }
        """
    )
    assert run(source, base_dir=tmp_path) == 42
    with pytest.raises(CompileError) as info:
        run("import legacy;\nint main() { return 0; }\n", base_dir=tmp_path)
    assert str(info.value) == "line 1: cannot find library 'legacy'"


def test_errors_in_kav_libraries_report_kav_filename(tmp_path):
    write_project(
        tmp_path,
        {
            "libs/broken.kav": "int f() {\n    return missing;\n}\n",
        },
    )
    with pytest.raises(CompileError) as info:
        run("import broken;\nint main() { return 0; }\n", base_dir=tmp_path)
    assert str(info.value) == "libs/broken.kav: line 2: unknown variable 'missing'"
    assert info.value.file == "libs/broken.kav"


def test_root_functions_may_be_named_like_c_runtime_symbols(capfd):
    source = dedent(
        """\
        import io;
        import math;
        import string;
        int sin(int x) { return x + 1; }
        int printf(int x) { return sin(x) + 1; }
        int strlen(int x) { return printf(x) + 1; }
        int malloc(int x) { return strlen(x) + 1; }
        int main() {
            int v = malloc(1);
            io.print("ok", sin(1), printf(1));
            return v + int(math.sqrt(9.0)) + string.length("abcd");
        }
        """
    )
    result = run(source)
    captured = capfd.readouterr()
    assert result == 12
    assert captured.out == "ok 2 3\n"
