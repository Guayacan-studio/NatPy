# natpy-test: kind=case expect=run
# summary: a walrus (`:=`) evaluates its right-hand side exactly once and binds an ordinary function-scoped local, from any statement position -- an if/elif/while/assert test, an expression statement, an assignment or return value, a call argument, a comprehension condition, a nested walrus, an and-chain conjunct, a loop body, a constructor field initializer -- including a non-nullable reference target and a walrus rebinding an existing local
# exercises: 03-semantics/control-flow.md, 01-type-system/nullability.md
from __future__ import annotations

from test_registry import ITestRegistry


class Source:
    calls: int
    items: list[int]

    def __init__(self, items: list[int]) -> None:
        self.calls = 0
        self.items = items

    def pop(self) -> int | None:
        self.calls += 1
        if not self.items:
            return None
        return self.items.pop(0)

    def triple(self, k: int) -> int:
        self.calls += 1
        return k * 3


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def make_box(src: Source, v: int) -> Box:
    src.calls += 1
    return Box(v)


def maybe_box(src: Source, v: int) -> Box | None:
    src.calls += 1
    return Box(v) if v > 0 else None


def in_if(src: Source) -> int:
    if (v := src.pop()) is not None:
        return v
    return -1


def in_bare_truthy_if(src: Source) -> int:
    if found := maybe_box(src, 2):
        return found.v
    return -1


def in_elif(src: Source, k: int) -> int:
    if k == 0:
        return 0
    elif (b := maybe_box(src, k)) is not None:
        return b.v
    else:
        return -1


def in_while(src: Source) -> int:
    total = 0
    while (v := src.pop()) is not None:
        total += v
    return total


def in_assert(src: Source) -> int:
    assert (q := src.pop()) is not None
    return q


def in_expression_statement(src: Source, out: list[int]) -> int:
    out.append((w := src.triple(2)))
    return w


def in_assignment_value(src: Source) -> int:
    y = (z := src.triple(1)) + 1
    return y + z


def in_return_value(src: Source) -> int:
    return (r := src.triple(5)) + r


def nested(src: Source) -> int:
    if (a := (b := src.triple(1)) + 1) > 0:
        return a * 10 + b
    return 0


def in_comprehension_condition(src: Source, xs: list[int]) -> int:
    y = 0
    kept = [y for x in xs if (y := src.triple(x)) > 3]
    return len(kept) * 100 + y


def in_and_chain(src: Source) -> int:
    if (a := src.pop()) is not None and (b := src.pop()) is not None:
        return a + b
    return -1


def in_loop_body(src: Source, xs: list[int]) -> int:
    total = 0
    for x in xs:
        if (m := maybe_box(src, x)) is not None:
            total += m.v
    return total


def non_nullable_reference_target(src: Source) -> int:
    if (bx := make_box(src, 4)).v > 3:
        return bx.v
    return 0


class Doubled:
    total: int
    label: str

    def __init__(self, src: Source) -> None:
        self.label = "?"
        self.total = (d := src.triple(2)) + d
        self.label = "d=" + str(d)


def rebinds_existing_local(src: Source) -> int:
    last = 1
    while (last := src.triple(last)) < 20:
        pass
    return last


def test_in_if() -> None:
    src = Source([4, 5])
    assert in_if(src) == 4
    assert src.calls == 1


def test_in_bare_truthy_if() -> None:
    src = Source([])
    assert in_bare_truthy_if(src) == 2
    assert src.calls == 1


def test_in_elif() -> None:
    src = Source([])
    assert in_elif(src, 3) == 3
    assert in_elif(src, -2) == -1
    assert src.calls == 2


def test_in_while() -> None:
    src = Source([1, 2, 3])
    assert in_while(src) == 6
    assert src.calls == 4


def test_in_assert() -> None:
    src = Source([9])
    assert in_assert(src) == 9
    assert src.calls == 1


def test_in_expression_statement() -> None:
    src = Source([])
    out: list[int] = []
    assert in_expression_statement(src, out) == 6
    assert out == [6]
    assert src.calls == 1


def test_in_assignment_value() -> None:
    src = Source([])
    assert in_assignment_value(src) == 7
    assert src.calls == 1


def test_in_return_value() -> None:
    src = Source([])
    assert in_return_value(src) == 30
    assert src.calls == 1


def test_nested() -> None:
    src = Source([])
    assert nested(src) == 43
    assert src.calls == 1


def test_in_comprehension_condition() -> None:
    src = Source([])
    assert in_comprehension_condition(src, [1, 2, 3]) == 209
    assert src.calls == 3


def test_in_and_chain() -> None:
    src = Source([7, 8])
    assert in_and_chain(src) == 15
    assert src.calls == 2


def test_in_loop_body() -> None:
    src = Source([])
    assert in_loop_body(src, [1, -1, 5]) == 6
    assert src.calls == 3


def test_non_nullable_reference_target() -> None:
    src = Source([])
    assert non_nullable_reference_target(src) == 4
    assert src.calls == 1


def test_in_constructor_field_init() -> None:
    src = Source([])
    made = Doubled(src)
    assert made.total == 12
    assert made.label == "d=6"
    assert src.calls == 1


def test_rebinds_existing_local() -> None:
    src = Source([])
    assert rebinds_existing_local(src) == 27
    assert src.calls == 3


def test_converts_into_the_target() -> None:
    path: tuple[int, ...] = ()
    if len(path := (1, 2)) == 2:
        assert path == (1, 2)
    thing: object = 1
    if (thing := "a") is not None:
        assert thing == "a"
    things: list[object] = []
    if len(things := [2]) == 1:
        things.append("b")
    assert len(things) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_in_if, test_in_if.__name__)
    registry.add_test_method(test_in_bare_truthy_if, test_in_bare_truthy_if.__name__)
    registry.add_test_method(test_in_elif, test_in_elif.__name__)
    registry.add_test_method(test_in_while, test_in_while.__name__)
    registry.add_test_method(test_in_assert, test_in_assert.__name__)
    registry.add_test_method(test_in_expression_statement, test_in_expression_statement.__name__)
    registry.add_test_method(test_in_assignment_value, test_in_assignment_value.__name__)
    registry.add_test_method(test_in_return_value, test_in_return_value.__name__)
    registry.add_test_method(test_nested, test_nested.__name__)
    registry.add_test_method(test_in_comprehension_condition, test_in_comprehension_condition.__name__)
    registry.add_test_method(test_in_and_chain, test_in_and_chain.__name__)
    registry.add_test_method(test_in_loop_body, test_in_loop_body.__name__)
    registry.add_test_method(test_non_nullable_reference_target, test_non_nullable_reference_target.__name__)
    registry.add_test_method(test_in_constructor_field_init, test_in_constructor_field_init.__name__)
    registry.add_test_method(test_rebinds_existing_local, test_rebinds_existing_local.__name__)
    registry.add_test_method(test_converts_into_the_target, test_converts_into_the_target.__name__)
