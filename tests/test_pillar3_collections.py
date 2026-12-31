from textwrap import dedent

import pytest

from kavon import run


def test_standard_generic_algorithms_on_lists():
    source = dedent(
        """\
        import collections;
        int main() {
            rw list<int> xs = [5, 1, 4, 1, 9];
            int target = 4;
            if (collections.find(xs, target) != 2) { return 0; }
            rw list<int> mid = collections.slice(xs, 1, 4);
            if (mid.length != 3 || mid[0] != 1 || mid[2] != 1) { return 0; }
            list<int> firstTwo = collections.take(xs, 2);
            if (firstTwo.length != 2 || firstTwo[1] != 1) { return 0; }
            collections.sort(xs);
            if (xs[0] != 1 || xs[1] != 1 || xs[4] != 9) { return 0; }
            if (collections.binarySearch(xs, target) != 2) { return 0; }
            if (collections.binarySearch(xs, 7) != -1) { return 0; }
            list<string> words = ["a", "b", "c"];
            list<string> tail = collections.slice(words, 1, 3);
            return tail.length * 10 + xs[4];
        }
        """
    )
    assert run(source) == 29


def test_deque_and_linked_list_generic_operations_and_clone():
    source = dedent(
        """\
        import collections;
        int main() {
            rw collections.Deque<int> d = collections.newDeque();
            d.pushBack(2);
            d.pushBack(3);
            d.pushFront(1);
            if (d.peekFront() != 1 || d.peekBack() != 3 || d.length() != 3) {
                return 0;
            }
            rw collections.Deque<int> dcopy = clone(d);
            if (d.popFront() != 1 || d.popBack() != 3) { return 0; }
            if (dcopy.length() != 3 || dcopy.peekBack() != 3) { return 0; }
            dcopy.clear();
            if (!dcopy.isEmpty()) { return 0; }

            rw collections.LinkedList<string> l = collections.newLinkedList();
            string b = "b";
            string a = "a";
            l.pushBack(clone(b));
            l.pushFront(clone(a));
            if (!l.contains(b) || l.contains("z")) { return 0; }
            if (l.front() != "a" || l.back() != "b" || l.at(0) != "a") {
                return 0;
            }
            string popped = l.popFront();
            if (popped != "a" || l.length() != 1) { return 0; }
            list<string> values = l.toList();
            return values.length + d.length();
        }
        """
    )
    assert run(source) == 2


