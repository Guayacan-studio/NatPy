# Standard library — overview and design principle

> Why NatPy has a standard library layer distinct from the runtime library,
> the rubric used to decide what belongs where, and how this layer is
> versioned relative to CPython.

## 1. Why a stdlib layer

Phases 0–7 of the compiler deliver a working pipeline for a minimal builtin
surface: `int` / `float` / `bool` / `str` / `list` / `dict` / `object`, plus a
small exception hierarchy. That is enough to prove the compiler works, but
real-world Python programs lean on far more: `set`, `tuple`, `OrderedDict`,
string methods (`upper`, `split`, `join`, `strip`, ...), `math`, `itertools`,
`functools`, `collections` helpers (`Counter`, `deque`, `ChainMap`, ...), and
more.

This document set (`docs/05-stdlib/`) specifies how that surface gets added
**without** treating every new type as a hand-written C++ runtime class. It
is a different kind of contract than [`02-runtime-library/`](../02-runtime-library/):
that section documents the small, fixed set of primitives implemented
directly in C++ (`object`, `Ref<T>`, `Boxed<T>`, `StringStorage`,
`ListStorage<T>`/`MapStorage<K,V>`/
`SetStorage<T>`, `Slice`, the exception hierarchy). This section documents
everything built **on top of** those primitives as ordinary NatPy-compilable
Python source, plus the small number of compiler mechanisms that source
needs to exist at all (see [module-resolution.md](module-resolution.md)).

## 2. Design principle: NatPy-Python first, C++ primitive only when justified

Default assumption for any new stdlib surface: **it is written in Python,
lives under `runtime/python/natpy_stdlib/`, and is compiled by `natpy` itself** — the
same pipeline any project module goes through. A hand-written C++ runtime
addition is the exception, not the default, and requires a stated
justification against the rubric below.

A genuine justification looks like one of:

- **The type needs a hashing/layout capability `list`/`dict` cannot express
  without erasing static types, or is core container/value surface on the
  same footing as `list`/`dict`/`int`/`float`/`str`.** Example:
  `tuple[int, str, float]` is heterogeneous per-slot; expressing it over
  `list[object]` would require boxing every element, defeating the
  value-type/no-boxing performance thesis in
  [value-vs-reference.md](../01-type-system/value-vs-reference.md). `set`/
  `frozenset` are a second case: a hash-set is as fundamental a container
  shape as a hash-map, and a real `std::unordered_set<T, PythonHasher,
  PythonEquator>` backing is justified on the same "core container, not an
  add-on" grounds `list`/`dict` already have — not merely a workaround like
  wrapping `dict[T, None]`. **Note:** for both `tuple` and `set`, only the
  *core* representation clears this bar and lives in
  `02-runtime-library/` — see
  [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md) and
  [../02-runtime-library/collections.md §7](../02-runtime-library/collections.md).
  Their richer *method* surface (`tuple.count`/`.index`; `set`'s
  `union`/`intersection`/`difference`/`symmetric_difference`/`isdisjoint`/
   `issubset`/`issuperset` and the `| & - ^` operators) is expressible as
   ordinary loops over that core and stays in this stdlib layer, written as
   ordinary stdlib Python — see [tuple.md](tuple.md) and
  [scope-triage.md](scope-triage.md). `frozenset` gets the same core
  treatment as `set` for consistency (not separately requested, but sharing
  the identical justification) — see
  [scope-triage.md](scope-triage.md).
- **The operation is a numeric/bit-level primitive with no reasonable
  Python-level implementation** (e.g. IEEE-754 bit reinterpretation for
  `float.hex()`, or transcendental functions like `sqrt`/`sin`/`cos` for
  `math`). These are modeled as a small, bounded set of compiler-recognized
  *intrinsic functions* — leaf calls, not new types or collection machinery,
  in the same spirit as today's `len` / `print` / `cast`. See
  [scope-triage.md](scope-triage.md) §Numeric.
- **The type is a value type with no natural list/dict decomposition** —
  in practice this doesn't come up beyond `tuple` above; `range` is a
  counterexample that looks like it might qualify but does not (it is a flat
  `start`/`stop`/`step` struct, no collection backing needed at all — see
  scope-triage.md).

Anything that doesn't clear this bar — `OrderedDict`, `bytes`/`bytearray`,
`Counter`, `ChainMap`, `deque`, `functools.reduce` / `partial`, the finite-input tier of `itertools`, `copy`, `fractions`,
`statistics`, `textwrap` — is designed as ordinary NatPy Python over
`list[T]` / `dict[K,V]` / `str`. See [scope-triage.md](scope-triage.md) for
the full per-type/per-module decision record.

