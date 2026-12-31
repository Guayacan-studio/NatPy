# Pattern Matching (`match` / `case`)

Every pattern of Python 3.14 is supported. A `match` is compile-time syntax: it costs what the best `if`/`elif` chain
written by hand for the same static types costs, and a program without one pays nothing.

## 1. A `match` is an `if` chain

Between S4 and S5 (`src/sema/match_lowering.cpp`, [pipeline.md](../04-compiler-internals/pipeline.md)) every `match`
becomes ordinary `if`/`elif`/`else` statements over the same names. Narrowing, definite assignment, return paths, noexcept
inference and refcount elision then judge it as code the user could have written, and nothing after the lowering knows
patterns, except for the roles its nodes carry (`kMatchField`): a comparison that may never hold, a value held for the
tests after it, an element that is in range.

```python
match s:
    case Circle(r) if r > 0:
        return r
    case Rect(w=0):
        return 0
    case _:
        return -1
```

```python
# what S5 reads; `:=` marked as a binding always holds
if isinstance(s, Circle) and (p0 := s) and (r := p0.r) and r > 0:
    return r
elif isinstance(s, Rect) and (p1 := s) and p1.w == 0:
    return 0
else:
    return -1
```

The lowering runs after S4 because a class pattern's positions are attributes only the resolved classes know (§6). S2 to S4
see the statement itself, whose captures are bindings of the function like any other.

- **The subject is evaluated once.** A parameter or a local that no case binds is read where it is; anything else is
  assigned to a local before the first case. A tuple display (`match a, b:`) that every case takes apart is never built:
  each element is a subject of its own.
- **A `match` whose cases all fail does nothing**, as in Python.
- **`match` is a statement of a function.** A module's top level only declares ([modules.md](modules.md) §6), so a `match`
  there is an error.

## 2. Values, `None`, `True` and `False`

`case 0`, `case "quit"`, `case -1.5`, `case b"x"`, `case Color.RED`, `case mod.LIMIT` compare with `==`, by the rules of any
other comparison ([operators-dunders.md](operators-dunders.md) §8). A dotted name is a value and a bare name a capture,
which the parser already tells apart; a member of an `Enum`, `IntEnum` or `StrEnum`, a class constant and a module's
variable are all values. `case None`, `case True` and `case False` test identity: `case True` does not take `1`, while
`case 1` takes `True`.

A literal or a member that matched proves that the subject is not `None`.

**A pattern that no value of the subject's static type can match is an error** at the pattern (`case "a"` on an `int`,
`case None` on a type without `None`, `case [a]` on a `str`), since it is a mistake in a typed program. The type is the
declared one: after `v: C | None = C()`, `case None` is no error, only never true. In the body of one
arm of a union or of an overload the same pattern is dead code instead, dropped at compile time ([unions.md](../01-type-system/unions.md)),
which is what makes `match` the natural way to take a union apart:

```python
def kind(x: int | str) -> str:
    match x:
        case int(n): return f"int {n}"   # the only case in kind(int)
        case str(): return "str"         # the only case in kind(str)
```

## 3. Captures, `as`, `|` and guards

`x` binds, `_` matches and binds nothing, `p as x` binds what `p` matched at the class `p` proved. A capture is an ordinary
local of the function, readable after the `match` (§8).

`p | q` tries its alternatives in order. A list of plain class tests is one `isinstance(s, (A, B))`.

A guard runs once its pattern matched and its names are bound. As in CPython the names stay bound when the guard fails.
Whether a pattern that fails has bound some of its names is unspecified, as in PEP 634.

What CPython rejects after parsing is rejected at the pattern: alternatives that bind different names, a name bound twice,
two starred names, a repeated key or attribute, and a case or alternative that takes everything before others.

## 4. Sequences

`[a, b]`, `(a, b)` and `[a, *rest]` take a subject whose static type is a fixed tuple or derives from `Sequence`: `list`,
`tuple[T, ...]`, `range`, `array`, a user's own. `str`, `bytes` and `bytearray` are no sequences to a pattern, as PEP 634
says, so one on them never matches (§2).

- A fixed tuple's length is known: a pattern of another length never matches, one of its length tests nothing, and the
  items are `std::get<i>`.
- Any other sequence is asked its length once. The items of a builtin `list` or `tuple[T, ...]` are then read without a
  bounds check, counted from the end after a star.
- `*rest` is a new `list` of the items in between, also of a tuple; `*_` builds nothing.
- An `object` and an interface that is no `Sequence` do not say what their items are, so a sequence pattern on one is an
  error: test it with `isinstance(x, list[int])` first. This is the rule every other use of a container follows here
  ([generics.md](../01-type-system/generics.md)).

## 5. Mappings

`{"k": p, **rest}` takes a subject whose type derives from `Mapping`, with the same rule for `object`. Keys the pattern does
not name do not matter, so `{}` takes every mapping. A key that the mapping's type cannot hold (`{1: _}` on
a `dict[str, int]`) never matches (§2). On a builtin `dict` a key is searched once, for its presence and its
value together; another `Mapping` is asked `__contains__` and `__getitem__`. `**rest` is a new `dict` without the named keys.

## 6. Classes

`C(p, q, x=r)` is `isinstance(s, C)`, then each sub-pattern against an attribute of the object read as a `C`. The attributes
must exist, which is checked at compile time.

**Positions** are named by `__match_args__`:

1. what the class, or the nearest base that has one, writes in its body: `__match_args__ = ("x", "y")`, a tuple of string
   literals, annotated or not. It is read at compile time and is no attribute at run time;
2. for a `@dataclass`, the parameters of its `__init__`, in order, so a field with `init=False` has no position;
   `@dataclass(match_args=False)` gives none.

