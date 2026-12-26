# natpy-test: kind=case expect=run
# summary: what a statement may raise besides its calls. Each function hands a local to a second name before a `try` and
#   reads it again in the handler, so it is empty there unless S5.5 knows that the unpacking, the truth test, the augmented
#   assignment, the hash, the conversion or the store in the `try` may raise; and a generator dropped at a `yield`, which
#   runs its `except:` and `finally` (GeneratorExit)
# exercises: 04-compiler-internals/refcount-elision.md, 03-semantics/control-flow.md §3a
from __future__ import annotations

from collections.abc import Iterator

from test_registry import ITestRegistry


class P:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n
    def __neg__(self) -> P:
        raise ValueError("neg")
    def __bool__(self) -> bool:
        if self.n == 7:
            raise ValueError("bool")
        return True
    def __iadd__(self, o: P) -> P:
        raise ValueError("iadd")
    def __hash__(self) -> int:
        if self.n == 7:
            raise ValueError("hash")
        return self.n
    def __eq__(self, o: object) -> bool:
        return self is o


class Q:
    p: P
    def __init__(self, p: P) -> None:
        self.p = p


def unpack(lst: list[int]) -> int:
    z = P(1)
    q = z
    a = 0
    try:
        a, b = lst
    except ValueError:
        return z.n
    return q.n + a


def neg(p: P) -> int:
    z = P(2)
    q = z
    try:
        r = -p
    except ValueError:
        return z.n
    return q.n


def truth(p: P) -> int:
    z = P(3)
    q = z
    try:
        if p:
            pass
    except ValueError:
        return z.n
    return q.n


def truth_not(p: P) -> int:
    z = P(3)
    q = z
    try:
        r = not p
    except ValueError:
        return z.n
    return q.n


def truth_while(p: P) -> int:
    z = P(3)
    q = z
    try:
        while p:
            break
    except ValueError:
        return z.n
    return q.n


def truth_and(p: P, o: P) -> int:
    z = P(3)
    q = z
    try:
        r = p and o
    except ValueError:
        return z.n
    return q.n


def truth_ifexp(p: P) -> int:
    z = P(3)
    q = z
    try:
        r = 1 if p else 2
    except ValueError:
        return z.n
    return q.n


def iadd(p: P, o: P) -> int:
    z = P(4)
    q = z
    try:
        p += o
    except ValueError:
        return z.n
    return q.n


def idiv(a: int, b: int) -> int:
    z = P(5)
    q = z
    try:
        a //= b
    except ZeroDivisionError:
        return z.n
    return q.n


def hashed(p: P) -> int:
    z = P(6)
    q = z
    try:
        s = {p}
    except ValueError:
        return z.n
    return q.n


def hashed_dict(p: P) -> int:
    z = P(6)
    q = z
    try:
        s = {p: 1}
    except ValueError:
        return z.n
    return q.n


def unpack_star(lst: list[int]) -> int:
    z = P(8)
    q = z
    try:
        s = [*gen(lst)]
    except ValueError:
        return z.n
    return q.n


def unpack_star2(it: Iterator[int]) -> int:
    z = P(8)
    q = z
    try:
        s = [*it]
    except ValueError:
        return z.n
    return q.n


def gen(lst: list[int]) -> Iterator[int]:
    yield 1
    raise ValueError("g")


def in_test(p: P, s: set[P]) -> int:
    z = P(9)
    q = z
    try:
        r = p in s
    except ValueError:
        return z.n
    return q.n


def none_deref(p: P | None) -> int:
    z = P(9)
    q = z
    try:
        assert p is not None
    except AssertionError:
        return z.n
    return q.n


def unbox(o: object) -> int:
    z = P(11)
    q = z
    try:
        s = narrow(o)
    except AssertionError:
        return z.n
    return q.n + s


def narrow(o: object) -> int:
    assert isinstance(o, int)
    return o


def store_item(xs: list[int]) -> int:
    # The names before the store that raises are bound: `b` is the second item, `z` still the first object.
    z = P(12)
    q = z
    b = P(0)
    try:
        b, xs[5] = P(4), 1
    except IndexError:
        return z.n * 10 + b.n
    return q.n


def nested_default(n: int) -> int:
    z = P(13)
    q = z
    try:
        def g(x: int = refuse(n)) -> int:
            return x
    except ValueError:
        return z.n
    return q.n + g()


def refuse(n: int) -> int:
    if n == 0:
        raise ValueError("zero")
    return n


def quiet_body(p: P) -> P:
    # Nothing raises here: the handlers never run, whatever they do with `p` and `z`.
    z = P(14)
    try:
        pass
    except ValueError as e:
        w = p
        z = w
        print(e, z.n)
        return p
    return z


log: list[int] = []


def dropped_bare() -> Iterator[int]:
    z = P(15)
    q = z
    try:
        yield q.n
    except:
        log.append(z.n)


def dropped_finally(o: P) -> Iterator[int]:
    z = P(16)
    try:
        yield 1
        z = o
        yield 2
    finally:
        log.append(z.n)


def drop_generators() -> None:
    for x in dropped_bare():
        break
    for x in dropped_finally(P(17)):
        break
    for x in dropped_finally(P(17)):
        if x == 2:
            break


def test_raising_statements() -> None:
    assert unpack([1, 2, 3]) == 1 and unpack([1, 2]) == 2
    assert neg(P(1)) == 2
    assert truth(P(7)) == 3 and truth(P(1)) == 3
    assert truth_not(P(7)) == 3
    assert truth_while(P(7)) == 3
    assert truth_and(P(7), P(1)) == 3
    assert truth_ifexp(P(7)) == 3
    assert iadd(P(1), P(2)) == 4
    assert idiv(1, 0) == 5 and idiv(4, 2) == 5
    assert hashed(P(7)) == 6 and hashed_dict(P(7)) == 6
    assert unpack_star([1]) == 8 and unpack_star2(gen([1])) == 8
    assert in_test(P(7), {P(1)}) == 9
    assert none_deref(None) == 9 and none_deref(P(1)) == 9
    assert unbox("a") == 11 and unbox(1) == 12
    assert store_item([0]) == 124
    assert nested_default(0) == 13 and nested_default(2) == 15
    assert quiet_body(P(1)).n == 14


def test_dropped_generators() -> None:
    drop_generators()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_raising_statements, test_raising_statements.__name__)
    registry.add_test_method(test_dropped_generators, test_dropped_generators.__name__)
