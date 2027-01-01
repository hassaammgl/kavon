# TODO — Remaining Work

> Status: **Kavon v0.22.0** — 749 tests passing. Plan and approved decisions live in
> [`PLAN.md`](PLAN.md); benchmark details live in [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md).
>
> Legend: `[ ]` pending, `[~]` partially done, `[x]` done, **Decision** = ask the user and get
> approval before changing syntax, semantics, or a design rule.

## Top Priority (review-aligned roadmap — updated 2026-12-30)

> Based on the external review of Kavon v0.11 and the user's decision to follow
> its pillar order. **No code changes are made here; this is the priority plan.**
> Four core pillars first: **ownership, generics, collections, error handling**.
> Systems capabilities and performance validation follow. The earlier systems
> top-3 (file I/O, text input/conversions, `extern "C"`/system libs) remain
> **high priority** but sit in §5 Systems batch after the four pillars, as
> recommended by the review. See detailed subtasks in §3, §4, §5.1, §5.2,
> §5.2.1, §9.0, and §12.

### Immediate Top Priority — `.kav` extension migration (completed v0.14)
- [x] **`.kav` is the only source/module extension:**
  - [x] Loader resolves only `libs/<name>.kav`; legacy `.my` library fallback removed. CLI `run`/`build` require root source `.kav` extension with clear error otherwise; legacy `.my` files are rejected/ignored.
  - [x] Examples/demo/benchmarks/docs/tests renamed/updated to `.kav` (`basics.kav`, `example.kav`, `showcase.kav`, `tour.kav`, `demo/main.kav`, `demo/libs/*.kav`, `benchmarks/*.kav`); tests verify `.kav` resolution, `.my` library ignored, and `.my` root rejected (656 tests passing).
  - [ ] Remaining with JS-style module system (§5.1): nested module directories default `.kav`, extensionless imports default `.kav`, explicit extension handling/conflict rules; add tests when that syntax lands.

### Pillar 1 — Complete memory safety (highest priority, split into small sub-batches)

> Do **not** implement Pillar 1 all at once. Each sub-batch below must be
> designed, implemented, tested, and documented separately before starting the
> next. Existing call-scoped borrows/drops moves are the baseline.

#### Pillar 1A — Local references + scoped borrow checker (completed v0.12)
- [x] **Design decision:** local reference syntax is `&T r = &x;` (read-only) / `&rw T r = &rw x;` (mutable, target must be `rw`). Reference binding itself is immutable (no rebinding to another place); assignment to a `&rw` reference writes through to its target and is rejected for `&T`. References cannot be returned or stored in fields/collections in this sub-batch; local refs work to variables, class fields, fixed-array/list elements, whole fixed arrays (`&rw int[]`), collections/classes/objects, and components can be mutated through `&rw` refs with normal field/index/method syntax.
- [x] Parser/AST: `&T name = &place;` and `&rw T name = &rw place;` declarations (including `for` init), borrow expressions as local initializers, clear line-numbered errors for non-borrow initializer/type mismatch/unknown type/unsupported placement.
- [x] Type checker: lexical-scope borrow records across function/method bodies, blocks, branches, loops, `for` init/step, and calls; multiple read-only borrows allowed, mutable borrow exclusive; reading/mutating/moving while borrowed rejected; disjoint class fields and literal-indexed array/list elements allowed; borrow conflicts with call borrow args/receivers/moves; local reference forwarding (`&r`) to reference params allowed; const/literal/temporary borrow rejection preserved; borrow records removed at block/loop/if scope exit; same-class/field/element places checked precisely (`p.x` vs `p.y`, `a[0]` vs `a[1]`).
- [x] Codegen: local ref slots store a pointer to target (fat array-ref struct for unsized `&T[]`), reads/writes/field/index/method chains/assignment/drop work through refs, refs never own/free targets, existing `&T[]` fat array refs preserved, LLVM IR verified.
- [x] Diagnostics + tests: `tests/test_local_references.py` (33 tests) covers success/failure, scopes/branches/loops, fields/elements/arrays/collections/classes/methods, call forwarding, const/literal/type errors, line-numbered diagnostics, JIT/native parity, README/PLAN/TODO/docs updated.
- [x] Reborrow refinement (completed v0.16 with 1C): local references can be reborrowed into child references (`ref T r2 = r;`, `rw ref T w2 = w;`); child borrows are scoped, block conflicting writes through parent aliases while active, and release at block exit. Read-only/mutable call forwarding via auto-borrow works.

#### Pillar 1B — Partial moves + loop move precision (completed v0.13)
- [x] **Design decision:** partial moves are allowed out of class fields and fixed-array/list elements with **literal non-negative indices**, including nested paths (`u.name`, `u.point.x`, `arr[0]`, `items[0].label`, `list[0].name`). Dynamic-index element moves, object/map property moves, and bare class-field moves inside methods remain clone-only (`use clone(...)` messages preserved). Moved slots are zeroed so drops/overwrites are double-free safe; whole partially-moved values cannot be used/moved/cloned/borrowed until moved paths are reinitialized (or the whole value is reassigned).
- [x] Type checker: per-symbol `moved_paths` tracking with prefix-aware path overlap (`p.x` vs `p.y` disjoint allowed, wildcard dynamic index conflicts conservatively), branch merging union, assignment/field/index reinitialization clearing exact/descendant paths, ancestor-moved checks, moved-use diagnostics (`use of moved value 'u.name'`, `use of partially moved value 'u'`), place-display paths.
- [x] Loop move precision: replaced name-only loop effects with loop exit frames (`LoopFrame`): body-end state merged with `break`/`continue` snapshots and baseline state; reinitializing moved values inside loops (body or `for` step) is recognized as valid after loop, while conditional moves/unreinitialized moves/break-continue-after-move remain moved after loop. Path-level moved state propagates through nested loops/branches.
- [x] Codegen/drop: `MemberAccess`/`Index` moved-from slots zero the exact field/element address after loading; existing recursive drops/cleanup skip zeroed slots safely; reinitialization uses existing drop-before-store; native `MALLOC_CHECK_=3` churn test passes without double-free/leak errors; LLVM IR verified.
- [x] Tests/docs: `tests/test_partial_moves.py` (18 tests) covers fields/nested fields, arrays/lists, reinit whole/partial, branches, loops/`while`/`for` step/`break`/`continue`, borrow-sibling conflicts, dynamic-index clone-only errors, diagnostics, drop-safe churn; README/PLAN/TODO updated; full suite 627 tests passing.

#### Pillar 1C — Returned references + lifetimes (completed v0.16)
- [x] **Design decision (implemented v0.16, Variant 1 `ref` / `rw ref` syntax):** functions/methods return `ref T` / `rw ref T`; local bindings `ref T r = call(...)` / `rw ref T r = call(...)` extend the borrow over source arguments; direct call results auto-dereference for reads/writes where allowed. Lifetime elision: single reference input parameter for functions, receiver `self` for methods with no reference parameters, single reference parameter for methods with one reference parameter. Explicit lightweight syntax chosen: `ref<a> T` / `rw ref<a> T` on reference parameters and return types (including `ref<self>` for method receivers) to tie multiple inputs; no lifetime cost at runtime.
- [x] **Reference syntax migration (completed v0.15, old syntax removed):** lexer keyword `ref`; parser supports only `ref T`/`rw ref T` parameters, `ref T r = place;`/`rw ref T r = place;` locals, and plain-lvalue initializers; typechecker auto-borrows lvalue call arguments for `ref` parameters, validates mutability/borrow conflicts; old `&T`/`&rw T`/`&x`/`&rw x` syntax removed and tests migrated; codegen pointer/fat-array-ref lowering unchanged; demo/libs/showcase/README/PLAN/TODO migrated; `tests/test_ref_syntax.py` plus migrated local-ref tests.
- [x] **Type checker/lifetimes:** origin tracking for reference parameters, locals, fields/elements, self receiver, and returned-reference calls; validates returned-reference origins across branches/loops/returns; rejects returning locals, fields/elements of locals, temporaries/literals, wrong input lifetime, read-only fields as `rw ref`, temporary method receivers; caller-side borrow records extend over returned-ref bindings and block conflicting mutation/moves while active; array-reference fat returns (`ref int[]`) supported.
- [x] **Codegen/tests/docs:** returned references return raw pointers/fat array-reference structs with no runtime lifetime cost; auto-deref and lvalue chains (`first(xs)`, `get().field`, `arr(xs)[i]`), method/self returns, cross-module library signatures, reborrow children, LLVM verification, and native drop-safety tested. Added `tests/test_returned_references.py` (15 tests); README/PLAN/TODO updated; full suite 656 passing.

