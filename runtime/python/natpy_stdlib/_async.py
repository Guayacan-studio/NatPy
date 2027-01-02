"""_async -- the classes behind `async def`, `await` and `async for` (docs/03-semantics/async.md).

The compiler imports this module into every module that uses them, and takes the names that CPython has in `typing`,
`collections.abc` and `builtins` from here: a program without async pays for none of it. `asyncio` has the event loop.
"""
from __future__ import annotations

from abc import abstractmethod
from typing import Callable, Final, Sequence

from natpy import __cpp_include__, __emit_cpp__

__cpp_include__("<natpy_rt/async.h>", cpp_only=False)


class CancelledError(Exception):
    """`asyncio.CancelledError`. A BaseException in CPython: in a module that uses async, `except Exception` lets it pass."""


class StopAsyncIteration(Exception):
    """Ends an `async for`; raised by `__anext__`."""


class BaseExceptionGroup(Exception):
    """`message` and the exceptions that several tasks raised. A plain class: there is no `except*`."""

    message: Final[str]
    exceptions: Final[tuple[Exception, ...]]

    def __init__(self, message: str, exceptions: Sequence[Exception]) -> None:
        if len(exceptions) == 0:
            raise ValueError("second argument (exceptions) must be a non-empty sequence")
        super().__init__(message, list(exceptions))
        self.message = message
        self.exceptions = tuple(exceptions)

    def __str__(self) -> str:
        n = len(self.exceptions)
        return f"{self.message} ({n} sub-exception{'' if n == 1 else 's'})"


class ExceptionGroup(BaseExceptionGroup):
    """A BaseExceptionGroup of exceptions that are no CancelledError."""


class Awaitable[T]:
    """What `await` takes."""

    @abstractmethod
    async def __await__(self) -> T: ...


class Coroutine[T](Awaitable[T]):
    """`Coroutine[Any, Any, T]`: a call of an `async def` that nobody awaited yet."""

    @abstractmethod
    def close(self) -> None: ...


class _Coroutine[T](Coroutine[T]):
    """What a call of an `async def` gives; `await f(x)` makes none."""

    __emit_cpp__("""
    public:
        NatPy::rt::CoroutineImpl<T> _impl;
        explicit _Coroutine(NatPy::rt::CoroutineImpl<T> impl) : _impl(std::move(impl)) {}
        NatPy::rt::CoroutineImpl<T> _natpy_take() {
            if (!_impl) _raise_reused();
            return std::move(_impl);
        }
    """)

    @staticmethod
    def _raise_reused() -> None:
        raise RuntimeError("cannot reuse already awaited coroutine")

    async def __await__(self) -> T:
        return __emit_cpp__[T]("co_await this->_natpy_take()")

    def _is_spent(self) -> bool:
        return __emit_cpp__[bool]("!this->_impl")

    def close(self) -> None:
        """Drop it: what has not run never will."""
        __emit_cpp__("NatPy::rt::CoroutineImpl<T> dropped = std::move(this->_impl);")


class AsyncIterable[T]:
    @abstractmethod
    def __aiter__(self) -> AsyncIterator[T]: ...


class AsyncIterator[T](AsyncIterable[T]):
    @abstractmethod
    async def __anext__(self) -> T: ...

    def __aiter__(self) -> AsyncIterator[T]:
        return self


class AsyncContextManager:
    """`typing.AsyncContextManager`: what `async with` takes."""

    @abstractmethod
    async def __aenter__(self) -> object | None: ...

    @abstractmethod
    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool | None: ...


class AsyncGenerator[T](AsyncIterator[T]):
    @abstractmethod
    async def aclose(self) -> None: ...


class _Closing:
    """An async generator with a `finally` that has to run."""

    @abstractmethod
    async def aclose(self) -> None: ...

    @abstractmethod
    def _close_needed(self) -> bool: ...

    @abstractmethod
    def _move(self, place: int) -> int:
        """Note where the loop keeps it, -1 for nowhere; where it was."""


class _Hooks:
    """What asyncio does about async generators that stop half way."""

    @abstractmethod
    def _adopt(self, generator: _Closing) -> None:
        """Close it at the end of the loop, if nobody does before."""

    @abstractmethod
    def _release(self, generator: _Closing) -> None:
        """It ended."""

    @abstractmethod
    def _close(self, generator: _Closing) -> None:
        """Nobody has it any more: close it now."""


_hooks: _Hooks | None = None


def _set_hooks(hooks: _Hooks) -> None:
    global _hooks
    _hooks = hooks


