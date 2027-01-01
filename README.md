# Kavon

Version 0.22 of a low-level programming language with Rust-like safety,
C++/JavaScript-style syntax, and native code generation through LLVM
(`llvmlite`).

The long-term plan lives in [PLAN.md](PLAN.md), the detailed remaining-work
checklist lives in [TODO.md](TODO.md), and version history/release notes live in
[CHANGELOG.md](CHANGELOG.md) (git version tags `v0.11.0` … `v0.22.0`; milestone
checkpoints in [CHECKPOINTS.md](CHECKPOINTS.md)).

## Native executables (v0.5+)

```bash
uv run kavon build program.kav -o program   # native binary, default -O2
./program
```

`build` compiles the source to LLVM IR, emits a native object file (PIC), and
links it with the system linker driver (`clang`, `cc`, or `gcc`) against the
system C library and `-lm`. The result is a standalone native executable (ELF
on Linux): **no Python, compiler, uv, or project files are needed to run it**.
The binary runs at native speed and only needs the normal system runtime
libraries, like a C/Rust binary.

- `main()`'s return value becomes the process exit code (`return 0` = success).
- The binary prints only what the program prints with `io.print`; it does not
  print the return value (C/C++ behaviour).
- `-o <output>` / `--output <output>` sets the output path; without it the
  compiler writes `a.out` in the current directory.
- Optimization: `-O0`, `-O1`, `-O2` (default), `-O3`. From v0.6,
  LLVM's default per-module IR optimization pipeline runs at the selected
  level before target-machine codegen (the JIT `run` path also optimizes).
- `build` is silent on success; compile errors and linker errors are printed as
  `error: ...` with a non-zero exit code.
- The linker driver is needed only at build time. The built executable has no
  Python dependency.

Quick JIT running is still available for development (it prints the return
value after the program output):

```bash
uv run kavon run program.kav   # JIT, prints main's return value
uv run kavon program.kav       # legacy shorthand for `run`
```

Example with `basics.kav` (which returns `40`):

```bash
uv run kavon build basics.kav -o basics
./basics
# sum 40 max 7 sqrt 4
# echo $?  ->  40

uv run kavon run basics.kav
# sum 40 max 7 sqrt 4
# 40
```

## Current language (v0.22)

### Types

| Type | Meaning |
| --- | --- |
| `int` | signed 32-bit integer (default integer literal type) |
| `int_64` | signed 64-bit integer |
| `float` | IEEE 754 32-bit floating point (default float literal type) |
| `float_64` | IEEE 754 64-bit floating point |
| `bool` | `true` / `false` |
| `string` | owned, immutable, move-only UTF-8 byte string |

There are no implicit conversions. Integer literals take their type from
context (`int` or `int_64`); float literals take their type from context
(`float` or `float_64`). An integer literal never becomes a float literal:
write `1.0`, not `1`, for a float.

### Declarations

```text
int x = 10;              // read-only (ro) by default
ro float ratio = 1.5;    // explicit read-only
rw int count = 0;        // mutable
const int LIMIT = 100;   // compile-time constant (global or local)
```

`const` values are evaluated at compile time from literals, other constants
(including imported constants such as `math.PI`), operators, and casts. Global
constants are visible only after their declaration. Function calls in constant
initializers are not allowed yet.

### Operators and casts

- Arithmetic: `+`, `-`, `*`, `/` on numeric operands of the same type; `%` on
  integer operands only.
- Comparisons: `==`, `!=`, `<`, `>`, `<=`, `>=` return `bool`. `==` and `!=`
  also work on `bool` and `string`; ordering comparisons do not work on strings.
- Logical: `&&`, `||` (short-circuit), and `!` on `bool`.
- Unary minus: `-` on numeric values.
- Conditions in `if`, `while`, and `for` must be `bool`.
- Explicit casts: `int(x)`, `int_64(x)`, `float(x)`, `float_64(x)`, `bool(x)`.
  Float-to-int casts truncate toward zero and trap for NaN or out-of-range
  values. Strings, classes, and arrays cannot be cast.

Division by zero, `MIN / -1`, and float division by zero trap at run time
instead of producing undefined behavior; the same misuse in a `const` is a
compile-time error.

### Ownership, moves, and borrows

- **Copy values:** `int`, `int_64`, `float`, `float_64`, `bool`, and classes or
  arrays built only from Copy values (e.g. `Point` with `int` fields,
  `int[]`). Assigning/passing them copies the value.
- **Move-only values:** `string` is an owning heap string and moves by default;
  classes and arrays containing a `string` are move-only too. Initializing,
  assigning, returning, or passing a move-only value by value transfers
  ownership; using the old variable afterwards is a compile error (`use of
  moved value`).
- **`clone(x)`:** explicit copy for strings, arrays, and classes (also allowed
  for Copy values). `clone(u.name)` and `clone(values[i])` copy fields/elements
  without moving them out. Classes can customize cloning and dropping with
  `implements Clone` / `implements Drop` (see lifecycle traits below).
- **Partial moves:** owning class fields and literal-indexed array/list
  elements can be moved out (`string s = u.name;`), zeroing the moved slot;
  dynamic-index/object-property/bare-method-field moves and moving out of
  borrowed references still require `clone(...)`. See Partial moves below.
- **Borrowing (`ref` / `rw ref`):** `ref T` is a read-only borrow and
  `rw ref T` is a mutable borrow. Calls auto-borrow lvalue arguments according
  to the parameter type:

```text
import io;
import string;

int add(ref int a, ref int b) { return a + b; }
int inc(rw ref int value) { value = value + 1; return value; }
int size(ref string text) { return string.length(text); }
int sum(ref int[] values) {
    rw int total = 0;
    for (rw int i = 0; i < values.length; i++) {
        total += values[i];
    }
    return total;
}

int main() {
    rw int v = 1;
    inc(v);                             // mutable borrow (auto-borrowed)
    int[] xs = [1, 2, 3];
    string s = "hello";
    io.print(add(v, v), sum(xs), size(s));
    return v;
}
```

