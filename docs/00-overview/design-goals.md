# Design Goals

> What NatPy is, why it exists, and what it deliberately gives up.

## Mission

NatPy is an ahead-of-time compiler that takes **statically-typed Python source
modules** (`.py`) and emits **idiomatic C++** (a `.h` / `.cpp` pair per module)
that compiles to a native binary. The output is meant to be fast, cache-friendly,
and dependency-light — there is no interpreter and no Python virtual machine at
runtime.

The guiding idea: keep the *observable* semantics of Python (expression
behavior, operators, exceptions, slicing, iteration, object identity rules) while
replacing Python's dynamic, dictionary-driven runtime with a strictly-typed,
hardware-direct C++ runtime.

## What NatPy keeps from Python

- Python's syntax for classes, functions, `@dataclass`, `import`, control flow,
  comprehensions, slicing, and exception handling.
- Python's **expression semantics**: how `==`, `<`, `+`, `/`, `//`, `[]`,
  `obj.attr`, negative indices, and slicing behave on user-visible values.
- Python's reference-vs-value mental model: classes are reference types with
  shared mutable identity; the default `==` for plain objects is identity.
- Python's string semantics: immutable, compared by content.

## What NatPy deliberately drops

1. **Runtime compatibility with CPython.** NatPy does not link against libpython
   and does not run the CPython interpreter. A NatPy program cannot import or
   call arbitrary CPython modules at runtime.
2. **Dynamic / duck typing.** NatPy enforces **strict static typing**. Every
   variable, parameter, field, and return has a known type at compile time. The
   type annotations are not hints — they are the type system. Types may be
   **inferred** from an unambiguous initializer, so a local like `n = 5` or
   `xs = list[int]()` needs no explicit annotation; an annotation *is* required
   wherever inference is impossible — function parameters, return types, and
   fields declared without an initializer. "Strict" means *every type is known*,
   not *every declaration is annotated*.
3. **Implicit `None`-ability.** References are **non-nullable by default**.
   `None` is only reachable through an explicit `T | None` (nullable) type.
4. **Late binding / monkey-patching.** Because dispatch is resolved at compile
   time (static for value types, vtable for reference types), runtime class
   mutation is not supported.

## Performance thesis

NatPy's performance comes from four architectural choices, each documented in
detail in the type-system and runtime-library sections:

1. **No `std::shared_ptr`-style control block.** By default, reference types
   are managed by SGCL, a concurrent mark-and-sweep collector with a cheap
   lock-free write barrier — cheaper per assignment than an atomic
   increment/decrement pair, and able to collect reference cycles. Passing
   `--no-gc` switches to intrusive atomic
   reference counting, where every reference type embeds its own counter in
   a single allocation (`object`), still avoiding `std::shared_ptr`'s
   separate control block, at the cost of leaking local ownership cycles.
   Either way, there are no double allocations and no extra indirection. See
   [memory-model.md](../01-type-system/memory-model.md).
2. **Flat, contiguous value types.** Primitives and `@value_type` **frozen
   dataclasses** are plain C++ structs with no vtable pointer and no refcount,
   enabling register / cache-line residency and flat arrays. See
   [value-vs-reference.md](../01-type-system/value-vs-reference.md).
3. **Compile-time dispatch.** Operators and dunder methods resolve to C++
   operator overloads and (where polymorphism is required) a single vtable
   lookup (~1–2 ns). There is no per-call dictionary lookup. See
   [operators-dunders.md](../03-semantics/operators-dunders.md).
4. **Lifetimes end at the last use.** An object may be destroyed as soon as the
   program can no longer use it, whatever its destructor does, so the compiler
   moves and borrows handles instead of counting them. Code that needs a
   resource alive until, or released at, a precise point says so with `with`.
   `--no-gc` frees an object when its last handle goes, with no
   garbage-collection pause; the default SGCL backend does it on a background
   collector thread, the trade-off for collecting reference cycles. See
   [memory-model.md §4](../01-type-system/memory-model.md).

## Target audience of this documentation

- Compiler implementers (the type-system and codegen sections are contracts).
- Language users who want to understand *why* a given Python construct compiles
  to a specific C++ pattern (and what is disallowed).

## See also

- [architecture.md](architecture.md) — the compiler pipeline and the CPython
  3.14 AST dependency.