#### Pillar 1D — Custom Copy / Clone / Drop (completed v0.16, built-in trait markers; full user-defined traits remain in Pillar 2)
- [x] **Design decision (implemented v0.16):** built-in lifecycle trait markers via `class Name implements Copy, Clone, Drop { ... }` (unknown/duplicate traits rejected; full generic/interfaces infrastructure remains planned in Pillar 2). `Copy` is explicit marker only for all-Copy fields, cannot combine with `Drop` or custom `clone`, and rejects owning fields. `Clone` derives structural deep clone when no custom method; custom hook `X clone()` must have no parameters, be read-only, and return `X`. `Drop` makes resources move-only, may define `void drop()` or `rw void drop()` (no params, void); hook runs once before owning fields drop in declaration order; direct `.drop()` calls rejected; `Drop` classes require `Clone` to use `clone(x)`.
- [x] **Implementation/codegen:** typechecker validates trait/lifecycle signatures, Copy safety, Drop/Clone requirements, and hook dispatch; codegen adds hidden live flags for custom-Drop classes so moved-from values skip hooks (once-only), initializes live flags in constructors/clones, runs hooks at scope exit/overwrite/return/loop/temporary/collection-array-map element cleanup, dispatches custom clone hooks through nested fields and collections, supports `void` functions/methods and `return;`.
- [x] **Tests/docs:** `tests/test_lifecycle_traits.py` (15 tests) covers Copy semantics/rejections, derived/custom Clone, Clone/Drop validation, Drop once-only for moves/returns/params/overwrites/scopes, nested drop order, list/array/map elements, nested custom clone dispatch, explicit drop call rejection, void functions/methods, LLVM verification, and native `MALLOC_CHECK_=3` build check; README/PLAN/TODO updated; full suite 656 passing.

#### Pillar 1E — Memory-safety verification (completed baseline v0.20, continuous)
- [x] **Borrow/ownership property + fuzz checks:** deterministic borrow-overlap matrix (class fields/fixed arrays/lists × read-only/mutable × read/write), partial-move state-sequence property test (60 seeded sequences), and 200-case seeded lexer/parser/typechecker fuzz asserting only `CompileError` (no internal crashes) in `tests/test_memory_safety.py`.
- [x] **Native memory-safety matrix:** representative native binaries for strings, fixed arrays, partial moves, collections (`list`/`map`/`set`/`stack`/`queue`/`object` with Clone/Drop classes), local/returned refs/lifetimes, generics, and implicit-void drops run under glibc `MALLOC_CHECK_=3`/`MALLOC_PERTURB_`, Valgrind memcheck (`--leak-check=full`, definite leaks/errors fail), and clang ASAN+UBSAN (`-fsanitize=address,undefined`, leak detection + UBSAN halt on error). Added `build_sanitized_executable()` in `native.py` for reusable sanitizer builds.
- [x] All previous tests pass; memory-safety test module runs continuously in pytest (`uv run pytest tests/test_memory_safety.py`); docs/PLAN/TODO updated.

### Pillar 2 — Proper generics before specialized containers (split into sequential sub-batches)

> Do **not** implement Pillar 2 all at once. Each sub-batch below must be
> parsed, type-checked, monomorphized, tested, and documented separately before
> starting the next. Generic functions land first, then classes, interfaces and
> constraints, inference/method hardening, and finally the standard-library
> migration.

- [x] **Approved generics/interface syntax decisions (v0.16 planning):**
  - Generic class syntax: `class Box<T> { ... }`; multiple params `class Pair<K, V>`.
  - Generic function/method syntax (TypeScript/return-type-first style): `T identity<T>(T value) { ... }`; generic method `U convert<U>(U extra)`.
  - Call site type arguments: explicit `identity<int>(5)`, `Box<int>(5)` **and** inference `identity(5)`, `Box(5)` when unambiguous; explicit overrides inference.
  - Constraints: `where` clause after parameters (before `{`): `T combine<T>(T a, T b) where T: Copy, Ordered { ... }`, `class Cache<K, V> where K: Equatable, V: Clone { ... }`.
  - Custom traits/interfaces: keyword `interface` with body-less method signatures (`interface Printable { int show(); }`); classes use existing `implements` clause (`class Box<T> implements Printable where T: Clone`).
  - Built-in capability constraints initially: `Copy`, `Clone`, `Drop`; proposed standard capabilities `Equatable`, `Ordered`, `Numeric`, `Printable` plus user-defined interfaces. Interface methods are checked structurally against implementing class methods. Monomorphization: one specialized LLVM function/class per concrete type combination, duplicate instantiations deduplicated, recursive/cyclic instantiations rejected, no runtime type erasure.

#### Pillar 2A — Generic functions + monomorphization core (completed v0.17)
- [x] **Design/parser/AST:** generic function declarations `T identity<T>(T value)` with one or more type parameters; type-parameter references in parameter, return, local, array, collection, reference, and returned-reference types; explicit call type arguments `identity<int>(5)` and `module.identity<int>(5)` parsed as speculative type-arg lists before `(`; `Function.type_params`, `Call.type_args`, `MemberCall.type_args` added. Constraint `where` clauses and interface syntax remain 2C; generic methods remain 2D.
- [x] **Type checker:** generic type-parameter environments; instantiate function bodies per concrete type argument by deep-copying and substituting the declaration (`generics.py`); infer type arguments from arguments (including collection literals/nested patterns) when unambiguous and reject missing/conflicting inference; explicit type arguments override inference; reject wrong type argument/argument arity, unknown type arguments, and type args on non-generic functions/classes/methods; instantiate Copy/move/borrow/clone/drop rules per concrete type (string/class/collection/custom Drop tested); support generic ref parameters and `ref<a> T` returned-reference lifetimes.
- [x] **Monomorphization/codegen:** instantiation cache keyed by module + function + concrete type tuple; deterministic mangled specialized LLVM function names (`$fn$name$g$type` / `module.name$g$type` via `mangle_type`); deduplicate identical instantiations across call sites; normal recursion allowed while growing cyclic instantiations are rejected with cycle chain; cross-module generic functions, generic-to-generic calls, and library-internal classes/constants work; no runtime type erasure or dispatch overhead; LLVM verified and native build checked with `MALLOC_CHECK_=3`.
- [x] **Tests/docs:** added `tests/test_generics.py` (15 tests) covering parser AST, explicit/inferred calls, explicit override, multiple type parameters, per-type body checking, locals/arrays/collections/refs/classes/clone, collection literal inference, instantiation-specific ownership errors, returned-reference lifetimes, generic-to-generic/recursion, dedup IR, native Drop-hook cleanup, cross-module libraries, definition + instantiation diagnostics, non-generic type-arg rejection, and cycle rejection; README/PLAN/TODO updated; full suite 671 passing.

#### Pillar 2B — Generic classes/structs, constructors, and methods (completed v0.18)
- [x] **Parser/AST:** generic class declarations `class Box<T> { ... }`, `class Pair<K, V> { ... }` (`ClassDecl.type_params`); generic class types parsed in variables, fields, parameters, returns, references, collection element types, type arguments, and nested forms (`Box<Box<int>>`, `list<Box<int>>`); constructor type arguments `Box<int>(5)` parsed via call type args; `ClassType.type_args` added for friendly display (`Box<int>`) while canonical specialized names stay deterministic.
- [x] **Type checker/ownership:** raw generic class collection/structural validation with type-parameter-preserving canonicalization; explicit `Box<int>(5)` and inferred `Box(7)`/`Pair(1, "x")` construction from field patterns (including nested generic/collection patterns); per-instantiation field type canonicalization and method signature/body checking; ownership/Copy/move/borrow/clone/drop and lifecycle-trait validation per concrete type (`Box<int>` Copy works, `Box<string>` Copy rejected; derived/custom `Box<T> clone()` and `Drop` hooks work); generic class methods support self constructors, locals, fixed arrays, refs/returned refs, generic-function calls, and `ref` parameters; reject wrong type-arg arity, unknown/bare/non-generic types, failed inference, and recursive/cyclic class instantiations with definition + use line diagnostics; cross-module library-internal generic classes work.
- [x] **Codegen:** specialized LLVM class struct layouts and methods with deterministic canonical names (`Box$g$int`, methods `Box$g$int.get`); dependency-ordered class layout registration for nested/specialized class fields; constructor/method/drop/clone dispatch resolves through specialized class keys; generic class instances appended before method bodies to preserve layout dependency order; deduplicate class/method instantiations; no runtime erasure; LLVM verified and native `-O2` build with `MALLOC_CHECK_=3` clean.
- [x] **Tests/docs:** added `tests/test_generic_classes.py` (17 tests) covering parser AST, explicit/inferred constructors, multiple/nested generic classes, methods/self constructors/local arrays/refs/returned refs, strings/collections/class type arguments, generic function interop, inference missing/conflict diagnostics, wrong/bare/non-generic type args, field/method errors with definition + use sites, per-instantiation Copy validation, derived/custom Clone and move semantics, native Drop cleanup, LLVM dedup, cross-module library classes, and direct/growing cyclic instantiation rejection; README/PLAN/TODO updated; full suite 688 passing.

