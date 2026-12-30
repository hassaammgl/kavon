from textwrap import dedent

from mylang import run


def test_fields_constructor_and_read_only_method():
    source = dedent(
        """\
        class Point {
            rw int x;
            rw int y;
            int sum() {
                return x + y;
            }
        }
        int main() {
            Point p = Point(3, 4);
            return p.sum() * 10 + p.x;
        }
        """
    )
    assert run(source) == 73


def test_field_mutation_rw_methods_and_call_statements():
    source = dedent(
        """\
        class Counter {
            rw int value;
            int get() {
                return value;
            }
            rw int add(int d) {
                value += d;
                return value;
            }
            rw int add_twice(int d) {
                add(d);
                return add(d);
            }
        }
        int main() {
            rw Counter c = Counter(10);
            c.value = 20;
            c.add(5);
            int a = c.add(1);
            int b = c.add_twice(2);
            return a + b + c.get();
        }
        """
    )
    assert run(source) == 86


def test_class_objects_have_value_copy_semantics():
    source = dedent(
        """\
        class Point {
            rw int x;
            rw int y;
            int sum() {
                return x + y;
            }
        }
        int main() {
            rw Point p = Point(3, 4);
            Point q = p;
            p.x = 100;

            rw Point a = Point(1, 2);
            rw Point b = Point(3, 4);
            a = b;
            b.x = 9;

            if (q.x == 3 && q.sum() == 7 && p.x == 100) {
                if (a.x == 3 && a.y == 4 && b.x == 9) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_all_supported_field_types():
    source = dedent(
        """\
        class Data {
            int a;
            int_64 b;
            float c;
            float_64 d;
            bool e;
            string f;
        }
        int main() {
            Data v = Data(1, 5000000000, 1.5, 2.25, true, "hi");
            if (v.a == 1 && v.b == 5000000000 && v.c == 1.5 && v.d == 2.25) {
                if (v.e && v.f == "hi") {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_string_fields_and_methods():
    source = dedent(
        """\
        class User {
            string name;
            rw int age;
            string label() {
                return clone(name);
            }
            rw int birthday() {
                age += 1;
                return age;
            }
        }
        int main() {
            rw User u = User("Ayaan", 20);
            if (u.label() == "Ayaan" && u.name != "x" && u.birthday() == 21) {
                if (u.age == 21) {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_methods_can_call_other_methods_and_math_builtins():
    source = dedent(
        """\
        import math;
        class Number {
            int n;
            int doubled() {
                return n * 2;
            }
            int plus(int d) {
                return n + d;
            }
            int combined() {
                return doubled() + plus(3) + math.abs(0 - n);
            }
        }
        int main() {
            Number x = Number(5);
            return x.combined();
        }
        """
    )
    assert run(source) == 23


def test_method_can_use_global_constants_and_local_class_objects():
    source = dedent(
        """\
        const int BASE = 100;
        class Box {
            int value;
            int score() {
                return value + BASE;
            }
            int local_score() {
                Box b = Box(7);
                return b.score();
            }
        }
        int main() {
            Box b = Box(5);
            return b.score() + b.local_score();
        }
        """
    )
    assert run(source) == 212


def test_methods_support_loops_break_and_continue():
    source = dedent(
        """\
        class Summer {
            int limit;
            int sum() {
                rw int total = 0;
                for (rw int i = 1; i <= limit; i++) {
                    if (i == 3) {
                        continue;
                    }
                    total += i;
                }
                return total;
            }
        }
        int main() {
            Summer s = Summer(5);
            return s.sum();
        }
        """
    )
    assert run(source) == 12


def test_method_can_print(capfd):
    source = dedent(
        """\
        import io;
        class Greeter {
            string who;
            int greet() {
                io.print("hi", who);
                return 1;
            }
        }
        int main() {
            Greeter g = Greeter("Ali");
            return g.greet();
        }
        """
    )
    assert run(source) == 1
    captured = capfd.readouterr()
    assert captured.out == "hi Ali\n"
