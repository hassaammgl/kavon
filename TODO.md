# TODO — Remaining Work

> Status: **Kavon v0.11.0** — 574 tests passing. Plan and approved decisions live in
> [`PLAN.md`](PLAN.md); benchmark details live in [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md).
>
> Legend: `[ ]` pending, `[~]` partially done, `[x]` done, **Decision** = ask the user and get
> approval before changing syntax, semantics, or a design rule.

## 0. Working rules for every task

- [ ] Confirm any new syntax/design rule with the user first (**Decision**).
- [ ] Add tests for success, failure, and line-numbered diagnostics before declaring the task done.
- [ ] Run the full suite: `uv run pytest`.
- [ ] Run `uv run python benchmarks/run_benchmarks.py` after performance-sensitive changes.
- [ ] Update `README.md`, `PLAN.md`, `TODO.md`, and `benchmarks/` docs/results together.
- [ ] Explain completed work simply in Roman Urdu.

---

## 1. Contracts (`pre`, `post`) — Step 3, postponed

### 1.1 Design and syntax (**Decision**)

- [ ] Decide where contracts are written:
  - [ ] after parameter list before `{`? (e.g. `int f(int x) pre (x > 0) { ... }`)
  - [ ] inside the function body at the top/bottom?
  - [ ] both allowed?
- [ ] Decide multiple `pre` and `post` clauses (all must hold) and their separator syntax.
- [ ] Decide how `post` refers to the return value (`return`, `result`, named binding, etc.).
- [ ] Decide whether `post` can refer to the input parameter values and old state.
- [ ] Decide whether contracts work on class methods (`ro` and `rw`), constructors, and library functions.
- [ ] Decide optimized-build behavior: always enabled by default? optional `--no-contracts` flag? release-mode policy?
- [ ] Decide runtime failure behavior: line-numbered `runtime error: ...` + exit 1 vs trap. Prefer the existing line-numbered error mechanism for clear diagnostics.

### 1.2 Parser and AST

- [ ] Add `Contract`/`Pre`/`Post` AST nodes with source lines.
- [ ] Parse contracts on top-level functions and class methods.
- [ ] Reject contracts in unsupported places with clear line-numbered syntax errors.
- [ ] Parser tests for syntax, multiple clauses, missing parentheses, malformed post-return reference.

### 1.3 Type checker and ownership

- [ ] Each contract condition must have type `bool` (strict bool rules).
- [ ] Contract scope: function parameters + return-value binding only; no arbitrary globals unless approved.
- [ ] Conditions are **borrow-read contexts**: strings/classes/arrays in conditions must not move.
- [ ] `post` conditions with `&rw` parameters and moved parameters follow ownership rules.
- [ ] Reject assignments/moving of the return-value binding.
- [ ] Constant conditions can be compile-time checked/folded where safe.
- [ ] Tests for type errors, non-bool conditions, moves inside contracts, borrow conflicts.

### 1.4 Codegen

- [ ] Evaluate `pre` conditions at function entry before the body; failure prints function name + line and exits 1.
- [ ] Evaluate the return expression **once**, then evaluate all `post` conditions before returning the value. Do not re-evaluate side effects.
- [ ] Cover every `return` path, including returns inside `if`, loops, methods, and nested blocks.
- [ ] Preserve drops/cleanup correctly on contract-failure paths (process exits; no double frees).
- [ ] Add optional runtime helper for contract failure with line/function text (avoid duplicating trap-only behavior).
- [ ] Verify `-O0`, `-O2`, `-O3` all keep contracts working; test with JIT `run` and native `build`.

### 1.5 Tests and docs

- [ ] Passing pre/post.
- [ ] Failing pre (check line + message + exit code 1).
- [ ] Failing post on each return path.
- [ ] Post referencing parameters and return value; strings/arrays/classes borrowed in contracts.
- [ ] Library function contract failure reports `libs/file.my: line N: ...` in CLI/native.
- [ ] Class method contracts on read-only and `rw` methods.
- [ ] `README.md` contracts section + examples; `PLAN.md` Step 3 marked complete.

---

## 2. `optional<T>` and `expected<T, E>` — Step 7

### 2.1 Design and API (**Decision**)

