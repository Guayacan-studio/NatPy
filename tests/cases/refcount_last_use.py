# natpy-test: kind=case expect=run
# summary: a handle given up at its last use (refcount-elision.md Phase 2), whatever the destructor of what it holds:
#   call arguments, forwarded parameters, container elements, field stores, yields, narrowed and deferred locals,
#   arguments evaluated ahead. Each `__del__` runs once and never before the object's last use (memory-model.md §4).
from __future__ import annotations
from collections.abc import Callable, Iterator
from typing import final
from test_registry import ITestRegistry
from natpy import __emit_cpp__
import threading


_dead: list[str] = []


class Loud:
    tag: str
    gone: bool

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.gone = False

    # On the collector's thread under the GC: `_dead` is read only after a collection, `gone` only through a live handle.
    def __del__(self) -> None:
        self.gone = True
        _dead.append(self.tag)

    def use(self) -> int:
        assert not self.gone
        return len(self.tag)

    def twice(self, other: Loud) -> int:
        n = other.use()
        return n + self.use()


class Louder(Loud):
    pass


class Shelf:
    items: list[Loud]
    spare: Loud | None

    def __init__(self) -> None:
        self.items = []
        self.spare = None

    def _keep(self, x: Loud) -> None:
        self.items.append(x)

    def keep(self, x: Loud) -> None:
        self._keep(x)

    def swap(self, x: Loud) -> Loud | None:
        old = self.spare
        self.spare = x
        return old


def _force_collect() -> None:
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def each_died_once(tags: list[str]) -> bool:
    _force_collect()
    ok = sorted(_dead) == sorted(tags)
    _dead.clear()
    return ok


def drop(x: Loud) -> int:
    return x.use()


def drop_and_raise(x: Loud) -> None:
    x.use()
    raise ValueError(x.tag)


def take(x: Loud) -> Loud:
    return x


# ---- arguments ----

def local_argument() -> int:
    x = Loud("a")
    n = x.use()
    return n + take(x).use()


def argument_read_twice() -> int:
    x = Loud("b")
    return x.twice(x) + len([x, x])


def argument_with_its_field() -> int:
    x = Loud("c")
    return paired(x.tag, x) + paired(take(x).tag, x)


def paired(tag: str, x: Loud) -> int:
    assert x.tag == tag
    return x.use()


def in_both_arms(flag: bool) -> int:
    x = Loud("d1" if flag else "d2")
    return drop(take(x)) if flag else take(x).use()


def forwarded(shelf: Shelf, x: Loud) -> int:
    n = x.use()
    shelf.keep(x)
    return n


def forwarded_twice(shelf: Shelf, x: Loud) -> int:
    shelf.keep(x)
    shelf.keep(x)
    return x.use()


def forwarded_while_aliased(shelf: Shelf, x: Loud) -> int:
    alias = x
    shelf.keep(take(x))
    shelf.items.clear()
    return alias.use()


def forwarded_in_a_loop(shelf: Shelf, x: Loud) -> int:
    for _ in range(3):
        shelf.keep(x)
    return len(shelf.items)


def forwarded_on_the_way_out(shelf: Shelf, x: Loud) -> int:
    for i in range(3):
        if i == 1:
            shelf.keep(x)
            break
        x.use()
    return len(shelf.items)


def test_arguments() -> None:
    assert local_argument() == 2 and each_died_once(["a"])
    assert argument_read_twice() == 4 and each_died_once(["b"])
    assert argument_with_its_field() == 2 and each_died_once(["c"])
    assert in_both_arms(True) + in_both_arms(False) == 4 and each_died_once(["d1", "d2"])


def use_forwarded_parameters() -> None:
    shelf = Shelf()
    assert forwarded(shelf, Loud("a")) == 1
    kept = Loud("b")
    assert forwarded(shelf, kept) == 1 and kept.use() == 1
    assert forwarded_twice(shelf, Loud("c")) == 1
    assert [x.tag for x in shelf.items] == ["a", "b", "c", "c"]
    for x in shelf.items:
        x.use()
    assert forwarded_while_aliased(shelf, Loud("d")) == 1
    assert forwarded_in_a_loop(shelf, Loud("e")) == 3
    assert forwarded_on_the_way_out(shelf, Loud("f")) == 4
    kept.use()
    shelf.items.clear()


def test_forwarded_parameters() -> None:
    use_forwarded_parameters()
    assert each_died_once(["a", "b", "c", "d", "e", "f"])