- A `ref T` parameter takes a borrowable lvalue (variable, field, array/list
  element, or local reference); `rw ref T` requires a mutable place (`rw`
  variable, writable field/element, or `rw ref` reference). Literals and
  temporary expressions cannot be borrowed. Multiple read-only borrows of the
  same place are allowed; a mutable borrow must be the only borrow of that
  place in the call.
- Reference parameters can be scalars, `string`, classes, arrays (`ref int[]`
  carries the runtime length), and collections. Methods implicitly borrow their
  receiver; read-only methods borrow it read-only, `rw` methods mutably.
  Built-ins (`io.print`, `string.*`) borrow string arguments rather than moving
  them.
- User functions taking `string` **by value** consume the argument; use
  `ref string` (and `clone(...)` if returning an owned copy) to borrow instead.
#### Partial moves (v0.13)

```text
class User {
    rw string name;
    int score;
}
int main() {
    rw User u = User("Ali", 7);
    string name = u.name;      // moves u.name out; u.score/u.other still usable
    // string again = u.name;  // error: use of moved value 'u.name'
    u.name = "Bob";            // reinitializes the moved field (rw required)
    string again = u.name;     // allowed again
    return 0;
}
```

- Owning fields of classes and literal-indexed elements of fixed arrays/lists
  can be moved out (`u.name`, `u.point.x`, `arr[0]`, `items[0].label`). The
  moved slot is zeroed so later drops/overwrites are safe.
- Moved paths are tracked precisely: `u.other` remains usable after moving
  `u.name`; `arr[1]` remains usable after moving `arr[0]`; assigning/reinitializing
  the moved path clears its moved state. Assigning a whole partially-moved
  variable/field also reinitializes it (old zeroed slots drop safely).
- Using a partially-moved value as a whole is rejected (`use of partially moved
  value 'u'`), as is moving/cloning/borrowing it; use only unaffected fields/
  elements until reinitialized. Branch moves merge conservatively.
- Loop move analysis is path-sensitive: moving and reinitializing a value inside
  a `for`/`while` body (or a `for` step) is valid after the loop; conditional
  moves without reinitialization, `break`/`continue` after a move without
  reinitialization still leave it moved after the loop.
- Dynamic-index element moves (`a[i]`), object/map property moves, and bare
  class-field moves inside methods remain clone-only (`use clone(...)`), as do
  moving out of borrowed references/local refs. Copy types are not affected.

#### Local references (v0.15 `ref` syntax)

```text
int main() {
    rw int x = 10;
    if (true) {
        ref int r = x;          // read-only local reference
        rw ref int w = x;       // mutable local reference (x must be rw)
        w = 20;
        w += 5;
    }
    return x;                   // 25
}
```

- Syntax: `ref T name = place;` (read-only) and `rw ref T name = place;`
  (mutable; target `rw` required). The initializer must be a plain place (no
  `&` marker). The reference binding itself is not rebound; assigning to a
  `rw ref` writes through to its target, while assigning to a `ref` is rejected
  (`read-only reference`).
- Targets can be variables, class fields (`rw ref int px = p.x;`), fixed-array/
  list elements (`rw ref int x = a[0];`), whole fixed arrays
  (`rw ref int[] r = nums;`), collections, classes, and nested chains
  (`rw ref list<int> items = bag.items;`).
- Borrow checker checks across lexical scopes, blocks, `if` branches, `while`/
  `for` bodies, `for` init/step scopes, and calls. Multiple read-only borrows
  are allowed; a mutable borrow is exclusive. Reading, mutating, moving,
  re-borrowing, or passing to conflicting calls while borrowed is rejected with
  line-numbered errors such as `cannot change 'x' while it is borrowed` or
  `cannot use 'x' while it is mutably borrowed`.
- Disjoint class fields (`rw ref int r = p.x;` vs `p.y`) and literal-indexed
  array/list elements (`rw ref int r = a[0];` vs `a[1]`) are allowed. Borrows
  automatically end when the reference variable's block/loop scope exits.
  References never own their targets, so no extra drop/free happens; assigning
  through a `rw ref` reference to an owning target drops the old target value
  before storing the new one.
- Passing local references to reference parameters works via auto-borrow
  (`get(r)`). Local references can be reborrowed as child references
  (`ref int r2 = r;`, `rw ref int w2 = w;`); the child borrow lasts until its
  scope exits and blocks conflicting writes through its parent while active.
- Old `&T` / `&rw T` / `&x` / `&rw x` syntax has been removed; use `ref` /
  `rw ref` everywhere.

#### Returned references and lifetimes (v0.16)

```text
ref int first(ref int[] values) {     // single reference input: lifetime elided
    return values[0];
}

ref<a> int pick(ref<a> int a, ref<a> int b) {   // explicit symmetric lifetime
    if (a > b) { return a; }
    return b;
}

rw ref int first_mut(rw ref int[] values) {
    return values[0];
}

int main() {
    rw int[] xs = [4, 9];
    int v = first(xs);                // returned ref auto-dereferences for reads
    if (true) {
        ref int held = first(xs);     // binding extends the borrow of xs
        if (held != 4) { return 0; }
    }
    xs[0] = 10;                       // allowed after held's scope exits
    if (true) {
        rw ref int w = first_mut(xs);
        w = 20;                       // writes through to xs[0]
    }
    return pick(xs[0], xs[1]) + v;   // 20 + 4 = 24
}
```

- Functions and methods may return `ref T` or `rw ref T`. The returned value is
  a non-owning reference with no runtime lifetime overhead; reading through it
  auto-dereferences, while binding it to `ref T r = call(...)` /
  `rw ref T r = call(...)` extends the borrow over the source argument until the
  local reference's scope exits. Direct reads (`int v = first(xs);`,
  `first(xs) + 1`, `box.get().field`) borrow only for that expression, so the
  source can be mutated afterwards.