- [ ] Decide type syntax: `optional<int>`, `expected<int, string>` (generic brackets) vs other.
- [ ] Decide constructors and literals: `some(x)` / `none`? `ok(x)` / `err(e)`? `optional<T>(x)`?
- [ ] Decide inspection/extraction style:
  - [ ] methods (`is_some`, `is_none`, `unwrap`, `unwrap_or`, `value`, `error`)
  - [ ] pattern matching (bigger feature)
  - [ ] propagation operator (`?` / `try`) or explicit `if` only
- [ ] Decide error-silence rules: discarding an `expected`/`optional` as an ExprStmt must be a compile error or require explicit ignore (the design rule says errors cannot be silently ignored).
- [ ] Decide conversions between `optional<T>`/`expected<T, E>` and `io.input_*` (e.g. parse failures returning `expected` instead of aborting) — may be follow-up.

### 2.2 Types, ownership, and LLVM representation

- [ ] Add compiler-backed generic types `Optional<T>` and `Expected<T, E>` (or user-visible syntax mapping).
- [ ] Decide Copy/move classification:
  - [ ] `optional<int>` Copy; `optional<string>` move-only.
  - [ ] `expected<int, string>` move-only because of string payload; general rule derived from payload types.
- [ ] LLVM layout: tag + payload storage (payload fields for expected); alignment/size.
- [ ] Drop logic: free string payload only when tag says present/success/error as appropriate.
- [ ] Move logic: transfer payload, zero source tag/payload to avoid double free.
- [ ] Clone logic: deep-clone payload(s).
- [ ] Constructors build tagged values; extraction reads payload safely.
- [ ] Borrowing: builtins/methods borrow receiver and payloads; no move from borrowed optionals.
- [ ] Tests for size/layout invariants (LLVM verify), copy/move/drop on primitive and string payloads.

### 2.3 API operations and tests

- [ ] Construct present/absent and success/error values.
- [ ] Branch/inspect safely.
- [ ] Extract with clear runtime failure on empty/error (never garbage); if possible compile-time flow tracking is a future enhancement.
- [ ] `unwrap_or`, `value_or`, error access, propagation if approved.
- [ ] Reject silent discard per approved rule; reject invalid extraction/misuse at compile time where possible.
- [ ] Works in `const`? (probably no function calls; literals only if approved).
- [ ] Library/module API for `optional`/`expected` (e.g. `string.parseInt` returning `expected<int, string>`) as follow-up.
- [ ] Tests: Copy/move/clone/drop, strings inside optional/expected, nested structures, borrow conflicts, line-numbered runtime messages.
- [ ] Docs + examples.

---

## 3. Templates / generics with constraints — Step 6

### 3.1 Design and syntax (**Decision**)

- [ ] Decide generic declaration syntax (C++-style `template<...>` vs Rust/Java-style type parameters vs JS-like).
- [ ] Decide constraint syntax (interfaces/traits/concepts-like) and which operations can be constrained:
  - [ ] numeric operators, comparison, Copy/Clone, Drop, borrow-compatible calls, methods.
- [ ] Decide how type arguments are supplied: explicit `f<int>(x)` vs inferred from arguments vs both.
- [ ] Decide whether generic classes/structs and generic library functions/classes are in scope together.
- [ ] Decide instantiation diagnostics: show generic definition line + instantiation site.

### 3.2 Parser and AST

- [ ] Generic function declarations, generic class declarations, type-parameter references in types.
- [ ] Constraint clauses, explicit type-argument lists in expressions/types, inference where approved.
- [ ] Monomorphized instantiation table/AST per concrete type.

### 3.3 Type checker

- [ ] Generic parameter environments; resolve type parameters in fields, params, returns, locals.
- [ ] Constraint checking for every operation used in a generic body; clear missing-constraint errors.
- [ ] Instantiate per concrete type combination; catch recursion/instantiation cycles; deduplicate instances.
- [ ] Ownership/Copy/move/borrow/clone rules instantiated for each concrete type.
- [ ] Generic methods and generic class methods if approved.
- [ ] Tests: generic functions, classes, nested generic instantiations, constraints satisfied/violated, duplicate instantiations, recursion, ownership inside generics.

### 3.4 Codegen

- [ ] Generate specialized LLVM functions/classes with mangled unique names per concrete type.
- [ ] Correct aggregate layout, field access, drop/clone functions per instantiation.
- [ ] No runtime type-erasure/dispatch overhead.
- [ ] Verify native `-O2/-O3` builds and IR validity.

### 3.5 Pure `.my` standard library migration

- [ ] Replace compiler-backed math/string helpers with generic `.my` stdlib where language features allow.
- [ ] Keep only true intrinsics (e.g. LLVM sqrt/libm calls, C I/O) in a small internal layer.
- [ ] Preserve existing API names (`math.abs`, `string.concat`, etc.) and tests.
- [ ] Benchmark before/after migration.

---

## 4. Ownership / borrowing completion — Step 5 leftovers

### 4.1 Local references and returned references (**Decision**)

- [ ] Decide syntax for local references (`&T r = &x;` vs other) and reassignment rules.
- [ ] Decide lifetime rules: lexical/NLL-style, lifetime annotations/elision, borrows in structs/classes.
- [ ] Decide whether functions can return `&T` / `&rw T` and how callers constrain lifetimes.
- [ ] Implement borrow checker across blocks/branches/loops/calls and return sites.
- [ ] Error messages for dangling returns, use after borrow, conflicting borrows through branches.
- [ ] Tests for valid/invalid lifetimes, loop borrows, conditional borrows, references in classes/arrays.

### 4.2 Partial moves and ownership precision

- [ ] Decide whether partial moves out of class fields / array elements should be allowed.
- [ ] If yes: track per-field/per-element moved state, drops of partially moved aggregates, clone/drop of remaining fields.
- [ ] If no: document clone-only rule clearly.
- [ ] Refine loop move analysis: currently an outer value moved inside a loop is treated as moved after the loop even if reinitialized each iteration; track net effects precisely.
- [ ] Handle conditional moves in loops/break/continue with path-sensitive merge.

### 4.3 User-defined Copy/Clone/Drop

- [ ] Decide trait/interface syntax for `Copy`, `Clone`, `Drop`.
- [ ] Auto-derive rules for classes/arrays; allow custom `clone()`/drop behavior with safety restrictions.
- [ ] Reserve/release `clone` method naming policy (currently builtin `clone(x)` only).
- [ ] Tests for custom resources, double-free prevention, panic-free drop behavior.

### 4.4 Borrowing polish

- [ ] Allow forwarding array slice references (`&arr` where `arr: &int[]`) if safe.
- [ ] Allow borrowing temporaries/fields/index chains beyond current restrictions if approved; define temporary lifetimes.
- [ ] Decide whether references may be stored in class fields/arrays (likely later with lifetimes).
- [ ] Audit borrow handling in all builtins/methods; add error tests for edge combinations.
- [ ] Run sanitizers/valgrind/fuzz tests on generated native binaries for memory errors.

---

## 5. Modules, libraries, and standard library expansion — Step 8 follow-ups

### 5.1 Module system improvements (JS-style import/export — syntax approved)

**Approved direction (user, v0.10 planning):** JS-style, explicit, and predictable
named import/export. No implicit/automatic exports and no `default` export; only
explicitly listed names are visible to importers. Existing `import name;`
namespace imports stay supported for backward compatibility.

- [ ] **Export syntax (JS-style named exports):**
  - [ ] `export function add(int a, int b) { ... }`
  - [ ] `export const int LIMIT = 10;`
  - [ ] `export class Point { ... }` (exported classes usable as `Point` via named import or `mod.Point` via namespace import)
  - [ ] Reject `export` in unsupported places with line-numbered errors; duplicate export names are compile errors.
- [ ] **Import syntax (JS-style named imports + `from` + `as`):**
  - [ ] `import { add, Point } from "utils/math";`
  - [ ] `import { add as plus, Point as P } from "utils/math";`
  - [ ] `import { add } from "./module";` project-relative files (multi-file programs, not only `libs/`), plus `libs/` resolution and built-in modules.
  - [ ] Optional namespace form `import * as math from "math";` (and/or keep legacy `import math;`) for explicit qualified access.
  - [ ] No `default` exports; unexported names are private to their module; importing a missing/unexported name gives a clear line-numbered error.
