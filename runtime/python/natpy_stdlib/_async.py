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
        super().__init__(message, tuple(exceptions))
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
    """An async generator with a `finally` still to run."""

    @abstractmethod
    async def aclose(self) -> None: ...

    @abstractmethod
    def _close_needed(self) -> bool: ...


# Registers a generator with the running loop, which closes it at the end; and has the loop close one now.
_adopters: list[Callable[[_Closing], None]] = []
_closers: list[Callable[[_Closing], None]] = []


class _AsyncGenerator[T](AsyncGenerator[T], _Closing):
    """What a call of an `async def` that yields gives."""

    __emit_cpp__("""
    public:
        NatPy::rt::AsyncGeneratorImpl<T> _impl;
        explicit _AsyncGenerator(NatPy::rt::AsyncGeneratorImpl<T> impl) : _impl(std::move(impl)) {}
        bool _adopted = false;
    """)

    def _begin(self, what: str) -> None:
        if __emit_cpp__[bool]("this->_impl.running()"):
            raise RuntimeError(what + "(): asynchronous generator is already running")

    async def _advance(self) -> bool:
        """Run to the next `yield`; whether there was one."""
        self._begin("anext")
        more: bool = __emit_cpp__[bool]("co_await this->_impl.next()")
        if self._close_needed() and not __emit_cpp__[bool]("std::exchange(this->_adopted, true)"):
            for adopt in _adopters:
                adopt(self)
        return more

    def _value(self) -> T:
        return __emit_cpp__[T]("std::move(this->_impl.current())")

    def _abandon(self) -> None:
        """Left by the only loop over it."""
        if self._close_needed():
            for close in _closers:
                close(self)

    def _close_needed(self) -> bool:
        return __emit_cpp__[bool]("this->_impl.close_needed()")

    async def __anext__(self) -> T:
        if not await self._advance():
            raise StopAsyncIteration()
        return self._value()

    async def aclose(self) -> None:
        self._begin("aclose")
        if __emit_cpp__[bool]("co_await this->_impl.close()"):
            raise RuntimeError("async generator ignored GeneratorExit")


class _Pulled[T]:
    """An `async for` over an iterator that is no async generator: `__anext__` without the exception that ends it."""

    _from: AsyncIterator[T]

    __emit_cpp__("public: std::optional<T> _item;")

    def __init__(self, source: AsyncIterator[T]) -> None:
        self._from = source

    async def _advance(self) -> bool:
        try:
            __emit_cpp__("""
            this->_item.emplace(co_await this->_from->__natpy_coro___anext__(NatPy::rt::CoroStart::Now));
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
    """Wait for the next turn of the loop."""
    __emit_cpp__("co_await NatPy::rt::AsyncWait{};")
