# A second module with its own `describe()` method of the same name as
# shapes.py's `Box.describe()`/`ValueError.describe()` -- methods are
# already namespaced per-class in this compiler (checker.cpp keys
# `mod.functions` by "ClassName.method_name", not by the bare method name
# alone), so this is a lower-risk case than the free-function/class-name
# one in shapes.py, but pinned down here too since a caller can't tell that
# from the outside.
from __future__ import annotations


class Container:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def describe(self) -> str:
        return "container"
