#!/usr/bin/env python3
"""Reproducible runtime / memory / build benchmarks for mylang vs C++ and Rust.

Usage:
    uv run python benchmarks/run_benchmarks.py

The script builds every benchmark with each available toolchain, runs each
native binary with a fixed stdin input, and writes:
    benchmarks/RESULTS.md   human-readable tables + methodology
    benchmarks/results.json raw data

No third-party Python packages or hyperfine//usr/bin/time are required: a tiny
C launcher (benchmarks/runner.c) forks/execs the child and uses wait4() so that
wall time and peak RSS are measured accurately for the child process.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH_DIR = ROOT / "benchmarks"

WARMUPS = 2
RUNS = 7
PIN_CPU = "0"

BENCHMARKS = [
    {
        "name": "sum_loop",
        "input": "500000000",
        "expected": "125000000250000000",
        "note": "Sum 1..N in int_64; clang++ folds this simple loop to a closed form.",
    },
    {
        "name": "fib",
        "input": "40",
        "expected": "102334155",
        "note": "Recursive fibonacci(40) with int_64.",
    },
    {
        "name": "prime_count",
        "input": "1000000",
        "expected": "78498",
        "note": "Count primes <= 1,000,000 by trial division.",
    },
    {
        "name": "collatz",
        "input": "1000000",
        "expected": "131434424",
        "note": "Total Collatz stopping time for 1..1,000,000.",
    },
    {
        "name": "array_sum",
        "input": "10000000",
        "expected": "50000805000000",
        "note": "16-element bounds-checked array: mutate one element and sum all 16 per round, 10M rounds.",
    },
    {
        "name": "priority_queue",
        "input": "500000",
        "expected": "536834605012457",
        "note": "Generic collections.PriorityQueue<int_64> binary min-heap: push/pop 500k deterministic LCG values vs C++ std::priority_queue and Rust BinaryHeap.",
    },
    {
        "name": "list_sort",
        "input": "12000",
        "expected": "4802087065451",
        "note": "collections.sort stable insertion sort on list<int> (12k LCG values, checksum) vs same insertion-sort algorithm on C++ std::vector and Rust Vec.",
    },
    {
        "name": "string_churn",
        "input": "1000000",
        "expected": "60000000",
        "note": "Owned string heap churn: 1M rounds of concat/clone/substring/overwrite/drop (64-byte base) vs C++ std::string and Rust String.",
    },
    {
        "name": "hash_map",
        "input": "1000000",
        "expected": "974999416210 25021",
        "note": "Built-in map<int,int> insert/get/has/remove workload (1M ops + partial removal) vs C++ std::unordered_map and Rust HashMap (semantic hash-table comparison).",
    },
]

IMPLEMENTATIONS = [
    {"key": "mylang_o2", "label": "mylang -O2", "kind": "mylang", "opt": 2},
    {"key": "mylang_o3", "label": "mylang -O3", "kind": "mylang", "opt": 3},
    {"key": "clang_o2", "label": "C++ clang++ -O2", "kind": "clang", "opt": 2},
    {"key": "clang_o3", "label": "C++ clang++ -O3", "kind": "clang", "opt": 3},
    {"key": "gcc_o2", "label": "C++ g++ -O2", "kind": "gcc", "opt": 2},
    {"key": "rust_o3", "label": "Rust rustc opt-level=3", "kind": "rust", "opt": 3},
]
BASELINE_KEY = "clang_o2"


def tool_path(name: str) -> str | None:
    return shutil.which(name)


def first_line(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=30, check=False
        )
        output = (result.stdout or result.stderr).strip().splitlines()
        return output[0] if output else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def available_implementations() -> tuple[list[dict], dict[str, str]]:
    tools = {
        "mylang": sys.executable,
        "clang": tool_path("clang++"),
        "gcc": tool_path("g++"),
        "rust": tool_path("rustc"),
    }
    result = []
    for impl in IMPLEMENTATIONS:
        kind = impl["kind"]
        if kind == "mylang" or tools.get(kind):
            result.append(impl)
    return result, {k: v for k, v in tools.items() if v}


def compile_command(impl: dict, base: str, output: Path) -> list[str]:
    kind = impl["kind"]
    opt = impl["opt"]
    if kind == "mylang":
        return [
            sys.executable,
            "-m",
            "mylang",
            "build",
            str(BENCH_DIR / f"{base}.kav"),
            "-o",
            str(output),
            f"-O{opt}",
        ]
    if kind == "clang":
        return [
            shutil.which("clang++") or "clang++",
            f"-O{opt}",
            "-std=c++17",
            str(BENCH_DIR / f"{base}.cpp"),
            "-o",
            str(output),
        ]
    if kind == "gcc":
        return [
            shutil.which("g++") or "g++",
            f"-O{opt}",
            "-std=c++17",
            str(BENCH_DIR / f"{base}.cpp"),
            "-o",
            str(output),
        ]
    if kind == "rust":
        return [
            shutil.which("rustc") or "rustc",
            "-C",
            f"opt-level={opt}",
            str(BENCH_DIR / f"{base}.rs"),
            "-o",
            str(output),
        ]
    raise ValueError(kind)


def compile_runner(workdir: Path) -> Path:
    compiler = tool_path("cc") or tool_path("clang") or tool_path("gcc")
    if compiler is None:
        raise SystemExit("No C compiler (cc/clang/gcc) found to build benchmark runner")
    runner = workdir / "runner"
    completed = subprocess.run(
        [compiler, "-O2", str(BENCH_DIR / "runner.c"), "-o", str(runner)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if completed.returncode != 0:
        raise SystemExit(f"Could not build benchmark runner:\n{completed.stderr}")
    return runner


def measured(
    runner: Path,
    metrics_path: Path,
    command: list[str],
    *,
    input_text: str | None = None,
    pin_prefix: list[str] | None = None,
) -> dict:
    full = list(pin_prefix or []) + [str(runner), str(metrics_path), *command]
    kwargs: dict = {"capture_output": True, "text": True, "timeout": 300}
    if input_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = input_text
    completed = subprocess.run(full, **kwargs)
    if completed.returncode != 0:
        raise RuntimeError(
            f"measurement launcher failed for {command!r}:\n{completed.stderr}"
        )
    parts = metrics_path.read_text().split()
    return {
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "seconds": float(parts[0]),
        "maxrss_kb": int(parts[1]),
        "exit_code": int(parts[2]),
    }


def median(values: list[float]) -> float:
    return float(statistics.median(values))


def fmt_ms(seconds: float) -> str:
    return f"{seconds * 1000:.2f}"


def fmt_mb(kb: float) -> str:
    return f"{kb / 1024:.2f}"


def fmt_kb(bytes_value: float) -> str:
    return f"{bytes_value / 1024:.1f}"


def markdown_tables(results: dict) -> str:
    impls = results["implementations"]
    labels = [impl["label"] for impl in impls]
    benches = [bench["name"] for bench in BENCHMARKS]
    lines: list[str] = []

    lines.append("# Benchmark results: mylang vs C++ and Rust")
    lines.append("")
    lines.append(f"Generated: {results['meta']['generated_utc']}")
    lines.append("")
    lines.append("## Environment")
    lines.append("")
    for key in ("cpu", "os", "kernel", "python", "mylang", "clang", "gcc", "rustc"):
        lines.append(f"- **{key}:** {results['meta']['environment'].get(key, 'unknown')}")
    lines.append("")
    lines.append("## Methodology")
    lines.append("")
    lines.append(
        f"- Each native binary runs with the same stdin input; stdout is checked "
        f"against the expected result for every run."
    )
    lines.append(
        f"- {WARMUPS} warm-up rounds are discarded; **median of {RUNS} measured runs** is reported. "
        f"Runs are pinned to CPU {PIN_CPU} with `taskset` when available and "
        f"interleaved across implementations (one run of each per round) to reduce "
        f"frequency/load bias."
    )
    lines.append(
        "- Runtime includes process startup, one stdin read, and one stdout print; "
        "the timed loop/work happens in between."
    )
    lines.append(
        "- Peak RSS is measured with `wait4()` (`ru_maxrss`) from a tiny C launcher, "
        "so it includes loaded shared libraries (libc/libm, plus libstdc++ for C++ binaries)."
    )
    lines.append(
        "- Build time/memory is measured with the same launcher around each compiler "
        "invocation (mylang includes Python + llvmlite startup; all include linking)."
    )
    lines.append(
        "- `sum_loop` is a simple closed-form loop: clang++ -O2 replaces it with a formula, "
        "so its sub-millisecond time is a compiler-optimization result, not a loop-speed result."
    )
    lines.append(
        "- mylang runs LLVM's default per-module new-pass-manager pipeline at the selected "
        "optimization level before target-machine codegen (`-O2` is the default)."
    )
    lines.append(
        "- Microbenchmark results are environment-specific and vary with CPU frequency/load; "
        "compare implementations within the same run. mylang's `array_sum` benefits from LLVM "
        "vectorizing the generated inner loop."
    )
    lines.append("")
    lines.append("## Runtime (median ms; relative to C++ clang++ -O2 in parentheses)")
    lines.append("")
    lines.append("| Benchmark | " + " | ".join(labels) + " |")
    lines.append("|---|" + "---|" * len(labels))
    for bench in benches:
        runtime = results["runtime"][bench]
        baseline = runtime[BASELINE_KEY]["median_seconds"]
        cells = []
        for impl in impls:
            entry = runtime[impl["key"]]
            seconds = entry["median_seconds"]
            relative = seconds / baseline if baseline > 0 else float("inf")
            cells.append(f"{fmt_ms(seconds)} ms ({relative:.2f}x)")
        lines.append(f"| `{bench}` | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## Peak resident memory (median MiB)")
    lines.append("")
    lines.append("| Benchmark | " + " | ".join(labels) + " |")
    lines.append("|---|" + "---|" * len(labels))
    for bench in benches:
        runtime = results["runtime"][bench]
        cells = [
            fmt_mb(runtime[impl["key"]]["median_rss_kb"]) for impl in impls
        ]
        lines.append(f"| `{bench}` | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append(f"## Build cost and binary size (median across the {len(benches)} benchmark programs)")
    lines.append("")
    lines.append(
        "| Implementation | Build time (ms) | Compiler peak RSS (MiB) | Binary size (KiB) |"
    )
    lines.append("|---|---:|---:|---:|")
    for impl in impls:
        entries = [
            results["compile"][bench][impl["key"]] for bench in benches
        ]
        build_seconds = [entry["seconds"] for entry in entries]
        compiler_rss = [entry["compiler_peak_rss_kb"] for entry in entries]
        binary_bytes = [entry["binary_bytes"] for entry in entries]
        lines.append(
            f"| {impl['label']} | {fmt_ms(median(build_seconds))} | "
            f"{fmt_mb(median(compiler_rss))} | {fmt_kb(median(binary_bytes))} |"
        )
    lines.append("")
    lines.append("## Benchmark notes")
    lines.append("")
    for bench in BENCHMARKS:
        lines.append(
            f"- `{bench['name']}` (input `{bench['input']}`, expected `{bench['expected']}`): "
            f"{bench['note']}"
        )
    lines.append("")
    lines.append("## Reproduce")
    lines.append("")
    lines.append("```bash")
    lines.append("uv sync")
    lines.append("uv run python benchmarks/run_benchmarks.py")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        default=str(BENCH_DIR),
        help="directory for RESULTS.md and results.json (default: benchmarks/)",
    )
    args = parser.parse_args()
    output_dir = Path(args.output_dir)

    impls, tools = available_implementations()
    taskset = tool_path("taskset")
    pin_prefix = [taskset, "-c", PIN_CPU] if taskset else []

    meta = {
        "generated_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "environment": {
            "cpu": first_line(["sh", "-c", "lscpu | grep -m1 'Model name' | sed 's/^[^:]*: *//'"]),
            "os": platform.platform(),
            "kernel": platform.release(),
            "python": sys.version.split()[0],
            "mylang": "unknown",
            "clang": first_line([tools["clang"], "--version"]) if "clang" in tools else "unavailable",
            "gcc": first_line([tools["gcc"], "--version"]) if "gcc" in tools else "unavailable",
            "rustc": first_line([tools["rust"], "--version"]) if "rust" in tools else "unavailable",
        },
    }
    # Read the actual version string from the installed package.
    try:
        from mylang import __version__ as mylang_version

        meta["environment"]["mylang"] = mylang_version
    except Exception:
        pass

    results: dict = {
        "meta": meta,
        "config": {"warmups": WARMUPS, "runs": RUNS, "pin_cpu": PIN_CPU},
        "benchmarks": BENCHMARKS,
        "implementations": impls,
        "runtime": {},
        "compile": {},
    }

    with tempfile.TemporaryDirectory(prefix="mylang-bench-") as temp:
        work = Path(temp)
        runner = compile_runner(work)
        metrics_file = work / "metrics.txt"
        binaries: dict[tuple[str, str], Path] = {}

        print("Building benchmark binaries...", file=sys.stderr)
        for bench in BENCHMARKS:
            name = bench["name"]
            results["compile"][name] = {}
            for impl in impls:
                output = work / f"{name}_{impl['key']}"
                command = compile_command(impl, name, output)
                build = measured(runner, metrics_file, command)
                if build["exit_code"] != 0:
                    raise SystemExit(
                        f"Build failed for {bench['name']} / {impl['label']}:\n"
                        f"{build['stderr']}"
                    )
                if not output.is_file():
                    raise SystemExit(
                        f"Compiler did not produce binary for {bench['name']} / {impl['label']}"
                    )
                binaries[(name, impl["key"])] = output
                results["compile"][name][impl["key"]] = {
                    "seconds": build["seconds"],
                    "compiler_peak_rss_kb": build["maxrss_kb"],
                    "binary_bytes": output.stat().st_size,
                }
                print(
                    f"  built {name} / {impl['label']} "
                    f"({build['seconds'] * 1000:.0f} ms compiler)",
                    file=sys.stderr,
                )

        print("Running benchmarks...", file=sys.stderr)
        for bench in BENCHMARKS:
            name = bench["name"]
            results["runtime"][name] = {}
            input_text = bench["input"] + "\n"

            def execute(impl: dict) -> dict:
                run = measured(
                    runner,
                    metrics_file,
                    [str(binaries[(name, impl["key"])])],
                    input_text=input_text,
                    pin_prefix=pin_prefix,
                )
                if run["exit_code"] != 0:
                    raise SystemExit(
                        f"{name} / {impl['label']} exited with {run['exit_code']}: "
                        f"{run['stderr']}"
                    )
                if run["stdout"].strip() != bench["expected"]:
                    raise SystemExit(
                        f"{name} / {impl['label']} produced {run['stdout']!r}, "
                        f"expected {bench['expected']!r}"
                    )
                return run

            # Warm up every implementation, then interleave measured rounds so
            # frequency/load drift does not systematically favour one toolchain.
            for _ in range(WARMUPS):
                for impl in impls:
                    execute(impl)

            samples: dict[str, dict[str, list]] = {
                impl["key"]: {"times": [], "rss": []} for impl in impls
            }
            for _ in range(RUNS):
                for impl in impls:
                    run = execute(impl)
                    samples[impl["key"]]["times"].append(run["seconds"])
                    samples[impl["key"]]["rss"].append(run["maxrss_kb"])

            for impl in impls:
                key = impl["key"]
                times = samples[key]["times"]
                rss_values = samples[key]["rss"]
                results["runtime"][name][key] = {
                    "median_seconds": median(times),
                    "min_seconds": min(times),
                    "max_seconds": max(times),
                    "runs_seconds": times,
                    "median_rss_kb": median(rss_values),
                    "runs_rss_kb": rss_values,
                }
                print(
                    f"  {name:12s} {impl['label']:24s} "
                    f"{fmt_ms(median(times)):>8s} ms  RSS {fmt_mb(median(rss_values)):>5s} MiB",
                    file=sys.stderr,
                )

    markdown = markdown_tables(results)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "RESULTS.md").write_text(markdown)
    (output_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"Wrote {output_dir / 'RESULTS.md'}")
    print(f"Wrote {output_dir / 'results.json'}")


if __name__ == "__main__":
    main()
