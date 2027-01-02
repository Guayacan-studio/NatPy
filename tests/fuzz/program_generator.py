"""Random well-typed programs for tests/fuzz/fuzz_programs.py.

A generated module is a set of independent `case_N` functions over a few shared classes and functions, and every value
it computes is printed. It is well typed by construction and stays inside what NatPy promises to do as CPython does, so
each difference is worth reading. Where NatPy deviates on purpose (AGENTS.md, "Deliberate deviations"), the generator
either does not produce the construct (the iteration order of a dict, a closure over a variable that changes) or marks
the place: `_F(e)` and `_I(e)` are an int or a bool stored in a `float` or `int` slot, which NatPy converts. The driver
drops the marks for natpy and defines them as conversions for CPython.
"""
from __future__ import annotations

import random
from collections.abc import Callable

Type = tuple

INT, FLOAT, BOOL, STR, OBJ = ("int",), ("float",), ("bool",), ("str",), ("object",)
SCALARS = (INT, FLOAT, BOOL, STR)


def opt(t: Type) -> Type:
    return ("opt", t)


def lst(t: Type) -> Type:
    return ("list", t)


def spell(t: Type) -> str:
    name, args = t[0], t[1:]
    if name == "opt":
        return f"{spell(args[0])} | None"
    if name == "fn":
        return f"Callable[[{', '.join(spell(a) for a in args[:-1])}], {spell(args[-1])}]"
    if name == "cls":
        return args[0]
    return f"{name}[{', '.join(spell(a) for a in args)}]" if args else name


class Var:
    """`cur`: the type narrowing gives it here; `const`: never assigned again; `fixed`: nor bound again by a loop."""
    __slots__ = ("name", "decl", "cur", "level", "const", "fixed")

    def __init__(self, name: str, decl: Type, cur: Type, level: int, const: bool, fixed: bool) -> None:
        self.name, self.decl, self.cur, self.level, self.const, self.fixed = name, decl, cur, level, const, fixed


class Env:
    """The variables a piece of code can read, with the types that narrowing gives them there."""

    def __init__(self, vars: list[Var], level: int = 0, loop: bool = False) -> None:
        self.vars, self.level, self.loop = vars, level, loop

    def inner(self, loop: bool | None = None) -> Env:
        return Env([Var(v.name, v.decl, v.cur, v.level, v.const, v.fixed) for v in self.vars], self.level + 1,
                   self.loop if loop is None else loop)

    def add(self, name: str, t: Type, const: bool = False, cur: Type | None = None) -> None:
        self.vars.append(Var(name, t, cur or t, self.level, const, const and not self.loop))

    def closure(self) -> Env:
        """What a lambda may capture: closures capture by value, so only what never changes."""
        return Env([Var(v.name, v.cur, v.cur, 0, True, True) for v in self.vars if v.fixed], self.level + 1)


class Cls:
    def __init__(self, name: str, kind: str, base: Cls | None) -> None:
        self.name, self.kind, self.base = name, kind, base
        self.init: list[tuple[str, Type, bool]] = []  # the parameters of __init__; True: it has a default
        self.fields: list[tuple[str, Type]] = []
        self.dunders: dict[str, tuple[Type, Type]] = {}  # name: (the type of `other`, the result)
        self.methods: dict[str, tuple[list[Type], Type]] = {}
        self.props: dict[str, Type] = {}
        self.traced_eq = any(k.traced_eq for k in ([base] if base else []))

    def lineage(self) -> list[Cls]:
        out: list[Cls] = []
        c: Cls | None = self
        while c:
            out.append(c)
            c = c.base
        return out

    def all(self, what: str) -> list:
        """The members of the class and its bases, nearest first."""
        found: dict = {}
        for c in self.lineage():
            members = getattr(c, what)
            for k, v in (members.items() if isinstance(members, dict) else members):
                found.setdefault(k, v)
        return list(found.items())


PRELUDE = '''from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, IntEnum

from natpy import value_type


class Color(Enum):
    RED = 1
    BLUE = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 5


class Oops(Exception):
    pass


class Worse(Oops):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("worse " + str(code))
        self.code = code


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    def swap(self, v: T) -> T:
        old = self.v
        self.v = v
        return old

    def maybe(self, c: bool) -> T | None:
        return self.v if c else None

    def __repr__(self) -> str:
        return f"Box({self.v!r})"


class Ctx:
    name: str
    quiet: bool

    def __init__(self, name: str, quiet: bool) -> None:
        self.name = name
        self.quiet = quiet

    def __enter__(self) -> str:
        print("enter", self.name)
        return self.name

    def __exit__(self, kind: object, value: object, trace: object) -> None:
        print("exit", self.name, value is None)


def tr[T](k: int, v: T) -> T:
    print("tr", k, v)
    return v


def pick[T](xs: Sequence[T], i: int, d: T) -> T:
    return xs[i] if 0 <= i < len(xs) else d


def first[T](xs: Iterable[T]) -> T | None:
    for x in xs:
        return x
    return None


def orelse[T](v: T | None, d: T) -> T:
    return v if v is not None else d


def apply[A, B](f: Callable[[A], B], a: A) -> B:
    return f(a)


def upto(n: int) -> Iterator[int]:
    i = 0
    while i < n:
        yield i
        i += 1


def show(v: object | None) -> str:
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "bool " + str(v)
    if isinstance(v, int):
        return "int " + str(v + 1)
    if isinstance(v, str):
        return "str " + v
    return "other " + repr(v)


def kind(v: int | str | None) -> str:
    if v is None:
        return "None"
    if isinstance(v, str):
        return "s" + v
    return "i" + str(v)


class Shape(ABC):
    @abstractmethod
    def area(self) -> float: ...

    def label(self, n: int = 1) -> str:
        return "shape " + str(self.area() * n)


class Square(Shape):
    side: float

    def __init__(self, side: float) -> None:
        self.side = side

    def area(self) -> float:
        return self.side * self.side


class Named(Square):
    name: str

    def __init__(self, side: float, name: str) -> None:
        super().__init__(side)
        self.name = name

    def label(self, n: int = 1) -> str:
        return self.name + " " + super().label(n)

    @staticmethod
    def unit(name: str) -> Named:
        return Named(1.0, name)


class Counted[T](Box[T]):
    n: int

    def __init__(self, v: T, n: int = 0) -> None:
        super().__init__(v)
        self.n = n

    def get(self) -> T:
        self.n += 1
        return super().get()


def total(shapes: Sequence[Shape]) -> float:
    t = 0.0
    for s in shapes:
        t += s.area()
    return t


def size(xs: Iterable[object | None]) -> int:
    n = 0
    for _ in xs:
        n += 1
    return n


def lookup[V](m: Mapping[str, V], k: str) -> V | None:
    return m.get(k)


def largest[T: (int, float, str)](xs: Sequence[T], d: T) -> T:
    best = d
    for x in xs:
        if x > best:
            best = x
    return best


def joined(sep: str, *parts: str) -> str:
    return sep.join(parts)


def leaving(k: int) -> str:
    for i in range(3):
        try:
            if i == k:
                return "return " + str(i)
            if i + 3 == k:
                break
            if i + 6 == k:
                raise Worse(i)
        except Oops as e:
            print("caught", e)
            continue
        finally:
            print("finally", i)
    else:
        return "else"
    return "end"


def run(k: int, f: Callable[[], None]) -> None:
    print("case", k)
    try:
        f()
    except Exception as e:
        print("raised", type(e).__name__)
'''


ASYNC_PRELUDE = '''import asyncio
from collections.abc import AsyncIterator, Awaitable, Coroutine
from typing import Any


class Actx:
    name: str
    turns: int

    def __init__(self, name: str, turns: int) -> None:
        self.name = name
        self.turns = turns

    async def __aenter__(self) -> str:
        print("aenter", self.name)
        await turns(self.turns)
        return self.name

    async def __aexit__(self, kind: object, value: object, trace: object) -> None:
        await turns(self.turns)
        print("aexit", self.name, value is None)


async def turns(n: int) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


async def at_once[T](v: T) -> T:
    return v


async def later[T](n: int, v: T) -> T:
    await turns(n)
    return v


async def atr[T](k: int, n: int, v: T) -> T:
    print("atr", k)
    await turns(n)
    print("atr", k, v)
    return v


async def waited[T](c: Awaitable[T]) -> T:
    return await c


async def each[T](n: int, xs: Sequence[T]) -> AsyncIterator[T]:
    for x in xs:
        await turns(n)
        yield x


async def alone(case: Coroutine[Any, Any, None]) -> None:
    """Runs `case` and then what it left running, so that nothing is cancelled in the order of a set."""
    try:
        await case
    finally:
        while len(asyncio.all_tasks()) > 1:
            await asyncio.sleep(0)
'''