class Tray(Shelf):
    label: str

    def __init__(self, x: Loud, label: str = "tray", *more: Loud) -> None:
        super().__init__()
        self.label = label
        self.keep(x)
        for m in more:
            self.keep(m)

    def keep(self, x: Loud) -> None:
        super().keep(x)

    def keep_maybe(self, x: Loud | None = None, *, last: Loud | None = None) -> None:
        if x is not None:
            self.keep(x)
        if last is not None:
            self.keep(last)

    def keep_later(self, x: Loud) -> Callable[[], None]:
        return lambda: self.keep(x)

    def keep_or_not(self, x: Loud, fail: bool) -> int:
        try:
            if fail:
                raise ValueError("no")
        except ValueError:
            return x.use()
        else:
            self.keep(x)
        finally:
            self.label = "done"
        return 0


def use_other_ways_to_forward() -> None:
    tray = Tray(Loud("a"), "t", Loud("b"), Loud("c"))
    tray.keep_maybe()
    tray.keep_maybe(Loud("d"))
    tray.keep_maybe(last=Loud("e"), x=Loud("f"))
    later = tray.keep_later(Loud("g"))
    later()
    later()
    assert tray.keep_or_not(Loud("h"), True) == 1 and tray.keep_or_not(Loud("i"), False) == 0
    assert "".join([x.tag for x in tray.items]) == "abcdfeggi"
    assert sum([x.use() for x in tray.items]) == 9


def test_other_ways_to_forward() -> None:
    use_other_ways_to_forward()
    assert each_died_once(["a", "b", "c", "d", "e", "f", "g", "h", "i"])


# ---- exceptions ----

def handler_reads_it() -> int:
    x = Loud("a")
    try:
        drop_and_raise(x)
    except ValueError:
        return x.use()
    return 0


def finally_reads_it() -> int:
    x = Loud("b")
    log: list[int] = []
    try:
        try:
            drop_and_raise(take(x))
        finally:
            log.append(x.use())
    except ValueError as e:
        log.append(len(str(e)))
    return sum(log)


def bound_again_after_the_raise(x: Loud) -> int:
    try:
        x = take_or_raise(x, True)
    except ValueError:
        return x.use()
    return 0


def take_or_raise(x: Loud, fail: bool) -> Loud:
    if fail:
        raise ValueError(x.tag)
    return x


def return_through_finally(shelf: Shelf) -> Loud:
    x = Loud("d")
    try:
        return x
    finally:
        shelf.items.clear()


def raised_after_the_move(shelf: Shelf) -> int:
    x = Loud("e")
    try:
        shelf.keep(x)
        raise ValueError("late")
    except ValueError:
        return shelf.items[0].use()


def test_exceptions() -> None:
    assert handler_reads_it() == 1 and each_died_once(["a"])
    assert finally_reads_it() == 2 and each_died_once(["b"])
    assert bound_again_after_the_raise(Loud("c")) == 1 and each_died_once(["c"])
    shelf = Shelf()
    assert return_through_finally(shelf).use() == 1 and each_died_once(["d"])
    assert raised_after_the_move(shelf) == 1
    shelf.items.clear()
    assert each_died_once(["e"])


# ---- containers, fields, loops ----

def element_of_displays() -> int:
    a = Loud("a")
    b = Loud("b")
    c = Loud("c")
    d = Loud("d")
    xs = [a, b]
    pair = (c, 1)
    table = {"d": d}
    return sum([x.use() for x in xs]) + pair[0].use() + table["d"].use()


def swapped() -> str:
    a = Loud("a")
    b = Loud("b")
    a, b = b, a
    return a.tag + b.tag


def carried_by_a_loop(n: int) -> int:
    total = 0
    last = Loud("0")
    for i in range(1, n):
        x = Loud(str(i))
        total += last.use()
        last = x
    return total + last.use()


def stored_in_a_field() -> int:
    shelf = Shelf()
    first = Loud("a")
    second = Louder("b")
    assert shelf.swap(first) is None
    old = shelf.swap(second)
    assert old is not None
    n = old.use()
    spare = shelf.spare
    assert spare is not None
    return n + spare.use()


def test_containers_fields_and_loops() -> None:
    assert element_of_displays() == 4 and each_died_once(["a", "b", "c", "d"])
    assert swapped() == "ba" and each_died_once(["a", "b"])
    assert carried_by_a_loop(4) == 4 and each_died_once(["0", "1", "2", "3"])
    assert stored_in_a_field() == 2 and each_died_once(["a", "b"])