- [ ] **Export classes:** qualified/canonical class identities across modules, constructors, methods, fields, collection fields, reference parameters, `clone`, drop/move, and returned/parameterized class types. Imported classes from different modules with the same name must not collide.
- [ ] **Resolution and predictability:** deterministic module paths (no implicit search paths beyond project root + `libs/` + built-ins), deduplicated diamond imports load once, circular imports rejected, module declarations/constant order deterministic, and module-level const dependencies checked.
- [ ] **Nested paths and multi-file projects:** nested directories (e.g. `src/math/vector.my`, `libs/utils/math.my`), extension handling (`.my` optional/default), and CLI/project entry point deciding the project root.
- [ ] **Tests:** named exports/imports, `as` aliases, namespace alias, exported classes/constructors/methods/collections, unexported access rejection, missing export/module errors, nested paths, diamond/circular imports, duplicate exports, root-relative vs `libs/`, all diagnostics with file + line numbers; update existing library tests/docs.

### 5.2 Standard library

- [ ] `io.input_line() -> string` (owned heap string; EOF/invalid handling; no silent ignore).
- [ ] **File I/O library** (built-in module, e.g. `fs`/`file` — exact module name **Decision**; requested for next batch):
  - [ ] Design error behavior (no silently ignored errors): Decide `expected<T, string>` return vs line-numbered runtime abort vs explicit status; likely runtime line-numbered errors until `expected` exists, with documented failure cases.
  - [ ] `readFile(path) -> string` (owned heap string, binary-safe bytes/NUL handling, missing/unreadable file errors with line numbers).
  - [ ] `writeFile(path, content) -> bool/int` (create/truncate, overwrite semantics, partial-write handling, permission errors, no silent ignore).
  - [ ] `appendFile(path, content)` (create if absent, append semantics, errors).
  - [ ] `exists(path) -> bool`, `isFile(path) -> bool`, `isDir(path) -> bool`, `remove(path) -> bool`, `rename(old, new) -> bool`, `createDir(path) -> bool`, `listDir(path) -> list<string>` (decide ordering predictable/sorted and path separator rules).
  - [ ] `fileSize(path) -> int_64` / `seek`/`tell`? Decide streaming handle type (`file`/`File` owning handle with `open`/`read`/`write`/`flush`/`close`, drop closes automatically) as a follow-up/subtask; no GC, explicit handle lifetime and move-only ownership.
  - [ ] Owned string arguments/returns follow `&string`/move rules; paths are UTF-8 bytes; tests for missing files, permissions, binary/NUL bytes, empty files, large-ish files, cleanup/drop, and CLI/native binaries.
- [ ] Standard file/path helpers (`path.join`, `path.basename`, `path.dirname`, `path.extension`) after core file I/O.
- [ ] String/number conversions: `int -> string`, `float -> string`, parse with `expected<T, string>` once Step 7 exists.
- [ ] String helpers: startsWith/endsWith/contains/indexOf/trim/split/join (define byte vs Unicode semantics; likely UTF-8 byte-based first).
- [ ] Unicode-aware string character operations (if desired; currently byte-based).
- [ ] Math expansion: constants, rounding, hyperbolic/log/exp, random? (decide scope; keep deterministic core).
- [x] Dynamic collections after generics/ownership: `list<T>` with push/pop/get/set/clear/length/isEmpty/size, literal/constructor initialization, bounds checks, capacity growth, deep clone/drop, move semantics, nested lists, class/string elements, and `&list<T>` / `&rw list<T>` borrow interactions (completed in v0.8; compiler-backed since generics remain open).
- [x] Hashing/maps/sets: compiler-backed `map<K,V>`/`hashmap<K,V>` (open-addressing hash table with string/int/int_64/bool keys, growth/rehash, remove, keys/values), `set<T>`, `stack<T>`, `queue<T>`, and JS-style `object<T>` with dot/bracket access were implemented in v0.9; no GC, heap memory dropped/cloned with ownership, line-numbered OOM/missing-key/empty-pop errors. Collection class fields, fixed arrays of collections/classes, and chained member/index access/assignment (`m.keys()[0]`, `nested[0].length`, `bag.items.push(1)`, `arr[0].x = 5`) were completed in v0.10. Chronological iteration helpers (entries/find-by-predicate) remain future work.
- [ ] Formatting/printing helpers beyond `%g` default (precision/hex/bool/struct printing; user-defined formatting if approved).
- [ ] Convert compiler-backed stdlib to `.my` source once feasible; document which functions are intrinsics.
- [ ] Standard library documentation and examples; test all error paths and memory cleanup.

