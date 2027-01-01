import os
import random
import shutil
import subprocess
from textwrap import dedent

import pytest

from kavon import run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.native import build_executable, build_sanitized_executable
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


MEMORY_PROGRAMS = {
    "strings_arrays_partial_moves": (
        dedent(
            """\
            import io;
            class Item implements Clone, Drop {
                rw string label;
                rw int value;
                Item clone() { return Item(clone(label), value); }
                void drop() { }
            }
            class Pair {
                rw string a;
                rw string b;
            }
            int main() {
                rw string s = "alpha";
                rw string t = clone(s);
                s = "beta";
                string u = s;
                s = "gamma";
                rw string[] arr = ["x", "y", "z"];
                string x0 = arr[0];
                arr[0] = "X";
                string x2 = arr[2];
                arr[2] = "Z";
                rw list<string> dyn = ["p", "q"];
                string p0 = dyn[0];
                dyn[0] = "P";
                rw Pair pair = Pair("left", "right");
                string left = pair.a;
                pair.a = "L";
                string right = pair.b;
                rw Item item = Item("one", 1);
                Item copy = clone(item);
                item = Item("two", 2);
                rw int total = 0;
                for (rw int i = 0; i < 40; i++) {
                    rw string loop = clone("churn");
                    loop = "next";
                    total += 1;
                }
                io.print(s, t, u, x0, x2, p0, left, right, copy.label, total);
                return 0;
            }
            """
        ),
        "gamma alpha beta x z p left right one 40\n",
    ),
    "collections": (
        dedent(
            """\
            import io;
            class Item implements Clone, Drop {
                string name;
                rw int id;
                Item clone() { return Item(clone(name), id); }
                void drop() { }
            }
            int main() {
                rw list<Item> items = [Item("a", 1), Item("b", 2)];
                rw list<Item> copied = clone(items);
                items.push(Item("c", 3));
                Item popped = items.pop();
                rw list<string> names = ["x", "y"];
                names.push(clone("z"));
                rw map<string, list<int>> m = map<string, list<int>>();
                list<int> nums = [1, 2, 3];
                m.set("k", clone(nums));
                m.remove("k");
                rw map<string, int> counts = map<string, int>();
                counts.set("a", 1);
                rw set<string> tags = set<string>();
                tags.add("t1");
                tags.add("t2");
                tags.remove("t2");
                rw stack<Item> st = stack<Item>();
                st.push(Item("s", 9));
                Item top = st.pop();
                rw queue<string> q = queue<string>();
                q.enqueue(clone("q1"));
                string firstJob = q.dequeue();
                rw object<int> obj = object<int>();
                obj.a = 1;
                obj.b = 2;
                rw map<string, Item> boxes = map<string, Item>();
                boxes.set("i", Item("boxed", 4));
                io.print(items.length, copied.length, popped.name, names.length);
                io.print(m.length, counts.get("a"), tags.length);
                io.print(st.length, top.name, q.length, firstJob, obj.length, boxes.length);
                return 0;
            }
            """
        ),
        "2 2 c 3\n0 1 1\n0 s 0 q1 2 1\n",
    ),
    "references_lifetimes": (
        dedent(
            """\
            import io;
            class Box {
                rw int value;
                ref<self> int get() { return value; }
                rw rw ref<self> int getMut() { return value; }
            }
            ref int first(ref int[] values) { return values[0]; }
            ref<a> int pick(ref<a> int a, ref<a> int b, bool takeA) {
                if (takeA) { return a; }
                return b;
            }
            int read(ref int v) { return v; }
            int main() {
                rw Box box = Box(1);
                if (true) {
                    rw ref int r = box.value;
                    r = 2;
                }
                if (true) {
                    ref int held = box.get();
                    int v = read(held);
                }
                if (true) {
                    rw ref int w = box.getMut();
                    w = 7;
                }
                rw int[] arr = [10, 20, 30];
                if (true) {
                    ref int held = first(arr);
                    int x = held;
                }
                if (true) {
                    rw ref int[] whole = arr;
                    whole[1] = 25;
                }
                rw list<int> nums = [1, 2, 3];
                if (true) {
                    rw ref list<int> lst = nums;
                    lst.push(4);
                }
                int a = 4;
                int b = 8;
                int chosen = pick(a, b, true);
                for (rw int i = 0; i < 20; i++) {
                    rw ref int r = arr[2];
                    r += 1;
                }
                io.print(box.value, arr[1], chosen, nums.length, arr[2]);
                return 0;
            }
            """
        ),
        "7 25 4 4 50\n",
    ),
    "generics_stdlib_drop": (
        dedent(
            """\
            import io;
            import collections;
            class Box<T> implements Clone, Drop {
                T value;
                Box<T> clone() { return Box<T>(clone(value)); }
                void drop() { }
                U take<U>(U x) where U: Clone { return clone(x); }
            }
            void consume<T>(T value) where T: Drop { }
            int main() {
                Box<string> b = Box<string>("hello");
                Box<string> c = clone(b);
                string out = c.take("world");
                rw list<int> xs = [3, 1, 2];
                collections.reverse(xs);
                int total = collections.sumWith(xs, 0);
                consume(b);
                io.print(out, total);
                return 0;
            }
            """
        ),
        "world 6\n",
    ),
    "containers_ordered_iterators": (
        dedent(
            """\
            import io;
            import collections;
            int main() {
                rw collections.Deque<int> d = collections.newDeque();
                d.pushBack(2);
                d.pushFront(1);
                rw collections.PriorityQueue<int> pq = collections.newPriorityQueue();
                pq.push(3);
                pq.push(1);
                rw collections.BinarySearchTree<int> tree = collections.newBinarySearchTree();
                tree.insert(5);
                tree.insert(2);
                rw collections.OrderedMap<string, int> m = collections.newOrderedMap();
                m.set("a", 1);
                m.set("b", 2);
                rw collections.OrderedSet<string> s = collections.newOrderedSet();
                s.add("x");
                s.add("y");
                rw list<int> xs = [3, 1, 2];
                collections.sort(xs);
                list<int> ys = collections.take(xs, 2);
                rw collections.ListIterator<int> it = collections.listIterator(ys);
                rw int total = 0;
                while (it.hasNext()) {
                    total += it.next();
                }
                io.print(d.length(), pq.pop(), tree.contains(2), m.keys()[0], s.length(), total, xs[0]);
                return 0;
            }
            """
        ),
        "2 1 true a 2 3 1\n",
    ),
    "for_of_iteration_cleanup": (
        dedent(
            """\
            import io;
            import string;
            import collections;
            int main() {
                list<string> words = ["a", "bb", "ccc"];
                rw int total = 0;
                for (string w of words) {
                    if (w == "bb") {
                        continue;
                    }
                    total += string.length(w);
                }
                rw list<string> copies = [];
                for (rw string w of words) {
                    copies.push(clone(w));
                }
                for (string copy of copies) {
                    total += string.length(copy);
                }
                rw collections.OrderedMap<string, int> m = collections.newOrderedMap();
                m.set("a", 1);
                m.set("b", 2);
                for (collections.MapEntry<string, int> entry of m) {
                    total += entry.value;
                }
                rw collections.Deque<int> d = collections.newDeque();
                d.pushBack(1);
                d.pushFront(2);
                for (int x of d) {
                    total += x;
                }
                io.print(total);
                return 0;
            }
            """
        ),
        "16\n",
    ),
}


