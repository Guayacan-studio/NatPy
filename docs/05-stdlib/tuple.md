# `tuple` methods (stdlib layer)

> `tuple`'s core — the `std::tuple<T0,...,Tn>` backing, per-shape codegen
> synthesis, immutability, structural equality, hashing, and the
> indexing/`__len__`/iteration primitives — is a **runtime-library**
> primitive, not stdlib Python; it is specified in
> [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md). This document covers only the
> stdlib-layer surface built on top of that core: `tuple`'s methods, and the
> open questions that are specifically about the stdlib layer rather than
> about `tuple`'s core representation.

## 1. Methods (`count`, `index`)

Once the sequence surface specified in
[../02-runtime-library/tuple.md §4](../02-runtime-library/tuple.md) exists,
`tuple.count(value)` and `tuple.index(value[, start[, stop]])` are ordinary
NatPy-stdlib Python functions written against it, dispatched via the
ordinary stdlib Python — no further compiler-native work
needed. These are (c)-classified in [scope-triage.md](scope-triage.md),
built on top of the (b)-classified core the runtime-library document
specifies.

On a fixed `tuple[T0, ..., Tn]` — a `std::tuple`, with no stdlib class to host
methods — the two are lowered by the compiler instead
(`natpy_tuple_count`/`natpy_tuple_index`, `runtime/include/natpy_rt/tuple.h`): each
slot is compared with `in`'s slot equality, `start`/`stop` clamp as slice bounds
do, a missing value raises `ValueError("tuple.index(x): x not in tuple")`, and any
other method on a fixed tuple is a compile error. `tuple[T, ...]`'s are the
stdlib `_VarTuple` methods.

This mirrors the `str` precedent exactly: `str`'s core
(`__getitem__`/iteration/`len`/`==`) lives in
[../02-runtime-library/strings.md §1–§5](../02-runtime-library/strings.md),
while `.upper()`/`.split()`/`.join()` and the rest of its ~30 methods are
ordinary stdlib Python (see
[`../04-compiler-internals/cpp-glue.md`](../04-compiler-internals/cpp-glue.md)
for the `__emit_cpp__` mechanism that bridges into C++ storage) and
[scope-triage.md](scope-triage.md)).

## See also

- [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md) —
  `tuple`'s core backing (backend mapping, value-type treatment, sequence
  primitives) that this document's methods are built on.
- [overview.md](overview.md) — the rubric `tuple`'s core clears (§2).
- [scope-triage.md](scope-triage.md) — where `tuple`'s methods and its
  `frozenset` dependent are classified.
- [module-resolution.md](module-resolution.md) — the stdlib module
  resolution mechanism these methods live under.
