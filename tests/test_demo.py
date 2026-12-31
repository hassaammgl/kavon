import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "main.kav"


def test_demo_library_program_runs_a_scripted_session():
    session = "1\n2\n1\n3\n1\n4\n1\n5\n1\n3\n6\n8\n9\n0\n"
    result = subprocess.run(
        [sys.executable, str(ROOT / "compiler.py"), "run", str(DEMO)],
        input=session,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "Welcome to City Central Library v 1.0" in result.stdout
    assert "Catalog rows: 6" in result.stdout
    assert "Found: Clean Code by Robert C. Martin available: true" in result.stdout
    assert "Checked out: Clean Code remaining: 2" in result.stdout
    assert "Restocked copies: 3 for Clean Code" in result.stdout
    assert "Summary complete: yes" in result.stdout
    assert "Processing: Return reminder for Clean Code" in result.stdout
    assert "History entries shown: 4" in result.stdout
    assert "Goodbye from City Central Library" in result.stdout
