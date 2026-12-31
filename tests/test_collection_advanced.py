from textwrap import dedent

import pytest

from mylang import compile_to_llvm, run
from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_class_fields_of_collections_and_methods():
    source = dedent(
        """\
        class Bag {
            rw list<int> items;
            rw map<string, int> scores;
            rw object<int> meta;
            rw set<string> tags;
            rw stack<int> history;
            rw queue<string> jobs;

            rw int add(int value) {
                items.push(value);
                return items.length;
            }

            int count() {
                return items.length;
            }
        }

        int main() {
            rw Bag bag = Bag(
                [1, 2], map<string, int>(), object<int>(),
                set<string>(), stack<int>(), queue<string>()
            );
            bag.items.push(3);
            bag.items[0] = 9;
            int added = bag.add(4);
            if (bag.items.length != 4 || bag.items[1] != 2) {
                return 0;
            }
            if (added != 4 || bag.count() != 4) {
                return 0;
            }
            bag.scores.set("x", 7);
            bag.meta.answer = 42;
            bag.tags.add("ok");
            bag.history.push(5);
            bag.jobs.enqueue("run");
            if (bag.scores.get("x") != 7 || bag.scores.length != 1) {
                return 0;
            }
            if (bag.meta.answer != 42 || bag.tags.length != 1) {
                return 0;
            }
            if (bag.history.peek() != 5 || bag.jobs.dequeue() != "run") {
                return 0;
            }
            bag.items = [10, 20];
            if (bag.items[1] != 20 || bag.items.length != 2) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_class_fields_of_collections_clone_assignment_and_ownership():
    source = dedent(
        """\
        class Holder {
            rw list<string> names;
            rw map<string, list<int>> table;
        }

        int main() {
            rw Holder h = Holder(list<string>(["a"]), map<string, list<int>>());
            h.names.push(clone("b"));
            h.names[0] = clone("z");
            h.table.set("k", [1, 2]);
            rw Holder copy = clone(h);
            h.names.clear();
            h.table.clear();
            if (h.names.length != 0 || h.table.length != 0) {
                return 0;
            }
            if (copy.names.length != 2 || copy.names[0] != "z") {
                return 0;
            }
            if (copy.names[1] != "b" || copy.table.get("k")[1] != 2) {
                return 0;
            }
            rw list<string> moved = list<string>(["x"]);
            h.names = moved;
            if (h.names.length != 1 || h.names[0] != "x") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_class_collection_fields_respect_ro_rw_rules():
    source = dedent(
        """\
        class Bag {
            list<int> items;
            rw list<int> mutable_items;
            rw int bad() {
                items.push(1);
                return 0;
            }
        }
        int main() { return 0; }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source)
    expected = (
        "line 5: cannot call mutating method 'push' on read-only 'items', "
        "declare it with 'rw'"
    )
    assert str(info.value) == expected


def test_arrays_of_collections_and_class_arrays():
    source = dedent(
        """\
        class Point {
            rw int x;
            rw int y;
            int sum() { return x + y; }
        }

        int main() {
            rw list<int>[] lists = [[1, 2], list<int>([3]), list<int>()];
            lists[0].push(9);
            lists[1][0] = 30;
            if (lists.length != 3) {
                return 0;
            }
            if (lists[0].length != 3 || lists[0][2] != 9) {
                return 0;
            }
            if (lists[1][0] != 30 || lists[2].length != 0) {
                return 0;
            }
            rw list<string>[] words = [["a"], list<string>(["b", "c"])];
            words[0].push(clone("z"));
            if (words[1][1] != "c" || words[0][1] != "z") {
                return 0;
            }
            rw map<string, int>[] maps = [map<string, int>(), map<string, int>()];
            maps[0].set("x", 4);
            maps[1] = clone(maps[0]);
            if (maps[1].get("x") != 4) {
                return 0;
            }
            rw Point[] points = [Point(1, 2), Point(3, 4)];
            points[0].x = 10;
            if (points[0].sum() != 12 || points[1].sum() != 7) {
                return 0;
            }
            rw list<int>[] copied = clone(lists);
            lists[0].clear();
            if (copied[0].length != 3 || copied[0][2] != 9) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_chained_member_index_and_assignment_access():
    source = dedent(
        """\
        int main() {
            rw map<string, list<int>> m = map<string, list<int>>();
            m.set("a", [1, 2, 3]);
            m.set("b", [7, 8]);
            if (m.keys()[0] != "a") {
                return 0;
            }
            if (m.values()[0][0] != 1 || m.keys().length != 2) {
                return 0;
            }
            string first_key = m.keys()[0];
            if (first_key != "a") {
                return 0;
            }
            rw list<list<int>> nested = [[1, 2], [3, 4, 5]];
            if (nested[0].length != 2 || nested[1][2] != 5) {
                return 0;
            }
            nested[0].push(9);
            nested[1][0] = 33;
            if (nested[0][2] != 9 || nested[1][0] != 33) {
                return 0;
            }
            rw object<list<int>> obj = object<list<int>>();
            obj.items = [5, 6];
            obj.items.push(7);
            obj.items[1] = 66;
            if (obj.items.length != 3 || obj.items[1] != 66) {
                return 0;
            }
            if (obj["items"][2] != 7) {
                return 0;
            }
            rw object<object<int>> outer = object<object<int>>();
            rw object<int> inner = object<int>();
            inner.value = 10;
            outer.inner = inner;
            outer.inner.value = 20;
            outer.inner["other"] = 30;
            if (outer.inner.value != 20 || outer["inner"]["other"] != 30) {
                return 0;
            }
            if (outer.inner.length != 2) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_chained_access_ownership_and_temporaries():
    source = dedent(
        """\
        class Box {
            rw string label;
            int value;
            string name() { return clone(label); }
        }

        int main() {
            rw map<string, string> m = map<string, string>();
            m.set("a", "alpha");
            m.set("b", "beta");
            string first = m.keys()[0];
            string second = m.keys()[1];
            if (first != "a" || second != "b") {
                return 0;
            }
            string value = m.values().get(0);
            if (value != "alpha") {
                return 0;
            }
            rw Box[] boxes = [Box("one", 1), Box("two", 2)];
            if (boxes[0].name() != "one" || boxes[1].label != "two") {
                return 0;
            }
            boxes[0].label = clone("changed");
            if (boxes[0].name() != "changed") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_borrowing_class_field_and_array_element_collections():
    source = dedent(
        """\
        class Bag {
            rw list<int> items;
        }
        int sum(&list<int> values) {
            rw int total = 0;
            for (rw int i = 0; i < values.length; i++) {
                total += values[i];
            }
            return total;
        }
        int add_many(&rw list<int> values, int count) {
            for (rw int i = 0; i < count; i++) {
                values.push(i + 1);
            }
            return values.length;
        }
        int main() {
            rw Bag bag = Bag([1, 2, 3]);
            int before = sum(&bag.items);
            add_many(&rw bag.items, 2);
            rw list<int>[] rows = [[10, 20], [30]];
            int row_value = sum(&rows[0]);
            add_many(&rw rows[1], 2);
            if (before != 6 || bag.items.length != 5 || bag.items[4] != 2) {
                return 0;
            }
            if (row_value != 30 || rows[1].length != 3 || rows[1][2] != 2) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "class C { list<int> xs; }\nint main() { C c = C([1]); c.xs.push(2); return 0; }\n",
            "line 2: cannot change 'c', declare it with 'rw'",
        ),
        (
            "class C { list<int> xs; }\nint main() { C c = C([1]); c.xs[0] = 2; return 0; }\n",
            "line 2: cannot change 'c', declare it with 'rw'",
        ),
        (
            "class C { list<int> xs; }\nint main() { C c = C([1]); c.xs = [2]; return 0; }\n",
            "line 2: cannot change field 'xs' of 'c', declare it with 'rw'",
        ),
        (
            "int main() { list<int>[] a = [[1]]; a[0].push(2); return 0; }\n",
            "line 1: cannot change 'a', declare it with 'rw'",
        ),
        (
            "int main() { list<int>[] a = [[1]]; int i = 0; list<int> b = a[i]; return 0; }\n",
            "line 1: cannot move out of array element 'a[...]'; use clone(a[...])",
        ),
        (
            "int main() { rw map<string, list<int>> m = map<string, list<int>>(); m.set(\"a\", [1]); m.values()[0].push(2); return 0; }\n",
            "line 1: cannot change a temporary value",
        ),
    ],
)
def test_collection_chain_and_array_errors(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == expected


def test_advanced_collections_compile_to_valid_llvm_ir():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        class Bag {
            rw list<int> items;
            rw int add(int x) { items.push(x); return items.length; }
        }
        int main() {
            rw Bag b = Bag([1]);
            b.add(2);
            rw list<int>[] rows = [[3], [4]];
            rows[0].push(5);
            return b.items.length + rows[0].length + rows[1][0];
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 8
