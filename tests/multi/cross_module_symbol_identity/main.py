# Entry module: verifies the compiler never confuses a user-declared
# class/method with a same-named symbol from a different module or from
# the compiler's own hardcoded runtime types.
from __future__ import annotations

from shapes import Box, make_local_value_error
from containers import Container

def __main__() -> int:
    # shapes.py's own `ValueError` (a plain class, unrelated to the exception
    # hierarchy) is reachable only through its constructor function here (not
    # imported directly under the bare name "ValueError" -- that would shadow
    # the real builtin in *this* module, which is exactly the case this
    # fixture wants to keep separate from the "own-module redefinition" case
    # shapes.py itself already covers). The returned instance carries a
    # `.code` field and a `.describe()` method neither the real builtin
    # ValueError has, proving shapes.py's internal `ValueError(code)` call
    # built its own class, not runtime/include/natpy_rt/exceptions.h's.
    sve = make_local_value_error(7)
    assert sve.code == 7
    assert sve.describe() == "shape-value-error"

    # This module never declares its own "ValueError", so the bare name here
    # resolves to the real, hardcoded runtime exception type -- unaffected by
    # shapes.py's unrelated same-named class.
    caught: bool = False
    try:
        raise ValueError("real builtin ValueError")
    except ValueError:
        caught = True
    assert caught

    # Two unrelated classes in two different modules, each with a same-named
    # `describe()` method -- every call dispatches to its own receiver's
    # class, never the other module's.
    b: Box = Box(1)
    c: Container = Container(2)
    assert b.describe() == "box"
    assert c.describe() == "container"
    assert b.value == 1
    assert c.value == 2
    return 0
