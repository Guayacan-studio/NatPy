"""platform -- a one-function slice: ``system()``.

CPython's ``platform.system()`` is ``uname().system`` (`Lib/platform.py`),
which on POSIX is ``os.uname().sysname`` -- ``'Darwin'`` on macOS,
``'Linux'`` on Linux -- and on Windows is normalized to ``'Windows'``
(from ``sys.platform == 'win32'``).

Nothing else of `platform` is implemented -- ``uname``, ``machine``,
``release``, ``version``, ``processor``, ``python_*``, ``libc_ver`` all
need a real ``os.uname()`` / Windows registry / ``ver`` shell-out, and no
NatPy consumer has asked. `system()` alone is what the `os` fixtures need
to make a platform-branching assertion oracle-differentiable.
"""
from __future__ import annotations

from natpy import __emit_cpp__, __noexcept__


@__noexcept__
def system() -> str:
    """Return the OS name: ``'Windows'``, ``'Darwin'`` (macOS),
    ``'Android'`` or ``'Linux'``. Bit-identical to CPython's
    ``platform.system()`` on those four; any other Unix returns ``"Linux"`` here rather than its real
    `uname` sysname (a deliberate deviation -- NatPy has no `os.uname`)."""
    return __emit_cpp__[str]("""
    [&]() -> NatPy::rt::Ref<str> {
#if defined(_WIN32)
        return NatPy::rt::natpy_make_ref<str>(std::string("Windows"));
#elif defined(__APPLE__)
        return NatPy::rt::natpy_make_ref<str>(std::string("Darwin"));
#elif defined(__ANDROID__)
        return NatPy::rt::natpy_make_ref<str>(std::string("Android"));
#else
        return NatPy::rt::natpy_make_ref<str>(std::string("Linux"));
#endif
    }()
    """)
