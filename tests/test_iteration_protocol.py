from textwrap import dedent

import pytest

from kavon import run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_for_of_inferred_and_typed_over_collections_and_arrays():
    source = dedent(
        """\
        import string;
        int main() {
            int[] arr = [1, 2, 3];
            list<int> xs = [4, 5];
            rw set<int> st = set<int>();
            st.add(6);
            st.add(7);
            rw stack<int> stackv = stack<int>();
            stackv.push(8);
            rw queue<int> q = queue<int>();
            q.enqueue(9);
            rw int total = 0;
            for (int x of arr) { total += x; }
            for (x of xs) { total += x; }
            for (int x of st) { total += x; }
            for (int x of stackv) { total += x; }
            for (int x of q) { total += x; }
            if (total != 45) { return 0; }

            rw map<string, int> m = map<string, int>();
            m.set("a", 1);
            m.set("bb", 2);
            rw int keyLen = 0;
            for (string key of m) {
                keyLen += string.length(key);
            }
            rw object<int> obj = object<int>();
            obj.x = 1;
            obj.yy = 2;
            rw int objKeys = 0;
            for (string key of obj) {
                objKeys += string.length(key);
            }
            return keyLen * 10 + objKeys;
        }
        """
    )
    assert run(source) == 33


def test_for_of_loop_variable_mutability_nested_loops_break_continue_return():
    source = dedent(
        """\
        int sumUntilStop(list<int> xs) {
            rw int total = 0;
            for (rw int x of xs) {
                if (x == 3) { continue; }
                if (x == 9) { return total; }
                x = x * 2;
                total += x;
            }
            return total;
        }
        int main() {
            list<int> xs = [1, 2, 3, 4, 9, 5];
            if (sumUntilStop(clone(xs)) != 14) { return 0; }
            rw int nested = 0;
            for (int a of xs) {
                for (int b of xs) {
                    if (b > 2) { break; }
                    nested += a * b;
                }
            }
            return nested;
        }
        """
    )
    assert run(source) == (1 + 2 + 3 + 4 + 9 + 5) * 3


def test_for_of_owning_strings_are_independent_clones_and_cleaned():
    source = dedent(
        """\
        import string;
        int main() {
            list<string> words = ["alpha", "beta"];
            rw int total = 0;
            for (string w of words) {
                total += string.length(w);
            }
            if (total != 9 || words.length != 2 || words[0] != "alpha") {
                return 0;
            }
            rw list<string> copied = [];
            for (string w of words) {
                copied.push(clone(w));
            }
            return copied.length + string.length(copied[1]) - 4;
        }
        """
    )
    assert run(source) == 2


def test_for_of_borrows_source_and_blocks_mutation_or_move_inside_loop():
    cases = [
        (
            "int main() { rw list<int> xs = [1, 2]; for (int x of xs) { xs.push(x); } return 0; }\n",
            "cannot change 'xs' while it is borrowed",
        ),
        (
            "int main() { rw list<int> xs = [1, 2]; for (int x of xs) { list<int> moved = xs; } return 0; }\n",
            "cannot move 'xs' while it is borrowed",
        ),
        (
            "class P { rw list<int> xs; }\n"
            "int main() { rw P p = P([1, 2]); for (int x of p.xs) { p.xs.push(x); } return 0; }\n",
            "cannot change 'p.xs' while it is borrowed",
        ),
    ]
    for source, expected in cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert expected in str(info.value)


def test_iterator_protocol_direct_class_and_lvalue_iterator():
    source = dedent(
        """\
        class Counter {
            rw int value;
            bool hasNext() { return value < 4; }
            rw int next() {
                int current = value;
                value += 1;
                return current;
            }
        }
        int main() {
            rw Counter counter = Counter(0);
            rw int total = 0;
            for (int x of counter) {
                total += x;
            }
            return total + counter.value;
        }
        """
    )
    assert run(source) == (0 + 1 + 2 + 3) + 4


def test_stdlib_containers_expose_for_of_iterator_protocol():
    source = dedent(
        """\
        import collections;
        int main() {
            rw collections.Deque<int> deque = collections.newDeque();
            deque.pushBack(2);
            deque.pushFront(1);
            rw int total = 0;
            for (int x of deque) { total += x; }

            rw collections.LinkedList<int> linked = collections.newLinkedList();
            linked.pushBack(3);
            linked.pushBack(4);
            for (int x of linked) { total += x; }

            rw collections.BinarySearchTree<int> tree = collections.newBinarySearchTree();
            tree.insert(8);
            tree.insert(5);
            tree.insert(9);
            rw int orderedSum = 0;
            for (int x of tree) { orderedSum += x; }
            if (orderedSum != 22) { return 0; }

            rw collections.OrderedMap<string, int> om = collections.newOrderedMap();
            om.set("a", 10);
            om.set("b", 20);
            for (collections.MapEntry<string, int> entry of om) {
                total += entry.value;
            }

            rw collections.OrderedSet<int> orderedSet = collections.newOrderedSet();
            orderedSet.add(5);
            orderedSet.add(6);
            for (int x of orderedSet) { total += x; }
            return total;
        }
        """
    )
    assert run(source) == 1 + 2 + 3 + 4 + 10 + 20 + 5 + 6


def test_for_of_diagnostics_errors_and_duplicate_variable():
    with pytest.raises(CompileError) as info:
        check_source("int main() { int x = 1; for (int y of x) { return y; } return 0; }\n")
    assert "type int is not iterable" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "int main() { list<int> xs = [1]; for (string s of xs) { } return 0; }\n"
        )
    assert "for-of variable 's' must have type int, found string" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "int main() { int x = 0; list<int> xs = [1]; for (int x of xs) { } return 0; }\n"
        )
    assert "'x' already declared" in str(info.value)

    with pytest.raises(CompileError) as info:
        check_source(
            "class NotIter { int x; }\nint main() { NotIter n = NotIter(1); for (int x of n) { } return 0; }\n"
        )
    assert "type NotIter is not iterable" in str(info.value)


def test_for_of_loop_source_can_be_mutated_after_loop_and_close_time_borrow():
    source = dedent(
        """\
        int main() {
            rw list<int> xs = [1, 2, 3];
            rw int total = 0;
            for (int x of xs) {
                total += x;
            }
            xs.push(4);
            return total + xs.length;
        }
        """
    )
    assert run(source) == 10
