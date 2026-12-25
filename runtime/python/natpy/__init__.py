"""natpy — CPython compatibility shim for NatPy source files.

NatPy source is statically-typed Python that the NatPy compiler transpiles to
C++. The very same source is also valid CPython, and the test harness depends on
that: it runs each fixture BOTH under CPython (the reference oracle) and under
the binary produced by the NatPy compiler, and requires identical behavior
(see docs/04-compiler-internals/testing.md).

For that dual run to work, the NatPy-specific names a fixture imports must exist
at runtime with semantics that match what the compiler emits.

**Mandatory import** (docs/04-compiler-internals/cpp-glue.md part A): every
name this module exports -- ``value_type``, ``__cpp_include__``,
``__emit_cpp__``, ``__inline__``, ``__noexcept__`` -- must be imported like
any other non-builtin symbol (``from natpy import __emit_cpp__, ...``)
before use. NatPy source that calls e.g. ``__emit_cpp__(...)`` without a
preceding ``from natpy import __emit_cpp__`` in the same file is a
NatPy compile-time error (src/frontend/outline.cpp's mandatory-import
enforcement for the four dunder-spelled primitives; ``value_type`` is
likewise only recognized once imported). These are no longer ambient/
builtin-like names -- they carry no special meaning until imported, exactly
like any cross-module symbol.

- ``value_type`` : a class decorator. Under CPython it is a no-op; the paired
  ``@dataclass(frozen=True)`` already produces the value type's observable
  behavior (immutability, structural equality). In NatPy it additionally selects
  the flat, non-refcounted struct code path (see value-vs-reference.md).

  ``cast`` itself is NOT part of this shim -- ``typing.cast(T, o)`` is a real,
  NatPy-recognized intrinsic (checker.cpp's bare-name ``cast`` dispatch), and
  the CPython side of the differential run gets its runtime-checked behavior
  from a harness-level monkeypatch of ``typing.cast`` (tests/harness/
  run_tests.py's ``oracle_run``), not from this package.

- ``__cpp_include__(header)`` / ``__inline__`` / ``__noexcept__`` /
  ``__opaque_body__`` : the C++-glue compiler primitives (see
  docs/04-compiler-internals/cpp-glue.md). All four are no-ops under CPython -- they have no Python-level meaning of
  their own, only a compile-time effect on the generated C++.

- ``likely(cond)`` / ``unlikely(cond)`` : branch-prediction hints
  (cpp-glue.md). Under CPython each returns its ``bool`` argument unchanged;
  in NatPy ``if unlikely(x < 0):`` becomes ``if (x < 0) [[unlikely]] {``.

- ``__emit_cpp__`` : the fourth C++-glue primitive, with **two** call shapes
  (cpp-glue.md part B):

  - ``__emit_cpp__("raw C++ text")`` -- the original bare-statement form.
    Splices ``text`` verbatim into the generated C++ function/method body in
    place of normal statement codegen; NatPy-visible value is ``None``. This
    is still how a stdlib module groups multiple raw C++ statements in one
    call, unchanged from before this file's generic-signature update.
  - ``__emit_cpp__[T]("some::cpp::expression()")`` -- the preferred,
    per-expression form. NatPy trusts the explicit type argument ``T``
    completely (same spirit as ``typing.cast``) and types the whole
    expression as ``T``, so it composes directly in a ``return`` or an
    assignment: ``return __emit_cpp__[int]("my_cpp_symbol")``. Under CPython
    this is exactly as inert as the bare form -- the raw C++ payload is never
    executed here, so it evaluates to ``None`` regardless of ``T`` -- meaning
    a fixture that leans on ``__emit_cpp__[T]`` for its real return value
    cannot be differentially tested against CPython this way; see this
    docstring's testing caveat below.

  Both shapes take the values the C++ reads as keyword arguments
  (``__emit_cpp__("Foo_SetSize(foo, n);", foo=self._foo, n=n)``) and two
  options, ``stores=False`` and ``nothrow=True``. Under CPython the arguments
  are evaluated and dropped.

  ``__emit_cpp__`` is deliberately NOT declared with PEP 696's
  ``def __emit_cpp__[T = None](cpp: str) -> T:`` native generic-function
  syntax, even though this project's ``requires-python = ">=3.14"`` baseline
  supports that *declaration* syntax just fine. The reason is call-site, not
  declaration-site: PEP 695/696 generic-function type parameters are a
  static-typing-only construct -- an ordinary Python function object is not
  subscriptable at runtime (``some_func[int](...)`` raises ``TypeError:
  'function' object is not subscriptable`` under real CPython 3.14, verified
  empirically on this machine's host ``python3`` -- the oracle every fixture
  actually runs under), so a fixture using the preferred
  ``__emit_cpp__[int](...)`` call shape would crash the CPython half of the
  differential run before ever reaching NatPy. Instead, ``__emit_cpp__`` is a
  small ``Generic``-based callable *object* (an instance of ``_EmitCpp``,
  not a plain function): its own ``__getitem__`` accepts the explicit type
  argument and returns another callable object (``_EmitCppInstantiated[T]``)
  whose ``__call__`` is what mypy sees as returning ``T``. This makes both
  ``__emit_cpp__("text")`` (via ``_EmitCpp.__call__``, typed ``-> None``) and
  ``__emit_cpp__[T]("text")`` (via ``_EmitCpp.__getitem__`` then
  ``_EmitCppInstantiated[T].__call__``, typed ``-> T``) legal, type-checked
  syntax under both mypy and a real, unmodified CPython interpreter -- with
  every call shape's body still a true no-op (returns ``None``/``cast(T,
  None)``, never fakes a real value), consistent with this module's
  documented "no-op under CPython" contract.

This package is intentionally tiny and dependency-free. It is NOT the NatPy
runtime library (that is the C++ code under ../.. / runtime/include); it only
lets the reference oracle execute the same .py files.
"""
from __future__ import annotations