#### Pillar 2C — Interfaces, traits, and constraints (completed v0.19)
- [x] **Design/parser/AST:** `interface Name { returnType method(params); ... }` body-less signatures (including `rw` methods); `implements` on normal/generic classes; `where T: Cap, ...` clauses on generic functions, classes, and methods (multiple capabilities/type params, comma disambiguation); `interface`/`where` keywords and `:` token; `TypeConstraint` AST; `InterfaceDecl`/`InterfaceMethodDecl`; unknown/duplicate interfaces or capabilities and invalid constraint type params rejected with clear errors.
- [x] **Type checker/semantics:** structural class-interface conformance (method existence, parameter count/types, return type, `rw` receiver mutability) for normal and monomorphized generic classes; built-in capabilities `Copy`, `Clone`, `Drop`, `Equatable`, `Ordered`, `Numeric`, `Printable` plus user interfaces; symbolic constrained-body checker rejects missing capabilities/interface methods at generic definition (unconstrained type params keep prior template behavior); constraint satisfaction checked per concrete instantiation with generic definition + call-site diagnostics; generic class constraints; nested constrained calls and ownership/clone/drop behavior.
- [x] **Codegen:** constrained interface calls remain static/monomorphized through concrete class methods (no vtable/type-erasure); LLVM IR verified.
- [x] **Tests/docs:** added `tests/test_interfaces_constraints.py` (11 tests) covering parser, structural interface errors, static dispatch, all built-in capabilities/capability violations, printable/drop resources, symbolic body errors, user interface constraints, generic class constraints/interfaces per instantiation, unknown capability/param, nested constrained ownership; docs updated.

#### Pillar 2D — Generic methods, inference edge cases, and instantiation hardening (completed v0.19)
- [x] **Generic methods:** `U convert<U>(U extra)` on generic and non-generic classes with optional `where` clauses; explicit `obj.convert<int>(...)`, inferred calls, expected assignment/return/constructor-context inference (with cast context excluded), generic class + method type parameters, self-calls, normal recursion, constraints, cross-module library-internal classes; method type params shadowing class params rejected; cyclic/growing generic method instantiations rejected with chain diagnostics.
- [x] **Inference and diagnostics hardening:** expected-context inference for generic functions/methods/classes in assignment, return, and constructor contexts (fallback to argument inference on conflict; cast target excluded) including literal adoption; nested generic call inference; explicit args override inference; clear cannot-infer diagnostics; deterministic dedup across functions/classes/methods and modules; method/class/function instantiation caches and definition + call/use diagnostics.
- [x] **Tests/docs:** added `tests/test_generic_methods.py` (10 tests) and return/assignment/constructor expected-inference cases in `tests/test_generics.py`/`tests/test_generic_classes.py` covering parser, explicit/inferred/expected-context calls, self-calls/recursion, generic classes, constraints/body capability errors, shadowing/diagnostics, cycles, LLVM dedup, library classes, ownership/lifecycle interaction; docs updated.

#### Pillar 2E — Migrate standard library/collections to generics (completed v0.19)
- [x] **Generics-based stdlib/collections:** added `src/kavon/stdlib/collections.kav` (loaded as built-in `import collections;`) with pure-Kavon generic helpers over runtime collections: `firstOr`, `indexOf`, `contains`, `sumWith`, `maxValue`, `reverse`, `mapContains`, `mapGetOr`, `stackPeekOr`, `queuePeekOr`, using `Clone`/`Equatable`/`Ordered`/`Numeric`/`Copy` constraints; existing collection APIs/tests preserved.
- [x] **Intrinsic boundary:** kept built-in `list`/`map`/`set`/`stack`/`queue`/`object` storage/allocation/copy/hash/libm/C runtime operations as true runtime intrinsics (documented in README/PLAN); user-facing algorithms now expressed with language-level generics and constraints rather than new compiler special cases.
- [x] **Tests/docs:** added `tests/test_stdlib_generics.py` (5 tests) covering int/string/float lists, constraint rejections, map/stack/queue helpers, and native `MALLOC_CHECK_=3` build; README/PLAN/TODO updated; full suite 713 passing.

### Pillar 3 — Complete collections, iterators, and algorithms (split into sequential sub-batches)

> Do **not** implement Pillar 3 all at once. Each sub-batch below must finish
> with tests, memory-safety verification (where applicable), and docs before
> the next starts. 3A completed v0.21; 3B/3C have v0.21 baselines and remaining
> work; 3D is next after them.

#### Pillar 3A — Generic container library foundations (completed v0.21)
- [x] **Pure-Kavon generic containers (v0.21):** `collections.LinkedList<T>` (list-backed sequence), `collections.Deque<T>` (push/pop both ends), `collections.PriorityQueue<T>` (binary min-heap, `Ordered + Copy`), `collections.BinarySearchTree<T>` (index-based nodes: insert/contains/min/max/remove/in-order toList; `Ordered + Equatable + Copy`), `collections.OrderedMap<K,V>`, `collections.OrderedSet<T>`, `collections.MapEntry<K,V>`; factories (`newDeque`, `newLinkedList`, `newPriorityQueue`, `newBinarySearchTree`, `newOrderedMap`, `newOrderedSet`).
- [x] **Ownership/lifecycle/errors/access:** derived `Clone` where element constraints allow; owning list/map field drop and move semantics; runtime bounds/empty errors through underlying intrinsics; qualified library class type/constructor support (`collections.Deque<int>`, `collections.Deque<int>(...)`) enabling stdlib classes from root.
- [x] **Tests/docs:** `tests/test_pillar3_collections.py` container/ordered/iterator/stress tests; containers added to `tests/test_memory_safety.py` glibc/Valgrind/ASAN+UBSAN matrix; README/PLAN/TODO updated. Also fixed index-assignment pointer-invalidation memory-corruption bug found by recursive BST insert.

#### Pillar 3B — Iteration and iterator protocol (completed v0.22)
- [x] **Ordered/deterministic iteration baseline (v0.21):** `OrderedMap`/`OrderedSet` preserve insertion order and expose `keys`/`values`/`entries`; built-in `map`/`set` remain documented unordered.
- [x] **Iterator wrapper baseline (v0.21):** `ListIterator<T>` (`hasNext`/`next`/`peek`/`reset`/`remaining`) and `MapIterator<K,V>` (`hasNext`/`key`/`value`/`next`/`reset`/`remaining`) with detached snapshot ownership so original mutation does not affect active iteration.
- [x] **Iteration syntax/protocol integration (v0.22):** `for (x of collection)` (inferred) and `for (TYPE x of collection)` (typed, optional `ro`/`rw` for mutable loop variable) parsed as `ForOf`; works over fixed arrays, `list`, `set`, `stack`, `queue`, `map` keys, `object` keys, and custom class iterator protocol (direct `hasNext()`/`next()` or `iterator()` factory returning such an object); `ListIterator`/`MapIterator` and stdlib containers expose `iterator()`/keys/values helpers (`Deque`/`LinkedList`/`BinarySearchTree`/`OrderedMap`/`OrderedSet`); owning elements cloned per iteration, loop variable dropped per iteration, break/continue/return cleanup verified under glibc/Valgrind/ASAN+UBSAN; lvalue collection sources are read-borrowed for the loop so mutation/move conflicts reporting (`cannot change 'xs' while it is borrowed`/`cannot move ...`) and source can be mutated after loop; typed mismatch/duplicate variable/non-iterable diagnostics; tests in `tests/test_iteration_protocol.py` (7) + `tests/test_memory_safety.py` for-of program.

#### Pillar 3 completion chain (dependency order — do these in sequence)

> **Chain:** `3C-0` (design decision) → `3C-1` (function types) → `3C-2`
> (arrow functions/closures) → `3C-3` (callback algorithms) → `3D-1` (balanced
> trees) → `3D-2` (hash robustness) → `3D-3` (performance/memory comparisons).
> `3D-1..3D-3` has no syntax dependency on `3C` and can run in parallel once
> `3C-0` decisions are locked; however every link must finish with tests,
> memory-safety checks where relevant, and docs before dependents start.
> Alternative to closures if approved: monomorphized callback interfaces
> (`trait`/`interface` objects) for algorithms without storing closures.

- [ ] **3C-0 — Design decision (**Decision**):** approve callback syntax/API:
  function types `fn(T...) -> R` (value representation/calling convention:
  function pointers for named functions; closure representation if added),
  arrow/closure syntax `(int x) => x * 2` / block bodies, capture rules
  (borrow by default, explicit move capture, escaping/lifetime rules),
  callback calling syntax, sort comparator/policy API, and error/empty
  behavior of `slice`/`take`/predicates. No code before approval.
