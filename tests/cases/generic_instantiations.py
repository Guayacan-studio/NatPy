# natpy-test: kind=case expect=run
# summary: the type arguments a generic class or method is instantiated with: constructions inside generic bodies, bases
#   and slots naming `T | None` or `list[T]`, bounded classes used before their argument is complete, methods returning a
#   larger instantiation of their own class, class objects, and defaults narrowed to a subclass
# exercises: 01-type-system/generics.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import final

from natpy import value_type
from test_registry import ITestRegistry


class Gen[T]:
    def either(self, other: Gen[T]) -> Gen[T]:
        return OneOf([self, other])

    def listed(self) -> Gen[list[T]]:
        return ListGen(self)

    def size(self) -> int:
        return 1


class OneOf[T](Gen[T]):
    opts: Sequence[Gen[T]]

    def __init__(self, opts: Sequence[Gen[T]]) -> None:
        self.opts = opts

    def size(self) -> int:
        return sum(o.size() for o in self.opts)


class ListGen[T](Gen[list[T]]):
    inner: Gen[T]

    def __init__(self, inner: Gen[T]) -> None:
        self.inner = inner

    def size(self) -> int:
        return 10 + self.inner.size()


class Heap[T]:
    items: list[tuple[float, T]]

    def __init__(self, items: Iterable[tuple[float, T]] = ()) -> None:
        self.items = list(items)


@dataclass
class Pair[A, B]:
    a: A
    b: B
    more: list[A] = field(default_factory=list)

    def swap(self) -> Pair[B, A]:
        return Pair(self.b, self.a)

    def nest(self) -> Pair[list[A], tuple[A, B]]:
        return Pair([self.a], (self.a, self.b))


@value_type
@dataclass(frozen=True)
class Slot[T]:
    v: T

    def pair(self) -> Slot[tuple[T, T]]:
        return Slot((self.v, self.v))


def start[N](n: N) -> list[tuple[float, N]]:
    heap: Heap[N] = Heap([(0.0, n)])
    return heap.items


def start_bare[N](n: N) -> tuple[float, N]:
    return Heap([(1.0, n)]).items[0]


def test_constructions_in_generic_bodies() -> None:
    g: Gen[int] = Gen()
    assert type(g.either(g)).__name__ == "OneOf" and g.either(g.either(g)).size() == 3
    assert g.listed().size() == 11 and start("a") == [(0.0, "a")] and start_bare(3) == (1.0, 3)
    p = Pair(1, "x")
    assert p.swap().a == "x" and p.swap().swap().a == 1 and p.nest().a == [1] and p.nest().b == (1, "x")
    assert p.nest().more == [] and Slot(2).pair().v == (2, 2)


class Codec[T]:
    def name(self) -> str:
        return "codec"

    def enc(self, v: T) -> str:
        return "?"


class OptCodec[T](Codec[T | None]):
    inner: Codec[T]

    def __init__(self, inner: Codec[T]) -> None:
        self.inner = inner

    def enc(self, v: T | None) -> str:
        return "none" if v is None else self.inner.enc(v)


class ListCodec[T](Codec[list[T]]):
    inner: Codec[T]

    def __init__(self, inner: Codec[T]) -> None:
        self.inner = inner

    def enc(self, v: list[T]) -> str:
        return "[" + ",".join([self.inner.enc(x) for x in v]) + "]"


class FnCodec[T](Codec[T]):
    fn: Callable[[T], str]

    def __init__(self, fn: Callable[[T], str]) -> None:
        self.fn = fn

    def enc(self, v: T) -> str:
        return self.fn(v)


class Phantom[T]:
    def name(self) -> str:
        return "phantom"


class PhantomList[T](Phantom[list[T]]):
    inner: Phantom[T]

    def __init__(self, inner: Phantom[T]) -> None:
        self.inner = inner


class OptPhantom[T](Phantom[T | None]):
    pass


