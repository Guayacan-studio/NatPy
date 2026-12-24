# natpy-test: kind=case expect=run
# summary: a `with` owns its context manager until `__exit__` has returned, whatever the body does with the name it
#   bound (memory-model.md §4): give it away at its last use, rebind it, return, raise, break out or be closed.
from __future__ import annotations
from collections.abc import Iterator
from test_registry import ITestRegistry


_log: list[str] = []


class Resource:
    name: str
    open: bool
    gone: bool

    def __init__(self, name: str) -> None:
        self.name = name
        self.open = False
        self.gone = False

    def __enter__(self) -> Resource:
        self.open = True
        return self

    def __exit__(self, t: type | None, e: BaseException | None, tb: object | None) -> None:
        assert self.open and not self.gone
        self.open = False
        _log.append("exit " + self.name)

    def __del__(self) -> None:
        self.gone = True
        assert not self.open


def give_away(r: Resource) -> int:
    assert r.open
    r = Resource("other")
    return len(r.name)


def exited(name: str) -> bool:
    ok = _log.count("exit " + name) == 1
    _log.clear()
    return ok


def given_away() -> int:
    with Resource("a") as r:
        n = give_away(r)
        _log.append("body")
    return n


def named_before() -> int:
    held = Resource("b")
    with held as r:
        n = give_away(r)
        n += give_away(held)
        _log.append("body")
    return n


def bound_again() -> str:
    with Resource("c") as r:
        r = Resource("d")
        _log.append("body")
    return r.name


def returned_from() -> Resource:
    with Resource("e") as r:
        return r


def given_away_in_return() -> int:
    with Resource("f") as r:
        return give_away(r)


def raised_from() -> int:
    try:
        with Resource("g") as r:
            give_away(r)
            raise ValueError("x")
    except ValueError:
        return 1
    return 0


def raised_by_the_receiver(r: Resource) -> int:
    r = Resource("other")
    raise ValueError(r.name)


def raised_while_given_away() -> int:
    try:
        with Resource("h") as r:
            return raised_by_the_receiver(r)
    except ValueError:
        return 1


def broken_out_of() -> int:
    n = 0
    for i in range(3):
        with Resource("i" + str(i)) as r:
            n += give_away(r)
            if i == 1:
                break
    return n


def parameter(held: Resource) -> int:
    with held:
        return give_away(held)


def nested() -> int:
    with Resource("j") as a, Resource("k") as b:
        return give_away(a) + give_away(b)


def suspended() -> Iterator[int]:
    with Resource("l") as r:
        yield give_away(r)
        yield 2


class Holder:
    resource: Resource

    def __init__(self, name: str) -> None:
        self.resource = Resource(name)

    def replaced(self) -> int:
        with self.resource:
            self.resource = Resource("new")
            _log.append("body")
        return 1


def test_with() -> None:
    assert given_away() == 5 and _log.index("body") < _log.index("exit a") and exited("a")
    assert named_before() == 10 and exited("b")
    assert bound_again() == "d" and _log.index("body") < _log.index("exit c") and exited("c")


def test_ways_out() -> None:
    e = returned_from()
    assert not e.open and _log == ["exit e"] and exited("e")
    assert given_away_in_return() == 5 and exited("f")
    assert raised_from() == 1 and exited("g")
    assert raised_while_given_away() == 1 and exited("h")
    assert broken_out_of() == 10 and _log.count("exit i0") == 1 and exited("i1")


def test_managers_held_elsewhere() -> None:
    assert parameter(Resource("p")) == 5 and exited("p")
    held = Resource("q")
    assert parameter(held) == 5 and not held.open and exited("q")
    assert nested() == 10 and _log.index("exit k") < _log.index("exit j") and exited("j")
    for n in suspended():
        assert n == 5
        break
    assert exited("l")
    assert Holder("m").replaced() == 1 and _log.index("body") < _log.index("exit m") and exited("m")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_with, test_with.__name__)
    registry.add_test_method(test_ways_out, test_ways_out.__name__)
    registry.add_test_method(test_managers_held_elsewhere, test_managers_held_elsewhere.__name__)
