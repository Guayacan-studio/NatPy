"""builtins.

NatPy's `builtins` module, implicitly imported into every other module's
top-level scope (docs/05-stdlib/builtins.md, S2.5 implicit-import synthesis). A module may
shadow any name declared here with its own top-level `def`/`class`/
assignment of the same name -- ordinary shadowing, no special rule needed.

"""
from __future__ import annotations

# `builtins` is the import-graph root: `collections.abc` (and through it
# `typing`) re-exports the collection ABCs *from here*, and every other
# module gets an implicit `from builtins import ...` (driver.cpp S2.5), so
# `builtins` itself must not import back from `typing`/`abc`/`collections`.
# It doesn't need to: `@abstractmethod` and `@final` are recognized on the
# decorator name alone (outline.cpp), `Callable[...]` resolves structurally
# in any type position (sema/types.cpp), and `cast` is a bare-name compiler
# intrinsic (checker.cpp) -- none needs an import.
#
# Names CPython does NOT put in `builtins` carry a leading underscore here
# (`_Sized`, `_Iterable`, `_Iterator`, `_Reversible`, `_Container`,
# `_Collection`, `_Sequence`, `_MutableSequence`, `_Mapping`, `_MutableMapping`, `_Set`, `_MutableSet`, `_Generator`,
# `_Property`, `_PathLike`, `_OrderedDict`, `_str_iterator`, ...) so that
# `from builtins import Sequence` etc. is an error under NatPy too, matching
# CPython. Each is re-exported under its real public name from the module
# CPython actually defines it in: `collections.abc` for the ABCs,
# `collections` for `OrderedDict`, `os` for `PathLike`. `_Property` /
# `_Generator` / the `_*_iterator` helpers are compiler-internal and not
# re-exported anywhere.
from dataclasses import dataclass

from natpy import __cpp_include__, __emit_cpp__, __instantiate__, __noexcept__, value_type


# <natpy_rt/os_error.h>: the subclass of `OSError` an errno names; <natpy_rt/unicode.h>: the case-mapping and character-property tables behind `str.upper` ... `str.isprintable`.
__cpp_include__("<natpy_rt/os_error.h>")
__cpp_include__("<natpy_rt/text_scan.h>")
__cpp_include__("<natpy_rt/unicode.h>")


class ArithmeticError(Exception):
    pass


class ZeroDivisionError(ArithmeticError):
    pass


class OverflowError(ArithmeticError):
    pass


class AttributeError(Exception):
    pass


class NameError(Exception):
    pass


class RuntimeError(Exception):
    pass


class NotImplementedError(RuntimeError):
    pass


class RecursionError(RuntimeError):
    pass


class StopIteration(Exception):
    pass


class SystemExit(Exception):
    """Raised by ``sys.exit()``. The generated ``main()`` catches it and
    uses ``.code`` as the process exit status
    (``src/codegen/emit_bootstrap.cpp``).

    Deviations from CPython: derives from ``Exception``, not
    ``BaseException`` (NatPy has no ``BaseException``), so a bare
    ``except Exception:`` catches it. ``.code`` is always an ``int`` here
    -- CPython additionally allows ``None`` (treated as 0) or a ``str``
    (printed to stderr, exit status 1)."""

    code: int

    def __init__(self, code: int = 0) -> None:
        super().__init__(code)
        self.code = code


class GeneratorExit(Exception):
    """What `except GeneratorExit [as e]:` / `except BaseException as e:` bind in a generator being
    closed (control-flow.md §3a). The close itself is a signal no `except Exception` handler sees;
    this object only stands for it inside such a clause, and raising it from there ends the close
    normally, as in CPython.

    Deviation from CPython: derives from ``Exception`` (NatPy has no ``BaseException`` class), so
    an explicit ``raise GeneratorExit()`` outside a close is caught by ``except Exception``."""

    pass


class ImportError(Exception):
    pass


class ModuleNotFoundError(ImportError):
    pass


class UnicodeError(ValueError):
    pass


class UnicodeDecodeError(UnicodeError):
    pass


class UnicodeEncodeError(UnicodeError):
    pass


class EOFError(Exception):
    pass


class BufferError(Exception):
    pass


class MemoryError(Exception):
    pass


class ReferenceError(Exception):
    pass


class SystemError(Exception):
    pass


class FloatingPointError(ArithmeticError):
    pass


class UnboundLocalError(NameError):
    pass


# `OSError` and the subclasses this stdlib's file and thread calls raise. The others of CPython's subtree
# (`BlockingIOError`, `ChildProcessError`, the `ConnectionError` family, `InterruptedError`, `ProcessLookupError`)
# are not provided (scope-triage.md): their error numbers give a plain `OSError`.
#
# `.errno` is a property over `_errno`: `errno` is an object-like macro once `<cerrno>` is included, so neither a
# field nor a parameter can carry that name in the generated C++.
class OSError(Exception):
    _errno: int | None = None
    strerror: str | None = None
    filename: str | None = None

    def __init__(self, err: int | str | None = None, strerror: str | None = None, filename: str | None = None) -> None:
        if strerror is not None:
            super().__init__(err, strerror)
            self.strerror = strerror
            self.filename = filename
            if err is not None:
                if not isinstance(err, str):
                    self._errno = err
        elif err is not None:
            super().__init__(err)

    @property
    def errno(self) -> int | None:
        return self._errno

    def __str__(self) -> str:
        if self.strerror is None:
            return super().__str__()
        if self.filename is not None:
            return f"[Errno {self._errno}] {self.strerror}: {self.filename!r}"
        return f"[Errno {self._errno}] {self.strerror}"


class FileNotFoundError(OSError):
    pass


class FileExistsError(OSError):
    pass


class PermissionError(OSError):
    pass


class IsADirectoryError(OSError):
    pass


class NotADirectoryError(OSError):
    pass


class TimeoutError(OSError):
    pass


# `OSError(err, strerror, ...)`, which builds the subclass `err` names: the compiler calls this for a construction of
# `OSError` itself with two or more arguments (exceptions.md §5).
def _new_os_error(err: int | None, strerror: str | None, filename: str | None = None) -> OSError:
    if err is None or strerror is None:
        return OSError(err, strerror, filename)
    name: str = __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_os_error_class_name(*err))")
    if name == "FileNotFoundError":
        return FileNotFoundError(err, strerror, filename)
    if name == "FileExistsError":
        return FileExistsError(err, strerror, filename)
    if name == "PermissionError":
        return PermissionError(err, strerror, filename)
    if name == "IsADirectoryError":
        return IsADirectoryError(err, strerror, filename)
    if name == "NotADirectoryError":
        return NotADirectoryError(err, strerror, filename)
    if name == "TimeoutError":
        return TimeoutError(err, strerror, filename)
    return OSError(err, strerror, filename)


class _Sized:
    @abstractmethod
    def __len__(self) -> int: ...


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Iterable[T]:
    """
    Ordinary PEP 695 syntax -- no variance marker of any kind. `T`'s
    covariance is *inferred* (docs/03-semantics/generic-variance.md) purely
    from how it's used in this class's own body, the same way real mypy
    infers variance for a class using the modern type-parameter syntax: `T`
    appears only in a method's return type (`__iter__` below, and
    `_Iterator[T]`'s own `__value__`), nested one level inside `_Iterator[T]`
    -- once `_Iterator`'s own `T` is independently inferred covariant, that
    nesting doesn't change the sign, so `_Iterable`'s `T` comes out covariant
    too. Never as a parameter, never as a mutable field -- if it were, the
    inference below would (correctly) land on invariant instead.
    """

    @abstractmethod
    def __iter__(self) -> _Iterator[T]:
        """
        ```python
        for v in iterable: ...
        ```

        ```cpp
        for (auto i = iterable.__iter__(); i.__next__(); ) {
            auto v = i.__value__();
            ...
        }
        ```
        """
        ...


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Iterator[T](_Iterable[T]):
    """
    Note that an iterator is also iterable (like in CPython). `T` infers
    covariant here too, for the same reason as `_Iterable[T]` above --
    `__iter__`'s own `_Iterator[T]` return is a self-reference, which never
    flips the sign being computed for it.
    """

    @abstractmethod
    def __iter__(self) -> _Iterator[T]:
        ...

    @abstractmethod
    def __value__(self) -> T:
        """
        This method is a deviation from Python's iterator protocol, which uses `next()` to get the next value.
        In NatPy, we separate the advancement of the iterator from the retrieval of the current value.
        """
        ...

    @abstractmethod
    def __next__(self) -> bool:
        """
        This method is a deviation from Python's iterator protocol, which uses `next()` to get the next value.
        In NatPy, we separate the advancement of the iterator from the retrieval of the current value.
        """
        ...


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Generator[T](_Iterator[T]):
    """
    The Python-visible, real `_Iterator[T]` implementation of a compiled
    generator function's result.

    It is a deviation from Python _Generator which it is a protocol, whereas here
    it is a concrete class.

    The raw storage (a moved-in `GeneratorImpl<T>` plus the STL-shaped
    `_Iterator` cursor `GeneratorImpl<T>::begin()` produces) and both method
    bodies are class-body/method-body `__emit_cpp__`
    (docs/04-compiler-internals/cpp-glue.md) -- driving a C++20 coroutine
    handle one step at a time has no ordinary-Python expression, so this is
    exactly the kind of "unavoidable operation" that doc reserves the
    primitive for.
    """

    __emit_cpp__("protected: NatPy::rt::GeneratorImpl<T> _impl;")
    __emit_cpp__("protected: typename NatPy::rt::GeneratorImpl<T>::Iterator _it;")
    __emit_cpp__("protected: bool _started = false;")

    __emit_cpp__("public: explicit _Generator(NatPy::rt::GeneratorImpl<T> impl) : _impl(std::move(impl)) {}")

    def __iter__(self) -> _Iterator[T]:
        return self

    def __next__(self) -> bool:
        __emit_cpp__("""
        if (!this->_started) {
            this->_it = this->_impl.begin();
            this->_started = true;
        } else if (this->_it != this->_impl.end()) {
            ++this->_it;
        }
        return this->_it != this->_impl.end();
        """)

    def __value__(self) -> T:
        return __emit_cpp__[T]("*this->_it")


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Container[T]:
    # `object`, as in CPython: membership may be asked of any value.
    @abstractmethod
    def __contains__(self, x: object) -> bool: ...


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Collection[T](_Sized, _Iterable[T], _Container[T]):
    pass


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Reversible[T](_Iterable[T]):
    @abstractmethod
    def __reversed__(self) -> _Iterator[T]: ...


# --- SupportsIndex -----------------------------------------------------------
# Declared here, ahead of `_Sequence[T]` below, rather than down near `list`/`dict` where the
# rest of the item-dunder machinery lives (its historical spot): `_Sequence[T]`'s own abstract
# `__getitem__` now takes a `slice` arm directly (unions.md §4), and a synthesized generic-
# variance view (emit_header.cpp's emit_variance_view, generic-variance.md §6) is emitted
# right after `_Sequence[T]`'s own definition -- eagerly instantiating every forwardable
# method, `slice`-arm included, for any concrete `_Sequence[T]` covariance conversion. A
# `@value_type` struct passed by value (unlike `_SupportsIndex`, a Reference-category
# interface a forward-declared `Ref<...>` handles fine) needs its COMPLETE type at that
# instantiation point, so `slice` must already be fully defined before `_Sequence[T]` is.

class _SupportsIndex:
    """`typing.SupportsIndex` (re-exported there): anything usable as an index / in
    `bin()`/`hex()`/`oct()` -- one `__index__(self) -> int` method. Declared here, not in
    `typing`, because `list`'s own item dunders take it."""

    @abstractmethod
    def __index__(self) -> int: ...


@value_type
@dataclass(frozen=True)
class slice:
    """The key a subscript `a[start:stop:step]` passes to `__getitem__`/`__setitem__`/
    `__delitem__` (collections.md §4): a plain value with three optional bounds, built by
    `slice(stop)`/`slice(start, stop[, step])` (compiler-dispatched on argument count, like
    `range`) or by slice syntax itself. Converts to the runtime's `Slice` so the native
    container `getitem`/`setitem`/`delitem` overloads accept it directly."""
    start: int | None
    stop: int | None
    step: int | None

    __emit_cpp__("""
    public: operator NatPy::rt::Slice() const { return NatPy::rt::Slice(start, stop, step); }
    """)

    def indices(self, length: int) -> tuple[int, int, int]:
        if length < 0:
            raise ValueError("length should not be negative")
        start: int = 0
        stop: int = 0
        step: int = 0
        __emit_cpp__("""
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(*this, length);
        start = r.start;
        stop = r.stop;
        step = r.step;
        """)
        return (start, stop, step)

    def __repr__(self) -> str:
        return "slice(" + repr(self.start) + ", " + repr(self.stop) + ", " + repr(self.step) + ")"


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _Sequence[T](_Reversible[T], _Collection[T]):
    # `int` is declared first so a plain int index binds it with zero boxing
    # and no virtual `__index__()` call; `SupportsIndex` (any other
    # `__index__`-supporting operand) and `slice` are ordinary overload
    # arms after it (unions.md's SupportsIndex section). Every `_Sequence`
    # implementer (str, list, tuple[T, ...], array.array, ...) must declare
    # the identical ordered set to stay a real override
    # (functions-and-calls.md §11).
    @overload
    @abstractmethod
    def __getitem__(self, index: int) -> T: ...
    @overload
    @abstractmethod
    def __getitem__(self, index: _SupportsIndex) -> T: ...
    @overload
    @abstractmethod
    def __getitem__(self, index: slice) -> _Sequence[T]: ...
    @abstractmethod
    def __getitem__(self, index: int | _SupportsIndex | slice) -> T | _Sequence[T]: ...

    # CPython's `Sequence.index`/`.count` mixins, over this sequence's own
    # `__getitem__`/`__len__`: an operand of any type (typeshed's `Any`), matched by
    # Python `==` (collections.md §6a). Generic, so a call keeps its argument's own
    # static type instead of boxing it -- and so `T` stays output-only here, which is
    # what makes `Sequence` covariant. A concrete sequence (`list`/`tuple`/`str`)
    # declares its own faster ones, hiding these.
    # The window (both bounds counted from the end when negative, clamped into
    # `[0, n]`, exactly as the slice `self[start:stop]` is) is computed inline via
    # `natpy_normalize_slice` rather than a module-level helper: non-generic module-level
    # functions are declared after the classes in the emitted header, so a class
    # *template* body cannot call one (same trap `list.index` avoids below).
    def index[U](self, value: U, start: int = 0, stop: int | None = None) -> int:
        n: int = self.__len__()
        found: int = __emit_cpp__[int]("""[&]() -> int64_t {
            NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(NatPy::rt::Slice(start, stop), n);
            int64_t hi = std::max(r.start, r.stop);
            for (int64_t i = r.start; i < hi; ++i) {
                if (NatPy::rt::natpy_py_eq(this->__getitem__(i), value)) return i;
            }
            return -1;
        }()""")
        if found < 0:
            raise ValueError("sequence.index(x): x not in sequence")
        return found

    def count[U](self, value: U) -> int:
        n: int = len(self)
        total: int = 0
        i: int = 0
        while i < n:
            if __emit_cpp__[bool]("NatPy::rt::natpy_py_eq(this->__getitem__(i), value)"):
                total = total + 1
            i = i + 1
        return total


class property:
    """Descriptor protocol base for the `@property` decorator: a property
    instance answers attribute access on an instance or a class through
    `__get__`/`__set__`/`__delete__`. Abstract so `Ref<property>` virtual
    dispatch is pure.
    """

    @abstractmethod
    def __get__(self, instance: object) -> object | None: ...
    @abstractmethod
    def __set__(self, instance: object, value: object) -> None: ...
    @abstractmethod
    def __delete__(self, instance: object) -> None: ...


class _Property[I, V, S](property):
    """Typed property descriptor: `I` is the owning instance type, `V` the
    value type the getter returns and `S` the value type the setter accepts
    (equal to `V` unless the property is asymmetric, e.g. a `T | None`
    getter over a `T` setter). `fget`/`fset`/`fdel` are plain callables
    supplied at construction (one `_Property` instance per property, no
    per-property subclass); the object-level descriptor protocol bridges
    into them via `typing.cast(type, value)`.
    """

    fget: Callable[[I], V]
    fset: Callable[[I, S], None]
    fdel: Callable[[I], None]

    def __init__(self, fget: Callable[[I], V], fset: Callable[[I, S], None], fdel: Callable[[I], None]) -> None:
        self.fget = fget
        self.fset = fset
        self.fdel = fdel

    def __get__(self, instance: object) -> object | None:
        return self.fget(cast(I, instance))

    def __set__(self, instance: object, value: object) -> None:
        self.fset(cast(I, instance), cast(S, value))

    def __delete__(self, instance: object) -> None:
        self.fdel(cast(I, instance))


class _PathLike:
    """The `os.PathLike` protocol (re-exported from `os` under that public
    name; not part of `builtins`' surface -- CPython has no `builtins.PathLike`).
    An object usable wherever a filesystem path is expected. `os.fspath` and
    every path-accepting `os` function take this interface; `str` and
    `os.DirEntry` implement it."""

    @abstractmethod
    def __fspath__(self) -> str: ...


# `value` as a `str` operand of a `str` method, else CPython's TypeError.
def _str_operand(value: object, message: str) -> str:
    if isinstance(value, str):
        return value
    raise TypeError(message + __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_type_name(value))"))


