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

## 6. ~~A method call from a base `__init__` never reaches a subclass override~~ — **fixed**

In CPython, `self` is fully the subclass from the first line of the base
class's `__init__`, so a method the base calls during construction dispatches
to the subclass's override. Under the old lowering it did not: `__init__` was
the C++ constructor, and while a base subobject is being constructed `this`'s
dynamic type is still that base, so the same call resolved to the base's own
implementation.

The two-phase construction this gap called for is now the language's model
([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)): the
compiler-generated trivial constructor builds storage, and `__init__` is a
separate method called on an object that is already whole, with its vtable
already pointing at the most-derived type. A method call from a base
`__init__` dispatches exactly as CPython's does.

```python
class Base:
    def __init__(self) -> None:
        self.label = self.describe()   # "derived" for Derived(), as in CPython

    def describe(self) -> str:
        return "base"


class Derived(Base):
    def describe(self) -> str:
        return "derived"
```

Covered by `tests/cases/super_init_free_position.py`.


## 7. ~~An exception from `__hash__`/`__eq__` inside a GC-backend dict/set operation terminates~~ — **fixed**

The default (SGCL) backend's `dict`/`set` storage is `sgcl::unordered_map`
(collections.md §6-7). Its members that call the hasher or equator are not
`noexcept` and give the strong guarantee, and a rehash never calls `__hash__`
again (third_party/sgcl/SPEC.md §3.6, §5.3), so a `TypeError` from an
unhashable dataclass key or any exception from a user `__hash__`/`__eq__`
propagates and leaves the container unchanged, as with `--no-gc`.

Covered by `tests/cases/gc_container_exceptions.py`.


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

## 11. A fixed tuple has no `+` and no `*`

`tuple[int, int]` is a `std::tuple` whose arity is part of its type
([tuple.md](../02-runtime-library/tuple.md)), and neither operator is implemented for it, with a constant
count either:

```python
row = (0,) * 3                       # error
pair = (1, 2) + (3,)                 # error
cells: tuple[int, ...] = (0,) * 3    # error: the right side is still a fixed tuple
```

The homogeneous `tuple[T, ...]` has both, with itself on the left.

**Workaround**: write the elements out, start from a `tuple[T, ...]`, or build it from a list.

```python
zero: tuple[int, ...] = (0,)
cells = zero * 3
more = zero + (1, 2)
filled = tuple([0] * 3)
```

## 12. `type(x) is C` does not narrow `x`

`type(x) is C` (or `==`) compares the exact class at run time, but in the branch it guards `x` keeps its
declared type, where mypy narrows it to `C`:

```python
def area(shape: Shape) -> int:
    if type(shape) is Square:
        return shape.side            # error: 'Shape' has no 'side'
    return 0
```

**Workaround**: `isinstance`, which narrows, adding the exact test where a subclass must not match:
`if isinstance(shape, Square) and type(shape) is Square:`.

## 13. A value of a type parameter where only the instantiation knows its storage

These emit C++ that does not compile for some or every type argument, instead of being checked and
converted:

```python
class Box[T]:
    items: list[T]
    def first(self, x: T | None) -> T:
        return x or self.items[0]       # fails for Box[int]
    def pick(self, b: bool, x: T) -> object:
        return x if b else "z"          # fails for Box[int]
    def same(self, x: T, o: object) -> bool:
        return x == o                   # fails for Box[int]
```

**Workaround**: `x if x is not None else self.items[0]`; an `if` statement that returns each branch; a
parameter of type `T` on both sides of the comparison.

## 14. `self` as the right side of `+=`, and None probed in an `object` container class

Two more programs the checker accepts and the C++ compiler rejects:

```python
total += self           # `total`'s class defines `__iadd__(self, o: Node)`
None in bag             # `bag`'s class defines `__contains__(self, o: object)`
```

**Workaround**: `total = total + self`, or bind `self` to a local first; declare the parameter
`object | None`.

## See also

- [`cpp-glue.md`](cpp-glue.md) — the `__emit_cpp__`/`__cpp_include__`
  mechanism several of the workarounds above lean on.
- [`generics.md`](../01-type-system/generics.md) — PEP 695 generics as real
  C++ templates; gap 3 is an instance of that translation being
  incomplete for certain call shapes.