def _run_binary(executable, env=None, timeout=60):
    run_env = {"PATH": "/usr/bin:/bin"}
    if env:
        run_env.update(env)
    return subprocess.run(
        [str(executable)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=run_env,
    )


@pytest.mark.parametrize("program_name", list(MEMORY_PROGRAMS))
def test_native_memory_safety_under_glibc_valgrind_and_sanitizers(
    tmp_path, program_name
):
    source, expected_stdout = MEMORY_PROGRAMS[program_name]
    executable = tmp_path / program_name
    build_executable(source, executable, opt_level=1)

    glibc_run = _run_binary(
        executable, env={"MALLOC_CHECK_": "3", "MALLOC_PERTURB_": "165"}
    )
    assert glibc_run.returncode == 0, glibc_run.stderr
    assert glibc_run.stdout == expected_stdout
    assert glibc_run.stderr == ""

    valgrind = shutil.which("valgrind")
    if valgrind is not None:
        valgrind_env = dict(os.environ)
        valgrind_env.pop("MALLOC_CHECK_", None)
        valgrind_env.pop("MALLOC_PERTURB_", None)
        probe = subprocess.run(
            [valgrind, "--quiet", "/bin/true"],
            capture_output=True,
            text=True,
            timeout=30,
            env=valgrind_env,
        )
        if probe.returncode == 0:
            result = subprocess.run(
                [
                    valgrind,
                    "--error-exitcode=99",
                    "--leak-check=full",
                    "--show-leak-kinds=definite",
                    "--errors-for-leak-kinds=definite",
                    "--track-origins=yes",
                    "--quiet",
                    str(executable),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                env=valgrind_env,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout == expected_stdout
            assert result.stderr == ""

    if shutil.which("clang") is not None:
        sanitized = tmp_path / f"{program_name}_san"
        build_sanitized_executable(source, sanitized, opt_level=1)
        san_run = _run_binary(
            sanitized,
            env={
                "ASAN_OPTIONS": "detect_leaks=1:abort_on_error=1:exitcode=23",
                "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",
            },
        )
        assert san_run.returncode == 0, san_run.stderr
        assert san_run.stdout == expected_stdout
        assert san_run.stderr == ""


def _borrow_place_program(
    first_place: str,
    first_mutable: bool,
    second_place: str,
    second_mutable: bool,
) -> str:
    def borrow_line(name: str, place: str, mutable: bool) -> str:
        prefix = "rw ref int" if mutable else "ref int"
        return f"{prefix} {name} = {place};"

    return dedent(
        f"""\
        class P {{ rw int x; rw int y; }}
        int main() {{
            rw P p = P(1, 2);
            rw int[] arr = [10, 20];
            rw list<int> xs = [30, 40];
            if (true) {{
                {borrow_line("a", first_place, first_mutable)}
                {borrow_line("b", second_place, second_mutable)}
            }}
            return p.x + arr[0] + xs[0];
        }}
        """
    )


def test_borrow_checker_overlap_property_matrix():
    places = [
        ("p.x", "p", "x"),
        ("p.y", "p", "y"),
        ("arr[0]", "arr", "0"),
        ("arr[1]", "arr", "1"),
        ("xs[0]", "xs", "0"),
        ("xs[1]", "xs", "1"),
    ]
    for first_place, first_root, first_slot in places:
        for second_place, second_root, second_slot in places:
            disjoint = first_root != second_root or first_slot != second_slot
            for first_mutable in (False, True):
                for second_mutable in (False, True):
                    valid = disjoint or (not first_mutable and not second_mutable)
                    source = _borrow_place_program(
                        first_place,
                        first_mutable,
                        second_place,
                        second_mutable,
                    )
                    if valid:
                        check_source(source)
                    else:
                        with pytest.raises(CompileError):
                            check_source(source)


def test_active_borrow_read_write_matrix():
    cases = [
        ("", "int v = p.x;", True),
        ("", "p.x = 9;", True),
        ("ref int r = p.x;", "int v = p.x;", True),
        ("ref int r = p.x;", "p.x = 9;", False),
        ("rw ref int r = p.x;", "int v = p.x;", False),
        ("rw ref int r = p.x;", "p.x = 9;", False),
    ]
    for borrow, operation, valid in cases:
        source = dedent(
            f"""\
            class P {{ rw int x; }}
            int main() {{
                rw P p = P(1);
                if (true) {{
                    {borrow}
                    {operation}
                }}
                return 0;
            }}
            """
        )
        if valid:
            check_source(source)
        else:
            with pytest.raises(CompileError):
                check_source(source)


def test_partial_move_state_property_sequence():
    rng = random.Random(20270101)
    operations = ("move_a", "reassign_a", "use_a", "move_b", "reassign_b", "use_b")
    for case in range(60):
        moved = {"a": False, "b": False}
        lines: list[str] = []
        expected_valid = True
        for index in range(rng.randint(1, 8)):
            op = rng.choice(operations)
            field = op[-1]
            if op.startswith("move"):
                if moved[field]:
                    expected_valid = False
                moved[field] = True
                lines.append(f'string m{index} = p.{field};')
            elif op.startswith("reassign"):
                moved[field] = False
                lines.append(f'p.{field} = "v{index}";')
            else:
                if moved[field]:
                    expected_valid = False
                lines.append(f'string u{index} = clone(p.{field});')
        source = (
            "class Pair { rw string a; rw string b; }\n"
            "int main() {\n"
            '    rw Pair p = Pair("a", "b");\n'
            + "".join(f"    {line}\n" for line in lines)
            + "    return 0;\n}\n"
        )
        if expected_valid:
            check_source(source)
        else:
            with pytest.raises(CompileError) as info:
                check_source(source)
            assert "moved" in str(info.value)


def test_parser_lexer_typechecker_fuzz_never_crashes():
    rng = random.Random(987654321)
    pieces = [
        "int", "string", "bool", "void", "class", "interface", "where",
        "ref", "rw", "return", "if", "else", "while", "for", "let",
        "main", "x", "y", "Box", "T", "0", "1", "true", "false",
        '"s"', "{", "}", "(", ")", "[", "]", ";", ",", ":", "=",
        "+", "-", "*", "/", "==", "<", ">", "<=", "&&", "||", "!",
        ".", "&", "++", "--", "where", "implements",
    ]
    for _ in range(200):
        source = " ".join(rng.choice(pieces) for _ in range(rng.randint(3, 24)))
        try:
            program = parse(tokenize(source))
            if program is not None:
                try:
                    check(program)
                except CompileError:
                    pass
        except CompileError:
            pass