- [ ] **3C-1 — Function types and named function values:** parser/AST for
  `fn(T...) -> R` in params/returns/locals/fields/collections/type args;
  typechecker compatibility/ownership (no capture); codegen LLVM function
  pointers/indirect calls; pass/store/call/return; diagnostics for mismatch,
  wrong arity, non-callable, moved/borrowed function values; tests + memory
  safety.
- [ ] **3C-2 — Arrow functions and closures:** expression/block bodies with
  explicit parameter/return types; capture analysis (read-only borrow, `rw`
  borrow, explicit move capture); lifetime/escape rejection for borrowed
  captures; drop/clone of captured owning values; closure values stored in
  variables/params/fields/collections; native memory-safety checks; tests and
  diagnostics.
- [ ] **3C-3 — Callback-based generic algorithms:** `filter`, `map`,
  `reduce`/fold, predicate `find`/`any`/`all`, sort with comparator/stable
  policy variants, `slice`/`take` edge/error semantics, callback closure
  ownership/borrow interactions; preserve existing callback-free helpers;
  tests primitives/strings/classes/nested collections with no leaks/double
  frees; docs/examples.
- [ ] **3D-1 — Balanced trees/tree-backed containers:** AVL/red-black (or
  approved alternative) insert/remove/lookup/ordered iteration, tree-backed
  ordered map/set options, ownership/drop/clone, native memory checks, tests.
- [ ] **3D-2 — Hash-table robustness/tuning:** collision/load-factor stress,
  randomized reference-model operation sequences, growth/remove/rehash/clone/
  drop memory checks, deterministic ordered option docs vs built-in unordered
  map/set; fix any bugs found.
- [ ] **3D-3 — Comparisons and performance closure:** add container/tree/hash
  and callback-algorithm benchmarks vs C++/Rust with expected-output checks and
  RSS/build/size tables, run memory safety, update docs/CHECKPOINTS/final
  Pillar 3 status.

#### Pillar 3C — Standard generic algorithms (in progress, v0.21 baseline)
- [x] **Callback-free algorithm baseline (v0.21):** generic `find`, `contains`, `indexOf`, `slice`, `take`, `sort` (stable insertion sort; `Ordered + Copy`), `binarySearch`, `reverse`, `sumWith`, `maxValue`, `firstOr`, `mapContains`, `mapGetOr`, `stackPeekOr`, `queuePeekOr`; tests on ints/floats/strings; memory-safety matrix clean.
- [ ] **Full algorithms + callbacks:** `filter`, `map`, `reduce`/fold, predicate `find`/`any`/`all`, sort policies/variants, slicing/take edge/error cases; ownership-aware borrow/move semantics; requires function types/closures (§5.5) or approved callback interface design; tests primitives/strings/classes/nested collections with no leaks/double frees.

#### Pillar 3D — Balanced trees and hash-table robustness (pending)
- [ ] **Balanced tree/tree-backed containers:** AVL/red-black (or documented alternative) with insert/remove/lookup/ordered iteration/ownership/drop/clone; tree-backed ordered map/set options.
- [~] **Hash-table robustness/tuning (v0.21):** collision/load-factor stress tests, growth/remove/rehash/clone/drop under native memory checks, deterministic/ordered option documented; `hash_map` benchmark + `tests/test_benchmarks.py` correctness validation added comparing Kavon/C++/Rust (remaining: deeper collision/load-factor tuning and randomized model tests).
- [ ] **Tests/docs:** randomized tree/hash operation sequences against reference models, ownership/lifecycle/borrow/move tests, native memory-safety verification, benchmarks/docs updated.

### Pillar 4 — Error handling (`optional<T>` / `expected<T, E>`)
- [ ] **Design + implement §2:** type syntax and constructors/inspection/extraction (`is_some`/`unwrap`/`value`/`error` etc., no `match`/pattern matching), propagation operator if approved, no silent discard of error results.
- [ ] **Ownership/layout/drop/clone:** tagged union representation, Copy/move classification by payload, drop/clone just present/ok/err payload, borrow interactions.
- [ ] **Stdlib migration:** parsing/conversions, `io.input_*` alternatives, file I/O and APIs return `expected<T, E>` where failures are recoverable; line-numbered runtime errors only where structured errors are not available.
- [ ] **Tests:** success/missing/error paths, propagation, invalid extraction, strings/classes/collections inside optional/expected, helper method errors, docs/examples.

### Pillar 5 — Systems capabilities (high priority user-requested batch)
- [ ] **File I/O library (`fs`)** — `readFile`, `writeFile`, `appendFile`, `exists`, `remove`, directory helpers, handle ownership/error rules (§5.2).
- [ ] **Text input + string/number conversions** — `io.input_line() -> string` plus `int`/`int_64`/`float`/`float_64` ↔ `string` parsing/conversions sharing §Pillar 4 error handling (§5.2).
- [ ] **`extern "C"` + system library linking** — C ABI declarations, `-l`/`-L`/objects/shared libraries in `kavon build`, string/borrow C mapping rules, missing-lib diagnostics (§9.0).
- [ ] **Native memory / platform access:** raw pointers/allocators, `mmap`/syscalls/system access, inline asm design and safety boundary (§9.0).
- [ ] **Concurrency and cross-compilation/platform work:** threads/sync design, target/static linking, Windows/macOS support as approved (§9, §10).
- [ ] **JS-style multi-file modules:** `export`, `import { ... } from`, `as`, exported classes, nested paths, project-relative imports (§5.1). (Detailed syntax already approved in TODO.)

### Pillar 6 — Performance validation and compiler quality (cross-cutting)
- [~] **Broader benchmarks/validation (v0.21):** expanded suite to 9 same-algorithm/semantic benchmarks with C++ clang++/g++ and Rust comparisons: added generic `priority_queue`, `list_sort`, owned-string `string_churn`, and `hash_map`; 2 warm-ups/median-of-7 CPU-pinned interleaved runs, RSS/build/size tables, per-run expected-output checks, and `tests/test_benchmarks.py` (10 validation tests). Remaining: matrix/numeric/parser-like/IO/real-world workloads, allocator/RSS stress, and deeper suspicious-result verification.
- [~] **Verify suspicious results:** `-O2`/`-O3` comparisons, compiler build time/RSS tracking, and same-algorithm/semantic notes now included in `benchmarks/RESULTS.md`; array-sum advantage and new container/string/hash results still need deeper IR/assembly verification and profiling.
- [ ] **Compiler architecture and testing debt:** split `typechecker.py`/`codegen.py` into focused modules, checked-IR boundary if useful, fuzz/property tests, ASAN/valgrind/glibc checks, graceful diagnostics, coverage/CI (§7).
- [ ] **World-class diagnostics (§7.0):** every error explains what/why/how-to-fix with spans, notes, fixes/quick-fixes, error codes/`kavon explain`, rich ownership/borrow/type traces, multi-error recovery, JSON/LSP support; keep runtime diagnostics source-located; future self-hosted compiler must match quality.
- [ ] **Documentation sync:** keep README/PLAN/TODO/benchmarks consistent; mark honest status (experimental, not production-ready) and update as pillars complete (§11).

### Recommended implementation sequence (review-aligned)
1. Pillar 1 — complete memory safety (1A–1E done; 1E continuous verification baseline v0.20).
2. Pillar 2 — proper generics.
3. Pillar 3 — complete collections/iterators/algorithms in batches: 3A container foundations (v0.21), 3B iteration/iterator protocol (v0.22), 3C standard algorithms/callbacks, 3D balanced trees + hash-table robustness.
4. Pillar 4 — `optional`/`expected` error handling.
5. Pillar 5 — systems capabilities (file I/O, C FFI, allocators, platform APIs, concurrency, cross-compilation, JS-style modules).
6. Pillar 6 — performance validation and compiler hardening.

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
- [ ] Library function contract failure reports `libs/file.kav: line N: ...` in CLI/native.
- [ ] Class method contracts on read-only and `rw` methods.
- [ ] `README.md` contracts section + examples; `PLAN.md` Step 3 marked complete.

---

## 2. `optional<T>` and `expected<T, E>` — Step 7

### 2.1 Design and API (**Decision**)

- [ ] Decide type syntax: `optional<int>`, `expected<int, string>` (generic brackets) vs other.
- [ ] Decide constructors and literals: `some(x)` / `none`? `ok(x)` / `err(e)`? `optional<T>(x)`?
- [ ] Decide inspection/extraction style:
  - [ ] methods (`is_some`, `is_none`, `unwrap`, `unwrap_or`, `value`, `error`)
  - [ ] no pattern matching / `match` syntax (user decision: use C++/JS-style `switch`/`case` instead)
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

