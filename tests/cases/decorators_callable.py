# natpy-test: kind=case expect=run
# summary: user-defined function decorators (function-decorators.md) -- the two
#   definition shapes (no-argument `def f[**P, R](func)` and configurable
#   factory `def f[**P, R](func | None = None, *, kw=...)`), mandatory
#   `functools.wraps`, metadata lowered to hidden params, custom-argument
#   constants, stacking, `-> None` targets, keyword-only/vararg/kwarg
#   signatures, mutating wrappers over the boxed collections, exception flow
#   through the wrapper, and a decorated function as a `Callable` value.

# exercises: 03-semantics/function-decorators.md

from __future__ import annotations
from typing import Callable
from functools import wraps

from test_registry import ITestRegistry


LOG: list[str] = []


_shifts: list[int] = []


def _reset_log() -> None:
    LOG.clear()


# ---- shape A: no custom arguments ----

def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        resultado = func(*args, **kwargs)
        return resultado
    return wrapper


def directo[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    return wrapper


# ---- shape B: configurable factory ----

def trazar[**P, R](func: Callable[P, R] | None = None, *, tag: str = "DEBUG") -> Callable[P, R]:
    def decorador(actual_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual_func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            LOG.append(actual_func.__name__)
            LOG.append(tag)
            return actual_func(*args, **kwargs)
        return wrapper
    if func is not None:
        return decorador(func)
    return decorador


# ---- mutating wrapper: drops the first positional and a "drop" keyword ----

def desplazar[**P, R](func: Callable[P, R] | None = None, *, paso: int = -1, activo: bool = True) -> Callable[P, R]:
    def decorador(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            if activo:
                _shifts.append(paso)
            return func(*args, **kwargs)
        return wrapper

    if func is not None:
        return decorador(func)
    return decorador


@desplazar
def quieto(x: int) -> int:
    return x


@desplazar(paso=-3)
def movido(x: int) -> int:
    return x


@desplazar(activo=False)
def callado(x: int) -> int:
    return x


def selectivo[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        args = args[1:]
        kwargs = {k: v for k, v in kwargs.items() if k != "drop"}
        return func(*args, **kwargs)
    return wrapper


# ---- exception-capturing wrapper ----

def blindado[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except ValueError:
            LOG.append("caught ValueError")
            raise
    return wrapper


# ---- metadata-reader wrapper ----

def retratar[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        LOG.append(func.__name__)
        LOG.append(func.__qualname__)
        LOG.append(func.__module__)
        LOG.append(func.__doc__)
        return func(*args, **kwargs)
    return wrapper


# ---- metadata read only through method calls (never stored or concatenated) ----

def gritar[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        LOG.append(func.__name__.upper())
        return func(*args, **kwargs)
    return wrapper


# ---- decorated targets ----

@mi_decorador
def sumar(a: int, b: int) -> int:
    return a + b


@trazar(tag="PROD")
def restar(a: int, b: int) -> int:
    return a - b


@mi_decorador
def con_default(a: int, b: int = 10) -> int:
    return a + b


@mi_decorador
def saludar(nombre: str) -> None:
    LOG.append("hola " + nombre)


@directo
def saludar_directo(nombre: str) -> None:
    LOG.append("hola directo " + nombre)


@trazar
@mi_decorador
def doble(x: int) -> int:
    return x * 2


@mi_decorador
def combinar(base: int, *, modo: str = "suma", **extra: int) -> int:
    total: int = base
    if "delta" in extra:
        total = total + extra["delta"]
    if modo == "neg":
        total = -total
    return total


@selectivo
def recortar(a: int, *rest: int, etiqueta: str = "d", **extra: object) -> str:
    s: str = str(a) + "/" + str(len(rest)) + "/" + etiqueta
    if "sufijo" in extra:
        s = s + ":" + str(extra["sufijo"])
    return s


@blindado
def explotar(a: int) -> int:
    if a < 0:
        raise ValueError("boom")
    return a * 2


@retratar
def documentada(x: int) -> int:
    """docstring de documentada"""
    return x + 1


@gritar
def susurrada(x: int) -> int:
    return x - 1


@mi_decorador
def cuadruplicar(x: int) -> int:
    return x * 4


# ---- tests ----

def test_forwarding_shapes() -> None:
    _reset_log()
    assert sumar(5, 3) == 8
    assert sumar(a=7, b=2) == 9
    assert sumar(1, b=2) == 3
    # shape B factory with a custom-argument constant
    assert restar(5, 3) == 2
    # metadata reads:the wrapper's `actual_func.__name__` / custom `tag`
    assert LOG == ["restar", "PROD"]


def test_default_parameters() -> None:
    _reset_log()
    assert con_default(5) == 15
    assert con_default(5, 20) == 25
    assert con_default(5, b=7) == 12


def test_none_target() -> None:
    _reset_log()
    saludar("mundo")
    assert LOG == ["hola mundo"]


def test_direct_return_none_target() -> None:
    _reset_log()
    saludar_directo("mundo")
    assert LOG == ["hola directo mundo"]


def test_stacked() -> None:
    _reset_log()
    assert doble(4) == 8
    # bottom-up:the innermost decorator (mi_decorador) wraps the original
    # body first;the outer trazar then logs the (already-wrapped) function's
    # name and its own default `tag` ("DEBUG" for the bare `@trazar`).
    assert LOG == ["doble", "DEBUG"]


def test_kwonly_and_kwargs() -> None:
    assert combinar(5, delta=3) == 8
    assert combinar(5, modo="neg", delta=3) == -8
    assert combinar(5) == 5


def test_mutating_wrapper() -> None:
    assert recortar(1, 2, 3, etiqueta="z", drop=0, sufijo="!") == "2/1/z:!"
    assert recortar(7, 8, etiqueta="s") == "8/0/s"
    # a wrapper that drops a required positional makes the adapter raise a
    # runtime TypeError (function-decorators.md §8):catchable like any
    # Python exception.
    try:
        recortar(1, etiqueta="s")
        assert False
    except TypeError:
        pass


def test_exception_wrapper() -> None:
    _reset_log()
    assert explotar(5) == 10
    try:
        explotar(-1)
        assert False
    except ValueError:
        assert LOG == ["caught ValueError"]


def test_metadata_reads() -> None:
    _reset_log()
    assert documentada(1) == 2
    assert LOG == ["documentada", "documentada", "decorators_callable", "docstring de documentada"]
    _reset_log()
    assert susurrada(3) == 2
    assert LOG == ["SUSURRADA"]


def test_callable_value() -> None:
    _reset_log()
    # the registry-needs-`fn.__name__` shape: a decorated function's own
    # name resolves at compile time, exactly as an undecorated one. Passed
    # as a `Callable` value and invoked through it.
    LOG.append(cuadruplicar.__name__)
    f: Callable[[int], int] = cuadruplicar
    assert f(3) == 12
    assert LOG == ["cuadruplicar"]


def test_negative_and_bool_custom_arguments() -> None:
    assert quieto(1) + movido(2) + callado(3) == 6
    assert _shifts == [-1, -3]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_forwarding_shapes, test_forwarding_shapes.__name__)
    registry.add_test_method(test_default_parameters, test_default_parameters.__name__)
    registry.add_test_method(test_none_target, test_none_target.__name__)
    registry.add_test_method(test_direct_return_none_target, test_direct_return_none_target.__name__)
    registry.add_test_method(test_stacked, test_stacked.__name__)
    registry.add_test_method(test_kwonly_and_kwargs, test_kwonly_and_kwargs.__name__)
    registry.add_test_method(test_mutating_wrapper, test_mutating_wrapper.__name__)
    registry.add_test_method(test_exception_wrapper, test_exception_wrapper.__name__)
    registry.add_test_method(test_metadata_reads, test_metadata_reads.__name__)
    registry.add_test_method(test_callable_value, test_callable_value.__name__)
    registry.add_test_method(test_negative_and_bool_custom_arguments, test_negative_and_bool_custom_arguments.__name__)
