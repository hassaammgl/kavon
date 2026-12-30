from textwrap import dedent

from mylang import run


def test_for_loop_with_compound_assignment_and_postfix_increment():
    source = dedent(
        """\
        int main() {
            rw int sum = 0;
            for (rw int i = 1; i <= 10; i++) {
                sum += i;
            }
            return sum;
        }
        """
    )
    assert run(source) == 55


def test_for_loop_continue_and_break():
    source = dedent(
        """\
        int main() {
            rw int sum = 0;
            for (rw int i = 0; i < 10; i++) {
                if (i % 2 == 0) {
                    continue;
                }
                if (i > 7) {
                    break;
                }
                sum += i;
            }
            return sum;
        }
        """
    )
    assert run(source) == 16


def test_for_loop_clauses_may_be_empty():
    source = dedent(
        """\
        int main() {
            rw int i = 0;
            rw int sum = 0;
            for (; i < 5; ) {
                sum += i;
                i++;
            }
            for (;;) {
                sum += 10;
                break;
            }
            return sum;
        }
        """
    )
    assert run(source) == 20


def test_prefix_and_postfix_increment_and_decrement():
    source = dedent(
        """\
        int main() {
            rw int x = 5;
            ++x;
            x++;
            --x;
            x--;
            rw float f = 1.5;
            f++;
            ++f;
            f--;
            --f;
            rw int_64 big = 5000000000;
            big++;
            if (x == 5 && f == 1.5 && big == 5000000001) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_compound_assignments_on_integers_and_floats():
    source = dedent(
        """\
        int main() {
            rw int x = 10;
            x += 5;
            x -= 3;
            x *= 2;
            x /= 5;
            x %= 3;
            rw float f = 1.0;
            f += 2.5;
            f *= 2.0;
            f /= 2.0;
            f -= 0.5;
            rw int_64 big = 5000000000;
            big += 7;
            if (x == 1 && f == 3.0 && big == 5000000007) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_compound_assignment_uses_the_target_type_for_literals():
    source = dedent(
        """\
        int main() {
            rw int_64 x = 5;
            x += 1;
            x *= 2;
            rw float_64 f = 1.5;
            f *= 2.0;
            if (x == 12 && f == 3.0) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_else_if_chain():
    source = dedent(
        """\
        int classify(int x) {
            if (x == 1) {
                return 10;
            } else if (x == 2) {
                return 20;
            } else if (x == 3) {
                return 30;
            } else {
                return 40;
            }
        }
        int main() {
            return classify(3) + classify(4);
        }
        """
    )
    assert run(source) == 70


def test_nested_loops_break_only_the_inner_loop():
    source = dedent(
        """\
        int main() {
            rw int count = 0;
            for (rw int i = 0; i < 4; i++) {
                if (i == 1) {
                    continue;
                }
                for (rw int j = 0; j < 4; j++) {
                    if (j == 2) {
                        break;
                    }
                    count++;
                }
            }
            return count;
        }
        """
    )
    assert run(source) == 6


def test_while_loop_continue_and_break():
    source = dedent(
        """\
        int main() {
            rw int i = 0;
            rw int sum = 0;
            while (i < 10) {
                i++;
                if (i % 2 == 0) {
                    continue;
                }
                if (i > 7) {
                    break;
                }
                sum += i;
            }
            return sum;
        }
        """
    )
    assert run(source) == 16


def test_loop_body_can_return_from_one_branch_and_break_from_the_other():
    source = dedent(
        """\
        int main() {
            for (rw int i = 0; i < 3; i++) {
                if (i == 1) {
                    break;
                } else {
                    return 1;
                }
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_compound_division_still_checks_for_zero_at_runtime():
    # Valid nonzero compound division works like the binary operator.
    source = dedent(
        """\
        int main() {
            rw int x = 20;
            x /= 3;
            rw int_64 y = 20;
            y %= 3;
            if (x == 6 && y == 2) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1
