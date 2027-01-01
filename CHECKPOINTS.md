# Kavon Checkpoints

Git checkpoint tags mark verified milestone states. Restore any checkpoint with
`git checkout <tag>` (use `git checkout master` to return), or inspect it with
`git show <tag>`.

| Checkpoint tag | Commit | Version | Milestone | Tests |
| --- | --- | --- | --- | --- |
| `checkpoint-pillar-1a-1b` | `224a9d4` | v0.14.0 | `.kav`-only sources + Pillars 1A local refs/borrow checker + 1B partial moves/loop precision | 1A/1B suites added (33 local-ref + 18 partial-move tests) |
| `checkpoint-pillar-1c-1d` | `da6823a` | v0.16.0 | Pillar 1C returned refs/lifetimes + 1D built-in Copy/Clone/Drop lifecycle traits | 656 |
| `checkpoint-pillar-2a-2b` | `b8cca47` | v0.18.0 | Pillar 2A generic functions/monomorphization + 2B generic classes/constructors/methods | 688 |
| `checkpoint-pillar-2c-2e` | `9e17b5e` | v0.19.0 | Pillar 2C interfaces/constraints + 2D generic methods/inference hardening + 2E generic collections stdlib | 713 |
| `checkpoint-pillar-2-complete` | `9bb2359` | v0.19.1 | Pillar 2 follow-up gaps: return/assignment/constructor expected-context inference + TODO debt cleanup | 714 |
| `checkpoint-pillar-1e` | `7e31f83` | v0.20.0 | Pillar 1E memory-safety verification: glibc/Valgrind/ASAN+UBSAN native matrix + borrow/move properties + fuzz | 722 |
| `checkpoint-pillar-3a` | `9c6ced0` | v0.21.0 | Pillar 3A generic containers/ordered collections/iterators/algorithm baselines + qualified library class support + index-assignment memory-safety fix | 730 |
| `checkpoint-pillar-3-plan` | `f3a2869` | v0.21.0 | Pillar 3 split into sequential batches 3A–3D (3A complete, 3B/3C baselines, 3D pending) | 730 |

## Current status

- Branch: `master`
- Version: **v0.22.0** — 749 tests passing
- Completed: Pillar 1A–1E, Pillar 2A–2E, Pillar 3A–3B
- In progress: Pillar 3C (callback-based standard algorithms; see dependency chain in `TODO.md`)
- Pending: Pillar 3D (balanced trees + hash-table robustness), Pillar 4–6, advanced Pillar 2 caveats
- Version history and all version tags: see [`CHANGELOG.md`](CHANGELOG.md) (`v0.11.0` … `v0.22.0`)

## Standard verification

```bash
uv run pytest -q
uv run pytest -q tests/test_memory_safety.py
```

New checkpoint tags should only be added after the full test suite (and the
memory-safety matrix when relevant) passes; update this table with commit,
version, scope, and test count.
