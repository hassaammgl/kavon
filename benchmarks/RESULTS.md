# Benchmark results: mylang vs C++ and Rust

Generated: 2026-12-31 20:18:30 UTC

## Environment

- **cpu:** Intel(R) Core(TM) i5-10210U CPU @ 1.60GHz
- **os:** Linux-7.3.11-arch1-2-x86_64-with-glibc2.44
- **kernel:** 7.3.11-arch1-2
- **python:** 3.14.10
- **mylang:** 0.21.0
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
| `sum_loop` | 78.16 ms (62.16x) | 78.03 ms (62.06x) | 1.26 ms (1.00x) | 1.11 ms (0.88x) | 225.41 ms (179.27x) | 75.56 ms (60.09x) |
| `fib` | 313.54 ms (0.86x) | 317.02 ms (0.87x) | 364.82 ms (1.00x) | 373.41 ms (1.02x) | 205.83 ms (0.56x) | 311.71 ms (0.85x) |
| `prime_count` | 172.24 ms (1.00x) | 171.77 ms (0.99x) | 172.93 ms (1.00x) | 173.81 ms (1.01x) | 172.88 ms (1.00x) | 218.12 ms (1.26x) |
| `collatz` | 168.70 ms (1.25x) | 168.67 ms (1.25x) | 135.08 ms (1.00x) | 133.96 ms (0.99x) | 185.98 ms (1.38x) | 129.99 ms (0.96x) |
| `array_sum` | 32.39 ms (0.37x) | 32.32 ms (0.37x) | 87.97 ms (1.00x) | 87.73 ms (1.00x) | 87.87 ms (1.00x) | 86.96 ms (0.99x) |
| `priority_queue` | 122.88 ms (1.71x) | 127.40 ms (1.77x) | 71.95 ms (1.00x) | 68.66 ms (0.95x) | 89.08 ms (1.24x) | 72.28 ms (1.00x) |
| `list_sort` | 60.42 ms (2.31x) | 59.92 ms (2.29x) | 26.19 ms (1.00x) | 25.65 ms (0.98x) | 19.45 ms (0.74x) | 25.82 ms (0.99x) |
| `string_churn` | 65.45 ms (0.87x) | 64.55 ms (0.86x) | 75.38 ms (1.00x) | 77.47 ms (1.03x) | 78.98 ms (1.05x) | 154.66 ms (2.05x) |
| `hash_map` | 16.79 ms (0.80x) | 16.37 ms (0.78x) | 21.06 ms (1.00x) | 20.74 ms (0.98x) | 30.62 ms (1.45x) | 55.69 ms (2.64x) |

## Peak resident memory (median MiB)

| Benchmark | mylang -O2 | mylang -O3 | C++ clang++ -O2 | C++ clang++ -O3 | C++ g++ -O2 | Rust rustc opt-level=3 |
|---|---|---|---|---|---|---|
| `sum_loop` | 2.29 | 2.27 | 4.00 | 4.02 | 4.02 | 2.28 |
| `fib` | 2.29 | 2.29 | 4.03 | 4.02 | 4.00 | 2.21 |
| `prime_count` | 2.26 | 2.29 | 4.01 | 4.02 | 4.00 | 2.15 |
| `collatz` | 2.29 | 2.27 | 4.02 | 4.01 | 4.03 | 2.27 |
| `array_sum` | 2.28 | 2.30 | 4.03 | 4.01 | 4.02 | 2.24 |
| `priority_queue` | 6.13 | 6.12 | 8.93 | 8.93 | 8.94 | 5.98 |
| `list_sort` | 2.41 | 2.42 | 4.14 | 4.15 | 4.14 | 2.21 |
| `string_churn` | 2.29 | 2.29 | 4.02 | 4.02 | 4.02 | 2.25 |
| `hash_map` | 4.62 | 4.61 | 5.95 | 5.97 | 5.97 | 3.11 |

## Build cost and binary size (median across the 9 benchmark programs)

| Implementation | Build time (ms) | Compiler peak RSS (MiB) | Binary size (KiB) |
|---|---:|---:|---:|
| mylang -O2 | 222.89 | 91.39 | 15.9 |
| mylang -O3 | 225.06 | 91.48 | 15.9 |
| C++ clang++ -O2 | 118.27 | 105.35 | 15.8 |
| C++ clang++ -O3 | 119.55 | 105.18 | 15.8 |
| C++ g++ -O2 | 156.90 | 46.54 | 15.8 |
| Rust rustc opt-level=3 | 161.72 | 144.57 | 4270.2 |

## Benchmark notes

- `sum_loop` (input `500000000`, expected `125000000250000000`): Sum 1..N in int_64; clang++ folds this simple loop to a closed form.
- `fib` (input `40`, expected `102334155`): Recursive fibonacci(40) with int_64.
- `prime_count` (input `1000000`, expected `78498`): Count primes <= 1,000,000 by trial division.
- `collatz` (input `1000000`, expected `131434424`): Total Collatz stopping time for 1..1,000,000.
- `array_sum` (input `10000000`, expected `50000805000000`): 16-element bounds-checked array: mutate one element and sum all 16 per round, 10M rounds.
- `priority_queue` (input `500000`, expected `536834605012457`): Generic collections.PriorityQueue<int_64> binary min-heap: push/pop 500k deterministic LCG values vs C++ std::priority_queue and Rust BinaryHeap.
- `list_sort` (input `12000`, expected `4802087065451`): collections.sort stable insertion sort on list<int> (12k LCG values, checksum) vs same insertion-sort algorithm on C++ std::vector and Rust Vec.
- `string_churn` (input `1000000`, expected `60000000`): Owned string heap churn: 1M rounds of concat/clone/substring/overwrite/drop (64-byte base) vs C++ std::string and Rust String.
- `hash_map` (input `1000000`, expected `974999416210 25021`): Built-in map<int,int> insert/get/has/remove workload (1M ops + partial removal) vs C++ std::unordered_map and Rust HashMap (semantic hash-table comparison).

## Reproduce

```bash
uv sync
uv run python benchmarks/run_benchmarks.py
```
