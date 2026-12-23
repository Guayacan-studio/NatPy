# natpy-test: kind=case expect=run
# summary: None searched for, stored and looked up in containers whose element or key may be None, tuples holding None
#   included, and returned from a nested def
# exercises: 01-type-system/nullability.md, 02-runtime-library/collections.md

from __future__ import annotations

from test_registry import ITestRegistry


def show(xs: list[tuple[str, int | None]]) -> None:
    print(xs.index(("a", None)), xs.count(("a", None)), xs.count(("b", 1)), ("a", None) in xs)
    xs.remove(("a", None))
    print(xs)


def pick[T](x: T) -> T:
    return x


def test_none_arguments() -> None:
    def find(x: int) -> str | None:
        if x > 1:
            return "big"
        return None

    def num(x: int) -> int | None:
        if x > 1:
            return x
        return None

    def lst(x: int) -> list[int] | None:
        return [x] if x > 0 else None

    def nothing(x: int) -> None:
        if x > 1:
            return None
        print("n")

    def fn(x: int) -> tuple[int, int] | None:
        if x:
            return (x, x)
        return None

    print(find(1), find(2), num(1), num(2), lst(0), lst(1), nothing(1), nothing(2), fn(0), fn(1))
    d: dict[int | None, str] = {None: "n", 1: "o"}
    d[None] = "m"
    print(d[None], d[1], d.get(None), None in d, len(d))
    d.setdefault(None, "z")
    del d[None]
    print(None in d, d.get(None), d.get(None, "x"), d.pop(None, "y"), d)
    sd: dict[str | None, int] = {}
    sd[None] = 4
    sd[None] += 1
    print(sd[None], sd)
    show([("b", 1), ("a", None), ("a", 2)])
    o: list[int | None] = [1, None, 3, None]
    o.remove(None)
    print(o, o.count(None), o.index(None), o.index(3), [1, 2].count(None))
    st: set[int | None] = {None, 1}
    print(None in st, len(st))
    st.discard(None)
    print(None in st, st)
    t = (1, None, "a")
    print(None in t, t.count(None), t.index(None))
    objs: list[object | None] = [1, None, "x"]
    print(objs.index(None), objs.count(None), objs.index("x"), (1, None) == (1, None))
    print(pick((1, None)))
    dt: dict[tuple[str, int | None], int] = {("a", None): 1}
    dt[("b", 2)] = 2
    dt[("c", None)] = 3
    print(dt[("a", None)], dt["c", None], ("a", None) in dt, dt.get(("a", None)), dt.get(("z", None), 9), len(dt))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_arguments, test_none_arguments.__name__)
