import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from mylang import BuildError, build_executable
from mylang.cli import USAGE

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "compiler.py"


def run_cli(
    *args: str,
    cwd: Path | None = None,
    module: bool = False,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable]
    command += ["-m", "mylang"] if module else [str(COMPILER)]
    command += list(args)
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": 120,
        "cwd": str(cwd) if cwd is not None else None,
    }
    if stdin_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = stdin_text
    return subprocess.run(command, **kwargs)


def run_binary(
    executable: Path,
    *,
    cwd: Path,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    # A minimal environment proves the executable needs no Python/venv setup.
    environment = {"PATH": "/usr/bin:/bin"}
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": 60,
        "cwd": str(cwd),
        "env": environment,
    }
    if stdin_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = stdin_text
    return subprocess.run([str(executable)], **kwargs)


def test_build_produces_standalone_binary_with_exit_code_and_no_extra_output(tmp_path):
    program = tmp_path / "hello.kav"
    program.write_text(
        'import io;\nint main() { io.print("native", 40 + 2); return 7; }\n'
    )
    executable = tmp_path / "hello"

    build = run_cli("build", str(program), "-o", str(executable))
    assert build.returncode == 0
    assert build.stdout == ""
    assert build.stderr == ""
    assert executable.is_file()

    result = run_binary(executable, cwd=tmp_path)
    assert result.returncode == 7
    assert result.stdout == "native 42\n"
    assert result.stderr == ""


def test_default_output_name_is_a_out_in_the_current_directory(tmp_path):
    program = tmp_path / "prog.kav"
    program.write_text('import io;\nint main() { io.print("ok"); return 5; }\n')

    build = run_cli("build", "prog.kav", cwd=tmp_path, module=True)
    assert build.returncode == 0
    assert build.stdout == ""
    assert build.stderr == ""

    executable = tmp_path / "a.out"
    assert executable.is_file()
    result = run_binary(executable, cwd=tmp_path)
    assert result.returncode == 5
    assert result.stdout == "ok\n"


@pytest.mark.parametrize("flag", ["-O0", "-O1", "-O2", "-O3"])
def test_optimization_flags_produce_working_binaries(tmp_path, flag):
    program = tmp_path / "sum.kav"
    program.write_text(
        dedent(
            """\
            int sum(int n) {
                if (n <= 0) {
                    return 0;
                }
                return n + sum(n - 1);
            }
            int main() {
                return sum(10);
            }
            """
        )
    )
    executable = tmp_path / f"sum{flag}"

    build = run_cli("build", str(program), "-o", str(executable), flag)
    assert build.returncode == 0, build.stderr
    assert build.stderr == ""

    result = run_binary(executable, cwd=tmp_path)
    assert result.returncode == 55
    assert result.stdout == ""
    assert result.stderr == ""


def test_native_binary_supports_libraries_classes_arrays_strings_math_and_input(tmp_path):
    (tmp_path / "libs").mkdir()
    (tmp_path / "libs" / "util.kav").write_text(
        "int answer() { return 10; }\n"
    )
    program = tmp_path / "app.kav"
    program.write_text(
        dedent(
            """\
            import io;
            import string;
            import math;
            import util;

            class Box {
                int v;
                int get() { return v; }
            }

            int main() {
                int a = io.input_int();
                rw int[] xs = [a, 2, 3];
                Box b = Box(xs[0] + util.answer() + int(math.pow(2.0, 3.0)));
                string s = string.concat("v=", "ok");
                io.print(s, b.get(), string.length("abcd"));
                return b.get();
            }
            """
        )
    )
    executable = tmp_path / "app"

    build = run_cli("build", str(program), "-o", str(executable), "-O2")
    assert build.returncode == 0, build.stderr

    result = run_binary(executable, cwd=Path("/"), stdin_text="5\n")
    assert result.returncode == 23
    assert result.stdout == "v=ok 23 4\n"
    assert result.stderr == ""


def test_native_binary_runtime_error_exits_with_status_one(tmp_path):
    program = tmp_path / "oob.kav"
    program.write_text(
        dedent(
            """\
            int main() {
                int[] a = [1, 2];
                int i = 2;
                return a[i];
            }
            """
        )
    )
    executable = tmp_path / "oob"

    build = run_cli("build", str(program), "-o", str(executable))
    assert build.returncode == 0, build.stderr

    result = run_binary(executable, cwd=tmp_path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "runtime error: line 4: array index out of bounds\n"


def test_build_compile_error_does_not_create_output(tmp_path):
    program = tmp_path / "broken.kav"
    program.write_text("int main() { return missing; }\n")
    executable = tmp_path / "broken"

    build = run_cli("build", str(program), "-o", str(executable))

    assert build.returncode == 1
    assert build.stdout == ""
    assert build.stderr == "error: line 1: unknown variable 'missing'\n"
    assert not executable.exists()


def test_build_with_missing_library_reports_error_and_no_output(tmp_path):
    program = tmp_path / "missing.kav"
    program.write_text("import nope;\nint main() { return 0; }\n")
    executable = tmp_path / "missing"

    build = run_cli("build", str(program), "-o", str(executable))

    assert build.returncode == 1
    assert build.stdout == ""
    assert build.stderr == "error: line 1: cannot find library 'nope'\n"
    assert not executable.exists()


def test_build_refuses_to_overwrite_the_source_file(tmp_path):
    program = tmp_path / "prog.kav"
    original = "int main() { return 0; }\n"
    program.write_text(original)

    build = run_cli("build", str(program), "-o", str(program))

    assert build.returncode == 1
    assert build.stdout == ""
    assert build.stderr == "error: output file must not be the source file\n"
    assert program.read_text() == original


def test_build_to_a_directory_reports_a_clear_error(tmp_path):
    program = tmp_path / "prog.kav"
    program.write_text("int main() { return 0; }\n")
    output_dir = tmp_path / "out"
    output_dir.mkdir()

    build = run_cli("build", str(program), "-o", str(output_dir))

    assert build.returncode == 1
    assert build.stdout == ""
    assert build.stderr == f"error: output path is a directory: {output_dir}\n"


def test_missing_system_linker_raises_build_error(tmp_path, monkeypatch):
    monkeypatch.setattr("mylang.native.shutil.which", lambda name: None)

    with pytest.raises(BuildError) as info:
        build_executable("int main() { return 0; }", tmp_path / "prog")

    assert "no system linker driver found" in str(info.value)


@pytest.mark.parametrize(
    "args",
    [
        ["build"],
        ["build", "a.kav", "b.kav"],
        ["build", "a.kav", "-O4"],
        ["build", "a.kav", "-o"],
        ["run"],
        ["run", "a.kav", "b.kav"],
        ["unknown.kav", "extra"],
    ],
)
def test_invalid_cli_arguments_print_usage(args):
    result = run_cli(*args)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == USAGE
