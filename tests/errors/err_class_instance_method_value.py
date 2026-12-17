# natpy-test: kind=error expect=error error-stage=check
# summary: an instance method read through the class (`Util.name`) has no bound receiver, so it is
#   rejected as a value; only @staticmethod/@classmethod can be read off a class
# exercises: 03-semantics/functions-and-calls.md §11
# expect-error: 'Util.name' is an instance method and has no bound receiver here
from __future__ import annotations

from typing import Callable


class Util:
    def name(self) -> str:
        return "util"


def __main__() -> int:
    f: Callable[[Util], str] = Util.name
    return 0 if f(Util()) == "util" else 1
