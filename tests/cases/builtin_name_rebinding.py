# natpy-test: kind=case expect=run
# summary: the CPython builtins NatPy rejects by name (eval, id, open, vars, ...) stay ordinary names when the program binds them -- as a parameter, local, module def, class, from-import or type parameter
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's unsupported_builtin_reason / user_bound_name

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable
from os import O_RDONLY, open


class complex:
    re: int
    im: int

    def __init__(self, re: int, im: int) -> None:
        self.re = re
        self.im = im

    def norm1(self) -> int:
        return self.re + self.im


class license:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


def vars(n: int) -> int:
    return n * 2


def compile(src: str) -> str:
    return "compiled:" + src


def id(n: int) -> int:
    return n + 1000


def pick[ident](x: ident) -> ident:
    return x


class Holder[dir]:
    value: dir

    def __init__(self, value: dir) -> None:
        self.value = value

    def get(self) -> dir:
        return self.value


def with_params(eval: int, getattr: Callable[[int], int]) -> int:
    return eval + getattr(eval)


def test_parameters() -> None:
    assert with_params(3, lambda x: x * 10) == 33


def test_locals() -> None:
    globals: Callable[[int], int] = lambda x: x + 1
    assert globals(4) == 5
    input = "typed"
    assert input + "!" == "typed!"
    exec: list[int] = [1, 2]
    assert exec[1] == 2


def test_module_defs_and_classes() -> None:
    assert vars(21) == 42
    assert compile("x") == "compiled:x"
    assert id(5) == 1005
    ordered: list[int] = sorted([3, 1, 2], key=id)
    assert ordered == [1, 2, 3]
    shifted: Callable[[int], int] = id
    assert shifted(1) == 1001
    z = complex(3, 4)
    assert z.norm1() == 7
    assert license("mit").text == "mit"


def test_from_import() -> None:
    missing: bool = False
    try:
        open("natpy_no_such_file_for_rebinding_test", O_RDONLY)
    except FileNotFoundError:
        missing = True
    assert missing


def test_type_parameters() -> None:
    assert pick(5) == 5
    assert pick("s") == "s"
    assert Holder(9).get() == 9
    assert Holder("h").get() == "h"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_parameters, test_parameters.__name__)
    registry.add_test_method(test_locals, test_locals.__name__)
    registry.add_test_method(test_module_defs_and_classes, test_module_defs_and_classes.__name__)
    registry.add_test_method(test_from_import, test_from_import.__name__)
    registry.add_test_method(test_type_parameters, test_type_parameters.__name__)