It is part of the class's interface (`.ntpi`), so it works across modules and library bundles. A class without either takes
no positions.

`bool`, `bytearray`, `bytes`, `dict`, `float`, `frozenset`, `int`, `list`, `set`, `str` and `tuple` take one position, the
object itself: `case str(name)`.

**A generic class** is written without arguments, as Python requires, and takes them from the subject's static type: on a
`Box[int]`, or on a `Shape[int]` that `Box[T]` derives from as `Shape[T]`, `case Box(v)` tests for a `Box[int]`. A subject
that does not determine them (an `object`) is an error; `isinstance(x, Box[int])` says it.

A property is read as an attribute, once per pattern that tests it.

## 7. What a case knows

The tests of a case narrow the subject inside it and, where they failed alone, in the cases after it, exactly as the same
`if` would ([nullability.md](../01-type-system/nullability.md) §4). A subject read from a chain (`match self.shape:`)
narrows the chain too, until something may store into it. A guard narrows as any condition does, what the pattern just bound
included (`case Node(next=n) if n is not None`).

## 8. Captures are locals

A capture obeys the rules of every local ([control-flow.md](control-flow.md) §5): it has one type in the function, and
reading it where some case may not have bound it is an error.

One name may still have a type per case. When several cases capture a name, and nothing outside those cases mentions it, each
of them has a variable of its own, so the types need not agree:

```python
match e:
    case Num(value): return value          # an int
    case Var(value): return env[value]     # a str
```

Read after the `match`, it is one variable, and two types for it are an error.

## 9. Exhaustiveness

The checker follows which values the cases of a `match` have left: the members of an enum,
`True` and `False`, `None`, and every other value of the subject's type. A case without a guard takes away what it matches
whole: a member, a singleton, a class the static type derives from with sub-patterns that take anything, sequence
patterns whose lengths together are all the type allows (`[]` and `[first, *rest]`), `{}`, and alternatives of these.

- **The case that leaves nothing is not tested**: it is the chain's `else`. What follows it is dead, neither checked nor
  emitted.
- So a function whose exhaustive `match` returns in every case needs no `return` after it, and what every case binds is
  bound after it.
- A `match` that leaves something is no error by itself. When a function then lacks a `return`, the message names what no
  case takes.
- **`typing.assert_never(x)`** is an error wherever it can run, and the message names what is left. It is how a `match` says
  that it means to be exhaustive:

  ```python
  match op:
      case Op.ADD: ...
      case Op.MUL: ...
      case _: assert_never(op)     # error once Op has a third member
  ```

A class hierarchy is open (another module may add a subclass), so covering its known subclasses is not exhaustive. A
`Literal[...]` is its plain `int` or `str` here and has no list of values. A tuple display is not followed as a product:
`match a, b:` over two `bool`s needs a `case _`.

## 10. Cost

Decided in this order: speed, then no cost for what is not used, then CPython.

- **One look per question.** `isinstance` and the cast it proves are one `natpy_try_cast`; a key's presence and its value one
  search; the length one read.
- **Nothing is copied to be tested.** What a pattern holds between tests -- the object at its class, a field, an element, a
  dict's value -- is a raw pointer, with no retain or release, when S5.5 proves that nothing between the binding and the
  last read runs user code or releases an object that could
  ([refcount-elision.md](../04-compiler-internals/refcount-elision.md), Phase 3j). A property, a user's `__eq__`,
  `__len__` or `__contains__`, or a guard that calls something makes the values read across it owned.
- **A chain is emitted flat**, as `else if`, however many cases it has.
- **Consecutive cases for one class share its cast.** The object is asked for each class once.
- **Integers and enums get no jump table from NatPy**: the C++ compiler makes one out of such a chain by itself.
- **Strings are searched by length.** A chain of string comparisons tests the length first, inline, and rarely reaches the
  bytes. Where the cases of a `match` compare one subject with eight or more different literals (or `StrEnum` members), it is
  searched once instead, by a `switch` over its length, and each case tests which one was found. With fewer the chain is as fast.
- **A capture of a field borrows it** where nothing can store into that field while the capture is in use
  ([store-effects.md](../04-compiler-internals/store-effects.md)), recursion included: walking a tree with `match` touches no
  reference count.
- **A value type is read where it lies**, also inside the box of an `object`.

`bench/programs/patterns.py` compares each of these with the handwritten form.

## 11. Differences from CPython

- A pattern the subject's type rules out is an error (§2), and so is a sequence or mapping pattern on a type that does not
  say it is one (§4, §5), a class pattern on an attribute the class lacks (§6), and a generic class whose arguments the
  subject does not say (§6). CPython runs them.
- **Attributes are read one by one, as the tests reach them**, and what only a capture needs after all tests of its pattern
  held. CPython reads every attribute a class pattern names before it tests the first. Only a property or an `__eq__` with
  an effect can tell; PEP 634 leaves the order open. A `Mapping`'s keys are likewise asked one by one, not its `len`.
- `__match_args__` is read at compile time: it must be written in the class body and cannot be read or changed at run time.
- `complex` literals (`case 1+2j`) have no type here ([scope-triage.md](../05-stdlib/scope-triage.md)).

## See also

- [../01-type-system/nullability.md](../01-type-system/nullability.md) §4 — narrowing.
- [../01-type-system/runtime-type-info.md](../01-type-system/runtime-type-info.md) — the test behind a class pattern.
- [../01-type-system/classes-inheritance.md](../01-type-system/classes-inheritance.md) §5 — `@dataclass(match_args=...)`.
- [../01-type-system/unions.md](../01-type-system/unions.md) — `match` over a union parameter.
- [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md), [../02-runtime-library/collections.md](../02-runtime-library/collections.md) — what the items are read from.
- [control-flow.md](control-flow.md) §5 — definite assignment and return paths.
