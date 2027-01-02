# natpy-test: kind=case expect=run
# summary: what random programs (tests/fuzz/fuzz_programs.py) found wrong: a literal 0 given to an `int | str | None`
#   parameter, None in the slot of a tuple with one nullable item, isinstance(v, bool) of an `object` already known to
#   be an int, a keyword-only aggregate parameter that is rebound, a lambda next to an argument that holds another
#   generic call with a lambda, a closure made in the `else` of a loop,
#   a repeated display given to an interface, the None default of a parameter whose type is a type parameter
# exercises: 01-type-system/unions.md, 01-type-system/nullability.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence

from test_registry import ITestRegistry


def _kind(v: int | str | None) -> str:
    if v is None:
        return "None"
    if isinstance(v, str):
        return "s" + v
    return "i" + str(v)


def test_literal_zero_is_no_none() -> None:
    print(_kind(0), _kind(-0), _kind(1), _kind(""), _kind(None))
    assert _kind(0) == "i0"
    assert [_kind(0)] == ["i0"]


class _Cell[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def set(self, v: T) -> None:
        self.v = v


def _or_else[T](v: T | None, d: T) -> T:
    return v if v is not None else d


def _nothing[T](x: T) -> T | None:
    y: T | None = None
    if y is None:
        try:
            return None
        finally:
            print("finally")
    return y


def test_none_next_to_a_tuple_of_one_nullable() -> None:
    xs: list[tuple[float | None] | None] = [None]
    xs.append(None)
    xs.insert(0, None)
    xs[0] = None
    xs = [None, (None,)] + xs
    print(xs, None in xs, xs.count(None))
    d: dict[str, tuple[float | None] | None] = {"a": None}
    d["b"] = None
    print(d.get("a"), d.get("c"), d.setdefault("z", None), d.pop("a", None))
    plain: dict[str, tuple[float | None]] = {"a": (None,)}
    print(plain.get("a"), plain.get("b"))
    cell = _Cell[tuple[float | None] | None]((1.5,))
    cell.set(None)
    print(cell.v, _or_else(None, (1.0,)), _nothing((1.0,)), _nothing("a"), _nothing(3))


def _int_not_bool(v: object) -> str:
    if isinstance(v, int) and not isinstance(v, bool):
        return "int " + str(v + 1)
    if isinstance(v, bool):
        return "bool " + str(v)
    return "other"


def _bool_inside_int(v: object | None) -> str:
    if isinstance(v, int):
        if isinstance(v, bool):
            return f"bool {v}"
        if isinstance(v, (bool, str)):
            return "never"
        return f"int {v}"
    return "other"


def test_bool_of_an_object_known_to_be_an_int() -> None:
    values: list[object] = [True, False, 0, 1, "a", 1.0]
    print([_int_not_bool(v) for v in values])
    print([_bool_inside_int(v) for v in values], _bool_inside_int(None))
    assert _int_not_bool(True) == "bool True"


def _rebinds(q: int, *, p: tuple[bool, str], r: tuple[int, int] = (1, 2)) -> str:
    r = (r[0] + q, len(p[1]))
    if q > 1:
        p = (False, p[1] + "z")
    return f"{p} {r}"


class _Holder:
    text: str

    def __init__(self, *, p: tuple[int, int]) -> None:
        p = (p[1], p[0])
        self.text = str(p)

    def swap(self, *, p: tuple[int, int]) -> tuple[int, int]:
        p = (p[1], p[0])
        return p


def test_rebound_keyword_only_aggregate() -> None:
    given = (True, "b")
    print(_rebinds(1, p=given), _rebinds(2, p=given, r=(5, 6)), given)
    print(_Holder(p=(1, 2)).text, _Holder(p=(1, 2)).swap(p=(3, 4)))


def _apply[A, B](f: Callable[[A], B], a: A) -> B:
    return f(a)


def test_lambda_next_to_a_nested_generic_call() -> None:
    x: float = _apply(lambda a: a + 1.0, _apply(lambda b: 100, -0.5) / 4)
    y: bool = _apply(lambda a: a > 1, -_apply(lambda b: 3, 1))
    z: str = _apply(lambda s: s + "!", str(_apply(lambda b: 3, 1)))
    print(x, y, z)


def test_closure_in_the_else_of_a_loop() -> None:
    n = 2
    while n > 0:
        n -= 1
    else:
        word = "w" + str(n)
        f: Callable[[], str] = lambda: word + "!"
        print(f())
    for i in range(2):
        print(i)
    else:
        last = "z"
        g: Callable[[], str] = lambda: last * 2
        print(g())


def _size(xs: Iterable[object | None]) -> int:
    n = 0
    for _ in xs:
        n += 1
    return n


def _shown(xs: Sequence[float | None]) -> str:
    return str([x for x in xs])


def test_repeated_display_for_an_interface() -> None:
    x: float | None = 1.5
    print(_size([1.0] * 2), _size(3 * [x, None]), _size([[1]] * 2), _size([] * 2), _shown([2.0] * 2), _shown(2 * [x, 3.0]))
    y: list[int | None] = [0] * 3
    y[1] = None
    print(y)


def _get[T](found: T, take: bool, default: T | None = None) -> T | None:
    return found if take else default


class _Defaults[T]:
    v: T | None

    def __init__(self, v: T | None = None) -> None:
        self.v = v

    def pick(self, take: bool, *, other: T | None = None) -> T | None:
        return self.v if take else other


def test_none_default_of_a_type_parameter() -> None:
    m: Mapping[str, tuple[float | None]] = {"a": (None,)}
    print(m.get("a"), m.get("b"), m.get("b", (2.5,)))
    given: tuple[int | None] = (None,)
    print(_get(given, True), _get(given, False), _get("a", False), _get(3, False), _get([1], False))
    print(_Defaults[tuple[int | None]]().v, _Defaults[tuple[int | None]](given).pick(True), _Defaults[int](4).pick(False))
    print(_Defaults[str]("s").pick(False), _Defaults[object | None](1).pick(False))


def test_bools_unpacked_as_objects() -> None:
    flags: list[bool] = [True, False]
    xs: list[object | None] = [*flags, 1, None]
    ys: list[object] = [*([False] * 2), "s"]
    print(xs, ys)


def test_display_repeated_twice() -> None:
    n = 1
    xs: list[int | None] = [n, n] * 2 * 1
    ys: list[float | None] = 2 * ([None] * 2)
    xs.append(None)
    ys.append(0.5)
    print(xs, ys)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_literal_zero_is_no_none, test_literal_zero_is_no_none.__name__)
    registry.add_test_method(test_none_next_to_a_tuple_of_one_nullable, test_none_next_to_a_tuple_of_one_nullable.__name__)
    registry.add_test_method(test_bool_of_an_object_known_to_be_an_int, test_bool_of_an_object_known_to_be_an_int.__name__)
    registry.add_test_method(test_rebound_keyword_only_aggregate, test_rebound_keyword_only_aggregate.__name__)
    registry.add_test_method(test_lambda_next_to_a_nested_generic_call, test_lambda_next_to_a_nested_generic_call.__name__)
    registry.add_test_method(test_closure_in_the_else_of_a_loop, test_closure_in_the_else_of_a_loop.__name__)
    registry.add_test_method(test_repeated_display_for_an_interface, test_repeated_display_for_an_interface.__name__)
    registry.add_test_method(test_none_default_of_a_type_parameter, test_none_default_of_a_type_parameter.__name__)
    registry.add_test_method(test_bools_unpacked_as_objects, test_bools_unpacked_as_objects.__name__)
    registry.add_test_method(test_display_repeated_twice, test_display_repeated_twice.__name__)
