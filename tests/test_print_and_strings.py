from textwrap import dedent

from mylang import run


def run_capture(source: str, capfd) -> tuple[int, str]:
    result = run("import io;\n" + source)
    return result, capfd.readouterr().out


def test_print_multiple_values_space_separated_with_newline(capfd):
    source = dedent(
        """\
        int main() {
            io.print(1, "two", true, false, 1.5, float_64(2.25), int_64(5000000000));
            io.print(-3, -2.5);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "1 two true false 1.5 2.25 5000000000\n-3 -2.5\n"


def test_print_with_no_arguments_prints_a_blank_line(capfd):
    result, output = run_capture("int main() { io.print(); return 0; }", capfd)
    assert result == 0
    assert output == "\n"


def test_print_float_uses_c_style_g_formatting(capfd):
    source = dedent(
        """\
        int main() {
            io.print(16777216.0, 0.25 + 0.75, float_64(0.5), 0.1 + 0.2);
            return 0;
        }
        """
    )
    _, output = run_capture(source, capfd)
    assert output == "1.67772e+07 1 0.5 0.3\n"


def test_string_variables_parameters_returns_and_fields(capfd):
    source = dedent(
        """\
        string wrap(ref string value) {
            return clone(value);
        }
        class Tag {
            string name;
            string label() { return clone(name); }
        }
        int main() {
            string a = "hi";
            ro string b = wrap(a);
            rw string c = "bye";
            c = clone(b);
            Tag t = Tag("tagged");
            io.print(a, b, c, t.label(), t.name);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "hi hi hi tagged tagged\n"


def test_string_equality_and_inequality_compare_contents(capfd):
    source = dedent(
        """\
        int main() {
            string a = "abc";
            string b = "abd";
            string c = "abc";
            bool equal = a == c;
            bool different = a != b;
            if (a == "abc" && a != "abd" && !(a == b) && equal && different) {
                io.print("equal");
            }
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "equal\n"


def test_const_strings_escapes_and_unicode(capfd):
    source = dedent(
        r'''
        const string GREETING = "hello\nworld";
        int main() {
            io.print(GREETING);
            io.print("tab\there", "quote:\"", "slash:\\");
            io.print("héllo ✓");
            return 0;
        }
        '''
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == (
        "hello\nworld\n"
        "tab\there quote:\" slash:\\\n"
        "héllo ✓\n"
    )


def test_const_string_comparison_is_evaluated_at_compile_time():
    source = dedent(
        """\
        const string A = "x";
        const string B = "y";
        const bool SAME = A == "x" && A != B;
        int main() {
            if (SAME && A == "x" && B != A) {
                return 1;
            }
            return 0;
        }
        """
    )
    assert run(source) == 1


def test_calls_as_statements_execute_and_discard_the_result(capfd):
    source = dedent(
        """\
        int announce(int value) {
            io.print(value);
            return value * 2;
        }
        int main() {
            announce(21);
            return 0;
        }
        """
    )
    result, output = run_capture(source, capfd)
    assert result == 0
    assert output == "21\n"