> **Implementation is batched under Pillar 2A–2E above; each sub-batch is the
> source of truth for its scope and must finish with tests/docs before the next
> starts.** Syntax decisions below are resolved (v0.16 planning); 2A generic
> functions/monomorphization completed v0.17, 2B generic classes completed
> v0.18, and 2C–2E (interfaces/constraints, generic methods, collections stdlib)
> completed v0.19.

### 3.1 Design and syntax (**Decision** — resolved v0.16)

- [x] Generic declaration syntax: `T identity<T>(T value)`, `class Box<T>`, `class Pair<K, V>`, generic method `U convert<U>(U extra)`.
- [x] Constraint syntax: `where T: Copy, Ordered` after type/parameter lists before `{`; built-in capabilities `Copy`/`Clone`/`Drop`, standard capabilities `Equatable`/`Ordered`/`Numeric`/`Printable`, and user-defined `interface` names.
- [x] Operations constrainable: numeric operators, comparison, Copy/Clone/Drop, borrow-compatible calls, methods.
- [x] Type arguments supplied both ways: explicit `f<int>(x)`/`Box<int>(5)` and inference `f(x)`/`Box(5)` when unambiguous; explicit overrides inference.
- [x] Generic functions and generic classes/structs both in scope (generic methods in 2D).
- [x] Instantiation diagnostics show generic definition line + instantiation site.

### 3.2 Parser and AST (Pillar 2A–2D)

- [x] 2A done (v0.17): generic functions/explicit+inferred type args; 2B done (v0.18): generic classes/nested types/constructors; 2C–2D done (v0.19): interfaces, `where` constraints, generic methods.
- [x] Constraint clauses (2C), explicit type-argument lists and inference (2A/2C/2D).
- [x] Monomorphized instantiation table/AST per concrete type — 2A/2B/2D.

### 3.3 Type checker (Pillar 2A–2D)

- [x] 2A–2D done (v0.17–v0.19): generic function/class/method parameter environments, fields/constructors/methods instantiated per concrete type with ownership/lifecycle validation.
- [x] Constraint checking for operations used in constrained generic bodies; clear missing-constraint errors — 2C (v0.19).
- [x] Instantiate per concrete type combination; catch recursion/instantiation cycles; deduplicate instances — 2A/2B/2D (v0.17–v0.19).
- [x] Ownership/Copy/move/borrow/clone rules instantiated for each concrete type — 2A/2B (v0.17–v0.19).
- [x] Generic methods and generic class methods — 2D (v0.19).
- [x] Tests: `tests/test_generics.py` (15), `tests/test_generic_classes.py` (17), `tests/test_interfaces_constraints.py` (11), `tests/test_generic_methods.py` (10), `tests/test_stdlib_generics.py` (5) — 2A–2E done.

### 3.4 Codegen (Pillar 2A–2D)

- [x] 2A–2D done: specialized LLVM functions/classes/methods with deterministic mangled names, dedup, dependency ordering, drop/clone hooks.
- [x] Correct aggregate layout, field access, drop/clone functions per instantiation — 2B (v0.18).
- [x] Static monomorphized interface-constrained dispatch and no runtime type-erasure/dispatch overhead — 2C/2D (v0.19).
- [x] 2A–2E verified: LLVM IR and native `-O2` builds with `MALLOC_CHECK_=3`.

### 3.5 Pure `.kav` standard library migration (Pillar 2E, completed v0.19)

- [x] Added pure-Kavon generic `collections` stdlib module (`src/kavon/stdlib/collections.kav`) with generic collection algorithms while preserving existing collection APIs/tests.
- [x] Kept collection storage/allocation/hash/copy and libm/C runtime operations as documented true intrinsics; user-facing algorithms use generics/constraints.
- [x] Preserved existing API names (`math.abs`, `string.concat`, collection APIs, etc.) and tests (713 passing).
- [x] No performance regression in existing benchmarks (new stdlib algorithms can be benchmarked in Pillar 3/6); native collection tests pass with `MALLOC_CHECK_=3`.

---

## 4. Ownership / borrowing completion — Step 5 leftovers

### 4.1 Local references and returned references (**Decision**)

- [ ] Decide syntax for local references (`&T r = &x;` vs other) and reassignment rules.
- [ ] Decide lifetime rules: lexical/NLL-style, lifetime annotations/elision, borrows in structs/classes.
- [ ] Decide whether functions can return `&T` / `&rw T` and how callers constrain lifetimes.
- [ ] Implement borrow checker across blocks/branches/loops/calls and return sites.
- [ ] Error messages for dangling returns, use after borrow, conflicting borrows through branches.
- [ ] Tests for valid/invalid lifetimes, loop borrows, conditional borrows, references in classes/arrays.

### 4.2 Partial moves and ownership precision (completed v0.13/v0.16, Pillar 1B)

- [x] Partial moves out of class fields and literal-indexed array/list elements allowed; dynamic indices/object properties/bare fields stay clone-only and are documented.
- [x] Per-field/element moved-path tracking, path-aware drops/overwrites/reinit, ancestor/partial-use diagnostics (tested in `tests/test_partial_moves.py`).
- [x] Clone-only rules documented in README (`cannot move out of ...; use clone(...)`).
- [x] Path-sensitive loop/`for`-step/`break`/`continue` move analysis with loop exit frames implemented (v0.13).
- [x] Conditional moves and reinitialization merged across branches/loops.

### 4.3 User-defined Copy/Clone/Drop (completed v0.16/v0.19, Pillar 1D + 2C)

- [x] Trait syntax decided and implemented: built-in lifecycle markers via `class X implements Copy, Clone, Drop` plus user `interface` declarations for method capabilities (`where T: ...` in 2C).
- [x] Copy validation is explicit/all-Copy fields only; Clone derives structural deep clone or dispatches custom `clone()`; Drop makes move-only resources with once-only `drop()` hooks, drop-order, and clone/drop safety rules.
- [x] Custom `clone()`/`drop()` hooks reserved and validated; direct `.drop()` calls rejected; `Drop` requires `Clone` for cloning.
- [x] Tests for custom resources, moves/returns/params/overwrites/scopes, nested/collection elements, double-free prevention, LLVM IR, and native `MALLOC_CHECK_=3` cleanup (`tests/test_lifecycle_traits.py`).

### 4.4 Borrowing polish

- [ ] Allow forwarding array slice references (`&arr` where `arr: &int[]`) if safe.
- [ ] Allow borrowing temporaries/fields/index chains beyond current restrictions if approved; define temporary lifetimes.
- [ ] Decide whether references may be stored in class fields/arrays (likely later with lifetimes).
- [ ] Audit borrow handling in all builtins/methods; add error tests for edge combinations.
- [x] Run sanitizers/valgrind/fuzz tests on generated native binaries for memory errors (v0.20, `tests/test_memory_safety.py`).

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
- [ ] **Nested paths and multi-file projects:** nested directories (e.g. `src/math/vector.kav`, `libs/utils/math.kav`), extension handling (`.kav` optional/default), and CLI/project entry point deciding the project root.
- [ ] **Tests:** named exports/imports, `as` aliases, namespace alias, exported classes/constructors/methods/collections, unexported access rejection, missing export/module errors, nested paths, diamond/circular imports, duplicate exports, root-relative vs `libs/`, all diagnostics with file + line numbers; update existing library tests/docs.
- [x] **File extension (implemented v0.14, user-approved):** **`.kav` is the only Kavon source/module extension** (`main.kav`, `libs/stats.kav`); legacy `.my` compatibility removed (loader reads only `libs/<name>.kav`, CLI rejects non-`.kav` root files, `.my` libraries ignored). Examples/demo/benchmarks/docs/tests migrated to `.kav`; tests for `.kav` resolution and `.my` rejection added. Remaining with JS-style imports: extensionless imports default `.kav`, explicit extension handling, nested paths.
- [ ] **Public/private member modifiers (user-approved direction):** per-member `public`/`private` modifiers, e.g. `private rw int balance; public int get() { ... }`, with **default `public` for backward compatibility** (existing classes unchanged). `private` fields/methods accessible only inside the declaring class (same-class methods) and rejected from outside with clear line-numbered diagnostics; `private` does not bypass `ro`/`rw`/ownership/borrow rules. Decide and test interaction with constructors/automatic field-order construction, `clone`/drop/clone internals, exported classes, and diagnostics for accessing private members; update docs/examples.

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
### 5.2.1 Collection gaps and generics priority (user-requested)

> Priority decision: implement **language-level generics first**, then build
> reusable collections/algorithms on top instead of hand-writing dozens of
> specialized container types.

- [x] **Language-level generics for user-defined collections (completed v0.19, Pillar 2A–2E):** generic classes/functions/methods/constraints, monomorphized specialized code, ownership/Copy/move/borrow/clone/drop per instantiation, interfaces; unlocks user-defined collections without compiler-backed special cases.
- [ ] **Missing container types (after generics groundwork):** linked list, deque (double-ended queue), priority queue / binary heap, tree containers (e.g. BST/AVL/red-black or a general tree/map/set implementation) with ownership/drop/clone and bounds/empty errors.
- [ ] **Map and set iteration support:** `foreach`/iteration syntax or iterator protocol over maps (keys/values/entries in deterministic or documented order), sets, lists, stacks/queues, with mutation/borrow rules defined.
- [ ] **Collection iterators and standard algorithms:** generic `find`, `filter`, `map`, `reduce`/fold, `sort` (and stable sort policy), `contains`, `reverse`, `slice`/`take`, etc., ownership-aware (borrow vs move elements), generic constraints where required, tested on primitives/strings/classes/nested collections.
- [~] **Generic stdlib migration:** pure-Kavon generic `collections` library added in v0.19 (list/map/stack/queue helpers with constraints); built-in collection storage/allocation/hash/copy remains documented runtime intrinsics until Pillar 3/5 allocator and iterator work; further algorithms/benchmarks remain Pillar 3/6.
- [~] Generic instantiation/constraint tests complete (`tests/test_generics*.py`, `tests/test_interfaces_constraints.py`, `tests/test_generic_methods.py`, `tests/test_stdlib_generics.py`); new-container/iterator/map-set iteration tests remain Pillar 3.

### 5.3 Inheritance, polymorphism, and encapsulation (planned, user-approved direction)

> Approved direction (v0.11 planning): stay C++-style value classes with simple,
> predictable syntax. Implement after the four core pillars/generics as appropriate;
> no code change yet.

- [ ] **Encapsulation (per-member modifiers, default `public`):** `public` (default, backward compatible), `private` (declaring class only), `protected` (declaring class + subclasses). Modifiers do not bypass `ro`/`rw`, ownership, or borrow rules; clear line-numbered access errors.
- [ ] **Single inheritance:** `class Dog extends Animal { ... }`; base fields/methods inherited; base subobject layout; `super(...)` initialization rule for constructors (decide interaction with current automatic field-order constructor); drop derived then base fields; `final class` / `final` method restrictions.
- [ ] **No implicit object slicing:** derived value cannot be implicitly assigned/passed as base value; polymorphic use via `&Base` / `&rw Base` references only. Define `clone`, borrow, and collection element behavior.
- [ ] **Runtime polymorphism (C++-style):** `virtual` methods, `override` checking, `final`, `abstract class` and `abstract` methods (no direct instantiation); vtable/fat-pointer dynamic dispatch on base references in LLVM; derived-to-base `&` cast allowed with borrow rules; tests for dispatch, abstract errors, missing override, final override rejection, ownership/drop.
- [~] **Compile-time polymorphism (generics/interfaces v0.19):** generic functions/classes/methods with `where` constraints and structural `interface` capabilities dispatch statically with no vtable; interface-to-interface/multiple capability inheritance remains undecided for future.
- [ ] **Tests/docs/examples:** encapsulation access matrix (method/field/subclass/outside), inheritance constructors/super/drop/clone, virtual dispatch through references, abstract/final/override diagnostics, no slicing errors, collection/ownership interactions; update `PLAN.md`, README, tour/showcase.

### 5.4 Type system and syntax expansion (planned, user-requested)

> Goal: low-level power with simple C++/JS-style readable syntax. Keep existing
> aliases (`int = i32`, `float = f32`) backward compatible. Priorities: sized
> ints/void/bitwise/literals → generics/traits → optional/expected → pointers/
> unsafe → enums/switch-case → FFI/sizeof/asm. Some items overlap §2, §3, §4, §9.0.
> Control-flow syntax decision (user): use familiar **C++/JS-style `switch`/`case`/`default`/`break`**; do **not** add Rust-style `match`/pattern matching.

