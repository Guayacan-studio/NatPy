"""traceback -- formatting and printing exceptions (docs/05-stdlib/modules.md's
`traceback` row).

NatPy keeps no frames or traceback objects, so this module renders what an
exception *is*: the ``Type: message`` line CPython prints last, preceded by
the ``__cause__`` / ``__context__`` chain with CPython's connecting sentences
(``The above exception was the direct cause of the following exception:`` /
``During handling of the above exception, another exception occurred:``).
There is never a ``Traceback (most recent call last):`` header or a
``File "...", line N, in f`` entry. The type is spelled ``module.Class``
unless its module is ``builtins``; a message-less exception is just the type.

Surface:

- ``format_exc(limit=None, chain=True) -> str`` and ``print_exc(limit=None,
  file=None, chain=True)``: the exception being handled, so they work inside
  an ``except`` block (and in any function it calls) -- ``std::current_
  exception()``. Outside a handler they give CPython's ``NoneType: None``.
  *limit* is accepted and ignored (there are no frames to limit).
- ``format_exception(exc, chain=True) -> list[str]``,
  ``format_exception_only(exc) -> list[str]`` and ``print_exception(exc,
  file=None, chain=True)`` for an exception object in hand: the one-argument
  form of CPython 3.10+ (no ``etype``/``tb`` arguments). The result is a
  one-element list holding the whole rendering, so ``"".join(...)`` gives what
  CPython's would join to, minus the frames.
- ``format_stack`` / ``extract_stack`` / ``format_tb`` / ``extract_tb`` /
  ``print_stack`` / ``walk_tb`` / ``TracebackException`` / ``StackSummary`` are
  not provided: they describe frames.

**Catching an exception to pass it on.** In NatPy the name bound by ``except
E as e`` is the caught C++ exception itself, not a reference-counted object,
so it cannot be passed to a function taking ``Exception`` (the checker's
emitted call does not compile). Inside the handler use ``format_exc()`` /
``print_exc()``; ``format_exception(exc)`` is for exceptions held as objects
(built with ``E(...)`` and kept, or ``cause`` / ``context`` values).

The default *file* of the ``print_*`` functions is ``sys.stderr``.
"""
from __future__ import annotations

import sys
from io import Writer

from natpy import __cpp_include__, __emit_cpp__


__cpp_include__("<natpy_rt/traceback_native.h>")


def _current_text(chain: bool) -> str:
    return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_rt_current_exception_text(chain))")


def _exception_text(exc: Exception, chain: bool) -> str:
    return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_rt_format_exception(*exc, chain))")


def format_exc(limit: int | None = None, chain: bool = True) -> str:
    """The exception being handled as text (see the module docstring)."""
    return _current_text(chain)


def print_exc(limit: int | None = None, file: Writer[str] | None = None, chain: bool = True) -> None:
    """Write `format_exc()` to *file* (`sys.stderr` by default)."""
    text: str = _current_text(chain)
    if file is None:
        sys.stderr.write(text)
    else:
        file.write(text)


def format_exception(exc: Exception, chain: bool = True) -> list[str]:
    """*exc* as text, a one-element list (see the module docstring)."""
    return [_exception_text(exc, chain)]


def format_exception_only(exc: Exception) -> list[str]:
    """The final ``Type: message`` line of *exc* alone, without its chain."""
    return [_exception_text(exc, False)]


def print_exception(exc: Exception, limit: int | None = None, file: Writer[str] | None = None, chain: bool = True) -> None:
    """Write `format_exception(exc)` to *file* (`sys.stderr` by default)."""
    text: str = _exception_text(exc, chain)
    if file is None:
        sys.stderr.write(text)
    else:
        file.write(text)