A worked example of staying on the Python-first side of this rubric even
under pressure to add C++: `sorted`/`enumerate`/`zip`/`map`/`filter`/`sum`/
`min`/`max`/`any`/`all`/`reversed` (scope-triage.md's sequence-consuming-
builtins row) needed to work across more than one concrete container kind
under a single name, which could have been "justified" as a case for new
per-container C++ overloads. It wasn't: the one change actually needed —
`begin()`/`end()` free functions for the already-real `Sequence<T>`
interface, dispatching through its existing `getitem`/`len` pure virtuals —
is a few lines re-using machinery `list`/`str` already have, not a new
type, hashing scheme, or collection backing, so it stays well inside "small
compiler-recognized plumbing" rather than crossing into "new C++
primitive." Everything else — all eleven function bodies — is ordinary
`builtins.py` source.

## 3. "Judge fit, don't transcribe" — CPython source is a reference, not a spec

CPython's own `Lib/` is written assuming a fully dynamic runtime: metaclasses
(`enum.py`'s `EnumType.__prepare__`), runtime `eval()`-based code synthesis
(`collections.namedtuple`'s generated `__new__`), the descriptor protocol
(`functools.cached_property`, `total_ordering`), and duck typing throughout.
None of that survives a static, ahead-of-time, refcounted compilation model.

The rule this spec applies: **port observable behavior, not source code.**
Where a CPython module's Python source is straightforward (e.g. `copy.py`,
`textwrap.py`, `collections.Counter`), transcribing its structure is a fine
starting point. Where it depends on dynamic class synthesis or descriptor
magic (`enum`, `namedtuple`, `total_ordering`, `singledispatch`), the CPython
source is unusable as a template — the target behavior is re-derived from
the documented contract and re-implemented as a static NatPy construct
(or explicitly excluded — see scope-triage.md's exclusion list).

This principle governs every entry in scope-triage.md, and is the direct
answer to "what actually makes sense for this compiler" rather than "what
does CPython happen to ship."

## 4. Relationship to `02-runtime-library/`

- `02-runtime-library/` is the **hand-written C++ contract**: the small,
  closed set of primitives (`object`, `Ref<T>`, `Boxed<T>`,
  `StringStorage`, `ListStorage<T>`/
  `MapStorage<K,V>`/`SetStorage<T>`, `Slice`, `tuple`'s `std::tuple<...>`
  backing, `Exception`/`KeyError`/`TypeError`) that everything else is
  built on. It changes rarely, and only when a new primitive clears the
  rubric in §2.
- `05-stdlib/` is the **self-hosted Python contract**: modules, classes, and
  functions written in ordinary (statically-typed) NatPy Python, compiled by
  `natpy` from a bundled source root (see
  [module-resolution.md](module-resolution.md)). It is expected to grow
  continuously as more of the CPython surface is triaged and ported.
- Some types straddle both layers: `str`, `tuple`, and `set`/`frozenset` all
  have a **core** representation in `02-runtime-library/` (backing,
  indexing/length/iteration/mutation primitives) plus a **methods** surface
  in `05-stdlib/` dispatched as ordinary stdlib Python over that core (`str.upper()`,
  `tuple.count()`, `set.union()`, ...). This split — not a single type
  living entirely in one layer or the other — is the norm for any
  compiler-native container/value type that also has a rich method set;
  see [../02-runtime-library/strings.md §5](../02-runtime-library/strings.md),
  [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md), and
  [../02-runtime-library/collections.md §7](../02-runtime-library/collections.md)
  for the three core-side halves, and [tuple.md](tuple.md) /
  [scope-triage.md](scope-triage.md) for the stdlib-side halves.

## 5. Versioning note

The NatPy stdlib targets CPython **observable-behavior** parity for the
subset it implements — not CPython source compatibility, not a specific
CPython version's exact edge-case behavior beyond what's documented in
`stdtypes.html`. It is versioned together with the `natpy` compiler release,
not pinned to a CPython minor version. Differential testing against a host
CPython (per [testing.md](../04-compiler-internals/testing.md)) remains the
correctness oracle for whatever subset is implemented.

## 6. The stdlib is a precompiled library bundle

During the NatPy build, the stdlib Python modules are compiled once into a
`.natpylib` library bundle (headers, serialized interfaces, per-backend
`gc`/`no_gc` archives), one bundle per build flavor
(`natpy_stdlib-<version>+<flavor>.natpylib`). An installed NatPy ships these
under `lib/natpy/stdlib/` and registers the one matching the consumer's flags
as the implicit, lowest-priority library root, so no end-user build recompiles
or even re-parses the stdlib. See
[module-resolution.md](module-resolution.md) and
[../04-compiler-internals/library-bundles.md](../04-compiler-internals/library-bundles.md) §4a.

## Open design questions

(none remaining in this document)

## See also

- [module-resolution.md](module-resolution.md) — the stdlib-as-library-bundle
  mechanism.
- [scope-triage.md](scope-triage.md) — the per-type/per-module decision
  record.
- [tuple.md](tuple.md) — `tuple`'s stdlib-layer methods.
- [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md) —
  `tuple`'s core, a runtime-library addition on the same footing as
  `list`/`dict`.
- [../02-runtime-library/collections.md](../02-runtime-library/collections.md) —
  the `list`/`dict` primitives everything here builds on, plus §7's
  `set`/`frozenset` core.
