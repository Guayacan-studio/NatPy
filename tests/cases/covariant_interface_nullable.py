# natpy-test: kind=case expect=run
# summary: a covariant override of an interface method (ABC base, concrete classes defined before and after the
#   owner, `X | None` returns, a chain through an abstract intermediate) compiles and dispatches like CPython
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations
from abc import ABC, abstractmethod
from test_registry import ITestRegistry


class ISocket(ABC):
    @abstractmethod
    def send(self, n: int) -> int: ...


class IServer(ABC):
    @abstractmethod
    def accept(self) -> ISocket | None: ...

    @abstractmethod
    def port(self) -> int: ...


class ITransport(ABC):
    @abstractmethod
    def listen(self, port: int) -> IServer: ...

    @abstractmethod
    def connect(self, port: int) -> ISocket: ...

    @abstractmethod
    def maybe(self, port: int) -> IServer | None: ...


class MemSocket(ISocket):
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag: int = tag

    def send(self, n: int) -> int:
        return n + self.tag


class MemServer(IServer):
    _port: int
    queue: list[MemSocket]

    def __init__(self, port: int) -> None:
        self._port: int = port
        self.queue: list[MemSocket] = []

    def accept(self) -> MemSocket | None:
        if len(self.queue) == 0:
            return None
        return self.queue.pop()

    def port(self) -> int:
        return self._port


class MemTransport(ITransport):
    def listen(self, port: int) -> MemServer:
        return MemServer(port)

    def connect(self, port: int) -> MemSocket:
        return MemSocket(port)

    def maybe(self, port: int) -> MemServer | None:
        if port < 0:
            return None
        return MemServer(port)


class LateSocket(MemSocket):
    pass


class LateTransport(MemTransport):
    def connect(self, port: int) -> LateSocket:
        return LateSocket(port * 2)


def test_concrete_return_types() -> None:
    t = MemTransport()
    srv = t.listen(7)
    assert srv.port() == 7
    srv.queue.append(MemSocket(3))
    got = srv.accept()
    assert got is not None
    assert got.send(1) == 4
    assert srv.accept() is None
    assert t.connect(5).tag == 5


def test_through_the_interface() -> None:
    t: ITransport = MemTransport()
    srv = t.listen(9)
    assert srv.port() == 9
    sock = t.connect(2)
    assert sock.send(1) == 3
    assert t.maybe(-1) is None
    m = t.maybe(4)
    assert m is not None and m.port() == 4
    s2: IServer = MemServer(1)
    assert s2.accept() is None


def test_chain_and_nullable_narrowing() -> None:
    lt = LateTransport()
    s = lt.connect(5)
    assert s.send(0) == 10
    base: ITransport = lt
    assert base.connect(1).send(0) == 2
    m = lt.maybe(3)
    assert m is not None
    assert m.accept() is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_concrete_return_types, test_concrete_return_types.__name__)
    registry.add_test_method(test_through_the_interface, test_through_the_interface.__name__)
    registry.add_test_method(test_chain_and_nullable_narrowing, test_chain_and_nullable_narrowing.__name__)