- **Elision:** a function with exactly one reference parameter ties the returned
  reference to that parameter automatically. A method with no reference
  parameters ties it to its receiver (`self`); a method with one reference
  parameter ties it to that parameter. Use an explicit lifetime when there are
  multiple reference inputs: annotate the matching reference parameters and the
  return type with the same label, e.g. `ref<a> T pick(ref<a> T a, ref<a> T b)`.
  Methods can use `ref<self> T` to tie the result to their receiver.
- **Safety rules:** returning a reference to a local variable, a field/element
  of a local value, a literal, a temporary, or the result of a read-only place
  as `rw ref` is a compile error. Returning a reference that does not originate
  from the declared input lifetime is rejected, and binding a returned reference
  records the appropriate read-only/mutable borrow on the caller's source place
  (`cannot change ... while it is borrowed`).
- Returned references work through branches, loops, method chains, array/list
  elements, fixed arrays (`ref int[]`), and imported user libraries. References
  stored in class fields or collections, local lifetime annotations, and
  explicit lifetime parameters on generic/class definitions remain future work.
- Method return syntax: a leading `ref`/`rw ref` on a class member is the return
  type (`ref<self> int get()`), while `rw rw ref<self> int getMut()` declares a
  `rw` receiver that returns a mutable reference; `rw ro ref<self> int get()`
  declares a `rw` receiver returning a read-only reference.

#### Lifecycle traits: Copy, Clone, Drop (v0.16)

```text
import io;
import string;

class Handle implements Clone, Drop {
    rw int id;
    string label;

    Handle clone() {                       // custom Clone hook (read-only, 0 params)
        return Handle(id + 1, string.concat(label, "*"));
    }

    rw void drop() {                       // Drop hook (void, 0 params; rw optional)
        io.print("close", id, label);
    }
}

int main() {
    Handle a = Handle(1, "a");
    Handle b = clone(a);                   // calls Handle.clone
    io.print(a.id, b.id, a.label, b.label);
    return 0;                              // b drops, then a
}
```

- Classes can opt into built-in lifecycle traits with
  `class Name implements Copy, Clone, Drop { ... }` (each trait optional;
  duplicates and unknown traits are compile errors).
- **`Copy`** marks an explicitly copyable value class. It is only valid when
  every field is itself a Copy type (`int`, `int_64`, `float`, `float_64`,
  `bool`, arrays/copy classes of those); owning fields such as `string`,
  collections, or custom Drop resources are rejected. `Copy` cannot be combined
  with `Drop` or a custom `clone` method; copying is a plain value copy.
- **`Clone`** enables cloning. Without a custom method, `clone(x)` uses the
  derived structural deep clone (including strings, collections, arrays, and
  nested classes). Define `X clone()` (no parameters, read-only, returns `X`) to
  customize it; `clone(x)` dispatches to that method, and nested clones through
  class fields/arrays/lists/maps also call custom hooks.
- **`Drop`** makes a class a move-only resource. Automatic cleanup runs exactly
  once for each live value at scope exit, overwrite/reassignment, loop/branch
  exit, temporary discard, and collection/array/map element drop. Define
  `void drop()` or `rw void drop()` (no parameters, returns `void`) to run the
  hook; the hook runs before the class's owning fields are dropped in field
  declaration order. Moved-from values are marked dead so their source cleanup
  does not run the hook again. Calling `.drop()` directly is a compile error.
- A class implementing `Drop` is not copyable and cannot be cloned unless it
  also implements `Clone`; use `clone(x)` for an independent copy.
- `void` functions and methods are supported (including `return;`): use them
  for hooks and side-effect-only helpers. `void` cannot be used for variables,
  fields, or parameters.

#### Generic functions (v0.17, Pillar 2A)

```text
T identity<T>(T value) {              // one type parameter
    return value;
}

T pick<T, U>(T first, U second) {     // multiple type parameters
    return first;
}

T add<T>(T a, T b) {                  // body is checked per concrete type
    return a + b;
}

int main() {
    int a = identity<int>(5);         // explicit type argument
    int b = identity(7);              // inferred from the argument
    int_64 c = identity<int_64>(9);   // separate specialized instance
    int d = pick(3, "x");             // inference binds T=int, U=string
    return a + b + int(c) + d + add(1, 2);
}
```

- Generic functions use `ReturnType name<T, U>(params)` syntax; type
  parameters may appear in parameter, return, local, fixed-array, collection,
  reference, and returned-reference types. Explicit call type arguments use
  `name<int>(...)`, including on imported modules
  (`util.identity<int>(5)`); when type arguments are unambiguous they can be
  inferred from the call arguments (`identity(7)`, `pick(3, "x")`). Explicit
  type arguments override inference; missing/ambiguous type arguments and
  conflicting inferred types are compile errors.
- Functions are **monomorphized**: each concrete type combination gets one
  specialized LLVM function with a deterministic mangled name
  (`$fn$identity$g$int`), repeated/duplicate instantiations are deduplicated,
  and there is no runtime type-erasure or dispatch overhead. Normal recursive
  calls are allowed; growing cyclic instantiations are rejected with a chain
  showing the cycle.
- Generic bodies are type-checked and code-generated per concrete
  instantiation, so Copy/move/borrow/clone/drop rules (`string`, classes,
  collections, custom `Drop` hooks) apply to the concrete type. Errors in a
  generic body report the generic definition line and the call/instantiation
  line.
- Generic functions work across imported user libraries, including generics
  that call other generic/non-generic functions and use library-internal
  classes. Generic methods, `interface`/`where` constraints, and stdlib
  migration are the remaining Pillar 2 batches (2D–2E).

#### Generic classes (v0.18, Pillar 2B)

```text
class Box<T> {
    T value;
    T get() { return value; }
    Box<T> replace(T next) { return Box<T>(next); }
}

class Pair<K, V> {
    K first;
    V second;
}

class Outer<T> {
    Box<T> inner;               // generic class fields and nested generics
}

int main() {
    Box<int> a = Box<int>(5);    // explicit class type arguments
    Box<int> b = Box(7);         // inferred from constructor argument
    Pair<int, string> p = Pair(1, "x");
    Box<Box<int>> nested = Box(Box(9));
    return a.get() + b.get() + p.first + nested.get().get();
}
```

