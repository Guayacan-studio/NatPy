from __future__ import annotations

from shadows import Exception


def fails(n: int) -> int:
    if n == 0:
        raise ValueError("zero")
    raise Exception("mine")


# The handler names the imported class: a plain ValueError goes through it.
def one(n: int) -> str:
    try:
        return str(fails(n))
    except Exception:
        return "imported"


def imports_the_name(n: int) -> str:
    try:
        return one(n)
    except ValueError:
        return "missed"
