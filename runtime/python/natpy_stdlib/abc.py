"""abc -- abstract base classes.

`ABC` is an ordinary empty base class; `class Foo(ABC): ...` gives `Foo` a real,
zero-field, zero-cost base, exactly as in CPython. Abstract behaviour comes
from `@abstractmethod` on the methods themselves (recognized by the compiler
and lowered to pure-virtual C++ methods, cpp-glue.md) -- `ABC` carries no
metaclass magic of its own.

The richer collection ABCs (`Iterable`, `Iterator`, `Sequence`, `Mapping`,
...) live in `builtins.py` and are re-exported by `typing`; `abc` itself
only provides `ABC` and the `@abstractmethod` / `@abstractproperty`
decorators.
"""
from __future__ import annotations


class ABC:
    """Base class for classes that declare `@abstractmethod` members.

    Empty: no fields, no methods, no metaclass. A subclass with one or more
    `@abstractmethod` methods and no fields is classified as an interface
    (generics.md); otherwise `class Foo(ABC)` is an ordinary reference class
    with an empty base.
    """


def abstractmethod(method: object) -> object:
    """No-op decorator for user code compatibility.

    NatPy recognizes ``@abstractmethod`` on class methods and treats them as
    pure-virtual C++ methods at codegen time (cpp-glue.md).  This shim lets
    user code that imports from ``abc`` compile without error; the compiler
    ignores the runtime return value.
    """
    return method


def abstractproperty(prop: object) -> object:
    """No-op decorator for user code compatibility.

    Same rationale as ``abstractmethod`` above -- no-ops at runtime,
    recognized by the compiler's type-check layer.
    """
    return prop