class Generator:
    def __init__(self, seed: int, cases: int) -> None:
        self.r = random.Random(seed)
        self.n = 0
        self.classes: list[Cls] = []
        self.functions: list[tuple[str, list[tuple[str, Type, bool, bool]], Type]] = []
        self.producers: list[tuple[str, list[tuple[str, Type, bool, bool]], Type]] = []  # generators, by item type
        self.cases = cases
        self.traces = 0
        self.asynchronous = self.chance(0.5)  # whether the module uses async at all
        self.coroutine = False  # inside an `async def`
        self.coroutines: list[tuple[str, list[tuple[str, Type, bool, bool]], Type]] = []
        self.streams: list[tuple[str, list[tuple[str, Type, bool, bool]], Type]] = []  # async generators, by item type
        self.enclosed = 0  # > 0 inside a lambda or a comprehension, where a walrus would bind elsewhere

    # --- choices ---------------------------------------------------------------------------------------------------
    def fresh(self, p: str) -> str:
        self.n += 1
        return f"{p}{self.n}"

    def chance(self, p: float) -> bool:
        return self.r.random() < p

    def klass(self, t: Type) -> Cls:
        return next(c for c in self.classes if c.name == t[1])

    def subclasses(self, t: Type) -> list[Cls]:
        return [c for c in self.classes if any(b.name == t[1] for b in c.lineage())]

    def is_value(self, t: Type) -> bool:
        return t[0] == "cls" and self.klass(t).kind == "value"

    def hashable(self, t: Type) -> bool:
        return t in (INT, STR, BOOL) or t[0] == "tuple" and all(self.hashable(a) for a in t[1:])

    def ordered(self, t: Type) -> bool:
        return t in SCALARS or t[0] in ("tuple", "list") and all(self.ordered(a) for a in t[1:])

    def printable(self, t: Type) -> bool:
        """Whether printing a value of `t` shows no hash order and no address."""
        return t[0] not in ("dict", "set", "fn") and all(self.printable(a) for a in t[1:] if isinstance(a, tuple))

    def comparable(self, t: Type) -> bool:
        return t[0] != "fn" and all(self.comparable(a) for a in t[1:] if isinstance(a, tuple))

    def type(self, d: int = 2, container: bool = True) -> Type:
        r = self.r.random()
        if d == 0 or r < 0.38:
            return self.r.choice(SCALARS)
        if r < 0.56 and self.classes:
            return ("cls", self.r.choice(self.classes).name)
        if r < 0.70:
            return opt(self.type(d - 1, False) if self.chance(0.8) else self.type(d - 1))
        if r < 0.74:
            return OBJ
        if not container:
            return self.r.choice(SCALARS)
        if r < 0.86:
            return lst(self.type(d - 1))
        if r < 0.93:
            return ("tuple", *(self.type(d - 1) for _ in range(self.r.randint(1, 3))))
        if r < 0.96:
            return ("dict", self.r.choice((INT, STR)), self.type(d - 1))
        if r < 0.98:
            return ("set", self.r.choice((INT, STR)))
        return ("Box", self.type(d - 1, False))

    def value_type(self, d: int = 2) -> Type:
        """A type whose optional is not itself optional."""
        while True:
            t = self.type(d)
            if t[0] != "opt":
                return t

    def printed_type(self, d: int = 2) -> Type:
        while True:
            t = self.type(d)
            if self.printable(t):
                return t

    def inside(self, make: Callable[[], str]) -> str:
        """What `make` gives for the inside of a lambda or a comprehension."""
        self.enclosed += 1
        try:
            return make()
        finally:
            self.enclosed -= 1

    # --- expressions -----------------------------------------------------------------------------------------------
    def slot(self, t: Type, env: Env, d: int) -> tuple[str, Type]:
        """An expression that fits a slot of type `t`, and its static type (`t` less None where it cannot be None)."""
        if t == FLOAT and self.chance(0.2):
            return f"_F({self.expr(self.r.choice((INT, INT, BOOL)), env, d)})", t
        if t == INT and self.chance(0.05):
            return f"_I({self.expr(BOOL, env, d)})", t
        if t[0] == "opt":
            r = self.r.random()
            if r < 0.2:
                return "None", t
            if r < 0.6:
                return self.slot(t[1], env, d)[0], t[1]
            return self.expr(t, env, d), t
        if t == OBJ and self.chance(0.7):
            u = self.printed_type(1)
            return self.expr(u[1] if u[0] == "opt" else u, env, d), t
        if t[0] == "cls" and self.chance(0.4):
            return self.expr(("cls", self.r.choice(self.subclasses(t)).name), env, d), t
        return self.expr(t, env, d), t

    def s(self, t: Type, env: Env, d: int) -> str:
        return self.slot(t, env, d)[0]

    def expr(self, t: Type, env: Env, d: int) -> str:
        """An expression whose static type is `t`."""
        names = [v.name for v in env.vars if v.cur == t]
        if names and self.chance(0.35 if d > 0 else 0.75):
            return self.r.choice(names)
        if d <= 0:
            return self.leaf(t, env)
        if self.coroutine and not self.enclosed and t[0] != "fn" and self.chance(0.15):
            return f"(await {self.awaitable(t, env, d - 1)})"
        r = self.r.random()
        if r < 0.30:
            e = self.generic(t, env, d - 1)
            if e:
                return e
        return getattr(self, "e_" + t[0])(t, env, d - 1)

    def awaitable(self, t: Type, env: Env, d: int) -> str:
        """A coroutine that gives a `t`."""
        found = [f for f in self.coroutines if f[2] == t]
        if found and self.chance(0.6):
            return self.call(self.r.choice(found), env, d)
        r = self.r.randrange(4)
        if r == 0:
            return f"at_once({self.expr(t, env, d)})"
        if r == 1 and self.printable(t):
            self.traces += 1
            return f"atr({self.traces}, {self.r.randint(0, 2)}, {self.expr(t, env, d)})"
        if r == 2 and d > 0:
            return f"waited({self.awaitable(t, env, d - 1)})"
        return f"later({self.r.randint(0, 2)}, {self.expr(t, env, d)})"

    def suspending(self, env: Env, d: int) -> list[str]:
        """The statements only an `async def` may have."""
        r = self.r.randrange(7)
        if r == 0 and d > 0:
            v, inner = self.fresh("n"), env.inner()
            inner.add(v, STR)
            return [f"async with Actx({self.expr(STR, env, 1)}, {self.r.randint(0, 2)}) as {v}:",
                    *self.indent(self.block(inner, d - 1, 2))]
        if r in (1, 2) and d > 0:
            t = self.type(1)
            found = [f for f in self.streams if f[2] == t]
            items = self.call(self.r.choice(found), env, 1) if found else \
                f"each({self.r.randint(0, 2)}, {self.expr(lst(t), env, 2)})"
            self.widen(env)
            v, inner = self.fresh("i"), env.inner(True)
            inner.add(v, t, True)
            return [f"async for {v} in {items}:", *self.indent(self.block(inner, d - 1, 2))]
        if r == 3:
            t = self.type(1)
            v, x = self.fresh("v"), self.fresh("x")
            items = f"each({self.r.randint(0, 1)}, {self.expr(lst(t), env, 2)})"
            env.add(v, lst(t), True)
            return [f"{v} = [{x} async for {x} in {items}]", self.printed(lst(t), v)]
        if r == 4:  # of one type: a list; of several: a tuple
            kinds = [self.type(1) for _ in range(2)]
            names = [self.fresh("v") for _ in kinds]
            out = [f"{names[0]}, {names[1]} = await asyncio.gather({', '.join(self.awaitable(t, env, 2) for t in kinds)})"]
            for v, t in zip(names, kinds):
                env.add(v, t, True)
                out.append(self.printed(t, v))
            return out
        if r == 5:  # cancelled while it waits, or done by then
            t, v = self.type(1), self.fresh("t")
            return [f"{v} = asyncio.create_task({self.awaitable(t, env, 1)})", f"await turns({self.r.randint(0, 2)})",
                    f"print({v}.cancel())", "try:", f"    await {v}", "except asyncio.CancelledError:",
                    f"    print({v}.cancelled())"]
        t, task, v = self.type(1), self.fresh("t"), self.fresh("v")
        out = [f"{task} = asyncio.create_task({self.awaitable(t, env, 2)})", *self.stmt(env, 0), f"{v} = await {task}"]
        env.add(v, t, True)
        return [*out, self.printed(t, v)]

    def leaf(self, t: Type, env: Env) -> str:
        r, k = self.r, t[0]
        if t == INT:
            return str(r.choice((0, 1, 2, 3, 5, 7, 10, 64, 100, -1, -2, -7)))
        if t == FLOAT:
            return r.choice(("0.0", "0.5", "1.0", "2.25", "-1.5", "100.0", "1e10", "-0.0", "3.0"))
        if t == BOOL:
            return r.choice(("True", "False"))
        if t == STR:
            return repr(r.choice(("", "a", "b", "abc", "Hello", " x ", "12", "-7", "é", "a,b,c", "it's", "\n")))
        if t == OBJ:
            return self.r.choice(self.object_leaves(env))
        if k == "opt":
            inner = self.leaf(t[1], env)
            return f"(None if {self.leaf(BOOL, env)} else {inner})"
        if k == "list":
            return "[" + ", ".join(self.leaf(t[1], env) for _ in range(r.randint(1, 3))) + "]"
        if k == "tuple":
            return "(" + "".join(self.leaf(a, env) + ", " for a in t[1:]) + ")"
        if k == "dict":
            return "{" + f"{self.leaf(t[1], env)}: {self.leaf(t[2], env)}" + "}"
        if k == "set":
            return "{" + self.leaf(t[1], env) + "}"
        if k == "Box":
            return f"{spell(t)}({self.leaf(t[1], env)})"
        if k == "fn":
            return self.e_fn(t, env, 0)
        return self.construct(self.klass(t), env, 0)

    def object_leaves(self, env: Env) -> list[str]:
        return [f"Box[object]({self.leaf(self.r.choice(SCALARS), env)}).get()"]

    def construct(self, c: Cls, env: Env, d: int) -> str:
        args, keyword = [], False
        for name, t, default in c.init:
            if default and self.chance(0.4):
                keyword = True
                continue
            keyword = keyword or self.chance(0.15)
            v = self.s(t, env, d) if d > 0 else self.leaf(t, env)
            args.append(f"{name}={v}" if keyword else v)
        return f"{c.name}({', '.join(args)})"

    def nonnull_vars(self, env: Env) -> list[Var]:
        return [v for v in env.vars if v.cur[0] == "opt"]

    def generic(self, t: Type, env: Env, d: int) -> str | None:
        """The forms that can give a value of any type."""
        r = self.r.randrange(17)
        if t[0] == "fn" and not 10 <= r <= 11:  # a lambda takes its type from the slot it is written in
            return None
        if r == 0:
            return f"({self.expr(t, env, d)} if {self.cond(env, d)} else {self.expr(t, env, d)})"
        if r == 1:
            if not self.printable(t):
                return None
            self.traces += 1
            return f"tr({self.traces}, {self.expr(t, env, d)})"
        if r == 2 and t[0] != "opt":
            return f"orelse({self.expr(opt(t), env, d)}, {self.expr(t, env, d)})"
        if r == 3:
            return f"pick({self.expr(lst(t), env, d)}, {self.expr(INT, env, d)}, {self.expr(t, env, d)})"
        if r == 4:
            return f"{self.expr(lst(t), env, d)}[{self.r.choice((0, 0, -1, 1))}]"
        if r == 5:
            return f"Box[{spell(t)}]({self.s(t, env, d)}).{self.r.choice(('v', 'get()'))}"
        if r in (6, 7):
            found = [(v.name, f) for v in env.vars if v.cur[0] == "cls" for f, ft in self.klass(v.cur).all("fields")
                     if ft == t]
            found += [(v.name, f) for v in env.vars if v.cur[0] == "cls" for f, ft in self.klass(v.cur).all("props")
                      if ft == t]
            if found:
                return ".".join(self.r.choice(found))
        if r in (8, 9):
            found = [(v.name, m, sig) for v in env.vars if v.cur[0] == "cls"
                     for m, sig in self.klass(v.cur).all("methods") if sig[1] == t]
            if found:
                v, m, (params, _) = self.r.choice(found)
                return f"{v}.{m}({', '.join(self.s(p, env, d) for p in params)})"
        if r in (10, 11):
            found_f = [f for f in self.functions if f[2] == t]
            if found_f:
                return self.call(self.r.choice(found_f), env, d)
        if r == 12:
            k = self.r.choice((INT, STR))
            return f"{self.expr(('dict', k, t), env, d)}[{self.leaf(k, env)}]"
        if r == 13 and t[0] != "opt":
            found_v = [v for v in env.vars if v.cur == opt(t)]
            if found_v:
                v = self.r.choice(found_v).name
                other = self.expr(t, env, d)
                return self.r.choice((f"({v} if {v} is not None else {other})", f"({v} or {other})",
                                      f"({other} if {v} is None else {v})"))
        if r == 14 and t[0] != "opt" and not self.enclosed:
            v = self.fresh("w")
            return f"({v} if ({v} := {self.expr(opt(t), env, d)}) is not None else {self.expr(t, env, d)})"
        if r == 15 and t[0] not in ("opt", "fn"):
            return f"({self.expr(t, env, d)} {self.r.choice(('and', 'or'))} {self.expr(t, env, d)})"
        if r == 16:
            a = self.r.choice(SCALARS)
            return f"apply({self.expr(('fn', a, t), env, d)}, {self.expr(a, env, d)})"
        return None

    def call(self, f: tuple, env: Env, d: int) -> str:
        name, params, _ = f
        args, keyword = [], False
        for p, t, default, kwonly in params:
            if default and self.chance(0.4):
                keyword = True
                continue
            keyword = keyword or kwonly or self.chance(0.15)
            args.append((p + "=" if keyword else "") + self.s(t, env, d))
        if self.chance(0.3):  # keywords in another order than the parameters': they run in the order written
            at = next((i for i, a in enumerate(args) if a.split("=")[0] in [p[0] for p in params]), len(args))
            tail = args[at:]
            self.r.shuffle(tail)
            args[at:] = tail
        return f"{name}({', '.join(args)})"

    def shape(self, env: Env, d: int) -> str:
        side = self.expr(FLOAT, env, d)
        return self.r.choice((f"Square({side})", f"Named({side}, {self.expr(STR, env, d)})",
                              f"Named.unit({self.expr(STR, env, d)})", f"Square(_F({self.expr(INT, env, d)}))"))

    def e_int(self, t: Type, env: Env, d: int) -> str:
        e = lambda u: self.expr(u, env, d)  # noqa: E731
        if self.chance(0.12):
            u = self.type(1)
            return self.r.choice((
                f"size({e(lst(u if u[0] != 'fn' else INT))})", f"size({e(STR)})", f"largest({e(lst(INT))}, {e(INT)})",
                f"Level({self.r.choice((1, 5, 7))}).value", f"({self.r.choice(('Level.LOW', 'Level.HIGH'))} + {e(INT)})",
                f"Color.{self.r.choice(('RED', 'BLUE'))}.value", f"round({e(FLOAT)})", f"ord({e(STR)}[{e(INT)}])",
                f"divmod({e(INT)}, {e(INT)})[{self.r.randint(0, 1)}]", f"Counted[int]({e(INT)}, {e(INT)}).get()",
                f"hash({e(INT)} == {e(INT)})", f"({e(INT)} ** {self.r.randint(0, 3)})"))
        r = self.r.randrange(17)
        if r < 5:
            return f"({e(INT)} {self.r.choice(('+', '-', '*', '+', '-', '//', '%', '&', '|', '^'))} {e(INT)})"
        if r == 5:
            return f"({self.r.choice(('-', '~', '+'))}{e(INT)})"
        if r == 6:
            return f"len({e(self.r.choice((STR, lst(self.type(1)), ('set', INT), ('dict', STR, INT))))})"
        if r == 7:
            return f"{self.r.choice(('min', 'max'))}({e(INT)}, {e(INT)})"
        if r == 8:
            return f"int({e(self.r.choice((FLOAT, STR, BOOL)))})"
        if r == 9:
            return f"{self.r.choice(('sum', 'max', 'min'))}({e(lst(INT))})"
        if r == 10:
            return f"abs({e(INT)})"
        if r == 11:
            return f"({e(INT)} {self.r.choice(('<<', '>>'))} {self.r.randint(0, 9)})"
        if r == 12:
            return f"{e(STR)}.{self.r.choice(('find', 'count', 'index', 'rfind'))}({e(STR)})"
        if r == 13:
            return f"{e(lst(INT))}.{self.r.choice(('index', 'count'))}({e(INT)})"
        if r == 14:
            return f"({e(INT)} + {e(BOOL)})"
        if r == 15:
            return self.inside(lambda: f"sum({e(INT)} for {self.fresh('q')} in {e(lst(self.type(1)))})")
        return self.dunder(t, env, d) or self.leaf(t, env)

    def e_float(self, t: Type, env: Env, d: int) -> str:
        e = lambda u: self.expr(u, env, d)  # noqa: E731
        if self.chance(0.12):
            return self.r.choice((
                f"{self.shape(env, d)}.area()", f"total([{self.shape(env, d)}, {self.shape(env, d)}])",
                f"largest({e(lst(FLOAT))}, {e(FLOAT)})", f"round({e(FLOAT)}, {self.r.randint(0, 3)})",
                f"min({e(lst(FLOAT))}, default={e(FLOAT)})"))
        r = self.r.randrange(10)
        if r < 3:
            return f"({e(FLOAT)} {self.r.choice(('+', '-', '*', '/', '//', '%'))} {e(FLOAT)})"
        if r == 3:
            return f"({e(INT)} {self.r.choice(('+', '-', '*', '/'))} {e(FLOAT)})"
        if r == 4:
            return f"({e(FLOAT)} {self.r.choice(('+', '-', '*', '/'))} {e(INT)})"
        if r == 5:
            return f"({e(INT)} / {e(INT)})"
        if r == 6:
            return f"float({e(self.r.choice((INT, STR, BOOL)))})"
        if r == 7:
            return f"(-{e(FLOAT)})"
        if r == 8:
            return f"{self.r.choice(('min', 'max'))}({e(FLOAT)}, {e(FLOAT)})"
        return f"abs({e(FLOAT)})"

    def cond(self, env: Env, d: int) -> str:
        """Anything a condition takes."""
        if self.chance(0.65):
            return self.expr(BOOL, env, d)
        t = self.type(1)
        return self.expr(t if t[0] != "fn" else BOOL, env, d)

    def e_bool(self, t: Type, env: Env, d: int) -> str:
        e = lambda u: self.expr(u, env, d)  # noqa: E731
        if self.chance(0.12):
            a, b = self.r.choice(("RED", "BLUE")), self.r.choice(("RED", "BLUE"))
            return self.r.choice((
                f"(Color.{a} is Color.{b})", f"(Color.{a} == Color({self.r.randint(1, 2)}))",
                f"({e(INT)} >= Level.HIGH)", f"isinstance({self.shape(env, d)}, Named)",
                f"{e(STR)}.{self.r.choice(('startswith', 'endswith'))}({e(STR)})",
                f"{e(STR)}.{self.r.choice(('isdigit', 'isalpha', 'isupper', 'isspace'))}()",
                f"(type({self.shape(env, d)}) is Square)", f"({e(('set', INT))} <= {e(('set', INT))})",
                f"({e(('dict', STR, INT))} == {e(('dict', STR, INT))})"))
        r = self.r.randrange(15)
        if r < 3:
            u = self.r.choice((INT, INT, FLOAT, STR, ("tuple", INT, STR), lst(INT)))
            return f"({e(u)} {self.r.choice(('<', '<=', '>', '>=', '==', '!='))} {e(u)})"
        if r == 3:
            return f"(not {self.cond(env, d)})"
        if r == 4:
            return f"({e(BOOL)} {self.r.choice(('and', 'or'))} {e(BOOL)})"
        if r == 5:
            return f"({e(INT)} {self.r.choice(('<', '<=', '=='))} {e(INT)} {self.r.choice(('<', '!=', '>'))} {e(INT)})"
        if r == 6:
            u = self.type(1)
            if self.comparable(u):
                return f"({self.expr(u, env, d)} {self.r.choice(('==', '!='))} {self.expr(u, env, d)})"
        if r == 7:
            u = self.value_type(1)
            if self.comparable(u):
                pair = [self.expr(opt(u), env, d), self.expr(u, env, d)]
                self.r.shuffle(pair)
                return f"({pair[0]} {self.r.choice(('==', '!='))} {pair[1]})"
        if r == 8:
            u = self.value_type(1)
            return f"({self.expr(opt(u), env, d)} {self.r.choice(('is', 'is not'))} None)"
        if r == 9:
            u = self.r.choice((INT, STR))
            c = self.r.choice((lst(u), ("set", u), ("dict", u, INT)))
            return f"({e(u)} {self.r.choice(('in', 'not in'))} {e(c)})"
        if r == 10:
            return f"({e(STR)} {self.r.choice(('in', 'not in'))} {e(STR)})"
        if r == 11:
            return self.inside(lambda: f"{self.r.choice(('any', 'all'))}({e(BOOL)} for {self.fresh('q')} in {e(lst(INT))})")
        if r == 12:
            what = self.r.choice(("int", "str", "bool", "float", *(c.name for c in self.classes)))
            v = e(OBJ)
            if v.isidentifier():  # testing the variable itself would narrow it in the rest of the condition
                v = f"Box[object]({v}).get()"
            return f"isinstance({v}, {what})"
        if r == 13:
            pair = [e(OBJ), e(self.r.choice(SCALARS))]
            self.r.shuffle(pair)
            return f"({pair[0]} {self.r.choice(('==', '!='))} {pair[1]})"
        return self.dunder(t, env, d) or f"bool({self.cond(env, d)})"

    def dunder(self, t: Type, env: Env, d: int) -> str | None:
        """An operator that a class of the program defines."""
        ops = {"__add__": "+", "__radd__": "+", "__sub__": "-", "__mul__": "*", "__lt__": "<", "__le__": "<="}
        found = [(c, n, o) for c in self.classes for n, (o, res) in c.all("dunders") if res == t and n in ops]
        if not found:
            return None
        c, n, other = self.r.choice(found)
        a, b = self.expr(("cls", c.name), env, d), self.s(other, env, d)
        if n == "__radd__":
            a, b = b.replace("_I(", "int("), a
        return f"({a} {ops[n]} {b})"

    def e_str(self, t: Type, env: Env, d: int) -> str:
        e = lambda u: self.expr(u, env, d)  # noqa: E731
        if self.chance(0.15):
            return self.r.choice((
                f"{self.shape(env, d)}.label({self.r.choice(('', '3', 'n=0'))})", f"leaving({self.r.randint(0, 9)})",
                f"joined({e(STR)}, {e(STR)}, *{e(lst(STR))})", f"joined({e(STR)}, *{e(lst(STR))}, {e(STR)})",
                f"joined({e(STR)})", f"str(Color.{self.r.choice(('RED', 'BLUE'))})",
                f"Color.{self.r.choice(('RED', 'BLUE'))}.name", f"repr(Level.{self.r.choice(('LOW', 'HIGH'))})",
                f"str(Level({e(INT)}))", f"{e(STR)}.partition({e(STR)})[{self.r.randint(0, 2)}]",
                f"{e(STR)}.zfill({self.r.randint(0, 6)})", f"{e(STR)}.center({self.r.randint(0, 7)}, '*')",
                f"'{{}}-{{:>4}}'.format({e(INT)}, {e(STR)})", f"('%d|%s|%.2f' % ({e(INT)}, {e(STR)}, {e(FLOAT)}))",
                f"largest({e(lst(STR))}, {e(STR)})", f"chr({self.r.randint(32, 126)})", f"hex({e(INT)})",
                f"(lookup({e(('dict', STR, STR))}, {e(STR)}) or {e(STR)})"))
        r = self.r.randrange(15)
        if r < 2:
            return f"({e(STR)} + {e(STR)})"
        if r == 2:
            return f"({e(STR)} * {self.r.randint(-1, 3)})"
        if r in (3, 4):
            return f"{self.r.choice(('str', 'str', 'repr'))}({self.expr(self.printed_type(1), env, d)})"
        if r in (5, 6):
            return self.fstring(env, d)
        if r == 7:
            return f"{e(STR)}.{self.r.choice(('upper', 'lower', 'strip', 'title', 'lstrip', 'swapcase'))}()"
        if r == 8:
            return f"{e(STR)}[{self.bound(env, d)}:{self.bound(env, d)}]"
        if r == 9:
            return f"{e(STR)}[{e(INT)}]"
        if r == 10:
            return f"{e(STR)}.join({e(lst(STR))})"
        if r == 11:
            return f"{e(STR)}.replace({e(STR)}, {e(STR)})"
        if r == 12:
            return f"show({self.s(opt(OBJ), env, d)})"
        if r == 13:
            return f"kind({self.r.choice((e(INT), e(STR), 'None', e(opt(INT)), e(opt(STR))))})"
        return f"{self.r.choice(('min', 'max'))}({e(STR)}, {e(STR)})"

    def bound(self, env: Env, d: int) -> str:
        return "" if self.chance(0.3) else self.expr(INT, env, 0)

    def fstring(self, env: Env, d: int) -> str:
        parts = []
        for _ in range(self.r.randint(1, 3)):
            t = self.printed_type(1)
            v = self.expr(t, env, min(d, 1))
            spec = self.r.choice(("", "", "", "!r", "!s"))
            if t == INT and self.chance(0.4):
                spec = self.r.choice((":>5", ":05", ":x", ":+d", ":,", ":<4", ":b"))
            elif t == FLOAT and self.chance(0.5):
                spec = self.r.choice((":.2f", ":8.1f", ":e", ":g", ":+.0f"))
            elif t == STR and self.chance(0.4):
                spec = self.r.choice((":>6", ":<6", ":^7", ":.2", ":*^9"))
            parts.append("{" + (f"({v})" if v.startswith("{") else v) + spec + "}")
        quote = '"""'
        return "f" + quote + "|".join(parts) + quote

    def e_object(self, t: Type, env: Env, d: int) -> str:
        r = self.r.randrange(3)
        if r == 0:
            return f"Box[object]({self.s(OBJ, env, d)}).get()"
        if r == 1:
            return f"pick([{self.leaf(OBJ, env)}, {self.s(OBJ, env, d)}], {self.expr(INT, env, d)}, {self.leaf(OBJ, env)})"
        return self.leaf(t, env)

    def e_opt(self, t: Type, env: Env, d: int) -> str:
        e, u = (lambda x: self.expr(x, env, d)), t[1]
        if self.chance(0.1) and u[0] != "opt":
            return f"lookup({self.expr(('dict', STR, u), env, d)}, {e(STR)})"
        r = self.r.randrange(8)
        if r < 2:
            return f"({e(u)} if {self.cond(env, d)} else None)"
        if r == 2:
            return f"(None if {self.cond(env, d)} else {e(u)})"
        if r == 3:
            return f"first({e(lst(u))})"
        if r == 4:
            k = self.r.choice((INT, STR))
            return f"{self.expr(('dict', k, u), env, d)}.get({e(k)})"
        if r == 5:
            return f"Box[{spell(u)}]({self.s(u, env, d)}).maybe({e(BOOL)})"
        if r == 6:
            return f"({e(t)} or {e(t)})"
        return f"({e(t)} and {e(t)})"

    def e_list(self, t: Type, env: Env, d: int) -> str:
        e, u = (lambda x: self.expr(x, env, d)), t[1]
        found = [f for f in self.producers if f[2] == u]
        if found and self.chance(0.3):
            return f"list({self.call(self.r.choice(found), env, d)})"
        r = self.r.randrange(12)
        if r < 3:
            return "[" + ", ".join(self.expr(u, env, d) for _ in range(self.r.randint(1, 3))) + "]"
        if r == 3:
            return f"({e(t)} + {e(t)})"
        if r == 4:
            return f"{e(t)}[{self.bound(env, d)}:{self.bound(env, d)}{self.r.choice(('', '', ':2', ':-1'))}]"
        if r in (5, 6):
            src = self.value_type(1)
            v, inner = self.fresh("c"), env.inner()
            inner.add(v, src)
            tail = " if " + self.inside(lambda: self.cond(inner, d)) if self.chance(0.4) else ""
            return self.inside(lambda: f"[{self.expr(u, inner, d)} for {v} in {e(lst(src))}{tail}]")
        if r == 7:
            return f"[*{e(t)}, {self.expr(u, env, d)}]"
        if r == 8:
            return f"list({e(t)})"
        if r == 9 and self.ordered(u) and u not in (BOOL,):
            return f"sorted({e(t)}{self.r.choice(('', ', reverse=True'))})"
        if r == 10 and u == INT:
            return self.r.choice((f"list(range({self.r.randint(0, 5)}))", f"list(upto({self.r.randint(0, 4)}))",
                                  f"[len(z) for z in {self.inside(lambda: e(lst(STR)))}]"))
        if r == 10 and u == STR:
            return f"{e(STR)}.split({self.r.choice(('', repr(',')))})"
        if r == 11:
            return f"list(reversed({e(t)}))"
        return f"({e(t)} * {self.r.randint(0, 2)})"

    def e_tuple(self, t: Type, env: Env, d: int) -> str:
        return "(" + "".join(self.expr(a, env, d) + ", " for a in t[1:]) + ")"

    def e_dict(self, t: Type, env: Env, d: int) -> str:
        if self.chance(0.3):
            v, inner = self.fresh("c"), env.inner()
            inner.add(v, t[1])
            return self.inside(lambda: "{" + f"{v}: {self.expr(t[2], inner, d)} for {v} in "
                               f"{self.expr(lst(t[1]), env, d)}" + "}")
        return "{" + ", ".join(f"{self.expr(t[1], env, d)}: {self.expr(t[2], env, d)}"
                               for _ in range(self.r.randint(1, 3))) + "}"

    def e_set(self, t: Type, env: Env, d: int) -> str:
        if self.chance(0.4):
            return f"({self.expr(t, env, d)} {self.r.choice(('|', '&', '-', '^'))} {self.expr(t, env, d)})"
        if self.chance(0.3):
            return f"set({self.expr(lst(t[1]), env, d)})"
        return "{" + ", ".join(self.expr(t[1], env, d) for _ in range(self.r.randint(1, 3))) + "}"

    def e_Box(self, t: Type, env: Env, d: int) -> str:
        return f"{spell(t)}({self.s(t[1], env, d)})"

    def e_fn(self, t: Type, env: Env, d: int) -> str:
        inner, names = env.closure(), []
        for a in t[1:-1]:
            names.append(self.fresh("a"))
            inner.add(names[-1], a, True)
        return self.inside(lambda: f"(lambda {', '.join(names)}: {self.expr(t[-1], inner, d)})")

    def e_cls(self, t: Type, env: Env, d: int) -> str:
        return self.dunder(t, env, d) or self.construct(self.klass(t), env, d) if self.chance(0.4) \
            else self.construct(self.klass(t), env, d)

    # --- statements ------------------------------------------------------------------------------------------------
    def block(self, env: Env, d: int, n: int) -> list[str]:
        out: list[str] = []
        for _ in range(n):
            out += self.stmt(env, d)
        return out

    @staticmethod
    def indent(lines: list[str]) -> list[str]:
        return ["    " + s for s in lines]

    def printed(self, t: Type, v: str) -> str:
        """The statement that prints `v` of type `t` without showing a hash order."""
        if self.printable(t):
            return f"print({v})"
        if not v.isidentifier():  # what follows reads it more than once
            name = self.fresh("o")
            return f"{name} = {v}; {self.printed(t, name)}"
        if t[0] == "set":
            return f"print(sorted({v}))"
        if t[0] == "dict" and self.printable(t[2]):
            return f"print([({v}[k], k) for k in sorted({v})])"
        if t[0] == "list":
            return f"print(len({v}))"
        return "pass"

    def stmt(self, env: Env, d: int) -> list[str]:
        if self.coroutine and not self.enclosed and self.chance(0.2):
            return self.suspending(env, d)
        if self.chance(0.12) and env.vars:
            return self.rare(env, d)
        r = self.r.randrange(24)
        if r < 6 or not env.vars:
            return self.declare(env)
        if r < 9:
            return self.assign(env)
        if r < 11:
            t = self.printed_type()
            return [f"print({self.expr(t, env, 3)})"]
        if r == 11:
            v = self.r.choice(env.vars)
            return [self.printed(v.cur, v.name)]
        if r < 14 or d <= 0:
            return self.mutate(env)
        if r < 16:
            out = [f"if {self.cond(env, 2)}:", *self.indent(self.block(env.inner(), d - 1, 2))]
            if self.chance(0.3):
                out += [f"elif {self.cond(env, 2)}:", *self.indent(self.block(env.inner(), d - 1, 1))]
            if self.chance(0.5):
                out += ["else:", *self.indent(self.block(env.inner(), d - 1, 2))]
            return out
        if r < 18:
            return self.narrow(env, d)
        if r < 21:
            return self.loop(env, d)
        if r == 21:
            return self.attempt(env, d)
        if r == 22:
            v = self.fresh("n")
            inner = env.inner()
            inner.add(v, STR)
            return [f"with Ctx({self.expr(STR, env, 1)}, False) as {v}:",
                    *self.indent(self.block(inner, d - 1, 2))]
        return [f"if {self.cond(env, 2)}:",
                "    raise " + self.r.choice((f"Oops({self.expr(STR, env, 1)})", f"Worse({self.expr(INT, env, 1)})",
                                             f"ValueError({self.expr(STR, env, 1)})"))]

    def rare(self, env: Env, d: int) -> list[str]:
        """The statements a program has few of."""
        r = self.r.randrange(8)
        if r == 0:  # both sides are read before either is stored
            swapped = [v for v in env.vars if v.cur == v.decl and not v.const and v.level >= 0 and v.decl in SCALARS]
            pairs = [(a, b) for a in swapped for b in swapped if a is not b and a.cur == b.cur]
            if pairs:
                a, b = self.r.choice(pairs)
                return [f"{a.name}, {b.name} = {b.name}, {self.expr(a.cur, env, 1)}", f"print({a.name}, {b.name})"]
        if r == 1:
            t = self.type(1)
            first, rest = self.fresh("u"), self.fresh("u")
            head = f"{first}, *{rest} = {self.expr(lst(t), env, 2)}"
            env.add(first, t, True)
            env.add(rest, lst(t), True)
            return [head, self.printed(lst(t), rest)]
        if r == 2:
            return [f"assert {self.cond(env, 1)}"]
        if r == 3:  # a nested function, called after what it captures is settled
            name, inner = self.fresh("k"), env.closure()
            params = [(self.fresh("p"), self.type(1)) for _ in range(self.r.randint(0, 2))]
            for p, t in params:
                inner.add(p, t)
            res = self.type(1)
            self.enclosed += 1
            body = self.block(inner, 0, 2) + [f"return {self.s(res, inner, 2)}"]
            self.enclosed -= 1
            use = self.fresh("v")
            args = ", ".join(self.s(t, env, 1) for _, t in params)
            env.add(use, res, True)
            return [f"def {name}({', '.join(f'{p}: {spell(t)}' for p, t in params)}) -> {spell(res)}:",
                    *self.indent(body), f"{use} = {name}({args})", self.printed(res, use)]
        if r == 4 and self.producers:
            f = self.r.choice(self.producers)
            v, inner = self.fresh("i"), None
            head = f"for {v} in {self.call(f, env, 1)}:"
            self.widen(env)
            inner = env.inner(True)
            inner.add(v, f[2], True)
            return [head, *self.indent([self.printed(f[2], v), *self.block(inner, 0, 1)])]
        if r == 5:
            data = [v for v in env.vars if v.cur[0] == "cls" and self.klass(v.cur).kind != "plain"]
            if data:
                v = self.r.choice(data)
                f, t = self.r.choice(self.klass(v.cur).fields)
                return [f"print(replace({v.name}, {f}={self.s(t, env, 1)}), {v.name})"]
        if r == 6:
            dicts = [v for v in env.vars if v.cur[0] == "dict"]
            if dicts:
                v = self.r.choice(dicts)
                return [f"if {self.expr(v.cur[1], env, 0)} in {v.name}:", f"    del {v.name}[{self.leaf(v.cur[1], env)}]",
                        self.printed(v.cur, v.name)]
        v = self.fresh("v")
        shape = self.shape(env, 1)
        return [f"{v}: Shape = {shape}", f"print({v}.label(), {v}.area())", f"if isinstance({v}, Named):",
                f"    print({v}.name)"]

    def declare(self, env: Env) -> list[str]:
        t = self.type()
        v = self.fresh("v")
        const = self.chance(0.5)
        if self.chance(0.12):
            t = ("fn", *(self.type(1) for _ in range(self.r.randint(0, 2))), self.type(1))
            env_text = self.e_fn(t, env, 2)
            env.add(v, t, True)
            args = ", ".join(self.s(a, env, 1) for a in t[1:-1])
            use = self.fresh("v")
            out = [f"{v}: {spell(t)} = {env_text}", f"{use}: {spell(t[-1])} = {v}({args})"]
            env.add(use, t[-1], True)
            return [*out, self.printed(t[-1], use)]
        e, got = self.slot(t, env, 3)
        env.add(v, t, const, got if t[0] == "opt" else t)
        if self.chance(0.4):
            return [f"{v}: {spell(t)} = {e}", self.printed(t, v)]
        return [f"{v}: {spell(t)} = {e}"]

    def assign(self, env: Env) -> list[str]:
        found = [v for v in env.vars if not v.const and v.level >= 0 and v.decl[0] != "fn"
                 and (v.cur == v.decl or v.level == env.level)]
        if not found:
            return self.declare(env)
        v = self.r.choice(found)
        if v.cur in (INT, FLOAT, STR) and self.chance(0.5):
            ops = {INT: ("+", "-", "*", "//", "%", "&", "|"), FLOAT: ("+", "-", "*", "/"), STR: ("+",)}[v.cur]
            return [f"{v.name} {self.r.choice(ops)}= {self.expr(v.cur, env, 2)}"]
        e, got = self.slot(v.decl, env, 3)
        if v.decl[0] == "opt":
            v.cur = got
        return [f"{v.name} = {e}"]

    def mutate(self, env: Env) -> list[str]:
        """A change made through an alias, a field or a method."""
        v = self.r.choice(env.vars)
        t, n, e = v.cur, v.name, (lambda u: self.s(u, env, 2))
        if t[0] == "list":
            u = t[1]
            how = self.r.randrange(9)
            if how < 3:
                return [f"{n}.append({e(u)})"]
            if how == 3:
                return [f"{n}[{self.expr(INT, env, 0)}] = {e(u)}"]
            if how == 4:
                return [f"{n}.insert({self.expr(INT, env, 0)}, {e(u)})"]
            if how == 5:
                return [f"{n}.extend({self.expr(t, env, 2)})"]
            if how == 6:
                return [f"{n}.reverse()"]
            if how == 7:
                return [f"if {n}:", f"    {n}.pop({self.r.choice(('', '0', '-1'))})"]
            return [f"del {n}[{self.bound(env, 0)}:{self.bound(env, 0)}]"]
        if t[0] == "dict":
            if self.chance(0.6):
                return [f"{n}[{self.expr(t[1], env, 1)}] = {e(t[2])}"]
            return [self.printed(t[2], f"{n}.pop({self.expr(t[1], env, 1)})")]
        if t[0] == "set":
            return [f"{n}.{self.r.choice(('add', 'discard', 'remove'))}({self.expr(t[1], env, 1)})"]
        if t[0] == "Box":
            return [self.printed(t[1], f"{n}.swap({e(t[1])})")]
        if t[0] == "cls" and self.klass(t).kind == "plain":
            f, ft = self.r.choice(self.klass(t).all("fields"))
            if ft in (INT, FLOAT, STR) and self.chance(0.4):
                return [f"{n}.{f} += {self.expr(ft, env, 2)}"]
            return [f"{n}.{f} = {e(ft)}"]
        if t[0] == "tuple":
            names = [self.fresh("u") for _ in t[1:]]
            for name, a in zip(names, t[1:]):
                env.add(name, a, True)
            return [f"{', '.join(names)}{',' if len(names) == 1 else ''} = {n}"]
        return self.declare(env)

    def narrow(self, env: Env, d: int) -> list[str]:
        """A test that proves something, and code that relies on it."""
        if self.chance(0.4):
            return self.matched(env, d)
        inner = env.inner()
        opts = [v for v in inner.vars if v.cur[0] == "opt"]
        objs = [v for v in inner.vars if v.cur == OBJ or v.cur[0] == "cls" and len(self.subclasses(v.cur)) > 1]
        if opts and (not objs or self.chance(0.6)):
            v = self.r.choice(opts)
            v.cur = v.cur[1]
            v.level = inner.level
            form = self.r.randrange(4)
            test = self.cond(inner, 1)
            body = self.indent([self.printed(v.cur, v.name), *self.block(inner, d - 1, 2)])
            if form == 0:
                return [f"if {v.name} is not None:", *body]
            if form == 1:
                return [f"if {v.name}:", *body]
            if form == 2:
                return [f"if {v.name} is None:", *self.indent(self.block(env.inner(), d - 1, 1)), "else:", *body]
            return [f"if {v.name} is not None and {test}:", *body]
        if objs:
            v = self.r.choice(objs)
            to: Type
            if v.cur == OBJ:
                to = self.r.choice((INT, STR, *(("cls", c.name) for c in self.classes)))
            else:
                to = ("cls", self.r.choice(self.subclasses(v.cur)).name)
            v.cur = to
            v.level = -1  # never rebound while narrowed
            more = f" and not isinstance({v.name}, bool)" if to == INT else ""  # a bool would print as an int there
            return [f"if isinstance({v.name}, {spell(to)}){more}:",
                    *self.indent([self.printed(to, v.name), *self.block(inner, d - 1, 2)])]
        return self.declare(env)

    def matched(self, env: Env, d: int) -> list[str]:
        """A `match` of a variable or an expression."""
        known = [v for v in env.vars if v.cur[0] not in ("fn", "set")]
        if known and self.chance(0.7):
            v = self.r.choice(known)
            subject, t = v.name, v.cur
            narrower = t[0] == "opt"
        else:
            t = self.printed_type()
            subject = self.s(t, env, 1)
            narrower = t not in (INT, BOOL, STR)
        out: list[str] = []
        if narrower:
            # The expression may be of a narrower type, and a pattern no value of its own type matches is an error.
            name = self.fresh("v")
            out.append(f"{name}: {spell(t)} = {subject}")
            subject = name
        out.append(f"match {subject}:")
        for last in [False] * self.r.randint(1, 3) + [True]:
            inner = env.inner()
            before = len(inner.vars)
            text, certain = self.pattern(t, inner, 2)
            if last and not certain:
                text = "_"
                del inner.vars[before:]
            guard = f" if {self.cond(inner, 1)}" if certain and not last or self.chance(0.2) and not last else ""
            captured = [self.printed(v.cur, v.name) for v in inner.vars[before:]]
            body = [*captured, *self.block(inner, 0 if len(captured) > 2 else d - 1, 1)]
            out += self.indent([f"case {text}{guard}:", *self.indent(body)])
        return out

    def pattern(self, t: Type, inner: Env, d: int) -> tuple[str, bool]:
        """A pattern for a value of type `t`, whose captures it adds to `inner`, and whether it takes every one."""
        if d > 0 and self.chance(0.75):
            made = self.structure(t, inner, d)
            if made:
                return made
        if self.chance(0.3):
            return "_", True
        name = self.fresh("m")
        inner.add(name, t, True)
        return name, True

    def structure(self, t: Type, inner: Env, d: int) -> tuple[str, bool] | None:
        r = self.r
        literals = {"int": ("0", "1", "-2", "7"), "float": ("0.0", "1.5", "-2.0"), "bool": ("True", "False"),
                    "str": ("''", "'a'", "'b c'")}
        if t[0] == "opt":
            made = self.structure(t[1], inner, d) if self.chance(0.7) else None
            return (made[0], False) if made else ("None", False)
        if t[0] in literals:
            picked = r.sample(literals[t[0]], r.randint(1, 2))
            return " | ".join(picked), len(picked) == 2 and t == BOOL
        if t[0] == "cls" or t == OBJ:
            classes = self.subclasses(t) if t[0] == "cls" else self.classes
            if not classes:
                return None
            c = r.choice(classes)
            fields = c.all("fields")
            tested = r.sample(fields, r.randint(0, min(2, len(fields))))
            if c.kind != "plain" and self.chance(0.5):
                parts = [self.pattern(ft, inner, d - 1) for _, ft, _ in c.init[:r.randint(0, len(c.init))]]
                text = f"{c.name}({', '.join(p for p, _ in parts)})"
            else:
                parts = [self.pattern(ft, inner, d - 1) for _, ft in tested]
                text = f"{c.name}({', '.join(f'{f}={p}' for (f, _), (p, _) in zip(tested, parts))})"
            if self.chance(0.3):
                name = self.fresh("m")
                inner.add(name, ("cls", c.name), True)
                text += f" as {name}"
            return text, t == ("cls", c.name) and all(certain for _, certain in parts)
        if t[0] == "tuple":
            parts = [self.pattern(a, inner, d - 1) for a in t[1:]]
            return f"({', '.join(p for p, _ in parts)},)", all(certain for _, certain in parts)
        if t[0] == "list":
            items = [self.pattern(t[1], inner, d - 1)[0] for _ in range(r.randint(0, 2))]
            if self.chance(0.5):
                name = "_" if self.chance(0.4) else self.fresh("m")
                if name != "_":
                    inner.add(name, t, True)
                items.insert(r.randint(0, len(items)), f"*{name}")
            return f"[{', '.join(items)}]", False
        if t[0] == "dict" and t[1] in (INT, STR):
            keys = r.sample(literals[t[1][0]], r.randint(0, 2))
            entries = [f"{k}: {self.pattern(t[2], inner, d - 1)[0]}" for k in keys]
            if self.chance(0.4):
                name = self.fresh("m")
                inner.add(name, t, True)
                entries.append(f"**{name}")
            return "{" + ", ".join(entries) + "}", False
        return None

    @staticmethod
    def widen(env: Env) -> None:
        """Forgets what narrowing proved of the variables that what follows may rebind: those of this very block."""
        for v in env.vars:
            if v.level == env.level and not v.const:
                v.cur = v.decl

    def loop(self, env: Env, d: int) -> list[str]:
        self.widen(env)  # the body may run again after a rebinding
        inner = env.inner(True)
        r = self.r.randrange(6)
        v = self.fresh("i")  # a target has the type natpy infers, which may be narrower than ours: nothing rebinds it
        pre: list[str] = []
        if r == 0:
            head = f"for {v} in range({self.r.randint(0, 4)}):"
            inner.add(v, INT, True)
        elif r == 1:
            t = self.type(1)
            w = self.fresh("i")
            head = f"for {v}, {w} in enumerate({self.expr(lst(t), env, 2)}):"
            inner.add(v, INT, True)
            inner.add(w, t, True)
        elif r == 2:
            k, w = self.r.choice((INT, STR)), self.fresh("d")
            pre = [f"{w} = {self.expr(('dict', k, INT), env, 2)}"]
            head = f"for {v} in sorted({w}):"
            inner.add(v, k, True)
        elif r == 3:
            t, u, w = self.type(1), self.type(1), self.fresh("i")
            head = f"for {v}, {w} in zip({self.expr(lst(t), env, 2)}, {self.expr(lst(u), env, 2)}):"
            inner.add(v, t, True)
            inner.add(w, u, True)
        elif r == 4:
            pre = [f"{v} = {self.r.randint(0, 4)}"]
            head = f"while {v} > 0:"
            inner.add(v, INT, True)
            inner.vars[-1].const = False
            inner.vars[-1].level = -1
            inner.vars[-1].decl = ("counter",)
        else:
            t = self.type(1)
            head = f"for {v} in {self.expr(lst(t), env, 2)}:"
            inner.add(v, t, True)
        body = [f"{v} -= 1"] if r == 4 else []
        body += self.block(inner, d - 1, 2)
        if self.chance(0.3):
            body += [f"if {self.cond(inner, 1)}:", "    " + self.r.choice(("break", "continue"))]
        out = [*pre, head, *self.indent(body)]
        if self.chance(0.2):
            out += ["else:", *self.indent(self.block(env.inner(), d - 1, 1))]
        return out

    def attempt(self, env: Env, d: int) -> list[str]:
        self.widen(env)
        out = ["try:", *self.indent(self.block(env.inner(), d - 1, 2))]
        kind = self.r.choice(("ZeroDivisionError", "Oops", "Worse", "ValueError", "IndexError", "LookupError", "Exception"))
        if self.chance(0.8):
            n = self.fresh("x")
            out += [f"except {kind} as {n}:", f"    print({kind!r}, type({n}).__name__)",
                    *self.indent(self.block(env.inner(), d - 1, 1))]
            if self.chance(0.2):
                out += ["    raise"]
            if self.chance(0.3):
                out += ["else:", *self.indent(self.block(env.inner(), d - 1, 1))]
            if self.chance(0.3):
                out += ["finally:", *self.indent(self.block(env.inner(), d - 1, 1))]
        else:
            out += ["finally:", *self.indent(self.block(env.inner(), d - 1, 1))]
        return out

    # --- declarations ----------------------------------------------------------------------------------------------
    def make_class(self, i: int) -> list[str]:
        r = self.r
        bases = [c for c in self.classes if c.kind == "plain"]
        kind = "plain" if i == 0 else r.choice(("plain", "plain", "data", "value"))
        base = r.choice(bases) if kind == "plain" and bases and self.chance(0.7) else None
        c = Cls(f"C{i}", kind, base)
        simple = (INT, FLOAT, STR, BOOL, opt(INT), opt(STR), opt(FLOAT), lst(INT))
        for _ in range(r.randint(1, 3)):
            t = r.choice(simple[:7] if kind == "value" else simple)
            # A value type has no identity: `v == v` asks its fields' __eq__, where CPython sees one object.
            held = [k for k in self.classes if kind != "value" or not k.traced_eq]
            if held and self.chance(0.3):
                t = ("cls", r.choice(held).name)
                if self.chance(0.6):
                    t = opt(t)
            c.fields.append((self.fresh("f"), t))
        own, none = list(c.fields), Env([])
        out: list[str] = []
        if kind != "plain":
            defaults, seen = {}, False
            for f, t in own:
                seen = seen or t[0] in (*(s[0] for s in SCALARS), "opt") and self.chance(0.3)
                if seen and t[0] in ("list", "cls"):  # such a default would be shared or needs a factory
                    seen, defaults = False, {}
                elif seen:
                    defaults[f] = "None" if t[0] == "opt" else self.leaf(t, none)
            c.init = [(f, t, f in defaults) for f, t in own]
            opts = ["order=True"] if all(self.ordered(t) for _, t in own) and self.chance(0.6) else []
            if kind == "value" and self.chance(0.5):
                opts.append("frozen=True")
            out += ["@value_type"] if kind == "value" else []
            out += [f"@dataclass({', '.join(opts)})" if opts else "@dataclass", f"class {c.name}:"]
            out += [f"    {f}: {spell(t)}" + (f" = {defaults[f]}" if f in defaults else "") for f, t in own]
            if opts and opts[0] == "order=True":
                c.dunders["__lt__"] = (("cls", c.name), BOOL)
                c.dunders["__le__"] = (("cls", c.name), BOOL)
        else:
            c.init = [*(base.init if base else []), *((f, t, False) for f, t in own)]
            c.init = [(f, t, False) for f, t, _ in c.init]
            out += [f"class {c.name}({base.name}):" if base else f"class {c.name}:"]
            out += [f"    {f}: {spell(t)}" for f, t in own]
            out += ["", f"    def __init__(self, {', '.join(f'{f}: {spell(t)}' for f, t, _ in c.init)}) -> None:"]
            if base:
                out += [f"        super().__init__({', '.join(f for f, _, _ in base.init)})"]
            out += [f"        self.{f} = {f}" for f, _ in own]
            shown = " ".join("{self.%s!r}" % f for f, _ in own)
            out += ["", "    def __repr__(self) -> str:", f'        return f"<{c.name} {shown}>"']
        self.classes.append(c)
        env = Env([])
        env.add("self", ("cls", c.name), True)
        me = ("cls", c.name)
        if kind == "plain" or self.chance(0.4):
            out += self.members(c, env, me)
        return [*out, "", ""]

    @staticmethod
    def has_name(env: Env, t: Type) -> bool:
        return any(v.cur == t for v in env.vars)

    def members(self, c: Cls, env: Env, me: Type) -> list[str]:
        r, out = self.r, []

        def define(name: str, params: list[tuple[str, Type]], res: Type, body: list[str] | None = None,
                   deco: str = "") -> None:
            inner = env.inner()
            for p, t in params:
                inner.add(p, t, True)
            sig = "".join(f", {p}: {spell(t)}" for p, t in params)
            out.append("")
            if deco:
                out.append("    " + deco)
            out.append(f"    def {name}(self{sig}) -> {spell(res)}:")
            if body is None:
                body = [f"print({c.name + '.' + name!r})"] if self.chance(0.6) else []
                again = c.base is None and base is not None and name in dict(base.all("methods")) and self.chance(0.4)
                result = f"super().{name}({', '.join(p for p, _ in params)})" if again else self.s(res, inner, 2)
                if again and not self.has_name(inner, res):
                    body += [f"r: {spell(res)} = {result}"]
                    result = "r"
                body += [f"return {result}"]
            out.extend("        " + b for b in body)

        # Calls go only from a class to what is declared before it: nothing recurses.
        hidden, self.functions, base = self.functions, [], c.base
        inherited = c.base.all("methods") if c.base else []
        saved, plan = dict(c.methods), []
        for m, sig in inherited:
            if self.chance(0.6):
                plan.append((m, sig))
        if not inherited or self.chance(0.4):
            plan.append((self.fresh("m"), ([self.type(1) for _ in range(r.randint(0, 2))], self.type(1))))
        c.base = None  # a body must not reach a method that an override may call back
        fields = c.fields
        c.fields = [*fields, *(base.all("fields") if base else [])]
        for m, (params, res) in plan:
            define(m, [(f"p{i}", t) for i, t in enumerate(params)], res)
        if self.chance(0.4):
            define(p := self.fresh("g"), [], t := self.type(1), deco="@property")
            c.props[p] = t
        dunders: dict[str, tuple[Type, Type]] = {}
        root = me if base is None else ("cls", Cls.lineage(base)[-1].name)
        known = dict(base.all("dunders")) if base else {}
        for n in ("__add__", "__radd__", "__sub__", "__mul__", "__lt__", "__le__"):
            if n in c.dunders:
                continue
            if n == "__radd__" and base:  # CPython would ask a subclass's own first, whatever its parameter's type
                continue
            if self.chance(0.22):
                other, res = known.get(n) or (r.choice((INT, root, STR)), r.choice((INT, me, STR)))
                if n in ("__lt__", "__le__"):
                    other, res = known.get(n) or (root, BOOL)
                if n == "__radd__":
                    other = known[n][0] if n in known else INT
                define(n, [("other", other)], res)
                dunders[n] = (other, res)
        if c.kind == "plain" and self.chance(0.4):
            c.traced_eq = True
            f, _ = r.choice(c.all("fields"))
            env2 = env.inner()
            env2.add("other", me, True)
            define("__eq__", [("other", opt(OBJ))], BOOL,  # taking `object` would leave None out (operators-dunders.md §8)
                   ["if other is self:",  # `o == o` through a base or an `object` does not ask (operators-dunders.md §8)
                    "    return True", f"print('{c.name}.eq')",
                    f"return isinstance(other, {c.name}) and self.{f} == other.{f}"])
            define("__hash__", [], INT, ["return 1"])
        if self.chance(0.25):
            # Without a trace: `a and b or c` may test `a` twice where CPython's compiler merges the two tests.
            define("__bool__", [], BOOL, [f"return {self.leaf(BOOL, env)}"])
        elif self.chance(0.15):
            define("__len__", [], INT, [f"return {r.randint(0, 2)}"])
        c.base, c.fields, self.functions = base, fields, hidden
        c.methods = {**saved, **dict(plan)}
        c.dunders.update(dunders)
        return out

    def make_function(self) -> list[str]:
        name, env, params = self.fresh("h"), Env([]), []
        default = kwonly = False
        for _ in range(self.r.randint(0, 4)):
            t = self.type()
            kwonly = kwonly or self.chance(0.15)
            can = t[0] in (*(s[0] for s in SCALARS), "opt")
            if default and not kwonly and not can:  # a positional parameter after one with a default needs one too
                continue
            has = can and (default and not kwonly or self.chance(0.3))
            default = default or has
            p = self.fresh("p")
            params.append((p, t, has, kwonly))
        sig, star = [], False
        for p, t, has, kw in params:
            if kw and not star:
                sig.append("*")
                star = True
            value = ("None" if t[0] == "opt" else self.leaf(t, env)) if has else ""
            sig.append(f"{p}: {spell(t)}" + (f" = {value}" if has else ""))
        for p, t, _, _ in params:
            env.add(p, t, self.chance(0.5))
        res = self.type()
        kind = "async def" if self.coroutine else "def"
        out = [f"{kind} {name}({', '.join(sig)}) -> {spell(res)}:", f"    print({name!r})"]
        out += self.indent(self.block(env, 1, self.r.randint(1, 3)))
        out += [f"    return {self.s(res, env, 2)}", "", ""]
        (self.coroutines if self.coroutine else self.functions).append((name, params, res))
        return out

    def make_stream(self) -> list[str]:
        """An async generator function."""
        name, env, params = self.fresh("s"), Env([]), []
        for _ in range(self.r.randint(0, 2)):
            params.append((self.fresh("p"), self.type(1), False, False))
            env.add(params[-1][0], params[-1][1])
        t = self.type(1)
        v = self.fresh("i")
        body = [f"print({name!r})", *self.block(env, 1, 1), f"yield {self.s(t, env, 2)}"]
        self.widen(env)
        inner = env.inner(True)
        inner.add(v, INT, True)
        body += [f"for {v} in range({self.r.randint(0, 3)}):",
                 *self.indent([*self.block(inner, 0, 1), f"yield {self.s(t, inner, 2)}"])]
        sig = ", ".join(f"{p}: {spell(u)}" for p, u, _, _ in params)
        self.streams.append((name, params, t))
        return [f"async def {name}({sig}) -> AsyncIterator[{spell(t)}]:", *self.indent(body), "", ""]

    def make_producer(self) -> list[str]:
        """A generator function."""
        name, env, params = self.fresh("y"), Env([]), []
        for _ in range(self.r.randint(0, 2)):
            params.append((self.fresh("p"), self.type(1), False, False))
            env.add(params[-1][0], params[-1][1])
        t = self.type(1)
        body = [f"print({name!r})", *self.block(env, 1, 1), f"yield {self.s(t, env, 2)}"]
        v, inner = self.fresh("i"), env.inner(True)
        self.widen(env)
        inner.add(v, INT, True)
        body += [f"for {v} in range({self.r.randint(0, 3)}):",
                 *self.indent([*self.block(inner, 0, 1), f"yield {self.s(t, inner, 2)}"])]
        if self.chance(0.3):
            body += ["try:", f"    yield {self.s(t, env, 1)}", "finally:", f"    print({name!r}, 'done')"]
        found = [f for f in self.producers if f[2] == t]
        if found:
            body += [f"yield from {self.call(self.r.choice(found), env, 1)}"]
        sig = ", ".join(f"{p}: {spell(u)}" for p, u, _, _ in params)
        self.producers.append((name, params, t))
        return [f"def {name}({sig}) -> Iterator[{spell(t)}]:", *self.indent(body), "", ""]

    def module(self) -> str:
        head, body = PRELUDE.split("\n\n\n", 1)
        out = [head, ASYNC_PRELUDE if self.asynchronous else "", "", body, ""]
        for i in range(self.r.randint(2, 5)):
            out += self.make_class(i)
        for _ in range(self.r.randint(2, 5)):
            out += self.make_function()
            if self.chance(0.5):
                out += self.make_producer()
        concurrent = set()
        if self.asynchronous:
            self.coroutine = True
            for _ in range(self.r.randint(2, 4)):
                out += self.make_function()
                if self.chance(0.5):
                    out += self.make_stream()
            self.coroutine = False
            concurrent = {i for i in range(self.cases) if self.chance(0.5)}
        for i in range(self.cases):
            env = Env([])
            if i in concurrent:
                self.coroutine = True
                out += [f"async def case_{i}() -> None:", *self.indent(self.block(env, 2, self.r.randint(3, 7))), "", ""]
                self.coroutine = False
                continue
            out += [f"def case_{i}() -> None:", *self.indent(self.block(env, 2, self.r.randint(3, 7))), "", ""]
        out += ["def __main__() -> int:", *(f"    run({i}, {f'lambda: asyncio.run(alone(case_{i}()))' if i in concurrent else f'case_{i}'})"
                                              for i in range(self.cases)), "    return 0", ""]
        return "\n".join(out)
