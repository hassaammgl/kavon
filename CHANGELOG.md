# Kavon Version History

All released development versions are tagged in git (`v0.11.0` … `v0.22.0`).
Restore a version with `git checkout v0.22.0` (or inspect with `git show v0.22.0`).

| Version | Commit | Highlights |
| --- | --- | --- |
| **v0.22.0** | current release | Pillar 3B: `for (x of collection)` / typed / `rw` loop variables, iterator protocol (`hasNext()`/`next()` or `iterator()` factory), stdlib container iterators, read-borrow invalidation, owning-element per-iteration cleanup, Pillar 3 completion dependency chain docs |
| **v0.21.0** | `83cb575` | Pillar 3A generic containers (`Deque`, `LinkedList`, `PriorityQueue`, `BinarySearchTree`), deterministic `OrderedMap`/`OrderedSet`, initial `ListIterator`/`MapIterator`, callback-free generic algorithms, qualified library class syntax (`collections.Deque<int>`), index-assignment memory-safety fix; expanded C++/Rust comparison benchmarks (`priority_queue`, `list_sort`, `string_churn`, `hash_map`) + benchmark validation tests; Pillar 3 split into 3A–3D |
| **v0.20.0** | `7e31f83` | Pillar 1E memory-safety verification baseline: glibc `MALLOC_CHECK_=3`, Valgrind memcheck, clang ASAN+UBSAN native matrix; borrow/move property and lexer/parser/typechecker fuzz tests; `build_sanitized_executable()` |
| **v0.19.1** | `9bb2359` | Pillar 2 follow-up fixes: expected-context inference for assignment/return/constructor (argument inference fallback, cast excluded); TODO debt cleanup; version/status sync |
| **v0.19.0** | `9e17b5e` | Pillar 2C interfaces/`where` constraints/capabilities and structural conformance; 2D generic methods, inference and cycle/shadow diagnostics; 2E pure-Kavon `collections` stdlib helpers and intrinsic boundary |
| **v0.18.0** | `b8cca47` | Pillar 2A generic functions + monomorphization (explicit/inferred type args, per-instantiation ownership/lifetimes, dedup, cycle diagnostics); 2B generic classes/constructors/methods/nested generics/lifecycle traits; cross-module library generics |
| **v0.16.0** | `19a6d68` | Pillar 1C returned references/lifetimes; 1D built-in `Copy`/`Clone`/`Drop` lifecycle traits and `void` functions; approved generics/interface syntax decisions documented |
| **v0.15.0** | `ddb5dcb` | Removed legacy `&T`/`&rw T` syntax; only `ref`/`rw ref` kept; tests/docs migrated |
| **v0.14.0** | `224a9d4` | `.kav`-only source/module migration; Pillar 1A local references + scoped borrow checker; Pillar 1B partial moves + loop move precision |
| **v0.11.0** | `bc8ca4e` | Initial Kavon compiler baseline: ownership/borrow basics, classes, arrays, compiler-backed collections (`list`/`map`/`set`/`stack`/`queue`/`object`), libraries, native build, optimizer, demo/tests/docs |

## Current status (v0.22.0)

- **749 tests passing**
- Completed: Pillar 1A–1E, Pillar 2A–2E, Pillar 3A–3B
- In progress / pending: Pillar 3C (callback algorithms), Pillar 3D (balanced trees + hash robustness), Pillar 4–6
- Benchmarks: 9 native comparison benchmarks (Kavon vs C++/Rust) with validation tests
- Checkpoint tags: see [`CHECKPOINTS.md`](CHECKPOINTS.md)