- Generic classes use `class Name<T, U> { ... }` syntax; type parameters may
  appear in fields, method parameters/returns, locals, fixed arrays,
  collections, references, and nested generic types such as `Box<Box<int>>`
  or `list<Box<int>>`. Generic class types work in variables, function
  signatures, class fields, parameters, returns, and constructors.
- Constructors accept explicit type arguments (`Box<int>(5)`) or infer them
  from field arguments (`Box(7)`, `Pair(1, "x")`, `Box(Box(9))`) when
  unambiguous; explicit arguments override inference. Missing/conflicting
  inference, wrong type-argument arity, unknown type arguments, and bare
  generic class types are rejected with definition/use line diagnostics.
- Each concrete specialization is a separate **monomorphized** LLVM class with
  deterministic mangled methods (`Box$g$int.get`), deduplicated across uses
  and including fields, constructors, methods, nested generic fields, and
  cross-module library-internal generic classes. Copy/move/borrow/clone/drop
  and lifecycle-trait validation (`Copy`, `Clone`, `Drop`) are instantiated per
  concrete type: e.g. `Box<int>` can implement `Copy`, while `Box<string>`
  fails Copy validation; custom `Box<T> clone()` and `Drop` hooks work with
  `MALLOC_CHECK_=3`-clean native builds.
- Direct self-referential value fields and growing recursive generic class
  instantiations are rejected as cyclic generic class instantiations.

#### Interfaces, constraints, and generic methods (v0.19, Pillar 2C–2D)

```text
interface Show {
    int show();
}

class Counter implements Show {
    int value;
    int show() { return value; }
}

T maxv<T>(T a, T b) where T: Ordered { if (a > b) { return a; } return b; }

class Converter {
    int base;
    U convert<U>(U extra) where U: Numeric { return extra; }
}

int printShow<T>(ref T value) where T: Show { return value.show(); }
```

- Interfaces declare body-less method signatures (`interface Show { int show(); }`);
  classes use `implements` and are checked structurally for method names,
  parameters, return types, and receiver `rw`/read-only mutability. Interfaces
  are compile-time constraints only: calls are monomorphized through concrete
  methods with no vtable/type-erasure overhead.
- `where T: Capability, ...` clauses work on generic functions, generic
  classes, and generic methods. Built-in capabilities: `Copy`, `Clone`, `Drop`,
  `Equatable`, `Ordered`, `Numeric`, `Printable`; user interfaces are also
  capabilities. Missing body operations (e.g. `+` without `Numeric`) are
  rejected at the generic definition; violated constraints are rejected at
  instantiation with generic definition + call-site lines.
- Generic methods work on generic and non-generic classes:
  `U convert<U>(U extra)` / explicit `obj.convert<int>(...)` / inferred
  `obj.convert(...)`, expected assignment/return/constructor-context inference where unambiguous (cast context excluded),
  self-calls, recursion, constraints, deduplicated specialized LLVM methods,
  and cross-module library-internal classes. Method type parameters cannot
  shadow class type parameters; cyclic generic method instantiations are
  rejected.
- While constraints are declared, undeclared type parameters keep template-like
  per-instantiation operation checking for backward compatibility.

#### Generic standard-library helpers (v0.19, Pillar 2E)

- Import `collections` to use pure-Kavon generic helpers over the built-in
  collection runtime intrinsics: `firstOr`, `indexOf`, `contains`, `sumWith`,
  `maxValue`, `reverse`, `mapContains`, `mapGetOr`, `stackPeekOr`,
  `queuePeekOr` (written in `src/kavon/stdlib/collections.kav`, with `where`
  constraints such as `Clone`/`Equatable`/`Ordered`/`Numeric`/`Copy`).
- The built-in `list`/`map`/`set`/`stack`/`queue`/`object` storage and
  allocation/copy/hash/libm/C runtime operations remain true runtime
  intrinsics; user-facing algorithms are now writable with language-level
  generics and constraints without adding compiler special cases.

#### Collections, containers, iterators, and algorithms (v0.22, Pillar 3A–3B complete; 3C baseline)

```text
import collections;

int main() {
    rw collections.Deque<int> d = collections.newDeque();
    d.pushBack(2); d.pushFront(1);

    rw collections.PriorityQueue<int> pq = collections.newPriorityQueue();
    pq.push(3); pq.push(1);           // pq.pop() -> 1

    rw collections.BinarySearchTree<int> tree = collections.newBinarySearchTree();
    tree.insert(5); tree.insert(2); tree.insert(8);
    if (!tree.contains(5) || tree.min() != 2) { return 0; }

    rw collections.OrderedMap<string, int> m = collections.newOrderedMap();
    m.set("b", 2); m.set("a", 1);     // keys() -> ["b", "a"] insertion order

    rw list<int> xs = [3, 1, 2];
    collections.sort(xs);             // stable insertion sort (Ordered + Copy)
    list<int> part = collections.slice(xs, 0, 2);
    rw collections.ListIterator<int> it = collections.listIterator(part);
    rw int total = 0;
    while (it.hasNext()) { total += it.next(); }
    return total;
}
```

- Generic containers in `collections` are pure-Kavon generic classes: `Deque<T>`,
  `LinkedList<T>` (`Clone`), `PriorityQueue<T>` (binary min-heap, `Ordered + Copy`),
  and `BinarySearchTree<T>` (`Ordered + Equatable + Copy`, index-based nodes with
  insert/contains/min/max/remove/in-order `toList`). Factories: `newDeque`,
  `newLinkedList`, `newPriorityQueue`, `newBinarySearchTree`, `newOrderedMap`,
  `newOrderedSet`.
- Deterministic ordered collections: `OrderedMap<K,V>` and `OrderedSet<T>` preserve
  insertion order and expose `keys`/`values`/`entries` (MapEntry<K,V>), while
  built-in `map`/`set` are documented unordered.
