"""Token definitions shared by the lexer and parser."""

from dataclasses import dataclass
from enum import Enum

KEYWORDS = frozenset(
    {
        "bool",
        "break",
        "class",
        "const",
        "continue",
        "else",
        "false",
        "float",
        "float_64",
        "for",
        "if",
        "import",
        "int",
        "int_64",
        "implements",
        "interface",
        "hashmap",
        "map",
        "object",
        "queue",
        "ref",
        "return",
        "set",
        "stack",
        "ro",
        "rw",
        "string",
        "true",
        "list",
        "while",
        "where",
        "void",
    }
)


class TokenKind(Enum):
    NUMBER = "num"
    FLOAT = "float"
    STRING = "string"
    NAME = "name"
    KEYWORD = "kw"
    OPERATOR = "op"
    EOF = "eof"


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    text: str
    line: int
