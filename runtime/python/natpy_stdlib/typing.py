"""typing -- type-hinting constructs.

Three kinds of name live here:

* **Real re-exports.** The collection ABCs (`Iterable`, `Iterator`,
  `Sequence`, `Mapping`, ...) are genuine compiled classes; `typing`
  re-exports them from `collections.abc` (which re-exports them from
  `builtins.py`), so `from typing import Sequence` resolves to the exact
  same class an implicitly-in-scope use sees. `isinstance(x, Sequence[int])`
  works via the generics machinery (generics.md).

* **Real interfaces.** `ContextManager` and the `Supports*` protocols
  (`SupportsIndex`, `SupportsInt`, `SupportsFloat`, `SupportsBytes`,
  `SupportsRound`) are ordinary NatPy interfaces -- one `@abstractmethod`
  each for the dunder they name -- that user classes implement and that
  `isinstance` / annotations treat like any other interface.

* **Compile-time markers.** `Any`, `Callable`, `Optional`, `Union`,
  `Final`, `Literal`, `LiteralString`, `ClassVar`, `Generic`, `Protocol`,
  `TypeVar`, `ParamSpec` carry no runtime representation. Each is recognized by the
  compiler's type system by its bare name (`sema/types.cpp`); the class
  bodies here exist only so the `from typing import <name>` statement
  resolves. `Any` erases to `object`; `Generic` / `Protocol` are silent
  no-op bases (NatPy does not implement structural typing --
  scope-triage.md); the rest are annotation sugar (`Optional[X]` ->
  `X | None`, `Final[X]` -> write-once `X`, etc.).

`LiteralString` (PEP 675) is a compile-time-only marker like `Any`/`Final`:
a parameter declared `LiteralString` is plain `str` at runtime and inside its
own body, but `sema/types.cpp`'s bare-name resolution tags it so
`sema/checker.cpp` can require, at every call site, that the argument
expression is provably a string literal -- a `Constant`, a `+`/`*`
combination of literal-string operands, or an f-string whose every
interpolation is itself literal-string. A plain `str` variable, or the
result of a `str`-returning call, is rejected at the call site. See
docs/03-semantics/literal-string.md.
"""
from __future__ import annotations

from abc import abstractmethod

# --- Real collection ABCs (re-exported from collections.abc) ------------
from collections.abc import (
    Sized,
    Iterable,
    Iterator,
    Reversible,
    Container,
    Collection,
    Sequence,
    MutableSequence,
    ItemsView,
    KeysView,
    Mapping,
    MutableMapping,
    MutableSet,
    ValuesView,
    Callable,
)

# `typing.AbstractSet` is `collections.abc.Set` (`typing.Set` is the builtin `set`).
from collections.abc import Set as AbstractSet

# `IO[T]` / `TextIO` / `BinaryIO` are the io module's own stream hierarchy: the abstract stream base, the
# text-stream base and the buffered-binary base, so any concrete stream (`io.StringIO`, `io.FileIO`, ...) is one.
from io import IO
from io import TextIOBase as TextIO
from io import BufferedIOBase as BinaryIO

# `SupportsIndex` lives in `builtins` (list's own item dunders take it); re-exported here.
from builtins import _SupportsIndex as SupportsIndex


# --- Real protocol interfaces ----------------------------------------

class ContextManager:
    """The context-manager protocol: `with cm as ...:` desugars to
    `__enter__()` / `__exit__(exc_type, exc_value, traceback)`
    (control-flow.md). A `ContextManager`-typed value works with `with`;
    a user class implementing both dunders is a `ContextManager`."""

    @abstractmethod
    def __enter__(self) -> object: ...

    @abstractmethod
    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool: ...


class SupportsInt:
    """Anything `int(x)` accepts -- one `__int__(self) -> int` method."""

    @abstractmethod
    def __int__(self) -> int: ...