- Iterator protocol and `for ... of`: `for (int x of values)` (typed),
  `for (x of values)` (inferred), and `for (rw int x of values)` (mutable loop
  variable). Works on fixed arrays, `list`, `set`, `stack`, `queue` (elements),
  `map`/`object` (keys), and custom classes exposing `hasNext()`/`next()` or an
  `iterator()` factory. Owning elements are cloned per iteration and dropped at
  iteration end; `break`/`continue`/`return` clean up correctly. Iterating an
  lvalue collection read-borrows it for the loop, so mutating/moving it inside
  the body is a compile error and it becomes mutable again after the loop.
  Stdlib containers expose `iterator()`; `ListIterator<T>` and `MapIterator<K,V>`
  own detached snapshots/lists, so mutating the original collection does not
  affect active iteration. Built-in `map`/`set` iteration order is unordered;
  `OrderedMap`/`OrderedSet`/`BinarySearchTree` iterate deterministically.
- Generic algorithms: `find`, `contains`, `indexOf`, `slice`, `take`, `sort`,
  `binarySearch`, `reverse`, `sumWith`, `maxValue`, `firstOr`, `mapContains`,
  `mapGetOr`, `stackPeekOr`, `queuePeekOr`. `filter`/`map`/`reduce` callbacks wait
  for function types/closures.
- Library classes and interfaces can now be named and constructed with
  qualified syntax (`module.Type<T>`, `module.Type<T>(...)`), enabling stdlib
  generic container classes from root programs; explicit `export`/named imports
  and privacy remain Pillar 5 module work.

#### Memory-safety verification (v0.20, Pillar 1E)

- `tests/test_memory_safety.py` continuously verifies memory safety on native
  binaries for strings, fixed arrays, partial moves, dynamic collections
  (`list`/`map`/`set`/`stack`/`queue`/`object`), classes with `Clone`/`Drop`,
  local/returned references/lifetimes, generics, and implicit-void cleanup:
  - glibc `MALLOC_CHECK_=3` + `MALLOC_PERTURB_`
  - Valgrind memcheck (`--leak-check=full`, definite leaks/errors fail);
    automatically skipped if Valgrind is unavailable/unusable on the host
  - clang ASAN+UBSAN (`-fsanitize=address,undefined`, leak detection, UBSAN halt)
- `kavon.native.build_sanitized_executable(source, output, ...)` compiles the
  generated LLVM IR with clang sanitizers for repeatable local/CI checks.
- Deterministic borrow-overlap/read-write matrices, partial-move state-sequence
  property tests (60 seeded sequences), and 200-case lexer/parser/typechecker
  fuzz checks ensure malformed input raises only `CompileError`, never internal
  crashes.

### Libraries

Libraries are imported by name and accessed through their namespace:

```text
import math;
import string;
import io;
import mylib;

int main() {
    string greeting = string.concat("hello", "!");
    io.print(greeting, math.sqrt(9.0));
    return 0;
}
```

**Resolution:** `import name;` looks for `<project>/libs/<name>.kav`, where
`<project>` is the directory containing the file passed to the compiler. If no
such file exists, the compiler-provided built-in modules `math`, `string`, and
`io` are used. If a project has `libs/math.kav`, it overrides the built-in
`math` module. Missing libraries and circular imports are compile errors.

**User libraries:** any `.kav` file in `libs/` may contain top-level functions
and constants (and internal classes). Libraries do not need `main` and may
import other libraries. Only functions and constants are exported; classes
inside a library are usable by that library's own functions but are not
accessible to importers. Imported module names cannot be redeclared in the
importing file. Errors inside a library include the file name, for example
`libs/utils.kav: line 4: ...`.

Source files use the **`.kav`** extension only (`.my` files are rejected and
legacy `.my` libraries are not loaded).
There is no `from ... import`, import alias, nested library directory, or
re-export syntax yet. `import` is top-level only. Imported functions and
constants must always be qualified (`math.sqrt`, `mylib.answer`); unqualified
names are not imported.

#### Built-in `math` module

| Function | Types | Result |
| --- | --- | --- |
| `math.abs(x)` | one numeric type | same type; integer `MIN` traps |
| `math.min(a, b)`, `math.max(a, b)` | two values of the same numeric type | same type |
| `math.sqrt(x)` | `float` or `float_64` | same type |
| `math.pow(x, y)` | two values of the same float type | same type |
| `math.floor(x)`, `math.ceil(x)` | `float` or `float_64` | same type |
| `math.sin(x)`, `math.cos(x)`, `math.tan(x)` | `float` or `float_64` | same type |

Constants: `math.PI` and `math.E`, both `float_64`.

```text
import math;
float_64 p = math.pow(2.0, 10.0);   // 1024.0
float r = math.sqrt(2.0);
```

#### Built-in `string` module

| Function | Meaning |
| --- | --- |
| `string.length(s)` | byte length as `int` |
| `string.isEmpty(s)` | `true` when length is zero |
| `string.equals(a, b)` | content equality (`a == b` also works) |
| `string.compare(a, b)` | `-1`, `0`, or `1` by lexicographic byte order |
| `string.concat(a, b)` | new string containing `a` followed by `b` |
| `string.charAt(s, i)` | one-byte string at index `i`; out-of-range traps with a runtime error |
| `string.substring(s, start, length)` | new substring; invalid ranges trap with a runtime error |

String lengths and indexes are **byte-based**: `string.length("é")` is `2`.
`concat`, `charAt`, and `substring` return newly owned strings; every `string`
value (including literals and constants when materialized) owns heap memory and
is freed automatically when its variable/field/element goes out of scope or is
overwritten. Out-of-range errors print a line-numbered message to stderr and
exit with status 1.

String literals support `\n`, `\t`, `\r`, `\\`, and `\"`. Strings can be stored
in variables, fields, and arrays, passed to functions, and returned. There is no
`+` concatenation or indexing syntax yet; use the `string` module.

#### Built-in `io` module

```text
import io;

io.print(1, "two", true, 1.5, int_64(5000000000));
int a = io.input_int();
int_64 b = io.input_int_64();
float c = io.input_float();
float_64 d = io.input_float_64();
```

