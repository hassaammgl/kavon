import runpy
import subprocess
from pathlib import Path

import pytest

from kavon.native import build_executable

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "benchmarks"
MANIFEST = runpy.run_path(str(BENCH_DIR / "run_benchmarks.py"))["BENCHMARKS"]


def test_benchmark_sources_and_manifest_are_consistent():
    assert len(MANIFEST) == 9
    for bench in MANIFEST:
        name = bench["name"]
        for suffix in (".kav", ".cpp", ".rs"):
            source = BENCH_DIR / f"{name}{suffix}"
            assert source.is_file(), f"missing {source}"
            assert source.stat().st_size > 0


@pytest.mark.parametrize(
    ("name", "input_text", "expected"),
    [(bench["name"], bench["input"], bench["expected"]) for bench in MANIFEST],
)
def test_kavon_benchmark_outputs_match_manifest(
    tmp_path, name, input_text, expected
):
    source = (BENCH_DIR / f"{name}.kav").read_text()
    executable = tmp_path / name
    build_executable(source, executable, base_dir=ROOT, opt_level=2)
    result = subprocess.run(
        [str(executable)],
        input=input_text + "\n",
        capture_output=True,
        text=True,
        timeout=120,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected
