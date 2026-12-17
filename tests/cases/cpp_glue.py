# natpy-test: kind=case expect=run
# summary: the C++-glue compiler primitives (@__cpp_include__, __emit_cpp__ (statement and __emit_cpp__[T] expression forms), @__noexcept__ on every signature shape, noexcept Callable identity) and foreign C++ exceptions translated at typed handlers
# exercises: 04-compiler-internals/cpp-glue.md, 02-runtime-library/exceptions.md

import atexit
from functools import lru_cache
from typing import Callable, final

from test_registry import ITestRegistry
from natpy import __cpp_include__, __emit_cpp__, __noexcept__, value_type


# ---- cpp_glue_class_body ----

@__cpp_include__('<cstdint>')
class Box:
    __emit_cpp__('\n    protected: int64_t _value;\n\n    public: explicit Box(int64_t v) : _value(v) {}\n    ')

    def get(self) -> int:
        return __emit_cpp__[int]('this->_value')

    def set(self, v: int) -> None:
        __emit_cpp__('this->_value = v;')

    def double_it(self) -> int:
        return self.get() * 2


def round_trip(v: int) -> int:
    try:
        b = Box(v)
        return b.get()
    except TypeError:
        return v


def doubled(v: int) -> int:
    try:
        b = Box(v)
        return b.double_it()
    except TypeError:
        return v * 2


def mutated(v: int, new_v: int) -> int:
    try:
        b = Box(v)
        b.set(new_v)
        return b.get()
    except TypeError:
        return new_v


def test_cpp_glue_class_body() -> None:
    assert round_trip(41) == 41
    assert round_trip(0) == 0
    assert round_trip(-7) == -7
    assert doubled(21) == 42
    assert mutated(1, 99) == 99


# ---- cpp_glue_primitives ----

@__cpp_include__('<cstdint>')
class Doubler:

    @__noexcept__
    def double_value(self, x: int) -> int:
        result: int = x * 2
        __emit_cpp__('// __emit_cpp__ primitive smoke test')
        return result


def triple(x: int) -> int:
    __emit_cpp__('// free function smoke test')
    return x * 3


def main() -> None:
    d = Doubler()
    assert d.double_value(21) == 42
    assert d.double_value(0) == 0
    assert d.double_value(-5) == -10
    assert triple(7) == 21


def test_cpp_glue_primitives() -> None:
    main()


# ---- cpp_glue_cpp_only_include ----

@__cpp_include__('<cstdlib>', cpp_only=True)
class AbsBox:
    __emit_cpp__(
        '\n    protected: int64_t _value;\n\n    public: explicit AbsBox(int64_t v) : _value(v) {}\n    '
    )

    def abs_value(self) -> int:
        return __emit_cpp__[int]('std::labs(this->_value)')


def abs_via_box(v: int) -> int:
    try:
        return AbsBox(v).abs_value()
    except TypeError:
        return v if v >= 0 else -v


def test_cpp_glue_cpp_only_include() -> None:
    assert abs_via_box(-7) == 7
    assert abs_via_box(7) == 7
    assert abs_via_box(0) == 0


# ---- cpp_glue_module_level_include ----
# A bare module-level `__cpp_include__(...)` needs no marker class: one header for the `.h`, one only
# for the `.cpp`, and a macro captured through `undef_capture` and read back through its accessor.

__cpp_include__('<numeric>', cpp_only=False)
__cpp_include__('<cerrno>', undef_capture={'EDOM': int, 'ERANGE': None})


def native_gcd(a: int, b: int) -> int:
    __emit_cpp__('return std::gcd(a, b);')
    return 6


def edom_is_positive() -> bool:
    __emit_cpp__('return natpy_captured_EDOM() > 0;')
    return True


def test_cpp_glue_module_level_include() -> None:
    assert native_gcd(12, 18) == 6
    assert edom_is_positive()
    # `ERANGE` is undefined for the rest of the module, so it is an ordinary name here.
    ERANGE = 3
    assert ERANGE == 3


# ---- cpp_glue_noexcept_signatures ----
# Every signature shape `@__noexcept__` reaches: declaration and definition must agree.

class Counter:
    count: int

    @__noexcept__
    def __init__(self, start: int) -> None:
        self.count = start

    @classmethod
    @__noexcept__
    def zero(cls) -> int:
        return 0

    @lru_cache
    @__noexcept__
    def squared(self, x: int) -> int:
        return x * x


@value_type
class Pair:
    a: int
    b: int

    @__noexcept__
    def __init__(self, a: int, b: int) -> None:
        self.a = a
        self.b = b

    @__noexcept__
    def total(self) -> int:
        return self.a + self.b


@final
class Celsius:
    _degrees: int

    def __init__(self, degrees: int) -> None:
        self._degrees = degrees

    @property
    @__noexcept__
    def degrees(self) -> int:
        return self._degrees

    @degrees.setter
    @__noexcept__
    def degrees(self, value: int) -> None:
        self._degrees = value


@lru_cache
@__noexcept__
def cubed(x: int) -> int:
    return x * x * x


@__noexcept__
def plus_one(x: int) -> int:
    return x + 1


@__noexcept__
def minus_one(x: int) -> int:
    return x - 1


@__noexcept__
def _never_printed() -> None:
    print("unregistered noexcept callback ran")


def test_cpp_glue_noexcept_signatures() -> None:
    c = Counter(3)
    assert c.count == 3
    assert Counter.zero() == 0
    assert c.squared(4) == 16
    assert c.squared(4) == 16
    assert Pair(2, 5).total() == 7
    t = Celsius(20)
    t.degrees = 25
    assert t.degrees == 25
    assert cubed(3) == 27


def test_cpp_glue_noexcept_callable_identity() -> None:
    fns: list[Callable[[int], int]] = [plus_one, minus_one]
    assert fns.index(minus_one) == 1
    assert plus_one in fns
    fns.remove(plus_one)
    assert len(fns) == 1
    by_fn: dict[Callable[[int], int], str] = {plus_one: "inc", minus_one: "dec"}
    assert by_fn[minus_one] == "dec"
    atexit.register(_never_printed)
    atexit.unregister(_never_printed)


# ---- cpp_glue_foreign_exceptions ----
# Each glue statement throws a C++ exception in NatPy and is a no-op under CPython, where the
# Python line after it raises the exception NatPy's translation must produce (exceptions.md §7).

@__cpp_include__('<filesystem>', cpp_only=True)
@__cpp_include__('<optional>', cpp_only=True)
@__cpp_include__('<stdexcept>', cpp_only=True)
@__cpp_include__('<system_error>', cpp_only=True)
class ForeignThrows:
    pass


def foreign_out_of_range(xs: list[int]) -> int:
    __emit_cpp__('throw std::out_of_range("foreign index");')
    return xs[10]


def foreign_missing_file() -> None:
    __emit_cpp__(
        'throw std::filesystem::filesystem_error("open", std::filesystem::path("nope.txt"), '
        'std::make_error_code(std::errc::no_such_file_or_directory));'
    )
    raise FileNotFoundError(2, "No such file or directory", "nope.txt")


def foreign_invalid_argument() -> None:
    __emit_cpp__('throw std::invalid_argument("bad digits");')
    raise ValueError("bad digits")


def foreign_runtime_error() -> None:
    __emit_cpp__('throw std::runtime_error("native failure");')
    raise RuntimeError("native failure")


def foreign_non_std() -> None:
    __emit_cpp__('throw 42;')
    raise RuntimeError("unknown C++ exception")


def foreign_empty_optional() -> int:
    __emit_cpp__('std::optional<int64_t> none; return none.value();')
    raise LookupError("empty")


def foreign_caught_by_exception() -> int:
    try:
        return foreign_empty_optional()
    except Exception:
        return -1


def test_cpp_glue_foreign_exceptions() -> None:
    try:
        foreign_out_of_range([1])
        assert False
    except IndexError as e:
        assert str(e) in ("foreign index", "list index out of range")
    try:
        foreign_missing_file()
        assert False
    except FileNotFoundError as e:
        assert e.errno == 2
        assert e.filename == "nope.txt"
    try:
        foreign_invalid_argument()
        assert False
    except ValueError as e:
        assert str(e) == "bad digits"
    try:
        foreign_runtime_error()
        assert False
    except RuntimeError as e:
        assert str(e) == "native failure"
    try:
        foreign_non_std()
        assert False
    except RuntimeError as e:
        assert str(e) == "unknown C++ exception"
    assert foreign_caught_by_exception() == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_cpp_glue_class_body, test_cpp_glue_class_body.__name__)
    registry.add_test_method(test_cpp_glue_primitives, test_cpp_glue_primitives.__name__)
    registry.add_test_method(test_cpp_glue_cpp_only_include, test_cpp_glue_cpp_only_include.__name__)
    registry.add_test_method(test_cpp_glue_module_level_include, test_cpp_glue_module_level_include.__name__)
    registry.add_test_method(test_cpp_glue_noexcept_signatures, test_cpp_glue_noexcept_signatures.__name__)
    registry.add_test_method(test_cpp_glue_noexcept_callable_identity,
                             test_cpp_glue_noexcept_callable_identity.__name__)
    registry.add_test_method(test_cpp_glue_foreign_exceptions, test_cpp_glue_foreign_exceptions.__name__)
