# Kavon — Language Project Master Plan

## 1. Vision

We are building a **low-level, native-performance programming language** with:

- **Rust-like safety** — strong compile-time checks, explicit ownership rules, no garbage collector, and errors that cannot be silently ignored.
- **C++-like syntax** — familiar declarations, blocks, functions, control flow, and low-level control.
- **JavaScript-like ergonomics** — convenient, expressive, modern syntax for everyday programming, wherever it does not weaken low-level control or safety. This means JS-style convenience, not JS-style dynamic typing or garbage collection.
- **A compiler written in Python**, using **llvmlite** to generate LLVM code.
- **Clear diagnostics** — every compile-time and runtime error should include a source location (file and line number) and a useful message.

The goal is to keep the language comfortable to write while making safety rules part of the language rather than optional conventions.

**Long-term north star (user goal):** Kavon should become capable enough that its
remaining standard libraries are written in Kavon itself and, eventually, the
compiler itself is self-hosted in Kavon. The Python/llvmlite compiler is the
Stage 0 reference/bootstrap compiler; the roadmap should converge on a pure
Kavon stdlib (with only true runtime/compiler intrinsics left) and a self-hosted
Kavon compiler with a verified bootstrap fixpoint. Detailed long-term checklist
lives in TODO §11.5.

**Interim decision:** keep the current compiler-backed standard library as-is
for now. First clean and complete the language core (memory safety, generics,
error handling, modules, FFI/intrinsics); only after that base is clean and
stable, rewrite all stdlib modules in Kavon source code and shrink
compiler-backed parts to a minimal intrinsic layer.

## 2. Non-Negotiable Design Rules

These rules apply to every step:

1. **`const` means compile-time value.** It is known and checked during compilation.
2. **`ro` means runtime, read-only.** It is the default for variables.
3. **`rw` means runtime, mutable.** Mutation must be explicit.
4. **No uninitialized variables.** Every value must be initialized before it can be used.
5. **No implicit conversions.** Types must match, or the programmer must convert explicitly once a conversion syntax is approved.
6. **Errors cannot be silently ignored.** Failed checks, invalid operations, and unused error results must produce a diagnostic or failure.
7. **Error messages must be clear and include line numbers.** Runtime failures should also report useful source locations once source-location tracking is available.
8. **No syntax or design-rule changes without the user's approval.**

## 2.1 Language Design Principles (Kavon direction)

**Core statement:** Kavon combines **C++/JavaScript-style simple and familiar
syntax** with **C++-class native speed** and **Rust-like memory safety** without
complex syntax or a garbage collector. When a design choice conflicts with
clarity or predictability, choose the simpler, more obvious rule.

1. **Simple, familiar syntax**
   - C++/JS-style blocks, semicolons, `if`/`else`, `for`, `while`, and functions:
     `int add(int a, int b) { return a + b; }`.
   - Classes and methods stay straightforward; fields/constructors/methods are
     easy to read at a glance.
   - JS-style explicit modules: `export class`, `export function`,
     `import { name, other as alias } from "path";` (planned; see TODO §5.1).
   - Future typed JS-style ergonomics: closures/arrow functions, typed
     template literals, destructuring, getters/setters, `try`/`catch`, optional
     `this.x`/`this->x` in C++-style classes, and extra loop/control-flow forms
     (planned; see TODO §5.5). No dynamic coercion/prototype magic or `match`.
   - Collections use readable, consistent C++/JS-like APIs: `list<int>`,
     `map<string, int>`, `push/pop`, `set/get/has/remove`, `length`, `isEmpty`.
   - Generics use simple bracket syntax (`list<T>`, future `Box<T>`) rather than
     macro/preprocessor machinery or cryptic metaprogramming.

2. **Rust-like safety in plain language**
   - `ro` is the default; mutation requires explicit `rw`.
   - Ownership and moves are checked at compile time; no GC.
   - Borrows use `ref T` (read-only) and `rw ref T` (mutable), with auto-borrow
     at call sites; `clone(x)` is the explicit deep copy when a copy is wanted.
   - No implicit conversions; types must match or the programmer converts
     explicitly.
   - Errors are never silently ignored; failed checks/parsing/IO must produce
     diagnostics or explicit `optional<T>`/`expected<T, E>` results (planned).
   - Clear, line-numbered compiler and runtime diagnostics are part of the
     language contract.

3. **C++-class capabilities and speed**
   - LLVM native code generation, standalone binaries, `-O0`..`-O3`
     optimization, no runtime/GC overhead for core values.
   - Value classes, fixed arrays, ownership-aware dynamic collections, and
     automatic drops.
   - Planned systems capabilities (C FFI `extern "C"`, system library linking,
     file I/O, raw memory/system access, inline asm, cross-compilation) must fit
     the same simple syntax and safe defaults.

4. **Predictable and easy to learn**
   - One obvious way to do common things; consistent method names and mutability
     rules across collections.
   - Avoid hidden magic, preprocessor macros, and surprise coercions.
   - Complexity is opt-in: ordinary programs read like simple C++/JS; low-level
     control (FFI, raw pointers, asm, syscalls) is explicit and clearly marked
     as an unsafe/trusted escape hatch.

5. **Four core engineering pillars** (from the v0.11 review; see TODO):
   **ownership/memory safety → generics → collections/iterators/algorithms →
   error handling**, then systems capabilities and performance validation.
   Memory safety (Pillar 1) is split into sequential sub-batches — 1A local
   references/scoped borrow checker, 1B partial moves/loop precision, 1C
   returned references/lifetimes, 1D custom Copy/Clone/Drop, 1E continuous
   verification — each finishes with tests/docs before the next starts. 1A–1D
   are implemented (v0.16); remaining generic features (classes, interfaces,
   constraints, generic methods, stdlib migration) remain Pillar 2, and 1E
   continuous verification remains ongoing (TODO Pillar 1A–1E). Pillar 2
   itself is split into sequential sub-batches — 2A generic
   functions/monomorphization core, 2B generic classes/constructors/methods,
   2C interfaces/traits/constraints, 2D generic methods/inference hardening,
   2E stdlib/collections migration — each ending with tests and docs before the
   next starts (TODO Pillar 2A–2E). 2A is implemented in v0.17, 2B in v0.18,
   and 2C–2E in v0.19. Pillar 1E (memory-safety verification baseline) is
   implemented in v0.20 with native glibc/Valgrind/ASAN+UBSAN runs plus
   deterministic borrow/move property and lexer/parser/typechecker fuzz tests
   (`tests/test_memory_safety.py`), and remains continuous. Pillar 3 is split
   into sequential sub-batches: 3A generic container library foundations
   (completed v0.21: pure-Kavon LinkedList/Deque/PriorityQueue/
   BinarySearchTree/OrderedMap/OrderedSet, qualified library class
   types/constructors; baseline ListIterator/MapIterator and callback-free
   algorithms), 3B iteration/iterator protocol integration (completed v0.22:
   `for (x of ...)`/typed/`rw` loops over arrays/collections/iterator protocol,
   read-borrow invalidation, owning element cleanup; `foreach` synonym syntax
   remains optional), 3C full standard algorithms
   (`filter`/`map`/`reduce` callbacks/function types, sort policies, slicing),
   and 3D balanced trees + hash-table robustness/tuning. Completion dependency
   chain: `3C-0` design decision → `3C-1` function types → `3C-2` closures →
   `3C-3` callback algorithms → `3D-1` balanced trees → `3D-2` hash robustness
   → `3D-3` comparisons/performance closure (3D can run parallel after 3C-0;
   see TODO Pillar 3 completion chain).

## 3. Current Baseline (v0.1)

The starting compiler is expected to be supplied as `compiler.py`, with `example.my` as an example program.

Already working in v0.1:

- `int` (64-bit)
- Functions
- `if` / `else`
- `while`
- Arithmetic
- `rw` (mutable)
- `ro` (read-only, also the default)