class SupportsFloat:
    """Anything `float(x)` accepts -- one `__float__(self) -> float` method."""

    @abstractmethod
    def __float__(self) -> float: ...


class SupportsBytes:
    """Anything `bytes(x)` accepts -- one `__bytes__(self) -> bytes` method."""

    @abstractmethod
    def __bytes__(self) -> bytes: ...


class SupportsRound:
    """Anything `round(x)` accepts -- one `__round__(self) -> int` method."""

    @abstractmethod
    def __round__(self) -> int: ...


# --- Compile-time-only markers ----------------------------------------
# No runtime instance of any of these is ever created; each is recognized
# by the compiler purely by its bare name. Canonical home for every marker
# `typing_extensions.py` re-exports.

class Any:
    """The `Any` type -- erased to `object` (`sema/types.cpp`)."""


class Optional[T]:
    """`Optional[X]` -- sugar for `X | None` (nullability.md)."""


class Union:
    """`Union[X, Y]` -- sugar for `X | Y`."""


class Final:
    """`Final[X]` / `Final` -- compiler-enforced write-once (modules.md §8)."""


class Literal:
    """`Literal[...]` value-type marker (compile-time only)."""


class NoReturn:
    """`-> NoReturn` -- the function never returns normally (control-flow.md §5); erased to `None`."""


class Never:
    """`-> Never` -- the same as `NoReturn` in a return annotation."""


class LiteralString:
    """PEP 675 marker -- `str` at runtime; enforced at call sites only (sema/checker.cpp)."""


class ClassVar:
    """`ClassVar[X]` marker (compile-time only)."""


class Generic:
    """Old-style `Generic[T]` base -- silent no-op (use PEP 695 `class X[T]`)."""


class Protocol:
    """Structural-typing base. A class declaring it is a *contract*: it emits no
    instantiable class, and a type parameter bounded by it accepts anything that
    HAS its members (generics.md §3). Elsewhere it stays a silent no-op base."""


class TypeVar:
    """Old-style `TypeVar("T")` marker -- use PEP 695 `class X[T]` / `def f[T]`."""


class ParamSpec:
    """`ParamSpec` marker (compile-time only)."""


# `@final` (class / method) and `@overload` are recognized by the compiler
# on the decorator name alone (`src/frontend/outline.cpp`); these
# definitions exist only so `from typing import final, overload` resolves.

def final(obj: object) -> object:
    """`@final` -- compiler-enforced no-subclass / no-override (modules.md)."""
    return obj


def overload(func: object) -> object:
    """`@overload` -- the decorated stub is a signature callers bind against;
    the implementation that follows compiles once per stub
    (functions-and-calls.md §11)."""
    return func


def runtime_checkable(cls: object) -> object:
    """`@runtime_checkable` on a `Protocol` -- a compiler marker: the classes that have
    its members derive from it, so `isinstance()` finds them (runtime-type-info.md §5b)."""
    return cls


# `if TYPE_CHECKING:` guards import-only-for-hints blocks. Always False at
# NatPy runtime (there is no separate type-checking phase to flip it).
TYPE_CHECKING: bool = False


# --- assert_never -----------------------------------------------------

def assert_never(arg: object | None) -> NoReturn:
    """A call the compiler rejects wherever it can run, naming what no case of the `match` before it takes
    (pattern-matching.md §9), so the body never does."""
    raise AssertionError("assert_never() is a compile-time check")


# --- cast -------------------------------------------------------------

def cast(typ: type, val: object) -> object:
    """Runtime-checked cast with compile-time narrowing.

    Recognized as a compiler intrinsic by the bare name `cast` or an import
    alias of it (checker.cpp's `type_of_call`). Called through the module,
    `typing.cast(T, o)` runs this body: the value itself, unchecked and typed
    `object`. `cast(T, o)` narrows the call's static type to `T` and lowers
    to `NatPy::rt::natpy_cast_object<T>`, raising on a genuine mismatch
    (value-vs-reference.md §6).
    """
    return val
