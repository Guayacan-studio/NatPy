# natpy-test: kind=error expect=error
# summary: field()'s arguments, mutable defaults of every spelling and __post_init__'s shapes
# expect-error: field() takes keyword arguments only
# expect-error: field() option '**' on 'F1.x' is not supported
# expect-error: default_factory of 'F2.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'F3.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'F4.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'F5.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'F6.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'F7.x' must name a class or a function, or be a lambda with no parameters
# expect-error: mutable default 'list' for field 'x0' is not allowed: use default_factory
# expect-error: mutable default 'dict' for field 'x1' is not allowed: use default_factory
# expect-error: mutable default 'dict' for field 'x2' is not allowed: use default_factory
# expect-error: mutable default 'set' for field 'x3' is not allowed: use default_factory
# expect-error: mutable default 'set' for field 'x4' is not allowed: use default_factory
# expect-error: mutable default 'list' for field 'x5' is not allowed: use default_factory
# expect-error: mutable default 'dict' for field 'x6' is not allowed: use default_factory
# expect-error: mutable default 'set' for field 'x7' is not allowed: use default_factory
# expect-error: mutable default 'bytearray' for field 'x8' is not allowed: use default_factory
# expect-error: mutable default 'Loose' for field 'x9' is not allowed: use default_factory
# expect-error: '__post_init__' of dataclass 'Post0' must be an ordinary method
# expect-error: '__post_init__' of dataclass 'Post1' must be an ordinary method
# expect-error: '__post_init__' of dataclass 'Post2' must be an ordinary method
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field


def plain(x: int) -> int:
    return x


@dataclass
class Loose:
    v: int = 1


@dataclass(frozen=True)
class Frozen:
    v: int = 1


@dataclass
class F0:
    x: int = field(1)


@dataclass
class F1:
    x: int = field(**{})


@dataclass
class F2:
    x: int = field(default_factory=lambda x: 1)


@dataclass
class F3:
    x: int = field(default_factory=lambda x, /: 1)


@dataclass
class F4:
    x: int = field(default_factory=lambda *a: 1)


@dataclass
class F5:
    x: int = field(default_factory=lambda **k: 1)


@dataclass
class F6:
    x: int = field(default_factory=lambda *, k: 1)


@dataclass
class F7:
    x: int = field(default_factory=plain(1))


@dataclass
class F8:
    x0: list[int] = [v for v in range(3)]


@dataclass
class F9:
    x1: dict[int, int] = {1: 1}


@dataclass
class F10:
    x2: dict[int, int] = {v: v for v in range(3)}


@dataclass
class F11:
    x3: set[int] = {1}


@dataclass
class F12:
    x4: set[int] = {v for v in range(3)}


@dataclass
class F13:
    x5: list[int] = list()


@dataclass
class F14:
    x6: dict[int, int] = dict[int, int]()


@dataclass
class F15:
    x7: set[int] = set()


@dataclass
class F16:
    x8: bytearray = bytearray(b"a")


@dataclass
class F17:
    x9: Loose = Loose()


@dataclass
class Post0:
    x: int = 1

    @staticmethod
    def __post_init__() -> None:
        pass


@dataclass
class Post1:
    x: int = 1

    @classmethod
    def __post_init__(cls) -> None:
        pass


@dataclass
class Post2:
    x: int = 1

    def __post_init__(self) -> Iterator[int]:
        yield 1


@dataclass
class Fine:
    a: Frozen = Frozen()
    b: int = plain(1)
    c: frozenset[int] = frozenset[int]()
    d: int = undefined()


def __main__() -> int:
    return 0
