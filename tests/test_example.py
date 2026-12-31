from pathlib import Path

from mylang import run

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "example.kav"
BASICS = ROOT / "basics.kav"


def test_example_program_compiles_and_runs():
    source = EXAMPLE.read_text()
    assert run(source) == 120


def test_basics_program_prints_and_returns_the_expected_result(capfd):
    source = BASICS.read_text()
    assert run(source) == 40
    assert capfd.readouterr().out == "sum 40 max 7 sqrt 4\n"
