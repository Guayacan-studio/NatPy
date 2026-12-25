# What the last pass says of a function or a module in a slot that takes something else.
from __future__ import annotations

import math
from enum import Enum


def fn(a: int) -> int:
    return a


def take_enum[E: Enum](x: E) -> None:
    pass


def a_function_in_a_type_slot() -> None:
    a: type = fn  # ERR incompatible type: a function is not assignable to 'type'


def a_module_is_no_enum_member() -> None:
    take_enum(math)  # ERR 'math' is a module


def a_lambda_in_an_int_slot() -> None:
    held = lambda q: q
    b: int = held  # ERR incompatible type: a function is not assignable to 'int'


def __main__() -> int:
    return 0
