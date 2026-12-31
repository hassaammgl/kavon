from textwrap import dedent

import pytest

from kavon import compile_to_llvm, run
from kavon.errors import CompileError
from kavon.lexer import tokenize
from kavon.parser import parse
from kavon.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


def test_partial_move_from_class_fields_and_reinit():
    source = dedent(
        """\
        class User {
            rw string name;
            int score;
            rw list<int> values;
        }
        int main() {
            rw User u = User("Ali", 7, [1, 2]);
            string name = u.name;
            if (name != "Ali" || u.score != 7 || u.values.length != 2) {
                return 0;
            }
            u.name = "Bob";
            string again = u.name;
            if (again != "Bob" || name != "Ali") {
                return 0;
            }
            rw list<int> nums = u.values;
            if (nums.length != 2 || u.score != 7) {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_partial_move_from_fixed_arrays_and_lists():
    source = dedent(
        """\
        int main() {
            rw string[] fixed = ["a", "b", "c"];
            string first = fixed[0];
            string third = fixed[2];
            if (first != "a" || third != "c") {
                return 0;
            }
            if (fixed[1] != "b") {
                return 0;
            }
            fixed[0] = "A";
            fixed[2] = "C";
            if (fixed[0] != "A" || fixed[2] != "C") {
                return 0;
            }
            rw list<string> dynamic = ["x", "y"];
            string x = dynamic[0];
            dynamic[0] = "X";
            string y = dynamic[1];
            if (x != "x" || y != "y" || dynamic[0] != "X") {
                return 0;
            }
            dynamic[1] = "Y";
            dynamic.push(clone("z"));
            if (dynamic.length != 3 || dynamic[2] != "z") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_partial_move_from_nested_field_of_collection_element():
    source = dedent(
        """\
        class Item {
            rw string label;
            int value;
        }
        int main() {
            rw list<Item> items = [Item("a", 1), Item("b", 2)];
            string label = items[0].label;
            items[0].label = "A";
            string updated = items[0].label;
            if (label != "a" || updated != "A" || items[1].label != "b") {
                return 0;
            }
            rw Item[] array = [Item("x", 3), Item("y", 4)];
            string x_label = array[0].label;
            array[0].label = "X";
            if (x_label != "x" || array[0].label != "X") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_partial_move_reinit_whole_container_and_class():
    source = dedent(
        """\
        class Box {
            rw string name;
            rw list<int> values;
        }
        int main() {
            rw Box box = Box("first", [1, 2]);
            string name = box.name;
            box = Box("second", [3]);
            if (name != "first" || box.name != "second" || box.values[0] != 3) {
                return 0;
            }
            rw list<string> words = ["one", "two"];
            string one = words[0];
            words = ["three"];
            if (one != "one" || words[0] != "three") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_partial_move_branches_merge_precisely():
    source_ok = dedent(
        """\
        class Box {
            rw string name;
        }
        int main() {
            rw Box box = Box("initial");
            if (true) {
                string a = box.name;
                box.name = "left";
            } else {
                box.name = "right";
            }
            string final_name = clone(box.name);
            if (final_name != "left") {
                return 0;
            }
            rw bool flag = true;
            if (flag) {
                string a = box.name;
                box.name = "again";
            } else {
                box.name = "other";
            }
            if (box.name != "again") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source_ok) == 1

    source_bad = dedent(
        """\
        class Box {
            rw string name;
        }
        int main() {
            rw Box box = Box("initial");
            if (true) {
                string a = box.name;
            }
            string b = box.name;
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(source_bad)
    assert "use of moved value 'box.name'" in str(info.value)


def test_partial_move_loops_reinitialization_and_exit_paths():
    source_ok = dedent(
        """\
        import string;
        int main() {
            rw string s = "start";
            for (rw int i = 0; i < 3; i++) {
                string taken = s;
                s = string.concat(taken, "!");
            }
            if (s != "start!!!") {
                return 0;
            }
            rw int count = 0;
            while (count < 3) {
                string taken = s;
                s = "loop";
                count++;
            }
            if (s != "loop") {
                return 0;
            }
            rw string stepped = "a";
            for (; stepped != "x"; stepped = "x") {
                string taken = stepped;
            }
            if (stepped != "x") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source_ok) == 1

    bad_cases = [
        dedent(
            """\
            import string;
            int main() {
                rw string s = "a";
                for (rw int i = 0; i < 2; i++) {
                    string taken = s;
                }
                string after = s;
                return 0;
            }
            """
        ),
        dedent(
            """\
            import string;
            int main() {
                rw string s = "a";
                while (true) {
                    string taken = s;
                    break;
                }
                string after = s;
                return 0;
            }
            """
        ),
        dedent(
            """\
            import string;
            int main() {
                rw string s = "a";
                for (rw int i = 0; i < 2; i++) {
                    if (i == 1) {
                        string taken = s;
                        continue;
                    }
                    string copy = clone(s);
                }
                string after = s;
                return 0;
            }
            """
        ),
    ]
    for source in bad_cases:
        with pytest.raises(CompileError) as info:
            check_source(source)
        assert "use of moved value" in str(info.value)


def test_partial_move_from_borrowed_sibling_field_is_allowed_and_conflicts_rejected():
    source = dedent(
        """\
        class Pair {
            rw int x;
            rw string label;
        }
        int main() {
            rw Pair pair = Pair(1, "old");
            if (true) {
                &rw int x_ref = &rw pair.x;
                string moved = pair.label;
                pair.label = "new";
                x_ref = 5;
            }
            if (pair.x != 5 || pair.label != "new") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1

    conflict_source = dedent(
        """\
        class Pair {
            rw int x;
            rw string label;
        }
        int main() {
            rw Pair pair = Pair(1, "old");
            &rw string label_ref = &rw pair.label;
            string moved = pair.label;
            return 0;
        }
        """
    )
    with pytest.raises(CompileError) as info:
        check_source(conflict_source)
    assert "cannot move 'pair.label' while it is borrowed" in str(info.value)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "class U { string name; rw int value; }\n"
            "int main() { U u = U(\"a\", 1); string s = u.name; string t = u.name; return 0; }\n",
            "line 2: use of moved value 'u.name'",
        ),
        (
            "class U { string name; rw int value; }\n"
            "int main() { U u = U(\"a\", 1); string s = u.name; U other = u; return 0; }\n",
            "line 2: use of partially moved value 'u'",
        ),
        (
            "class U { string name; rw int value; }\n"
            "int main() { U u = U(\"a\", 1); string s = u.name; U copy = clone(u); return 0; }\n",
            "line 2: use of partially moved value 'u'",
        ),
        (
            "int main() { string[] a = [\"x\", \"y\"]; string s = a[0]; string after = a.length; return 0; }\n",
            "line 1: use of partially moved value 'a'",
        ),
        (
            "int main() { rw list<string> a = [\"x\", \"y\"]; string s = a[0]; string after = a[1]; return 0; }\n",
            "",
        ),
        (
            "class U { string name; }\n"
            "int main() { U u = U(\"a\"); string s = u.name; u.name = \"b\"; u.name = \"c\"; return 0; }\n",
            "line 2: cannot change field 'name' of 'u', declare it with 'rw'",
        ),
        (
            "int main() { string[] a = [\"x\", \"y\"]; int i = 0; string s = a[i]; return 0; }\n",
            "line 1: cannot move out of array element 'a[...]'; use clone(a[...])",
        ),
        (
            "int main() { rw list<string> a = [\"x\", \"y\"]; string s = a[0]; a.push(clone(\"z\")); return 0; }\n",
            "line 1: use of partially moved value 'a'",
        ),
        (
            "class U { string name; rw int score; }\n"
            "int main() { U u = U(\"a\", 1); string s = u.name; u.name = \"b\"; string t = u.name; return 0; }\n",
            "line 2: cannot change field 'name' of 'u', declare it with 'rw'",
        ),
    ],
)
def test_partial_move_errors_and_allowed_siblings(source, expected):
    if expected == "":
        assert run(source) == 0
        return
    with pytest.raises(CompileError) as info:
        check_source(source)
    assert str(info.value) == expected


def test_partial_move_reinit_requires_rw_and_whole_container_after_reinit():
    source = dedent(
        """\
        int main() {
            rw list<string> a = ["x", "y"];
            string x = a[0];
            a[0] = "X";
            a.push(clone("z"));
            if (a.length != 3 || x != "x" || a[0] != "X") {
                return 0;
            }
            return 1;
        }
        """
    )
    assert run(source) == 1


def test_partial_move_llvm_valid_and_drop_safe():
    import llvmlite.binding as llvm

    source = dedent(
        """\
        class Box {
            rw string name;
        }
        int main() {
            rw Box box = Box("held");
            rw int total = 0;
            for (rw int i = 0; i < 500; i++) {
                string taken = box.name;
                box.name = "again";
                total += 1;
            }
            if (total != 500 || box.name != "again") {
                return 0;
            }
            return 1;
        }
        """
    )
    module = llvm.parse_assembly(compile_to_llvm(source))
    module.verify()
    assert run(source) == 1
