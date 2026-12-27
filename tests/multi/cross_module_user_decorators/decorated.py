from __future__ import annotations

import decorators
import other_decorators
from decorators import inspect


@inspect
def from_imported(value: int) -> int:
    """from-import metadata"""
    return value + 1


@other_decorators.inspect
@inspect
def same_named(value: int) -> int:
    """same-named metadata"""
    return value


@decorators.tagged(label="QUALIFIED", repeat=2)
def qualified(value: int) -> int:
    return value * 2


@decorators.tagged
def defaulted(value: int) -> int:
    return value * 2


@decorators.tagged(label="OUTER")
@inspect
def stacked(value: int) -> int:
    """stacked metadata"""
    return value


@decorators.tagged(label="NONE")
def decorated_none(message: str) -> None:
    print("body|" + message)


@other_decorators.quiet
def silenced(message: str) -> None:
    print("silenced|" + message)


@other_decorators.quiet
def loud(message: str) -> None:
    print("loud|" + message)