def test_priority_queue_binary_heap_ordering_and_clone():
    source = dedent(
        """\
        import collections;
        int main() {
            rw collections.PriorityQueue<int> pq = collections.newPriorityQueue();
            pq.push(5);
            pq.push(1);
            pq.push(3);
            pq.push(1);
            pq.push(4);
            if (pq.peek() != 1 || pq.length() != 5 || pq.isEmpty()) { return 0; }
            rw collections.PriorityQueue<int> copy = clone(pq);
            int a = pq.pop();
            int b = pq.pop();
            int c = pq.pop();
            int d = pq.pop();
            int e = pq.pop();
            if (a != 1 || b != 1 || c != 3 || d != 4 || e != 5) { return 0; }
            if (copy.isEmpty()) { return 0; }
            copy.clear();
            if (!copy.isEmpty()) { return 0; }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_binary_search_tree_insert_contains_min_max_remove_sorted_clone():
    source = dedent(
        """\
        import collections;
        int main() {
            rw collections.BinarySearchTree<int> tree = collections.newBinarySearchTree();
            tree.insert(5);
            tree.insert(3);
            tree.insert(8);
            tree.insert(3);
            tree.insert(7);
            tree.insert(9);
            if (!tree.contains(8) || tree.contains(6)) { return 0; }
            if (tree.min() != 3 || tree.max() != 9 || tree.length() != 5) {
                return 0;
            }
            rw collections.BinarySearchTree<int> copy = clone(tree);
            if (!tree.remove(5) || tree.remove(42)) { return 0; }
            list<int> vals = tree.toList();
            if (vals.length != 4) { return 0; }
            if (vals[0] != 3 || vals[1] != 7 || vals[2] != 8 || vals[3] != 9) {
                return 0;
            }
            if (copy.length() != 5 || !copy.contains(5)) { return 0; }
            return vals[0] * 100 + vals[1] * 10 + vals[2];
        }
        """
    )
    assert run(source) == 378


def test_ordered_map_and_set_deterministic_insertion_order():
    source = dedent(
        """\
        import collections;
        int main() {
            rw collections.OrderedMap<string, int> m = collections.newOrderedMap();
            m.set("b", 2);
            m.set("a", 1);
            m.set("b", 20);
            m.set("c", 3);
            list<string> keys = m.keys();
            list<int> values = m.values();
            if (keys.length != 3 || m.length() != 3) { return 0; }
            if (keys[0] != "b" || keys[1] != "a" || keys[2] != "c") {
                return 0;
            }
            if (values[0] != 20 || values[1] != 1 || values[2] != 3) {
                return 0;
            }
            list<collections.MapEntry<string, int>> entries = m.entries();
            if (entries.length != 3 || entries[1].key != "a") { return 0; }
            if (entries[1].value != 1) { return 0; }
            if (m.getOr("missing", 99) != 99 || m.getOr("a", 99) != 1) {
                return 0;
            }
            if (!m.remove("a") || m.remove("a")) { return 0; }
            list<string> after = m.keys();
            if (after.length != 2 || after[0] != "b" || after[1] != "c") {
                return 0;
            }
            rw collections.OrderedMap<string, int> copy = clone(m);
            m.clear();
            if (!m.isEmpty() || copy.length() != 2) { return 0; }

            rw collections.OrderedSet<string> s = collections.newOrderedSet();
            s.add("z");
            s.add("a");
            s.add("z");
            s.add("m");
            list<string> ordered = s.values();
            if (ordered.length != 3 || ordered[0] != "z" || ordered[2] != "m") {
                return 0;
            }
            if (!s.remove("a") || s.remove("a")) { return 0; }
            list<string> remaining = s.values();
            if (remaining.length != 2 || remaining[1] != "m") { return 0; }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_list_and_map_iterator_protocol_and_snapshot_semantics():
    source = dedent(
        """\
        import collections;
        int main() {
            rw list<int> xs = [4, 5, 6];
            rw collections.ListIterator<int> it = collections.listIterator(clone(xs));
            if (it.peek() != 4 || it.remaining() != 3) { return 0; }
            rw int total = 0;
            while (it.hasNext()) {
                total += it.next();
            }
            if (total != 15 || it.remaining() != 0) { return 0; }
            it.reset();
            if (!it.hasNext() || it.peek() != 4) { return 0; }

            rw map<string, int> m = map<string, int>();
            m.set("b", 2);
            m.set("a", 1);
            rw collections.MapIterator<string, int> mit =
                collections.mapIterator(clone(m));
            rw int sum = 0;
            rw int count = 0;
            while (mit.hasNext()) {
                string k = mit.key();
                int v = mit.value();
                sum += v;
                count++;
                mit.next();
            }
            if (count != 2 || sum != 3 || mit.hasNext()) { return 0; }
            mit.reset();
            return sum + mit.remaining();
        }
        """
    )
    assert run(source) == 5


def test_hash_table_growth_remove_rehash_clone_and_drop_stress():
    source = dedent(
        """\
        int main() {
            rw map<int, int> m = map<int, int>();
            for (rw int i = 0; i < 400; i++) {
                m.set(i, i * 3);
            }
            for (rw int i = 0; i < 400; i += 2) {
                m.remove(i);
            }
            rw map<int, int> c = clone(m);
            m.clear();
            if (m.length != 0 || c.length != 200) { return 0; }
            rw int total = 0;
            for (rw int i = 1; i < 400; i += 2) {
                if (!c.has(i) || c.get(i) != i * 3) { return 0; }
                total += c.get(i);
            }
            if (total != 200 * 3 * 200) { return 0; }
            rw set<int> s = set<int>();
            for (rw int i = 0; i < 250; i++) {
                s.add(i);
            }
            for (rw int i = 0; i < 250; i += 5) {
                s.remove(i);
            }
            rw set<int> sc = clone(s);
            if (s.length != 200 || sc.length != 200) { return 0; }
            if (!sc.contains(3) || sc.contains(5)) { return 0; }
            return 1;
        }
        """
    )
    assert run(source) == 1