- [ ] **Sized/signed/unsigned numeric types:** `i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, `f32`, `f64`, `usize`/`isize`, optional `byte`/`char`; keep `int`/`int_64`/`float`/`float_64` as compatible aliases; explicit casts between all numeric types with overflow/range errors; arithmetic/division/comparison/literal typing rules per signedness/width.
- [ ] **Literals:** hex `0xFF`, binary `0b1010_0101`, octal `0o755`, underscore separators, optional sized suffixes (`10u32`, `5i64`); tests for overflow/range diagnostics.
- [ ] **Bitwise/integer operators:** `&`, `|`, `^`, `~`, `<<`, `>>` with defined precedence (C++/JS familiar), shifts/masks on sized types; decide and document overflow policy (wrap vs trap vs explicit `wrapping`/`checked` ops) and tests.
- [x] **`void` functions/methods (v0.16):** side-effect functions/methods with `return;` or implicit end; typechecker/codegen/tests updated (implicit void return now drops owning params safely).
- [ ] **Pointers, slices, raw memory:** `ptr<T>`/`*T`, `null`, pointer arithmetic/casts, `slice<T>`/fat views, `unsafe`/trusted blocks, `memcpy`/`memset`/alloc/free helpers; integrate with existing `&T`/`&rw T` safe borrows and arrays (`&int[]`); clear unsafe boundary docs/tests.
- [ ] **Structs, unions, enums:** plain `struct` data layout, `union`/packed/aligned layout controls, C-style `enum` with explicit values; if tagged unions are added, access/inspection uses `switch`/`case` (no `match`), with exhaustiveness/duplicate-case diagnostics as applicable; ownership/drop/clone and diagnostics.
- [ ] **C++/JS-style `switch`/`case` (approved; no `match`):** syntax `switch (expr) { case 1: ... break; case 2: case 3: ... break; default: ... }`; decide and document fallthrough/`break` rules (likely C++/JS-style explicit `break`), duplicate/default diagnostics, allowed switch types (integral/enum/string/bool as approved), nesting/loops/`break` interaction, `return` inside cases, and tests for success/failure/line-numbered diagnostics. Do not add pattern matching or a `match` keyword.
- [~] **Generics, traits/interfaces, constraints (v0.17–v0.19):** generic functions/classes/methods, `interface`/lifecycle traits, `where` constraints, return/assignment/constructor inference, monomorphization, zero runtime dispatch done; `Iterator` trait/associated capabilities and const generics remain future (§5.4/§11.6).
- [ ] **Optionals/errors and type aliases:** cross-reference §2 (`optional<T>`, `expected<T,E>`, propagation); `type Alias = ExistingType;` and function types `fn(int, int) -> int`; inference for obvious locals (`let x = 10;`, explicit types always valid).
- [ ] **Compile-time/type primitives:** `sizeof(T)`, `alignof(T)`, `offsetof(Struct, field)`, `static_assert(cond, "msg")`, const generic parameters where approved; integrate with `const`/future `consteval`.
- [ ] **FFI/system type mapping:** cross-reference §9.0; C ABI aliases (`c_int`, `c_char`, `size_t`), `extern "C"` typed declarations, `unsafe` blocks around FFI/asm/syscalls, optional `atomic<T>`/volatile later.
- [ ] **Syntax polish for readability:** keep braces/semicolons/C++-JS style, no preprocessor/macro magic, consistent declarations/casts, clear line-numbered errors for all new types/operators; update lexer/parser/AST/typechecker/codegen, docs, tour/showcase, and exhaustive success/failure/ownership tests for every item.

### 5.5 Modern JS-style ergonomics with static types (planned, user-requested)

> Direction: keep **C++-style classes/types and Rust-like safety**, but adopt the
> convenient parts of modern JavaScript/TypeScript syntax with explicit Kavon
> types and ownership rules. Everything is statically typed; no dynamic JS
> coercion/prototype magic/eval. No `match`/pattern matching (use `switch/case`).

- [ ] **Classes stay C++-style, with optional `this`:** bare field/method names remain valid inside methods (`x`, `items.push(1)`); also allow explicit `this.x` / `this->x` and `this.method()` for clarity/disambiguation. `this` is a borrow of the receiver (`&Self`/`&rw Self` as appropriate), not a JS dynamic object; no mandatory `this` everywhere. Decide constructor interaction with `super`/future explicit constructors and `this` in field initializers.
- [ ] **Closures and arrow functions (typed):**
  - [ ] JS-style arrow syntax with types, e.g. `(int x) => x * 2` / `fn(int) -> int`; decides type inference rules and expression/block bodies.
  - [ ] Capture rules: borrow by default (`&`/`&rw`), explicit move capture for owning strings/collections; lifetime/borrow checking for closures escaping/borrowing locals; no GC, captured values dropped correctly.
  - [ ] Closures as values: function types `fn(T...) -> R`, passing/storing in variables/fields/collections, calling immediately/callbacks, errors for moved/captured invalid state; tests with collections/algorithms (`filter`/`map`/`sort` callbacks).
- [ ] **Async/await (JS-style, typed, no GC):** `async` functions returning typed `Future<T>`/`Task<T>` (name Decision), `await` expression, `async` methods/closures; decide runtime model (event loop vs thread pool), ownership/Send-like rules across await, cancellation/error propagation, integration with `expected`/try-catch; tests for ordering, concurrency, borrowed data across await, native build behavior.
- [ ] **Typed JS-style objects:**
  - [ ] Object literal syntax with expected type, e.g. `rw object<int> cfg = { width: 800, height: 600 };`; shorthand `{ width, height }`, computed keys where types allow, nested object literals (`object<object<int>>`), trailing commas.
  - [ ] Decide mixed-type objects via future tagged `dynamic`/`Value`/union type vs keeping homogeneous `object<T>`; no implicit dynamic typing.
  - [ ] Object property methods/getters? keep `object<T>` map operations consistent; object destructuring (below).
- [ ] **Getters and setters:** JS-style typed accessors on classes, e.g. `public get fullName() -> string { ... }` / `public set age(int value) { ... }` (syntax Decision: `get name()` vs `int get name()`); property syntax `obj.name` invokes getter/setter; enforce `ro`/`rw` (`setter` requires `rw` receiver), borrow/ownership rules, no field/getter name collisions; getters cannot return dangling references; tests for chained access/clone/drop.
- [ ] **Destructuring, spread, defaults:**
  - [ ] Array/list/tuple destructuring: `let [a, b] = values;`, typed patterns, rest `[first, ...rest]`.
  - [ ] Object destructuring: `let { x, y as row } = point;` / `let { x = 0 } = obj;`; rename/default rules.
  - [ ] Function parameter destructuring/default parameters; spread `[...arr]` / `{ ...obj }` copy/move semantics, ownership/move vs explicit `clone` rules, partial-move interaction (see §4.2), destructuring owning fields/elements (likely clone-only unless partial moves approved).
- [ ] **Strings and template literals:**
  - [ ] Template literals with interpolation and multiline strings, e.g. `"Hello ${name}, total ${count}"` or backticks (syntax Decision); statically typed interpolation for printable/format-able types (no arbitrary object coercion).
  - [ ] Escapes/backticks/`${}` parsing, compile to efficient concat/format; define result ownership (owned `string`), borrow rules for interpolated values, UTF-8 byte semantics; integrate with future `string` stdlib formatting (pad/trim/split/join/contains/indexOf/replace etc.).
- [ ] **`try` / `catch` / `finally` and `throw` (JS-style requested):**
  - [ ] Decide exception/error model alongside `optional`/`expected`: syntax `try { ... } catch (Error e) { ... } finally { ... }`, typed errors (error union/class/interface), `throw` rules; no silently swallowed errors; define whether runtime failures/division/OOM/IO are catchable or only explicit errors.
  - [ ] Low-level behavior: stack unwinding vs error-return lowering, cleanup/drop correctness on throw/catch/finally/return, no double-free/leaks, native performance implications; `finally` runs on all exits; tests nested try/catch/finally, rethrow, ownership/drop.
- [ ] **Typecasting improvements:** keep checked function-style casts (`int(x)`, `u8(x)`, `float_64(x)`, etc.); decide optional `as` syntax (`x as i64`) and checked vs truncating semantics; safe casts (`tryCast`/`as?` to optional/expected) vs unsafe pointer casts in `unsafe`; tests for overflow/NaN/truncation and diagnostics.
- [ ] **Control flow expansion:** C++/JS-style `switch`/`case`/`default`/`break` (approved, no `match`); `do { } while (cond);`; ranged/collection loops `for (x of values)` / `for (x in ...)` with iterator integration (§5.2.1); labeled `break`/`continue`; ternary `cond ? a : b`; optional chaining `obj?.prop`/nullish `??` only if safe optional/null model approved; ensure loop scopes and cleanup/drop on all exits.
- [ ] **Standard library modules (generic, pure where feasible):** collections + iterators + algorithms (`find`, `filter`, `map`, `reduce`, `sort`, binary search, reverse, slices), string/math/formatting, file I/O/path, parsing/conversions, testing helpers; stdlib implemented with language-level generics once available, compiler intrinsics only for runtime primitives; tests/benchmarks/docs for all modules.
- [ ] **Tests/docs/examples:** for each JS-style ergonomic feature cover success, type/ownership/borrow failures, line-numbered diagnostics, native/JIT parity, memory cleanup (leaks/double-free), and update README/PLAN/tour/showcase/demo. Keep C++/JS syntax simple and predictable; avoid dynamic surprises.

- [ ] Formatting/printing helpers beyond `%g` default (precision/hex/bool/struct printing; user-defined formatting if approved).
- [ ] Convert compiler-backed stdlib to `.kav` source once feasible; document which functions are intrinsics.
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

### 7.0 World-class diagnostics (high priority, user-requested: Rust-like but more powerful)

> Goal: the compiler should teach while you program — every diagnostic states
> **what is wrong, why it is wrong, and exactly how to fix it**, with concrete
> code, multiple valid fixes where possible, and clear explanations of Kavon's
> ownership/borrow/move/type rules. Modeled on rustc quality, but richer/more
> proactive. Apply to parser, type checker, ownership/borrow checker, module
> resolution, codegen/runtime errors, and the future self-hosted compiler.

- [ ] **Structured diagnostics engine:** error code/category, severity (`error`/`warning`/`note`/`help`), file path + line + column, primary/secondary spans, source snippet with caret/underline, related labels, notes, and actionable `help:` suggestions; consistent formatting in JIT, `kavon build`, library files (`libs/file.kav:line:col`), and native runtime errors.
- [ ] **Explain what/why/how-to-fix for every diagnostic:** message says what happened, a note explains the rule/context (e.g. the value was moved at line N / borrowed as `&rw` at line M / field is `ro` / key type is not hashable), and one or more concrete fixes with before/after code; never just "syntax error" or a bare line number.
- [ ] **Fix suggestions + machine-applicable fixes:** suggest and where safe offer/applicable quick fixes: add/remove `rw`, use `clone(x)`, borrow `&x`/`&rw x`, add explicit cast, change type (`int` vs `float`), declare missing variable/function/import, use collection method (`get`/`set`/`push`/`add`), fix chained/mutability misuse, `clone(v[i])`, initialize field, add `return`, etc.; multiple fix options when ambiguous; `kavon fix`/LSP quick-fix integration later.
- [ ] **Ownership/borrow/move diagnostics with full traces:** report exact move/borrow sites with line/column spans, borrow kind, conflicting borrows, why value is unavailable/mutable/invalid, use-after-move paths through branches/loops, loop move effects, partial-move explanation, suggested borrow/clone/scope changes; deterministic and understandable for beginners.
- [ ] **Type/collection/generic diagnostics:** expected-vs-found types with source span on both, conversion hints (no implicit conversions), collection element/key/index errors, mutability/receiver hints, generic constraint failures with definition + instantiation site + missing capability/method, method/field "did you mean ...?" suggestions, module/named-export missing-name suggestions.
- [ ] **Parser/syntax diagnostics:** point at the exact token, expected tokens/list, unclosed delimiter/string hints, helpful recovery where safe (report multiple errors per compile, not just first if safe), no cascading noise; line+column for root and libraries.
- [ ] **Runtime diagnostics:** source line/column/context for bounds, empty pop/dequeue, missing map/object key, overflow/division/NaN, OOM, invalid input, null/unsafe failures; include operation and relevant values; optional stack traces in debug builds; still line-numbered concise format for tests (`runtime error: line N: ...` compatibility).
- [ ] **Error-code catalog + `kavon explain`:** stable error codes and detailed docs/examples for each; `kavon explain E####` prints rule, why, examples, fixes; every new feature/diagnostic adds tests for message, span, notes/help and exit code.
- [ ] **Tooling integration:** machine-readable diagnostics (`--json`) for editors/LSP/tests; spans/columns preserved through modules/imports/generics/macros; snapshot tests for diagnostics; future self-hosted compiler must match/beat Python compiler diagnostic quality via conformance tests.
- [ ] **"More powerful than Rust" proactive assistance:** explain-mode hints for teaching ownership/borrowing on first errors, suggest simpler/safer language constructs (e.g. `clone` vs borrow, `optional`/`expected` instead of abort, collection algorithm helpers, iterator/for-of alternatives), multiple refactoring options, cross-file/import fix suggestions, and recoverable multi-error reporting with clear prioritization.

- [ ] Split large `typechecker.py` and `codegen.py` into focused modules:
  - [ ] ownership/borrow analysis pass, type checker core, built-in module checkers
  - [ ] LLVM codegen core, ownership/drop/clone lowering, class/array/string codegen, builtin lowering