> Status: Step 1 is complete. The v0.1 compiler was provided and is now split into the `mylang` package. The original `example.my` was not provided, so the current `example.my` is a v0.1-style example reconstructed from the supported features and should be replaced when the original is available.
>
> Step 2 is also complete. `int` is 32-bit, `int_64` is 64-bit, `float`/`float_64` are 32/64-bit, and `bool`, `const`, strict bool rules, and explicit casts are implemented.
>
> At the user's request, a **Basics Batch** was inserted before contracts: `print`, strings, control-flow basics, C++-style value classes, fixed-size arrays with bounds checks, numeric input, and math built-ins. A **Libraries Batch** followed: `import name;` namespaces, project `libs/` resolution, compiler-backed `math`/`string`/`io` modules, and heap-backed string operations. A **Native Build Batch** then added ahead-of-time object emission and linking to standalone executables (`mylang build`). An **Optimization Batch** wired in LLVM's IR optimization pipeline and re-ran the C++/Rust benchmarks. An **Ownership Batch** added moves, borrows, `clone`, and automatic heap-string drops. A **Collections Batch** added compiler-backed dynamic `list<T>` collections with growth, bounds checks, ownership/drop/clone, and borrow support. A **Standard Collections Batch** then added `map`/`hashmap`, `set`, `stack`, `queue`, and JS-style `object<T>` collections. A **Collection Ergonomics Batch** removed the remaining collection limitations: collections can now be class fields, fixed arrays of collections/classes are supported, and chained member/index access/assignment works across variables, fields, elements, properties, and temporary method results. The current compiler is Kavon v0.11 and contracts are postponed. See "Basics Batch", "Libraries Batch", "Native Build Batch", "Optimization Batch", "Ownership Batch", "Collections Batch", "Standard Collections Batch", and "Collection Ergonomics Batch" below for the approved rules and current limitations.

## 4. Target Compiler Architecture

The compiler will use a straightforward pipeline:

```text
source code
    -> lexer
    -> parser
    -> AST
    -> type checker and semantic analysis
    -> typed representation
    -> LLVM IR generation (llvmlite)
    -> object file / executable
```