from typing import Any, Callable, Generic, TypeVar, cast

__all__ = ["value_type", "__cpp_include__", "__emit_cpp__", "__inline__", "__noexcept__",
           "__opaque_body__", "__instantiate__", "likely", "unlikely"]

_F = TypeVar("_F", bound=Callable[..., Any])
_T = TypeVar("_T")
_C = TypeVar("_C", bound=type)


def value_type(cls: type) -> type:
    """No-op under CPython; marks a flat value type in NatPy."""
    return cls


def __cpp_include__(
    header: str, *, undef_capture: dict[str, type | None] | None = None, cpp_only: bool = True
) -> Callable[[type], type]:
    """No-op class decorator (or module-level statement) under CPython.

    In NatPy, ``@__cpp_include__("header.h")`` on a class, or a bare
    ``__cpp_include__("header.h")`` statement at module top level, emits
    ``#include "header.h"`` (or ``#include <header.h>`` when ``header``
    itself is spelled with angle brackets) into the module's generated
    header, so its code can bridge into hand-written C++ via
    ``__emit_cpp__``/inheritance.
    ``undef_capture`` and ``cpp_only`` are accepted here only so the real
    keyword-argument shapes NatPy recognizes are legal, importable syntax
    under CPython too; neither has any Python-level effect.
    """

    def decorator(cls: type) -> type:
        return cls

    return decorator


class _EmitCppInstantiated(Generic[_T]):
    """The bound-``T`` callable returned by ``__emit_cpp__[T]``.

    See the module docstring's ``__emit_cpp__`` section for why this exists
    instead of PEP 696 native generic-function syntax. Always a no-op under
    CPython -- returns ``cast(_T, None)``, never a fabricated real value.
    """

    __slots__ = ()

    def __call__(self, cpp: str, /, *, stores: bool = True, nothrow: bool = False, **args: object) -> _T:
        return cast(_T, None)


class _EmitCpp:
    """The callable object bound to the name ``__emit_cpp__``.

    Supports both call shapes documented in this module's own docstring:
    the bare statement form (``__call__``, typed ``-> None``) and the
    generic-signature per-expression form (``__getitem__`` then a call on
    the returned ``_EmitCppInstantiated[T]``, typed ``-> T``).
    """

    __slots__ = ()

    def __call__(self, cpp: str, /, *, stores: bool = True, nothrow: bool = False, **args: object) -> None:
        """No-op under CPython.

        In NatPy, a bare ``__emit_cpp__("raw C++ text")`` statement emits
        ``cpp`` verbatim into the generated C++ function/method body, in
        place of normal statement codegen. See this module's own docstring
        for the differential-testing caveat this implies.
        """
        return None

    def __getitem__(self, item: object) -> "_EmitCppInstantiated[Any]":
        """``__emit_cpp__[T]`` -- binds the explicit type argument `T`.

        `item` (the subscript, e.g. `int` or a parametrized generic alias)
        is not inspected at all under CPython -- NatPy trusts it completely
        (same spirit as ``typing.cast``) and the returned callable's own
        ``__call__`` still just returns ``None``.
        """
        return _EmitCppInstantiated()


__emit_cpp__: _EmitCpp = _EmitCpp()


def __inline__(fn: _F) -> _F:
    """No-op decorator under CPython; emits C++ ``inline`` on the function."""
    return fn


def __noexcept__(fn: Any) -> Any:
    """No-op decorator under CPython. ``@__noexcept__`` / ``@__noexcept__(True)``
    emit C++ ``noexcept`` on the function; ``@__noexcept__(False)`` forbids it
    (noexcept-inference.md)."""
    if isinstance(fn, bool):
        return lambda f: f
    return fn


def __opaque_body__(fn: _F) -> _F:
    """No-op under CPython; leaves a generic body unchecked against its own
    type parameters, deferring to the C++ instantiation (cpp-glue.md)."""
    return fn


def __instantiate__(*cpp_args: str) -> Callable[[_C], _C]:
    """No-op class decorator under CPython. In NatPy, each string is one C++
    template-argument list the generic class is explicitly instantiated with
    in its module's ``.cpp`` and declared ``extern template`` for in its
    header (cpp-glue.md)."""
    def apply(cls: _C) -> _C:
        return cls
    return apply


def likely(cond: bool) -> bool:
    """Returns ``cond`` under CPython. In NatPy, ``if likely(c):`` marks the
    branch C++20 ``[[likely]]``; anywhere else it is a ``__builtin_expect``
    hint (cpp-glue.md)."""
    return cond


def unlikely(cond: bool) -> bool:
    """Returns ``cond`` under CPython. In NatPy, ``if unlikely(c):`` marks the
    branch C++20 ``[[unlikely]]``; anywhere else it is a ``__builtin_expect``
    hint (cpp-glue.md)."""
    return cond