# A list given to a call on the way out of the loop that iterates it.
def given_up_while_iterated() -> int:
    xs = [Loud("a"), Loud("b"), Loud("c")]
    for x in xs:
        if x.tag == "b":
            n = emptied(xs)
            return n + x.use()
    return 0


def emptied(xs: list[Loud]) -> int:
    n = len(xs)
    xs = []
    return n + len(xs)


def tuple_given_up_while_indexed() -> int:
    t = (Loud("a"), Loud("b"), Loud("c"))
    for i in range(3):
        x = t[i]
        if x.tag == "b":
            n = first_of(t)
            return n + x.use()
    return 0


def first_of(t: tuple[Loud, Loud, Loud]) -> int:
    n = t[0].use()
    t = (Loud("x"), Loud("y"), Loud("z"))
    return n


class Cell:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def tuple_dropped_while_indexed() -> int:
    t = (Cell(1), Cell(2), Cell(3))
    for i in range(3):
        x = t[i]
        if x.n == 2:
            hold = [t]
            hold.clear()
            return x.n
    return 0


@final
class Fin:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def list_dropped_before_the_loop_ends(n: int) -> int:
    xs = [Fin(i) for i in range(n)]
    best = Fin(-1)
    k = 0
    for x in xs:
        if x.n == 2:
            best = x
            hold = [xs]
            k = len(hold)
            break
    return best.n + k


def best_of_a_dropped_list(cells: list[Cell]) -> int:
    xs = list(cells)
    cells.clear()
    best = Cell(-1)
    worst = Cell(-2)
    for x in xs:
        if x.n > best.n:
            best = x
        if x.n > 3:
            worst = x
            ys = [xs]
            best = x if len(ys) == 0 else best
            break
    return best.n * 10 + worst.n


def test_a_container_given_up_inside_its_loop() -> None:
    assert given_up_while_iterated() == 4 and each_died_once(["a", "b", "c"])
    assert tuple_given_up_while_indexed() == 2 and each_died_once(["a", "b", "c", "x", "y", "z"])
    assert tuple_dropped_while_indexed() == 2 and list_dropped_before_the_loop_ends(5) == 3
    assert best_of_a_dropped_list([Cell(1), Cell(5), Cell(2)]) == 55


# ---- a destructor that empties the list the loop reads ----

_pool: list[Loud] = []


class Emptier(Loud):
    def __del__(self) -> None:
        self.gone = True
        _dead.append(self.tag)
        _pool.clear()


def lowest_and_highest() -> int:
    low: Loud = Emptier("low")
    high: Loud = Emptier("high")
    for x in _pool:
        if x.tag == "p1":
            low = x
        if x.tag == "p3":
            high = x
    return low.use() * 10 + high.use()


def test_a_destructor_after_the_loop() -> None:
    _pool.extend([Loud("p1"), Loud("p2"), Loud("p3")])
    # `low`'s first value may go at the store, which ends the loop, or after it.
    assert lowest_and_highest() in (22, 24)
    _pool.clear()
    assert each_died_once(["low", "high", "p1", "p2", "p3"])


# ---- nullable locals and parameters ----

class Link:
    x: Loud
    next: Link | None

    def __init__(self, x: Loud, next: Link | None) -> None:
        self.x = x
        self.next = next


def chain(n: int) -> Link:
    head: Link | None = None
    for i in range(n):
        head = Link(Loud(str(i)), head)
    if head is None:
        raise ValueError("empty")
    return head


def length(at: Link | None) -> int:
    if at is None:
        return 0
    return at.x.use() + length(at.next)


def same(a: Link | None, b: Link | None) -> bool:
    if a is None or b is None:
        return a is b
    return a is b or (a.x is b.x and same(a.next, b.next))


def last_of(at: Link) -> Link:
    here = at
    while here.next is not None:
        here = here.next
    return here


def found(at: Link | None, tag: str) -> Link | None:
    while at is not None:
        if at.x.tag == tag:
            return at
        at = at.next
    return None


def found_or_raise(at: Link, tag: str) -> Link:
    hit = found(at, tag)
    if hit is None:
        raise KeyError(tag)
    return hit


def cut(at: Link | None) -> Link | None:
    if at is not None:
        rest = at.next
        at.next = None
        return rest
    return at