def _installed_hooks() -> _Hooks:
    """asyncio's, whose loop is what runs an async generator."""
    return __emit_cpp__[_Hooks]("_hooks.unwrap()")


class _AsyncGenerator[T](AsyncGenerator[T], _Closing):
    """What a call of an `async def` that yields gives."""

    __emit_cpp__("""
    public:
        NatPy::rt::AsyncGeneratorImpl<T> _impl;
        int64_t _place = -1;
        bool _sole = false;
        explicit _AsyncGenerator(NatPy::rt::AsyncGeneratorImpl<T> impl) : _impl(std::move(impl)) {}

        struct Next : NatPy::rt::AsyncGeneratorImpl<T>::Awaiter {
            _AsyncGenerator* of;
            bool await_resume() const {
                if (of->_impl.close_needed() != (of->_place >= 0)) of->_track();
                return NatPy::rt::AsyncGeneratorImpl<T>::Awaiter::await_resume();
            }
        };
        // Awaited, it runs to the next `yield`; whether there was one.
        Next _natpy_next() {
            if (_impl.running()) _raise_running(false);
            return Next{_impl.next(), this};
        }
        Next _natpy_close() {
            if (_impl.running()) _raise_running(true);
            return Next{_impl.close(), this};
        }
    """)

    @staticmethod
    def _raise_running(closing: bool) -> None:
        raise RuntimeError(("aclose" if closing else "anext") + "(): asynchronous generator is already running")

    def _track(self) -> None:
        if self._close_needed():
            _installed_hooks()._adopt(self)
        else:
            _installed_hooks()._release(self)

    def _move(self, place: int) -> int:
        return __emit_cpp__[int]("std::exchange(this->_place, place)")

    async def _advance(self) -> bool:
        raise NotImplementedError("_AsyncGenerator._advance is a compiler intrinsic")  # it awaits `_natpy_next`

    def _value(self) -> T:
        return __emit_cpp__[T]("std::move(this->_impl.current())")

    def _for_loop(self) -> _AsyncGenerator[T]:
        """The same, which only the loop that takes it will have."""
        __emit_cpp__("this->_sole = true;")
        return self

    def _abandon(self) -> None:
        """The `async for` over it was left."""
        if __emit_cpp__[bool]("this->_sole") and self._close_needed():
            _installed_hooks()._close(self)

    def _close_needed(self) -> bool:
        return __emit_cpp__[bool]("this->_impl.close_needed()")

    async def __anext__(self) -> T:
        if not __emit_cpp__[bool]("co_await this->_natpy_next()"):
            raise StopAsyncIteration()
        return self._value()

    async def aclose(self) -> None:
        if __emit_cpp__[bool]("co_await this->_natpy_close()"):
            raise RuntimeError("async generator ignored GeneratorExit")


class _Pulled[T]:
    """An `async for` over an iterator that is no async generator: `__anext__` without the exception that ends it."""

    _from: AsyncIterator[T]

    # An async generator that the annotation hides is stepped as itself: no coroutine for each item.
    __emit_cpp__("""
    public:
        std::optional<T> _item;
        _AsyncGenerator<T>* _generator = nullptr;
    """)

    def __init__(self, source: AsyncIterator[T]) -> None:
        self._from = source
        __emit_cpp__("this->_generator = NatPy::rt::natpy_try_cast<_AsyncGenerator<T>>(this->_from.get());")

    async def _advance(self) -> bool:
        __emit_cpp__("""
        if (this->_generator != nullptr) {
            const bool yielded = co_await this->_generator->_natpy_next();
            if (yielded) this->_item.emplace(this->_generator->_value());
            co_return yielded;
        }
        """)
        try:
            __emit_cpp__("""
            this->_item.emplace(co_await this->_from->__natpy_coro___anext__(NatPy::rt::CoroStart::NowBorrowed));
            """)
        except StopAsyncIteration:
            return False
        return True

    def _value(self) -> T:
        return __emit_cpp__[T]("*std::move(this->_item)")

    def _abandon(self) -> None:
        pass


def aiter[T](source: AsyncIterable[T]) -> AsyncIterator[T]:
    return source.__aiter__()


async def anext[T](source: AsyncIterator[T]) -> T:
    return await source.__anext__()


async def _anext_or[T](source: AsyncIterator[T], default: T) -> T:
    try:
        return await source.__anext__()
    except StopAsyncIteration:
        return default


async def _turn() -> None:
    """A bare `yield` in `__await__`: wait for the next turn of the loop."""
    __emit_cpp__("co_await NatPy::rt::AsyncWait{};")