- `io.print(...)` is a statement. Values are separated by one space and the
  line ends with a newline. Supported values: `int`, `int_64`, `float`,
  `float_64`, `bool`, `string`. Integers print in decimal, bools as
  `true`/`false`, floats with C-style `%g`, strings as-is. Output is flushed
  after every call. `io.print` has no value, so it cannot be used in an
  expression.
- Input functions read one whitespace-separated token. EOF or invalid input
  prints `runtime error: line N: invalid input for io.input_int` (with the
  actual function name) to stderr and exits with status 1.

> Note: global `print(...)`, `input_int()`, `abs()`, `min()`, `max()`, and
> `sqrt()` were removed in v0.4. Use `io.print`, `io.input_*`, and `math.*`.

### Control flow

```text
if (x > 0) {
    ...
} else if (x == 0) {
    ...
} else {
    ...
}

while (condition) {
    ...
}

for (rw int i = 0; i < 10; i++) {
    if (i == 3) {
        continue;
    }
    if (i == 8) {
        break;
    }
}
```

- `for (init; condition; step)` supports declarations or assignments in the
  initializer, and any clause may be empty (`for (;;)`). `for`-loop variables
  are scoped to the loop.
- `break` and `continue` work in `while` and `for`.
- `++` and `--` (prefix or postfix) and compound assignments (`+=`, `-=`, `*=`,
  `/=`, `%=`) work on numeric variables, fields inside methods, and `for` steps.
  They are statement-level operations, not general expressions. They are not
  yet supported directly on `p.x` or `a[i]`; write `p.x = p.x + 1` or
  `a[i] = a[i] + 1`.
- Function and method calls can be used as statements (`p.bump(1);`,
  `io.print(...);`); the result is discarded.

### Classes

```text
class Point {
    rw int x;
    rw int y;
    int sum() {
        return x + y;
    }
    rw int bump(int d) {
        x += d;
        return x;
    }
}

int main() {
    rw Point p = Point(3, 4);
    p.x = 10;
    p.bump(1);                 // statement call
    return p.sum();            // 15
}
```

- Classes are C++-style value types: assignment and initialization copy the
  whole object when it contains only Copy fields, and move it when it contains
  a `string` field. There is no `new`, GC, inheritance, `private`, `static`, or
  custom constructor yet.
- Fields use normal mutability rules (`rw` or default read-only) and may be
  scalar types or `string`. The constructor is automatic in field order:
  `Point(3, 4)`. A method returning its own `string` field must use
  `clone(name)`; `io.print(u.name)` borrows it without moving.
- Inside methods, fields and other methods of the same class are accessed by
  bare name. Methods without `rw` are read-only; `rw` methods may modify `rw`
  fields and can only be called on `rw` objects. Field mutation from outside
  requires a `rw` object and a `rw` field: `p.x = 10;`.
- Classes can be used as function/method parameters and return types, fields of
  other classes, and array/list elements (nested member/index chains such as
  `p.point.x` work). Methods may return references to their fields with
  `ref<self> T` / mutable method returns (see returned references and lifecycle
  traits above).
- Classes defined inside project libraries are usable inside that library only
  (exported classes are still planned).

### Arrays

```text
rw int[] values = [1, 2, 3];
values[1] = 20;
for (rw int i = 0; i < values.length; i++) {
    io.print(values[i]);
}
```

- Fixed-size local arrays use `TYPE[] name = [e1, e2, ...];`; length is inferred
  from the literal and stays fixed. At least one element is required.
- `a.length` is a read-only `int`; `a[i]` is read/write with an `int` index.
- Arrays are `ro` by default; `rw` arrays allow element and whole-array
  assignment. Assignment copies array values.
- Every read and write is bounds-checked. Out-of-bounds access prints
  `runtime error: line N: array index out of bounds` to stderr and exits with
  status 1.
- Fixed-size arrays cannot be nested and cannot be class fields.

### Dynamic lists

```text
rw list<int> values = list<int>();
values.push(10);
values.push(20);
values[0] = 5;
int last = values.pop();
io.print(values.length, values.get(0), values.isEmpty());
values.clear();
```

- `list<T>` is a dynamically growing, heap-allocated sequence. Supported
  element types are primitives, `string`, classes, and nested lists such as
  `list<list<int>>`.
- Create an empty list with `list<T>()`, initialize from an array literal with
  `list<T> v = [1, 2, 3];`, or pass a literal to the constructor with
  `list<T>([1, 2, 3])`. An empty literal `[]` is allowed for lists.
- `v.length` (and `v.size()`) returns the number of elements; `v.isEmpty()`
  returns `bool`.
- `v[i]` reads or writes an element with runtime bounds checks; `v.get(i)`
  returns the element by value (deep-cloning owning elements) and `v.set(i, x)`
  assigns one. List indexes must be `int`. Out-of-range access reports
  `runtime error: line N: list index out of bounds` and exits with status 1.
- Mutating methods require a `rw` list: `v.push(x)` appends a value, `v.pop()`
  removes and returns the last value, `v.clear()` drops all elements, and
  `v.set(i, x)` replaces an element. Popping an empty list reports
  `runtime error: line N: cannot pop from empty list`. Read-only methods
  (`length`, `size()`, `isEmpty()`, `get(i)`) work on read-only lists.
- A list owns its heap buffer and is always move-only, even for Copy elements
  such as `int`. Passing, returning, or assigning a list moves it and leaves the
  source unusable; use `clone(v)` for an independent deep copy. Lists of
  `string`/classes/nested lists free their elements automatically when dropped,
  overwritten, cleared, or popped.
- Lists work as local variables, class fields, function/method parameters and
  return values, and as `ref list<T>` / `rw ref list<T>` reference parameters.
  Owning elements can be moved out of literal-indexed elements (`string s =
  v[0];`); dynamic-index moves require `clone(v[i])`.
- Arrays of lists and other collections can be declared as `list<int>[] rows =
  [[1, 2], [3]];`, with chained access such as `rows[0].push(4)` and
  `rows[0][0] = 9;`.

### Maps, sets, stacks, queues, and objects (v0.9)

