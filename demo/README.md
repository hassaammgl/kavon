# Kavon demo — City Central Library

A working multi-file CLI program written in Kavon v0.11. It is a small library
management system: catalog listing, search by id, checkout, return, restock,
statistics, low-stock report, pending return reminders, and action history.

## Files

- `main.kav` — entry point, `Book` class, command menu, reporting functions.
- `libs/catalog.kav` — seed book titles/authors/categories/copies.
- `libs/stats.kav` — math helpers, percentage, clamp, safe sqrt, array sum.
- `libs/text.kav` — string helpers (repeat/pad/join/yes-no/separator).

Source files use the `.kav` extension only.

## Features used

- `import` + `libs/` modules (`catalog`, `stats`, `text`, plus built-in
  `io`, `math`, `string`)
- `const`, `rw`/`ro`, classes with methods, fixed arrays, nested blocks
- `list<Book>`, `map<string, int>`, `hashmap<int, int>`, `object<int>` /
  `object<string>`, `set<string>`, `stack<string>`, `queue<string>`
- ownership/moves, `clone`, `&`/`&rw` borrow parameters, chained calls
- `for`, `while`, `if`/`else if`/`else`, compound assignment, `++`
- `io.print`, `io.input_int`, `math.*`, `string.*`

## Run with JIT

From the repository root:

```bash
printf '1\n2\n1\n3\n1\n4\n1\n5\n1\n3\n6\n8\n9\n0\n' | \
  uv run python compiler.py run demo/main.kav
```

Input lines above mean: Catalog, Search book 1, Checkout book 1, Return book 1,
Restock book 1 (+3), Summary, process Pending request, show History, Exit.

## Build a standalone native binary

```bash
uv run python compiler.py build demo/main.kav -o demo/library
printf '1\n6\n0\n' | ./demo/library
```

The binary needs no Python, compiler, or project files at runtime.

## Menu

```text
1) Catalog  2) Search  3) Checkout  4) Return  5) Restock
6) Summary  7) Low stock  8) Pending requests  9) History  0) Exit
```
