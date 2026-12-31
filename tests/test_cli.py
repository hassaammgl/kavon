import subprocess
import sys
from pathlib import Path

import pytest

from mylang.cli import USAGE

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "compiler.py"


def run_cli(
    *args: str, module: bool = False, stdin_text: str | None = None
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable]
    command += ["-m", "mylang"] if module else [str(COMPILER)]
    command += list(args)
    if stdin_text is None:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=60,
        input=stdin_text,
    )


def test_compiler_shim_compiles_and_prints_the_result(tmp_path):
    program = tmp_path / "answer.kav"
    program.write_text("int main() { return 6 * 7; }\n")

    result = run_cli(str(program))

    assert result.returncode == 0
    assert result.stdout == "42\n"
    assert result.stderr == ""


def test_package_module_entry_point_works(tmp_path):
    program = tmp_path / "answer.kav"
    program.write_text("int main() { return 40 + 2; }\n")

    result = run_cli(str(program), module=True)

    assert result.returncode == 0
    assert result.stdout == "42\n"
    assert result.stderr == ""


def test_cli_reports_compile_errors_with_line_numbers_on_stderr(tmp_path):
    program = tmp_path / "broken.kav"
    program.write_text("int main() {\n    return missing;\n}\n")

    result = run_cli(str(program))

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "error: line 2: unknown variable 'missing'\n"


def test_cli_reports_lexer_errors_with_line_numbers(tmp_path):
    program = tmp_path / "broken.kav"
    program.write_text("int main() {\n    return 1 @ 2;\n}\n")

    result = run_cli(str(program))

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "error: line 2: unexpected character '@'\n"


def test_cli_rejects_non_kav_source_extension(tmp_path):
    program = tmp_path / "legacy.my"
    program.write_text("int main() { return 0; }\n")

    result = run_cli(str(program))

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == (
        f"error: source file must have the '.kav' extension: {program}\n"
    )


def test_cli_usage_without_arguments():
    result = run_cli()

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == USAGE


def test_cli_print_output_comes_before_the_return_value(tmp_path):
    program = tmp_path / "hello.kav"
    program.write_text(
        'import io;\nint main() {\n    io.print("hello", 42);\n    return 7;\n}\n'
    )

    result = run_cli(str(program))

    assert result.returncode == 0
    assert result.stdout == "hello 42\n7\n"
    assert result.stderr == ""


def test_cli_numeric_input_builtins_read_whitespace_separated_values(tmp_path):
    program = tmp_path / "inputs.kav"
    program.write_text(
        "import io;\n"
        "int main() {\n"
        "    int a = io.input_int();\n"
        "    int_64 b = io.input_int_64();\n"
        "    float c = io.input_float();\n"
        "    float_64 d = io.input_float_64();\n"
        "    io.print(a, b, c, d);\n"
        "    return a + int(b % int_64(100));\n"
        "}\n"
    )

    result = run_cli(
        str(program), stdin_text="12 5000000007 1.5 2.25\n"
    )

    assert result.returncode == 0
    assert result.stdout == "12 5000000007 1.5 2.25\n19\n"
    assert result.stderr == ""


@pytest.mark.parametrize("stdin_text", ["abc\n", ""])
def test_cli_invalid_input_reports_line_and_exits_nonzero(tmp_path, stdin_text):
    program = tmp_path / "bad_input.kav"
    program.write_text(
        "import io;\nint main() {\n    int a = io.input_int();\n    return a;\n}\n"
    )

    result = run_cli(str(program), stdin_text=stdin_text)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "runtime error: line 3: invalid input for io.input_int\n"


def test_run_subcommand_jit_runs_and_prints_return_value(tmp_path):
    program = tmp_path / "answer.kav"
    program.write_text("int main() { return 6 * 7; }\n")

    result = run_cli("run", str(program))

    assert result.returncode == 0
    assert result.stdout == "42\n"
    assert result.stderr == ""


def test_help_prints_usage_and_exits_successfully():
    result = run_cli("--help")

    assert result.returncode == 0
    assert result.stdout == USAGE
    assert result.stderr == ""


def test_missing_source_file_reports_a_clear_error(tmp_path):
    missing = tmp_path / "missing.kav"

    result = run_cli(str(missing))

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"error: cannot read '{missing}': No such file or directory\n"
