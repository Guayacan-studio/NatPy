# Pattern Matching (`match` / `case`)

> **Status: design only, not yet implemented.** A `match` statement is a
> compile error today (`'match' statements are not supported`,
> `src/frontend/unsupported_syntax.cpp`). No `Match`/`match_case`/
> `MatchValue`/`MatchSequence`/`MatchMapping`/`MatchClass`/`MatchAs`/
> `MatchOr`/`MatchSingleton`/`MatchStar` case exists anywhere in the checker
> or codegen today. This document is the contract an implementation should
> build against — the largest remaining language surface gap this project
> has not yet designed for.

## 1. Overall lowering: a nested `if`/`else` cascade, not a C++ `switch`

A `match` statement lowers to an ordinary cascade of C++ `if`/`else if`/
`else` blocks — one branch per `case`, tried top to bottom, exactly matching
Python's own case-by-case fallthrough-free semantics. There is no C++
mechanism that natively expresses "test a structural shape and bind names on
success" (a `switch` only dispatches on an integral/enum value), so unlike
`for` (→ range-based `for`) or `try`/`except` (→ `try`/`catch`), this is not
a 1:1 syntax mapping — it is closer to how a class pattern's own runtime
check already has a direct precedent in this compiler: `isinstance`-
triggered downcasting narrowing (memory-model.md's resolved design,
`checker.cpp`'s `isinstance_facts`/`CondFacts`) already lowers to an
NTI-guarded `if` ([runtime-type-info.md](../01-type-system/runtime-type-info.md)), and pattern matching is a generalization of
exactly that same idea to sequences, mappings, and multi-field class shapes.

**No exhaustiveness is enforced or assumed**, matching real Python: a `match`
with no matching `case` and no wildcard simply falls through and does
nothing (the same as an `if`/`elif` chain with no final `else`) — CPython
raises no error, and neither does the emitted C++.

```python
# Python (NatPy source)
match command:
    case "quit":
        stop()
    case _:
        unknown(command)
```

```cpp
// C++ (emitted)
{
    auto&& __subject = command;
    if (__subject == natpy_make_ref<builtins::str>("quit")) {
        stop();
    } else {
        unknown(__subject);
    }
}
```

The whole statement is wrapped in one C++ block (`{ ... }`) so the subject
binding (`__subject`, a reference — the subject expression is evaluated
exactly once, matching Python) and every case's own pattern bindings stay
scoped to the `match` statement, never leaking into the enclosing function
the way this compiler's `for`-loop target deliberately does (control-flow.md
§4's comprehension scoping is the closer precedent: `match` gets its own real
scope, not the `for`-target's leaky one).

## 2. Pattern kinds

Each pattern kind below is a **test-and-bind** unit: it produces a C++
condition (often via a C++17 `if (init; condition)` so the pattern's own
extracted sub-values are declared and immediately visible to the guard and
body — see §3) plus zero or more newly-bound C++ locals visible inside the
matched branch.

### 2a. Literal / value patterns (`MatchValue`, `MatchSingleton`)

```python
# Python (NatPy source)
case 0:
    ...
case "quit":
    ...
case None:
    ...
case True:
    ...
```

Lowers to an equality test against the subject, using the exact same
dunder-dispatch `==` this compiler already emits for any other comparison
(operators-dunders.md §1) — `MatchValue`'s `value` is itself an ordinary
constant/attribute expression, so it is typed and emitted exactly like any
other expression's operand. `MatchSingleton`'s `None` is `subject.is_none()`
(nullability.md's existing null-check emission); `True`/`False` are `subject
== true` / `subject == false`.

```cpp
if (__subject == 0) { ... }
if (__subject == natpy_make_ref<builtins::str>("quit")) { ... }
if (__subject.is_none()) { ... }
if (__subject == true) { ... }
```

### 2b. Capture patterns and wildcard (`MatchAs`)

A bare name (`case x:`) always matches and binds `x` to the (sub-)subject
value; a bare `_` (`MatchAs` with no `name`) always matches and binds
nothing — both lower to an unconditional `true` branch (or, when nested
inside a larger pattern, simply "extract this sub-value into a new local,
no further test"). `MatchAs` with both a `name` *and* a nested `pattern`
(`case [x] as whole:`) is the "as"-binding form: the nested pattern's own
test still applies, and `whole` binds the entire matched value in addition
to whatever the nested pattern itself binds.

### 2c. Sequence patterns (`MatchSequence`, optional `MatchStar`)

```python
# Python (NatPy source)
case [x, y]:
    ...
case [first, *rest]:
    ...
```

Lowers to a length check (exact length for a plain sequence pattern; a
minimum length when one element is a `MatchStar`) followed by one
`getitem`/slice per sub-pattern, each recursively tested/bound the same way:

```cpp
if (__subject->len() == 2) {
    auto&& x = __subject->getitem(0);
    auto&& y = __subject->getitem(1);
    ...
}
if (__subject->len() >= 1) {
    auto&& first = __subject->getitem(0);
    auto rest = __subject->getitem(Slice{1, std::nullopt, std::nullopt});  // collections.md §4 slicing
    ...
}
```

A `MatchStar` with no `name` (`case [x, *_]:`) skips the "middle" slice
capture entirely — the length check alone is the test.

### 2d. Mapping patterns (`MatchMapping`, optional `**rest`)

```python
# Python (NatPy source)
case {"action": action, "target": target}:
    ...
case {"action": action, **rest}:
    ...
```

Lowers to one `contains`/`getitem` pair per named key (`collections.md`'s
`DictCollection` core), each recursively tested/bound; an unmatched key
fails the whole pattern (mapping patterns are **not** exhaustive over the
dict's own keys — extra keys not named in the pattern are always allowed,
unlike a sequence pattern's length check). A `**rest` capture builds a new
`dict` containing every key *not* named by the pattern's own explicit keys.

```cpp
if (__subject->contains(natpy_make_ref<builtins::str>("action")) &&
    __subject->contains(natpy_make_ref<builtins::str>("target"))) {
    auto&& action = __subject->getitem(natpy_make_ref<builtins::str>("action"));
    auto&& target = __subject->getitem(natpy_make_ref<builtins::str>("target"));
    ...
}
```

### 2e. Class patterns (`MatchClass`)

```python
# Python (NatPy source)
case Point(x=0, y=0):
    ...
case Point(x=x, y=y):
    ...
case Point(1, 2):        # positional -- requires __match_args__
    ...
```

The type test is the same NTI-guarded downcast (`natpy_try_cast`) this compiler
already emits for `isinstance()` narrowing (memory-model.md), reused
directly — a class pattern *is* an `isinstance` check with field extraction
bolted on, not a new runtime concept:

```cpp
if (Point* __p = NatPy::rt::natpy_try_cast<Point>(__subject.operator->()); __p != nullptr) {
    if (__p->x == 0 && __p->y == 0) {
        ...
    }
}
```

Keyword sub-patterns (`kwd_attrs`/`kwd_patterns`) map directly to attribute
access on the narrowed pointer, exactly like the `x=0, y=0` example above.
**Positional** sub-patterns (`Point(1, 2)`, CPython's `MatchClass.patterns`)
require the matched class to declare `__match_args__` — a tuple of attribute
names giving positional-slot order (`classes-inheritance.md`'s dataclass
machinery is the natural place to auto-populate this for a plain
`@dataclass`, in field-declaration order, the same way `__init__`'s
parameter order already is) — position 0 maps to `__match_args__[0]`'s named
attribute, and so on. A class with no `__match_args__` and no `@dataclass`
auto-generation used with a positional class pattern is a compile-time
error, mirroring CPython's own `TypeError` for the same case.

### 2f. Or-patterns (`MatchOr`)

```python
# Python (NatPy source)
case [1, 2] | [3, 4]:
    ...
```

CPython requires every alternative of an or-pattern to bind the *identical*
set of names — NatPy does not re-validate this itself (the fixture would
already be invalid CPython and fail the differential oracle run if it
violated this, so this is a case where trusting "the input is valid Python"
is sufficient, matching this checker's general best-effort stance elsewhere).
Lowers to a short-circuiting `||` of each alternative's own test, with every
alternative writing into the *same*, already-declared-above set of output
locals only on its own success (never on failure) so whichever alternative
actually matched leaves the right bindings behind. Concretely, each
alternative becomes its own nested `if`-with-assignment (not
`if`-with-declaration, since the names must already exist before the `||`
chain) so the pattern is emitted as an initializer block, e.g.:

```cpp
bool __alt0 = false, __alt1 = false;
/* declare whatever names both alternatives bind, uninitialized */
if (/* alt0 test */) { /* alt0 bindings */; __alt0 = true; }
else if (/* alt1 test */) { /* alt1 bindings */; __alt1 = true; }
if (__alt0 || __alt1) {
    ...
}
```

## 3. Guard clauses (`if <expr>`)

A guard is an ordinary boolean expression, evaluated only after its case's
pattern has already matched and bound every name it introduces — lowered as
a plain nested `if` inside the pattern's own matched block (never folded
into the same C++ condition as the pattern test, since a guard may reference
names the pattern's own C++17 `if`-with-initializer syntax only makes visible
inside that `if`'s *body*, not its condition):

```python
# Python (NatPy source)
case Point(x=x, y=y) if x == y:
    ...
```

```cpp
if (Point* __p = NatPy::rt::natpy_try_cast<Point>(__subject.operator->()); __p != nullptr) {
    auto&& x = __p->x;
    auto&& y = __p->y;
    if (x == y) {
        ...
    }
}
```

## 4. Recursive composition

Every pattern kind above can nest inside every other (a sequence pattern's
element can itself be a class pattern, a class pattern's keyword sub-pattern
can itself be a mapping pattern, ...) — the lowering is inherently recursive:
each pattern kind's "test and bind" unit is a self-contained emission that,
on success, has already made its own bound name(s) or extracted sub-value(s)
available to whatever pattern is nested one level down, the same
composition style this compiler already uses for comprehensions'
recursive nested-loop emission (control-flow.md §4).

## Open design questions

- **Dotted-name value patterns (`case Color.RED:`).** CPython treats a
  dotted name in value-pattern position as an attribute lookup (an enum
  member, a class constant, ...), not a capture — distinguishing this from
  a bare-name capture pattern is purely syntactic (`MatchValue` vs
  `MatchAs`, CPython's own parser already disambiguates this), so no new
  compiler-side ambiguity is introduced, but this document does not work
  through enum support itself (no NatPy enum design exists yet at all).
- **String/bytes sequence-pattern special-casing.** CPython treats `str`
  and `bytes` as *not* matching a generic sequence pattern (`case [a, b]:`
  never matches a 2-character string) even though both support `len`/
  indexing — the lowering above would need an explicit type-category
  exclusion for `str` before applying §2c's generic sequence-pattern
  lowering, or it would silently accept a shape CPython rejects (a
  differential-oracle-visible divergence, not just an internal gap).
  Not worked through here.
- **`tuple[T0, ..., Tn]` sequence patterns.** §2c's lowering assumes a
  `list[T]`-shaped subject (`len()`/`getitem(int)`); a fixed-shape `tuple`
  subject (tuple.md's per-shape `std::tuple<T0,...,Tn>` backing) needs
  `std::get<i>` access instead of `getitem`, and its length is
  known at compile time rather than needing a runtime `len()` check at
  all — a real divergence in emission strategy this document does not
  resolve.
- **`__match_args__` for a non-`@dataclass` class.** §2e's positional class
  pattern support leans on `@dataclass` auto-populating `__match_args__` in
  field order; a plain (non-dataclass) class that explicitly defines its own
  `__match_args__` class attribute is real, valid Python and not addressed
  here.
- **Guard-clause narrowing interaction.** `nullability.md` §4's existing
  narrowing (`if x is not None:`) and this document's pattern-bound names
  are two independent name-introduction mechanisms that have not been
  checked against each other for edge cases (e.g. a guard clause performing
  its own `is not None` narrowing on a name the pattern itself just bound).
- **Exhaustiveness / unreachable-case diagnostics.** §1 deliberately does
  not enforce exhaustiveness (matching CPython's own runtime behavior), but
  CPython's *static* type checkers (mypy, pyright) do warn on an
  irrefutable pattern followed by unreachable cases — NatPy has no
  equivalent diagnostic and this document takes no position on whether it
  should.

## See also

- [../01-type-system/memory-model.md](../01-type-system/memory-model.md) —
  the NTI-based `isinstance` downcasting this document's class
  patterns (§2e) directly reuse.
- [../01-type-system/nullability.md](../01-type-system/nullability.md) §4 —
  the existing control-flow narrowing mechanism a `None` singleton pattern
  (§2a) and guard-clause interaction (Open design questions) both touch.
- [../01-type-system/classes-inheritance.md](../01-type-system/classes-inheritance.md)
  §5 — `@dataclass` field order, the natural source for `__match_args__`
  auto-generation (§2e).
- [../02-runtime-library/collections.md](../02-runtime-library/collections.md) —
  `list`/`dict` `len`/`getitem`/`contains`/slicing primitives §2c/§2d lower
  onto.
- [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md) — the
  per-shape `std::tuple` backing a tuple-subject sequence pattern would need
  to target instead (Open design questions).
- [control-flow.md](control-flow.md) §4 — the closest existing precedent for
  "recursive, scoped, nested emission" this document's composition (§4)
  follows.
