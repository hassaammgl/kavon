import pytest

from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.tokens import TokenKind as K


def triples(source: str):
    return [(token.kind, token.text, token.line) for token in tokenize(source)]


def test_tokenizes_keywords_names_numbers_operators_and_lines():
    source = "rw int x = 1;\n// comment\nro int y = x + 2 * 3;\n"
    assert triples(source) == [
        (K.KEYWORD, "rw", 1),
        (K.KEYWORD, "int", 1),
        (K.NAME, "x", 1),
        (K.OPERATOR, "=", 1),
        (K.NUMBER, "1", 1),
        (K.OPERATOR, ";", 1),
        (K.KEYWORD, "ro", 3),
        (K.KEYWORD, "int", 3),
        (K.NAME, "y", 3),
        (K.OPERATOR, "=", 3),
        (K.NAME, "x", 3),
        (K.OPERATOR, "+", 3),
        (K.NUMBER, "2", 3),
        (K.OPERATOR, "*", 3),
        (K.NUMBER, "3", 3),
        (K.OPERATOR, ";", 3),
        (K.EOF, "end of file", 4),
    ]


def test_reserved_keywords_are_recognized():
    keywords = (
        "bool break class const continue else false float float_64 for if "
        "import int int_64 return ro rw string true while"
    )
    tokens = tokenize(keywords)[:-1]
    assert [(token.text, token.kind) for token in tokens] == [
        (word, K.KEYWORD) for word in keywords.split()
    ]


def test_keywords_are_recognized_as_whole_words_only():
    names = (
        "boolean breakable classy constant continuex elsewhere falsehood "
        "floating float64 foreign iffy integer int64 print printer returned "
        "row rock stringy trueish whiler int_64x float_64x math io"
    )
    tokens = tokenize(names)[:-1]
    assert [(token.text, token.kind) for token in tokens] == [
        (word, K.NAME) for word in names.split()
    ]


def test_all_operators_are_single_tokens():
    source = (
        "== != <= >= && || ! ++ -- += -= *= /= %= + - * / % < > = "
        "( ) { } [ ] , ; ."
    )
    tokens = tokenize(source)[:-1]
    assert [(token.kind, token.text) for token in tokens] == [
        (K.OPERATOR, operator) for operator in source.split()
    ]


def test_float_literals_require_digits_on_both_sides_of_the_dot():
    assert triples("3.14 0.5 1.5e3 2.5E-2 10") == [
        (K.FLOAT, "3.14", 1),
        (K.FLOAT, "0.5", 1),
        (K.FLOAT, "1.5e3", 1),
        (K.FLOAT, "2.5E-2", 1),
        (K.NUMBER, "10", 1),
        (K.EOF, "end of file", 1),
    ]


def test_a_dot_without_digits_is_tokenized_as_a_dot_operator():
    assert triples("1.") == [
        (K.NUMBER, "1", 1),
        (K.OPERATOR, ".", 1),
        (K.EOF, "end of file", 1),
    ]
    assert triples(".5") == [
        (K.OPERATOR, ".", 1),
        (K.NUMBER, "5", 1),
        (K.EOF, "end of file", 1),
    ]


def test_string_literals_and_escape_sequences_are_decoded():
    source = r'"hello" "a\nb" "tab\there" "\"q\"" "\\" ""'
    assert triples(source) == [
        (K.STRING, "hello", 1),
        (K.STRING, "a\nb", 1),
        (K.STRING, "tab\there", 1),
        (K.STRING, '"q"', 1),
        (K.STRING, "\\", 1),
        (K.STRING, "", 1),
        (K.EOF, "end of file", 1),
    ]


def test_string_literal_line_numbers():
    source = 'int main() {\n    print("hello");\n}\n'
    strings = [token for token in tokenize(source) if token.kind is K.STRING]
    assert [(token.text, token.line) for token in strings] == [("hello", 2)]


def test_comments_and_blank_lines_are_skipped_but_counted():
    source = "// first @\n\n  // second\nint x;"
    assert triples(source) == [
        (K.KEYWORD, "int", 4),
        (K.NAME, "x", 4),
        (K.OPERATOR, ";", 4),
        (K.EOF, "end of file", 4),
    ]


def test_empty_and_whitespace_only_sources_end_at_the_right_line():
    assert triples("") == [(K.EOF, "end of file", 1)]
    assert triples("\n\n") == [(K.EOF, "end of file", 3)]


def test_unexpected_character_reports_its_line():
    with pytest.raises(CompileError) as info:
        tokenize("int main() {\n    return 1 @ 2;\n}\n")

    assert str(info.value) == "line 2: unexpected character '@'"
    assert info.value.line == 2
    assert info.value.message == "unexpected character '@'"


def test_unterminated_string_reports_its_line():
    with pytest.raises(CompileError) as info:
        tokenize('int main() {\n    print("oops);\n}\n')

    assert str(info.value) == "line 2: unterminated string literal"


def test_invalid_string_escape_reports_its_line():
    with pytest.raises(CompileError) as info:
        tokenize('int main() {\n    print("bad \\q escape");\n}\n')

    assert str(info.value) == "line 2: invalid escape sequence '\\q' in string literal"


def test_newline_inside_a_string_is_rejected_as_unterminated():
    with pytest.raises(CompileError) as info:
        tokenize('"line one\nline two"')
    assert str(info.value) == "line 1: unterminated string literal"