---

## 6. `consteval` and compile-time evaluation — Step 8

### 6.1 Design (**Decision**)

- [ ] Syntax: `consteval` function modifier vs other; allowed types/operations inside.
- [ ] Allowed constructs: arithmetic, loops, conditionals, recursion, consteval calls, string/array operations, builtins? (no I/O).
- [ ] Evaluation limits: step/time/recursion/depth caps; deterministic failure on limit.
- [ ] Where consteval results are allowed (const initializers, array sizes? fixed-size array sizes currently literal-only, compile-time branches?).
- [ ] Error behavior: compile-time traps/division by zero/out-of-range become clear `CompileError`s with line numbers.

### 6.2 Implementation

- [ ] Const evaluator/interpreter for checked AST or isolated LLVM JIT sandbox.
- [ ] Cache evaluated results; integrate with `const` variable evaluation.
- [ ] Enforce no runtime variables/side effects in consteval; pure inputs only.
- [ ] Prevent infinite loops and excessive memory/time; report clear diagnostics.
- [ ] Tests for consteval arithmetic, loops, recursion (fib/factorial), string building, failure cases (div zero, depth/step limit, non-const arg), use in allowed contexts.
- [ ] Docs + PLAN updates.

---

## 7. Compiler architecture, diagnostics, and testing

- [ ] Split large `typechecker.py` and `codegen.py` into focused modules:
  - [ ] ownership/borrow analysis pass, type checker core, built-in module checkers
  - [ ] LLVM codegen core, ownership/drop/clone lowering, class/array/string codegen, builtin lowering
- [ ] Introduce a clearer checked-IR boundary between type checker and codegen if it simplifies later features.
- [ ] Add column numbers to diagnostics (and file names for root errors?) while preserving existing line-number API/tests or updating them deliberately.
- [ ] Improve error messages: suggestions (`use clone(x)`, `did you mean ...`), notes, multi-line spans, context lines.
- [ ] Add error-code catalog and tests for every diagnostic.
- [ ] Add fuzz/differential tests for lexer/parser/typechecker; property tests for ownership/borrow soundness.
- [ ] Memory-safety test runs under ASAN/valgrind/glibc checks for native binaries (strings, arrays, classes, optional/expected, collections).
- [ ] Ensure compiler itself fails gracefully on malformed UTF-8/input files, huge files, deep nesting (recursion limits).
- [ ] Coverage reporting and CI for tests + benchmarks (separate job/manual).

---

## 8. Performance and benchmarks — Step 9 leftovers

### 8.1 Close benchmark gaps

- [ ] `sum_loop`: clang++ -O2 folds to closed form (~1 ms) while mylang stays ~74 ms; inspect optimized IR and pass pipeline (IndVarSimplify/LoopIdiom/etc.) to see why; try safe pipeline additions. Do not break overflow/wrapping semantics.
- [ ] `collatz`: mylang ~1.2× slower than clang++/Rust; inspect `% 2`/`/ 2` guards, branch layout, loop rotation, check elimination; optimize only provably safe guards.
- [ ] `fib`: g++ ~1.55× faster than mylang; inspect inlining/recursion/tail-call opportunities; test attribute/pipeline options.
- [ ] Validate the surprisingly fast `array_sum` result (mylang faster than C++/Rust); inspect generated assembly/IR, ensure no benchmark bug, maybe add fair C++ variants (vectorization/`-march=native`).
- [ ] Measure `-O2` vs `-O3`, add/consider `-Os`/LTO/target-cpu flags only after approval.

### 8.2 Benchmark suite expansion