Planned modules (names may follow the existing project's conventions):

| Module | Responsibility |
| --- | --- |
| `lexer.py` | Convert source text into tokens with source locations. |
| `parser.py` | Build an AST from tokens and report syntax errors with line numbers. |
| `ast_nodes.py` | Shared definitions for AST nodes, types, and source spans. |
| `errors.py` | Structured compile-time and runtime diagnostics. |
| `typechecker.py` | Resolve names, check types and mutability, and validate all language rules. Later steps add ownership, contracts, and template constraints here. |
| `codegen.py` | Generate LLVM IR from checked programs. Later steps add bounds checks, ownership-aware code generation, and monomorphization here. |
| `driver.py` / CLI | Read files, run compiler stages in order, invoke LLVM and the linker, and report errors with a non-zero exit code. |

Later steps will add focused modules for ownership analysis, compile-time evaluation, modules, and the standard library rather than growing one file indefinitely.

**Diagnostics rule:** compiler stages must not hide errors. If a stage fails, compilation stops and the user receives a diagnostic with the file, line, and reason.

## 5. Roadmap

Each step ends with a test run. A step is complete only when its acceptance criteria pass.

### Step 1 — Split the compiler into modules and add tests

**Status:** Complete — 111 tests pass, and differential checks against the original v0.1 compiler match on 62 valid and invalid cases.

**Goal:** Turn the v0.1 compiler into a maintainable `uv` project without changing language behavior.

Tasks:

- Initialize a `uv` project with `pyproject.toml`, `uv.lock`, a source package, and a CLI entry point.
- Split the compiler into lexer, parser, type checker, code generation, shared AST, diagnostics, and driver modules.
- Keep the v0.1 syntax and semantics exactly the same. This is a refactor, not a language change.
- Add tests using pytest:
  - Lexer tests: tokens and line numbers.
  - Parser tests: expressions, operator precedence, statements, and syntax errors.
  - Type checker tests: valid programs, invalid types, `ro`/`rw` violations, missing initialization, and line-numbered diagnostics.
  - End-to-end tests: compile and run programs covering `int`, functions, `if`/`else`, `while`, arithmetic, `ro`, and `rw`.
  - Example test: `example.my` compiles and runs as expected.
- Make `uv run pytest` the standard way to run all tests.

**Done when:** all tests pass and existing example programs behave exactly as they did in v0.1.

### Step 2 — `bool`, `float`, `float_64`, `int_64`, `const`, and explicit casts

**Status:** Complete — 227 tests pass.

**Goal:** Add the approved basic types, compile-time constants, strict bool rules, and explicit casts.

Approved language rules (confirmed with the user):

- **Integer types:** `int` is signed 32-bit and is the default integer literal type; `int_64` is signed 64-bit.
- **Floating types:** `float` is IEEE 754 32-bit and is the default float literal type; `float_64` is IEEE 754 64-bit.
- **Bool:** `true`, `false`, `!`, `&&`, `||` (short-circuit), `==`, and `!=`. Ordering comparisons are not defined for `bool`.
- **Conditions:** `if` and `while` conditions must be `bool`. Integers are not implicitly truthy.
- **Operators:** comparisons return `bool`; `+ - * /` work on numeric operands of the same type; `%` is integer-only; unary `-` works on numeric types; `!` works only on `bool`; bool is not numeric.
- **No implicit conversions:** integer literals adopt an `int` or `int_64` target type from context; float literals adopt a `float` or `float_64` target type. An integer literal never becomes a float literal, so `float x = 1;` is an error and `1.0` must be written.
- **Float literals:** digits are required on both sides of the decimal point, with an optional exponent: `3.14`, `0.5`, `1.5e3`.
- **Explicit casts:** function-style casts `int(x)`, `int_64(x)`, `float(x)`, `float_64(x)`, and `bool(x)`. Float-to-int casts truncate toward zero and trap at run time for NaN or out-of-range values; the same case in a constant is a compile-time error.
- **`const`:** `const TYPE name = expr;` is allowed at global scope and inside functions/blocks. Initializers must be compile-time constant expressions built from literals, other constants, operators, and casts. Global constants are visible only after their declaration. Function calls in constant initializers are rejected until `consteval` (Step 8).
- **Entry point:** `main` must be exactly `int main()` returning 32-bit `int`.
- **Division safety:** integer division/modulo by zero and `MIN / -1` trap at run time and are compile-time errors in constants. Float division by zero also traps at run time and is a compile-time error in constants.

**Done when:** all types, operators, casts, constant rules, and error cases are covered by passing tests.

### Basics Batch (inserted by the user before Step 3)

**Status:** Complete — 373 tests pass. Implemented in v0.3.

**Goal:** Complete the everyday language basics before contracts: output, strings, control flow, classes, arrays, input, and math built-ins.

Approved rules (confirmed with the user):

- **`print`:** built-in statement `print(a, b, ...);`. Values are separated by one space and followed by a newline. Supported types: `int`, `int_64`, `float`, `float_64`, `bool`, `string`. Integers print in decimal, bools as `true`/`false`, floats with C-style `%g`, strings as-is. Output is flushed after every `print`. No return value.
- **Strings:** proper `string` type. Literals use double quotes with escapes `\n`, `\t`, `\r`, `\\`, `\"`. Strings are immutable and supported in variables, fields, arrays, parameters, and return values. `==` and `!=` compare contents. Concatenation, indexing, and casts to/from string are not implemented yet.
- **Control flow:** `for (init; condition; step)`, `break`, `continue`, `else if`, prefix/postfix `++`/`--`, and compound assignments `+=`, `-=`, `*=`, `/=`, `%=`. `++`/`--` and compound assignments are statement-level (and allowed in `for` steps), not general expressions. `break`/`continue` must be inside a loop. `for` init variables are scoped to the loop.
- **Classes (C++-style value classes):** C++-style value semantics with fields, methods, and an automatic constructor in field declaration order. No `new`, `this`, inheritance, `private`, `static`, or custom constructors. Fields are declared with normal mutability (`rw` or default `ro`) and may have scalar or `string` types. Methods without `rw` are read-only; `rw` methods may modify `rw` fields and can only be called on `rw` objects. Inside methods, fields and other methods of the same class are accessed by bare name. Assignment copies the whole object. Classes are local value types: not yet allowed as function/method parameters, return types, fields of other classes, or array elements.
- **Arrays:** fixed-size local arrays written `TYPE[] name = [e1, e2, ...];`; length is inferred from the literal and stays fixed. At least one element is required. `a.length` is read-only `int`; `a[i]` read/write with an `int` index. Arrays are `ro` by default; `rw` arrays allow element and whole-array assignment, with value-copy semantics. Every read and write is bounds-checked; failure prints `runtime error: line N: array index out of bounds` to stderr and exits with status 1. Arrays are local only: not yet function parameters, return values, class fields, or nested arrays.
- **Numeric input:** `input_int()`, `input_int_64()`, `input_float()`, `input_float_64()` read one whitespace-separated token via the C runtime. EOF or invalid input prints `runtime error: line N: invalid input for <name>` to stderr and exits with status 1.
- **Math built-ins:** `abs(x)`, `min(a, b)`, `max(a, b)` for numeric arguments of the same type; `sqrt(x)` for `float`/`float_64` and returns the same type. Built-in names are reserved for functions and classes. `abs(MIN)` traps for integer types.
- **Calls as statements:** function and method calls may be used as statements (`p.bump(1);`, `foo();`), discarding the result.

Known limitations of this batch (to revisit later):

- `p.x += 1`, `p.x++`, `a[i] += 1`, and `a[i]++` are not supported yet; write `p.x = p.x + 1` or `a[i] = a[i] + 1`. Bare fields inside `rw` methods do support `+=` and `++`.
- No nested class fields, class arrays, or class values in function/method signatures.
- Print formatting for floats is C `%g` (six significant digits); no custom formatting yet.

> Superseded by the Libraries Batch below: global `print`/`input_*` and math built-ins moved to the `io` and `math` modules; string `concat`/`charAt`/`substring` were added in the `string` module.

### Libraries Batch (inserted by the user before Step 3)

**Status:** Complete — 425 tests pass. Implemented in v0.4.

**Goal:** Move I/O, math, and string operations into libraries with a real import/namespace system, while keeping user libraries usable before ownership/contracts are implemented.

Approved rules (confirmed with the user):

- **Import syntax:** `import name;` at top level only. Access is always namespaced: `math.sqrt(9.0)`, `io.print(...)`, `string.length(s)`, `mylib.answer()`. No `from ... import`, aliases, or unqualified imports yet. Imported module names cannot be redeclared as functions, classes, constants, parameters, or local variables in that file.
- **Resolution:** `import name;` looks for `<source-file-directory>/libs/name.kav` first. If that file does not exist, the compiler-provided built-in modules `math`, `string`, and `io` are used. A project `libs/math.kav` overrides the built-in `math` module for the whole compilation. Missing libraries and circular imports are compile errors. Errors in library files include the file name (`libs/foo.kav: line N: ...`).
- **User libraries:** project `.kav` files under `libs/` may define top-level functions, constants, and internal classes, and may import built-in or other project libraries. `main` is not required. Only functions and constants are exported; classes inside libraries are internal to that library. Imports are deduplicated and diamond dependencies load once.
- **Compiler-backed stdlib:** `math`, `string`, and `io` are built-in modules backed by LLVM operations and C runtime calls instead of pure `.my` source (generics/overloading do not exist yet, so this keeps polymorphic functions like `math.abs(x)` and `math.min(a, b)` usable).
- **`math` module:** core `math.abs(x)`, `math.min(a, b)`, `math.max(a, b)`, `math.sqrt(x)`, plus `math.pow(x, y)`, `math.floor(x)`, `math.ceil(x)`, `math.sin(x)`, `math.cos(x)`, `math.tan(x)`. `abs/min/max` accept one numeric type consistently; the other functions accept `float`/`float_64` (same type for `pow`'s two arguments) and return that type. Constants `math.PI` and `math.E` are `float_64`. `math.abs(MIN)` traps for integer types.
- **`string` module:** `string.length(s) -> int`, `string.isEmpty(s) -> bool`, `string.equals(a, b) -> bool`, `string.compare(a, b) -> int` (-1/0/1), `string.concat(a, b) -> string`, `string.charAt(s, i) -> string`, `string.substring(s, start, length) -> string`. Lengths/indexes are UTF-8 bytes. `concat`, `charAt`, and `substring` allocate with C `malloc`; memory is not freed yet (ownership step). Out-of-range `charAt`/`substring` print a line-numbered runtime error to stderr and exit with status 1. `+` concatenation and `s[i]` indexing syntax are still not provided.
- **`io` module:** `io.print(...)` replaces the global `print` statement; `io.input_int()`, `io.input_int_64()`, `io.input_float()`, `io.input_float_64()` replace the global input built-ins. This is a breaking change from v0.3. `io.print` is a statement/void call (not a value) with the same space-separated, newline-terminated, flushed `%g`-float formatting. Input failure reports `invalid input for io.input_int` (with the actual function name).
- **Runtime symbol safety:** user root functions other than `main` are mangled in LLVM IR (`$fn$name`) so user functions named like C symbols (`sin`, `printf`, `malloc`, ...) cannot collide with compiler-emitted runtime calls.
- **Removed global built-ins:** `print`, `input_*`, `abs`, `min`, `max`, and `sqrt` are no longer unqualified built-ins. Functions/classes named `abs`, `min`, `sqrt`, etc. are allowed again because the library functions live in module namespaces.

Known limitations of the Libraries Batch (to revisit later):

- User libraries cannot export classes (qualified types such as `libs.Point` are not supported); they can only export functions and constants.
- No `from` imports, aliases, nested library directories, or explicit `export`/`private` modifiers.
- Built-in modules are compiler-backed rather than `.my` files; moving them to pure `.my` libraries waits for generics/templates and ownership.
- Heap strings from `concat`/`charAt`/`substring` are never freed yet; `charAt`/`substring` are byte-based, not Unicode code-point-based.
- `io.print` cannot print classes or arrays directly; print their fields/elements instead.

### Native Build Batch (inserted by the user before Step 3)

**Status:** Complete — 448 tests passed at v0.5. This completed the standalone-executable part of Step 9; benchmarks and the IR optimization follow-up were completed in the Optimization Batch.

**Goal:** Turn the JIT compiler into a real ahead-of-time compiler that produces standalone native binaries, while keeping quick JIT runs for development.

Approved rules (confirmed with the user):

- **CLI:** `mylang build <program.my> -o <output> [-O0|-O1|-O2|-O3]` compiles and links a native executable. `mylang run <program.my>` JIT-runs and prints the return value as before. Legacy `mylang <program.my>` and `python compiler.py <program.my>` remain shorthand for `run`. Both `mylang ...` and `python compiler.py ...` work for `build` and `run`.
- **Default output and optimization:** Without `-o`, `build` writes `a.out` in the current directory. Default optimization is `-O2`; `-O0`, `-O1`, `-O2`, and `-O3` are accepted.
- **Native behaviour:** The binary prints only what the program prints with `io.print`; `main()`'s return value becomes the process exit code (C/C++ behaviour). `run` keeps printing the JIT return value separately.
- **Pipeline:** Source -> modules/type checking -> LLVM IR -> LLVM target machine object (`reloc="pic"`, small code model; clean PIE on Linux) -> system linker driver (`clang`, then `cc`, then `gcc`) with `-lm` and the system C library -> executable. The binary needs no Python, compiler, uv, or project files at runtime; only normal system libc/libm, like a C/Rust binary.
- **Build errors:** Missing linker driver, invalid optimization level, output-is-a-directory, output-equals-source, compile errors, object emission failures, and linker failures produce a clear `error: ...` and exit code 1 without leaving a claimed output on compile failure. `build` is silent on success.

Known limitations of the Native Build Batch (to revisit later):

- Linux/ELF with clang/cc/gcc is the tested path; cross-compilation, target flags, static linking, and non-Linux linker handling are not implemented.
- `run` does not accept optimization flags (JIT uses opt=3); `build` defaults to `-O2`.
- No debug info/symbol stripping flags yet.
- ~~`-O2`/`-O3` apply LLVM target-machine/codegen optimization only.~~ Fixed in the Optimization Batch (v0.6): the full LLVM IR new-pass-manager pipeline now runs before codegen.

### Optimization Batch (v0.6, inserted before Step 3)

**Status:** Complete — 458 tests pass. Implemented in v0.6.

**Goal:** Close the performance gap found by the first benchmark run by running LLVM's middle-end optimization pipeline, while preserving all safety semantics.

What changed:

- Added `src/mylang/optimizer.py`: runs LLVM's default per-module new-pass-manager pipeline via llvmlite (`create_pipeline_tuning_options(speed_level=N)`, `create_pass_builder`, `getModulePassManager().run(module, pass_builder)`).
- `build -O0/-O1/-O2/-O3` now runs that pipeline at the selected level before target-machine object emission; the JIT `run` path also runs it at O3.
- Default `build` optimization remains `-O2`; CLI and language syntax are unchanged.
- `tests/test_optimizer.py` (10 tests) checks optimized binaries (-O2/-O3) still preserve two's-complement wrapping, short-circuit evaluation, division-by-zero traps, and dynamic array bounds checks.

Benchmark results (v0.6, 2026-12-28 UTC, Intel i5-10210U, Linux; 2 warm-up rounds + median of 7 CPU-pinned, interleaved runs; same stdin input/output verified for every implementation; suite in `benchmarks/`):

| Benchmark | mylang -O2 | mylang -O3 | C++ clang++ -O2 | C++ g++ -O2 | Rust opt-level=3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `sum_loop` (clang++ folds to formula) | 85.07 ms | 83.56 ms | 1.27 ms | 234.49 ms | 79.61 ms |
| `fib(40)` | 405.81 ms | 397.78 ms | 444.43 ms | 261.45 ms | 368.75 ms |
| `prime_count(1,000,000)` | 177.40 ms | 176.25 ms | 177.72 ms | 177.15 ms | 216.93 ms |
| `collatz(1,000,000)` | 193.14 ms | 193.00 ms | 150.30 ms | 212.31 ms | 149.23 ms |
| `array_sum` (10M rounds, 16-element bounded array) | 35.46 ms | 35.49 ms | 97.71 ms | 96.82 ms | 96.86 ms |

Before/after for mylang -O2 (v0.5 without IR passes → v0.6 with IR passes): `sum_loop` 1180.51 → 85.07 ms (13.9× faster), `fib` 544.64 → 405.81 ms (1.34×), `prime_count` 206.89 → 177.40 ms (1.17×), `collatz` 522.60 → 193.14 ms (2.71×), `array_sum` 437.03 → 35.46 ms (12.3×).

- Peak RSS remains ~2.27–2.29 MiB for mylang, ~2.15–2.27 MiB for Rust, ~4.0 MiB for C++ (libstdc++). Binary size: mylang ~15.9 KiB, C++ ~15.7–15.8 KiB, unstripped Rust ~4.27 MiB.
- Build cost rose with the pass pipeline: median mylang -O2 ~270 ms / 132 MiB compiler RSS (was ~167 ms), clang++ ~163 ms / 102 MiB, g++ ~170 ms / 46 MiB, rustc ~211 ms / 140 MiB.
- Interpretation: mylang is now roughly at parity with Rust on the simpler benchmarks (1.07–1.29× slower on `sum_loop`, `fib`, `collatz`; 1.22× faster on `prime_count`; 2.73× faster on `array_sum` in this environment). Vs clang++ it is faster on `fib` and `array_sum`, at parity on `prime_count`, ~1.29× slower on `collatz`, and still far slower on `sum_loop` because clang++ collapses that loop to a closed-form formula. g++ remains ~1.55× faster on `fib`. These are microbenchmarks; they do not prove parity on large real-world programs. Memory-heavy/dynamic-allocation benchmarks still wait for dynamic collections and ownership; heap strings are never freed yet.

### Ownership Batch (v0.7, inserted before Step 3)

**Status:** Complete — 502 tests pass. Implemented in v0.7. This completes Step 5 (moves + borrowing) for the approved scope; local references/returned references/lifetime annotations remain future work.

**Goal:** Add Rust-like ownership and borrowing without a garbage collector, and free heap-allocated strings automatically at scope exit.

Approved rules (confirmed with the user):

- **Copy vs move:** primitives (`int`, `int_64`, `float`, `float_64`, `bool`) are Copy. Classes/arrays whose fields/elements are all Copy types are also Copy (`Point` with `int` fields, `int[]`). `string` is always move-only, and so are classes/arrays containing a `string`.
- **Moves:** initializing, assigning, returning, or passing a move-only value by value transfers ownership and invalidates the source. Using the source afterward is a compile error (`use of moved value 'x'`). Self-move (`a = a`) is rejected with a hint to use `clone`.
- **`clone(x)`:** builtin explicit copy for strings, arrays, and classes (also allowed for Copy values). `clone(u.name)` and `clone(a[i])` copy fields/elements without moving them out. User functions/classes/methods cannot be named `clone`.
- **No move out of places:** moving out of a field (`u.name`), array element (`a[i]`), or borrowed reference (`&string s`) is rejected; use `clone(...)`. Fields/elements are always reinitialized on assignment (old owning value is dropped first).
- **Heap strings and drops:** every runtime `string` owns a heap buffer. Literals and `const string` values materialize fresh owned copies when consumed; read-only uses borrow static bytes. Scope exit, loop iteration end, `break`/`continue`/`return`, and overwrite automatically free owned strings. Classes/arrays with string fields free all owned fields/elements; moved-from slots are zeroed so later drops are no-ops. Owned temporaries (nested `string.concat`, `clone`, comparisons, `io.print` arguments) are freed after their consuming operation.
- **Borrow syntax:** only function/method parameters may be references. `&T` is a read-only borrow and `&rw T` is a mutable borrow. Calls borrow explicitly: `f(&x)` / `f(&rw x)`.
- **Borrow rules:** borrows last only for the call. Multiple read-only borrows of the same place in a call are allowed; a mutable borrow must be the only borrow/move of that place in the call. `&rw x` requires a mutable (`rw`) variable, `rw` field of a writable object, or `&rw` reference parameter. Borrowing a `const` or an arbitrary expression/literal is rejected. Borrow targets may be variables, fields, or array elements (`&rw p.x`, `&rw a[i]`).
- **Borrow parameter types:** scalars, `string`, classes, and arrays. `&int[]` is a fat pointer `{element*, runtime length}` so `values.length` and bounds checks work for any caller array length. Read-only array references reject element assignment; `&rw` references permit mutation of the caller's value. Reference parameters can be forwarded (`inc(&rw x)` inside another `&rw` parameter) for non-array-slice references.
- **Methods and built-ins:** method calls implicitly borrow the receiver (read-only methods `&`, `rw` methods `&rw`). `io.print` and `string.*` borrow their string arguments (no move). User functions taking `string` by value consume/move the argument; use `&string` + `clone` to avoid a move. Builtin `clone` always borrows its argument.
- **Breaking changes from v0.6:** copying a `string` variable now requires `clone`/borrow; class methods returning a `string` field must use `clone(field)`; passing a string to a by-value parameter moves it; existing tests/`tour.my` were updated accordingly.

Benchmark re-run after ownership (v0.7.0; 2026-12-29 UTC; 2 warm-up rounds + median of 7 CPU-pinned, interleaved runs; full tables in `benchmarks/RESULTS.md`):

| Benchmark | mylang -O2 | C++ clang++ -O2 | C++ g++ -O2 | Rust opt-level=3 |
| --- | ---: | ---: | ---: | ---: |
| `sum_loop` (clang++ folds to formula) | 74.40 ms | 1.15 ms | 221.59 ms | 73.58 ms |
| `fib(40)` | 330.52 ms | 373.92 ms | 213.63 ms | 310.26 ms |
| `prime_count(1,000,000)` | 172.16 ms | 173.29 ms | 175.07 ms | 221.40 ms |
| `collatz(1,000,000)` | 238.03 ms | 193.22 ms | 270.34 ms | 199.70 ms |
| `array_sum` (10M rounds, bounded array) | 49.71 ms | 126.42 ms | 123.18 ms | 124.26 ms |

- Ownership memory check: a native loop allocating two owned strings per iteration for 1,000,000 iterations completes in ~40 ms with peak RSS ~2.0 MiB, confirming automatic drops free loop locals and nested temporaries.
- Numeric microbenchmarks show no ownership regression beyond run-to-run CPU variance. Relative to Rust, mylang is 1.01–1.19× slower on `sum_loop`, `fib`, `collatz`, and faster on `prime_count` (1.29×) and `array_sum` (2.50×). Peak RSS remains ~2.26–2.29 MiB (Rust ~2.16–2.25, C++ ~4.0 due to libstdc++); binary size mylang ~15.9 KiB; build cost mylang -O2 ~188 ms / ~90 MiB compiler RSS.

Known limitations of the Ownership Batch (to revisit later):

- No local reference variables, no returning references, and no explicit lifetime annotations; borrows only last for a call.
- No partial moves out of fields/array elements (clone required), and no per-field move tracking. Moving out of a borrowed aggregate other than `clone` is rejected.
- Loop move analysis is conservative: if an outer move-only variable is moved inside a loop, it is treated as moved after the loop even if the loop body reassigns it on every iteration.
- Array reference forwarding (`&arr` where `arr` is already `&int[]`) is rejected; pass the original array instead. Borrowing arbitrary temporaries/literals/constants is rejected.
- Copy/move classification is fixed (no user-defined `Copy`/`Clone` traits); methods cannot be named `clone`.
- Heap allocation is limited to strings; dynamic collections still wait for templates/stdlib.

### Collections Batch (v0.8, inserted before Step 3)

**Status:** Complete — 530 tests pass. Implemented in v0.8.

**Goal:** Add a dynamic, heap-backed sequence collection to the language with
the same ownership, bounds-safety, and borrow rules as the rest of mylang.

Approved rules (confirmed with the user):

- **Syntax:** `list<T>` is the dynamic list type (`vector` was rejected by the
  user in favour of `list<T>`). Create an empty list with `list<T>()`, initialize
  from an array literal with `list<T> v = [e1, e2, ...];` (empty `[]` allowed),
  or use `list<T>([e1, ...])`. Element types may be primitives, `string`,
  classes, or nested lists such as `list<list<int>>`. Class fields of list type
  and arrays of lists are not supported yet.
- **Operations:** `v.length` and `v.size()` return `int`; `v.isEmpty()` returns
  `bool`; `v[i]` reads/writes with bounds checks; `v.get(i)` returns a value
  (deep-cloning owning elements); `v.set(i, x)` replaces an element; mutating
  methods `v.push(x)`, `v.pop()` (last element, error when empty), `v.clear()`
  require a mutable `rw` list. Indexes must be `int`. Bounds failures print
  `runtime error: line N: list index out of bounds` and exit 1; popping an empty
  list prints `runtime error: line N: cannot pop from empty list` and exits 1.
- **Ownership:** a list always owns its heap buffer and is move-only even when
  elements are Copy; moves invalidate the source, `clone(v)` deep-copies the
  buffer and all owning elements, and lists free elements plus buffer on drop,
  clear, overwrite, pop hand-off, or scope exit. Moving out of `v[i]` requires
  `clone(v[i])` for owning element types. Lists work as local variables,
  parameters/returns by value (move), and `&list<T>` / `&rw list<T>` borrows.
- **Implementation:** compiler-backed (`ListType`) rather than generic
  user-code expansion because templates/generics remain postponed; LLVM layout
  is `{T* data, i32 length, i32 capacity}` with geometric growth and
  line-numbered OOM/capacity runtime errors.

Known limitations of the Collections Batch:

- No maps/sets or other collection types yet; no negative indexes or slices;
  no `remove(i)`/`insert(i, x)` methods yet.
- `v[i]`/member chains such as `nested[0].length` are not parseable because
  member access remains single-level; bind the element to a local or use
  `v.get(i)` first.
- Lists cannot be class fields, fixed-array elements, or compile-time constants.
- Compiler-backed rather than pure `.my` stdlib until generics exist.

### Standard Collections Batch (v0.9, inserted before Step 3)

**Status:** Complete — 562 tests pass. Implemented in v0.9.

**Goal:** Expand the v0.8 `list<T>` collection with associative, LIFO/FIFO, and
JS-object-style containers while preserving ownership, bounds/key safety, and
line-numbered diagnostics.

Implemented rules:

- **`map<K, V>` / `hashmap<K, V>`:** hashable keys are `string`, `int`,
  `int_64`, and `bool`; values may be any supported type (primitives, strings,
  classes, lists, other collections). Methods: `set`/`put`, `get`, `has`/
  `contains`/`containsKey`, `remove`/`delete`/`erase`, `clear`, `keys()`,
  `values()`, `length`, `size()`, `isEmpty()`. Keys are borrowed at the call
  site and cloned into the map when `string`; owning values move in. Missing-key
  `get` reports `runtime error: line N: map key not found`. Open-addressing hash
  table with linear probing, geometric growth/rehash, tombstones on remove, and
  OOM/capacity runtime errors.
- **`set<T>`:** hashable elements only; `add`/`insert` (returns bool, drops a
  duplicate owning argument), `contains`/`has` (borrowed), `remove`/`delete`
  (borrowed, returns bool), `clear`, `toList`/`values`, `length`/`size()`/
  `isEmpty()`. Literal/constructor initialization supported.
- **`stack<T>`:** LIFO with `push`, `pop`, `peek`/`top`, `clear`, `length`/
  `size()`/`isEmpty()`, literal/constructor initialization, deep clone/drop, and
  empty-peek/pop runtime errors.
- **`queue<T>`:** FIFO with `enqueue`/`push`, `dequeue`/`pop`, `peek`/`front`,
  `clear`, `length`/`size()`/`isEmpty()`, literal/constructor initialization,
  deep clone/drop, and empty-peek/dequeue runtime errors. Backed by a compacted
  contiguous buffer so iteration order in `toList`/clone stays FIFO.
- **`object<T>` (JS-style dynamic object):** string-keyed map with dot property
  read/write (`obj.name = x`, `obj.name`), bracket read/write (`obj["name"]`,
  `obj[dynamicKey]`), `length` property (property count), and methods
  `get`/`set`/`put`/`has`/`contains`/`containsKey`/`remove`/`delete`/`clear`/
  `keys`/`values`/`size`/`isEmpty`. Owning property reads return owned copies.
  Missing dot keys report `object has no property 'name'`; missing bracket keys
  report `object has no matching property`. Mutating properties requires `rw`.
- **Shared collection rules:** all collection types are owning move-only values
  with deep `clone`, automatic recursive drops, `ro`/`rw` receiver checks, and
  acceptance as locals, function/method parameters/returns, and `&`/`&rw`
  references. They remain unsupported as class fields, fixed-array elements,
  and compile-time constants; member/access chains like `o.a.b` or `m.keys()[0]`
  are not parseable yet because member/index syntax remains single-level.

Known limitations: no iteration/foreach syntax or entry iteration; queue
dequeue shifts elements; maps/sets have no deterministic ordering guarantee
(`keys`/`values` order depends on hash slots); no collection literals for map
entries; no custom hash functions.

### Collection Ergonomics Batch (v0.10, inserted before Step 3)

**Status:** Complete — 573 tests pass. Implemented in v0.10.

**Goal:** Finish the limitations noted after the Standard Collections Batch so
collections compose naturally with classes, arrays, and nested expressions.

Implemented rules:

- **Collection class fields:** classes may declare fields of any collection
  type (`list`, `map`/`hashmap`, `set`, `stack`, `queue`, `object`) with normal
  `ro`/`rw` rules. Class construction/assignment/move/clone/drop recursively
  handle collection fields; methods can access bare fields (`items.push(x)`,
  `items.length`), and external access chains through fields (`bag.items[0]`).
- **Arrays of collections/classes:** local fixed arrays may use collection or
  class element types (`list<int>[] rows = [[1], [2]];`, `map<string, int>[]`,
  `Point[]`), with array literals, ownership moves/clones/drops, and reference
  parameters (`&list<int>[]`, `&rw list<int>[]`). Existing array rules apply
  (at least one literal element for creation, bounds checks, element mutability
  requires `rw`).
- **Chained access and assignment:** member access, method calls, indexing, and
  assignment targets can be chained across variables, class fields, array/list
  elements, object properties (dot and bracket), and temporary results of calls
  (`m.keys()[0]`, `m.values()[0][0]`, `nested[0].length`, `o.items.push(7)`,
  `o.inner.value = 20`, `arr[0].x = 5`, `bag.items = [1, 2]`). Mutating a
  temporary result (`m.values()[0].push(2)`, `m.get(...).push(...)`) is a
  compile error. Lvalue chains require mutable places at every step.
- **Temporary ownership:** owning temporary receivers/results in chains are
  dropped after the operation, and owning elements read from temporary
  containers are cloned first so no dangling pointers or leaks occur.
- **Parser compatibility:** simple single-level AST nodes retain their original
  forms; chains attach an internal receiver expression. Member names may be
  keywords after `.` (needed for `.set`).

Known limitations: no iteration/foreach syntax or map/set entry iteration;
no deterministic hash order; queue dequeue shifts elements; class fields still
cannot be fixed array types; no chained calls on collection constructor
expressions directly (`list<int>([1]).length` requires a variable).

### Step 3 — Contracts (`pre`, `post`)

**Status:** Postponed at the user's request. `print` was moved to and completed in the Basics Batch.

**Goal:** Let functions state their requirements and guarantees.

Tasks:

- Add `pre` conditions checked when a function is entered.
- Add `post` conditions checked before a function returns; the syntax for referring to the return value must be approved first.
- A failed contract produces a clear failure with the function name and source line. Contracts are never silently skipped.
- Decide (with user approval) whether contracts stay enabled in optimized builds.
- Add tests for passing contracts, failing preconditions, failing postconditions, and contracts on multiple return paths.

**Done when:** valid contracts pass and violated contracts fail with clear diagnostics.

### Step 4 — Structs and arrays with bounds checks

**Status:** The array portion was moved to and completed in the Basics Batch. User-defined data is currently handled by classes (also in the Basics Batch); whether a separate `struct` keyword is still wanted will be decided before this step.

**Goal:** Add user-defined data and safe indexed collections.

Tasks:

- Add struct declarations, struct values, field access, and field mutation under the existing `ro`/`rw` rules, unless the class feature already covers the need.
- ~~Add fixed-size arrays with explicit element types and lengths.~~ Completed in the Basics Batch as `TYPE[] name = [...]`.
- Every array read and write performs a bounds check. (Done.)
- Out-of-bounds access fails clearly with a runtime error and source location; it must never read or write invalid memory. (Done.)
- No uninitialized struct fields or array elements. (Done for classes and arrays.)
- Define struct layout and array representation in LLVM. (Done for classes and arrays.)
- Add tests for nested structs/arrays, field and index mutability, initialization errors, and out-of-bounds reads and writes. (Arrays done; nested aggregates still open.)

**Done when:** structs (if added) and arrays work, and every invalid access is rejected or produces a clear runtime failure.

### Step 5 — Ownership: move first, then borrowing

**Status:** Complete for the approved scope in the **Ownership Batch** (v0.7, 502 tests). The original broader idea of local references, returned references, and explicit lifetime tracking is deferred; borrows currently cover function/method parameters and last for the call. See "Ownership Batch" above.

**Goal:** Add Rust-like memory safety at compile time without a garbage collector.

**5a — Move semantics (done):**

- ~~Every value has an owner.~~ Copy types vs move-only strings/aggregates defined.
- ~~Moving a value transfers ownership; using the old variable afterward is a compile-time error.~~ Implemented with `use of moved value`.
- ~~Moving the same value twice is a compile-time error.~~ Covered by moved-state tracking and tests.
- ~~Function argument passing and return values follow explicit ownership rules.~~ By-value move, `&`/`&rw` borrows, `clone`.
- ~~Add tests for use-after-move, double moves, moves inside branches and loops, and valid moves.~~ `tests/test_ownership.py`.

**5b — Borrowing (done for call-scoped parameter borrows):**

- ~~Add read-only and mutable borrows.~~ `&T` / `&rw T` parameters with explicit `&x` / `&rw x` call arguments.
- ~~Enforce aliasing rules: any number of read-only borrows, or exactly one mutable borrow, never both at the same time.~~ Enforced per call.
- ~~A borrowed value cannot be moved or mutated in a conflicting way.~~ Conflicts checked within a call; moved-from values are zeroed.
- ~~Track borrow lifetimes through blocks, branches, loops, and function calls.~~ Call-scoped in v0.7; local-reference/lifetime tracking is a future extension.
- ~~Borrow checking is a compile-time pass with no runtime ownership overhead.~~ Compile-time checks; drops only for owning heap strings.
- ~~Add tests for valid borrows, conflicting borrows, mutation through read-only borrows, use after the borrow ends, and returning references safely.~~ Covered except returned references, which are explicitly unsupported for now.

**Done when:** move and borrow violations fail at compile time, while valid programs compile to native code with no garbage collector. (Met for the approved scope; see known limitations.)

### Step 6 — Templates with constraints (monomorphized)

**Goal:** Write generic code once and specialize it for concrete types at compile time.

Tasks:

- Add template declarations for functions and structs; exact syntax requires approval.
- Add constraints that declare what operations a template argument must support.
- Check constraints at compile time and report clear errors when they are not met.
- Monomorphize: generate a separate specialized version for every concrete type used.
- Ensure there is no runtime type-erasure or dispatch overhead for templates unless a future feature explicitly asks for it.
- Add tests for multiple instantiations, nested templates, satisfied constraints, and rejected constraint violations.

**Done when:** constrained templates compile to specialized native code and invalid uses fail at compile time.

### Step 7 — `optional<T>` and `expected<T, E>`

**Goal:** Make missing values and fallible operations explicit and impossible to ignore accidentally.

Tasks:

- Add `optional<T>` as a first-class type representing either a value or no value.
- Add `expected<T, E>` as a first-class type representing either a success value or an error value.
- Use an appropriate LLVM representation (for example, a tagged value plus payload) with defined layout.
- Reading the value from an empty `optional` or an error `expected` must not silently produce garbage; it must be prevented by the type system where possible and otherwise fail clearly at runtime.
- Provide approved ways to inspect, branch on, propagate, and extract these values.
- Errors carried by `expected` cannot be silently discarded.
- Add tests for success, missing value, error, propagation, and invalid extraction.

**Done when:** both types work end to end and every unsafe or ignored-error path is rejected or clearly fails.

### Step 8 — `consteval`, modules, and standard library

**Status:** Partially complete. The module/import system (`import name;`, namespaced access, project `libs/` resolution, built-in `math`/`string`/`io` modules, missing-library and circular-import errors) was moved forward and completed in the Libraries Batch. Dynamic `list<T>` collections were added in the Collections Batch (v0.8), `map`/`hashmap`, `set`, `stack`, `queue`, and `object<T>` in the Standard Collections Batch (v0.9), and collection class fields, arrays of collections/classes, and chained access in the Collection Ergonomics Batch (v0.10). `consteval` and the rest of an expanded standard library remain.

**Goal:** Add compile-time function evaluation and grow the standard library.

Tasks:

- Add `consteval` declarations for functions that must be evaluated during compilation.
- Detect non-terminating or invalid compile-time evaluation and report a clear diagnostic instead of hanging or crashing silently.
- ~~Add modules with explicit imports, file resolution, and clear errors for missing modules and circular imports.~~ Completed in the Libraries Batch (functions/constants exported; imported-library classes, aliases, `from` imports, and user module re-exports remain open).
- Keep compile-time values distinct from runtime values.
- Grow the standard library beyond `math`/`string`/`io`: formatting, collections, and utilities that fit the safety model; eventually move compiler-backed modules to pure `.my` libraries when generics/ownership allow.
- Add tests for consteval success and failure, and for any new library features.

**Done when:** compile-time functions work reliably, and the standard library has tested, documented basics beyond the current `math`/`string`/`io` modules.

### Step 9 — Standalone executables and benchmarks against C++

**Status:** Mostly complete. Standalone native executables, optimization flags, linker errors, and integration tests were completed in the **Native Build Batch** (v0.5). The reproducible C++/Rust benchmark suite and the LLVM IR optimization pipeline were completed in the **Optimization Batch** (v0.6; see "Optimization Batch" above). Remaining: further runtime-check/peephole optimization, cross-compilation/static linking, and memory-heavy benchmarks once dynamic collections/ownership exist.

**Goal:** Produce real native programs with no dependency on Python or the compiler, then measure performance honestly.

Tasks:

- ~~Emit object code through LLVM and invoke a system linker to produce a standalone executable.~~ Completed in the Native Build Batch.
- ~~Ensure the generated executable runs without Python, the compiler, or project files at runtime.~~ Completed (tested with a minimal environment and no Python/venv).
- ~~Add optimization-level controls once the CLI design is approved.~~ Completed (`-O0`..`-O3`, default `-O2` for `build`).
- ~~Add clear build errors for missing linkers or unsupported targets.~~ Completed for missing linker driver, invalid optimization levels, bad outputs, and linker failures.
- ~~Write representative benchmarks implemented in both this language and equivalent C++ (and Rust), using the same algorithms, optimization levels, and measurement method.~~ Completed (`benchmarks/` suite; C++ clang++/g++ and Rust rustc columns).
- ~~Measure runtime and, where useful, memory use; report results with enough detail to reproduce them.~~ Completed: runtime, peak RSS, binary size, build time, and compiler RSS are in `benchmarks/RESULTS.md` and `results.json`.
- ~~Add integration tests that build and run standalone binaries.~~ Completed in `tests/test_native_build.py`.
- ~~Wire the LLVM IR optimization pipeline into `-O2`/`-O3` and the JIT.~~ Completed in the Optimization Batch (v0.6, `optimizer.py`; re-benchmarked).
- Remaining follow-up performance work: reduce redundant runtime checks where the optimizer cannot prove them away, close the `sum_loop` closed-form and `fib`/`collatz` gaps, and benchmark memory-heavy workloads once dynamic collections/ownership exist.

**Done when:** standalone executables run independently, benchmarks are reproducible and fairly compared, and the optimization gaps identified by the benchmarks are addressed or documented with remaining trade-offs.

## 6. Quality Gates for Every Step

Before a step is reported as done:

- All previous tests and all new tests pass with `uv run pytest`.
- The example programs still compile and run.
- Every new error path has a test that checks the failure and its line number where applicable.
- No feature silently ignores an error or falls back to an unsafe default.
- Any syntax or design decision not already approved is raised with the user before implementation.

## 7. Syntax and Design Decisions to Confirm

These are intentionally left open until their step. Each will be discussed with the user before code changes:

- **Step 2:** Resolved and implemented (see Step 2 above).
- **Basics Batch:** Resolved and implemented (see Basics Batch above). `print` formatting (`%g` floats, space-separated, newline), string rules, control-flow syntax, value-class model, array syntax/bounds behavior, numeric input, and math built-ins were all approved by the user.
- **Libraries Batch:** Resolved and implemented (see Libraries Batch above). Namespaced `import name;`, project `libs/` + built-in resolution, compiler-backed `math`/`string`/`io` modules, moving `print`/input/math to modules, and adding string `concat`/`charAt`/`substring` were all approved by the user.
- **Step 3:** Only contracts remain open: placement and syntax of `pre` and `post`, how `post` refers to the return value, and optimized-build behavior. `print` is done.
- **Step 4:** Arrays/classes are done as described in the Basics Batch. Decide whether a separate `struct` keyword is wanted and whether nested aggregates, array parameters/returns, or class fields of class/array types should be added.
- **Step 5:** Resolved and implemented for the approved scope (see Ownership Batch, and Pillars 1A–1D in v0.12–v0.16). Moves, `clone(x)`, automatic drops, `ref`/`rw ref` parameters/locals, returned references and explicit lifetimes (`ref<a> T`, `ref<self> T`), partial moves, and built-in Copy/Clone/Drop lifecycle traits are done. Full user-defined trait/interface infrastructure remains part of Pillar 2.
- **Step 6:** resolved syntax decisions documented in v0.16; implementation is split into sequential Pillar 2 sub-batches 2A–2E (TODO Pillar 2): 2A generic functions/monomorphization (completed v0.17), 2B generic classes/constructors/methods (completed v0.18), 2C interfaces/traits/constraints (completed v0.19), 2D generic methods/inference hardening (completed v0.19), 2E stdlib/collections migration (completed v0.19).
- **Step 7:** construction, inspection, propagation, and extraction syntax for `optional` and `expected`.
- **Step 8:** Module/import syntax and basic stdlib layout are resolved (see Libraries Batch). Remaining open decisions: `consteval` syntax, whether user libraries should export classes and how, aliases/`from` imports, explicit `export`/`private` visibility, and expanded standard library scope.
- **Native Build Batch:** Resolved and implemented (see Native Build Batch above). CLI (`build`/`run`/legacy shorthand), default output (`a.out`), default optimization (`-O2`, flags `-O0`..`-O3`), C/C++ output/exit-code semantics, system linker driver + `-lm` pipeline, and standalone runtime independence were approved by the user.
- **Optimization Batch:** Resolved and implemented (see Optimization Batch above). LLVM's default per-module new-pass-manager pipeline runs for `build -O0..-O3` (default `-O2`) and the JIT (`run`, O3); benchmark suite, measurement method, and results are in `benchmarks/RESULTS.md`.
- **Collections Batch:** Resolved and implemented (see Collections Batch above). The user selected `list<T>` (not `vector`) with `push`/`pop`/`get`/`set`/`clear`/`length`/`isEmpty`/`size`, literal/constructor initialization, bounds checks, move/clone/drop ownership, and `&list<T>`/`&rw list<T>` borrows; class fields and arrays of lists remain unsupported for now.
- **Standard Collections Batch:** Resolved and implemented in v0.9 (see Standard Collections Batch above). The user requested JS-object-like data and map/queue/set/stack/hashmap implementations; `map<K,V>`/`hashmap<K,V>`, `set<T>`, `stack<T>`, `queue<T>`, and `object<T>` were added with the APIs and ownership rules above.
- **Collection Ergonomics Batch:** Resolved and implemented in v0.10 (see Collection Ergonomics Batch above). At the user's request, collection class fields, arrays of collections/classes, and chained member/index access/assignment were added; mutating temporaries remains rejected.
- **Class access control (planned, user-approved direction):** per-member `public`/`private`/`protected` modifiers (e.g. `private rw int balance; public int get() { ... }`) with default `public` for backward compatibility. `private` members are accessible only inside the declaring class, `protected` in subclasses, and all remain subject to normal `ro`/`rw`/ownership/borrow rules; detailed tasks in TODO §5.1/§5.3.
- **Inheritance and polymorphism (planned, user-approved direction):** single inheritance with simple `extends` syntax and `super(...)`; C++-style value layout with no implicit object slicing (polymorphism through `&Base`/`&rw Base` references); `virtual`/`override`/`final`/`abstract` for runtime dispatch via LLVM vtable/fat-pointer; compile-time polymorphism via future generics/interfaces with constraints; ownership/drop/borrow rules preserved. See TODO §5.3.
- **Type system and syntax expansion (planned, user-requested):** keep C++/JS-style readable syntax and existing type aliases while adding low-level types/primitives: sized signed/unsigned ints (`i8`..`u64`, `usize`), `f32`/`f64` aliases, hex/binary/octal/underscore literals, bitwise/shift operators and documented overflow policy, `void` functions, raw pointers/`null`/slices/`unsafe`, structs/unions/C-style and tagged enums (inspected via C++/JS-style `switch`/`case`/`default`/`break`; no `match` or pattern matching), generics/traits/interfaces/constraints, `optional`/`expected` (cross-ref §2/§3), `type` aliases/function types/local inference, `sizeof`/`alignof`/`offsetof`/`static_assert`, C ABI type aliases/`extern "C"`, and later atomics/asm/syscalls. Detailed subtasks and priority order live in TODO §5.4.
- **Source file extension (implemented v0.14, user-approved):** **`.kav` is the only extension** (`main.kav`, `libs/stats.kav`); legacy `.my` compatibility has been removed (loader only reads `libs/<name>.kav`, CLI rejects non-`.kav` root files, `.my` libraries are ignored with missing-library errors). Examples/demo/benchmarks/docs/tests migrated to `.kav`; full suite 634 tests including `.kav` resolution and `.my` rejection. Remaining with the future JS-style module system: nested module directories and extensionless imports defaulting to `.kav` (TODO §5.1).
- **Partial moves and loop move precision (implemented v0.13, Pillar 1B):** owning class fields and literal-indexed array/list elements can be moved out (`string s = u.name;`, `string x = a[0];`, `items[0].label`), zeroing the source slot so drops/overwrites are safe; moved paths are tracked per symbol with disjoint-field/element precision, branch merges, reinitialization clearing, and path-sensitive loop/`for`-step/`break`/`continue` analysis. Partially-moved values cannot be used/moved/cloned/borrowed as a whole until moved paths are restored/reassigned; dynamic-index/object-property/bare-method-field moves still require `clone(...)`. Tests: 18 in `tests/test_partial_moves.py`, full suite 627 passing, native double-free churn check clean (TODO Pillar 1B).
- **Reference syntax (implemented v0.15/v0.16, Variant 1):** keyword style `ref int a` (read-only), `rw ref int value` (mutable) for parameters/locals, plain-lvalue initializers `ref int r = x;` / `rw ref int w = x;`, call-site auto-borrow `add(x, r)` / `inc(w)`, returned refs `ref T` / `rw ref T` with single-input/receiver lifetime elision and explicit `ref<a> T` / `ref<self> T` annotations for multiple inputs (v0.16). **Old `&T`/`&rw T`/`&x`/`&rw x` syntax removed completely (no backward compatibility)**; demo/libs/showcase/README migrated, tests in `tests/test_ref_syntax.py` and migrated local-reference tests.
- **Local references (implemented v0.12/v0.15/v0.16, Pillar 1A):** `ref T r = x;` (read-only) and `rw ref T r = x;` (mutable, target `rw` required; `ref`/`rw ref` syntax only) declare non-owning local references whose borrows are checked across lexical scopes, branches, loops, and calls; `ref` is read-only, `rw ref` writes through to a mutable target, multiple read-only/mutable rules and disjoint field/literal-element places are enforced, refs work to variables/fields/array-list elements/fixed arrays/collections/classes, refs never own targets, call forwarding via auto-borrow `get(r)` works, child reborrows (`ref T r2 = r;`, `rw ref T w2 = w;`) have scoped ancestor-aware borrow conflicts, and returned references/lifetimes are implemented in v0.16 (TODO Pillar 1A/1C).
- **Returned references and lifetimes (implemented v0.16, Pillar 1C):** functions/methods can return `ref T` / `rw ref T` (pointers/fat array-reference structs with no runtime lifetime cost); single reference input/receiver lifetime elides, explicit `ref<a> T` / `ref<self> T` ties multiple inputs; typechecker rejects dangling returns (locals, local fields/elements, temporaries/literals, wrong input lifetime, read-only place as `rw ref`, temporary receivers); returned-reference local bindings extend caller borrows and block conflicting mutation/moves until scope exit; direct reads auto-deref; cross-module libraries, branches/loops, methods/chains, array/list elements, and reborrowed local refs tested in `tests/test_returned_references.py` (15 tests).
- **Generics/interface syntax (approved v0.16 planning, implementation split into Pillar 2A–2E):** bracket-style generic declarations consistent with `list<T>`/`map<K,V>` — classes `class Box<T>`, functions `T identity<T>(T value)`, methods `U convert<U>(U extra)`; multiple params `Pair<K, V>`. Explicit type arguments `identity<int>(5)`/`Box<int>(5)` plus inference `identity(5)`/`Box(5)` when unambiguous (explicit overrides inference). Constraints use a `where` clause after parameters before `{`, e.g. `T combine<T>(T a, T b) where T: Copy, Ordered { ... }` and `class Cache<K, V> where K: Equatable, V: Clone { ... }`. Custom traits use `interface Printable { int show(); }` with body-less signatures and existing `implements` syntax (`class Box<T> implements Printable where T: Clone`). Built-in capabilities start with `Copy`, `Clone`, `Drop`, plus proposed `Equatable`, `Ordered`, `Numeric`, `Printable` and user-defined interfaces. Implementation uses monomorphized static dispatch (specialized LLVM code per concrete type combination, deduplicated, recursive/cyclic instantiations rejected, no runtime erasure). Sequential sub-batches (see TODO Pillar 2): 2A generic functions + monomorphization core (implemented v0.17: explicit/inferred type arguments, multiple parameters, per-instantiation ownership/lifetimes, cross-module generics, deterministic mangled LLVM functions, dedup and cycle diagnostics), 2B generic classes/constructors/methods (implemented v0.18: `class Box<T>`, nested generic types, explicit/inferred constructors, monomorphized LLVM class/method layouts, per-instantiation lifecycle traits and ownership, cross-module classes, dedup and cycle diagnostics), 2C interfaces/traits/constraints (implemented v0.19: structural interfaces, `where` constraints/capabilities, symbolic body checks, static dispatch), 2D generic methods/inference hardening (implemented v0.19: generic methods on generic/non-generic classes, expected-context inference, shadow/cycle diagnostics, dedup), 2E stdlib/collections migration (implemented v0.19: pure-Kavon generic `collections` module over runtime collection intrinsics, intrinsic boundary documented).
- **Lifecycle traits Copy/Clone/Drop (implemented v0.16, Pillar 1D built-in markers):** `class X implements Copy, Clone, Drop` provides built-in trait markers with validation and dispatch while full generic traits/interfaces remain Pillar 2. `Copy` allows only all-Copy fields and excludes Drop/custom clone; `Clone` derives structural deep clone or dispatches a read-only zero-parameter `X clone()` hook (nested fields/collections too); `Drop` makes classes move-only resources with optional `void drop()`/`rw void drop()` hooks run exactly once via hidden live flags before field drops, rejects direct `.drop()`, and requires `Clone` for cloning. Added `void` functions/methods with `return;`. Tests in `tests/test_lifecycle_traits.py` (15 tests), LLVM verified, native `MALLOC_CHECK_=3` clean.
- **World-class diagnostics (planned, user-requested):** every compiler diagnostic should explain what is wrong, why (rule/ownership/borrow/type context with spans), and how to fix it with concrete code suggestions/quick fixes (Rust-like or better). Include error codes/catalog, `kavon explain`, notes/help/source snippets, move/borrow traces, did-you-mean suggestions, multi-error recovery where safe, rich runtime source locations, JSON diagnostics for tooling, and diagnostic parity in the future self-hosted compiler. Detailed checklist lives in TODO §7.0.
- **Modern JS-style ergonomics with static types (planned, user-requested):** keep C++-style classes/types and Rust-like safety, but add typed JS conveniences: C++-style classes with bare fields plus optional `this.x`/`this->x`; typed arrow functions/closures with borrow/move capture rules and `fn(T...) -> R` function types; typed `async`/`await` (`Future<T>`/`Task<T>`, runtime model TBD); typed JS-style object literals/destructuring/spread/defaults; typed `get`/`set` accessors with `ro`/`rw` enforcement; template literals with statically typed interpolation and multiline strings; JS-style `try`/`catch`/`finally`/`throw` (error model to decide alongside `optional`/`expected`, drop-safe unwinding); enhanced casts/typecasting; extra control flow (`switch/case`, `do...while`, `for-of`/iterators, labels, ternary, optional chaining if safe); standard-library modules for algorithms/data structures/strings/IO implemented via generics. No dynamic JS coercion/prototype magic/`eval`, no `match`/pattern matching. Detailed tasks live in TODO §5.5.
- **Step 9:** Remaining open decisions: further runtime-check/peephole optimizations, benchmark suite expansion (larger real-world and memory-heavy workloads), cross-compilation/target flags, static linking support, and further CLI build options.

## 8. Working Agreement

- Follow the roadmap one step at a time.
- Explain each step simply, in Roman Urdu.
- Run all tests before declaring a step complete.
- Do not change syntax or design rules without asking the user first.
- Treat the v0.1 compiler and example as the source of truth for existing behavior.
