import subprocess
from textwrap import dedent

import pytest

from mylang import build_executable


def build_and_run(
    tmp_path,
    source: str,
    opt_level: int,
    *,
    stdin_text: str | None = None,
    name: str = "prog",
) -> subprocess.CompletedProcess[str]:
    executable = tmp_path / f"{name}_O{opt_level}"
    build_executable(source, executable, opt_level=opt_level)
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": 60,
        "env": {"PATH": "/usr/bin:/bin"},
        "cwd": str(tmp_path),
    }
    if stdin_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = stdin_text
    return subprocess.run([str(executable)], **kwargs)


@pytest.mark.parametrize("opt_level", [2, 3])
def test_optimized_binaries_preserve_twos_complement_wrapping(tmp_path, opt_level):
    source = dedent(
        """\
        import io;
        int main() {
            rw int x = 2147483647;
            x = x + 1;
            rw int_64 y = 9223372036854775807;
            y = y + 1;
            io.print(x, y);
            return 1;
        }
        """
    )
    result = build_and_run(tmp_path, source, opt_level)
    assert result.returncode == 1
    assert result.stdout == "-2147483648 -9223372036854775808\n"
    assert result.stderr == ""


@pytest.mark.parametrize("opt_level", [2, 3])
def test_optimized_binaries_keep_short_circuit_semantics(tmp_path, opt_level):
    source = dedent(
        """\
        import io;
        int main() {
            io.print(false && (1 / 0 == 0), true || (1 / 0 == 0));
            return 0;
        }
        """
    )
    result = build_and_run(tmp_path, source, opt_level)
    assert result.returncode == 0
    assert result.stdout == "false true\n"
    assert result.stderr == ""


@pytest.mark.parametrize("opt_level", [2, 3])
def test_optimized_binaries_still_trap_on_division_by_zero(tmp_path, opt_level):
    source = dedent(
        """\
        import io;
        int main() {
            int_64 n = io.input_int_64();
            return int(int_64(1) / n);
        }
        """
    )
    result = build_and_run(tmp_path, source, opt_level, stdin_text="0\n")
    assert result.returncode != 0
    assert result.stdout == ""


@pytest.mark.parametrize("opt_level", [2, 3])
@pytest.mark.parametrize("index", ["3", "-1"])
def test_optimized_binaries_still_check_dynamic_array_bounds(tmp_path, opt_level, index):
    source = dedent(
        """\
        import io;
        int main() {
            int[] a = [10, 20, 30];
            int i = io.input_int();
            return a[i];
        }
        """
    )
    result = build_and_run(tmp_path, source, opt_level, stdin_text=index + "\n")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "runtime error: line 5: array index out of bounds\n"
