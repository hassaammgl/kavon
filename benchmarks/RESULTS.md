# Benchmark results: mylang vs C++ and Rust

Generated: 2026-12-29 07:55:27 UTC

## Environment

- **cpu:** Intel(R) Core(TM) i5-10210U CPU @ 1.60GHz
- **os:** Linux-7.3.9-arch1-1-x86_64-with-glibc2.44
- **kernel:** 7.3.9-arch1-1
- **python:** 3.14.10
- **mylang:** 0.7.0
- **clang:** clang version 23.1.7
- **gcc:** g++ (GCC) 16.2.1 20260810
- **rustc:** rustc 1.97.0 (2d8144b78 2026-07-07)

## Methodology

- Each native binary runs with the same stdin input; stdout is checked against the expected result for every run.
- 2 warm-up rounds are discarded; **median of 7 measured runs** is reported. Runs are pinned to CPU 0 with `taskset` when available and interleaved across implementations (one run of each per round) to reduce frequency/load bias.
- Runtime includes process startup, one stdin read, and one stdout print; the timed loop/work happens in between.
- Peak RSS is measured with `wait4()` (`ru_maxrss`) from a tiny C launcher, so it includes loaded shared libraries (libc/libm, plus libstdc++ for C++ binaries).
- Build time/memory is measured with the same launcher around each compiler invocation (mylang includes Python + llvmlite startup; all include linking).
- `sum_loop` is a simple closed-form loop: clang++ -O2 replaces it with a formula, so its sub-millisecond time is a compiler-optimization result, not a loop-speed result.
- mylang runs LLVM's default per-module new-pass-manager pipeline at the selected optimization level before target-machine codegen (`-O2` is the default).
- Microbenchmark results are environment-specific and vary with CPU frequency/load; compare implementations within the same run. mylang's `array_sum` benefits from LLVM vectorizing the generated inner loop.

## Runtime (median ms; relative to C++ clang++ -O2 in parentheses)

| Benchmark | mylang -O2 | mylang -O3 | C++ clang++ -O2 | C++ clang++ -O3 | C++ g++ -O2 | Rust rustc opt-level=3 |
|---|---|---|---|---|---|---|
| `sum_loop` | 74.40 ms (64.45x) | 73.87 ms (63.99x) | 1.15 ms (1.00x) | 1.20 ms (1.04x) | 221.59 ms (191.95x) | 73.58 ms (63.74x) |
| `fib` | 330.52 ms (0.88x) | 332.16 ms (0.89x) | 373.92 ms (1.00x) | 374.52 ms (1.00x) | 213.63 ms (0.57x) | 310.26 ms (0.83x) |
| `prime_count` | 172.16 ms (0.99x) | 174.58 ms (1.01x) | 173.29 ms (1.00x) | 175.89 ms (1.02x) | 175.07 ms (1.01x) | 221.40 ms (1.28x) |
| `collatz` | 238.03 ms (1.23x) | 237.67 ms (1.23x) | 193.22 ms (1.00x) | 190.30 ms (0.98x) | 270.34 ms (1.40x) | 199.70 ms (1.03x) |
| `array_sum` | 49.71 ms (0.39x) | 49.43 ms (0.39x) | 126.42 ms (1.00x) | 125.41 ms (0.99x) | 123.18 ms (0.97x) | 124.26 ms (0.98x) |

## Peak resident memory (median MiB)

| Benchmark | mylang -O2 | mylang -O3 | C++ clang++ -O2 | C++ clang++ -O3 | C++ g++ -O2 | Rust rustc opt-level=3 |
|---|---|---|---|---|---|---|
| `sum_loop` | 2.27 | 2.26 | 4.02 | 4.01 | 4.02 | 2.23 |
| `fib` | 2.28 | 2.28 | 4.04 | 4.02 | 4.03 | 2.16 |
| `prime_count` | 2.28 | 2.29 | 4.01 | 4.02 | 4.00 | 2.22 |
| `collatz` | 2.29 | 2.27 | 4.03 | 4.00 | 4.02 | 2.25 |
| `array_sum` | 2.28 | 2.26 | 4.04 | 4.03 | 4.02 | 2.17 |

## Build cost and binary size (median across the 5 benchmark programs)

| Implementation | Build time (ms) | Compiler peak RSS (MiB) | Binary size (KiB) |
|---|---:|---:|---:|
| mylang -O2 | 188.13 | 89.84 | 15.9 |
| mylang -O3 | 183.91 | 89.87 | 15.9 |
| C++ clang++ -O2 | 118.22 | 102.94 | 15.8 |
| C++ clang++ -O3 | 107.96 | 103.03 | 15.8 |
| C++ g++ -O2 | 124.80 | 45.41 | 15.7 |
| Rust rustc opt-level=3 | 152.27 | 140.41 | 4270.0 |

## Benchmark notes

- `sum_loop` (input `500000000`, expected `125000000250000000`): Sum 1..N in int_64; clang++ folds this simple loop to a closed form.
- `fib` (input `40`, expected `102334155`): Recursive fibonacci(40) with int_64.
- `prime_count` (input `1000000`, expected `78498`): Count primes <= 1,000,000 by trial division.
- `collatz` (input `1000000`, expected `131434424`): Total Collatz stopping time for 1..1,000,000.
- `array_sum` (input `10000000`, expected `50000805000000`): 16-element bounds-checked array: mutate one element and sum all 16 per round, 10M rounds.

## Reproduce

```bash
uv sync
uv run python benchmarks/run_benchmarks.py
```
