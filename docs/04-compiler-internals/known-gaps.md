# Known static-typing / codegen gaps

> Living document, not part of the normative spec. Tracks real,
> currently-true limitations of NatPy's static type system and codegen that
> don't yet have a proper compiler fix. Each entry gets removed the moment
> it's actually fixed; a fixed gap is not a gap anymore, it's just how the
> compiler works now. If you fix one of these, delete its section here
> rather than marking it "fixed" in place, and note the fix in the relevant
> commit/`modules.md` row instead.

## 1. No per-argument static types under one heterogeneous `*args`

A `*args: T` collects into a `list[T]` (never a tuple -- a deliberate divergence from CPython, no
tuple-boxing overhead) and is fully usable in the body like any other `list[T]` parameter
(`tests/cases/vararg_sequence.py`). Heterogeneous positional arguments are typed `*args: object`,
and each one is recovered by `isinstance()` narrowing, which is checked at run time:

```python
def total(*values: object) -> int:
    n = 0
    for v in values:
        if isinstance(v, int):
            n += v
        elif isinstance(v, str):
            n += len(v)
    return n
```

What is missing is a distinct *static* type per position. PEP 646's `def f[*Ts](*args: *Ts)` is
rejected at resolve time with a diagnostic naming this workaround, and is deliberately not planned:
inside such a body `args` is a `tuple[*Ts]` whose elements can only be forwarded or iterated as
`object` -- PEP 646 offers no way to operate on the k-th element's own type -- so it would add a
variadic-template lowering without letting the body do anything `*args: object` plus `isinstance()`
cannot. A body whose element types follow from another argument (struct.pack's `fmt`) re-establishes
them with `cast()`, which is unchecked and only sound because of that other argument.

## 3. Keyword-only parameters (`*` marker): two shapes lower without the bundle struct

Keyword-only parameters (functions-and-calls.md's keyword-only-parameter section) are bundled into a
synthesized per-signature struct (a presence bitmask plus one field per keyword-only parameter) for
essentially every shape, the struct becoming a template over the owner's type parameters that a
*required* keyword-only parameter's type mentions (`type_mapping.h`'s
`kwonly_struct_relevant_type_params`; the call site's struct literal deduces them by C++20 aggregate
CTAD, `emit_source.cpp`'s `kwonly_call_struct_type`). Two shapes skip the struct
(`kwonly_struct_bundle_disqualified`) and lower each keyword-only parameter as an ordinary trailing
C++ parameter instead:

- an **optional** keyword-only parameter whose type mentions its own function's/method's type
  parameter (`list.sort[U = T](self, *, key: Callable[[T], U] | None = None, ...)`): a call that omits
  it has no typed value for CTAD to deduce the struct's argument from;
- a keyword-only parameter whose type mentions a **method's own** type parameter when the class is
  itself generic (`Box[T].zip_with[U](self, *, other: U)`): Apple clang 16 rejects CTAD of the
  doubly nested struct template (`Box<int64_t>::zip_with__KwOnly{...}`).

This is an implementation-strategy difference only. Both shapes accept every call CPython does --
including a required keyword-only parameter after a defaulted positional one, for which the defaults
ahead of it are simply not emitted as C++ defaults (`first_cpp_default_param_index`; every call site
binds those parameters explicitly) -- and `tests/cases/keyword_only_generics.py` covers them. What the
fallback lacks is the struct's ABI property: adding a keyword-only parameter changes the C++
signature's arity instead of one struct's layout. Removing the fallback needs the call site to spell
the struct's template arguments from the call's inferred type arguments
(`TypedAnnotations::explicit_call_type_args`) instead of relying on CTAD, with `typename
Q::template S<...>` in a dependent receiver, at every one of `kwonly_call_struct_type`'s call sites.

## 5. `list[Concrete]` can't be passed where `list[Base]` is expected -- **not a bug**; `list`/`dict`/`set` stay invariant, but every read-only interface no longer does

```python
class Base: ...
class Concrete(Base): ...

def use_list(items: list[Base]) -> int:
    return len(items)

xs: list[Concrete] = [Concrete(), Concrete()]
use_list(xs)  # error: type parameter 'T' of 'list' is invariant
```

This is **generic invariance working as designed**, not a compiler gap -- real Python's own static
checkers (mypy, pyright) reject this exact call too, since a `list[Base]`-typed parameter is free
to `.append()` an unrelated `Base` into what the caller still thinks is a `list[Concrete]`; that's
a real type-safety hole for a *mutable* container, so `list`/`MutableSequence` are correctly
invariant in their element type both in CPython's type system and here.

**As of [`03-semantics/generic-variance.md`](../03-semantics/generic-variance.md), this is no
longer true across the board.** NatPy now *infers* each generic class's own type-parameter
variance from how its body actually uses it (mirroring real mypy's inference for PEP 695's modern
type-parameter syntax) and licenses a real, sound covariant/contravariant instantiation coercion
through a genuine runtime view object wherever that inference proves it safe:

- `Iterable[T]`/`Iterator[T]`/`_Sequence[T]`/`_Mapping[K, V]`'s own `V` all infer **covariant**
  (each appears only in return-type position across its own class body -- `_Sequence`'s
  `index`/`count` take their search value through their own method-level type parameter, not the
  class's `T`, generic-variance.md §3/§7), so `Iterable[Concrete]`/`Iterator[Concrete]`/
  `Sequence[Concrete]` -- and any class that merely *implements* one, at any depth of its own base
  chain, including `list`/`_Reversible`/`_Collection`'s own indirect ancestry -- is genuinely
  assignable wherever `Iterable[Base]`/`Iterator[Base]`/`Sequence[Base]` is expected. `use_list`'s
  own exact shape above still fails (`list` itself is unaffected -- see below), but the original
  motivating case this gap documented, a read-only `Iterable[Base]`-typed parameter, is fixed:
  ```python
  def use_iterable(items: Iterable[Base]) -> int:
      total = 0
      for it in items:
          total += 1
      return total

  use_iterable(xs)  # xs: list[Concrete] -- now compiles, via an automatically synthesized view
  ```
- `list`/`_MutableSequence`/`dict`/`set`/`frozenset` all stay exactly as invariant as before --
  nothing about their own bodies changed, and a mutable container's `append`/`__setitem__`-shaped
  member is exactly the real type-safety hole the paragraph above describes, so inference
  correctly keeps landing on invariant for them. `_Mapping[K, V]`'s own `K` is invariant for a
  different reason -- it is read-only, but `keys()`/`items()` both *produce* K while
  `__getitem__`/`get`/`__contains__` all *consume* it, and an output use meeting an input use
  lands on invariant too (generic-variance.md §9's own worked comparison against a genuinely
  mixed `Lookup[K, V]`, which has no K-producing member and so infers K contravariant instead).
  `_Mapping[K, V]`'s own `V`, by contrast, is output-only across the whole class and infers
  **covariant** (§7) -- `Mapping[str, Concrete] -> Mapping[str, Base]` is sound and compiles via
  the same synthesized view.
- **Every eligible generic class gets its coercion view automatically -- there is no longer any
  hand-written adapter class or naming convention to write.** `emit_header.cpp`'s
  `emit_variance_view` synthesizes a `G__variance_view` template next to any generic class with no
  instance field anywhere in its own base chain, no opaque `@__cpp_include__` base, and not
  `@final` (generic-variance.md §6.1) -- `_Iterable`, `_Iterator`, `_Sequence`, `_Mapping`, and any
  user-defined generic class all get one for free the moment inference lands on a non-invariant
  parameter. A class that fails that structural eligibility check (an instance field, an opaque
  C++ base, `@final`) still hits a clear checker diagnostic naming the exact reason instead of
  emitting code that can't compile, rather than silently falling through or hitting a raw C++
  error -- the one residual case this known gap's own "not fixed" text used to describe.
- A *value-type* element (e.g. `Iterable[int]`, `T` bound to a native scalar or a `@value_type`
  class, not a reference class at all) erased to `Iterable[object]` is sound and coerced through
  the same synthesized view, boxed on demand one value at a time (never an eager, whole-collection
  copy into a fresh `list[object]`) -- generic-variance.md §4's value-type-erasure case and §6.3's
  `NatPy::rt::natpy_variance_convert`.
- Any number of differing, variance-licensed type-argument slots per coercion is sound, at any
  nesting depth (a two-slot `Pair[K, V]`, or `list[list[Concrete]] -> Iterable[Iterable[Base]]`) --
  generic-variance.md §4/§7.

Not to be confused with `checker.cpp`'s `retarget_container_literal`
(the "container literal now infers its element type from its target" fix elsewhere in this
migration's changelog): that one only ever re-points a **fresh `[...]` literal's own** element
type at its target, which is sound (a brand-new literal has no other aliases a callee could
corrupt) and is unrelated to either this already-bound-value case or the variance feature above.

**Workaround** (still needed for `list[Base]`/`dict[K, Base]`/`set[Base]`, or any genuinely
mutable container): build an explicit `list[Base]`-typed copy at the call site instead of passing
the `list[Concrete]` value directly -- this is correctly unfixable, not a remaining gap.

**Also fixed as of this variance feature: covariant *method-override* return types.** An override
narrowing its return type at a covariant slot (`Iterable[Node]` overriding a base's declared
`Iterable[Base]`, ordinary mypy-clean Python) used to emit two incompatible C++ virtual
signatures, since C++ has no covariant-return support across two unrelated template
instantiations. `interface.cpp`'s `resolve_override_covariant_returns` now widens such an
override's own declared return type to the base's (generic-variance.md §8) whenever the
difference is variance-licensed, and rejects it with a diagnostic (mirroring §4.2's single-
expression case) when it is not -- see `tests/cases/override_covariant_return.py` and
`tests/errors/err_override_covariant_return_invariant_mismatch.py`.

**Also fixed: structural (non-nominal) `Iterable[T]` conformance.** Real CPython/mypy accept a
class defining a bare `__iter__`, with no `Iterable[T]` base at all, wherever `Iterable[T]` is
declared (`Iterable` is one of the ABCs CPython recognizes structurally). `interface.cpp`'s
`synthesize_structural_iterable_bases` now turns a class's own `__iter__() -> Iterator[T]` into a
real, nominal `_Iterable[T]` base at S4 -- ordinary interface inheritance, so every existing
nominal-relationship check just works against it, with no per-call-site adapter/wrapper needed.
Scoped to `_Iterable[T]` only (its entire abstract surface is the single `__iter__` method);
`_Iterator[T]`'s extra `__next__`/`__value__` split has no direct CPython-structural equivalent
and stays unsupported, rejected at check time with a diagnostic naming the fix (derive the
interface explicitly) instead of silently compiling to an invalid `static_cast` (generic-
variance.md §7, `tests/cases/iterable_structural_conformance.py`,
`tests/errors/err_iterable_structural_conformance_wrong_shape.py`).

## 8. Containers of different element types compare unequal through `object`

```python
def same(a: object, b: object) -> bool:
    return a == b

xs: list[int] = []
same([], xs)  # False; True in CPython
```

`==` between two `object`s dispatches on the left operand's class, and `list[object]` and `list[int]`
are two classes: only containers with the same type arguments compare by content there. (Tuples do
compare across element types.) Comparing the rest would need every `list`/`dict`/`set` instantiation to
expose its elements as `object` through a virtual method.

**Workaround**: compare with the static types in place (`xs == []`), or build both sides with the same
annotated type.

## 13. Tuple ordering asks `__lt__` where CPython asks `__eq__` first

`<` between fixed tuples compares each element with `<` both ways, where CPython looks for the first pair that is not
`==` and orders by it. The results differ only for a class whose `__eq__` and `__lt__` disagree (`a == b` and `a < b`
both true).

**Workaround**: give the class an `__eq__` consistent with its order, or compare a key.

## 14. A stepped `range` that ends within one step of the 64-bit limits

`for i in range(9223372036854775800, 9223372036854775807, 5)` adds the step past the largest `int` and does not stop
where CPython does. A step of 1 or -1 is not affected.

**Workaround**: count from zero and add the offset in the body.

## 15. `a and b or c` may test a value twice

`x and y or z` tests the truth of what `x and y` gave, also when that is `x` and was just tested; CPython goes from a false
`x` straight to `z`. It shows only in a `__bool__` or `__len__` with effects.

**Workaround**: none needed unless the test has effects; then name the value and use `if`.

## 16. A lambda nothing gives a type compares numbers as C++ does

`g = lambda i: i == 9007199254740992.0`, called with an int next to 2**53, converts the int to a double first.

**Workaround**: annotate the variable (`g: Callable[[int], bool] = ...`) or use a `def`.

## 17. A class derived from `Mapping` has no `==` of its own

`m == {"a": 1}` compares identity unless the class declares `__eq__`; CPython's `Mapping` compares the items.

**Workaround**: declare `__eq__`, or compare `dict(m.items())`.

## 18. A display of ints and floats kept in a variable holds objects

`x = [1.5, 2]` is a `list[object]`, so that the `2` prints as `2`; `x[0] * 2` is then rejected. `sum([1.5, 2])` and
`for v in (1.5, 2)` compute.

**Workaround**: annotate it (`x: list[float] = [1.5, 2]`).

## 19. A generator expression handed to a method is evaluated first

`s.update(h for h in xs)` and `xs.extend(...)` build the list of the items before the method reads the first one, where
CPython feeds them one at a time. It shows only when hashing or comparing an item changes the source, or when the
items' own effects interleave with the method's. `set(...)`, `frozenset(...)`, `dict((k, v) for ...)`, `any`, `all`, `sum`,
`min`, `max`, `next` and `str.join` feed them directly.

**Workaround**: write the loop (`for h in xs: s.add(h)`).

## 20. `keys()` and `items()` are iterators, not set-like views

`d.keys() == {1}` and `a.keys() == b.keys()` are compile errors, and so is `len(d.keys())`. A view kept in a variable
(`ks = d.keys()`) can be read once, and compares by identity.

**Workaround**: `set(d.keys()) == {1}`, `set(a.keys()) == set(b.keys())`, `len(d)`.

## 21. A key whose `__hash__` or `__eq__` changes the dict or set it is looked up in

```python
class Key:
    def __eq__(self, other: object) -> bool:
        TABLE.clear()  # while `key in TABLE` compares
        return False
```

The lookup goes on in storage that was freed; CPython starts it again. Lists are read live (collections.md §6a).

**Workaround**: do not change a dict or a set from the `__hash__` or `__eq__` of its own keys.

## 22. An annotation `Iterable` or `Iterator` that names no item type

`xs: Iterable = [1]` is an internal error or a C++ error. **Workaround**: `Iterable[int]`.

## 23. A search that only the other operand's `__eq__` could answer

```python
class Base: ...
class Always(Base):
    def __eq__(self, other: object) -> bool:
        return True

w: Base = Always()
w in [Base()]  # False; CPython asks `w` too and gives True
```

`in`, `index`, `count`, `remove` and `==` of two lists ask the item's class alone. An `Enum`'s own `__eq__` is not asked
either: its members are compared by value.

**Workaround**: `any(w == x for x in xs)`.

## 24. A constructor that swallows the exception of a field's value

```python
class Parsed:
    value: Token  # any class: a field that cannot be None

    def __init__(self, text: str) -> None:
        try:
            self.value = parse(text)  # raises before the store
        except ValueError:
            pass
```

The check that `__init__` assigns every field (classes-inheritance.md §4b) takes the store as done on the way into the
handler, so the class is accepted and `Parsed("?").value` reads an empty reference: the program crashes where CPython
raises `AttributeError`. The check would need to know the calls that never return and the `with` blocks that cannot
swallow, or it would also reject constructors that are right.

**Workaround**: assign the field in the handler too, let the exception through, or declare it `Token | None`.

## See also

- [`cpp-glue.md`](cpp-glue.md) — the `__emit_cpp__`/`__cpp_include__`
  mechanism several of the workarounds above lean on.
- [`generics.md`](../01-type-system/generics.md) — PEP 695 generics as real
  C++ templates; gap 3 is an instance of that translation being
  incomplete for certain call shapes.
