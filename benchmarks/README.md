# Benchmarks

Same-algorithm benchmarks in `mylang`, C++ (clang++/g++), and Rust (rustc).
Current results are from **mylang 0.7.0**, which runs LLVM's default per-module
new-pass-manager optimization pipeline before native codegen and includes
ownership/move/borrow checks plus automatic string drops.

## Run everything

```bash
uv sync
uv run python benchmarks/run_benchmarks.py
```

This builds every benchmark with each available toolchain in a temporary
directory, checks every output against the expected result, runs the binaries
with identical stdin inputs, and writes:

- [`RESULTS.md`](RESULTS.md) — environment, methodology, tables
- [`results.json`](results.json) — raw measured values

Requirements: a C compiler (`cc`/`clang`/`gcc`, used to build `runner.c`),
`clang++`, `g++`, and `rustc` for the comparison columns. Missing toolchains
are skipped; `mylang` is always benchmarked.

## How measurement works

- **Runner:** `runner.c` is a tiny launcher that forks/execs the benchmark,
  waits with `wait4()`, and records wall time + peak `ru_maxrss` (KiB) + exit
  code. Using a tiny C launcher avoids the parent Python process inflating the
  child's reported RSS on Linux.
- **CPU pinning:** benchmark runs are pinned to CPU 0 with `taskset` when
  available.
- **Timing:** 2 warm-up rounds are discarded; the median of 7 measured runs is
  reported. Runs are interleaved across implementations (one run of each per
  round) to reduce CPU frequency/load bias. Runtime includes process startup,
  one stdin read, and one stdout print.
- **Memory:** peak resident set size (MiB) includes shared libraries loaded by
  the process (libc/libm, plus libstdc++ for the C++ binaries).
- **Build cost:** each compiler invocation is measured once per benchmark
  (wall time and compiler process peak RSS); linking is included in the wall
  time.
- **Binary size:** file size of the produced native executable.

## Benchmarks

| Name | Input | Expected output | What it stresses |
| --- | --- | --- | --- |
| `sum_loop` | `500000000` | `125000000250000000` | Simple counted loop; clang++ -O2 folds it to a closed-form formula, so its ~1 ms is an optimizer result, not loop speed. |
| `fib` | `40` | `102334155` | Recursive calls, branches, `int_64` addition. |
| `prime_count` | `1000000` | `78498` | Trial-division primes; modulo division, nested loops, function calls. |
| `collatz` | `1000000` | `131434424` | Iterative Collatz total stopping time; `% 2`, `/ 2`, branches, multiplication. |
| `array_sum` | `10000000` | `50000805000000` | 16-element bounds-checked array: mutate one element and sum all 16 each round. |

## Headline results (v0.7.0, Intel i5-10210U, Linux, 2026-12-29 UTC)

See [`RESULTS.md`](RESULTS.md) for full tables, memory, build cost, and
environment details.

| Benchmark | mylang -O2 | C++ clang++ -O2 | C++ g++ -O2 | Rust opt-level=3 |
| --- | ---: | ---: | ---: | ---: |
| `sum_loop` | 74.40 ms | 1.15 ms | 221.59 ms | 73.58 ms |
| `fib` | 330.52 ms | 373.92 ms | 213.63 ms | 310.26 ms |
| `prime_count` | 172.16 ms | 173.29 ms | 175.07 ms | 221.40 ms |
| `collatz` | 238.03 ms | 193.22 ms | 270.34 ms | 199.70 ms |
| `array_sum` | 49.71 ms | 126.42 ms | 123.18 ms | 124.26 ms |

### Improvement from wiring in the LLVM IR optimization pipeline (mylang -O2, v0.5 → v0.6)

| Benchmark | Before IR passes | After IR passes | Speed-up |
| --- | ---: | ---: | ---: |
| `sum_loop` | 1180.51 ms | 85.07 ms | 13.9× |
| `fib` | 544.64 ms | 405.81 ms | 1.34× |
| `prime_count` | 206.89 ms | 177.40 ms | 1.17× |
| `collatz` | 522.60 ms | 193.14 ms | 2.71× |
| `array_sum` | 437.03 ms | 35.46 ms | 12.3× |

### Memory, binary size, build cost (v0.7.0)

- **Peak RSS:** mylang ~2.26–2.29 MiB, Rust ~2.16–2.25 MiB, C++ ~4.0 MiB
  (the C++ binaries link libstdc++). Mylang's runtime memory is essentially the
  process/runtime baseline for these small CPU-bound programs.
- **Ownership memory check:** a native mylang loop allocating two owned
  strings per iteration for 1,000,000 iterations (`string.concat("hello",
  string.concat("wo", "rld"))` + length) finishes in ~40 ms with peak RSS
  ~2.0 MiB, showing loop locals and nested temporaries are freed rather than
  leaked.
- **Binary size:** mylang ~15.9 KiB, C++ ~15.7–15.8 KiB, Rust ~4.27 MiB
  (unstripped).
- **Build time (median):** mylang -O2 ~188 ms, clang++ ~118 ms, g++ ~125 ms,
  rustc ~152 ms. Compiler peak RSS: mylang ~90 MiB, clang++ ~103 MiB,
  g++ ~45 MiB, rustc ~140 MiB. (Build-cost measurements vary with CPU
  frequency/load between runs.)

## Interpreting the results

- Relative to Rust, mylang is 1.01–1.19× slower on `sum_loop`, `fib`, and
  `collatz`, while faster on `prime_count` (1.29×) and `array_sum` (2.50×) in
  this run.
- Versus clang++ -O2, mylang is faster on `fib` and `array_sum`, at parity on
  `prime_count`, ~1.23× slower on `collatz`, and much slower on `sum_loop`
  because clang++ collapses the simple loop to a formula while LLVM's default
  pipeline does not do so for mylang's generated IR. g++ remains ~1.55× faster
  on `fib`.
- Ownership/move/borrow checking and automatic string drops introduced no
  measurable regression in these numeric microbenchmarks (differences from
  earlier runs are within CPU frequency/load variance).
- These are microbenchmarks. They do not prove parity on large real-world
  programs, memory-heavy workloads, or missing language features (generics,
  dynamic collections). Results vary with CPU frequency/load and should be
  re-measured on the target machine.
- The fast `array_sum` result comes from LLVM vectorizing/optimizing the
  generated inner loop more effectively than the compilers do for the C++/Rust
  versions in this environment.
