"""Helpers for generic type parameters and AST substitution."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from typing import Any

from .typesys import (
    ArrayType,
    ClassType,
    LangType,
    ListType,
    MapType,
    ObjectType,
    QueueType,
    RefType,
    SetType,
    StackType,
    Type,
)


LANG_TYPE_CLASSES = (
    ArrayType,
    ClassType,
    ListType,
    MapType,
    SetType,
    StackType,
    QueueType,
    ObjectType,
    RefType,
)


def is_lang_type(value: Any) -> bool:
    return isinstance(value, (Type, *LANG_TYPE_CLASSES))


def substitute_type(lang_type: LangType, mapping: dict[str, LangType]) -> LangType:
    if isinstance(lang_type, ClassType):
        if lang_type.name in mapping:
            return mapping[lang_type.name]
        if lang_type.type_args:
            return ClassType(
                lang_type.name,
                tuple(
                    substitute_type(arg, mapping)
                    for arg in lang_type.type_args
                ),
            )
        return lang_type
    if isinstance(lang_type, RefType):
        return RefType(
            substitute_type(lang_type.target, mapping),
            lang_type.mutable,
            lang_type.auto,
            lang_type.lifetime,
        )
    if isinstance(lang_type, ArrayType):
        return ArrayType(
            substitute_type(lang_type.element, mapping), lang_type.length
        )
    if isinstance(lang_type, ListType):
        return ListType(substitute_type(lang_type.element, mapping))
    if isinstance(lang_type, MapType):
        return MapType(
            substitute_type(lang_type.key, mapping),
            substitute_type(lang_type.value_type, mapping),
        )
    if isinstance(lang_type, SetType):
        return SetType(substitute_type(lang_type.element, mapping))
    if isinstance(lang_type, StackType):
        return StackType(substitute_type(lang_type.element, mapping))
    if isinstance(lang_type, QueueType):
        return QueueType(substitute_type(lang_type.element, mapping))
    if isinstance(lang_type, ObjectType):
        return ObjectType(substitute_type(lang_type.value_type, mapping))
    return lang_type


def substitute_ast(node: Any, mapping: dict[str, LangType]) -> Any:
    """Recursively rewrite type annotations and type arguments in place."""
    if isinstance(node, list):
        for index, item in enumerate(node):
            node[index] = substitute_ast(item, mapping)
        return node
    if isinstance(node, tuple):
        return tuple(substitute_ast(item, mapping) for item in node)
    if is_lang_type(node):
        return substitute_type(node, mapping)
    if is_dataclass(node):
        if getattr(node.__dataclass_params__, "frozen", False):
            return node
        for info in fields(node):
            if not info.init:
                continue
            value = getattr(node, info.name)
            if value is None:
                continue
            setattr(node, info.name, substitute_ast(value, mapping))
        return node
    return node
