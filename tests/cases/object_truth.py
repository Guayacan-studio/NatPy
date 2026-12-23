# natpy-test: kind=case expect=run
# summary: the truth of an object is the truth of the value it holds, and bool(x) of a nullable number tests the
#   number too
# exercises: 03-semantics/dunder-methods.md

from __future__ import annotations

from test_registry import ITestRegistry


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 0


class Sized:
    def __len__(self) -> int:
        return 0


class Plain:
    pass


def truth(o: object, m: object | None) -> None:
    print(bool(o), not o, "yes" if o else "no", "val" if (o or "dflt") == "dflt" else "same", bool(m), bool(o and m))
    n = 0
    while o:
        n += 1
        break
    print(n)


def first_true(xs: list[object]) -> int:
    for i, x in enumerate(xs):
        if x:
            return i
    return -1


def test_object_truth() -> None:
    for o in [0, "", 0.0, False, (), 3, "a", (0,), -1.5, True]:
        truth(o, None)
    truth([], [])
    truth({}, {1: 2})
    truth({1}, 0)
    truth(set(), 1)
    truth(Box(0), Box(1))
    truth(Box(2), Sized())
    truth(Sized(), Plain())
    truth(Plain(), "")
    truth(range(0), range(1))
    truth(b"", b"a")
    print(first_true([0, "", [], 5]), any([0, "", None]), all([1, "", 2]))
    objs: list[object] = [0, "x", [], [0]]
    print([o for o in objs if o], [o for o in objs if not o], any(objs), all(objs))


def show(b: bool | None, i: int | None, f: float | None, s: str | None, xs: list[int] | None, x: Box | None) -> None:
    print(bool(b), bool(i), bool(f), bool(s), bool(xs), bool(x))
    print(not b, not i, not f, not s, not xs, not x)
    print(1 if b else 0, 1 if i else 0, 1 if f else 0, 1 if s else 0, 1 if xs else 0, 1 if x else 0)
    print(b or True, i or 7, f or 0.5, s or "dflt", xs or [9], b and True, i and 3)


def test_truth_of_optionals() -> None:
    show(False, 0, 0.0, "", [], Box(0))
    show(True, 1, 1.5, "a", [1], Box(1))
    show(None, None, None, None, None, None)
    vals: list[bool | None] = [True, None, False]
    print([bool(v) for v in vals], any(vals), all(vals), [v for v in vals if v], [v for v in vals if not v])
    vi: list[int | None] = [0, 1, None]
    print([bool(v) for v in vi], any(vi), all(vi), len([v for v in vi if v]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_object_truth, test_object_truth.__name__)
    registry.add_test_method(test_truth_of_optionals, test_truth_of_optionals.__name__)
