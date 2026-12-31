"""Lexer: converts source text into a stream of tokens with line numbers."""

import re

from .errors import CompileError
from .tokens import KEYWORDS, Token, TokenKind

_TOKEN_SPEC = re.compile(
    r"(//[^\n]*)"
    r"|(\s+)"
    r'|("(?:[^"\\\n]|\\.)*")'
    r'|(")'
    r"|(\d+\.\d+(?:[eE][+-]?\d+)?)"
    r"|(\d+)"
    r"|([A-Za-z_]\w*)"
    r"|(\+\+|--|\+=|-=|\*=|/=|%=|&&|\|\||==|!=|<=|>=|[-+*/%<>=!(){}\[\],;.&:])"
    r"|(.)"
)

_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
}


def _decode_string_literal(raw: str, line: int) -> str:
    """Decode a quoted string literal and validate its escape sequences."""
    result: list[str] = []
    index = 1
    end = len(raw) - 1
    while index < end:
        char = raw[index]
        if char != "\\":
            result.append(char)
            index += 1
            continue

        escape = raw[index + 1]
        if escape not in _ESCAPES:
            raise CompileError(
                f"invalid escape sequence '\\{escape}' in string literal", line=line
            )
        result.append(_ESCAPES[escape])
        index += 2

    return "".join(result)


def tokenize(source: str) -> list[Token]:
    """Tokenize source code, ending with an EOF token."""
    tokens: list[Token] = []
    line = 1

    for match in _TOKEN_SPEC.finditer(source):
        (
            comment,
            space,
            string_literal,
            bad_quote,
            float_number,
            number,
            name,
            operator,
            bad,
        ) = match.groups()

        if bad is not None:
            raise CompileError(f"unexpected character {bad!r}", line=line)
        if bad_quote is not None:
            raise CompileError("unterminated string literal", line=line)
        if string_literal is not None:
            tokens.append(
                Token(TokenKind.STRING, _decode_string_literal(string_literal, line), line)
            )
        elif float_number is not None:
            tokens.append(Token(TokenKind.FLOAT, float_number, line))
        elif number is not None:
            tokens.append(Token(TokenKind.NUMBER, number, line))
        elif name is not None:
            kind = TokenKind.KEYWORD if name in KEYWORDS else TokenKind.NAME
            tokens.append(Token(kind, name, line))
        elif operator is not None:
            tokens.append(Token(TokenKind.OPERATOR, operator, line))

        line += match.group().count("\n")

    tokens.append(Token(TokenKind.EOF, "end of file", line))
    return tokens