**Hash maps (`map<K, V>` / `hashmap<K, V>`):**

```text
rw map<string, int> ages = map<string, int>();
ages.set("Ali", 20);              // put(...) is an alias
ages.set("Sara", 25);
io.print(ages.get("Ali"), ages.has("Sara"), ages.length);
ages.remove("Ali");
ages.clear();
rw list<string> keys = ages.keys();
rw list<int> values = ages.values();
```

- Keys may be `string`, `int`, `int_64`, or `bool` (other key types are compile
  errors). Values may be any supported type, including strings, classes, lists,
  maps, sets, stacks, queues, and objects.
- `set(k, v)`/`put(k, v)` inserts or updates, `get(k)` returns the value,
  `has(k)`/`contains(k)`/`containsKey(k)` test membership, `remove(k)`/`delete(k)`/
  `erase(k)` remove and return `bool`, `keys()` and `values()` return new
  `list`s, and `length`/`size()`/`isEmpty()` inspect size.
- Keys passed to methods are borrowed (reusable afterwards) and cloned on
  insertion when they are `string`; values are moved when owning. Missing keys
  in `get` fail with `runtime error: line N: map key not found`.
- `hashmap<K, V>` is an alias for `map<K, V>`.

**JS-style objects (`object<T>`):**

```text
rw object<int> obj = object<int>();
obj.x = 10;                       // dot property syntax
obj["y"] = 20;                    // bracket syntax
rw string key = "z";
obj[key] = 30;                    // dynamic string key
io.print(obj.x, obj["y"], obj[key], obj.length);
rw list<string> names = obj.keys();
io.print(obj.has("x"), names.length);
```

- `object<T>` is a string-keyed map with JS-like property access. Dot reads of
  owning values return owned copies; missing dot properties fail with
  `runtime error: line N: object has no property 'name'`, and missing bracket
  keys fail with `object has no matching property`.
- It also has methods: `get`, `set`/`put`, `has`/`contains`/`containsKey`,
  `remove`/`delete`, `clear`, `keys()`, `values()`, `size()`, `isEmpty()`, and
  the `length` property. Property mutation requires an `rw` object. `o.length`
  is the property count; use `o["length"]` to access a key literally named
  `length`. Chained property/index access works, e.g. `o.inner.value = 20`,
  `o["inner"]["other"]`, and `m.values()[0][0]`.

**Sets (`set<T>`):**

```text
rw set<string> words = set<string>();
words.add("alpha");               // insert(...) is an alias; returns bool
words.add("alpha");               // false: already present
io.print(words.length, words.contains("alpha"), words.has("beta"));
words.remove("alpha");            // returns bool
rw list<string> all = words.values(); // toList() alias
```

- Elements must be hashable (`string`, `int`, `int_64`, `bool`). `add`/`insert`
  returns `true` only when a new element was inserted; `contains`/`has` and
  `remove`/`delete` borrow their argument. Literal/constructor initialization
  (`set<int> s = [1, 2, 2];`, `set<int>([1, 2])`) is supported.

**Stacks and queues (`stack<T>`, `queue<T>`):**

```text
rw stack<int> st = stack<int>();
st.push(1); st.push(2);
io.print(st.peek(), st.top(), st.pop(), st.length);

rw queue<string> q = queue<string>(["a", "b"]);
q.enqueue("c");                   // push(...) is an alias
io.print(q.peek(), q.front(), q.dequeue(), q.length); // pop(...) alias
```

- Stack: `push`, `pop`, `peek`/`top`, `clear`, `length`/`size()`/`isEmpty()`.
- Queue (FIFO): `enqueue`/`push`, `dequeue`/`pop`, `peek`/`front`, `clear`,
  `length`/`size()`/`isEmpty()`.
- Both support literals/constructor initialization, deep `clone`, owning
  element types, and `ref`/`rw ref` reference parameters.
  Empty `pop`/`peek`/`dequeue` calls report line-numbered runtime errors.

All collection types above are move-only, own their heap storage, free their
elements automatically, deep-copy with `clone(v)`, reject use-after-move, and
support `ro`/`rw` method checks. They work as local variables, class fields,
function/method parameters/returns, references, and as fixed-array elements
(`list<int>[]`, `map<string, int>[]`, `Point[]`, etc.). Chained member/index
access and assignment are supported on variables, fields, array/list elements,
object properties, and temporary method results (`m.keys()[0]`,
`nested[0].length`, `bag.items.push(1)`, `arr[0].x = 5`); mutating methods on a
temporary value are rejected.

### Entry point and examples

Every program needs `int main()` (32-bit return). `build` produces a native
executable whose exit code is `main`'s return value; `run` JIT-executes and
prints the return value after any `io.print` output.

```bash
uv sync
uv run python compiler.py build basics.kav -o basics
./basics
uv run python compiler.py run basics.kav
uv run python compiler.py example.kav        # legacy shorthand = run
```

`basics.kav` demonstrates libraries, constants, classes, arrays, loops, strings,
`io.print`, and `math`. `example.kav` remains a v0.1-style compatibility example.
`tour.kav` is an end-to-end tour of the current language features.

## Benchmarks (Kavon vs C++ and Rust)

Reproducible same-algorithm benchmarks live in [`benchmarks/`](benchmarks/).
Run them with:

```bash
uv run python benchmarks/run_benchmarks.py
```

Measured on an Intel i5-10210U (Linux, 2026-12-31 UTC; 2 warm-up rounds +
median of 7 CPU-pinned, interleaved runs; full tables in
[`benchmarks/RESULTS.md`](benchmarks/RESULTS.md)):