def use_nullable() -> None:
    head = chain(4)
    assert length(head) == 4 and length(None) == 0
    assert same(head, head) and same(None, None) and not same(head, None)
    assert last_of(head).x.use() == 1
    hit = found_or_raise(head, "1")
    assert hit.x.tag == "1" and length(hit) == 2
    missing = 0
    try:
        found_or_raise(head, "9")
    except KeyError:
        missing = 1
    assert missing == 1
    rest = cut(head)
    assert length(head) == 1 and length(rest) == 3


def test_nullable() -> None:
    use_nullable()
    assert each_died_once(["0", "1", "2", "3"])


# ---- generators, closures, threads ----

def louds(tags: list[str]) -> Iterator[Loud]:
    for t in tags:
        x = Loud(t)
        yield x


def kept_by_the_generator(tag: str) -> Iterator[Loud]:
    x = Loud(tag)
    yield x
    x.use()
    yield x


def closed_early(tag: str, log: list[int]) -> Iterator[Loud]:
    x = Loud(tag)
    try:
        yield x
    finally:
        log.append(x.use())


def passed_on(x: Loud) -> Iterator[Loud]:
    yield x


def use_generators() -> None:
    assert sum([x.use() for x in louds(["a", "b"])]) == 2 and each_died_once(["a", "b"])
    seen: list[Loud] = []
    for x in kept_by_the_generator("c"):
        seen.append(x)
    assert len(seen) == 2 and seen[0] is seen[1] and seen[0].use() == 1
    log: list[int] = []
    for x in closed_early("d", log):
        x.use()
        break
    assert log == [1]
    for x in passed_on(Loud("e")):
        assert x.use() == 1


def test_generators() -> None:
    use_generators()
    assert each_died_once(["c", "d", "e"])


def captured_then_given_up(shelf: Shelf) -> Callable[[], int]:
    x = Loud("a")
    read = lambda: x.use()
    shelf.keep(x)
    return read


def called_after_the_move(shelf: Shelf) -> int:
    x = Loud("b")

    def read() -> int:
        return x.use()

    shelf.keep(x)
    shelf.items.clear()
    return read()


def handed_to_a_thread() -> int:
    x = Loud("c")
    out: list[int] = []

    def work() -> None:
        out.append(x.use())

    t = threading.Thread(target=work)
    t.start()
    t.join()
    return out[0] + drop(take(x))


def use_closures_and_threads() -> None:
    shelf = Shelf()
    read = captured_then_given_up(shelf)
    shelf.items.clear()
    assert read() == 1
    assert called_after_the_move(shelf) == 1
    assert handed_to_a_thread() == 2


def test_closures_and_threads() -> None:
    use_closures_and_threads()
    assert each_died_once(["a", "b", "c"])


# ---- arguments evaluated ahead of the call ----

def join3(a: Loud, b: Loud, c: Loud) -> str:
    return a.tag + b.tag + c.tag


def logged(log: list[str], x: Loud) -> Loud:
    log.append(x.tag)
    return x


def use_arguments_evaluated_ahead() -> None:
    log: list[str] = []
    assert join3(logged(log, Loud("a")), logged(log, Loud("b")), logged(log, Loud("c"))) == "abc"
    assert log == ["a", "b", "c"]
    xs = [logged(log, Loud("d")), logged(log, Loud("e"))]
    assert xs[0].use() + xs[1].use() == 2 and log[3:] == ["d", "e"]
    pair = (logged(log, Loud("f")), logged(log, Loud("g")))
    assert pair[0].use() + pair[1].use() == 2


def test_arguments_evaluated_ahead() -> None:
    use_arguments_evaluated_ahead()
    assert each_died_once(["a", "b", "c", "d", "e", "f", "g"])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_arguments, test_arguments.__name__)
    registry.add_test_method(test_forwarded_parameters, test_forwarded_parameters.__name__)
    registry.add_test_method(test_other_ways_to_forward, test_other_ways_to_forward.__name__)
    registry.add_test_method(test_exceptions, test_exceptions.__name__)
    registry.add_test_method(test_containers_fields_and_loops, test_containers_fields_and_loops.__name__)
    registry.add_test_method(test_a_container_given_up_inside_its_loop, test_a_container_given_up_inside_its_loop.__name__)
    registry.add_test_method(test_a_destructor_after_the_loop, test_a_destructor_after_the_loop.__name__)
    registry.add_test_method(test_nullable, test_nullable.__name__)
    registry.add_test_method(test_generators, test_generators.__name__)
    registry.add_test_method(test_closures_and_threads, test_closures_and_threads.__name__)
    registry.add_test_method(test_arguments_evaluated_ahead, test_arguments_evaluated_ahead.__name__)