- [ ] Introduce a clearer checked-IR boundary between type checker and codegen if it simplifies later features.
- [ ] Add column numbers to diagnostics (and file names for root errors?) while preserving existing line-number API/tests or updating them deliberately.
- [ ] Improve error messages: suggestions (`use clone(x)`, `did you mean ...`), notes, multi-line spans, context lines.
- [ ] Add error-code catalog and tests for every diagnostic.
- [~] Seeded property/fuzz baseline added in v0.20 (`tests/test_memory_safety.py`); broader corpus/differential/CI fuzzing remains Pillar 6.
- [~] ASAN/UBSAN/Valgrind/glibc checks for current native features done v0.20 (strings, arrays, classes, partial moves, refs, collections, generics); optional/expected runs follow Pillar 4.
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
- [ ] Avoid re-parsing/re-checking built-in stdlib each compile (precompiled module cache when stdlib becomes `.kav`).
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

- [ ] Original user-supplied `example.kav` was never provided; current `example.kav` is a reconstructed v0.1-style example. Replace/verify if the original is supplied.
- [ ] Keep `showcase.kav`, `tour.kav`, `basics.kav`, and library examples updated with every syntax/ownership change.
- [ ] Add `showcase.kav` to automated example tests when convenient (currently verified manually).
- [ ] Add ownership/string churn to official benchmark suite (currently covered by a pytest memory bound + manual measurement).
- [ ] Keep test count and feature lists in `PLAN.md`, `README.md`, `TODO.md` synchronized.
- [ ] Update `PLAN.md` Step 9 and Section 7 decisions as features land.

---

## 11.5 Long-term vision: self-contained stdlib and self-hosted compiler (user goal)

> End goal (user): make Kavon capable enough that **remaining libraries are written in Kavon itself** and the **Kavon compiler is eventually written in Kavon itself** (self-hosting), removing the Python bootstrap dependency. This is a north-star goal; prerequisites from the pillars must land first.
>
> **Interim decision (user):** current compiler-backed stdlib is fine for now. Do
> not prematurely migrate it; first clean/complete the core (memory safety,
> generics, errors, modules, FFI/primitives). Once the base is clean and stable,
> rewrite all stdlib modules in Kavon source code and reduce compiler-backed
> code to a minimal intrinsic layer.

- [ ] **Pure Kavon standard library:** implement collections (`list`, `map/hashmap`, `set`, `stack`, `queue`, `object`, deque/linked list/priority queue/tree), iterators, algorithms (`find`/`filter`/`map`/`reduce`/`sort`/binary search), strings/formatting, parsing/conversions, math, file/path I/O, error/optional helpers in `.kav`/Kavon modules using language-level generics.
- [ ] **Minimal compiler/runtime intrinsic layer:** keep only true primitives/compiler-backed intrinsics (allocator/free, memory copy, I/O syscalls/C runtime hooks, LLVM/libm calls, platform primitives); document each intrinsic; user-facing features must not depend on compiler special-cases where generics/stdlib can express them.
- [ ] **Bootstrap prerequisites:** complete memory safety, generics, error handling, file I/O, strings/text input, collections/iterators, modules/exports, extern C/FFI, CLI/process/fs access, enough low-level control to implement lexer/parser/typechecker/codegen or target emission.
- [ ] **Self-hosted compiler stages:**
  - [ ] Stage 0: current Python+llvmlite compiler (reference implementation/tests).
  - [ ] Stage 1: Kavon compiler written in Kavon, built by Stage 0, producing native executables (LLVM via C FFI or own backend/IR emitter — decide architecture).
  - [ ] Stage 2: Stage 1 compiles its own Kavon source to produce Stage 2; verify Stage 1/2 behavior/tests match.
  - [ ] Stage 3 / bootstrap fixpoint: Stage 2 compiles Stage 3 and byte/behavior-equivalent output verified; reproducible build instructions.
- [ ] **Differential + conformance testing:** run full compiler test suite against Python compiler and self-hosted compiler; compare diagnostics, exit codes, generated binaries, ownership/borrow/memory tests; add fuzzing/CI.
- [ ] **Performance/robustness of self-hosted compiler:** compiler build time/RSS targets, large-project compilation, error recovery/diagnostics, no Python/venv needed to build Kavon once bootstrapped.
- [ ] **Self-contained distribution:** prebuilt Stage 2 binaries/toolchain release, stdlib packaged in Kavon source, docs/tour/demo/benchmarks rebuilt using self-hosted toolchain.
- [ ] **Keep simple C++/JS-style syntax + safety guarantees** throughout: no dynamic magic/GC; every new capability should make Kavon more capable for real systems/projects, not just add syntax.

## 11.6 Later — production hardening and ecosystem gaps (do after core roadmap)

> Backlog for after the core pillars/systems/self-hosting TODOs. Not immediate;
> keep here so these gaps are not forgotten before calling Kavon production-ready.

- [ ] **Tooling & ecosystem:** `kavon fmt`, `kavon lint`, LSP (completion/go-to-definition/hover/rename/diagnostics), debugger integration/debug info/stack traces, package/project manifest (`kavon.toml`), dependency manager/versioning, docs generator, REPL, `kavon init/new`; formal language specification (grammar + semantics), RFC/decision log, changelog.
- [ ] **Platform & build completeness:** Windows/macOS/ARM support, cross-compilation/`--target` CPU flags, static linking, shared libraries/plugins, ABI stability, reproducible/deterministic builds, CI matrix, installation/packaging/release binaries, symbol visibility/export tables, debug/strip flags, huge-codebase build robustness.
- [ ] **Security & correctness hardening:** fuzzing (lexer/parser/typechecker/codegen), property tests for borrow checker, ASAN/UBSAN/valgrind/glibc checks on native binaries, memory-safety audit of C FFI/inline asm/raw pointers/syscalls, compiler failure handling (huge files/deep recursion/malformed UTF-8), OOM/allocation-failure paths, overflow edge cases, unsafe boundary audit (aliasing/alignment/provenance/ABI).
- [ ] **Standard library breadth:** networking (sockets/HTTP), JSON/XML/TOML, regex, compression, date/time/timezones, crypto/hashing with security disclaimers, Unicode-aware strings (beyond byte-based), advanced formatting, graphs/tries/ordered maps/sets, file handles/streams, env/process/args, path utilities, fs watchers, SIMD/vector types, atomics/fences; concurrency runtime (threads, mutex/atomics, channels, async scheduler/event loop, cancellation/timeouts).
- [ ] **Compiler & language edge cases:** self-hosted bootstrap reproducibility + diagnostic parity; compiler performance/memory/incremental compilation/large project builds; module/package version resolution/conditional platform code; coherent error model (`optional`/`expected` vs `try/catch` vs runtime traps); generics coherence/constraints/nested & recursive instantiation/traits across modules; inheritance virtual drop/interfaces/object safety/method resolution; closure/lifetime/async captures across await/thread-safety/Send-like checks; consteval limits/termination/determinism; syntax/semantics versioning & migration policy.
- [ ] **Performance validation:** real-world benchmarks (large projects/parsers/IO/network/collections/strings/matrix/JSON), memory/RSS/leak benchmarks, allocator strategies/custom allocators, fair C++/Rust comparisons, compile-time/RSS tracking, LTO/PGO/`-O3`/target tuning/code-size analysis.
- [ ] **Documentation & community:** reference manual, tutorials, cookbook, example projects, testing guides, contribution guide, code of conduct, issue templates, release process, CI for tests/benchmarks/cross-platform artifacts.

## 12. Suggested implementation order (review-aligned)

1. **Complete memory safety** — local references/lifetimes, returned references, partial moves, custom Copy/Clone/Drop, borrow tests/sanitizers.
2. Pillar 2 — proper generics: 2A generic functions (v0.17), 2B generic classes (v0.18), 2C interfaces/constraints, 2D generic methods/inference, 2E generic collections stdlib (all completed v0.19).
3. **Complete collections** — deque/linked list/priority queue/tree, map/set iteration, iterators, sorting/searching/filtering algorithms, hash table improvements.
4. **Error handling** — `optional<T>`/`expected<T, E>`, propagation, migration of parsing/file/API failures.
5. **Systems capabilities** — file I/O, `io.input_line`/conversions, `extern "C"` + system libs, JS-style `export`/`from`/`as` modules + exported classes, raw memory/allocators/syscalls, inline asm, concurrency, cross-compilation/platform support.
6. **Performance validation + compiler quality** — large collections/string/matrix/memory benchmarks, verify array-sum/sum-loop gaps, split large typechecker/codegen modules, fuzz/sanitizers/CI, docs sync.
7. **Later/interleaved** — contracts (`pre`/`post`) and `consteval` once the four core pillars are stable; tools/ecosystem (LSP, formatter, package manifest, etc.).
8. **Long-term north star (§11.5)** — move remaining stdlib to pure Kavon modules (only true intrinsics left), then build a self-hosted Kavon compiler in Kavon with a verified bootstrap fixpoint, differential/conformance tests, compiler performance/robustness goals, and self-contained toolchain distribution.