- [ ] Add memory-heavy/string benchmarks using owned strings and eventual dynamic collections; include C++/Rust equivalents with fair semantics.
- [ ] Add more representative benchmarks: sorting, hashing, string processing, matrix/numeric kernel, parser-like workload, file/console I/O.
- [ ] Add statistical rigor: more runs/confidence intervals, optional `hyperfine`, repeated sessions, noise reporting.
- [ ] Include ownership/string churn (1M nested concat) in official harness with C++/Rust columns (choose fair non-SSO workload).
- [ ] Track compiler build time and compiler peak RSS across changes; alert on regressions.
- [ ] Document current results and limitations in `benchmarks/RESULTS.md` + `PLAN.md`.

### 8.3 Compiler speed

- [ ] Reduce Python/llvmlite startup and compile time (currently ~188 ms / ~90 MiB compiler RSS on microbenchmarks); profile lexer/parser/typechecker/codegen.
- [ ] Avoid re-parsing/re-checking built-in stdlib each compile (precompiled module cache when stdlib becomes `.my`).
- [ ] Optimize large-module import loading and codegen for bigger programs.

---

## 9. Native build, linker, and platform support

### 9.0 System access, C FFI, inline assembly, and native memory (requested for next batch)

- [ ] **Extern C function declarations (C/C++ library interop):**
  - [ ] Design syntax (**Decision**): e.g. `extern "C" int puts(&string s);` / `extern "C" int abs(int x);` with mylang parameter/return type mappings to C ABI (scalars, `string` as `const char*` vs owned `string` rules, pointers/raw handles).
  - [ ] Parse `extern "C"` declarations at top level, validate supported C ABI types, mangle-free symbol names, and emit LLVM `declare` with correct signatures (`printf` format-string safety: user strings must never become format strings).
  - [ ] Ownership/borrow rules for extern arguments: decide whether `&string` maps to `const char*`/`char*`, and forbid moving owned strings into C without explicit contract; document lifetime guarantees.
  - [ ] Support variadic C functions only if a safe typed wrapper/approved rule exists (initial default: reject variadic extern declarations).
  - [ ] Link custom C/C++ objects and shared/static libraries: CLI flags `-l<name>`, `-L<dir>`, `--link <flag>`/`--lib <name>`, object files `.o`/`.a`/`.so`; validate missing libs at build time; keep JIT `run` behavior clear (JIT cannot dynamically link arbitrary libs or emits clear error; AOT `build` links them).
  - [ ] C++ interop notes: compile/link C++ objects with `extern "C"` wrappers; decide whether direct C++ name mangling / `std::` interop is out of scope (document wrapper requirement).
  - [ ] Test extern declarations for libc/libm (e.g. `abs`, `puts`/`printf` wrapper, `strlen`), custom C object compiled during test, `-lm`/`--lib`, wrong argument types/arity diagnostics, missing library error, ownership around strings/pointers, native binary runs standalone.
- [ ] **Inline assembly / direct machine access (**Decision** on syntax/safety):**
  - [ ] Decide syntax (`asm("...")` expression/statement vs `asm { ... }` block), supported targets (x86-64 Linux first), operand constraints/register clobbers, return values, and whether it is statement-only or expression.
  - [ ] Define safety boundary: inline asm is unsafe/trusted like C++ `asm`; document that memory/ownership guarantees do not cover raw asm mutations; require explicit opt-in marker or keep restricted.
  - [ ] Codegen valid LLVM inline asm with clobbers/constraints and tests for simple register ops, syscall numbers, volatile/memory clobber behavior under `-O0`/`-O2`/`-O3`.
- [ ] **Native memory and system access (low-level module/intrinsics):**
  - [ ] Decide raw pointer type (`void*`/`int_64` address or dedicated `ptr`/`raw<T>` type) and `null` semantics; keep safe `string`/collection ownership separate from raw pointers.
  - [ ] Intrinsics/built-in `native`/`sys` module (**name Decision**): `alloc(size) -> ptr`/`free(ptr)`, `realloc`, `memcpy`/`memmove`/`memset` (raw pointer/bytes semantics), `ptrToInt`/`intToPtr`, `load`/`store` typed access if approved.
  - [ ] System access: `syscall(number, ...) -> int_64` for Linux x86-64 (or wrapper functions), environment variables (`getEnv`), process exit/args, clock/time; decide which are builtins vs extern C declarations.
  - [ ] OOM/null checks and line-numbered runtime errors; no UB from untrusted sizes where checkable; tests with `ptr`, allocation/free loops, memcpy, load/store, syscall/write, invalid pointer behavior documented as unsafe.
