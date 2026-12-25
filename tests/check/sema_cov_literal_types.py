# What a `Literal[...]` type may list: each line's exact diagnostics (type-aliases.md).
from __future__ import annotations

import typing
from typing import Literal


def no_float(x: Literal[1.5]) -> int:  # ERR unsupported Literal: its values must be int, bool, str, bytes or enum
    return 1


def no_value(x: Literal[()]) -> int:  # ERR an empty 'Literal[()]' names no type: list its values
    return 1


def two_types(x: Literal[1, "a"]) -> int:  # ERR unsupported Literal: its values must be
    return 1


def int_and_bool(x: Literal[1, True]) -> int:  # ERR unsupported Literal: its values must be
    return 1


def no_constant(x: typing.Literal[-typing.x]) -> int:  # ERR unsupported Literal: its values must be
    return 1
