from __future__ import annotations

from typing import overload


class Tagged:
    number: int
    kind: str

    def __init__(self, x: int | str = "dflt") -> None:
        if isinstance(x, int):
            self.number = x
            self.kind = "int"
        else:
            self.number = len(x)
            self.kind = "str"


class Stub:
    value: str

    @overload
    def __init__(self, x: int, y: str = ...) -> None: ...
    @overload
    def __init__(self, x: str, y: str = ...) -> None: ...
    def __init__(self, x: int | str, y: str = "") -> None:
        if isinstance(x, int):
            self.value = "n" + str(x)
        else:
            self.value = x + y
