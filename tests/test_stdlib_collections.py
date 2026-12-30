from textwrap import dedent
import subprocess
import sys

import pytest

from mylang import compile_to_llvm, run
from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def run_in_subprocess(source: str) -> subprocess.CompletedProcess[str]:
    script = f"from mylang import run; run({source!r})"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_map_basic_operations():
    source = dedent(
        """\
        int main() {
            rw map<string, int> ages = map<string, int>();
            if (!ages.isEmpty() || ages.size() != 0) {
                return 0;
            }
            ages.set("Ali", 20);
            ages.set("Sara", 25);
            ages.put("Ali", 21);
            if (ages.length != 2 || ages.size() != 2 || ages.isEmpty()) {
                return 0;
            }
            if (ages.get("Ali") != 21 || ages.get("Sara") != 25) {
                return 0;
            }
            if (!ages.has("Ali") || !ages.containsKey("Sara") || ages.contains("Zed")) {
                return 0;
            }
            if (!ages.remove("Ali") || ages.remove("Ali")) {
                return 0;
            }
            if (ages.length != 1 || ages.has("Ali")) {
                return 0;
            }
            ages.clear();
            if (ages.length != 0 || !ages.isEmpty()) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_hashmap_alias_and_primitive_keys():
    source = dedent(
        """\
        int main() {
            rw hashmap<int, string> names = hashmap<int, string>();
            names.set(1, "one");
            names.set(-7, "minus");
            names.set(0, "zero");
            if (names.length != 3) {
                return 0;
            }
            if (names.get(1) != "one" || names.get(-7) != "minus") {
                return 0;
            }
            if (names.get(0) != "zero" || names.has(99)) {
                return 0;
            }
            rw hashmap<bool, int> flags = hashmap<bool, int>();
            flags.set(true, 10);
            flags.set(false, 20);
            if (flags.get(true) != 10 || flags.get(false) != 20) {
                return 0;
            }
            rw map<int_64, int> big = map<int_64, int>();
            big.set(5000000000, 7);
            big.set(-5000000000, 9);
            if (big.get(5000000000) != 7 || big.get(-5000000000) != 9) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_map_grows_rehashes_and_removes_many_entries():
    source = dedent(
        """\
        int main() {
            rw map<int, int> values = map<int, int>();
            for (rw int i = 0; i < 300; i++) {
                values.set(i, i * 2);
            }
            if (values.length != 300 || values.get(0) != 0) {
                return 0;
            }
            if (values.get(150) != 300 || values.get(299) != 598) {
                return 0;
            }
            rw int removed = 0;
            for (rw int i = 0; i < 300; i += 2) {
                if (values.remove(i)) {
                    removed++;
                }
            }
            if (removed != 150 || values.length != 150 || values.has(2)) {
                return 0;
            }
            if (!values.has(1) || values.get(1) != 2) {
                return 0;
            }
            rw map<int, int> copy = clone(values);
            values.clear();
            if (values.length != 0 || copy.length != 150) {
                return 0;
            }
            if (copy.get(3) != 6 || copy.get(299) != 598) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_map_keys_values_and_string_ownership():
    source = dedent(
        """\
        import io;
        int main() {
            rw map<string, string> m = map<string, string>();
            rw string key = "name";
            rw string value = "Ali";
            m.set(key, value);
            // The key is borrowed (still usable); the value is moved.
            m.set(clone(key), "Bob");
            key = "other";
            m.set(key, "Carol");
            key = "third";
            m.set(key, "Dave");
            rw list<string> keys = m.keys();
            rw list<string> values = m.values();
            if (keys.length != 3 || values.length != 3) {
                return 0;
            }
            string got = m.get("name");
            if (!m.remove("name")) {
                return 0;
            }
            if (got != "Bob" || m.length != 2 || m.has("name")) {
                return 0;
            }
            m.clear();
            if (m.length != 0) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_map_owning_values_are_independent_after_get_and_remove():
    source = dedent(
        """\
        import io;
        int main() {
            rw map<string, string> m = map<string, string>();
            m.set("k", "value");
            string v = m.get("k");
            m.remove("k");
            rw map<string, list<int>> lists = map<string, list<int>>();
            rw list<int> nums = [1, 2];
            lists.set("a", nums);
            lists.set("b", [3, 4, 5]);
            rw list<int> a = lists.get("a");
            rw list<int> b = lists.get("b");
            if (lists.length != 2 || a.length != 2 || b.length != 3) {
                return 0;
            }
            if (v != "value" || m.length != 0 || m.has("k")) {
                return 0;
            }
            rw map<string, list<int>> copy = clone(lists);
            lists.clear();
            rw list<int> copied_a = copy.get("a");
            if (copied_a.length != 2 || copied_a[1] != 2) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_map_values_can_be_classes_and_nested_maps():
    source = dedent(
        """\
        class Box { string name; int value; }
        int main() {
            rw map<string, Box> boxes = map<string, Box>();
            boxes.set("a", Box("one", 1));
            boxes.set("b", Box("two", 2));
            Box a = boxes.get("a");
            if (boxes.length != 2 || a.name != "one" || a.value != 1) {
                return 0;
            }
            rw map<string, Box> copy = clone(boxes);
            boxes.clear();
            Box b = copy.get("b");
            if (copy.length != 2 || b.name != "two" || b.value != 2) {
                return 0;
            }
            rw map<string, map<int, string>> nested = map<string, map<int, string>>();
            rw map<int, string> inner = map<int, string>();
            inner.set(7, "seven");
            nested.set("x", inner);
            rw map<int, string> inner_copy = nested.get("x");
            if (nested.length != 1 || inner_copy.length != 1) {
                return 0;
            }
            if (inner_copy.get(7) != "seven") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_set_basic_operations_and_ownership():
    source = dedent(
        """\
        int main() {
            rw set<int> values = set<int>();
            if (!values.isEmpty() || values.size() != 0) {
                return 0;
            }
            if (!values.add(1) || !values.insert(2) || !values.add(4)) {
                return 0;
            }
            if (values.add(1)) {
                return 0;
            }
            if (values.length != 3 || values.size() != 3) {
                return 0;
            }
            if (!values.contains(2) || values.has(3)) {
                return 0;
            }
            if (!values.remove(2) || values.remove(2)) {
                return 0;
            }
            rw set<int> copy = clone(values);
            values.clear();
            if (!values.isEmpty() || copy.length != 2 || !copy.contains(4)) {
                return 0;
            }
            rw set<int> literal = set<int>([5, 5, 6, 7]);
            if (literal.length != 3 || !literal.contains(6)) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_set_string_borrowing_and_literal_elements():
    source = dedent(
        """\
        int main() {
            rw set<string> words = set<string>();
            rw string key = "alpha";
            if (!words.add(clone(key))) {
                return 0;
            }
            if (words.add("alpha")) {
                return 0;
            }
            if (!words.add("beta") || words.length != 2) {
                return 0;
            }
            // contains/remove borrow their string argument.
            if (!words.contains(key) || !words.has("beta")) {
                return 0;
            }
            if (!words.remove(key) || words.contains("alpha")) {
                return 0;
            }
            if (key != "alpha" || words.length != 1) {
                return 0;
            }
            rw list<string> all = words.values();
            if (all.length != 1 || all[0] != "beta") {
                return 0;
            }
            words.clear();
            if (words.isEmpty()) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_stack_operations_and_clone():
    source = dedent(
        """\
        int main() {
            rw stack<int> st = stack<int>();
            st.push(1);
            st.push(2);
            st.push(3);
            if (st.length != 3 || st.size() != 3 || st.isEmpty()) {
                return 0;
            }
            if (st.peek() != 3 || st.top() != 3) {
                return 0;
            }
            if (st.pop() != 3 || st.pop() != 2) {
                return 0;
            }
            rw stack<int> copy = clone(st);
            st.clear();
            if (!st.isEmpty() || copy.length != 1 || copy.peek() != 1) {
                return 0;
            }
            if (copy.pop() != 1 || !copy.isEmpty()) {
                return 0;
            }
            rw stack<string> words = stack<string>(["a", "b"]);
            string top = words.peek();
            if (top != "b" || words.pop() != "b" || words.length != 1) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_queue_operations_and_clone():
    source = dedent(
        """\
        int main() {
            rw queue<int> q = queue<int>();
            q.enqueue(1);
            q.enqueue(2);
            q.push(3);
            if (q.length != 3 || q.size() != 3 || q.isEmpty()) {
                return 0;
            }
            if (q.peek() != 1 || q.front() != 1) {
                return 0;
            }
            if (q.dequeue() != 1 || q.pop() != 2) {
                return 0;
            }
            rw queue<int> copy = clone(q);
            q.clear();
            if (!q.isEmpty() || copy.length != 1 || copy.peek() != 3) {
                return 0;
            }
            if (copy.dequeue() != 3 || !copy.isEmpty()) {
                return 0;
            }
            rw queue<string> words = queue<string>(["a", "b"]);
            string front = words.peek();
            if (front != "a" || words.dequeue() != "a" || words.length != 1) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_object_dot_and_bracket_properties():
    source = dedent(
        """\
        int main() {
            rw object<int> obj = object<int>();
            if (obj.length != 0 || !obj.isEmpty()) {
                return 0;
            }
            obj.x = 10;
            obj["y"] = 20;
            rw string key = "z";
            obj[key] = 30;
            if (obj.length != 3 || obj.size() != 3) {
                return 0;
            }
            if (obj.x != 10 || obj["y"] != 20 || obj[key] != 30) {
                return 0;
            }
            if (!obj.has("x") || obj.contains("missing")) {
                return 0;
            }
            obj.x = 11;
            if (obj.get("x") != 11 || obj.length != 3) {
                return 0;
            }
            obj.set("w", 40);
            if (!obj.remove("x") || obj.has("x") || obj.length != 3) {
                return 0;
            }
            if (!obj.delete("w") || obj.has("w")) {
                return 0;
            }
            rw list<string> keys = obj.keys();
            rw list<int> values = obj.values();
            if (keys.length != 2 || values.length != 2) {
                return 0;
            }
            rw object<int> copy = clone(obj);
            obj.clear();
            if (obj.length != 0 || copy.length != 2 || copy["y"] != 20) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_object_string_and_owning_values():
    source = dedent(
        """\
        int main() {
            rw object<string> o = object<string>();
            string name = "Ali";
            o.name = name;
            rw string key = "city";
            o[key] = "Lahore";
            if (o.name != "Ali" || o[key] != "Lahore" || o.length != 2) {
                return 0;
            }
            // Property reads of owning values return owned copies.
            string copied = o.name;
            o.clear();
            if (copied != "Ali" || o.length != 0) {
                return 0;
            }
            rw object<list<int>> lists = object<list<int>>();
            rw list<int> nums = [1, 2, 3];
            lists.items = nums;
            rw list<int> copy = clone(lists.items);
            rw list<int> copy2 = clone(lists["items"]);
            lists.clear();
            if (copy.length != 3 || copy[2] != 3 || copy2.length != 3) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_collection_runtime_errors():
    cases = [
        (
            'int main() {\n    map<string, int> m = map<string, int>();\n    return m.get("x");\n}',
            "runtime error: line 3: map key not found\n",
        ),
        (
            "int main() {\n    object<int> o = object<int>();\n    return o.x;\n}",
            "runtime error: line 3: object has no property 'x'\n",
        ),
        (
            'int main() {\n    object<int> o = object<int>();\n    string key = "x";\n    return o[key];\n}',
            "runtime error: line 4: object has no matching property\n",
        ),
        (
            "int main() {\n    rw stack<int> s = stack<int>();\n    return s.pop();\n}",
            "runtime error: line 3: cannot pop from empty stack\n",
        ),
        (
            "int main() {\n    stack<int> s = stack<int>();\n    return s.peek();\n}",
            "runtime error: line 3: cannot peek empty stack\n",
        ),
        (
            "int main() {\n    rw queue<int> q = queue<int>();\n    return q.dequeue();\n}",
            "runtime error: line 3: cannot dequeue from empty queue\n",
        ),
        (
            "int main() {\n    queue<int> q = queue<int>();\n    return q.peek();\n}",
            "runtime error: line 3: cannot peek empty queue\n",
        ),
    ]
    for source, message in cases:
        result = run_in_subprocess(source)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr == message


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "int main() { map<float, int> m = map<float, int>(); return 0; }\n",
            "line 1: map key type must be string, int, int_64, or bool, found float",
        ),
        (
            "int main() { set<float> s = set<float>(); return 0; }\n",
            "line 1: set element type must be string, int, int_64, or bool, found float",
        ),
        (
            "int main() { map<string, int> m = map<string, int>(); m.set(\"a\", 1); return 0; }\n",
            "line 1: cannot call mutating method 'set' on read-only 'm', declare it with 'rw'",
        ),
        (
            "int main() { rw map<string, int> m = map<string, int>(); m.set(1, 2); return 0; }\n",
            "line 1: argument 1 of 'map.set' expects string, found int",
        ),
        (
            "int main() { rw map<string, int> m = map<string, int>(); m.set(\"a\", 1.5); return 0; }\n",
            "line 1: argument 2 of 'map.set' expects int, found float",
        ),
        (
            "int main() { map<string, int> m = map<string, int>(); return m[0]; }\n",
            "line 1: type map<string, int> does not support indexing; use its methods",
        ),
        (
            "int main() { rw set<int> s = set<int>(); s.add(1.5); return 0; }\n",
            "line 1: argument 1 of 'set.add' expects int, found float",
        ),
        (
            "int main() { set<int> s = set<int>(); s.add(1); return 0; }\n",
            "line 1: cannot call mutating method 'add' on read-only 's', declare it with 'rw'",
        ),
        (
            "int main() { stack<int> s = stack<int>(); s.push(1); return 0; }\n",
            "line 1: cannot call mutating method 'push' on read-only 's', declare it with 'rw'",
        ),
        (
            "int main() { queue<int> q = queue<int>(); q.enqueue(1); return 0; }\n",
            "line 1: cannot call mutating method 'enqueue' on read-only 'q', declare it with 'rw'",
        ),
        (
            "int main() { object<int> o = object<int>(); o.x = 1; return 0; }\n",
            "line 1: cannot change field 'x' of 'o', declare it with 'rw'",
        ),
        (
            "int main() { object<int> o = object<int>(); o[\"x\"] = 1; return 0; }\n",
            "line 1: cannot change 'o', declare it with 'rw'",
        ),
        (
            "int main() { object<int> o = object<int>(); o.set(\"x\", 1); return 0; }\n",
            "line 1: cannot call mutating method 'set' on read-only 'o', declare it with 'rw'",
        ),
        (
            "int main() { object<int> o = object<int>(); return o[1]; }\n",
            "line 1: object key must be of type string, found int",
        ),
        (
            "int main() { map<string, int> a = map<string, int>(); map<string, int> b = a; return a.length; }\n",
            "line 1: use of moved value 'a'",
        ),
        (
            'int main() { rw map<string, string> m = map<string, string>(); string k = "x"; m.set(k, k); return 0; }\n',
            "line 1: cannot move 'k' while it is borrowed in this call",
        ),
    ],
)
def test_collection_type_and_mutability_errors(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == expected


def test_collections_compile_to_valid_llvm_ir():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        int main() {
            rw map<string, int> m = map<string, int>();
            m.set("a", 1);
            rw set<int> s = set<int>();
            s.add(1);
            rw stack<int> st = stack<int>();
            st.push(1);
            rw queue<int> q = queue<int>();
            q.enqueue(1);
            rw object<int> o = object<int>();
            o.x = 1;
            return m.get("a") + s.length + st.pop() + q.dequeue() + o.x;
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 5