def test_generic_bases_of_other_arguments() -> None:
    c: Codec[int] = FnCodec(lambda v: str(v + 1))
    o: Codec[int | None] = OptCodec(c)
    assert o.enc(None) == "none" and o.enc(1) == "2"
    grid = ListCodec(ListCodec(c))
    assert grid.enc([[1, 2], [3]]) == "[[2,3],[4]]"
    assert ListCodec(OptCodec(c)).enc([1, None]) == "[2,none]"
    i: Phantom[int] = Phantom()
    lists = PhantomList(PhantomList(i))
    assert lists.name() == "phantom" and lists.inner.name() == "phantom"
    opt: Phantom[int | None] = OptPhantom[int]()
    assert opt.name() == "phantom"


class Component:
    entity: int = -1


class Store[C: Component]:
    items: dict[int, C]

    def __init__(self) -> None:
        self.items = {}

    def add(self, e: int, c: C) -> None:
        c.entity = e
        self.items[e] = c

    def get(self, e: int) -> C | None:
        return self.items.get(e)

    def fresh(self) -> Store[C]:
        return Store()


class Body(Component):
    r: float = 0.5
    touching: Store[Body] | None = None

    def link(self, other: Body) -> Store[Body]:
        store: Store[Body] = Store()
        store.add(other.entity, other)
        self.touching = store
        return store


class AWorld:
    bodies: Store[Body]
    by_name: dict[str, Store[Body]]

    def __init__(self) -> None:
        self.bodies = Store()
        self.by_name = {}

    def named(self, name: str, default: Store[Body] | None = None) -> Store[Body]:
        return self.by_name.get(name, default if default is not None else self.bodies)


def copied[C: Component](s: Store[C]) -> Store[C]:
    out: Store[C] = Store()
    for e, c in s.items.items():
        out.add(e, c)
    return out


def test_bounded_argument_declared_later() -> None:
    w = AWorld()
    a, b = Body(), Body()
    w.bodies.add(1, a)
    w.bodies.add(2, b)
    got = w.bodies.get(1)
    assert got is a and a.link(b).get(2) is b and w.bodies.get(3) is None
    assert w.named("x") is w.bodies and copied(w.bodies).get(2) is b
    assert w.bodies.fresh().get(1) is None


class Nest[T]:
    v: T
    label: str

    def __init__(self, v: T, label: str) -> None:
        self.v = v
        self.label = label

    def many(self) -> Nest[list[T]]:
        return Nest([self.v], self.label + "*")

    def zipped[U](self, other: Nest[U]) -> Nest[tuple[T, U]]:
        return Nest((self.v, other.v), self.label + other.label)

    @final
    def inner_label(self) -> str:
        boxed = Nest([self.v], "in")
        return boxed.label + self.label


class SubNest[T](Nest[T]):
    pass


def test_methods_growing_their_own_class() -> None:
    n = Nest(1, "n")
    assert n.many().v == [1] and n.many().many().v == [[1]] and n.many().many().label == "n**"
    assert n.zipped(n.many()).v == (1, [1]) and n.inner_label() == "inn"
    assert SubNest("s", "q").many().v == ["s"]


class Graph[N]:
    nodes: list[N]
    directed: bool

    def __init__(self, *, directed: bool = True) -> None:
        self.nodes = []
        self.directed = directed

    def map_nodes[M](self, fn: Callable[[N], M]) -> Graph[M]:
        g: Graph[M] = Graph(directed=self.directed)
        for n in self.nodes:
            g.nodes.append(fn(n))
        return g

    def empty(self) -> Graph[N]:
        return Graph[N](directed=not self.directed)


def test_keyword_only_constructor_of_a_dependent_class() -> None:
    g: Graph[int] = Graph(directed=False)
    g.nodes.append(2)
    assert g.map_nodes(lambda n: "abc"[n]).nodes == ["c"] and not g.map_nodes(str).directed
    assert g.empty().directed and g.empty().nodes == []


class Event:
    pass


class Created(Event):
    name: str = "ann"


class Bus:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def on[E: Event](self, kind: type[E], fn: Callable[[E], str]) -> str:
        self.log.append(kind.__name__)
        return kind.__name__


def make[E: Event](kind: type[E], fn: Callable[[E], str]) -> str:
    return kind.__name__