@final
class str(_Sequence[str], _PathLike):
    __emit_cpp__("""
    private: NatPy::rt::StringStorage _storage;

    // By value, so an rvalue caller moves its buffer in. There is
    // deliberately no `std::string_view` overload, which would make
    // `str("literal")` ambiguous; a view source materializes explicitly.
    public: explicit str(std::string utf8) : _storage(std::move(utf8)) {}
    public: explicit str(const NatPy::rt::Ref<NatPy::rt::StringStorage>& val) : _storage(*val) {}
    public: explicit str(const NatPy::rt::StringStorage& val) : _storage(val) {}
    public: explicit str(NatPy::rt::StringStorage&& val) : _storage(std::move(val)) {}
    // Compiler-emitted string-literal fast path (src/codegen/emit_source.cpp's
    // render_str_literal): `_storage(val)` resolves to
    // `StringStorage(StaticStr)`, which takes the codepoint count straight
    // from `val` instead of recomputing it by decoding the bytes.
    public: explicit str(NatPy::rt::StaticStr val) : _storage(val) {}

    public: std::string utf8() const { return _storage.utf8(); }
    public: std::string view() const { return _storage.utf8(); }
    public: const char* c_str() const noexcept { return _storage.c_str(); }

    public: std::string_view bytes() const noexcept { return _storage.bytes(); }
    public: size_t nbytes() const noexcept { return _storage.nbytes(); }

    public: size_t length() const noexcept { return _storage.length(); }
    public: size_t len() const noexcept { return _storage.length(); }

    public: NatPy::rt::Ref<str> getitem(int64_t index) const {
        return natpy_character(this->_storage.codepoint_at(index));
    }

    public: NatPy::rt::Ref<str> getitem(const NatPy::rt::Slice& slice) const {
        NatPy::rt::StringStorage piece = this->_storage.getitem_storage(slice);
        if (piece.nbytes() == 1) return natpy_character(piece.bytes());
        return NatPy::rt::natpy_make_ref<str>(std::move(piece));
    }

    // A string of one character, whose bytes are `bytes`. Those of one byte are shared (strings.md §5).
    public: static NatPy::rt::Ref<str> natpy_character(std::string_view bytes) {
        if (bytes.size() == 1) return _natpy_byte(static_cast<unsigned char>(bytes[0]));
        return NatPy::rt::natpy_make_ref<str>(NatPy::rt::StringStorage(std::string(bytes), 1));
    }

    // The cursor is a BYTE offset, not a codepoint index: advancing by the
    // current codepoint's encoded length keeps a full traversal O(n) total.
    // Addressing by codepoint index instead would make each step an O(index)
    // decode walk from the front, so `for ch in s` -- which codegen lowers to
    // this member begin()/end() pair (emit_source.cpp's is_str_iter path) --
    // would be O(n^2) on any string that is not pure ASCII.
    public: struct CharIterator {
        NatPy::rt::Ref<str> source;
        size_t byte_pos;
        CharIterator(NatPy::rt::Ref<str> s, size_t pos) : source(std::move(s)), byte_pos(pos) {}
        NatPy::rt::Ref<str> operator*() const {
            std::string_view b = source->bytes();
            size_t cp_len = NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(b[byte_pos]));
            return natpy_character(b.substr(byte_pos, cp_len));
        }
        CharIterator& operator++() {
            std::string_view b = source->bytes();
            byte_pos += NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(b[byte_pos]));
            return *this;
        }
        bool operator!=(const CharIterator& o) const { return byte_pos != o.byte_pos; }
        bool operator==(const CharIterator& o) const { return byte_pos == o.byte_pos; }
    };

    public: CharIterator begin() { return CharIterator(NatPy::rt::natpy_self_ref(this), 0); }
    public: CharIterator end() { return CharIterator(NatPy::rt::natpy_self_ref(this), this->_storage.nbytes()); }

    friend bool operator==(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) return bool(lhs) == bool(rhs);
        return lhs->_storage.equals(rhs->_storage);
    }

    friend bool operator==(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<NatPy::rt::StringStorage>& rhs) {
        if (!lhs || !rhs) return bool(lhs) == bool(rhs);
        return lhs->_storage.equals(*rhs);
    }

    friend bool operator==(const NatPy::rt::Ref<NatPy::rt::StringStorage>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) return bool(lhs) == bool(rhs);
        return rhs->_storage.equals(*lhs);
    }

    // Zero-allocation comparison against a string-literal byte view --
    // emitted by the compiler (emit_compare(), src/codegen/emit_source.cpp)
    // in place of materializing a fresh `str` for the literal operand.
    friend bool operator==(const NatPy::rt::Ref<str>& lhs, std::string_view rhs) {
        if (!lhs) return false;
        return lhs->_storage.equals(rhs);
    }

    friend bool operator==(std::string_view lhs, const NatPy::rt::Ref<str>& rhs) {
        return rhs == lhs;
    }

    friend std::strong_ordering operator<=>(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) return bool(lhs) <=> bool(rhs);
        return lhs->_storage.compare(rhs->_storage);
    }

    friend std::strong_ordering operator<=>(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<NatPy::rt::StringStorage>& rhs) {
        if (!lhs || !rhs) return bool(lhs) <=> bool(rhs);
        return lhs->_storage.compare(*rhs);
    }

    friend std::strong_ordering operator<=>(const NatPy::rt::Ref<NatPy::rt::StringStorage>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) return bool(lhs) <=> bool(rhs);
        return 0 <=> rhs->_storage.compare(*lhs);
    }

    friend std::strong_ordering operator<=>(const NatPy::rt::Ref<str>& lhs, std::string_view rhs) {
        if (!lhs) return std::strong_ordering::less;
        return lhs->_storage.compare(rhs);
    }

    friend std::strong_ordering operator<=>(std::string_view lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!rhs) return std::strong_ordering::greater;
        return 0 <=> rhs->_storage.compare(lhs);
    }

    friend NatPy::rt::Ref<str> operator+(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) NatPy::rt::natpy_throw_null_pointer_exception("binary op on None");
        return natpy_concat(lhs->_storage, rhs->_storage);
    }

    friend NatPy::rt::Ref<str> operator+(const NatPy::rt::Ref<str>& lhs, const NatPy::rt::Ref<NatPy::rt::StringStorage>& rhs) {
        if (!lhs || !rhs) NatPy::rt::natpy_throw_null_pointer_exception("binary op on None");
        return natpy_concat(lhs->_storage, *rhs);
    }

    friend NatPy::rt::Ref<str> operator+(const NatPy::rt::Ref<NatPy::rt::StringStorage>& lhs, const NatPy::rt::Ref<str>& rhs) {
        if (!lhs || !rhs) NatPy::rt::natpy_throw_null_pointer_exception("binary op on None");
        return natpy_concat(*lhs, rhs->_storage);
    }

    // One buffer of the exact size. Both operands know their codepoint count, so the result's is their sum: no
    // decode walk over the copy, which made a `s += piece` loop several times slower than the memcpy alone.
    static NatPy::rt::Ref<str> natpy_concat(const NatPy::rt::StringStorage& lhs, const NatPy::rt::StringStorage& rhs) {
        std::string result;
        result.reserve(lhs.nbytes() + rhs.nbytes());
        result += lhs.bytes();
        result += rhs.bytes();
        return NatPy::rt::natpy_make_ref<str>(NatPy::rt::StringStorage(std::move(result), lhs.length() + rhs.length()));
    }
    """)

    # A shared string of one byte `value`. Each thread takes them from one of a few tables, in turn: threads that share a
    # string write to its count, or to its collector state, and would wait for each other's cache lines. A table is made the
    # first time a thread needs it, and never destroyed, as a literal is not. Defined in this module's .cpp, so that a
    # process has the same tables however many images it has.
    @staticmethod
    @__noexcept__
    def _natpy_byte(value: int) -> str:
        __emit_cpp__("""
        static std::array<std::once_flag, 16> made;
        static constinit std::array<const std::vector<NatPy::rt::Ref<str>>*, 16> tables{};
        static constinit std::atomic<size_t> threads{0};
        static constinit thread_local const NatPy::rt::Ref<str>* mine = nullptr;
        if (mine == nullptr) [[unlikely]] {
            const size_t at = threads.fetch_add(1, std::memory_order_relaxed) % tables.size();
            std::call_once(made[at], [at] {
                auto* table = new std::vector<NatPy::rt::Ref<str>>();
                table->reserve(256);
                for (int c = 0; c < 256; ++c) {
                    NatPy::rt::StringStorage text(std::string(1, static_cast<char>(c)), 1);
                    table->push_back(NatPy::rt::natpy_make_ref<str>(std::move(text)));
                }
                tables[at] = table;
            });
            mine = tables[at]->data();
        }
        return mine[value];
        """)

    @__noexcept__
    def __len__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->_storage.length())")

    @__noexcept__
    def __bool__(self) -> bool:
        # CPython's str truthiness: any non-empty string is true, including
        # e.g. "False" -- this is plain length-based truthiness, not a
        # str->bool *parse* the way int(s)/float(s) parse their argument
        # (numeric.h's natpy_parse_int/natpy_parse_float).
        return __emit_cpp__[bool]("!this->_storage.bytes().empty()")

    @__noexcept__
    def __repr__(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_repr_escape_string(this->_storage.bytes()))")

    def __str__(self) -> str:
        return self

    def __fspath__(self) -> str:
        return self

    # `int` declared first (zero-overhead dispatch); see list's own three-arm
    # `__getitem__` for the rationale and the identical ordered set every
    # `_Sequence` implementer must declare. Ordinary `s[i]`/`s[a:b]` never
    # comes through here (emit_source.cpp's `is_str` native fast path does).
    @overload
    def __getitem__(self, index: int) -> str: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> str: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[str]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> str | _Sequence[str]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            return self[index]
        else:
            return self[index.__index__()]


    @__noexcept__
    def __add__(self, other: str) -> str:
        __emit_cpp__("""
        std::string result;
        result.reserve(this->_storage.nbytes() + other->_storage.nbytes());
        result += this->_storage.bytes();
        result += other->_storage.bytes();
        // Both operands know their codepoint count: the sum is the result's, no decode walk over the copy.
        return NatPy::rt::natpy_make_ref<str>(
            NatPy::rt::StringStorage(std::move(result), this->_storage.length() + other->_storage.length()));
        """)

    # CPython's `str * int` / `int * str` repetition (`__mul__`/`__rmul__`):
    # a NEW str holding this string's bytes repeated `n` times; n<=0 yields
    # the empty string, matching CPython's `str.__mul__` semantics.
    def __mul__(self, n: int) -> str:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.nbytes(), n, 1)") < 0:
            raise OverflowError("repeated string is too long")
        __emit_cpp__("""
        const std::string_view piece = this->_storage.bytes();
        const size_t times = n > 0 ? static_cast<size_t>(n) : 0;
        const size_t total = piece.size() * times;
        std::string result;
        char small[128];
        if (total == 0 || piece.size() == 1) {
            result.assign(total, total == 0 ? '\\0' : piece[0]);
        } else if (total <= sizeof(small)) {
            char* end = small;
            for (size_t i = 0; i < times; ++i) end = NatPy::rt::natpy_put_bytes(end, piece);
            result.assign(small, total);
        } else {
            result.resize(total);
            std::memcpy(result.data(), piece.data(), piece.size());
            NatPy::rt::natpy_fill_repeated(result.data(), piece.size(), total);
        }
        return NatPy::rt::natpy_make_ref<str>(
            NatPy::rt::StringStorage(std::move(result), this->_storage.length() * times));
        """)

    def __rmul__(self, n: int) -> str:
        return self.__mul__(n)

    @__noexcept__
    def __eq__(self, other: str) -> bool:
        return __emit_cpp__[bool]("this->_storage.equals(other->_storage)")

    @__noexcept__
    def __hash__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->_storage.hash())")

    @__noexcept__
    def __lt__(self, other: str) -> bool:
        return __emit_cpp__[bool]("this->_storage.compare(other->_storage) < 0")

    # `object`, as `Container.__contains__` requires; like CPython, only a `str`
    # operand is valid (the `in` operator itself rejects others statically).
    def __contains__(self, key: object) -> bool:
        sub: str = _str_operand(key, "'in <string>' requires string as left operand, not ")
        return __emit_cpp__[bool]("this->_storage.contains(sub->_storage)")

    # `x in s` (operators-dunders.md §5b), whatever `x`'s static type.
    __emit_cpp__("""
    public: template <typename X> bool natpy_contains(const X& x) {
        if constexpr (std::is_same_v<X, NatPy::rt::Ref<str>>) {
            return this->_storage.contains(x->_storage);
        } else {
            return this->__contains__(NatPy::rt::natpy_as_object(x).unwrap());
        }
    }
    """)

    # --- Substring search: over the UTF-8 bytes, whose matches are the codepoints' own ------------------

    __emit_cpp__("""
    // The bytes of `[start, stop)`, Python's slice rules applied, and the codepoint index they start at; an empty
    // optional when `start` is past the end or past `stop`.
    private: struct Window {
        std::string_view text;
        size_t first;
        bool valid;
    };
    private: Window natpy_window(int64_t start, std::optional<int64_t> stop) const {
        const int64_t n = static_cast<int64_t>(this->_storage.length());
        auto clamp = [n](int64_t i) { return i < 0 ? (i + n < 0 ? int64_t{0} : i + n) : i; };
        const int64_t from = clamp(start);
        const int64_t to = std::min(n, stop.has_value() ? clamp(*stop) : n);
        if (from > to) return {{}, 0, false};
        const size_t begin = this->_storage.byte_offset(static_cast<size_t>(from));
        const size_t end = this->_storage.byte_offset(static_cast<size_t>(to));
        return {this->_storage.bytes().substr(begin, end - begin), static_cast<size_t>(from), true};
    }
    private: int64_t natpy_codepoint_index(const Window& w, size_t hit) const {
        if (hit == std::string_view::npos) return -1;
        const size_t skipped = this->_storage.is_ascii() ? hit : NatPy::rt::utf8_codepoint_count(w.text.substr(0, hit));
        return static_cast<int64_t>(w.first + skipped);
    }

    // `piece`, a view of this string's bytes, as a string: this one itself when it is all of it, as in CPython.
    public: NatPy::rt::Ref<str> natpy_piece(std::string_view piece) {
        if (piece.size() == this->_storage.nbytes()) return NatPy::rt::natpy_self_ref(this);
        if (piece.size() == 1) return natpy_character(piece);
        const size_t points = this->_storage.is_ascii() ? piece.size() : NatPy::rt::utf8_codepoint_count(piece);
        return NatPy::rt::natpy_make_ref<str>(NatPy::rt::StringStorage(std::string(piece), points));
    }
    """)

    @__noexcept__
    def find(self, value: str, start: int = 0, stop: int | None = None) -> int:
        __emit_cpp__("""
        const Window w = this->natpy_window(start, stop);
        return w.valid ? this->natpy_codepoint_index(w, w.text.find(value->bytes())) : -1;
        """)

    @__noexcept__
    def rfind(self, value: str, start: int = 0, stop: int | None = None) -> int:
        __emit_cpp__("""
        const Window w = this->natpy_window(start, stop);
        return w.valid ? this->natpy_codepoint_index(w, w.text.rfind(value->bytes())) : -1;
        """)

    def index(self, value: str, start: int = 0, stop: int | None = None) -> int:
        result: int = self.find(value, start, stop)
        if result == -1:
            raise ValueError("substring not found")
        return result

    def rindex(self, value: str, start: int = 0, stop: int | None = None) -> int:
        result: int = self.rfind(value, start, stop)
        if result == -1:
            raise ValueError("substring not found")
        return result

    @__noexcept__
    def count(self, value: str, start: int = 0, stop: int | None = None) -> int:
        __emit_cpp__("""
        const bool whole = start == 0 && !stop.has_value();
        const Window w = whole ? Window{this->bytes(), 0, true} : this->natpy_window(start, stop);
        if (!w.valid) return 0;
        const std::string_view text = w.text;
        const std::string_view sub = value->bytes();
        if (sub.empty()) return static_cast<int64_t>(NatPy::rt::utf8_codepoint_count(text)) + 1;
        int64_t total = 0;
        for (size_t at = text.find(sub); at != std::string_view::npos; at = text.find(sub, at + sub.size())) ++total;
        return total;
        """)

    def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
        return _encode_str(self, encoding, errors)

    @__noexcept__
    def _tailmatch(self, affix: str, start: int, stop: int | None, at_end: bool) -> bool:
        __emit_cpp__("""
        const bool whole = start == 0 && !stop.has_value();
        const Window w = whole ? Window{this->bytes(), 0, true} : this->natpy_window(start, stop);
        return w.valid && (at_end ? w.text.ends_with(affix->bytes()) : w.text.starts_with(affix->bytes()));
        """)

    def startswith(self, prefix: str | tuple[str, ...], start: int = 0, stop: int | None = None) -> bool:
        if isinstance(prefix, str):
            return self._tailmatch(prefix, start, stop, False)
        else:
            for candidate in prefix:
                if self._tailmatch(candidate, start, stop, False):
                    return True
            return False

    def endswith(self, suffix: str | tuple[str, ...], start: int = 0, stop: int | None = None) -> bool:
        if isinstance(suffix, str):
            return self._tailmatch(suffix, start, stop, True)
        else:
            for candidate in suffix:
                if self._tailmatch(candidate, start, stop, True):
                    return True
            return False

    # --- Case conversion: full Unicode case mapping (CPython's: `ß`.upper() is "SS", the Greek final sigma,
    # titlecase digraphs), natively over the tables of <natpy_rt/unicode.h> ---------------------------------

    @__noexcept__
    def upper(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::upper(this->bytes()))")

    @__noexcept__
    def lower(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::lower(this->bytes()))")

    @__noexcept__
    def swapcase(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::swapcase(this->bytes()))")

    @__noexcept__
    def casefold(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::casefold(this->bytes()))")

    @__noexcept__
    def capitalize(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::capitalize(this->bytes()))")

    @__noexcept__
    def title(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::unicode::title(this->bytes()))")

    # --- Classification methods: the Unicode character database's properties (CPython's `str.is*`), natively
    # over the tables of <natpy_rt/unicode.h> ------------------------------------------------------------

    @__noexcept__
    def isspace(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isspace(this->bytes())")

    @__noexcept__
    def isdigit(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isdigit(this->bytes())")

    @__noexcept__
    def isnumeric(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isnumeric(this->bytes())")

    @__noexcept__
    def isdecimal(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isdecimal(this->bytes())")

    @__noexcept__
    def isalpha(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isalpha(this->bytes())")

    @__noexcept__
    def isalnum(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isalnum(this->bytes())")

    @__noexcept__
    def isupper(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isupper(this->bytes())")

    @__noexcept__
    def islower(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_islower(this->bytes())")

    @__noexcept__
    def istitle(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_istitle(this->bytes())")

    @__noexcept__
    def isascii(self) -> bool:
        return __emit_cpp__[bool]("this->_storage.is_ascii()")

    @__noexcept__
    def isprintable(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isprintable(this->bytes())")

    @__noexcept__
    def isidentifier(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::unicode::str_isidentifier(this->bytes())")

    # --- Prefix/suffix removal, replacement -------------------------------

    def removeprefix(self, prefix: str) -> str:
        if self.startswith(prefix):
            # Slice bounds must be a bare local name or arithmetic over one
            # -- a `len(...)` call inline in the subscript isn't a shape
            # render_raw_simple_expr (emit_source.cpp) resolves, so bind it
            # to a name first.
            m: int = len(prefix)
            return self[m:]
        return self

    def removesuffix(self, suffix: str) -> str:
        if self.endswith(suffix):
            n: int = len(self)
            m: int = len(suffix)
            return self[0:n - m]
        return self

    # The pieces go into a list joined once: `result = result + piece` copied the whole accumulated string for every
    # piece, quadratic in the length of the text.
    def replace(self, old: str, new_value: str, count: int = -1) -> str:
        n: int = len(self)
        m: int = len(old)
        parts: list[str] = []
        done: int = 0
        if m == 0:
            # CPython inserts `new_value` between every codepoint (and at
            # both ends): "abc".replace("", "-") == "-a-b-c-".
            limit: int = count if count >= 0 else n + 1
            if limit == 0:
                return self
            parts.append(new_value)
            done = 1
            for ch in self:
                parts.append(ch)
                if done < limit:
                    parts.append(new_value)
                    done += 1
            return "".join(parts)
        __emit_cpp__("""
        const std::string_view text = this->bytes();
        const std::string_view from = old->bytes();
        const std::string_view to = new_value->bytes();
        std::string out;
        size_t start = 0;
        size_t hits = 0;
        while (count < 0 || static_cast<int64_t>(hits) < count) {
            const size_t hit = text.find(from, start);
            if (hit == std::string_view::npos) break;
            if (hits++ == 0) out.reserve(text.size());
            out.append(text, start, hit - start);
            out.append(to);
            start = hit + from.size();
        }
        if (hits == 0) return NatPy::rt::natpy_self_ref(this);
        out.append(text, start, std::string_view::npos);
        const size_t points = this->_storage.length() - hits * old->_storage.length() + hits * new_value->_storage.length();
        return NatPy::rt::natpy_make_ref<str>(NatPy::rt::StringStorage(std::move(out), points));
        """)

    def format(self, *args: object, **kwargs: object) -> str:
        # Non-literal templates only; a literal one is lowered at compile time (strings.md §8).
        # state = [next auto index, numbering mode 0 unset / 1 auto / 2 manual].
        state: list[int] = [0, 0]
        return self._format_render(args, kwargs, state, 2)

    def _format_render(self, args: list[object], kwargs: dict[str, object], state: list[int], depth: int) -> str:
        if depth <= 0:
            raise ValueError("Max string recursion exceeded")
        parts: list[str] = []
        n: int = len(self)
        i: int = 0
        while i < n:
            ch: str = self[i:i + 1]
            if ch == "}":
                if i + 1 < n and self[i + 1:i + 2] == "}":
                    parts.append("}")
                    i += 2
                    continue
                raise ValueError("Single '}' encountered in format string")
            if ch != "{":
                parts.append(ch)
                i += 1
                continue
            if i + 1 < n and self[i + 1:i + 2] == "{":
                parts.append("{")
                i += 2
                continue
            if i + 1 >= n:
                raise ValueError("Single '{' encountered in format string")
            # Field name: up to '}', ':' or '!' -- a `[key]` may contain any of them.
            j: int = i + 1
            term: str = ""
            while j < n:
                d: str = self[j:j + 1]
                j += 1
                if d == "{":
                    raise ValueError("unexpected '{' in field name")
                if d == "[":
                    while j < n and self[j:j + 1] != "]":
                        j += 1
                    continue
                if d == "}" or d == ":" or d == "!":
                    term = d
                    break
            if term == "":
                raise ValueError("expected '}' before end of string")
            name_end: int = j - 1
            field: str = self[i + 1:name_end]
            conversion: str = ""
            if term == "!":
                if j >= n:
                    raise ValueError("end of string while looking for conversion specifier")
                conversion = self[j:j + 1]
                j += 1
                term = ":"
                if j < n:
                    term = self[j:j + 1]
                    j += 1
                    if term != "}" and term != ":":
                        raise ValueError("expected ':' after conversion specifier")
                else:
                    raise ValueError("unmatched '{' in format spec")
            spec: str = ""
            if term == ":":
                spec_start: int = j
                count: int = 1
                while j < n and count > 0:
                    d2: str = self[j:j + 1]
                    j += 1
                    if d2 == "{":
                        count += 1
                    elif d2 == "}":
                        count -= 1
                if count != 0:
                    raise ValueError("unmatched '{' in format spec")
                spec_end: int = j - 1
                spec = self[spec_start:spec_end]
            value: object = self._format_lookup(field, args, kwargs, state)
            if conversion == "r":
                value = repr(value)
            elif conversion == "s":
                value = str(value)
            elif conversion == "a":
                value = ascii(value)
            elif conversion != "":
                raise ValueError("Unknown conversion specifier " + conversion)
            if "{" in spec:
                spec = spec._format_render(args, kwargs, state, depth - 1)
            parts.append(__emit_cpp__[str]("NatPy::rt::natpy_format(value, spec->bytes())"))
            i = j
        return "".join(parts)

    def _format_lookup(self, field: str, args: list[object], kwargs: dict[str, object], state: list[int]) -> object:
        m: int = len(field)
        k: int = 0
        while k < m and field[k:k + 1] != "." and field[k:k + 1] != "[":
            k += 1
        if k < m:
            raise NotImplementedError(
                "attribute/index access in a str.format() field needs a literal format string")
        if m == 0:
            if state[1] == 2:
                raise ValueError("cannot switch from manual field specification to automatic field numbering")
            state[1] = 1
            auto_index: int = state[0]
            state[0] = auto_index + 1
            if auto_index >= len(args):
                raise IndexError("Replacement index " + str(auto_index) + " out of range for positional args tuple")
            return args[auto_index]
        if field.isdigit():
            if state[1] == 1:
                raise ValueError("cannot switch from automatic field numbering to manual field specification")
            state[1] = 2
            index: int = int(field)
            if index >= len(args):
                raise IndexError("Replacement index " + field + " out of range for positional args tuple")
            return args[index]
        # `kwargs[field]` (not `.get()`): non-optional, and already raises KeyError.
        return kwargs[field]

    # --- Padding / justification ------------------------------------------

    @staticmethod
    def _check_fill(fillchar: str) -> None:
        if len(fillchar) != 1:
            raise TypeError("The fill character must be exactly one character long")

    def ljust(self, width: int, fillchar: str = " ") -> str:
        str._check_fill(fillchar)
        n: int = len(self)
        if n >= width:
            return self
        return self[:] + fillchar * (width - n)

    def rjust(self, width: int, fillchar: str = " ") -> str:
        str._check_fill(fillchar)
        n: int = len(self)
        if n >= width:
            return self
        return fillchar * (width - n) + self[:]

    def center(self, width: int, fillchar: str = " ") -> str:
        str._check_fill(fillchar)
        n: int = len(self)
        if n >= width:
            return self
        # CPython's pad split: the odd fill goes left only when both the padding and the width are odd.
        total_pad: int = width - n
        left: int = total_pad // 2 + (total_pad & width & 1)
        right: int = total_pad - left
        return fillchar * left + self[:] + fillchar * right

    def zfill(self, width: int) -> str:
        n: int = len(self)
        if n >= width:
            return self
        sign: str = ""
        rest: str = self
        if n > 0 and (self[0:1] == "+" or self[0:1] == "-"):
            sign = self[0:1]
            rest = self[1:]
        return sign + "0" * (width - n) + rest

    def expandtabs(self, tabsize: int = 8) -> str:
        parts: list[str] = []
        col: int = 0
        for ch in self:
            if ch == "\t":
                if tabsize > 0:
                    spaces: int = tabsize - (col % tabsize)
                    parts.append(" " * spaces)
                    col += spaces
            elif ch == "\n" or ch == "\r":
                parts.append(ch)
                col = 0
            else:
                parts.append(ch)
                col += 1
        return "".join(parts)

    # --- Stripping ----------------------------------------------------------

    @__noexcept__
    def lstrip(self, chars: str | None = None) -> str:
        return __emit_cpp__[str]("this->natpy_piece(NatPy::rt::text::stripped(this->bytes(), chars, true, false))")

    @__noexcept__
    def rstrip(self, chars: str | None = None) -> str:
        return __emit_cpp__[str]("this->natpy_piece(NatPy::rt::text::stripped(this->bytes(), chars, false, true))")

    @__noexcept__
    def strip(self, chars: str | None = None) -> str:
        return __emit_cpp__[str]("this->natpy_piece(NatPy::rt::text::stripped(this->bytes(), chars, true, true))")

    # --- Splitting / joining / partitioning --------------------------------

    # Linear in the output: a list or tuple is read in place, any other iterable is taken into a list first, and the
    # items are measured, then copied into one buffer of the exact size.
    def join(self, parts: _Iterable[str]) -> str:
        if isinstance(parts, list[str]):
            given_list: list[str] = parts
            return __emit_cpp__[str]("this->natpy_join_items(*given_list)")
        if isinstance(parts, _VarTuple[str]):
            given_tuple: _VarTuple[str] = parts
            return __emit_cpp__[str]("this->natpy_join_items(*given_tuple)")
        items: list[str] = []
        for part in parts:
            items.append(part)
        return __emit_cpp__[str]("this->natpy_join_items(*items)")

    __emit_cpp__("""
    // `Items` is a `list[str]` or `tuple[str, ...]`; a single item is the result itself, as in CPython.
    public: template <typename Items>
    NatPy::rt::Ref<str> natpy_join_items(const Items& items) const {
        const size_t count = items.len();
        if (count == 1) return *items.begin();
        const std::string_view sep = this->_storage.bytes();
        std::string out;
        size_t points = 0;
        if (count != 0) {
            size_t total = sep.size() * (count - 1);
            points = this->_storage.length() * (count - 1);
            for (const auto& item : items) {
                total += item->_storage.nbytes();
                points += item->_storage.length();
            }
            out.resize(total);
            char* to = out.data();
            bool first = true;
            for (const auto& item : items) {
                if (!first) to = NatPy::rt::natpy_put_bytes(to, sep);
                first = false;
                to = NatPy::rt::natpy_put_bytes(to, item->_storage.bytes());
            }
        }
        return NatPy::rt::natpy_make_ref<str>(NatPy::rt::StringStorage(std::move(out), points));
    }
    """)

    def partition(self, sep: str) -> tuple[str, str, str]:
        if not sep:
            raise ValueError("empty separator")
        idx: int = self.find(sep)
        if idx == -1:
            # `self[:]` (a fresh slice), not bare `self` -- `self` used as a
            # first-class tuple element doesn't carry the return-type
            # context that lets bare `self`/`cls` adopt into `Ref<str>`
            # (see emit_source.cpp's emit_name comment on that mechanism).
            return self[:], "", ""
        m: int = len(sep)
        return self[0:idx], sep, self[idx + m:]

    def rpartition(self, sep: str) -> tuple[str, str, str]:
        if not sep:
            raise ValueError("empty separator")
        idx: int = self.rfind(sep)
        if idx == -1:
            return "", "", self[:]
        m: int = len(sep)
        return self[0:idx], sep, self[idx + m:]

    def split(self, sep: str | None = None, maxsplit: int = -1) -> list[str]:
        result: list[str] = []
        if sep is None:
            __emit_cpp__("""
            NatPy::rt::text::split_spaces(this->bytes(), maxsplit, [&](std::string_view piece) {
                result->append(this->natpy_piece(piece));
            });
            """)
            return result
        by: str = sep
        if len(by) == 0:
            raise ValueError("empty separator")
        __emit_cpp__("""
        result->natpy_reserve(NatPy::rt::text::pieces_hint(this->bytes(), by->bytes(), maxsplit));
        NatPy::rt::text::split_on(this->bytes(), by->bytes(), maxsplit, [&](std::string_view piece) {
            result->append(this->natpy_piece(piece));
        });
        """)
        return result

    def rsplit(self, sep: str | None = None, maxsplit: int = -1) -> list[str]:
        if sep is None and maxsplit < 0:
            return self.split()
        result: list[str] = []
        if sep is None:
            __emit_cpp__("""
            NatPy::rt::text::rsplit_spaces(this->bytes(), maxsplit, [&](std::string_view piece) {
                result->append(this->natpy_piece(piece));
            });
            """)
            return result
        by: str = sep
        if len(by) == 0:
            raise ValueError("empty separator")
        __emit_cpp__("""
        const int64_t limit = maxsplit < 0 ? std::numeric_limits<int64_t>::max() : maxsplit;
        NatPy::rt::text::rsplit_on(this->bytes(), by->bytes(), limit, [&](std::string_view piece) {
            result->append(this->natpy_piece(piece));
        });
        """)
        return result

    def splitlines(self, keepends: bool = False) -> list[str]:
        result: list[str] = []
        __emit_cpp__("""
        NatPy::rt::text::split_lines(this->bytes(), keepends, [&](std::string_view piece) {
            result->append(this->natpy_piece(piece));
        });
        """)
        return result

    @__noexcept__
    def __iter__(self) -> _Iterator[str]:
        return __emit_cpp__[_Iterator[str]]("NatPy::rt::natpy_make_ref<_str_iterator>(NatPy::rt::natpy_self_ref(this))")

    @__noexcept__
    def __reversed__(self) -> _Iterator[str]:
        return __emit_cpp__[_Iterator[str]]("NatPy::rt::natpy_make_ref<_str_reverse_iterator>(NatPy::rt::natpy_self_ref(this))")


class _str_iterator(_Iterator[str]):
    # A byte cursor, not a codepoint index: `str`'s backing is UTF-8, so
    # advancing by a fixed step of 1 would walk bytes instead of codepoints.
    # `_byte_pos` sits on the current codepoint's first byte once iteration
    # has started; `-1` means "not started yet" (mirrors the old codepoint
    # index's `-1` sentinel).
    _byte_pos: int
    _source: str

    __emit_cpp__("public: explicit _str_iterator(NatPy::rt::Ref<str> source) : _source(std::move(source)), _byte_pos(-1) {}")

    def __iter__(self) -> _Iterator[str]:
        return self

    def __next__(self) -> bool:
        __emit_cpp__("""
        std::string_view bytes = this->_source->bytes();
        if (this->_byte_pos < 0) {
            this->_byte_pos = 0;
        } else {
            this->_byte_pos += static_cast<int64_t>(
                NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(bytes[this->_byte_pos])));
        }
        return this->_byte_pos < static_cast<int64_t>(bytes.size());
        """)

    def __value__(self) -> str:
        __emit_cpp__("""
        std::string_view bytes = this->_source->bytes();
        size_t cp_len = NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(bytes[this->_byte_pos]));
        return str::natpy_character(bytes.substr(static_cast<size_t>(this->_byte_pos), cp_len));
        """)


class _str_reverse_iterator(_Iterator[str]):
    # Walks codepoint boundaries back-to-front. `_start`/`_end` bracket the
    # current codepoint's byte range; both begin at `nbytes()` (one past the
    # last byte, no codepoint selected yet). Each step slides `_start`
    # backward over UTF-8 continuation bytes (`10xxxxxx`, i.e. top two bits
    # `0x80`) until it lands on a lead byte -- the standard backward-scan
    # UTF-8 technique, O(1) amortized per codepoint since each byte is
    # visited at most once across the whole walk, same total cost as the
    # forward _str_iterator above.
    # Declared before `_start`/`_end` so C++'s declaration-order field
    # initialization (not the initializer-list order below) constructs
    # `_source` first -- the constructor reads `_source` to seed the other
    # two.
    _source: str
    _start: int
    _end: int

    __emit_cpp__("""
    public: explicit _str_reverse_iterator(NatPy::rt::Ref<str> source)
        : _source(std::move(source)),
          _start(static_cast<int64_t>(this->_source->bytes().size())),
          _end(static_cast<int64_t>(this->_source->bytes().size())) {}
    """)

    def __iter__(self) -> _Iterator[str]:
        return self

    def __next__(self) -> bool:
        __emit_cpp__("""
        if (this->_start <= 0) return false;
        std::string_view bytes = this->_source->bytes();
        int64_t new_start = this->_start - 1;
        while (new_start > 0 &&
               (static_cast<unsigned char>(bytes[static_cast<size_t>(new_start)]) & 0xC0) == 0x80) {
            new_start -= 1;
        }
        this->_end = this->_start;
        this->_start = new_start;
        return true;
        """)

    def __value__(self) -> str:
        __emit_cpp__("""
        std::string_view bytes = this->_source->bytes();
        size_t start = static_cast<size_t>(this->_start);
        size_t len = static_cast<size_t>(this->_end - this->_start);
        return str::natpy_character(bytes.substr(start, len));
        """)


class _Set[T](_Collection[T]):
    """CPython's `collections.abc.Set` (`typing.AbstractSet`): the read-only set surface that `set`,
    `frozenset` and the views of a mapping's keys and items implement."""

    pass


class _SetView[T](_Set[T]):
    """The set algebra of `d.keys()` and `d.items()`: each result is a `set`. The methods are
    `@final` so that C++ compiles, for each type of item, only those a program calls."""

    @final
    def __and__(self, other: _Iterable[T]) -> set[T]:
        return set[T](self).intersection(other)

    @final
    def __or__(self, other: _Iterable[T]) -> set[T]:
        return set[T](self).union(other)

    @final
    def __sub__(self, other: _Iterable[T]) -> set[T]:
        return set[T](self).difference(other)

    @final
    def __xor__(self, other: _Iterable[T]) -> set[T]:
        return set[T](self).symmetric_difference(other)

    @final
    def isdisjoint(self, other: _Iterable[T]) -> bool:
        return set[T](self).isdisjoint(other)

    @final
    def __le__(self, other: _Set[T]) -> bool:
        return self.__len__() <= other.__len__() and set[T](self).issubset(other)

    @final
    def __lt__(self, other: _Set[T]) -> bool:
        return self.__len__() < other.__len__() and set[T](self).issubset(other)

    @final
    def __ge__(self, other: _Set[T]) -> bool:
        return self.__len__() >= other.__len__() and set[T](self).issuperset(other)

    @final
    def __gt__(self, other: _Set[T]) -> bool:
        return self.__len__() > other.__len__() and set[T](self).issuperset(other)


class _Mapping[K, V](_Collection[K]):
    @abstractmethod
    def __getitem__(self, key: K) -> V: ...

    # `@final`: a real, two-argument `get` matching every existing `dict`/`_OrderedDict` caller,
    # not typeshed's own `@overload`-pair shape (NatPy cannot reproduce that -- functions-and-
    # calls.md §11 disallows `@overload` on a method with its own bracketed type parameters, and
    # separately a method's own type parameter can never be virtual in C++ at all, generics.md
    # §2 -- so a second, `default`-typed stub could never be this class's polymorphically-
    # dispatched member in the first place). Marking it `@final` instead keeps `V` covariant: a
    # `@final` method is never reachable through a subclass override (check_final_inheritance
    # enforces this at check time) or through a synthesized variance view's own forwarding
    # override (emit_header.cpp's view_forwardable_method / variance.h's is_virtual_for_variance
    # both skip it), so it is simply inherited from `_Mapping[K, V]` at the view's own *target*
    # instantiation and reaches the wrapped object only through `self`'s other, genuinely virtual
    # (and therefore variance-checked) members -- `default_value: V | None` is an ordinary
    # occurrence of `V` here, but since this method never constrains inference at all (§3/§6's own
    # rule for a non-virtual member), it places no soundness requirement on `V`'s inferred
    # variance. `dict`/`_OrderedDict` no longer declare their own `get` (`@final` forbids
    # overriding it) -- they inherit this one, dispatching back into their own `__contains__`/
    # `__getitem__` overrides through ordinary virtual calls. generic-variance.md's "Mixed-
    # variance contracts" section has the full worked rationale, including the C#-contrast
    # argument for why a non-virtual member's own signature is exempt from variance evidence.
    @final
    def get(self, key: K, default_value: V | None = None) -> V | None:
        if not self._natpy_has(key):
            return default_value
        try:
            return self[key]
        except KeyError:
            return default_value

    # Asks `__getitem__`, which may know keys iterating does not give (a case-insensitive mapping).
    def __contains__(self, key: object) -> bool:
        __emit_cpp__("const std::optional<K> own_key = NatPy::rt::natpy_lookup_key<K>(key);")
        if not __emit_cpp__[bool]("own_key.has_value()"):
            return False
        try:
            __emit_cpp__("(void)this->__getitem__(*own_key);")
            return True
        except KeyError:
            return False

    # False where `self[key]` is known to raise `KeyError`: a missing key then costs `get` no exception.
    def _natpy_has(self, key: K) -> bool:
        return True

    # What a subclass written in Python compares by, as CPython's `Mapping` does; `dict` and `OrderedDict` have their own.
    __emit_cpp__("""
    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) {
        for (auto it = this->__iter__(); it->__next__();) {
            const K key = it->__value__();
            NatPy::rt::natpy_put_item(sink, key);
            NatPy::rt::natpy_put_item(sink, this->__getitem__(key));
        }
        return NatPy::rt::NatpyItems::OtherMapping;
    }
    """)

    # `Iterable`, which the views and an iterator that an override returns both are.
    def keys(self) -> _Iterable[K]:
        return _mapping_keys(self)

    def items(self) -> _Iterable[tuple[K, V]]:
        return _mapping_items(self)

    def values(self) -> _Iterable[V]:
        return _mapping_values(self)


class _KeysView[K](_SetView[K]):
    """CPython's `collections.abc.KeysView`: what `keys()` of a mapping gives, live and set-like."""

    pass


class _ItemsView[K, V](_SetView[tuple[K, V]]):
    pass


class _ValuesView[V](_Collection[V]):
    pass


# The views of any mapping, over its `__iter__` and `__getitem__`; `dict` has faster ones.
class _mapping_keys[K, V](_KeysView[K]):
    _of: _Mapping[K, V]

    def __init__(self, of: _Mapping[K, V]) -> None:
        self._of = of

    def __iter__(self) -> _Iterator[K]:
        return self._of.__iter__()

    def __len__(self) -> int:
        return self._of.__len__()

    def __contains__(self, key: object) -> bool:
        return self._of.__contains__(key)

    def __repr__(self) -> str:
        return "KeysView(" + repr(self._of) + ")"


class _mapping_items[K, V](_ItemsView[K, V]):
    _of: _Mapping[K, V]

    def __init__(self, of: _Mapping[K, V]) -> None:
        self._of = of

    def __iter__(self) -> _Iterator[tuple[K, V]]:
        for key in self._of:
            yield (key, self._of[key])

    def __len__(self) -> int:
        return self._of.__len__()

    def __contains__(self, item: object) -> bool:
        return any(item == entry for entry in self)

    def __repr__(self) -> str:
        return "ItemsView(" + repr(self._of) + ")"


class _mapping_values[K, V](_ValuesView[V]):
    _of: _Mapping[K, V]

    def __init__(self, of: _Mapping[K, V]) -> None:
        self._of = of

    def __iter__(self) -> _Iterator[V]:
        for key in self._of:
            yield self._of[key]

    def __len__(self) -> int:
        return self._of.__len__()

    def __contains__(self, value: object) -> bool:
        return any(value == v for v in self)

    def __repr__(self) -> str:
        return "ValuesView(" + repr(self._of) + ")"


class _MutableMapping[K, V](_Mapping[K, V]):
    """CPython's `collections.abc.MutableMapping`: a `_Mapping` whose items can be set and deleted.
    `V` is a `__setitem__` parameter here, so it is invariant (a `_Mapping`'s is covariant). The
    mixins are written over the abstract methods, as CPython's are; `dict`/`OrderedDict` declare
    faster ones of their own."""

    @abstractmethod
    def __setitem__(self, key: K, value: V) -> None: ...

    @abstractmethod
    def __delitem__(self, key: K) -> None: ...

    def pop(self, key: K, default_value: V | None = None) -> V | None:
        try:
            value: V = self[key]
        except KeyError:
            return default_value
        del self[key]
        return value

    def _natpy_pop_required(self, key: K) -> V:
        """`pop(key)` with no default: the call site's own arity picks this over `pop` (checker.cpp), so a
        missing key raises `KeyError` as CPython's does."""
        value: V = self[key]
        del self[key]
        return value

    def setdefault(self, key: K, default: V) -> V:
        try:
            return self[key]
        except KeyError:
            self[key] = default
            return default

    def clear(self) -> None:
        keys: list[K] = []
        for key in self:
            keys.append(key)
        for key in keys:
            del self[key]

    # `dict.update`'s argument shapes (see there), stored through this mapping's own `__setitem__`.
    def update[M = object](self, other: M | None = None, /, **kwargs: V) -> None:
        __emit_cpp__("""
        NatPy::rt::natpy_for_each_update_pair<K, V>(other, [&](const K& k, const V& v) { this->__setitem__(k, v); });
        if constexpr (std::is_constructible_v<K, NatPy::rt::Ref<NatPy::builtins::str>>) {
            for (const auto& kv : *kwargs) this->__setitem__(K(kv.first), kv.second);
        } else if (kwargs->len() != 0) {
            NatPy::rt::natpy_throw_type_error("keywords must be strings");
        }
        """)


# --- _NoneType ------------------------------------------------------------

@value_type
@dataclass(frozen=True)
class _NoneType:
    """The value a type parameter holds when a `-> None` callable binds it (generics.md §7a):
    `executor.submit(job)` with `job() -> None` is a `Future[_NoneType]` whose `result()` prints
    `None`. Every instance is equal and falsy, and equals `None`."""

    __emit_cpp__("""
    public:
        _NoneType(std::nullptr_t) {}
        _NoneType(NatPy::rt::natpy_none_t) {}
        using natpy_none_value = void;
        // A None-typed value's storage (`x = None`, a `-> None` call's value) is an always-null `object | None`.
        _NoneType(const NatPy::rt::NullableRef<NatPy::rt::object>&) {}
        template <typename U>
            requires (!std::is_same_v<U, _NoneType>)
        operator std::optional<U>() const { return std::nullopt; }
        template <typename U>
        operator NatPy::rt::NullableRef<U>() const { return NatPy::rt::NullableRef<U>(); }
        bool operator==(std::nullptr_t) const noexcept { return true; }
        bool operator!=(std::nullptr_t) const noexcept { return false; }
    """)

    def __repr__(self) -> str:
        return "None"

    def __bool__(self) -> bool:
        return False


# --- range -------------------------------------------------------------

@value_type
@dataclass(frozen=True)
class range:
    start: int
    stop: int
    step: int

    def __repr__(self) -> str:
        if self.step == 1:
            return "range(" + str(self.start) + ", " + str(self.stop) + ")"
        return "range(" + str(self.start) + ", " + str(self.stop) + ", " + str(self.step) + ")"

    # Two ranges are equal as the sequences they are.
    def __eq__(self, other: range) -> bool:
        n: int = self.__len__()
        if n != other.__len__():
            return False
        return n == 0 or (self.start == other.start and (n == 1 or self.step == other.step))

    def __hash__(self) -> int:
        n: int = self.__len__()
        return hash((n, self.start if n > 0 else 0, self.step if n > 1 else 0))

    def index(self, value: int) -> int:
        if not self.__contains__(value):
            raise ValueError("range.index(x): x not in range")
        return (value - self.start) // self.step

    def count(self, value: int) -> int:
        return 1 if self.__contains__(value) else 0

    def __getitem__(self, index: int) -> int:
        n: int = self.__len__()
        i: int = index
        if i < 0:
            i = i + n
        if i < 0 or i >= n:
            raise IndexError("range object index out of range")
        return self.start + i * self.step

    def len(self) -> int:
        return self.__len__()

    def __len__(self) -> int:
        if self.step == 0:
            # A zero step is an empty range, never an error (control-flow.md, deliberate deviation).
            return 0
        if self.step > 0:
            if self.stop <= self.start:
                return 0
            return (self.stop - self.start + self.step - 1) // self.step
        else:
            if self.stop >= self.start:
                return 0
            return (self.stop - self.start + self.step + 1) // self.step

    def contains(self, value: int) -> bool:
        return self.__contains__(value)

    def __contains__(self, value: int) -> bool:
        if self.step == 0:
            return False
        if self.step > 0:
            if value < self.start or value >= self.stop:
                return False
        else:
            if value > self.start or value <= self.stop:
                return False
        return (value - self.start) % self.step == 0

    def __iter__(self) -> _Iterator[int]:
        l = self.__len__()
        i = 0
        while i < l:
            yield self.__getitem__(i)
            i += 1


# `range(*src)` and `slice(*src)` of a source whose length only the running program knows.
def _range_of(*args: int) -> range:
    n = len(args)
    if n == 1:
        return range(0, args[0], 1)
    if n == 2:
        return range(args[0], args[1], 1)
    if n == 3:
        return range(args[0], args[1], args[2])
    if n == 0:
        raise TypeError("range expected at least 1 argument, got 0")
    raise TypeError(f"range expected at most 3 arguments, got {n}")


def _slice_of(*args: int | None) -> slice:
    n = len(args)
    if n == 1:
        return slice(None, args[0], None)
    if n == 2:
        return slice(args[0], args[1], None)
    if n == 3:
        return slice(args[0], args[1], args[2])
    if n == 0:
        raise TypeError("slice expected at least 1 argument, got 0")
    raise TypeError(f"slice expected at most 3 arguments, got {n}")


class _RangeSequence(_Sequence[int]):
    """A `range` held where an `Iterable[int]`/`Sequence[int]` slot expects a reference object
    (builtins.md §3a): a view over the range, never a materialized copy."""

    r: range
    # The range this view stands for (natpy_cast_object_or_view).
    __emit_cpp__("public: range natpy_view_value() const { return this->r; }")

    def __init__(self, r: range) -> None:
        self.r = r

    @overload
    def __getitem__(self, index: int) -> int: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> int: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[int]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> int | _Sequence[int]:
        if isinstance(index, slice):
            start, stop, step = index.indices(self.r.__len__())
            out: list[int] = []
            i: int = start
            while (step > 0 and i < stop) or (step < 0 and i > stop):
                out.append(self.r.__getitem__(i))
                i += step
            return out
        elif isinstance(index, int):
            return self.r.__getitem__(index)
        else:
            return self.r.__getitem__(index.__index__())

    def __len__(self) -> int:
        return self.r.__len__()

    def __repr__(self) -> str:
        return self.r.__repr__()

    def __eq__(self, other: _RangeSequence) -> bool:
        return self.r == other.r

    def __hash__(self) -> int:
        return self.r.__hash__()

    def __contains__(self, x: object) -> bool:
        if isinstance(x, int):
            return self.r.__contains__(x)
        return False

    def __iter__(self) -> _Iterator[int]:
        return self.r.__iter__()

    def __reversed__(self) -> _Iterator[int]:
        n: int = self.r.__len__()
        i: int = n - 1
        while i >= 0:
            yield self.r.__getitem__(i)
            i -= 1


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _MutableSequence[T](_Sequence[T]):
    """CPython's `collections.abc.MutableSequence`, with `list`'s own (typeshed) signatures so `list`
    implements it member for member. `remove` is CPython's mixin over `index`/`__delitem__`;
    `list` declares a faster one, hiding it."""

    # Explicit stubs (unions.md: a union arm may not be a type parameter, so
    # `value`'s `T | Iterable[T]` cannot be union-param-expanded on its own)
    # mirroring CPython's own typeshed `@overload` set, `int` declared FIRST
    # so a plain int key binds it with zero boxing and no virtual
    # `__index__()` call; the implementation's union annotation stays legal
    # as documentation only (never expanded, never emitted --
    # functions-and-calls.md §11).
    @overload
    @abstractmethod
    def __setitem__(self, key: int, value: T) -> None: ...
    @overload
    @abstractmethod
    def __setitem__(self, key: _SupportsIndex, value: T) -> None: ...
    @overload
    @abstractmethod
    def __setitem__(self, key: slice, value: _Iterable[T]) -> None: ...
    @abstractmethod
    def __setitem__(self, key: int | _SupportsIndex | slice, value: T | _Iterable[T]) -> None: ...

    @overload
    @abstractmethod
    def __delitem__(self, key: int) -> None: ...
    @overload
    @abstractmethod
    def __delitem__(self, key: _SupportsIndex) -> None: ...
    @overload
    @abstractmethod
    def __delitem__(self, key: slice) -> None: ...
    @abstractmethod
    def __delitem__(self, key: int | _SupportsIndex | slice) -> None: ...

    @overload
    @abstractmethod
    def insert(self, index: int, value: T) -> None: ...
    @overload
    @abstractmethod
    def insert(self, index: _SupportsIndex, value: T) -> None: ...
    @abstractmethod
    def insert(self, index: int | _SupportsIndex, value: T) -> None: ...

    @abstractmethod
    def append(self, item: T) -> None: ...

    @abstractmethod
    def clear(self) -> None: ...

    @abstractmethod
    def reverse(self) -> None: ...

    @abstractmethod
    def extend(self, values: _Iterable[T]) -> None: ...

    @overload
    @abstractmethod
    def pop(self, index: int = -1) -> T: ...
    @overload
    @abstractmethod
    def pop(self, index: _SupportsIndex) -> T: ...
    @abstractmethod
    def pop(self, index: int | _SupportsIndex = -1) -> T: ...

    def remove[U](self, value: U) -> None:
        del self[self.index(value)]


# --- list ------------------------------------------------------------------

# The element types most programs use: compiled once here instead of in every module that names them (cpp-glue.md).
@final
@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class list[T](_MutableSequence[T]):
    __emit_cpp__("""
    protected: NatPy::rt::ListStorage<T> _storage;

    public: using natpy_item = T;
    public: explicit list(std::initializer_list<T> init) : _storage(init) {}
    public: explicit list(const std::vector<T>& items) {
        _storage.reserve(items.size());
        for (const T& item : items) _storage.push_back(item);
    }

    // `[item, ...] * count`, whose operands codegen writes in evaluation order (emit_list_literal).
    public: template <size_t K> struct Repeated {
        T items[K];
        int64_t count;

        NatPy::rt::Ref<list<T>> make() const {
            auto result = NatPy::rt::natpy_make_ref<list<T>>();
            auto& out = result->_storage;
            const int64_t len = NatPy::rt::natpy_repeated_len(K, count, sizeof(T));
            if (len == 0) return result;
            if constexpr (K == 1) {
                if (len > 0) {
                    NatPy::rt::natpy_append_filled(out, items[0], static_cast<size_t>(len));
                    return result;
                }
            }
            if (len > 0) out.reserve(static_cast<size_t>(len));
            for (const T& item : items) out.push_back(item);
            if (len < 0) return result->__mul__(count);  // too long: raises
            NatPy::rt::natpy_append_repeated(out, out, static_cast<size_t>(count - 1));
            return result;
        }
    };

    public: void natpy_reserve(size_t n) { _storage.reserve(n); }

    // The items of `items` into the empty `out`: taken when `items` is the list's only handle, else copied. A list that
    // uses less than half of its room is copied too, since what takes the items never grows into the rest.
    public: static void natpy_items_into(NatPy::rt::ListStorage<T>& out, const NatPy::rt::Ref<list<T>>& items) {
        NatPy::rt::ListStorage<T>& from = items->_storage;
        if (NatPy::rt::natpy_sole_handle(items) && from.capacity() / 2 <= from.size()) {
            out = std::move(from);
        } else {
            out = from;
        }
    }

    // Adds the items of `source`, when it is exactly a `list[T]`, with no iterator between: into an empty list its storage,
    // taken when nothing else holds it. False for any other iterable, and for this list itself.
    public: bool natpy_add_list(const NatPy::rt::NullableRef<_Iterable<T>>& source) {
        NatPy::rt::object* const given = source.get();
        if (!NatPy::rt::natpy_exact_is<list<T>>(given)) return false;
        list<T>* const items = NatPy::rt::natpy_try_cast<list<T>>(given);
        if (items == this) return false;
        NatPy::rt::ListStorage<T>& from = items->_storage;
        if (!_storage.empty()) {
            for (const T& item : from) _storage.push_back(item);
        } else if (static_cast<NatPy::rt::object*>(items) == given && NatPy::rt::natpy_sole_handle(source) &&
                   from.capacity() / 2 <= from.size()) {
            _storage = std::move(from);
        } else {
            _storage = from;
        }
        return true;
    }

    public: T getitem(int64_t index) const {
        size_t safe_idx = NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), "list index out of range");
        return _storage[safe_idx];
    }

    // The item at an index that is known to be in range: a pattern tested the length.
    public: decltype(auto) natpy_item_at(size_t index) const { return _storage[index]; }

    // The element itself, for a store into a value type's field (value-vs-reference.md §2c).
    public: T& natpy_slot(int64_t index) requires(!std::is_same_v<T, bool>) {
        return _storage[NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), "list index out of range")];
    }

    public: void setitem(int64_t index, const T& value) {
        size_t safe_idx = NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), "list assignment index out of range");
        _storage[safe_idx] = value;
    }

    public: NatPy::rt::Ref<list<T>> getitem(const NatPy::rt::Slice& slice) const {
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, static_cast<int64_t>(_storage.size()));
        auto new_list = NatPy::rt::natpy_make_ref<list<T>>();
        new_list->_storage.reserve(r.length);
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            new_list->_storage.push_back(_storage[curr]);
            curr += r.step;
        }
        return new_list;
    }

    // `xs[a:b:c] = iterable` (collections.md §4): any `Iterable[T]`, as in CPython -- a list, a
    // tuple (converted to `tuple[T, ...]` at the store), a generator. Its items are taken into a
    // snapshot first, so a list assigned into a slice of itself (`xs[:] = xs`) reads its old items.
    public: void setitem(const NatPy::rt::Slice& slice, const NatPy::rt::Ref<_Iterable<T>>& iterable) {
        auto replacement = NatPy::rt::natpy_make_ref<list<T>>();
        for (auto it = iterable->__iter__(); it->__next__();) replacement->_storage.push_back(it->__value__());
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, static_cast<int64_t>(_storage.size()));
        if (r.step != 1 && static_cast<int64_t>(replacement->_storage.size()) != r.length) {
            NatPy::rt::natpy_throw_value_error(
                "attempt to assign sequence of size " + std::to_string(replacement->_storage.size()) +
                " to extended slice of size " + std::to_string(r.length));
        }
        if (r.step == 1) {
            // An empty slice (`xs[5:2] = ...`) inserts at its start, as in CPython.
            auto start_it = _storage.begin() + r.start;
            auto stop_it = _storage.begin() + std::max(r.start, r.stop);
            _storage.erase(start_it, stop_it);
            _storage.insert(_storage.begin() + r.start,
                             replacement->_storage.begin(),
                             replacement->_storage.end());
        } else {
            int64_t curr = r.start;
            for (size_t i = 0; i < replacement->_storage.size(); ++i) {
                _storage[curr] = replacement->_storage[i];
                if (i + 1 < replacement->_storage.size()) curr += r.step;  // a huge step would overflow
            }
        }
    }

    // `dst[a:b] = src[c:d]` of two lists of one plain data element type, unstepped and of one length: the elements
    // are copied in place, through a temporary only when the two ranges overlap in one list (CPython copies the
    // source slice first). False when the store must take the general path.
    public: bool natpy_copy_slice(const NatPy::rt::Slice& to, const list<T>* src, const NatPy::rt::Slice& from) {
        if (to.step.has_value() || from.step.has_value()) return false;
        NatPy::rt::NormalizedRange d = NatPy::rt::natpy_normalize_slice(to, static_cast<int64_t>(_storage.size()));
        NatPy::rt::NormalizedRange s = NatPy::rt::natpy_normalize_slice(from, static_cast<int64_t>(src->_storage.size()));
        if (d.length != s.length) return false;
        if (s.length == 0) return true;
        if constexpr (std::is_trivially_copyable_v<T>) {
            std::memmove(static_cast<void*>(_storage.data() + d.start), src->_storage.data() + s.start,
                         static_cast<size_t>(s.length) * sizeof(T));
        } else {
            std::vector<T> tmp(src->_storage.begin() + s.start, src->_storage.begin() + s.start + s.length);
            std::copy(tmp.begin(), tmp.end(), _storage.begin() + d.start);
        }
        return true;
    }

    public: void delitem(int64_t index) {
        size_t safe_idx = NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), "list assignment index out of range");
        _storage.erase(_storage.begin() + static_cast<int64_t>(safe_idx));
    }

    public: void delitem(const NatPy::rt::Slice& slice) {
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, static_cast<int64_t>(_storage.size()));
        if (r.step == 1) {
            _storage.erase(_storage.begin() + r.start, _storage.begin() + std::max(r.start, r.stop));
            return;
        }
        // One compaction pass over the survivors, whether the slice steps forward or backward: erasing the
        // selected indices one by one moved the tail of the list for each, quadratic in its length.
        std::vector<bool> drop(_storage.size(), false);
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            drop[static_cast<size_t>(curr)] = true;
            if (i + 1 < r.length) curr += r.step;  // never past the last index: a huge step would overflow
        }
        size_t out = 0;
        for (size_t i = 0; i < _storage.size(); ++i) {
            if (!drop[i]) {
                if (out != i) _storage[out] = std::move(_storage[i]);
                ++out;
            }
        }
        _storage.erase(_storage.begin() + static_cast<int64_t>(out), _storage.end());
    }

    public: size_t len() const { return _storage.size(); }

    // Direct member begin()/end() is an optimization that allows C++20 ranges.
    public: auto begin() { return _storage.begin(); }
    public: auto end() { return _storage.end(); }
    public: auto begin() const { return _storage.begin(); }
    public: auto end() const { return _storage.end(); }
    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) const {
        for (const T& item : _storage) NatPy::rt::natpy_put_item(sink, item);
        return NatPy::rt::NatpyItems::Sequence;
    }
    // A read-only cursor at the first element, for a loop whose body cannot change the list (refcount-elision.md,
    // frozen list loops): read once, then indexed below the length read with it.
    public: auto natpy_cbegin() const {
        if constexpr (std::is_same_v<T, bool>) return NatPy::rt::natpy_bit_cursor(_storage.cbegin());
        else return _storage.cbegin();
    }
    """)

    def __init__(self, iterable: _Iterable[T] | None = None) -> None:
        if iterable is not None:
            if __emit_cpp__[bool]("this->natpy_add_list(iterable)"):
                return
            for item in iterable:
                __emit_cpp__("this->_storage.push_back(item);")

    @__noexcept__
    def append(self, item: T) -> None:
        __emit_cpp__("NatPy::rt::natpy_append_item(this->_storage, std::move(item));")

    def __repr__(self) -> str:
        __emit_cpp__("const NatPy::rt::NatpyReprGuard guard(this);")
        if __emit_cpp__[bool]("guard.inside_itself()"):
            return "[...]"
        parts: list[str] = ["["]
        n: int = len(self)
        i: int = 0
        while i < n:
            if i > 0:
                parts.append(", ")
            parts.append(repr(self[i]))
            i = i + 1
        parts.append("]")
        return "".join(parts)

    # --- _Sequence[T]/_Reversible[T]/_Collection[T]/_Iterable[T]/_Container[T]/
    # `int` declared FIRST: a plain int index binds it with zero boxing and
    # no virtual `__index__()` call. Ordinary `a[i]`/`a[i:j]` never comes
    # through here at all (the native `getitem` overloads on a `list[T]`-
    # typed receiver do, emit_source.cpp's `is_list` fast path); this
    # dunder is what a `Sequence[T]`-typed receiver dispatches through.
    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> T: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[T]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> T | _Sequence[T]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            return self[index]
        else:
            return self[index.__index__()]

    # CPython's `key: int` / `key: SupportsIndex` / `key: slice` overload
    # set as explicit stubs (unions.md: `value`'s `T | Iterable[T]` cannot be
    # union-param-expanded on its own since `T` is a type parameter), the
    # identical ordered signature list as `_MutableSequence`'s own -- an
    # overridden overload set may only override an identical one
    # (functions-and-calls.md §11) -- so this is a real override, not a hider.
    # Ordinary `a[i] = v` / `a[i:j] = vs` never comes through here (the native
    # `setitem` overloads do); a `MutableSequence[T]`-typed receiver does.
    # Each overload copy is checked
    # with its own parameter types, so the `int`/`slice` branches below need
    # no cast at all -- only the `SupportsIndex` copy calls `__index__()`.
    @overload
    def __setitem__(self, key: int, value: T) -> None: ...
    @overload
    def __setitem__(self, key: _SupportsIndex, value: T) -> None: ...
    @overload
    def __setitem__(self, key: slice, value: _Iterable[T]) -> None: ...
    def __setitem__(self, key: int | _SupportsIndex | slice, value: T | _Iterable[T]) -> None:
        if isinstance(key, slice):
            self[key] = list(value)
        elif isinstance(key, int):
            self[key] = value
        else:
            self[key.__index__()] = value

    def __len__(self) -> int:
        return len(self)

    def __bool__(self) -> bool:
        # CPython's list truthiness: any non-empty list is true, length-based
        # like str.__bool__ above -- not merely "this Ref isn't null".
        return len(self) != 0

    def __contains__(self, key: object) -> bool:
        return key in self

    def copy(self) -> list[T]:
        result: list[T] = list()
        __emit_cpp__("result->_storage = this->_storage;")
        return result

    def buffer_info(self) -> tuple[int, int]:
        """`(address, length)` of the elements, stored contiguously, as `array.array.buffer_info`: the address is
        valid only while this list is alive and unresized, and for a list of a reference type it addresses the
        handles, not the objects (collections.md §8 deviation)."""
        address: int = __emit_cpp__[int]("NatPy::rt::natpy_list_buffer_address(this->_storage)")
        return (address, len(self))

    # CPython's real `list.__eq__` is structural (same length, elementwise
    # `==`, recursively -- `[1, 2, 3] == [1, 2, 3]` is `True` even though
    # they're two distinct list objects). Declaring it here opts `list[T]`
    # into operators-dunders.md §8's "reference-class == dispatches to a
    # declared __eq__ instead of falling back to identity" rule, matching
    # real Python -- without it, `list == list` would silently be pointer
    # identity, the same pitfall `bytearray.__eq__` (below) exists to fix
    # for `bytes`/`bytearray`. Reuses the same `PythonEquator` element
    # comparator `index`/`count` (below) and `in` (docs's collections.md
    # §6) already use, so this is consistent with `x in some_list`'s
    # existing per-element equality rule.
    def __eq__(self, other: list[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_equal(this, other)")

    # Lexicographic: the first pair of unequal elements decides, by its own `<`.
    def __lt__(self, other: list[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) == -1")

    def __le__(self, other: list[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) <= 0")

    def __gt__(self, other: list[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) == 1")

    def __ge__(self, other: list[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_is_one_of(NatPy::rt::natpy_seq_compare(this, other), 0, 1)")

    # CPython's `list * int` / `int * list` repetition (`__mul__`/`__rmul__`):
    # a NEW list holding the same elements repeated `n` times -- reference-
    # category elements are repeated by reference (same object, not deep-
    # copied), exactly like CPython's own `[obj] * 3` aliasing.
    def __mul__(self, n: int) -> list[T]:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, sizeof(T))") < 0:
            raise MemoryError("")
        result: list[T] = list()
        if n > 0:
            __emit_cpp__("NatPy::rt::natpy_append_repeated(result->_storage, this->_storage, static_cast<size_t>(n));")
        return result

    def __rmul__(self, n: int) -> list[T]:
        return self.__mul__(n)

    # `xs *= n`: this same list, as in CPython.
    def __imul__(self, n: int) -> list[T]:
        if n <= 0:
            self.clear()
            return self
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, sizeof(T))") < 0:
            raise MemoryError("")
        __emit_cpp__("NatPy::rt::natpy_append_repeated(this->_storage, this->_storage, static_cast<size_t>(n - 1));")
        return self

    # `list + list`: a new list; `other` must be a list (CPython rejects any other iterable).
    def __add__(self, other: list[T]) -> list[T]:
        result: list[T] = list()
        __emit_cpp__("result->_storage.reserve(this->_storage.size() + other->_storage.size());")
        __emit_cpp__("result->_storage.insert(result->_storage.end(), this->_storage.begin(), this->_storage.end());")
        __emit_cpp__("result->_storage.insert(result->_storage.end(), other->_storage.begin(), other->_storage.end());")
        return result

    # `value` may be of any type (CPython's own search semantics, collections.md §6a);
    # generic rather than `object`-typed so an element-typed operand needs no boxing.
    # `start`/`stop` bound the search exactly as the slice `self[start:stop]` would.
    def index[U](self, value: U, start: int = 0, stop: int | None = None) -> int:
        found: int = __emit_cpp__[int]("""[&]() -> int64_t {
            NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(NatPy::rt::Slice(start, stop), static_cast<int64_t>(this->_storage.size()));
            // One past the end is no bound: an item's `__eq__` may make the list longer.
            const bool open = !stop.has_value() || *stop > static_cast<int64_t>(this->_storage.size());
            return NatPy::rt::natpy_scan_index<T>(this, value, r.start, open ? INT64_MAX : r.stop);
        }()""")
        if found < 0:
            raise ValueError("list.index(x): x not in list")
        return found

    def count[U](self, value: U) -> int:
        return __emit_cpp__[int]("NatPy::rt::natpy_scan_count<T>(this, value)")

    def sort[U = T](self, *, key: Callable[[T], U] | None = None, reverse: bool = False) -> None:
        # An element or key type with no `<` compiles, for the checker rejects it only where it can see it: such a sort
        # raises CPython's TypeError once it has two of them to compare.
        if key is None:
            __emit_cpp__("NatPy::rt::natpy_sort_items(this->_storage, reverse);")
        else:
            __emit_cpp__("NatPy::rt::natpy_sort_items_by_key<U>(this->_storage, *key, reverse);")

    @__noexcept__
    def __iter__(self) -> _Iterator[T]:
        return __emit_cpp__[_Iterator[T]]("NatPy::rt::natpy_make_ref<_list_iterator<T>>(NatPy::rt::natpy_self_ref(this))")

    def __reversed__(self) -> _Iterator[T]:
        return __emit_cpp__[_Iterator[T]]("NatPy::rt::natpy_make_ref<_list_reverse_iterator<T>>(NatPy::rt::natpy_self_ref(this))")

    # --- _MutableSequence[T] ---
    # Each method reuses the same `NatPy::rt::normalize_and_check_
    # index`/`PythonEquator` primitives getitem/setitem/index/count already
    # use above, and the raw `_storage` erase/insert/clear operations
    # `setitem(Slice, ...)` already demonstrates are available.
    # `index: int` declared first (zero-overhead dispatch); `index:
    # SupportsIndex`, typeshed's own signature.
    @overload
    def pop(self, index: int = -1) -> T: ...
    @overload
    def pop(self, index: _SupportsIndex) -> T: ...
    def pop(self, index: int | _SupportsIndex = -1) -> T:
        if len(self) == 0:
            raise IndexError("pop from empty list")
        i: int = 0
        if isinstance(index, int):
            i = index
        else:
            i = index.__index__()
        safe_idx: int = 0
        __emit_cpp__(
            "safe_idx = static_cast<int64_t>("
            "NatPy::rt::natpy_normalize_and_check_index(i, this->_storage.size(), \"pop index out of range\"));"
        )
        value: T = self[safe_idx]
        __emit_cpp__("this->_storage.erase(this->_storage.begin() + safe_idx);")
        return value

    @overload
    def insert(self, index: int, value: T) -> None: ...
    @overload
    def insert(self, index: _SupportsIndex, value: T) -> None: ...
    def insert(self, index: int | _SupportsIndex, value: T) -> None:
        # CPython's own `list.insert` clamps out-of-range indices to the
        # nearest valid insertion point (`[-len(self), len(self)]`) instead
        # of raising, unlike getitem/setitem/pop's strict bounds check --
        # `natpy_normalize_and_check_index` is deliberately not reused here.
        n: int = len(self)
        clamped: int = 0
        if isinstance(index, int):
            clamped = index
        else:
            clamped = index.__index__()
        if clamped < 0:
            clamped = clamped + n
            if clamped < 0:
                clamped = 0
        elif clamped > n:
            clamped = n
        __emit_cpp__("this->_storage.insert(this->_storage.begin() + clamped, value);")

    def extend(self, values: _Iterable[T]) -> None:
        self._natpy_extend(values)

    # What `extend` and `+=` do: straight into storage. A list extended by itself copies its own
    # elements once, as CPython's does.
    @final
    def _natpy_extend(self, values: _Iterable[T]) -> None:
        if __emit_cpp__[bool]("static_cast<const NatPy::rt::object*>(values.operator->()) == static_cast<const NatPy::rt::object*>(this)"):
            __emit_cpp__("""
            const size_t n = this->_storage.size();
            this->_storage.reserve(2 * n);
            for (size_t i = 0; i < n; ++i) this->_storage.push_back(this->_storage[i]);
            """)
            return
        if __emit_cpp__[bool]("this->natpy_add_list(values)"):
            return
        for value in values:
            __emit_cpp__("this->_storage.push_back(value);")

    def remove[U](self, value: U) -> None:
        found: int = __emit_cpp__[int]("NatPy::rt::natpy_scan_index<T>(this, value)")
        if found < 0:
            raise ValueError("list.remove(x): x not in list")
        # The item's own `__eq__` may have shortened the list since.
        __emit_cpp__("if (found < static_cast<int64_t>(this->_storage.size())) this->_storage.erase(this->_storage.begin() + found);")

    @__noexcept__
    def clear(self) -> None:
        __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")

    # See __setitem__ above: CPython's `key: int` / `SupportsIndex` / `slice` overload set.
    @overload
    def __delitem__(self, key: int) -> None: ...
    @overload
    def __delitem__(self, key: _SupportsIndex) -> None: ...
    @overload
    def __delitem__(self, key: slice) -> None: ...
    def __delitem__(self, key: int | _SupportsIndex | slice) -> None:
        if isinstance(key, slice):
            del self[key]
        elif isinstance(key, int):
            del self[key]
        else:
            del self[key.__index__()]

    @__noexcept__
    def reverse(self) -> None:
        __emit_cpp__("std::reverse(this->_storage.begin(), this->_storage.end());")

    def __iadd__(self, values: _Iterable[T]) -> list[T]:
        self._natpy_extend(values)
        return self


@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class _list_iterator[T](_Iterator[T]):
    _index: int

    __emit_cpp__("protected: NatPy::rt::Ref<list<T>> _source = NatPy::rt::natpy_late_init_value<NatPy::rt::Ref<list<T>>>();")
    __emit_cpp__("public: explicit _list_iterator(NatPy::rt::Ref<list<T>> source) : _source(std::move(source)), _index(-1) {}")

    def __iter__(self) -> _Iterator[T]:
        return self

    def __next__(self) -> bool:
        self._index = self._index + 1
        return __emit_cpp__[bool]("this->_index < static_cast<int64_t>(this->_source->len())")

    def __value__(self) -> T:
        return __emit_cpp__[T]("this->_source->getitem(this->_index)")


class _list_reverse_iterator[T](_Iterator[T]):
    """`reversed(xs)`: reads the list as it goes, and is exhausted once its index is past a list that shrank."""
    _index: int

    __emit_cpp__("protected: NatPy::rt::Ref<list<T>> _source = NatPy::rt::natpy_late_init_value<NatPy::rt::Ref<list<T>>>();")
    __emit_cpp__("public: explicit _list_reverse_iterator(NatPy::rt::Ref<list<T>> source) : _source(std::move(source)), _index(static_cast<int64_t>(_source->len())) {}")

    def __iter__(self) -> _Iterator[T]:
        return self

    def __next__(self) -> bool:
        self._index = self._index - 1
        if self._index < 0 or __emit_cpp__[bool]("this->_index >= static_cast<int64_t>(this->_source->len())"):
            self._index = 0
            return False
        return True

    def __value__(self) -> T:
        return __emit_cpp__[T]("this->_source->getitem(this->_index)")


# --- tuple[T, ...] -----------------------------------------------------------

@final
class _VarTuple[T](_Sequence[T]):
    """`tuple[T, ...]`: the homogeneous, variable-length tuple (tuple.md §6).
    Immutable storage over `ListStorage<T>`; Python-visible as `tuple`."""
    __emit_cpp__("""
    protected: NatPy::rt::ListStorage<T> _storage;

    public: using natpy_item = T;
    public: explicit _VarTuple(std::initializer_list<T> init) : _storage(init) {}

    public: T getitem(int64_t index) const {
        size_t safe_idx = NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), "tuple index out of range");
        return _storage[safe_idx];
    }

    // See list's.
    public: decltype(auto) natpy_item_at(size_t index) const { return _storage[index]; }

    public: NatPy::rt::Ref<_VarTuple<T>> getitem(const NatPy::rt::Slice& slice) const {
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, static_cast<int64_t>(_storage.size()));
        auto out = NatPy::rt::natpy_make_ref<_VarTuple<T>>();
        out->_storage.reserve(r.length);
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            out->_storage.push_back(_storage[curr]);
            curr += r.step;
        }
        return out;
    }

    public: size_t len() const { return _storage.size(); }
    public: void natpy_push(const T& item) { _storage.push_back(item); }
    public: bool natpy_is_tuple() const override { return true; }
    public: bool natpy_tuple_visit(NatPy::rt::NatpyTupleVisitor& v) override {
        v.natpy_tuple_size(_storage.size());
        for (const T& item : _storage) v.natpy_tuple_item(NatPy::rt::natpy_convert_elem<NatPy::rt::NullableRef<NatPy::rt::object>>(item));
        return true;
    }
    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) const {
        for (const T& item : _storage) NatPy::rt::natpy_put_item(sink, item);
        return NatPy::rt::NatpyItems::Sequence;
    }

    // `fmt % t`: every element is one argument, as for a fixed-shape tuple (strings.md §8).
    public: bool natpy_dynamic_percent_tuple(std::vector<NatPy::rt::NatpyPercentArg>& out) override {
        for (const T& item : _storage) out.push_back(NatPy::rt::natpy_percent_arg(item));
        return true;
    }

    public: static NatPy::rt::Ref<_VarTuple<T>> natpy_from_vector(std::vector<T> items) {
        auto out = NatPy::rt::natpy_make_ref<_VarTuple<T>>();
        for (T& item : items) out->_storage.push_back(std::move(item));
        return out;
    }

    // `tuple(xs)` of a `list[T]`; `items` is by value so that a list the caller gives up is known to be (tuple.md §6).
    public: static NatPy::rt::Ref<_VarTuple<T>> natpy_from_list(NatPy::rt::Ref<list<T>> items) {
        auto out = NatPy::rt::natpy_make_ref<_VarTuple<T>>();
        list<T>::natpy_items_into(out->_storage, items);
        return out;
    }

    public: template <typename Tup>
    static NatPy::rt::Ref<_VarTuple<T>> natpy_from_fixed(Tup&& t) {
        auto out = NatPy::rt::natpy_make_ref<_VarTuple<T>>();
        out->_storage.reserve(std::tuple_size_v<std::remove_cvref_t<Tup>>);
        std::apply([&](auto&&... e) {
            (out->_storage.push_back(NatPy::rt::natpy_convert_elem<T>(std::forward<decltype(e)>(e))), ...);
        }, std::forward<Tup>(t));
        return out;
    }

    public: auto begin() const { return _storage.begin(); }
    public: auto end() const { return _storage.end(); }

    // Equality with a fixed-shape tuple (`std::tuple`), elementwise like CPython.
    public: template <typename... Us>
    bool natpy_equals_fixed(const std::tuple<Us...>& other) const {
        if (_storage.size() != sizeof...(Us)) return false;
        size_t i = 0;
        bool eq = true;
        std::apply([&](const auto&... e) {
            ((eq = eq && NatPy::rt::natpy_eq_matcher<T>(e)(_storage[i++])), ...);
        }, other);
        return eq;
    }
    // Ordering against a fixed-shape tuple: convert it, then compare lexicographically.
    public: template <typename... Us>
    friend bool operator<(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return a < natpy_from_fixed(b); }
    public: template <typename... Us>
    friend bool operator<=(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return a <= natpy_from_fixed(b); }
    public: template <typename... Us>
    friend bool operator>(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return a > natpy_from_fixed(b); }
    public: template <typename... Us>
    friend bool operator>=(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return a >= natpy_from_fixed(b); }
    public: template <typename... Us>
    friend bool operator==(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return a->natpy_equals_fixed(b); }
    public: template <typename... Us>
    friend bool operator==(const std::tuple<Us...>& b, const NatPy::rt::Ref<_VarTuple>& a) { return a->natpy_equals_fixed(b); }
    public: template <typename... Us>
    friend bool operator!=(const NatPy::rt::Ref<_VarTuple>& a, const std::tuple<Us...>& b) { return !a->natpy_equals_fixed(b); }
    public: template <typename... Us>
    friend bool operator!=(const std::tuple<Us...>& b, const NatPy::rt::Ref<_VarTuple>& a) { return !a->natpy_equals_fixed(b); }
    """)

    def __init__(self, iterable: _Iterable[T] | None = None) -> None:
        if iterable is not None:
            for item in iterable:
                __emit_cpp__("this->_storage.push_back(item);")

    def __repr__(self) -> str:
        parts: list[str] = ["("]
        n: int = len(self)
        i: int = 0
        while i < n:
            if i > 0:
                parts.append(", ")
            item: T = __emit_cpp__[T]("this->getitem(i)")
            parts.append(repr(item))
            i = i + 1
        if n == 1:
            parts.append(",")
        parts.append(")")
        return "".join(parts)

    # `int` declared first (zero-overhead dispatch); see list's own three-arm
    # `__getitem__` above for the rationale and the identical ordered set
    # every `_Sequence` implementer must declare.
    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> T: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[T]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> T | _Sequence[T]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            return self[index]
        else:
            return self[index.__index__()]

    @__noexcept__
    def __len__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->len())")

    @__noexcept__
    def __bool__(self) -> bool:
        return __emit_cpp__[bool]("this->len() != 0")

    def __contains__(self, key: object) -> bool:
        return key in self

    def __eq__(self, other: _VarTuple[T]) -> bool:
        return __emit_cpp__[bool](
            "this->len() == other->len() && std::equal(this->begin(), this->end(), other->begin(), "
            "[](const T& a, const T& b) { return NatPy::rt::PythonEquator{}(a, b); })")

    # As a `list`'s.
    def __lt__(self, other: _VarTuple[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) == -1")

    def __le__(self, other: _VarTuple[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) <= 0")

    def __gt__(self, other: _VarTuple[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_seq_compare(this, other) == 1")

    def __ge__(self, other: _VarTuple[T]) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_is_one_of(NatPy::rt::natpy_seq_compare(this, other), 0, 1)")

    def __hash__(self) -> int:
        return __emit_cpp__[int]("NatPy::rt::natpy_hash_sequence(this->begin(), this->end())")

    def __add__(self, other: _VarTuple[T]) -> _VarTuple[T]:
        result: _VarTuple[T] = _VarTuple()
        __emit_cpp__("for (const T& e : *this) result->natpy_push(e);")
        __emit_cpp__("for (const T& e : *other) result->natpy_push(e);")
        return result

    def __mul__(self, n: int) -> _VarTuple[T]:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, sizeof(T))") < 0:
            raise MemoryError("")
        result: _VarTuple[T] = _VarTuple()
        if n > 0:
            __emit_cpp__("NatPy::rt::natpy_append_repeated(result->_storage, this->_storage, static_cast<size_t>(n));")
        return result

    def __rmul__(self, n: int) -> _VarTuple[T]:
        return self.__mul__(n)

    @__noexcept__
    def __iter__(self) -> _Iterator[T]:
        return __emit_cpp__[_Iterator[T]]("NatPy::rt::natpy_make_ref<_var_tuple_iterator<T>>(NatPy::rt::natpy_self_ref(this))")

    def __reversed__(self) -> _Iterator[T]:
        reversed_items: _VarTuple[T] = _VarTuple()
        __emit_cpp__("for (auto it = this->_storage.rbegin(); it != this->_storage.rend(); ++it) reversed_items->natpy_push(*it);")
        return reversed_items.__iter__()

    # `value` of any type, as on `list` above.
    def index[U](self, value: U, start: int = 0, stop: int | None = None) -> int:
        found: int = __emit_cpp__[int]("""[&]() -> int64_t {
            NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(NatPy::rt::Slice(start, stop), static_cast<int64_t>(this->_storage.size()));
            return NatPy::rt::natpy_scan_index<T>(this, value, r.start, r.stop);
        }()""")
        if found < 0:
            raise ValueError("tuple.index(x): x not in tuple")
        return found

    def count[U](self, value: U) -> int:
        return __emit_cpp__[int]("NatPy::rt::natpy_scan_count<T>(this, value)")


class _var_tuple_iterator[T](_Iterator[T]):
    _index: int

    __emit_cpp__("protected: NatPy::rt::Ref<_VarTuple<T>> _source;")
    __emit_cpp__("public: explicit _var_tuple_iterator(NatPy::rt::Ref<_VarTuple<T>> source) : _source(std::move(source)), _index(-1) {}")

    def __iter__(self) -> _Iterator[T]:
        return self

    def __next__(self) -> bool:
        self._index = self._index + 1
        return __emit_cpp__[bool]("this->_index < static_cast<int64_t>(this->_source->len())")

    def __value__(self) -> T:
        return __emit_cpp__[T]("this->_source->getitem(this->_index)")


# --- dict ------------------------------------------------------------------

@final
class dict[K, V](_MutableMapping[K, V]):
    __emit_cpp__("""
    protected: NatPy::rt::MapStorage<K, V> _storage;

    // A `{k: v, ...}` display: a repeated key ends up with its last value, as in CPython.
    public: using natpy_item = typename NatPy::rt::MapStorage<K, V>::value_type;
    public: explicit dict(std::initializer_list<natpy_item> init) {
        for (const auto& entry : init) _storage.insert_or_assign(entry.first, entry.second);
    }

    public: V getitem(const K& key) const {
        auto it = _storage.find(key);
        if (it == _storage.end()) NatPy::rt::natpy_throw_key_error(key);
        return it->second;
    }

    // Where the value of `key` is; null when the dict has no such key.
    public: const V* natpy_find(const K& key) const {
        auto it = _storage.find(key);
        return it != _storage.end() ? &it->second : nullptr;
    }

    // The value itself, for a store into a value type's field (value-vs-reference.md §2c).
    public: V& natpy_slot(const K& key) {
        auto it = _storage.find(key);
        if (it == _storage.end()) NatPy::rt::natpy_throw_key_error(key);
        return it->second;
    }

    public: bool natpy_dynamic_percent_mapping(const std::string& key, NatPy::rt::NatpyPercentArg& out) override {
        return NatPy::rt::natpy_dict_percent_mapping<K>(this, key, out);
    }

    public: void setitem(const K& key, const V& value) {
        _storage.insert_or_assign(key, value);
    }

    public: size_t len() const { return _storage.size(); }

    public: bool contains_key(const K& key) const { return _storage.find(key) != _storage.end(); }

    // `x in d` for an operand of any static type -- see _BaseSet's natpy_contains.
    public: template <typename X> bool natpy_contains(const X& x) {
        if constexpr (std::is_same_v<X, K>) {
            return _storage.find(x) != _storage.end();
        } else {
            if (std::optional<K> key = NatPy::rt::natpy_lookup_key<K>(x)) return _storage.find(*key) != _storage.end();
            return NatPy::rt::natpy_hashed_cross_contains<K>(_storage.begin(), _storage.end(), x,
                [](const auto& kv) -> const K& { return kv.first; });
        }
    }

    public: bool erase_key(const K& key) { return _storage.erase(key) > 0; }

    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) const {
        for (const auto& entry : _storage) {
            NatPy::rt::natpy_put_item(sink, entry.first);
            NatPy::rt::natpy_put_item(sink, entry.second);
        }
        return NatPy::rt::NatpyItems::Mapping;
    }

    // Room for `n` entries at once, where the backend's table can be told: fewer rehashes while it fills.
    public: void natpy_reserve(size_t n) { NatPy::rt::natpy_hashed_reserve(_storage, n); }

    public: auto begin() { return _storage.begin(); }
    public: auto end() { return _storage.end(); }
    public: auto begin() const { return _storage.begin(); }
    public: auto end() const { return _storage.end(); }
    """)

    # Mirrors `list[T].__init__`/`set[T].__init__`'s optional-iterable
    # parameter: `dict(some_pairs)`/`dict(other_dict.items())` populate the
    # new mapping by unpacking each `(key, value)` pair and setting it,
    # instead of only ever supporting the bare `dict()` no-arg form.
    def __init__(self, iterable: _Iterable[tuple[K, V]] | None = None) -> None:
        if iterable is not None:
            for key, value in iterable:
                self[key] = value

    def __repr__(self) -> str:
        __emit_cpp__("const NatPy::rt::NatpyReprGuard guard(this);")
        if __emit_cpp__[bool]("guard.inside_itself()"):
            return "{...}"
        parts: list[str] = ["{"]
        first: bool = True
        for key in self:
            if not first:
                parts.append(", ")
            first = False
            parts.append(repr(key))
            parts.append(": ")
            parts.append(repr(self[key]))
        parts.append("}")
        return "".join(parts)

    # `get` is inherited unchanged from `_Mapping[K, V]` (`@final`, see that class's own
    # comment) -- it dispatches back into `__contains__`/`__getitem__` below through ordinary
    # virtual calls, so this is not a lost fast path, just no longer a separate C++ override.

    def keys(self) -> _Iterable[K]:
        return _dict_keys[K, V](self)

    def values(self) -> _Iterable[V]:
        return _dict_values[K, V](self)

    def items(self) -> _Iterable[tuple[K, V]]:
        return _dict_items[K, V](self)

    # What the checker binds `keys()`, `values()` and `items()` of a dict to: the class of a generic one cannot narrow a
    # result (classes-inheritance.md §5c).
    @final
    def _natpy_keys(self) -> _dict_keys[K, V]:
        return _dict_keys[K, V](self)

    @final
    def _natpy_values(self) -> _dict_values[K, V]:
        return _dict_values[K, V](self)

    @final
    def _natpy_items(self) -> _dict_items[K, V]:
        return _dict_items[K, V](self)

    # --- _Mapping[K, V]/_Collection[K]/_Iterable[K]/_Container[K]/_Sized
    # abstract-method conformance -- same "thin delegate to the hardcoded
    # fast path" discipline as list[T]'s own dunder-override block.
    def __getitem__(self, key: K) -> V:
        return self[key]

    def __setitem__(self, key: K, value: V) -> None:
        self[key] = value

    def __delitem__(self, key: K) -> None:
        """`del d[key]`; raises `KeyError` if *key* is absent (CPython)."""
        if not __emit_cpp__[bool]("this->erase_key(key)"):
            __emit_cpp__("NatPy::rt::natpy_throw_key_error(key);")

    def pop(self, key: K, default_value: V | None = None) -> V | None:
        """Remove *key* and return its value, or *default_value* (default
        `None`) if it is absent. A one-argument call site is bound to
        `_natpy_pop_required` instead (checker.cpp), which raises `KeyError`
        on a missing key as CPython's does."""
        if self._natpy_has(key):
            v: V = self[key]
            __emit_cpp__("(void)this->erase_key(key);")
            return v
        return default_value

    def _natpy_pop_required(self, key: K) -> V:
        v: V = self[key]
        __emit_cpp__("(void)this->erase_key(key);")
        return v

    @__noexcept__
    def clear(self) -> None:
        __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")

    def __len__(self) -> int:
        return len(self)

    def __bool__(self) -> bool:
        # CPython's dict truthiness: any non-empty dict is true, length-based
        # like str.__bool__ above -- not merely "this Ref isn't null".
        return len(self) != 0

    def __contains__(self, key: object) -> bool:
        return key in self

    # `key in self` for a key of the dict's own type, which `__contains__(object)` cannot take when it is None.
    def _natpy_has(self, key: K) -> bool:
        return __emit_cpp__[bool]("this->contains_key(key)")

    # What the checker binds `get(key)` and, for a default that is no None, `get(key, default)` to: one lookup.
    @final
    def _natpy_get(self, key: K) -> V | None:
        __emit_cpp__("""
        const auto found = this->_storage.find(key);
        if (found == this->_storage.end()) return NatPy::rt::Nullable<V>{};
        return found->second;
        """)

    @final
    def _natpy_get_or(self, key: K, default_value: V) -> V:
        __emit_cpp__("""
        const auto found = this->_storage.find(key);
        return found == this->_storage.end() ? default_value : V(found->second);
        """)

    def copy(self) -> dict[K, V]:
        return self._natpy_copy()

    # What `copy` and `|` build.
    @final
    def _natpy_copy(self) -> dict[K, V]:
        result: dict[K, V] = dict()
        __emit_cpp__("NatPy::rt::natpy_hashed_reserve(result->_storage, this->_storage.size()); for (const auto& kv : this->_storage) result->setitem(kv.first, kv.second);")
        return result

    # CPython's `update(mapping)` / `update(iterable_of_pairs)` / `update(**kwargs)`:
    # `other` is a mapping when it has `keys()` (CPython's own test), else an
    # iterable of `(key, value)` pairs. Generic in `other` so each call binds its
    # argument's own static type -- a key/value converts to K/V exactly as a typed
    # slot would (an upcast, or boxing into `object`), so a `Mapping[str, Sub]`
    # updates a `dict[str, Base]`. Keyword arguments are `str` keys, so they need a
    # `str`-compatible K.
    def update[M = object](self, other: M | None = None, /, **kwargs: V) -> None:
        __emit_cpp__("""
        NatPy::rt::natpy_for_each_update_pair<K, V>(other, [&](const K& k, const V& v) { this->setitem(k, v); });
        if constexpr (std::is_constructible_v<K, NatPy::rt::Ref<NatPy::builtins::str>>) {
            for (const auto& kv : *kwargs) this->setitem(K(kv.first), kv.second);
        } else if (kwargs->len() != 0) {
            NatPy::rt::natpy_throw_type_error("keywords must be strings");
        }
        """)

    def setdefault(self, key: K, default: V) -> V:
        if self._natpy_has(key):
            return self[key]
        self[key] = default
        return default

    # NatPy's dict is unordered (collections.md §6), so the item removed is an
    # arbitrary one rather than CPython's last-inserted.
    def popitem(self) -> tuple[K, V]:
        if len(self) == 0:
            raise KeyError("popitem(): dictionary is empty")
        key: K = __emit_cpp__[K]("this->_storage.begin()->first")
        value: V = self[key]
        __emit_cpp__("(void)this->erase_key(key);")
        return key, value

    def __or__(self, other: dict[K, V]) -> dict[K, V]:
        result: dict[K, V] = self._natpy_copy()
        result.update(other)
        return result

    def __ior__(self, other: dict[K, V]) -> dict[K, V]:
        self.update(other)
        return self

    # CPython's real `dict.__eq__` is structural (same keys, and each key's
    # value compares equal too) and order-independent -- key membership
    # routes through this dict's own hash-table storage (keyed with
    # `PythonEquator`, collections.md's `MapStorage` alias), same as
    # `set.__eq__` above, but values still need an explicit comparator
    # since a value's type `V` may be a reference category with no plain
    # `==` operator support at this generic type-parameter level -- mirrors
    # `list[T].__eq__`'s own `PythonEquator` dispatch above. Declaring this
    # opts `dict[K, V]` into operators-dunders.md §8's "reference-class ==
    # dispatches to a declared __eq__ instead of falling back to identity"
    # rule; without it, `dict == dict` would be pointer identity.
    def __eq__(self, other: dict[K, V]) -> bool:
        if len(self) != len(other):
            return False
        for key in self:
            if key not in other:
                return False
            same: bool = False
            __emit_cpp__("same = NatPy::rt::PythonEquator{}(this->getitem(key), other->getitem(key));")
            if not same:
                return False
        return True

    @__noexcept__
    def __iter__(self) -> _Iterator[K]:
        return __emit_cpp__[_Iterator[K]]("NatPy::rt::natpy_make_ref<_dict_iterator<K, V>>(NatPy::rt::natpy_self_ref(this))")


class _dict_iterator[K, V](_Iterator[K]):

    __emit_cpp__("protected: NatPy::rt::DictCursor<dict<K, V>> _at;")
    __emit_cpp__("public: explicit _dict_iterator(NatPy::rt::Ref<dict<K, V>> source) : _at(std::move(source)) {}")

    def __iter__(self) -> _Iterator[K]:
        return self

    def __next__(self) -> bool:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[bool]("this->_at.advance()")

    def __value__(self) -> K:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[K]("this->_at.entry().first")


class _dict_value_iterator[K, V](_Iterator[V]):

    __emit_cpp__("protected: NatPy::rt::DictCursor<dict<K, V>> _at;")
    __emit_cpp__("public: explicit _dict_value_iterator(NatPy::rt::Ref<dict<K, V>> source) : _at(std::move(source)) {}")

    def __iter__(self) -> _Iterator[V]:
        return self

    def __next__(self) -> bool:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[bool]("this->_at.advance()")

    def __value__(self) -> V:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[V]("this->_at.entry().second")


class _dict_item_iterator[K, V](_Iterator[tuple[K, V]]):

    __emit_cpp__("protected: NatPy::rt::DictCursor<dict<K, V>> _at;")
    __emit_cpp__("public: explicit _dict_item_iterator(NatPy::rt::Ref<dict<K, V>> source) : _at(std::move(source)) {}")

    def __iter__(self) -> _Iterator[tuple[K, V]]:
        return self

    def __next__(self) -> bool:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[bool]("this->_at.advance()")

    def __value__(self) -> tuple[K, V]:
        """This method is a deviation from the standard Python iterator protocol."""
        return __emit_cpp__[tuple[K, V]]("std::tuple<K, V>(this->_at.entry().first, this->_at.entry().second)")


@final
class _dict_keys[K, V](_KeysView[K]):
    _of: dict[K, V]

    def __init__(self, of: dict[K, V]) -> None:
        self._of = of

    @__noexcept__
    def __iter__(self) -> _Iterator[K]:
        return __emit_cpp__[_Iterator[K]]("NatPy::rt::natpy_make_ref<_dict_iterator<K, V>>(this->_of)")

    def __len__(self) -> int:
        return len(self._of)

    def __contains__(self, x: object) -> bool:
        return x in self._of

    def __repr__(self) -> str:
        return "dict_keys([" + ", ".join([repr(x) for x in self]) + "])"


@final
class _dict_values[K, V](_ValuesView[V]):
    _of: dict[K, V]

    def __init__(self, of: dict[K, V]) -> None:
        self._of = of

    @__noexcept__
    def __iter__(self) -> _Iterator[V]:
        return __emit_cpp__[_Iterator[V]]("NatPy::rt::natpy_make_ref<_dict_value_iterator<K, V>>(this->_of)")

    def __len__(self) -> int:
        return len(self._of)

    def __contains__(self, x: object) -> bool:
        return any(x == v for v in self)

    def __repr__(self) -> str:
        return "dict_values([" + ", ".join([repr(x) for x in self]) + "])"


@final
class _dict_items[K, V](_ItemsView[K, V]):
    _of: dict[K, V]

    def __init__(self, of: dict[K, V]) -> None:
        self._of = of

    @__noexcept__
    def __iter__(self) -> _Iterator[tuple[K, V]]:
        return __emit_cpp__[_Iterator[tuple[K, V]]]("NatPy::rt::natpy_make_ref<_dict_item_iterator<K, V>>(this->_of)")

    def __len__(self) -> int:
        return len(self._of)

    def __contains__(self, x: object) -> bool:
        return any(x == entry for entry in self)

    def __repr__(self) -> str:
        return "dict_items([" + ", ".join([repr(x) for x in self]) + "])"


# --- _OrderedDict -------------------------------------------------------

@final
class _OrderedDict[K, V](_MutableMapping[K, V]):
    _data: dict[K, V]
    _keys: list[K]

    __emit_cpp__("""
    public: template <typename X> bool natpy_contains(const X& x) { return this->_data->natpy_contains(x); }
    public: bool natpy_dynamic_percent_mapping(const std::string& key, NatPy::rt::NatpyPercentArg& out) override {
        return this->_data->natpy_dynamic_percent_mapping(key, out);
    }
    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) const {
        for (const K& key : *this->_keys) {
            NatPy::rt::natpy_put_item(sink, key);
            NatPy::rt::natpy_put_item(sink, this->_data->getitem(key));
        }
        return NatPy::rt::NatpyItems::OrderedMapping;
    }
    """)

    def __init__(self, iterable: _Iterable[tuple[K, V]] | None = None) -> None:
        self._data = dict()
        self._keys = list()
        if iterable is not None:
            for key, value in iterable:
                self[key] = value

    def __setitem__(self, key: K, value: V) -> None:
        if not self._data._natpy_has(key):
            self._keys.append(key)
        self._data[key] = value

    def __getitem__(self, key: K) -> V:
        return self._data[key]

    def __delitem__(self, key: K) -> None:
        if not self._data._natpy_has(key):
            __emit_cpp__("NatPy::rt::natpy_throw_key_error(key);")
        __emit_cpp__("this->_data->erase_key(key);")
        self._keys.remove(key)

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def _natpy_has(self, key: K) -> bool:
        return self._data._natpy_has(key)

    @final
    def _natpy_get(self, key: K) -> V | None:
        return self._data._natpy_get(key)

    @final
    def _natpy_get_or(self, key: K, default_value: V) -> V:
        return self._data._natpy_get_or(key, default_value)

    def __len__(self) -> int:
        return len(self._data)

    def __eq__(self, other: _OrderedDict[K, V]) -> bool:
        return self._keys == other._keys and self._data == other._data

    # `get` is inherited unchanged from `_Mapping[K, V]` (`@final`) -- see dict's own comment.

    # Same call shapes as dict.pop (see its docstring).
    def pop(self, key: K, default_value: V | None = None) -> V | None:
        if self._data._natpy_has(key):
            value: V = self._data[key]
            self.__delitem__(key)
            return value
        return default_value

    def _natpy_pop_required(self, key: K) -> V:
        value: V = self._data[key]
        self.__delitem__(key)
        return value

    def setdefault(self, key: K, default: V) -> V:
        if self._data._natpy_has(key):
            return self._data[key]
        self[key] = default
        return default

    def update[M = object](self, other: M | None = None, /, **kwargs: V) -> None:
        __emit_cpp__("""
        NatPy::rt::natpy_for_each_update_pair<K, V>(other, [&](const K& k, const V& v) { this->__setitem__(k, v); });
        if constexpr (std::is_constructible_v<K, NatPy::rt::Ref<NatPy::builtins::str>>) {
            for (const auto& kv : *kwargs) this->__setitem__(K(kv.first), kv.second);
        } else if (kwargs->len() != 0) {
            NatPy::rt::natpy_throw_type_error("keywords must be strings");
        }
        """)

    @final
    def _natpy_keys(self) -> _KeysView[K]:
        return _mapping_keys[K, V](self)

    @final
    def _natpy_values(self) -> _ValuesView[V]:
        return _mapping_values[K, V](self)

    @final
    def _natpy_items(self) -> _ItemsView[K, V]:
        return _mapping_items[K, V](self)

    def clear(self) -> None:
        self._data.clear()
        self._keys.clear()

    def copy(self) -> _OrderedDict[K, V]:
        result: _OrderedDict[K, V] = _OrderedDict()
        for k in self._keys:
            result[k] = self._data[k]
        return result

    def __repr__(self) -> str:
        __emit_cpp__("const NatPy::rt::NatpyReprGuard guard(this);")
        if __emit_cpp__[bool]("guard.inside_itself()"):
            return "..."
        return "OrderedDict({" + ", ".join([f"{k!r}: {self._data[k]!r}" for k in self._keys]) + "})"

    def __iter__(self) -> _Iterator[K]:
        return self._keys.__iter__()

    def __reversed__(self) -> _Iterator[K]:
        return self._keys.__reversed__()

    # `last=True` (the default): move `key` to the end (most-recently-
    # inserted position), matching CPython's own default. `last=False`
    # moves it to the front instead.
    def move_to_end(self, key: K, last: bool = True) -> None:
        if not self._data._natpy_has(key):
            __emit_cpp__("NatPy::rt::natpy_throw_key_error(key);")
        self._keys.remove(key)
        if last:
            self._keys.append(key)
        else:
            self._keys.insert(0, key)

    # `last=True` (the default): pop the most-recently-inserted entry
    # (LIFO), matching CPython's own default. `last=False` pops the
    # earliest-inserted entry instead (FIFO).
    def popitem(self, last: bool = True) -> tuple[K, V]:
        if len(self._keys) == 0:
            raise KeyError("dictionary is empty")
        key: K = self._keys[-1] if last else self._keys[0]
        value: V = self._data[key]
        self.__delitem__(key)
        return key, value


# --- set / frozenset --------------------------------------------------------

class _MutableSet[T](_Set[T]):
    """CPython's `collections.abc.MutableSet`: a `Set` elements can be added to and removed from.
    `set` implements it; `frozenset` does not. Pure abstract -- an interface `set` implements
    alongside its `_BaseSet` storage base (classes-inheritance.md: one class base, any number of
    interfaces) -- so CPython's `remove`/`pop`/`clear` mixins are abstract members here."""

    @abstractmethod
    def add(self, element: T) -> None: ...

    @abstractmethod
    def discard(self, element: T) -> None: ...

    @abstractmethod
    def remove(self, element: T) -> None: ...

    @abstractmethod
    def pop(self) -> T: ...

    @abstractmethod
    def clear(self) -> None: ...


class _BaseSet[T](_Set[T]):
    """The storage and read-only surface `set` and `frozenset` share (both are an
    `AbstractSet`, `_Set`): two siblings, neither a subclass of the other, so a frozenset
    is never assignable where a (mutable) set is expected. Each sibling declares
    its own self-typed methods (`copy`, `union`, the operators, ...) so every
    result keeps the receiver's own type, as in CPython: `frozenset | set` is a
    frozenset. Not part of `builtins`' public surface."""

    __emit_cpp__("""
    protected: NatPy::rt::SetStorage<T> _storage;

#if defined(NATPY_RT_NO_GC)
    public: void insert_item(const T& item) { this->_storage.insert(item); }
#else
    public: void insert_item(const T& item) { this->_storage.insert_or_assign(item, natpy_rt_detail::GcSetMarker{}); }
#endif

    // Room for `n` elements: a source whose length is known (`set(range(n))`).
    public: void natpy_reserve(size_t n) { NatPy::rt::natpy_hashed_reserve(this->_storage, n); }

    public: bool erase_item(const T& item) { return this->_storage.erase(item) > 0; }

    public: size_t len() const { return this->_storage.size(); }

    public: auto begin() { return NatPy::rt::natpy_set_storage_begin(this->_storage); }
    public: auto end() { return NatPy::rt::natpy_set_storage_end(this->_storage); }

    public: NatPy::rt::NatpyItems natpy_put_items(NatPy::rt::NatpyItemSink& sink) {
        for (const T& item : *this) NatPy::rt::natpy_put_item(sink, item);
        return NatPy::rt::NatpyItems::Set;
    }

    // `x in s` for an operand of any static type (operators-dunders.md §5b): an
    // exact-type key hashes straight in; anything else is looked up as the `T` it
    // holds at runtime, else compared by Python `==` against same-hash elements.
    public: template <typename X> bool natpy_contains(const X& x) {
        if constexpr (std::is_same_v<X, T>) {
            return this->_storage.find(x) != this->_storage.end();
        } else {
            if (std::optional<T> key = NatPy::rt::natpy_lookup_key<T>(x)) {
                return this->_storage.find(*key) != this->_storage.end();
            }
            return NatPy::rt::natpy_hashed_cross_contains<T>(this->begin(), this->end(), x);
        }
    }

    public: template <typename S> void natpy_insert_all(const S& src) {
        for (auto it = src->begin(); it != src->end(); ++it) this->insert_item(*it);
    }
    """)

    def __len__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->len())")

    def __bool__(self) -> bool:
        return __emit_cpp__[bool]("this->len() != 0")

    def __contains__(self, x: object) -> bool:
        return __emit_cpp__[bool]("this->natpy_contains(x)")

    def __iter__(self) -> _Iterator[T]:
        return __emit_cpp__[_Iterator[T]]("NatPy::rt::natpy_make_ref<_set_iterator<T>>(NatPy::rt::natpy_self_ref(this))")

    # `{1, 2}` -- the element list both reprs wrap (`set()` / `frozenset({...})`).
    @final
    def _repr_elements(self) -> str:
        return "{" + ", ".join([repr(item) for item in self]) + "}"

    def isdisjoint(self, other: _Iterable[T]) -> bool:
        for item in other:
            if __emit_cpp__[bool]("this->natpy_contains(item)"):
                return False
        return True

    def issubset(self, other: _Iterable[T]) -> bool:
        return self._natpy_issubset(other)

    # The set operations below share these helpers.
    @final
    def _natpy_issubset(self, other: _Iterable[T]) -> bool:
        o: _BaseSet[T] = _as_base_set(other)
        return __emit_cpp__[bool]("""[&]() -> bool {
            if (this->len() > o->len()) return false;
            for (auto it = this->begin(); it != this->end(); ++it) {
                if (!o->natpy_contains(*it)) return false;
            }
            return true;
        }()""")

    def issuperset(self, other: _Iterable[T]) -> bool:
        for item in other:
            if not __emit_cpp__[bool]("this->natpy_contains(item)"):
                return False
        return True

    # Set equality and the subset partial order, across `set`/`frozenset` alike.
    def __eq__(self, other: _BaseSet[T]) -> bool:
        return __emit_cpp__[bool]("this->len() == other->len() && this->_natpy_issubset(other)")

    def __le__(self, other: _BaseSet[T]) -> bool:
        return self._natpy_issubset(other)

    def __lt__(self, other: _BaseSet[T]) -> bool:
        return __emit_cpp__[bool]("this->len() < other->len() && this->_natpy_issubset(other)")

    def __ge__(self, other: _BaseSet[T]) -> bool:
        return other._natpy_issubset(self)

    def __gt__(self, other: _BaseSet[T]) -> bool:
        return __emit_cpp__[bool]("this->len() > other->len() && other->_natpy_issubset(NatPy::rt::natpy_self_ref(this))")

    # The algebra both siblings build their own-typed results with.
    @final
    def _fill_union(self, result: _BaseSet[T], others: list[_Iterable[T]]) -> None:
        __emit_cpp__("result->natpy_insert_all(NatPy::rt::natpy_self_ref(this));")
        for o in others:
            for item in o:
                __emit_cpp__("result->insert_item(item);")

    @final
    def _fill_intersection(self, result: _BaseSet[T], others: list[_Iterable[T]]) -> None:
        sets: list[_BaseSet[T]] = [_as_base_set(o) for o in others]
        for item in self:
            keep: bool = True
            for s in sets:
                if not __emit_cpp__[bool]("s->natpy_contains(item)"):
                    keep = False
                    break
            if keep:
                __emit_cpp__("result->insert_item(item);")

    @final
    def _fill_difference(self, result: _BaseSet[T], others: list[_Iterable[T]]) -> None:
        sets: list[_BaseSet[T]] = [_as_base_set(o) for o in others]
        for item in self:
            keep: bool = True
            for s in sets:
                if __emit_cpp__[bool]("s->natpy_contains(item)"):
                    keep = False
                    break
            if keep:
                __emit_cpp__("result->insert_item(item);")

    @final
    def _fill_symmetric_difference(self, result: _BaseSet[T], other: _Iterable[T]) -> None:
        o: _BaseSet[T] = _as_base_set(other)
        __emit_cpp__("""
        for (auto it = this->begin(); it != this->end(); ++it) {
            if (!o->natpy_contains(*it)) result->insert_item(*it);
        }
        for (auto it = o->begin(); it != o->end(); ++it) {
            if (!this->natpy_contains(*it)) result->insert_item(*it);
        }
        """)


# `[it]` as the `list[Iterable[T]]` the set algebra helpers take (a one-operand `|`, `&=`, ...).
def _one_iterable[T](it: _Iterable[T]) -> list[_Iterable[T]]:
    out: list[_Iterable[T]] = []
    out.append(it)
    return out


# `it` as a set to test membership against: itself when it already is one, else
# a fresh set of its elements (CPython's own set algebra does the same).
def _as_base_set[T](it: _Iterable[T]) -> _BaseSet[T]:
    if isinstance(it, _BaseSet[T]):
        return it
    return set[T](it)


@final
class set[T](_BaseSet[T], _MutableSet[T]):
    __emit_cpp__("""
    public: using natpy_item = T;
    public: explicit set(std::initializer_list<T> init) {
        for (const T& item : init) this->insert_item(item);
    }
    """)

    def __init__(self, iterable: _Iterable[T] | None = None) -> None:
        if iterable is not None:
            for item in iterable:
                __emit_cpp__("this->insert_item(item);")

    def __repr__(self) -> str:
        if len(self) == 0:
            return "set()"
        return self._repr_elements()

    def add(self, element: T) -> None:
        __emit_cpp__("this->insert_item(element);")

    def discard(self, element: T) -> None:
        __emit_cpp__("this->erase_item(element);")

    def remove(self, element: T) -> None:
        __emit_cpp__("if (!this->erase_item(element)) NatPy::rt::natpy_throw_key_error(element);")

    def pop(self) -> T:
        if len(self) == 0:
            raise KeyError("pop from an empty set")
        item: T = __emit_cpp__[T]("*this->begin()")
        __emit_cpp__("this->erase_item(item);")
        return item

    @__noexcept__
    def clear(self) -> None:
        __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")

    def copy(self) -> set[T]:
        result: set[T] = set()
        __emit_cpp__("result->natpy_insert_all(NatPy::rt::natpy_self_ref(this));")
        return result

    def union(self, *others: _Iterable[T]) -> set[T]:
        result: set[T] = set()
        self._fill_union(result, others)
        return result

    def intersection(self, *others: _Iterable[T]) -> set[T]:
        result: set[T] = set()
        self._fill_intersection(result, others)
        return result

    def difference(self, *others: _Iterable[T]) -> set[T]:
        result: set[T] = set()
        self._fill_difference(result, others)
        return result

    def symmetric_difference(self, other: _Iterable[T]) -> set[T]:
        result: set[T] = set()
        self._fill_symmetric_difference(result, other)
        return result

    def update(self, *others: _Iterable[T]) -> None:
        self._natpy_update(others)

    def intersection_update(self, *others: _Iterable[T]) -> None:
        self._natpy_intersection_update(others)

    def difference_update(self, *others: _Iterable[T]) -> None:
        self._natpy_difference_update(others)

    def symmetric_difference_update(self, other: _Iterable[T]) -> None:
        self._natpy_symmetric_difference_update(other)

    # What the named `*_update` methods and the in-place operators share.
    @final
    def _natpy_update(self, others: list[_Iterable[T]]) -> None:
        for o in others:
            for item in o:
                __emit_cpp__("this->insert_item(item);")

    @final
    def _natpy_intersection_update(self, others: list[_Iterable[T]]) -> None:
        kept: set[T] = set()
        self._fill_intersection(kept, others)
        __emit_cpp__("NatPy::rt::natpy_clear(this->_storage); this->natpy_insert_all(kept);")

    @final
    def _natpy_difference_update(self, others: list[_Iterable[T]]) -> None:
        for o in others:
            if o is self:
                __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")
                return
            for item in o:
                __emit_cpp__("this->erase_item(item);")

    @final
    def _natpy_symmetric_difference_update(self, other: _Iterable[T]) -> None:
        o: _BaseSet[T] = _as_base_set(other)
        if o is self:
            __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")
            return
        __emit_cpp__("""
        for (auto it = o->begin(); it != o->end(); ++it) {
            if (!this->erase_item(*it)) this->insert_item(*it);
        }
        """)

    def __or__(self, other: _BaseSet[T]) -> set[T]:
        result: set[T] = set()
        self._fill_union(result, _one_iterable(other))
        return result

    def __and__(self, other: _BaseSet[T]) -> set[T]:
        result: set[T] = set()
        self._fill_intersection(result, _one_iterable(other))
        return result

    def __sub__(self, other: _BaseSet[T]) -> set[T]:
        result: set[T] = set()
        self._fill_difference(result, _one_iterable(other))
        return result

    def __xor__(self, other: _BaseSet[T]) -> set[T]:
        result: set[T] = set()
        self._fill_symmetric_difference(result, other)
        return result

    def __ior__(self, other: _BaseSet[T]) -> set[T]:
        self._natpy_update(_one_iterable(other))
        return self

    def __iand__(self, other: _BaseSet[T]) -> set[T]:
        self._natpy_intersection_update(_one_iterable(other))
        return self

    def __isub__(self, other: _BaseSet[T]) -> set[T]:
        self._natpy_difference_update(_one_iterable(other))
        return self

    def __ixor__(self, other: _BaseSet[T]) -> set[T]:
        self._natpy_symmetric_difference_update(other)
        return self


class _set_iterator[T](_Iterator[T]):

    __emit_cpp__("""
    protected: NatPy::rt::Ref<_BaseSet<T>> _source;
#if defined(NATPY_RT_NO_GC)
    protected: typename NatPy::rt::SetStorage<T>::iterator _it;
#else
    protected: natpy_rt_detail::GcSetIterator<typename NatPy::rt::SetStorage<T>::iterator> _it;
#endif
    protected: bool _started = false;

    public: explicit _set_iterator(NatPy::rt::Ref<_BaseSet<T>> source) : _source(std::move(source)), _it(_source->begin()) {}
    """)

    def __iter__(self) -> _Iterator[T]:
        return self

    def __next__(self) -> bool:
        __emit_cpp__("""
        if (this->_started) {
            if (this->_it != this->_source->end()) ++this->_it;
        } else {
            this->_started = true;
        }
        return this->_it != this->_source->end();
        """)

    def __value__(self) -> T:
        return __emit_cpp__[T]("*this->_it")


# Immutable: no mutator exists on the class at all (collections.md §7), and every
# operation that builds a new set builds a frozenset -- its own construction is the
# only place its storage is ever written.
@final
class frozenset[T](_BaseSet[T]):
    __emit_cpp__("""
    public: using natpy_item = T;
    public: explicit frozenset(std::initializer_list<T> init) {
        for (const T& item : init) this->insert_item(item);
    }
    """)

    # The bare `frozenset(iterable)` is built as a display instead (emit_source.cpp); `frozenset[T](iterable)`,
    # `builtins.frozenset(iterable)` and an alias's call run this.
    def __init__(self, iterable: _Iterable[T] | None = None) -> None:
        if iterable is not None:
            for item in iterable:
                __emit_cpp__("this->insert_item(item);")

    def __repr__(self) -> str:
        if len(self) == 0:
            return "frozenset()"
        return "frozenset(" + self._repr_elements() + ")"

    def copy(self) -> frozenset[T]:
        return self

    def union(self, *others: _Iterable[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_union(result, others)
        return result

    def intersection(self, *others: _Iterable[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_intersection(result, others)
        return result

    def difference(self, *others: _Iterable[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_difference(result, others)
        return result

    def symmetric_difference(self, other: _Iterable[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_symmetric_difference(result, other)
        return result

    def __or__(self, other: _BaseSet[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_union(result, _one_iterable(other))
        return result

    def __and__(self, other: _BaseSet[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_intersection(result, _one_iterable(other))
        return result

    def __sub__(self, other: _BaseSet[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_difference(result, _one_iterable(other))
        return result

    def __xor__(self, other: _BaseSet[T]) -> frozenset[T]:
        result: frozenset[T] = frozenset()
        self._fill_symmetric_difference(result, other)
        return result

    # Order-independent, so equal frozensets (and a frozenset equal to a set)
    # hash alike.
    def __hash__(self) -> int:
        __emit_cpp__("""
        std::size_t seed = 0;
        for (auto it = this->begin(); it != this->end(); ++it) {
            seed ^= NatPy::rt::natpy_hash(*it) * 0x9e3779b97f4a7c15ULL;
        }
        return static_cast<int64_t>(seed);
        """)


# --- bytes / bytearray ------------------------------------------------------

def _check_byte(value: int) -> None:
    if value < 0 or value > 255:
        raise ValueError("byte must be in range(0, 256)")


class _ByteSeq(_Sequence[int]):
    """The read-only behavior `bytes` and `bytearray` share, over one packed
    `std::vector<uint8_t>`. The two are siblings (as in CPython): neither
    converts to the other, and only `bytearray` declares mutators.

    Every algorithm lives here once as a private helper (`_upper`, `_split`,
    ...) that builds a `bytes`; the public method of each sibling forwards to
    it and wraps the result in its own kind, since a reference class has no
    covariant return type. The vector is a plain member with no traced
    pointers, so it is sound inside a GC-managed object under both
    memory-model backends (collections.md §8)."""

    __emit_cpp__("""
    protected: std::vector<uint8_t> _storage;

    public: using natpy_vec = std::vector<uint8_t>;

    public: size_t len() const { return _storage.size(); }
    public: const std::vector<uint8_t>& natpy_storage() const { return _storage; }
    // A frozen region's hoisted storage (refcount-elision.md Phase 3f).
    public: const uint8_t* natpy_cdata() const { return _storage.data(); }
    public: uint8_t* natpy_data() { return _storage.data(); }
    public: void natpy_assign_bytes(const uint8_t* data, size_t n) { _storage.assign(data, data + n); }
    public: void natpy_push_byte(uint8_t b) { _storage.push_back(b); }
    public: void natpy_adopt(std::vector<uint8_t>&& v) { _storage = std::move(v); }

    // The buffer's bytes are the payload of a `%b`/`%s` operand of a bytes `%`.
    public: bool natpy_dynamic_bytes_payload(std::string& out) const override {
        out.assign(reinterpret_cast<const char*>(_storage.data()), _storage.size());
        return true;
    }

    public: int64_t natpy_byte_at(int64_t index, const char* what) const {
        size_t i = NatPy::rt::natpy_normalize_and_check_index(index, _storage.size(), what);
        return static_cast<int64_t>(_storage[i]);
    }

    // The bytes a slice selects, in slice order.
    public: std::vector<uint8_t> natpy_slice_bytes(const NatPy::rt::Slice& slice) const {
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, static_cast<int64_t>(_storage.size()));
        std::vector<uint8_t> out;
        out.reserve(static_cast<size_t>(r.length));
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            out.push_back(_storage[static_cast<size_t>(curr)]);
            curr += r.step;
        }
        return out;
    }

    // CPython's `repr` body: printable ASCII as is, `\\t \\n \\r \\\\` and `\\xHH` escapes, and the
    // quote that needs the fewest escapes.
    public: std::string natpy_repr_quoted() const {
        bool has_single = false;
        bool has_double = false;
        for (uint8_t b : _storage) {
            if (b == '\\'') has_single = true;
            else if (b == '"') has_double = true;
        }
        const char quote = (has_single && !has_double) ? '"' : '\\'';
        static const char* const hex_digits = "0123456789abcdef";
        std::string out;
        out.reserve(_storage.size() + 8);
        out.push_back(quote);
        for (uint8_t b : _storage) {
            if (b == static_cast<uint8_t>(quote) || b == '\\\\') {
                out.push_back('\\\\');
                out.push_back(static_cast<char>(b));
            } else if (b == '\\t') {
                out += "\\\\t";
            } else if (b == '\\n') {
                out += "\\\\n";
            } else if (b == '\\r') {
                out += "\\\\r";
            } else if (b < 0x20 || b >= 0x7f) {
                out += "\\\\x";
                out.push_back(hex_digits[b >> 4]);
                out.push_back(hex_digits[b & 15]);
            } else {
                out.push_back(static_cast<char>(b));
            }
        }
        out.push_back(quote);
        return out;
    }

    public: auto begin() const { return _storage.begin(); }
    public: auto end() const { return _storage.end(); }

    // ---- ASCII character classes (CPython's bytes methods are ASCII-only) ----
    public: static bool natpy_space(uint8_t c) { return c == 32 || (c >= 9 && c <= 13); }
    public: static bool natpy_lower_p(uint8_t c) { return c >= 97 && c <= 122; }
    public: static bool natpy_upper_p(uint8_t c) { return c >= 65 && c <= 90; }
    public: static bool natpy_alpha_p(uint8_t c) { return natpy_lower_p(c) || natpy_upper_p(c); }
    public: static bool natpy_digit_p(uint8_t c) { return c >= 48 && c <= 57; }
    public: static uint8_t natpy_to_lower(uint8_t c) { return natpy_upper_p(c) ? static_cast<uint8_t>(c + 32) : c; }
    public: static uint8_t natpy_to_upper(uint8_t c) { return natpy_lower_p(c) ? static_cast<uint8_t>(c - 32) : c; }

    // CPython's ADJUST_INDICES: `end` clamps to the length, negative bounds count from the
    // end, and `start` is left possibly past `end`.
    public: static void natpy_adjust(int64_t len, int64_t& start, int64_t& end) {
        if (end > len) {
            end = len;
        } else if (end < 0) {
            end += len;
            if (end < 0) end = 0;
        }
        if (start < 0) {
            start += len;
            if (start < 0) start = 0;
        }
    }

    public: static bool natpy_match_at(const natpy_vec& h, int64_t at, const uint8_t* n, int64_t nl) {
        return nl == 0 || std::equal(n, n + nl, h.begin() + at);
    }

    // mode 0 find, 1 rfind, 2 count
    public: static int64_t natpy_search(const natpy_vec& h, const uint8_t* n, int64_t nl, int64_t start, int64_t end, int mode) {
        natpy_adjust(static_cast<int64_t>(h.size()), start, end);
        if (mode == 2) {
            int64_t span = end - start;
            if (span < 0) return 0;
            if (nl == 0) return span + 1;
            int64_t total = 0;
            for (int64_t i = start; i + nl <= end;) {
                if (natpy_match_at(h, i, n, nl)) {
                    ++total;
                    i += nl;
                } else {
                    ++i;
                }
            }
            return total;
        }
        if (end - start < nl) return -1;
        if (mode == 0) {
            for (int64_t i = start; i + nl <= end; ++i) {
                if (natpy_match_at(h, i, n, nl)) return i;
            }
            return -1;
        }
        for (int64_t i = end - nl; i >= start; --i) {
            if (natpy_match_at(h, i, n, nl)) return i;
        }
        return -1;
    }

    public: static bool natpy_tailmatch(const natpy_vec& h, const natpy_vec& affix, int64_t start, int64_t end, bool at_end) {
        const int64_t len = static_cast<int64_t>(h.size());
        const int64_t sl = static_cast<int64_t>(affix.size());
        natpy_adjust(len, start, end);
        if (!at_end) {
            if (start > len - sl) return false;
        } else {
            if (end - start < sl || start > len) return false;
            if (end - sl > start) start = end - sl;
        }
        if (end - start < sl) return false;
        return natpy_match_at(h, start, affix.data(), sl);
    }

    // kind: 0 upper, 1 lower, 2 capitalize, 3 swapcase, 4 title
    public: static natpy_vec natpy_case(const natpy_vec& h, int kind) {
        natpy_vec out(h);
        bool prev_cased = false;
        for (size_t i = 0; i < out.size(); ++i) {
            uint8_t c = out[i];
            switch (kind) {
                case 0: out[i] = natpy_to_upper(c); break;
                case 1: out[i] = natpy_to_lower(c); break;
                case 2: out[i] = i == 0 ? natpy_to_upper(c) : natpy_to_lower(c); break;
                case 3: out[i] = natpy_lower_p(c) ? natpy_to_upper(c) : natpy_to_lower(c); break;
                default:
                    if (natpy_lower_p(c)) {
                        if (!prev_cased) out[i] = natpy_to_upper(c);
                        prev_cased = true;
                    } else if (natpy_upper_p(c)) {
                        if (prev_cased) out[i] = natpy_to_lower(c);
                        prev_cased = true;
                    } else {
                        prev_cased = false;
                    }
            }
        }
        return out;
    }

    // kind: 0 isalnum, 1 isalpha, 2 isascii, 3 isdigit, 4 islower, 5 isspace, 6 istitle, 7 isupper
    public: static bool natpy_predicate(const natpy_vec& h, int kind) {
        if (kind == 2) {
            for (uint8_t c : h) {
                if (c >= 128) return false;
            }
            return true;
        }
        if (h.empty()) return false;
        if (kind == 4 || kind == 7) {
            bool cased = false;
            for (uint8_t c : h) {
                if (kind == 4 ? natpy_upper_p(c) : natpy_lower_p(c)) return false;
                if (!cased && (kind == 4 ? natpy_lower_p(c) : natpy_upper_p(c))) cased = true;
            }
            return cased;
        }
        if (kind == 6) {
            bool cased = false;
            bool prev_cased = false;
            for (uint8_t c : h) {
                if (natpy_upper_p(c)) {
                    if (prev_cased) return false;
                    prev_cased = true;
                    cased = true;
                } else if (natpy_lower_p(c)) {
                    if (!prev_cased) return false;
                    prev_cased = true;
                    cased = true;
                } else {
                    prev_cased = false;
                }
            }
            return cased;
        }
        for (uint8_t c : h) {
            bool ok = kind == 0 ? (natpy_alpha_p(c) || natpy_digit_p(c))
                    : kind == 1 ? natpy_alpha_p(c)
                    : kind == 3 ? natpy_digit_p(c)
                                : natpy_space(c);
            if (!ok) return false;
        }
        return true;
    }

    // mode 0 both ends, 1 left, 2 right; a null `chars` strips ASCII whitespace.
    public: static natpy_vec natpy_strip(const natpy_vec& h, const natpy_vec* chars, int mode) {
        auto in_set = [&](uint8_t c) {
            if (chars == nullptr) return natpy_space(c);
            return std::find(chars->begin(), chars->end(), c) != chars->end();
        };
        size_t b = 0;
        size_t e = h.size();
        if (mode != 2) {
            while (b < e && in_set(h[b])) ++b;
        }
        if (mode != 1) {
            while (e > b && in_set(h[e - 1])) --e;
        }
        return natpy_vec(h.begin() + static_cast<int64_t>(b), h.begin() + static_cast<int64_t>(e));
    }

    // `[start, stop)` pieces of `h`. A null `sep` splits on ASCII whitespace runs; a
    // negative `maxsplit` is unlimited.
    public: static void natpy_split(const natpy_vec& h, const natpy_vec* sep, int64_t maxsplit, bool from_right,
                                    std::vector<std::pair<int64_t, int64_t>>& out) {
        const int64_t n = static_cast<int64_t>(h.size());
        if (maxsplit < 0) maxsplit = INT64_MAX;
        int64_t splits = 0;
        if (sep == nullptr) {
            if (!from_right) {
                int64_t i = 0;
                while (i < n) {
                    while (i < n && natpy_space(h[static_cast<size_t>(i)])) ++i;
                    if (i == n) break;
                    if (splits >= maxsplit) {
                        out.emplace_back(i, n);
                        break;
                    }
                    int64_t j = i;
                    while (j < n && !natpy_space(h[static_cast<size_t>(j)])) ++j;
                    out.emplace_back(i, j);
                    ++splits;
                    i = j;
                }
            } else {
                int64_t j = n;
                while (j > 0) {
                    while (j > 0 && natpy_space(h[static_cast<size_t>(j - 1)])) --j;
                    if (j == 0) break;
                    if (splits >= maxsplit) {
                        out.emplace_back(0, j);
                        break;
                    }
                    int64_t e = j;
                    while (j > 0 && !natpy_space(h[static_cast<size_t>(j - 1)])) --j;
                    out.emplace_back(j, e);
                    ++splits;
                }
                std::reverse(out.begin(), out.end());
            }
            return;
        }
        const int64_t sl = static_cast<int64_t>(sep->size());
        if (sl == 0) NatPy::rt::natpy_throw_value_error("empty separator");
        if (!from_right) {
            int64_t start = 0;
            int64_t i = 0;
            while (i + sl <= n && splits < maxsplit) {
                if (natpy_match_at(h, i, sep->data(), sl)) {
                    out.emplace_back(start, i);
                    i += sl;
                    start = i;
                    ++splits;
                } else {
                    ++i;
                }
            }
            out.emplace_back(start, n);
        } else {
            int64_t j = n;
            int64_t i = n - sl;
            while (i >= 0 && splits < maxsplit) {
                if (natpy_match_at(h, i, sep->data(), sl)) {
                    out.emplace_back(i + sl, j);
                    j = i;
                    i -= sl;
                    ++splits;
                } else {
                    --i;
                }
            }
            out.emplace_back(0, j);
            std::reverse(out.begin(), out.end());
        }
    }

    // Line breaks are `\\n`, `\\r` and `\\r\\n` only (not the wider set `str` knows).
    public: static void natpy_lines(const natpy_vec& h, bool keepends, std::vector<std::pair<int64_t, int64_t>>& out) {
        const int64_t n = static_cast<int64_t>(h.size());
        int64_t start = 0;
        int64_t i = 0;
        while (i < n) {
            uint8_t c = h[static_cast<size_t>(i)];
            if (c == 10 || c == 13) {
                int64_t eol = i;
                if (c == 13 && i + 1 < n && h[static_cast<size_t>(i + 1)] == 10) i += 2;
                else i += 1;
                out.emplace_back(start, keepends ? i : eol);
                start = i;
            } else {
                ++i;
            }
        }
        if (start < n) out.emplace_back(start, n);
    }

    public: static natpy_vec natpy_replace(const natpy_vec& h, const natpy_vec& old_v, const natpy_vec& new_v, int64_t count) {
        natpy_vec out;
        const int64_t n = static_cast<int64_t>(h.size());
        const int64_t ol = static_cast<int64_t>(old_v.size());
        int64_t done = 0;
        if (count == 0) return h;
        if (ol == 0) {
            for (int64_t i = 0; i <= n; ++i) {
                if (count < 0 || done < count) {
                    out.insert(out.end(), new_v.begin(), new_v.end());
                    ++done;
                }
                if (i < n) out.push_back(h[static_cast<size_t>(i)]);
            }
            return out;
        }
        int64_t i = 0;
        while (i < n) {
            if ((count < 0 || done < count) && i + ol <= n && natpy_match_at(h, i, old_v.data(), ol)) {
                out.insert(out.end(), new_v.begin(), new_v.end());
                i += ol;
                ++done;
            } else {
                out.push_back(h[static_cast<size_t>(i)]);
                ++i;
            }
        }
        return out;
    }

    // mode 0 center, 1 ljust, 2 rjust
    public: static natpy_vec natpy_justify(const natpy_vec& h, int64_t width, uint8_t fill, int mode) {
        const int64_t n = static_cast<int64_t>(h.size());
        if (width <= n) return h;
        const int64_t pad = width - n;
        const int64_t left = mode == 0 ? pad / 2 + (pad & width & 1) : (mode == 1 ? 0 : pad);
        natpy_vec out(static_cast<size_t>(left), fill);
        out.insert(out.end(), h.begin(), h.end());
        out.insert(out.end(), static_cast<size_t>(pad - left), fill);
        return out;
    }

    public: static natpy_vec natpy_zfill(const natpy_vec& h, int64_t width) {
        const int64_t n = static_cast<int64_t>(h.size());
        if (width <= n) return h;
        natpy_vec out;
        out.reserve(static_cast<size_t>(width));
        size_t from = 0;
        if (n > 0 && (h[0] == 43 || h[0] == 45)) {
            out.push_back(h[0]);
            from = 1;
        }
        out.insert(out.end(), static_cast<size_t>(width - n), 48);
        out.insert(out.end(), h.begin() + static_cast<int64_t>(from), h.end());
        return out;
    }

    public: static natpy_vec natpy_expandtabs(const natpy_vec& h, int64_t tabsize) {
        natpy_vec out;
        int64_t column = 0;
        for (uint8_t c : h) {
            if (c == 9) {
                if (tabsize > 0) {
                    int64_t fill = tabsize - (column % tabsize);
                    out.insert(out.end(), static_cast<size_t>(fill), 32);
                    column += fill;
                }
            } else {
                out.push_back(c);
                if (c == 10 || c == 13) column = 0;
                else ++column;
            }
        }
        return out;
    }

    public: static natpy_vec natpy_translate(const natpy_vec& h, const natpy_vec* table, const natpy_vec* drop) {
        if (table != nullptr && table->size() != 256) {
            NatPy::rt::natpy_throw_value_error("translation table must be 256 characters long");
        }
        natpy_vec out;
        out.reserve(h.size());
        for (uint8_t c : h) {
            if (drop != nullptr && std::find(drop->begin(), drop->end(), c) != drop->end()) continue;
            out.push_back(table != nullptr ? (*table)[c] : c);
        }
        return out;
    }

    // `sep` 0 means no separator. A positive `per_sep` groups from the right, a negative
    // one from the left, and a group as wide as the data adds no separator.
    public: static std::string natpy_hex(const natpy_vec& h, char sep, int64_t per_sep) {
        static const char* const digits = "0123456789abcdef";
        const int64_t n = static_cast<int64_t>(h.size());
        int64_t group = per_sep < 0 ? -per_sep : per_sep;
        if (sep == 0 || group == 0 || group >= n) sep = 0;
        std::string out;
        out.reserve(static_cast<size_t>(n) * 2 + (sep != 0 && n > 0 ? static_cast<size_t>(n / group) : 0));
        for (int64_t i = 0; i < n; ++i) {
            if (sep != 0 && i > 0) {
                bool boundary = per_sep > 0 ? ((n - i) % group == 0) : (i % group == 0);
                if (boundary) out.push_back(sep);
            }
            uint8_t b = h[static_cast<size_t>(i)];
            out.push_back(digits[b >> 4]);
            out.push_back(digits[b & 15]);
        }
        return out;
    }

    // Two hex digits per byte, ASCII whitespace allowed between bytes. On a bad digit,
    // `bad` is the codepoint offset CPython reports (-2: the digits ran out mid-byte) and the
    // result is false.
    public: static bool natpy_fromhex(std::string_view text, natpy_vec& out, int64_t& bad) {
        auto digit = [](unsigned char c) -> int {
            if (c >= 48 && c <= 57) return c - 48;
            if (c >= 97 && c <= 102) return c - 87;
            if (c >= 65 && c <= 70) return c - 55;
            return -1;
        };
        auto offset = [&](size_t byte_index) {
            int64_t cp = 0;
            for (size_t k = 0; k < byte_index && k < text.size(); ++k) {
                if ((static_cast<unsigned char>(text[k]) & 0xC0) != 0x80) ++cp;
            }
            return cp;
        };
        size_t i = 0;
        const size_t n = text.size();
        while (i < n) {
            if (natpy_space(static_cast<uint8_t>(text[i]))) {
                while (i < n && natpy_space(static_cast<uint8_t>(text[i]))) ++i;
                if (i >= n) break;
            }
            int top = digit(static_cast<unsigned char>(text[i]));
            if (top < 0) {
                bad = offset(i);
                return false;
            }
            ++i;
            if (i >= n) {
                bad = -2;
                return false;
            }
            int bot = digit(static_cast<unsigned char>(text[i]));
            if (bot < 0) {
                bad = offset(i);
                return false;
            }
            ++i;
            out.push_back(static_cast<uint8_t>((top << 4) | bot));
        }
        return true;
    }
    """)

    # `bytes()` is empty, `bytes(n)` is `n` zero bytes, `bytes(iterable_of_ints)` copies the values
    # and `bytes(text, encoding[, errors])` encodes. `None` is the only default every union arm can
    # share and doubles as "argument omitted" (an empty encoding name is a real, unknown encoding).

    def buffer_info(self) -> tuple[int, int]:
        """`(address, length)` of the packed bytes, as `array.array.buffer_info`: the address is valid only while this
        object is alive and unresized (collections.md §8 deviation)."""
        address: int = __emit_cpp__[int]("static_cast<int64_t>(reinterpret_cast<intptr_t>(this->_storage.data()))")
        return (address, len(self))

    def __init__(self, source: int | _Iterable[int] | str | None = None, encoding: str | None = None, errors: str | None = None) -> None:
        if source is None:
            if encoding is not None:
                raise TypeError("encoding without a string argument")
            if errors is not None:
                raise TypeError("errors without a string argument")
            return
        if isinstance(source, str):
            if encoding is None:
                raise TypeError("string argument without an encoding")
            handler: str = "strict"
            if errors is not None:
                handler = errors
            encoded: bytes = _encode_str(source, encoding, handler)
            __emit_cpp__("this->_storage = encoded->_storage;")
            return
        if encoding is not None:
            raise TypeError("encoding without a string argument")
        if errors is not None:
            raise TypeError("errors without a string argument")
        if isinstance(source, int):
            count: int = source
            if count < 0:
                raise ValueError("negative count")
            exhausted: bool = False
            __emit_cpp__("""
            try {
                this->_storage.assign(static_cast<size_t>(count), 0);
            } catch (...) {
                // std::bad_alloc or std::length_error: only the runtime's classifier may look at a C++ library
                // exception's class (exceptions.md §7).
                exhausted = true;
            }
            """)
            if exhausted:
                raise MemoryError("")
        elif isinstance(source, _ByteSeq):
            other: _ByteSeq = source
            __emit_cpp__("this->_storage = other->_storage;")
        else:
            items: _Iterable[int] = source
            for item in items:
                if item < 0 or item > 255:
                    if isinstance(self, bytearray):
                        raise ValueError("byte must be in range(0, 256)")
                    raise ValueError("bytes must be in range(0, 256)")
                __emit_cpp__("this->_storage.push_back(static_cast<uint8_t>(item));")

    def __len__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->len())")

    def __bool__(self) -> bool:
        return __emit_cpp__[bool]("!this->_storage.empty()")

    # `x in b`: an int in range(256), or a `bytes`/`bytearray` subsequence.
    def __contains__(self, key: object) -> bool:
        if isinstance(key, int):
            value: int = key
            _check_byte(value)
            return __emit_cpp__[bool](
                "std::find(this->_storage.begin(), this->_storage.end(), static_cast<uint8_t>(value)) != this->_storage.end()")
        if isinstance(key, _ByteSeq):
            needle: _ByteSeq = key
            return __emit_cpp__[bool](
                "needle->_storage.empty() || std::search(this->_storage.begin(), this->_storage.end(), "
                "needle->_storage.begin(), needle->_storage.end()) != this->_storage.end()")
        raise TypeError("a bytes-like object is required, not a non-bytes value")

    # Content equality, across the two siblings too (`b"ab" == bytearray(b"ab")`).
    def __eq__(self, other: _ByteSeq) -> bool:
        return __emit_cpp__[bool]("this->_storage == other->_storage")

    def __lt__(self, other: _ByteSeq) -> bool:
        return __emit_cpp__[bool]("this->_storage < other->_storage")

    def __le__(self, other: _ByteSeq) -> bool:
        return __emit_cpp__[bool]("this->_storage <= other->_storage")

    def __gt__(self, other: _ByteSeq) -> bool:
        return __emit_cpp__[bool]("this->_storage > other->_storage")

    def __ge__(self, other: _ByteSeq) -> bool:
        return __emit_cpp__[bool]("this->_storage >= other->_storage")

    def __iter__(self) -> _Iterator[int]:
        return _byteseq_iterator(self)

    def __reversed__(self) -> _Iterator[int]:
        i: int = len(self) - 1
        while i >= 0:
            yield __emit_cpp__[int]("static_cast<int64_t>(this->_storage[static_cast<size_t>(i)])")
            i -= 1

    # `sep` is one ASCII character (`str` or `bytes`); omitted, the digits run together.
    def hex(self, sep: str | _ByteSeq | None = None, bytes_per_sep: int = 1) -> str:
        if sep is None:
            return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(natpy_hex(this->_storage, 0, bytes_per_sep))")
        if isinstance(sep, str):
            text: str = sep
            if len(text) != 1:
                raise ValueError("sep must be length 1.")
            if ord(text) > 127:
                raise ValueError("sep must be ASCII.")
            return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(natpy_hex(this->_storage, text->bytes()[0], bytes_per_sep))")
        else:
            raw: _ByteSeq = sep
            if len(raw) != 1:
                raise ValueError("sep must be length 1.")
            if raw[0] > 127:
                raise ValueError("sep must be ASCII.")
            return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(natpy_hex(this->_storage, static_cast<char>(raw->_storage[0]), bytes_per_sep))")

    def decode(self, encoding: str = "utf-8", errors: str = "strict") -> str:
        return _decode_bytes(self, encoding, errors)

    # ---- search: `sub` is an int in range(256) or a bytes-like subsequence; the window
    # `start:stop` counts negative bounds from the end (CPython's ADJUST_INDICES).
    # mode 0 find, 1 rfind, 2 count
    def _search(self, sub: int | _ByteSeq, start: int, stop: int | None, mode: int) -> int:
        end: int = len(self)
        if stop is not None:
            end = stop
        if isinstance(sub, int):
            value: int = sub
            _check_byte(value)
            return __emit_cpp__[int]("""[&]() -> int64_t {
                uint8_t needle_byte = static_cast<uint8_t>(value);
                return natpy_search(this->_storage, &needle_byte, 1, start, end, mode);
            }()""")
        else:
            needle: _ByteSeq = sub
            return __emit_cpp__[int](
                "natpy_search(this->_storage, needle->_storage.data(), static_cast<int64_t>(needle->_storage.size()), start, end, mode)")

    def find(self, sub: int | _ByteSeq, start: int = 0, stop: int | None = None) -> int:
        return self._search(sub, start, stop, 0)

    def rfind(self, sub: int | _ByteSeq, start: int = 0, stop: int | None = None) -> int:
        return self._search(sub, start, stop, 1)

    # `count`/`index` take `object` (as `__contains__` does): a union parameter would make them an
    # overload set, which cannot hide `Sequence`'s generic mixins of the same names.
    def _search_any(self, sub: object, start: int, stop: int | None, mode: int) -> int:
        if isinstance(sub, int):
            value: int = sub
            return self._search(value, start, stop, mode)
        if isinstance(sub, _ByteSeq):
            needle: _ByteSeq = sub
            return self._search(needle, start, stop, mode)
        raise TypeError("argument should be integer or bytes-like object")

    def count(self, sub: object, start: int = 0, stop: int | None = None) -> int:
        return self._search_any(sub, start, stop, 2)

    def index(self, sub: object, start: int = 0, stop: int | None = None) -> int:
        found: int = self._search_any(sub, start, stop, 0)
        if found < 0:
            raise ValueError("subsection not found")
        return found

    def rindex(self, sub: int | _ByteSeq, start: int = 0, stop: int | None = None) -> int:
        found: int = self._search(sub, start, stop, 1)
        if found < 0:
            raise ValueError("subsection not found")
        return found

    def _tailmatch(self, affix: _ByteSeq, start: int, stop: int | None, at_end: bool) -> bool:
        end: int = len(self)
        if stop is not None:
            end = stop
        return __emit_cpp__[bool]("natpy_tailmatch(this->_storage, affix->_storage, start, end, at_end)")

    def startswith(self, prefix: _ByteSeq | tuple[_ByteSeq, ...], start: int = 0, stop: int | None = None) -> bool:
        if isinstance(prefix, _ByteSeq):
            return self._tailmatch(prefix, start, stop, False)
        else:
            for candidate in prefix:
                if self._tailmatch(candidate, start, stop, False):
                    return True
            return False

    def endswith(self, suffix: _ByteSeq | tuple[_ByteSeq, ...], start: int = 0, stop: int | None = None) -> bool:
        if isinstance(suffix, _ByteSeq):
            return self._tailmatch(suffix, start, stop, True)
        else:
            for candidate in suffix:
                if self._tailmatch(candidate, start, stop, True):
                    return True
            return False

    # ---- predicates
    def _predicate(self, kind: int) -> bool:
        return __emit_cpp__[bool]("natpy_predicate(this->_storage, kind)")

    def isalnum(self) -> bool:
        return self._predicate(0)

    def isalpha(self) -> bool:
        return self._predicate(1)

    def isascii(self) -> bool:
        return self._predicate(2)

    def isdigit(self) -> bool:
        return self._predicate(3)

    def islower(self) -> bool:
        return self._predicate(4)

    def isspace(self) -> bool:
        return self._predicate(5)

    def istitle(self) -> bool:
        return self._predicate(6)

    def isupper(self) -> bool:
        return self._predicate(7)

    # ---- transforms: each returns a `bytes`; the siblings' public methods wrap it.
    def _sub(self, start: int, stop: int) -> bytes:
        return __emit_cpp__[bytes](
            "bytes::natpy_of(std::vector<uint8_t>(this->_storage.begin() + start, this->_storage.begin() + stop))")

    def _case(self, kind: int) -> bytes:
        return __emit_cpp__[bytes]("bytes::natpy_of(natpy_case(this->_storage, kind))")

    def _justify(self, width: int, fillchar: _ByteSeq, mode: int) -> bytes:
        if len(fillchar) != 1:
            raise TypeError("argument 2 must be a byte string of length 1, not " + type(fillchar).__name__)
        return __emit_cpp__[bytes](
            "bytes::natpy_of(natpy_justify(this->_storage, width, fillchar->_storage[0], mode))")

    def _zfill(self, width: int) -> bytes:
        return __emit_cpp__[bytes]("bytes::natpy_of(natpy_zfill(this->_storage, width))")

    def _expandtabs(self, tabsize: int) -> bytes:
        return __emit_cpp__[bytes]("bytes::natpy_of(natpy_expandtabs(this->_storage, tabsize))")

    def _strip(self, chars: _ByteSeq | None, mode: int) -> bytes:
        if chars is None:
            return __emit_cpp__[bytes]("bytes::natpy_of(natpy_strip(this->_storage, nullptr, mode))")
        else:
            return __emit_cpp__[bytes]("bytes::natpy_of(natpy_strip(this->_storage, &chars->_storage, mode))")

    def _replace(self, old: _ByteSeq, repl: _ByteSeq, count: int) -> bytes:
        return __emit_cpp__[bytes]("bytes::natpy_of(natpy_replace(this->_storage, old->_storage, repl->_storage, count))")

    def _removeprefix(self, prefix: _ByteSeq) -> bytes:
        if self._tailmatch(prefix, 0, None, False):
            return self._sub(len(prefix), len(self))
        return self._sub(0, len(self))

    def _removesuffix(self, suffix: _ByteSeq) -> bytes:
        if len(suffix) > 0 and self._tailmatch(suffix, 0, None, True):
            return self._sub(0, len(self) - len(suffix))
        return self._sub(0, len(self))

    def _translate(self, table: _ByteSeq | None, drop: _ByteSeq | None) -> bytes:
        if table is None:
            if drop is None:
                return self._sub(0, len(self))
            else:
                return __emit_cpp__[bytes]("bytes::natpy_of(natpy_translate(this->_storage, nullptr, &drop->_storage))")
        else:
            if drop is None:
                return __emit_cpp__[bytes]("bytes::natpy_of(natpy_translate(this->_storage, &table->_storage, nullptr))")
            else:
                return __emit_cpp__[bytes]("bytes::natpy_of(natpy_translate(this->_storage, &table->_storage, &drop->_storage))")

    def _join(self, parts: _Iterable[_ByteSeq]) -> bytes:
        result: bytes = bytes()
        first: bool = True
        for part in parts:
            if not first:
                __emit_cpp__("result->_storage.insert(result->_storage.end(), this->_storage.begin(), this->_storage.end());")
            first = False
            __emit_cpp__("result->_storage.insert(result->_storage.end(), part->_storage.begin(), part->_storage.end());")
        return result

    def _pieces(self, sep: _ByteSeq | None, maxsplit: int, from_right: bool) -> list[bytes]:
        result: list[bytes] = []
        bounds: list[int] = []
        if sep is None:
            __emit_cpp__("""
            std::vector<std::pair<int64_t, int64_t>> spans;
            natpy_split(this->_storage, nullptr, maxsplit, from_right, spans);
            for (const auto& p : spans) { bounds->append(p.first); bounds->append(p.second); }
            """)
        else:
            __emit_cpp__("""
            std::vector<std::pair<int64_t, int64_t>> spans;
            natpy_split(this->_storage, &sep->_storage, maxsplit, from_right, spans);
            for (const auto& p : spans) { bounds->append(p.first); bounds->append(p.second); }
            """)
        i: int = 0
        while i < len(bounds):
            result.append(self._sub(bounds[i], bounds[i + 1]))
            i += 2
        return result

    def _split(self, sep: _ByteSeq | None, maxsplit: int) -> list[bytes]:
        return self._pieces(sep, maxsplit, False)

    def _rsplit(self, sep: _ByteSeq | None, maxsplit: int) -> list[bytes]:
        return self._pieces(sep, maxsplit, True)

    def _splitlines(self, keepends: bool) -> list[bytes]:
        result: list[bytes] = []
        bounds: list[int] = []
        __emit_cpp__("""
        std::vector<std::pair<int64_t, int64_t>> spans;
        natpy_lines(this->_storage, keepends, spans);
        for (const auto& p : spans) { bounds->append(p.first); bounds->append(p.second); }
        """)
        i: int = 0
        while i < len(bounds):
            result.append(self._sub(bounds[i], bounds[i + 1]))
            i += 2
        return result

    def _partition(self, sep: _ByteSeq) -> tuple[bytes, bytes, bytes]:
        if len(sep) == 0:
            raise ValueError("empty separator")
        at: int = self._search(sep, 0, None, 0)
        if at < 0:
            return self._sub(0, len(self)), bytes(), bytes()
        return self._sub(0, at), sep._sub(0, len(sep)), self._sub(at + len(sep), len(self))

    def _rpartition(self, sep: _ByteSeq) -> tuple[bytes, bytes, bytes]:
        if len(sep) == 0:
            raise ValueError("empty separator")
        at: int = self._search(sep, 0, None, 1)
        if at < 0:
            return bytes(), bytes(), self._sub(0, len(self))
        return self._sub(0, at), sep._sub(0, len(sep)), self._sub(at + len(sep), len(self))


class _byteseq_iterator(_Iterator[int]):
    _source: _ByteSeq
    _index: int

    def __init__(self, source: _ByteSeq) -> None:
        self._source = source
        self._index = -1

    def __iter__(self) -> _Iterator[int]:
        return self

    def __next__(self) -> bool:
        self._index = self._index + 1
        return self._index < len(self._source)

    def __value__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->_source->natpy_storage()[static_cast<size_t>(this->_index)])")


@final
class bytes(_ByteSeq):
    # A subscript read is the native `getitem` (emit_source.cpp); these are the dunders a
    # `Sequence[int]`-typed receiver reaches.
    __emit_cpp__("""
    public: int64_t getitem(int64_t index) const { return this->natpy_byte_at(index, "index out of range"); }
    public: NatPy::rt::Ref<bytes> getitem(const NatPy::rt::Slice& slice) const {
        auto out = NatPy::rt::natpy_make_ref<bytes>();
        out->_storage = this->natpy_slice_bytes(slice);
        return out;
    }
    public: static NatPy::rt::Ref<bytes> natpy_of(std::vector<uint8_t>&& v) {
        auto out = NatPy::rt::natpy_make_ref<bytes>();
        out->_storage = std::move(v);
        return out;
    }
    """)

    @overload
    def __getitem__(self, index: int) -> int: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> int: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[int]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> int | _Sequence[int]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            return self[index]
        else:
            return self[index.__index__()]

    @__noexcept__
    def __repr__(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(std::string(\"b\") + this->natpy_repr_quoted())")

    @__noexcept__
    def __hash__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(NatPy::rt::natpy_hash_bytes(this->_storage.data(), this->_storage.size()))")

    def __add__(self, other: _ByteSeq) -> bytes:
        result: bytes = bytes()
        __emit_cpp__("""
        result->_storage.reserve(this->_storage.size() + other->natpy_storage().size());
        result->_storage.insert(result->_storage.end(), this->_storage.begin(), this->_storage.end());
        result->_storage.insert(result->_storage.end(), other->natpy_storage().begin(), other->natpy_storage().end());
        """)
        return result

    def __mul__(self, n: int) -> bytes:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, 1)") < 0:
            raise OverflowError("repeated bytes are too long")
        result: bytes = __emit_cpp__[bytes]("NatPy::rt::natpy_make_ref<bytes>()")
        if n > 0:
            __emit_cpp__("NatPy::rt::natpy_append_repeated(result->_storage, this->_storage, static_cast<size_t>(n));")
        return result

    def __rmul__(self, n: int) -> bytes:
        return self.__mul__(n)

    @staticmethod
    def fromhex(string: str) -> bytes:
        return _from_hex(string)

    @staticmethod
    def maketrans(frm: _ByteSeq, to: _ByteSeq) -> bytes:
        return _make_translation_table(frm, to)

    def upper(self) -> bytes:
        return self._case(0)

    def lower(self) -> bytes:
        return self._case(1)

    def capitalize(self) -> bytes:
        return self._case(2)

    def swapcase(self) -> bytes:
        return self._case(3)

    def title(self) -> bytes:
        return self._case(4)

    def center(self, width: int, fillchar: _ByteSeq = b" ") -> bytes:
        return self._justify(width, fillchar, 0)

    def ljust(self, width: int, fillchar: _ByteSeq = b" ") -> bytes:
        return self._justify(width, fillchar, 1)

    def rjust(self, width: int, fillchar: _ByteSeq = b" ") -> bytes:
        return self._justify(width, fillchar, 2)

    def zfill(self, width: int) -> bytes:
        return self._zfill(width)

    def expandtabs(self, tabsize: int = 8) -> bytes:
        return self._expandtabs(tabsize)

    def strip(self, chars: _ByteSeq | None = None) -> bytes:
        return self._strip(chars, 0)

    def lstrip(self, chars: _ByteSeq | None = None) -> bytes:
        return self._strip(chars, 1)

    def rstrip(self, chars: _ByteSeq | None = None) -> bytes:
        return self._strip(chars, 2)

    def replace(self, old: _ByteSeq, new: _ByteSeq, count: int = -1) -> bytes:
        return self._replace(old, new, count)

    def removeprefix(self, prefix: _ByteSeq) -> bytes:
        return self._removeprefix(prefix)

    def removesuffix(self, suffix: _ByteSeq) -> bytes:
        return self._removesuffix(suffix)

    def translate(self, table: _ByteSeq | None, delete: _ByteSeq | None = None) -> bytes:
        return self._translate(table, delete)

    def join(self, parts: _Iterable[_ByteSeq]) -> bytes:
        return self._join(parts)

    def split(self, sep: _ByteSeq | None = None, maxsplit: int = -1) -> list[bytes]:
        return self._split(sep, maxsplit)

    def rsplit(self, sep: _ByteSeq | None = None, maxsplit: int = -1) -> list[bytes]:
        return self._rsplit(sep, maxsplit)

    def splitlines(self, keepends: bool = False) -> list[bytes]:
        return self._splitlines(keepends)

    def partition(self, sep: _ByteSeq) -> tuple[bytes, bytes, bytes]:
        return self._partition(sep)

    def rpartition(self, sep: _ByteSeq) -> tuple[bytes, bytes, bytes]:
        return self._rpartition(sep)


def _wrap_pieces(pieces: list[bytes]) -> list[bytearray]:
    result: list[bytearray] = []
    for piece in pieces:
        result.append(bytearray(piece))
    return result


@final
class bytearray(_ByteSeq, _MutableSequence[int]):
    __emit_cpp__("""
    public: void natpy_extend_raw(const uint8_t* data, size_t count) { this->_storage.insert(this->_storage.end(), data, data + count); }
    // `dst[a:b] = src[c:d]` from a bytes or bytearray, unstepped and of one length: memmove in place (see array's).
    public: bool natpy_copy_slice(const NatPy::rt::Slice& to, const _ByteSeq* src, const NatPy::rt::Slice& from) {
        if (to.step.has_value() || from.step.has_value()) return false;
        NatPy::rt::NormalizedRange d = NatPy::rt::natpy_normalize_slice(to, static_cast<int64_t>(this->_storage.size()));
        NatPy::rt::NormalizedRange s = NatPy::rt::natpy_normalize_slice(from, static_cast<int64_t>(src->len()));
        if (d.length != s.length) return false;
        if (s.length > 0) std::memmove(this->_storage.data() + d.start, src->natpy_cdata() + s.start, static_cast<size_t>(s.length));
        return true;
    }
    public: int64_t getitem(int64_t index) const { return this->natpy_byte_at(index, "bytearray index out of range"); }
    // The native subscript store (emit_source.cpp's emit_subscript_assign): the byte range
    // (ValueError) is checked before the index (IndexError), as `_assign_at` does.
    public: void setitem(int64_t index, int64_t value) {
        if (static_cast<uint64_t>(value) > 255) NatPy::rt::natpy_throw_value_error("byte must be in range(0, 256)");
        size_t i = NatPy::rt::natpy_normalize_and_check_index(index, this->_storage.size(), "bytearray index out of range");
        this->_storage[i] = static_cast<uint8_t>(value);
    }
    public: NatPy::rt::Ref<bytearray> getitem(const NatPy::rt::Slice& slice) const {
        auto out = NatPy::rt::natpy_make_ref<bytearray>();
        out->_storage = this->natpy_slice_bytes(slice);
        return out;
    }
    """)

    @overload
    def __getitem__(self, index: int) -> int: ...
    @overload
    def __getitem__(self, index: _SupportsIndex) -> int: ...
    @overload
    def __getitem__(self, index: slice) -> _Sequence[int]: ...
    def __getitem__(self, index: int | _SupportsIndex | slice) -> int | _Sequence[int]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            return self[index]
        else:
            return self[index.__index__()]

    # `int` first, as on `list`; a store's value is a byte for an index and any iterable of bytes
    # for a slice.
    @overload
    def __setitem__(self, key: int, value: int) -> None: ...
    @overload
    def __setitem__(self, key: _SupportsIndex, value: int) -> None: ...
    @overload
    def __setitem__(self, key: slice, value: _Iterable[int]) -> None: ...
    def __setitem__(self, key: int | _SupportsIndex | slice, value: int | _Iterable[int]) -> None:
        if isinstance(key, slice):
            self._assign_slice(key, value)
        elif isinstance(key, int):
            self._assign_at(key, value)
        else:
            self._assign_at(key.__index__(), value)

    @overload
    def __delitem__(self, key: int) -> None: ...
    @overload
    def __delitem__(self, key: _SupportsIndex) -> None: ...
    @overload
    def __delitem__(self, key: slice) -> None: ...
    def __delitem__(self, key: int | _SupportsIndex | slice) -> None:
        if isinstance(key, slice):
            self._delete_slice(key)
        elif isinstance(key, int):
            self._delete_at(key)
        else:
            self._delete_at(key.__index__())

    def _assign_at(self, index: int, value: int) -> None:
        _check_byte(value)
        __emit_cpp__("""
        size_t i = NatPy::rt::natpy_normalize_and_check_index(index, this->_storage.size(), "bytearray index out of range");
        this->_storage[i] = static_cast<uint8_t>(value);
        """)

    # `ba[a:b:c] = values`: the values are read into a snapshot first (so `ba[:] = ba` works); a
    # stepped slice needs exactly as many values as it selects.
    def _assign_slice(self, key: slice, values: _Iterable[int]) -> None:
        replacement: bytearray = bytearray(values)
        __emit_cpp__("""
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(key, static_cast<int64_t>(this->_storage.size()));
        const std::vector<uint8_t>& rep = replacement->_storage;
        if (r.step == 1) {
            int64_t stop = std::max(r.start, r.stop);
            this->_storage.erase(this->_storage.begin() + r.start, this->_storage.begin() + stop);
            this->_storage.insert(this->_storage.begin() + r.start, rep.begin(), rep.end());
        } else {
            if (static_cast<int64_t>(rep.size()) != r.length) {
                NatPy::rt::natpy_throw_value_error(
                    "attempt to assign bytes of size " + std::to_string(rep.size()) +
                    " to extended slice of size " + std::to_string(r.length));
            }
            int64_t curr = r.start;
            for (size_t i = 0; i < rep.size(); ++i) {
                this->_storage[static_cast<size_t>(curr)] = rep[i];
                curr += r.step;
            }
        }
        """)

    def _delete_at(self, index: int) -> None:
        __emit_cpp__("""
        size_t i = NatPy::rt::natpy_normalize_and_check_index(index, this->_storage.size(), "bytearray index out of range");
        this->_storage.erase(this->_storage.begin() + static_cast<int64_t>(i));
        """)

    def _delete_slice(self, key: slice) -> None:
        __emit_cpp__("""
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(key, static_cast<int64_t>(this->_storage.size()));
        if (r.step == 1) {
            int64_t stop = std::max(r.start, r.stop);
            this->_storage.erase(this->_storage.begin() + r.start, this->_storage.begin() + stop);
        } else {
            std::vector<bool> drop(this->_storage.size(), false);
            int64_t curr = r.start;
            for (int64_t i = 0; i < r.length; ++i) {
                drop[static_cast<size_t>(curr)] = true;
                curr += r.step;
            }
            size_t out = 0;
            for (size_t i = 0; i < this->_storage.size(); ++i) {
                if (!drop[i]) this->_storage[out++] = this->_storage[i];
            }
            this->_storage.resize(out);
        }
        """)

    def append(self, item: int) -> None:
        _check_byte(item)
        __emit_cpp__("this->_storage.push_back(static_cast<uint8_t>(item));")

    def extend(self, values: _Iterable[int]) -> None:
        # Materialized first, so `ba.extend(ba)` reads the old contents.
        addition: bytearray = bytearray(values)
        __emit_cpp__("this->_storage.insert(this->_storage.end(), addition->_storage.begin(), addition->_storage.end());")

    # Out-of-range indices clamp to the nearest end instead of raising, as for `list.insert`.
    @overload
    def insert(self, index: int, value: int) -> None: ...
    @overload
    def insert(self, index: _SupportsIndex, value: int) -> None: ...
    def insert(self, index: int | _SupportsIndex, value: int) -> None:
        if isinstance(index, int):
            self._insert_at(index, value)
        else:
            self._insert_at(index.__index__(), value)

    def _insert_at(self, index: int, item: int) -> None:
        _check_byte(item)
        __emit_cpp__("""
        int64_t n = static_cast<int64_t>(this->_storage.size());
        int64_t at = index;
        if (at < 0) { at += n; if (at < 0) at = 0; }
        else if (at > n) at = n;
        this->_storage.insert(this->_storage.begin() + at, static_cast<uint8_t>(item));
        """)

    @overload
    def pop(self, index: int = -1) -> int: ...
    @overload
    def pop(self, index: _SupportsIndex) -> int: ...
    def pop(self, index: int | _SupportsIndex = -1) -> int:
        if isinstance(index, int):
            return self._pop_at(index)
        else:
            return self._pop_at(index.__index__())

    def _pop_at(self, index: int) -> int:
        if len(self) == 0:
            raise IndexError("pop from empty bytearray")
        result: int = 0
        __emit_cpp__("""
        size_t i = NatPy::rt::natpy_normalize_and_check_index(index, this->_storage.size(), "pop index out of range");
        result = static_cast<int64_t>(this->_storage[i]);
        this->_storage.erase(this->_storage.begin() + static_cast<int64_t>(i));
        """)
        return result

    def remove(self, value: int) -> None:
        found: int = self._search(value, 0, None, 0)
        if found < 0:
            raise ValueError("value not found in bytearray")
        # The item's own `__eq__` may have shortened the list since.
        __emit_cpp__("if (found < static_cast<int64_t>(this->_storage.size())) this->_storage.erase(this->_storage.begin() + found);")

    @__noexcept__
    def reverse(self) -> None:
        __emit_cpp__("std::reverse(this->_storage.begin(), this->_storage.end());")

    @__noexcept__
    def clear(self) -> None:
        __emit_cpp__("NatPy::rt::natpy_clear(this->_storage);")

    def copy(self) -> bytearray:
        return bytearray(self)

    @__noexcept__
    def __repr__(self) -> str:
        return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(\"bytearray(b\" + this->natpy_repr_quoted() + \")\")")

    # Mutable, so unhashable: `d[ba]` / `{ba}` raise, as in CPython.
    def __hash__(self) -> int:
        raise TypeError("unhashable type: 'bytearray'")

    def __add__(self, other: _ByteSeq) -> bytearray:
        result: bytearray = bytearray()
        __emit_cpp__("""
        result->_storage.reserve(this->_storage.size() + other->natpy_storage().size());
        result->_storage.insert(result->_storage.end(), this->_storage.begin(), this->_storage.end());
        result->_storage.insert(result->_storage.end(), other->natpy_storage().begin(), other->natpy_storage().end());
        """)
        return result

    @__noexcept__
    def __iadd__(self, other: _ByteSeq) -> bytearray:
        __emit_cpp__("""
        if (&other->natpy_storage() == &this->_storage) {
            std::vector<uint8_t> tail = this->_storage;
            this->_storage.insert(this->_storage.end(), tail.begin(), tail.end());
        } else {
            this->_storage.insert(this->_storage.end(), other->natpy_storage().begin(), other->natpy_storage().end());
        }
        """)
        return self

    def __mul__(self, n: int) -> bytearray:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, 1)") < 0:
            raise MemoryError("")
        result: bytearray = __emit_cpp__[bytearray]("NatPy::rt::natpy_make_ref<bytearray>()")
        if n > 0:
            __emit_cpp__("NatPy::rt::natpy_append_repeated(result->_storage, this->_storage, static_cast<size_t>(n));")
        return result

    def __rmul__(self, n: int) -> bytearray:
        return self.__mul__(n)

    def __imul__(self, n: int) -> bytearray:
        if n <= 0:
            self.clear()
            return self
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, 1)") < 0:
            raise MemoryError("")
        __emit_cpp__("NatPy::rt::natpy_append_repeated(this->_storage, this->_storage, static_cast<size_t>(n - 1));")
        return self

    @staticmethod
    def fromhex(string: str) -> bytearray:
        return bytearray(_from_hex(string))

    @staticmethod
    def maketrans(frm: _ByteSeq, to: _ByteSeq) -> bytes:
        return _make_translation_table(frm, to)

    def upper(self) -> bytearray:
        return bytearray(self._case(0))

    def lower(self) -> bytearray:
        return bytearray(self._case(1))

    def capitalize(self) -> bytearray:
        return bytearray(self._case(2))

    def swapcase(self) -> bytearray:
        return bytearray(self._case(3))

    def title(self) -> bytearray:
        return bytearray(self._case(4))

    def center(self, width: int, fillchar: _ByteSeq = b" ") -> bytearray:
        return bytearray(self._justify(width, fillchar, 0))

    def ljust(self, width: int, fillchar: _ByteSeq = b" ") -> bytearray:
        return bytearray(self._justify(width, fillchar, 1))

    def rjust(self, width: int, fillchar: _ByteSeq = b" ") -> bytearray:
        return bytearray(self._justify(width, fillchar, 2))

    def zfill(self, width: int) -> bytearray:
        return bytearray(self._zfill(width))

    def expandtabs(self, tabsize: int = 8) -> bytearray:
        return bytearray(self._expandtabs(tabsize))

    def strip(self, chars: _ByteSeq | None = None) -> bytearray:
        return bytearray(self._strip(chars, 0))

    def lstrip(self, chars: _ByteSeq | None = None) -> bytearray:
        return bytearray(self._strip(chars, 1))

    def rstrip(self, chars: _ByteSeq | None = None) -> bytearray:
        return bytearray(self._strip(chars, 2))

    def replace(self, old: _ByteSeq, new: _ByteSeq, count: int = -1) -> bytearray:
        return bytearray(self._replace(old, new, count))

    def removeprefix(self, prefix: _ByteSeq) -> bytearray:
        return bytearray(self._removeprefix(prefix))

    def removesuffix(self, suffix: _ByteSeq) -> bytearray:
        return bytearray(self._removesuffix(suffix))

    def translate(self, table: _ByteSeq | None, delete: _ByteSeq | None = None) -> bytearray:
        return bytearray(self._translate(table, delete))

    def join(self, parts: _Iterable[_ByteSeq]) -> bytearray:
        return bytearray(self._join(parts))

    def split(self, sep: _ByteSeq | None = None, maxsplit: int = -1) -> list[bytearray]:
        return _wrap_pieces(self._split(sep, maxsplit))

    def rsplit(self, sep: _ByteSeq | None = None, maxsplit: int = -1) -> list[bytearray]:
        return _wrap_pieces(self._rsplit(sep, maxsplit))

    def splitlines(self, keepends: bool = False) -> list[bytearray]:
        return _wrap_pieces(self._splitlines(keepends))

    def partition(self, sep: _ByteSeq) -> tuple[bytearray, bytearray, bytearray]:
        head, mid, tail = self._partition(sep)
        return bytearray(head), bytearray(mid), bytearray(tail)

    def rpartition(self, sep: _ByteSeq) -> tuple[bytearray, bytearray, bytearray]:
        head, mid, tail = self._rpartition(sep)
        return bytearray(head), bytearray(mid), bytearray(tail)


# --- codecs -----------------------------------------------------------------
# The one home of `str.encode`, `bytes.decode` and `bytes(text, encoding)`; `io`, `pickle`,
# `zipfile` and `pathlib` call those instead of carrying a codec of their own. Encodings:
# utf-8, ascii, latin-1 (with CPython's aliases). Errors: strict, replace, ignore,
# backslashreplace, plus xmlcharrefreplace when encoding.

class _Codecs:
    __emit_cpp__("""
    // 0 utf-8, 1 ascii, 2 latin-1, -1 unknown. The name is normalized as `encodings.normalize_encoding`
    // does: lower case, each run of punctuation (other than `.`) becomes one `_`.
    public: static int natpy_encoding_id(std::string_view name) {
        std::string key;
        bool punct = false;
        for (char c : name) {
            const unsigned char u = static_cast<unsigned char>(c);
            if (std::isalnum(u) || c == 46) {
                if (punct && !key.empty()) key.push_back(static_cast<char>(95));
                key.push_back(static_cast<char>(std::tolower(u)));
                punct = false;
            } else {
                punct = true;
            }
        }
        if (key == "utf_8" || key == "utf8" || key == "u8" || key == "utf" || key == "cp65001" ||
            key == "utf8_ucs2" || key == "utf8_ucs4") return 0;
        if (key == "ascii" || key == "us_ascii" || key == "646" || key == "ansi_x3.4_1968" ||
            key == "ansi_x3_4_1968" || key == "cp367" || key == "csascii" || key == "ibm367" ||
            key == "iso646_us" || key == "iso_646.irv_1991" || key == "iso_ir_6" || key == "us") return 1;
        if (key == "latin_1" || key == "latin1" || key == "iso_8859_1" || key == "iso8859_1" || key == "8859" ||
            key == "cp819" || key == "latin" || key == "l1" || key == "csisolatin1" || key == "ibm819" ||
            key == "iso8859" || key == "iso_8859_1_1987" || key == "iso_ir_100") return 2;
        return -1;
    }

    public: static const char* natpy_encoding_name(int id) {
        return id == 0 ? "utf-8" : (id == 1 ? "ascii" : "latin-1");
    }

    // 0 strict, 1 replace, 2 ignore, 3 backslashreplace, 4 xmlcharrefreplace, -1 unknown.
    public: static int natpy_handler_id(std::string_view name) {
        if (name == "strict") return 0;
        if (name == "replace") return 1;
        if (name == "ignore") return 2;
        if (name == "backslashreplace") return 3;
        if (name == "xmlcharrefreplace") return 4;
        return -1;
    }

    public: static std::string natpy_hex_digits(uint32_t value, int width) {
        static const char* const digits = "0123456789abcdef";
        std::string out(static_cast<size_t>(width), 48);
        for (int i = width - 1; i >= 0; --i) {
            out[static_cast<size_t>(i)] = digits[value & 15];
            value >>= 4;
        }
        return out;
    }

    // `\\xhh`, `\\uhhhh` or `\\Uhhhhhhhh`, as CPython's backslashreplace spells a code point.
    public: static std::string natpy_backslash_escape(uint32_t cp) {
        if (cp < 0x100) return "\\\\x" + natpy_hex_digits(cp, 2);
        if (cp < 0x10000) return "\\\\u" + natpy_hex_digits(cp, 4);
        return "\\\\U" + natpy_hex_digits(cp, 8);
    }

    public: static std::string natpy_char_repr(uint32_t cp) {
        return "'" + natpy_backslash_escape(cp) + "'";
    }

    // Encodes UTF-8 `text`. Returns 0 on success, 3 with `msg` on a strict failure or an
    // unknown error handler (`unknown_handler` set).
    public: static int natpy_encode(std::string_view text, int enc, int handler, std::string_view handler_name,
                                    std::vector<uint8_t>& out, std::string& msg) {
        if (enc == 0) {
            out.assign(text.begin(), text.end());
            return 0;
        }
        const uint32_t limit = enc == 1 ? 128 : 256;
        out.reserve(text.size());
        int64_t position = 0;
        size_t i = 0;
        while (i < text.size()) {
            size_t len = NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(text[i]));
            uint32_t cp = NatPy::rt::utf8_decode_codepoint(text.substr(i, len));
            if (cp < limit) {
                out.push_back(static_cast<uint8_t>(cp));
                i += len;
                ++position;
                continue;
            }
            // The run of consecutive unencodable code points is one error, as in CPython.
            size_t run_end = i;
            int64_t run_len = 0;
            std::vector<uint32_t> run;
            while (run_end < text.size()) {
                size_t l2 = NatPy::rt::utf8_codepoint_length(static_cast<unsigned char>(text[run_end]));
                uint32_t c2 = NatPy::rt::utf8_decode_codepoint(text.substr(run_end, l2));
                if (c2 < limit) break;
                run.push_back(c2);
                run_end += l2;
                ++run_len;
            }
            if (handler == 0) {
                msg = std::string("'") + natpy_encoding_name(enc) + "' codec can't encode character" +
                      (run_len == 1 ? " " + natpy_char_repr(run[0]) + " in position " + std::to_string(position)
                                    : "s in position " + std::to_string(position) + "-" + std::to_string(position + run_len - 1)) +
                      ": ordinal not in range(" + std::to_string(limit) + ")";
                return 3;
            }
            if (handler < 0) {
                msg = "unknown error handler name '" + std::string(handler_name) + "'";
                return 1;
            }
            for (uint32_t c : run) {
                if (handler == 1) out.push_back(63);
                else if (handler == 3) {
                    std::string esc = natpy_backslash_escape(c);
                    out.insert(out.end(), esc.begin(), esc.end());
                } else if (handler == 4) {
                    std::string esc = "&#" + std::to_string(c) + ";";
                    out.insert(out.end(), esc.begin(), esc.end());
                }
            }
            position += run_len;
            i = run_end;
        }
        return 0;
    }

    public: static void natpy_append_codepoint(std::string& out, uint32_t cp) {
        out += NatPy::rt::utf8_encode_codepoint(cp);
    }

    // Decodes `in`. Returns 0 on success; 1 for an unknown error handler, 2 for a strict failure and 3
    // for `xmlcharrefreplace` (an encode-only handler), all with `msg`.
    public: static int natpy_decode(const std::vector<uint8_t>& in, int enc, int handler, std::string_view handler_name,
                                    std::string& out, std::string& msg) {
        const size_t n = in.size();
        out.reserve(n);
        auto fail = [&](size_t start, size_t end, const char* reason) -> int {
            if (handler == 0) {
                char byte_hex[8];
                std::snprintf(byte_hex, sizeof(byte_hex), "0x%02x", in[start]);
                msg = std::string("'") + natpy_encoding_name(enc) + "' codec can't decode " +
                      (end - start == 1 ? std::string("byte ") + byte_hex + " in position " + std::to_string(start)
                                        : "bytes in position " + std::to_string(start) + "-" + std::to_string(end - 1)) +
                      ": " + reason;
                return 2;
            }
            if (handler < 0) {
                msg = "unknown error handler name '" + std::string(handler_name) + "'";
                return 1;
            }
            if (handler == 4) {
                msg = "don't know how to handle UnicodeDecodeError in error callback";
                return 3;
            }
            if (handler == 1) natpy_append_codepoint(out, 0xFFFD);
            else if (handler == 3) {
                for (size_t k = start; k < end; ++k) out += natpy_backslash_escape(in[k]);
            }
            return 0;
        };
        if (enc == 2) {
            for (uint8_t b : in) natpy_append_codepoint(out, b);
            return 0;
        }
        if (enc == 1) {
            for (size_t i = 0; i < n; ++i) {
                if (in[i] < 128) {
                    out.push_back(static_cast<char>(in[i]));
                } else if (int rc = fail(i, i + 1, "ordinal not in range(128)")) {
                    return rc;
                }
            }
            return 0;
        }
        size_t i = 0;
        while (i < n) {
            uint8_t b0 = in[i];
            if (b0 < 0x80) {
                out.push_back(static_cast<char>(b0));
                ++i;
                continue;
            }
            size_t need = 0;
            uint8_t lo = 0x80;
            uint8_t hi = 0xBF;
            if (b0 >= 0xC2 && b0 <= 0xDF) {
                need = 1;
            } else if (b0 >= 0xE0 && b0 <= 0xEF) {
                need = 2;
                if (b0 == 0xE0) lo = 0xA0;
                if (b0 == 0xED) hi = 0x9F;
            } else if (b0 >= 0xF0 && b0 <= 0xF4) {
                need = 3;
                if (b0 == 0xF0) lo = 0x90;
                if (b0 == 0xF4) hi = 0x8F;
            } else {
                if (int rc = fail(i, i + 1, "invalid start byte")) return rc;
                ++i;
                continue;
            }
            size_t k = 1;
            const char* reason = nullptr;
            for (; k <= need; ++k) {
                if (i + k >= n) {
                    reason = "unexpected end of data";
                    break;
                }
                uint8_t bk = in[i + k];
                uint8_t klo = k == 1 ? lo : 0x80;
                uint8_t khi = k == 1 ? hi : 0xBF;
                if (bk < klo || bk > khi) {
                    reason = "invalid continuation byte";
                    break;
                }
            }
            if (reason != nullptr) {
                size_t end = reason[0] == 'u' ? n : i + k;
                if (int rc = fail(i, end, reason)) return rc;
                i = end;
                continue;
            }
            out.append(reinterpret_cast<const char*>(in.data() + i), need + 1);
            i += need + 1;
        }
        return 0;
    }
    """)


def _encode_str(text: str, encoding: str, errors: str) -> bytes:
    result: bytes = bytes()
    status: int = 0
    message: str = ""
    __emit_cpp__("""
    int enc = _Codecs::natpy_encoding_id(encoding->bytes());
    if (enc < 0) {
        status = 4;
        message = NatPy::rt::natpy_make_ref<str>("unknown encoding: " + std::string(encoding->bytes()));
    } else {
        std::vector<uint8_t> out;
        std::string msg;
        int rc = _Codecs::natpy_encode(text->bytes(), enc, _Codecs::natpy_handler_id(errors->bytes()), errors->bytes(), out, msg);
        if (rc == 0) {
            result->natpy_adopt(std::move(out));
        } else {
            status = rc;
            message = NatPy::rt::natpy_make_ref<str>(std::move(msg));
        }
    }
    """)
    if status == 4 or status == 1:
        raise LookupError(message)
    if status == 3:
        raise UnicodeEncodeError(message)
    return result


def _decode_bytes(data: _ByteSeq, encoding: str, errors: str) -> str:
    result: str = ""
    status: int = 0
    message: str = ""
    __emit_cpp__("""
    int enc = _Codecs::natpy_encoding_id(encoding->bytes());
    if (enc < 0) {
        status = 4;
        message = NatPy::rt::natpy_make_ref<str>("unknown encoding: " + std::string(encoding->bytes()));
    } else {
        std::string out;
        std::string msg;
        int rc = _Codecs::natpy_decode(data->natpy_storage(), enc, _Codecs::natpy_handler_id(errors->bytes()), errors->bytes(), out, msg);
        if (rc == 0) {
            result = NatPy::rt::natpy_make_ref<str>(std::move(out));
        } else {
            status = rc;
            message = NatPy::rt::natpy_make_ref<str>(std::move(msg));
        }
    }
    """)
    if status == 1 or status == 4:
        raise LookupError(message)
    if status == 2:
        raise UnicodeDecodeError(message)
    if status == 3:
        raise TypeError(message)
    return result


def _from_hex(text: str) -> bytes:
    result: bytes = bytes()
    bad: int = -1
    __emit_cpp__("""
    std::vector<uint8_t> out;
    if (_ByteSeq::natpy_fromhex(text->bytes(), out, bad)) result->natpy_adopt(std::move(out));
    """)
    if bad == -2:
        raise ValueError("fromhex() arg must contain an even number of hexadecimal digits")
    if bad >= 0:
        raise ValueError("non-hexadecimal number found in fromhex() arg at position " + str(bad))
    return result


def _make_translation_table(frm: _ByteSeq, to: _ByteSeq) -> bytes:
    if len(frm) != len(to):
        raise ValueError("maketrans arguments must have same length")
    result: bytes = bytes()
    __emit_cpp__("""
    std::vector<uint8_t> table(256);
    for (size_t i = 0; i < 256; ++i) table[i] = static_cast<uint8_t>(i);
    for (size_t i = 0; i < frm->natpy_storage().size(); ++i) table[frm->natpy_storage()[i]] = to->natpy_storage()[i];
    result->natpy_adopt(std::move(table));
    """)
    return result


# --- int methods -------------------------------------------------------------
# `int` is a bare C++ scalar, so `n.to_bytes(...)`, `int.from_bytes(...)`, `n.bit_length()`
# and `n.bit_count()` resolve to these static methods with the receiver as the first
# argument (checker.cpp's `type_of_int_ops_call`). `int` is 64-bit, so a byte string whose
# value does not fit raises OverflowError where CPython would build a big integer; `signed`
# may also be passed positionally, unlike CPython's keyword-only parameter.

class _float_ops:
    @staticmethod
    @__noexcept__
    def is_integer(value: float) -> bool:
        return __emit_cpp__[bool]("std::isfinite(value) && std::trunc(value) == value")


# `dict.fromkeys` and `OrderedDict.fromkeys`, with a value and without: the class named there has no type arguments, which
# these infer.
class _dict_ops:
    @staticmethod
    def fromkeys[K, V](iterable: _Iterable[K], value: V) -> dict[K, V]:
        result: dict[K, V] = dict()
        for key in iterable:
            result[key] = value
        return result


class _dict_none_ops:
    @staticmethod
    def fromkeys[K](iterable: _Iterable[K]) -> dict[K, object | None]:
        result: dict[K, object | None] = dict()
        for key in iterable:
            result[key] = None
        return result


class _ordered_dict_ops:
    @staticmethod
    def fromkeys[K, V](iterable: _Iterable[K], value: V) -> _OrderedDict[K, V]:
        result: _OrderedDict[K, V] = _OrderedDict()
        for key in iterable:
            result[key] = value
        return result


class _ordered_dict_none_ops:
    @staticmethod
    def fromkeys[K](iterable: _Iterable[K]) -> _OrderedDict[K, object | None]:
        result: _OrderedDict[K, object | None] = _OrderedDict()
        for key in iterable:
            result[key] = None
        return result


# <bit>: `std::bit_width` and `std::popcount`, named because no other include of this module promises it.
@__cpp_include__("<bit>")
class _int_ops:
    @staticmethod
    def to_bytes(value: int, length: int = 1, byteorder: str = "big", signed: bool = False) -> bytes:
        if byteorder != "big" and byteorder != "little":
            raise ValueError("byteorder must be either 'little' or 'big'")
        if length < 0:
            raise ValueError("length argument must be non-negative")
        if value < 0 and not signed:
            raise OverflowError("can't convert negative int to unsigned")
        result: bytes = bytes()
        fits: bool = False
        is_signed: bool = signed
        __emit_cpp__("""
        const bool big = byteorder->bytes() == "big";
        if (length >= 8) {
            fits = true;
        } else if (length == 0) {
            fits = value == 0;
        } else {
            const int bits = static_cast<int>(length) * 8;
            if (is_signed) {
                fits = value >= -(int64_t(1) << (bits - 1)) && value < (int64_t(1) << (bits - 1));
            } else {
                fits = value >= 0 && value < (int64_t(1) << bits);
            }
        }
        if (fits) {
            std::vector<uint8_t> out(static_cast<size_t>(length));
            const uint64_t raw = static_cast<uint64_t>(value);
            for (int64_t i = 0; i < length; ++i) {
                const int shift = static_cast<int>(i) * 8;
                const uint8_t byte = shift >= 64 ? (value < 0 ? 0xFF : 0) : static_cast<uint8_t>(raw >> shift);
                out[static_cast<size_t>(big ? length - 1 - i : i)] = byte;
            }
            result->natpy_adopt(std::move(out));
        }
        """)
        if not fits:
            raise OverflowError("int too big to convert")
        return result

    @staticmethod
    def from_bytes(data: _ByteSeq | _Iterable[int], byteorder: str = "big", signed: bool = False) -> int:
        if byteorder != "big" and byteorder != "little":
            raise ValueError("byteorder must be either 'little' or 'big'")
        raw: bytes = bytes(data)
        is_signed: bool = signed
        value: int = 0
        fits: bool = True
        __emit_cpp__("""
        const std::vector<uint8_t>& in = raw->natpy_storage();
        const bool big = byteorder->bytes() == "big";
        const size_t n = in.size();
        auto at = [&](size_t k) { return in[big ? k : n - 1 - k]; };
        const bool negative = is_signed && n != 0 && (at(0) & 0x80) != 0;
        uint64_t magnitude = 0;
        for (size_t k = 0; k < n && fits; ++k) {
            const uint8_t b = negative ? static_cast<uint8_t>(~at(k)) : at(k);
            if (magnitude >> 56 != 0) fits = false;
            magnitude = (magnitude << 8) | b;
        }
        fits = fits && magnitude <= static_cast<uint64_t>(INT64_MAX);
        value = static_cast<int64_t>(negative ? ~magnitude : magnitude);
        """)
        if not fits:
            raise OverflowError("int too big to convert")
        return value

    @staticmethod
    @__noexcept__
    def is_integer(value: int) -> bool:
        return True

    @staticmethod
    @__noexcept__
    def bit_length(value: int) -> int:
        return __emit_cpp__[int]("""[&]() -> int64_t {
            uint64_t magnitude = value < 0 ? static_cast<uint64_t>(0) - static_cast<uint64_t>(value) : static_cast<uint64_t>(value);
            return static_cast<int64_t>(std::bit_width(magnitude));
        }()""")

    @staticmethod
    @__noexcept__
    def bit_count(value: int) -> int:
        return __emit_cpp__[int]("""[&]() -> int64_t {
            uint64_t magnitude = value < 0 ? static_cast<uint64_t>(0) - static_cast<uint64_t>(value) : static_cast<uint64_t>(value);
            return static_cast<int64_t>(std::popcount(magnitude));
        }()""")


# `type` is now provided by the NatPy runtime library itself
# (runtime/include/natpy_rt/object.h's `NatPy::rt::type`), not by this stdlib
# module: `object.__class__` needed a `type` value reachable from
# `NatPy::rt::object` without depending on the stdlib layer at all (`str` is
# stdlib-compiled, so `type` uses `std::string_view` for `__name__`/
# `__module__` instead -- always compile-time constants). See
# docs/01-type-system/classes-inheritance.md §7.


# --- sorted/enumerate/zip/map/filter/sum/min/max/any/all/reversed --------


def sorted[T, U = int](items: _Iterable[T], key: Callable[[T], U] | None = None, reverse: bool = False) -> list[T]:
    result = list(items)
    result.sort(key=key, reverse=reverse)
    return result


def enumerate[T](items: _Iterable[T], start: int = 0) -> _Iterable[tuple[int, T]]:
    i: int = start
    for x in items:
        yield i, x
        i = i + 1


# An iterator is asked for its next item, and gives it, before the following one is asked: `zip(it, it)` pairs an
# iterator's items, and the first exhausted one leaves the later ones where they were.
def zip[A, B](a: _Iterable[A], b: _Iterable[B], strict: bool = False) -> _Iterable[tuple[A, B]]:
    a_iter = a.__iter__()
    b_iter = b.__iter__()
    while a_iter.__next__():
        a_val = a_iter.__value__()
        if not b_iter.__next__():
            _zip_shorter(strict, 2)
            return
        yield a_val, b_iter.__value__()
    if strict:
        _zip_longer(b_iter.__next__(), 2)


# `zip` of another number of iterables: a call of `zip` names the one of its arity (checker.cpp's zip_of_arity).
def _zip_shorter(strict: bool, at: int) -> None:
    if strict:
        raise ValueError(f"zip() argument {at} is shorter than argument" + (" 1" if at == 2 else f"s 1-{at - 1}"))


def _zip_longer(more: bool, at: int) -> None:
    if more:
        raise ValueError(f"zip() argument {at} is longer than argument" + (" 1" if at == 2 else f"s 1-{at - 1}"))


def _zip1[A](a: _Iterable[A], strict: bool = False) -> _Iterable[tuple[A]]:
    a_iter = a.__iter__()
    while a_iter.__next__():
        yield (a_iter.__value__(),)


def _zip3[A, B, C](
    a: _Iterable[A], b: _Iterable[B], c: _Iterable[C], strict: bool = False
) -> _Iterable[tuple[A, B, C]]:
    a_iter = a.__iter__()
    b_iter = b.__iter__()
    c_iter = c.__iter__()
    while a_iter.__next__():
        a_val = a_iter.__value__()
        if not b_iter.__next__():
            _zip_shorter(strict, 2)
            return
        b_val = b_iter.__value__()
        if not c_iter.__next__():
            _zip_shorter(strict, 3)
            return
        yield a_val, b_val, c_iter.__value__()
    if strict:
        _zip_longer(b_iter.__next__(), 2)
        _zip_longer(c_iter.__next__(), 3)


def _zip4[A, B, C, D](
    a: _Iterable[A], b: _Iterable[B], c: _Iterable[C], d: _Iterable[D], strict: bool = False
) -> _Iterable[tuple[A, B, C, D]]:
    a_iter = a.__iter__()
    b_iter = b.__iter__()
    c_iter = c.__iter__()
    d_iter = d.__iter__()
    while a_iter.__next__():
        a_val = a_iter.__value__()
        if not b_iter.__next__():
            _zip_shorter(strict, 2)
            return
        b_val = b_iter.__value__()
        if not c_iter.__next__():
            _zip_shorter(strict, 3)
            return
        c_val = c_iter.__value__()
        if not d_iter.__next__():
            _zip_shorter(strict, 4)
            return
        yield a_val, b_val, c_val, d_iter.__value__()
    if strict:
        _zip_longer(b_iter.__next__(), 2)
        _zip_longer(c_iter.__next__(), 3)
        _zip_longer(d_iter.__next__(), 4)


def _zip5[A, B, C, D, E](
    a: _Iterable[A], b: _Iterable[B], c: _Iterable[C], d: _Iterable[D], e: _Iterable[E], strict: bool = False
) -> _Iterable[tuple[A, B, C, D, E]]:
    a_iter = a.__iter__()
    b_iter = b.__iter__()
    c_iter = c.__iter__()
    d_iter = d.__iter__()
    e_iter = e.__iter__()
    while a_iter.__next__():
        a_val = a_iter.__value__()
        if not b_iter.__next__():
            _zip_shorter(strict, 2)
            return
        b_val = b_iter.__value__()
        if not c_iter.__next__():
            _zip_shorter(strict, 3)
            return
        c_val = c_iter.__value__()
        if not d_iter.__next__():
            _zip_shorter(strict, 4)
            return
        d_val = d_iter.__value__()
        if not e_iter.__next__():
            _zip_shorter(strict, 5)
            return
        yield a_val, b_val, c_val, d_val, e_iter.__value__()
    if strict:
        _zip_longer(b_iter.__next__(), 2)
        _zip_longer(c_iter.__next__(), 3)
        _zip_longer(d_iter.__next__(), 4)
        _zip_longer(e_iter.__next__(), 5)


def map[T, U](fn: Callable[[T], U], items: _Iterable[T]) -> _Iterable[U]:
    for x in items:
        yield fn(x)


def filter[T](fn: Callable[[T], bool], items: _Iterable[T]) -> _Iterable[T]:
    for x in items:
        if fn(x):
            yield x


def sum[T: (int, float)](items: _Iterable[T], start: T = 0) -> T:
    if isinstance(items, list[T]):
        return __emit_cpp__[T]("NatPy::rt::natpy_list_sum<list<T>>(items.get(), start)")
    total: T = start
    for x in items:
        total = total + x
    return total


def min[T, U = int](items: _Iterable[T], key: Callable[[T], U] | None = None, default: T | None = None) -> T:
    if isinstance(items, list[T]) and len(items) > 0:
        if key is None:
            return __emit_cpp__[T]("NatPy::rt::natpy_list_best<false, list<T>>(items.get())")
        return __emit_cpp__[T]("NatPy::rt::natpy_list_best_by<false, list<T>, U>(items.get(), *key)")

    it: _Iterator[T] = items.__iter__()
    if not it.__next__():
        if default is None:
            raise ValueError("min() iterable argument is empty")
        return default

    best: T = it.__value__()

    # Two loops, so that the one without a key pays for neither the calls nor the extra comparison state.
    if key is None:
        while it.__next__():
            item: T = it.__value__()
            if __emit_cpp__[bool]("NatPy::rt::natpy_less(item, best)"):
                best = item
        return best

    best_key: U = key(best)
    while it.__next__():
        candidate: T = it.__value__()
        candidate_key: U = key(candidate)
        if __emit_cpp__[bool]("NatPy::rt::natpy_less(candidate_key, best_key)"):
            best = candidate
            best_key = candidate_key

    return best


def max[T, U = int](items: _Iterable[T], key: Callable[[T], U] | None = None, default: T | None = None) -> T:
    if isinstance(items, list[T]) and len(items) > 0:
        if key is None:
            return __emit_cpp__[T]("NatPy::rt::natpy_list_best<true, list<T>>(items.get())")
        return __emit_cpp__[T]("NatPy::rt::natpy_list_best_by<true, list<T>, U>(items.get(), *key)")

    it: _Iterator[T] = items.__iter__()
    if not it.__next__():
        if default is None:
            raise ValueError("max() iterable argument is empty")
        return default

    best: T = it.__value__()

    # Two loops, so that the one without a key pays for neither the calls nor the extra comparison state.
    if key is None:
        while it.__next__():
            item: T = it.__value__()
            if __emit_cpp__[bool]("NatPy::rt::natpy_less(best, item)"):
                best = item
        return best

    best_key: U = key(best)
    while it.__next__():
        candidate: T = it.__value__()
        candidate_key: U = key(candidate)
        if __emit_cpp__[bool]("NatPy::rt::natpy_less(best_key, candidate_key)"):
            best = candidate
            best_key = candidate_key

    return best


def any[T](items: _Iterable[T]) -> bool:
    if isinstance(items, list[T]):
        return __emit_cpp__[bool]("NatPy::rt::natpy_list_has<true, list<T>>(items.get())")
    for x in items:
        if x:
            return True
    return False


def all[T](items: _Iterable[T]) -> bool:
    if isinstance(items, list[T]):
        return __emit_cpp__[bool]("!NatPy::rt::natpy_list_has<false, list<T>>(items.get())")
    for x in items:
        if not x:
            return False
    return True


def iter[T](items: _Iterable[T]) -> _Iterator[T]:
    return items.__iter__()


def reversed[T](items: _Iterable[T]) -> _Iterator[T]:
    if isinstance(items, _Reversible[T]):
        return items.__reversed__()

    result = list(items)
    i = 0
    while i < len(result) // 2:
        j = len(result) - 1 - i
        tmp = result[i]
        result[i] = result[j]
        result[j] = tmp
        i += 1

    return iter(result)


# --- hex / oct / bin ------------------------------------------------------
# Digit-table-lookup loops, the same shape as `bytearray.hex()`/`bytes.hex()`
# above -- no new C++ primitive, `int` arithmetic (`//`/`%`) is all this needs.

def _int_to_base_digits(n: int, digits: str, base: int) -> str:
    if n == 0:
        return "0"
    result: str = ""
    while n > 0:
        result = digits[n % base] + result
        n = n // base
    return result


def bin(n: int) -> str:
    if n < 0:
        return "-0b" + _int_to_base_digits(-n, "01", 2)
    return "0b" + _int_to_base_digits(n, "01", 2)


def oct(n: int) -> str:
    if n < 0:
        return "-0o" + _int_to_base_digits(-n, "01234567", 8)
    return "0o" + _int_to_base_digits(n, "01234567", 8)


def hex(n: int) -> str:
    if n < 0:
        return "-0x" + _int_to_base_digits(-n, "0123456789abcdef", 16)
    return "0x" + _int_to_base_digits(n, "0123456789abcdef", 16)


# --- ascii ------------------------------------------------------------
# `repr(x)` (a compiler intrinsic, works over any type) plus a post-pass
# escaping every non-ASCII codepoint -- no new C++ primitive needed now
# that ord()/chr() exist to decode/re-encode individual codepoints.

def format[T](value: T, format_spec: str = "") -> str:
    # The mini-language itself lives in natpy_rt/format_spec.h.
    return __emit_cpp__[str]("NatPy::rt::natpy_format(value, format_spec->bytes())")


def ascii(x: object | None) -> str:
    shown: str = repr(x)
    return __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_ascii_escape_utf8(shown->bytes()))")