| Benchmark | Kavon -O2 | C++ clang++ -O2 | C++ g++ -O2 | Rust opt-level=3 |
| --- | ---: | ---: | ---: | ---: |
| `sum_loop` (500M loop; clang++ folds to a formula) | 78.16 ms | 1.26 ms | 225.41 ms | 75.56 ms |
| `fib` (recursive fib(40)) | 313.54 ms | 364.82 ms | 205.83 ms | 311.71 ms |
| `prime_count` (primes ≤ 1,000,000) | 172.24 ms | 172.93 ms | 172.88 ms | 218.12 ms |
| `collatz` (1..1,000,000 total stopping time) | 168.70 ms | 135.08 ms | 185.98 ms | 129.99 ms |
| `array_sum` (16-element bounded array, 10M rounds) | 32.39 ms | 87.97 ms | 87.87 ms | 86.96 ms |
| `priority_queue` (500k push/pop heap ops) | 122.88 ms | 71.95 ms | 89.08 ms | 72.28 ms |
| `list_sort` (12k insertion sort + checksum) | 60.42 ms | 26.19 ms | 19.45 ms | 25.82 ms |
| `string_churn` (1M owned-string alloc/clone/drop) | 65.45 ms | 75.38 ms | 78.98 ms | 154.66 ms |
| `hash_map` (1M map ops + partial removal) | 16.79 ms | 21.06 ms | 30.62 ms | 55.69 ms |

- **New in v0.21 benchmark suite:** verified comparisons for generic containers
  (`priority_queue`), generic list algorithms (`list_sort`, same insertion-sort
  algorithm in all languages), owned-string heap churn (`string_churn`), and
  semantic hash-map workload (`hash_map`: built-in open addressing vs C++
  `unordered_map`/Rust `HashMap`). Every benchmark output is checked against
  the expected result for every implementation; `tests/test_benchmarks.py`
  validates the manifest and Kavon benchmark outputs.
- **Comparing results:** Kavon is faster than clang++ on `fib`, `array_sum`,
  `prime_count` (parity), `string_churn` (~0.87×), and `hash_map` (~0.80×);
  it is slower on `collatz` (~1.25×), `priority_queue` (~1.71×), `list_sort`
  (~2.31×, generic bounds-checked list indexing vs vector), and `sum_loop`
  (clang++ closed-form fold). `string_churn` and `hash_map` compare different
  standard-library implementations/algorithms at the semantic level, so treat
  them as workload comparisons rather than identical-code claims.
- **Memory/build costs (v0.21 run):** peak RSS is ~2.3 MiB for numeric/string
  Kavon workloads, ~6.1 MiB for `priority_queue`, ~4.6 MiB for `hash_map`;
  C++ binaries are ~4–9 MiB due to libstdc++; Rust ~2.2–6.0 MiB. Median build
  time is ~223 ms for Kavon -O2, ~118 ms for clang++, ~157 ms for g++, ~162 ms
  for rustc; binary sizes remain ~15.9 KiB for Kavon/C++ and ~4.27 MiB for
  unstripped Rust.
- **Historical optimization checkpoints:** LLVM IR passes (v0.6) gave ~13.9×
  on `sum_loop`, ~1.34× on `fib`, ~1.17× on `prime_count`, ~2.71× on
  `collatz`, ~12.3× on `array_sum`; ownership/drop additions (v0.7) showed no
  measurable regression in those numeric microbenchmarks. These are
  environment-specific microbenchmarks and do not prove parity on all real-world
  workloads.

## Not implemented yet

Ownership/moves, borrowing, automatic string drops, and `clone(x)` are
implemented (v0.7); compiler-backed dynamic `list<T>` collections were added in
v0.8; `map`/`hashmap`, `set`, `stack`, `queue`, and JS-style `object<T>` in
v0.9; collection class fields, arrays of collections/classes, and chained
member/index access in v0.10; local references/scoped borrow checking in v0.12;
partial moves/loop move precision in v0.13; keyword `ref`/`rw ref` syntax with
`.kav`-only files in v0.14; and returned references/lifetimes plus custom
Copy/Clone/Drop lifecycle traits in v0.16. Still open: generic traits/interfaces
and generic classes/constraints (Pillar 2), contracts (`pre`/`post`), `optional`/`expected`,
`consteval`, exporting classes from libraries, JS-style `export`/`from`/`as`
imports, maps/sets iteration syntax, and a larger standard library. Generic
functions (Pillar 2A) were added in v0.17, generic classes/constructors/
methods (Pillar 2B) in v0.18, and interfaces/constraints, generic methods, and
generic collections stdlib helpers (Pillar 2C–2E) in v0.19. Standalone
native executables, the LLVM IR optimization pipeline, memory-safety verification (glibc/Valgrind/ASAN+UBSAN + borrow/move properties/fuzzing), and the first C++/Rust
benchmark suite are implemented; further optimizations, cross-compilation/static
linking, and memory-heavy benchmarks remain open.

## Development

```bash
uv run pytest
```

## Project layout

```text
compiler.py            CLI entry point
src/kavon/
  lexer.py             source text -> tokens
  parser.py            tokens -> AST
  ast_nodes.py         AST node definitions
  typesys.py           types, builtin module metadata, numeric helpers, type mangling
  generics.py          generic type substitution and AST rewriting helpers
  generic_support.py   interfaces, constraints, and generic-method support
  stdlib/collections.kav  pure-Kavon generic collection helpers
  loader.py            root file + user library loading and import resolution
  typechecker.py       type checking, semantic checks, constant evaluation
  codegen.py           checked compilation -> LLVM IR
  driver.py            compile pipeline and JIT execution
  optimizer.py         LLVM new-pass-manager IR optimization pipeline
  native.py            AOT object emission and native executable linking
  cli.py               command-line interface (build / run)
  errors.py            user-facing diagnostics (file + line)
  tokens.py            token definitions
  (src/mylang/ is a legacy compatibility shim for the old package/CLI name)
basics.kav              demo of the basics + libraries
tour.kav                end-to-end tour of current features
showcase.kav            v0.22-style program using ownership, borrows, classes, collections, chains
demo/                  working multi-file Library Management CLI using all current features
example.kav             v0.1-style example
TODO.md                detailed remaining-work checklist with sub-todos
libs/                  optional project libraries (create it next to your file)
benchmarks/            Kavon vs C++/Rust benchmark sources, runner, RESULTS.md
tests/                 unit and end-to-end tests
```
# kavon