- [ ] **Security/safety documentation:** mark C FFI, inline asm, raw pointers, and syscalls as unsafe/trusted escape hatches; memory-safety tests under sanitizers/valgrind for safe features remain mandatory.

- [ ] Cross-compilation/target flags (`--target`), target CPU/feature selection (e.g. `-march=native`) — **Decision** on CLI.
- [ ] Static linking option (e.g. `--static`) and libc/libm linkage variants; document requirements.
- [ ] Windows/macOS linker support (currently Linux/ELF + clang/cc/gcc tested); clear errors for unsupported targets.
- [ ] Debug info (`-g`), strip symbols (`-s`/`--strip`), emit LLVM IR/assembly flags, keep-object option — **Decision** on CLI flags.
- [ ] Build reproducibility, linker warnings as errors policy, deterministic outputs.
- [ ] Packaging/distribution: `uv tool install`/pip package, release binaries, version command, install docs.
- [ ] CI matrix (Linux x86-64 at least), artifact tests that run built binaries in clean environments.
- [ ] Security review of generated runtime calls (printf format strings are compiler-generated; ensure user strings never become format strings; input parsing bounds; OOM handling).

---

## 10. Tooling and ecosystem

- [ ] Formatter (`mylang fmt`) and style rules.
- [ ] Linter (`mylang lint`) with ownership/mutability hints.
- [ ] Language server (LSP): diagnostics, go-to-definition, completion, hover types, rename.
- [ ] Debugger integration / source-level debugging; runtime stack traces with lines.
- [ ] Tree-sitter grammar + editor syntax highlighting (VS Code, Neovim, etc.).
- [ ] Package/project manifest for multi-file applications and third-party libraries (once modules mature).
- [ ] REPL or notebook-style evaluator.
- [ ] Documentation generator and tutorial series; more example programs (especially ownership/borrowing, libraries, native builds).
- [ ] Release process, changelog, RFC/decision log for syntax changes.

---

## 11. Test and documentation debt to keep clean

- [ ] Original user-supplied `example.my` was never provided; current `example.my` is a reconstructed v0.1-style example. Replace/verify if the original is supplied.
- [ ] Keep `showcase.my`, `tour.my`, `basics.my`, and library examples updated with every syntax/ownership change.
- [ ] Add `showcase.my` to automated example tests when convenient (currently verified manually).
- [ ] Add ownership/string churn to official benchmark suite (currently covered by a pytest memory bound + manual measurement).
- [ ] Keep test count and feature lists in `PLAN.md`, `README.md`, `TODO.md` synchronized.
- [ ] Update `PLAN.md` Step 9 and Section 7 decisions as features land.

---

## 12. Suggested implementation order

1. **Contracts (`pre`/`post`)** — closes Step 3 and makes invariants testable before generics/collections.
2. **`optional<T>` / `expected<T, E>`** — needed for safe parsing/collections/error handling.
3. **Templates/generics + constraints** — unlocks pure `.my` stdlib and generic collections.
4. **Ownership leftovers** (local references/returned refs/lifetimes, partial moves, custom Copy/Clone/Drop) — can be parallel with 1–2 after syntax approval, but needed before complex APIs.
5. **Dynamic collections + stdlib expansion** — `list<T>` completed in v0.8; `map`/`hashmap`, `set`, `stack`, `queue`, and `object<T>` in v0.9; collection class fields, arrays of collections, and chained access in v0.10; remaining: file I/O `fs` module, strings, `io.input_line`, conversions, iteration helpers, maps/sets iteration.
6. **Systems batch (requested next):** JS-style explicit multi-file `export`/`import { ... } from "..."`/`as` modules + exported classes, file I/O library, extern C declarations, linking system/C/C++ libraries, inline assembly, native memory and syscall/system access.
7. **`consteval`** — compile-time evaluation on top of stable expressions/types.
8. **Performance follow-ups + expanded benchmark suite** (closed-form loop, collatz/fib gaps, memory-heavy benchmarks).
9. **Cross-platform builds, tooling, docs, CI**.