def of_kind[E: Event](kind: type[E], events: Iterable[E], fallback: E | None = None) -> str:
    return kind.__name__ + str(len(list(events))) + str(fallback is None)


def test_class_argument_next_to_its_instances() -> None:
    assert make(Created, lambda e: e.name) == "Created" and make(Event, lambda e: "x") == "Event"
    assert Bus().on(Created, lambda e: e.name.upper()) == "Created"
    assert of_kind(Created, [Created()]) == "Created1True" and of_kind(Created, [], Created()) == "Created0False"


class Ty:
    def name(self) -> str:
        return "ty"


class TVar(Ty):
    id: int = 1

    def name(self) -> str:
        return "tvar"


class Reg[V]:
    items: dict[str, V]

    def __init__(self) -> None:
        self.items = {}

    def get(self, k: str, d: V | None = None) -> V | None:
        return self.items.get(k, d)

    def sure(self, k: str, d: V) -> V:
        return self.items.get(k, d)


def pick[T](x: T | None, d: T) -> T:
    return d if x is None else x


def lookup(t: Ty | None, table: dict[int, Ty]) -> Ty:
    if isinstance(t, TVar):
        r: Reg[Ty] = Reg()
        found = r.get("x", t)
        assert found is t and r.sure("x", t) is t and pick(t, Ty()) is t and pick(None, t) is t
        assert table.pop(t.id, t) is t
        return table.get(t.id, t)
    return Ty() if t is None else table.get(1, t)


def test_default_narrowed_to_a_subclass() -> None:
    v = TVar()
    assert lookup(v, {}) is v and lookup(None, {}).name() == "ty" and lookup(Ty(), {1: v}) is v
    prices: dict[str, float] = {}
    assert prices.get("a", 1.5) == 1.5 and pick(None, 4) + 1 == 5


class PQ[P, T]:
    items: list[tuple[P, int, T]]
    opt: list[tuple[P, T | None]]

    def __init__(self) -> None:
        self.items = []
        self.opt = []

    def push(self, prio: P, item: T) -> None:
        self.items.insert(0, (prio, 1, item))
        self.opt.insert(0, (prio, None))
        self.opt.insert(0, (prio, item))


def test_tuples_into_an_overloaded_parameter() -> None:
    q: PQ[float, str] = PQ()
    q.push(1.0, "a")
    assert q.items == [(1.0, 1, "a")] and q.opt == [(1.0, "a"), (1.0, None)]
    a: list[tuple[float, object]] = []
    a.insert(0, (1, "x"))
    b: list[tuple[str, int | None]] = []
    b.insert(0, ("x", None))
    b.insert(0, ("y", 2))
    c: list[tuple[Ty, list[float]]] = []
    c.insert(0, (TVar(), [1, 2]))
    d: list[tuple[int, tuple[float, str | None]]] = []
    d.insert(0, (1, (2, None)))
    pair = (3, 4)
    e: list[tuple[float, float]] = []
    e.insert(0, pair)
    assert a == [(1.0, "x")] and b == [("y", 2), ("x", None)] and c[0][1] == [1.0, 2.0] and c[0][0].name() == "tvar"
    assert d == [(1, (2.0, None))] and e == [(3.0, 4.0)]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constructions_in_generic_bodies, test_constructions_in_generic_bodies.__name__)
    registry.add_test_method(test_generic_bases_of_other_arguments, test_generic_bases_of_other_arguments.__name__)
    registry.add_test_method(test_bounded_argument_declared_later, test_bounded_argument_declared_later.__name__)
    registry.add_test_method(test_methods_growing_their_own_class, test_methods_growing_their_own_class.__name__)
    registry.add_test_method(test_keyword_only_constructor_of_a_dependent_class,
                             test_keyword_only_constructor_of_a_dependent_class.__name__)
    registry.add_test_method(test_class_argument_next_to_its_instances, test_class_argument_next_to_its_instances.__name__)
    registry.add_test_method(test_default_narrowed_to_a_subclass, test_default_narrowed_to_a_subclass.__name__)
    registry.add_test_method(test_tuples_into_an_overloaded_parameter, test_tuples_into_an_overloaded_parameter.__name__)
