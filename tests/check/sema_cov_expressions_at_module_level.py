"""A module's docstring is its first statement."""
from __future__ import annotations

"no docstring"  # ERR statement of kind 'Expr' is not allowed at module top level
1 + 2  # ERR statement of kind 'Expr' is not allowed at module top level
print(1)  # ERR statement of kind 'Expr' is not allowed at module top level
(lambda: 1)()  # ERR statement of kind 'Expr' is not allowed at module top level


def __main__() -> int:
    return 0
