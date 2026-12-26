"""array -- packed, typed numeric buffers (05-stdlib/modules.md's `array` row).

Real CPython's ``array.array`` is a *single* class whose element C type is
picked at runtime from a one-character typecode string (``'b'``, ``'B'``,
``'h'``, ``'H'``, ``'i'``, ``'I'``, ``'l'``, ``'L'``, ``'q'``, ``'Q'``,
``'f'``, ``'d'`` -- ``'u'``/``'w'`` are intentionally NOT implemented, like
any other invalid typecode).

``array[T]`` is *one* generic class (``T`` is ``int`` or ``float``,
generics.md) over a plain ``std::vector<uint8_t>``, the storage ``bytes`` and
``bytearray`` share, so ``tobytes``/``frombytes`` are plain memcpy. Each
instance carries its own ``_tc``/``_itemsize`` recording which of the 12
typecodes it is; ``array('b', ...)`` and ``array('q', ...)`` are both
``array[int]`` statically, and the typecode is a runtime property (a
deviation from mypy's stubs, which do not encode it either). Mixing typecodes
in ``+``, ``+=``, ``extend`` or a slice store raises ``TypeError`` at runtime.

The typecode -> C element type table exists once, as ``natpy_visit_tc``; the
element width, load, store, range check and byteswap are all generic lambdas
over it. ``'l'``/``'L'`` are ``sizeof(long)`` (8 on LP64, 4 on Windows), as in
CPython.

``T`` (int vs float) is a real C++ template parameter, so it must be known at
compile time: the compiler resolves the callee to the stdlib ``array.array``
symbol *by identity* (``array('i', ...)`` after ``from array import array``,
an alias, or ``array.array('i', ...)``; never by spelling, so a user
``def array`` is untouched), requires a string-literal typecode, picks ``T``,
and then type-checks the call as the ordinary constructor ``array[T](typecode,
initializer)`` -- ``initializer`` is ``bytes | bytearray | Iterable[T] |
None`` (union-parameter overload sugar, first match wins, so ``bytes`` is
raw machine bytes and never an ``Iterable[int]``). Keyword arguments and a
third argument are diagnostics. A non-literal typecode is a diagnostic too.

``tobytes()``/``frombytes()`` use the host's byte order. Range validation
(``OverflowError``) runs on ``append``/``insert``/``__setitem__``/``extend``/
``fromlist`` before the memory write; ``'f'`` narrows silently (overflow
becomes ``inf``) as in CPython. NatPy's ``int`` is a signed ``int64_t``, so
``'Q'`` cannot hold values above ``2**63 - 1`` -- an inherent deviation.

Not implemented: ``fromfile``/``tofile``, ``fromunicode``/``tounicode``,
the buffer protocol.
"""
from __future__ import annotations

from typing import Iterable, Iterator, MutableSequence, Sequence, SupportsIndex, final

from natpy import __cpp_include__, __emit_cpp__


@__cpp_include__("<natpy_rt/collections.h>", cpp_only=False)
# cpp_only=False, like the include above: `array[T]` is generic, so its
# class-body raw blocks render into the generated `.h`, not the `.cpp`.
@__cpp_include__("<stdexcept>", cpp_only=False)
@__cpp_include__("<limits>", cpp_only=False)
@__cpp_include__("<cstring>", cpp_only=False)
@__cpp_include__("<bit>", cpp_only=False)
@final
class array[T: (int, float)](MutableSequence[T]):
    """Packed, contiguous typed buffer -- one uniform class for every
    supported typecode (see this module's own docstring for the design)."""

    __emit_cpp__("""
    protected: std::vector<uint8_t> _storage;

    public: struct natpy_bad_tc {};

    // The single typecode table: calls `f` with a value of the C element type `code` names, or of
    // natpy_bad_tc for an unknown code.
    public: template <typename F>
    static auto natpy_visit_tc(int64_t code, F&& f) {
        switch (code) {
            case 98: return f(int8_t{});
            case 66: return f(uint8_t{});
            case 104: return f(int16_t{});
            case 72: return f(uint16_t{});
            case 105: return f(int32_t{});
            case 73: return f(uint32_t{});
            case 108: return f(long{});
            case 76: return f(static_cast<unsigned long>(0));
            case 113: return f(static_cast<long long>(0));
            case 81: return f(static_cast<unsigned long long>(0));
            case 102: return f(float{});
            case 100: return f(double{});
            default: return f(natpy_bad_tc{});
        }
    }

    public: template <typename C>
    static constexpr bool natpy_good_tc = !std::is_same_v<C, natpy_bad_tc>;

    public: static int64_t natpy_tc_size(int64_t code) {
        return natpy_visit_tc(code, [](auto tag) -> int64_t {
            using C = decltype(tag);
            if constexpr (natpy_good_tc<C>) return static_cast<int64_t>(sizeof(C)); else return 0;
        });
    }

    // Whether the typecode's C type is the family (integer vs floating) `T` is.
    public: static bool natpy_tc_matches_element(int64_t code) {
        return natpy_visit_tc(code, [](auto tag) -> bool {
            using C = decltype(tag);
            if constexpr (natpy_good_tc<C>) return std::is_floating_point_v<C> == std::is_floating_point_v<T>;
            else return false;
        });
    }

    // Every itemsize is a power of two, so the element count is a shift, not a 64-bit divide. The
    // shift is on a uint64_t and countr_zero(0) is at most 32, so an unset itemsize (empty storage)
    // is still a defined 0.
    public: int64_t natpy_len() const {
        return static_cast<int64_t>(static_cast<uint64_t>(this->_storage.size()) >>
                                    std::countr_zero(static_cast<uint32_t>(this->_itemsize)));
    }

    // A frozen region's hoisted storage and its element kind (refcount-elision.md Phase 3f): 0 int8, 1 uint8,
    // 2 int16, 3 uint16, 4 int32, 5 uint32, 6 int64, 7 uint64, 8 float, 9 double -- the typecode's C type by width
    // and signedness ('l'/'L' are long's width), so codegen dispatches over these ten instead of the twelve codes.
    public: const uint8_t* natpy_cdata() const { return this->_storage.data(); }
    public: uint8_t* natpy_data() { return this->_storage.data(); }
    public: int64_t natpy_kind() const {
        return natpy_visit_tc(this->_tc, [](auto tag) -> int64_t {
            using C = decltype(tag);
            if constexpr (!natpy_good_tc<C>) {
                return -1;
            } else if constexpr (std::is_floating_point_v<C>) {
                return sizeof(C) == 4 ? 8 : 9;
            } else {
                const int64_t w = sizeof(C) == 1 ? 0 : sizeof(C) == 2 ? 2 : sizeof(C) == 4 ? 4 : 6;
                return w + (std::is_signed_v<C> ? 0 : 1);
            }
        });
    }

    // `array(typecode, [a, b, c])` with a display initializer (emit_source.cpp): the elements, already evaluated,
    // appended one by one exactly as `extend` would, without the list.
    public: static NatPy::rt::Ref<array<T>> natpy_from_values(const NatPy::rt::Ref<NatPy::builtins::str>& typecode,
                                                              std::initializer_list<T> values) {
        auto out = NatPy::rt::natpy_make_init<array<T>>(typecode);
        out->_storage.reserve(values.size() * static_cast<size_t>(out->_itemsize));
        for (const T& v : values) out->append(v);
        return out;
    }

    // `dst[a:b] = src[c:d]` with both slices unstepped and of one length and both arrays of one typecode: the
    // bytes are moved in place (memmove: CPython copies the source slice first, which an overlap needs). False
    // when the store must take the general path (a length change, a step, another typecode).
    public: bool natpy_copy_slice(const NatPy::rt::Slice& to, const array<T>* src, const NatPy::rt::Slice& from) {
        if (to.step.has_value() || from.step.has_value() || src->_tc != this->_tc) return false;
        NatPy::rt::NormalizedRange d = NatPy::rt::natpy_normalize_slice(to, this->natpy_len());
        NatPy::rt::NormalizedRange s = NatPy::rt::natpy_normalize_slice(from, src->natpy_len());
        if (d.length != s.length) return false;
        const size_t w = static_cast<size_t>(this->_itemsize);
        if (s.length > 0) {
            std::memmove(this->_storage.data() + static_cast<size_t>(d.start) * w,
                         src->_storage.data() + static_cast<size_t>(s.start) * w, static_cast<size_t>(s.length) * w);
        }
        return true;
    }

    public: T natpy_load(int64_t index) const {
        const uint8_t* base = this->_storage.data() + static_cast<size_t>(index) * static_cast<size_t>(this->_itemsize);
        return natpy_visit_tc(this->_tc, [&](auto tag) -> T {
            using C = decltype(tag);
            if constexpr (natpy_good_tc<C>) {
                C v;
                std::memcpy(&v, base, sizeof(C));
                return static_cast<T>(v);
            } else {
                throw std::runtime_error("array: corrupt typecode");
            }
        });
    }

    public: void natpy_store(int64_t index, T value) {
        uint8_t* base = this->_storage.data() + static_cast<size_t>(index) * static_cast<size_t>(this->_itemsize);
        natpy_visit_tc(this->_tc, [&](auto tag) -> int {
            using C = decltype(tag);
            if constexpr (natpy_good_tc<C>) {
                C v = static_cast<C>(value);
                std::memcpy(base, &v, sizeof(C));
                return 0;
            } else {
                throw std::runtime_error("array: corrupt typecode");
            }
        });
    }

    // 0 in range, 1 above the maximum, 2 below the minimum, for the element C type `C`. A float
    // typecode has no range check.
    public: template <typename C>
    static int natpy_range_status_for(T value) {
        if constexpr (natpy_good_tc<C> && std::is_integral_v<C> && std::is_integral_v<T>) {
            if constexpr (std::is_signed_v<C>) {
                if constexpr (sizeof(C) < sizeof(int64_t)) {
                    if (value < static_cast<T>(std::numeric_limits<C>::min())) return 2;
                    if (value > static_cast<T>(std::numeric_limits<C>::max())) return 1;
                }
            } else {
                if (value < 0) return 2;
                if constexpr (sizeof(C) < sizeof(int64_t)) {
                    if (value > static_cast<T>(std::numeric_limits<C>::max())) return 1;
                }
            }
        }
        return 0;
    }

    public: int natpy_range_status(T value) const {
        return natpy_visit_tc(this->_tc, [&](auto tag) -> int {
            return natpy_range_status_for<decltype(tag)>(value);
        });
    }

    // The native subscript store (emit_source.cpp's emit_subscript_assign): normalizes the index,
    // then ONE typecode dispatch that range-checks and stores. A failed range check leaves the
    // element untouched and raises through `_range_error` (cold, out of line).
    public: void setitem(int64_t index, T value) {
        int64_t n = this->natpy_len();
        int64_t safe = index >= 0 ? index : index + n;
        if (safe < 0 || safe >= n) NatPy::rt::natpy_throw_index_error("array assignment index out of range");
        uint8_t* base = this->_storage.data() + static_cast<size_t>(safe) * static_cast<size_t>(this->_itemsize);
        int status = natpy_visit_tc(this->_tc, [&](auto tag) -> int {
            using C = decltype(tag);
            if constexpr (natpy_good_tc<C>) {
                int bad = natpy_range_status_for<C>(value);
                if (bad != 0) return bad;
                C v = static_cast<C>(value);
                std::memcpy(base, &v, sizeof(C));
                return 0;
            } else {
                throw std::runtime_error("array: corrupt typecode");
            }
        });
        if (status != 0) this->_range_error(status);
    }

    public: std::string natpy_range_message(int status) const {
        return natpy_visit_tc(this->_tc, [&](auto tag) -> std::string {
            using C = decltype(tag);
            std::string name = "value";
            if constexpr (natpy_good_tc<C> && std::is_integral_v<C>) {
                if constexpr (std::is_signed_v<C>) {
                    name = sizeof(C) == 1 ? "signed char" : sizeof(C) == 2 ? "signed short integer" :
                           sizeof(C) == 4 ? "signed integer" : "signed long long";
                } else {
                    name = sizeof(C) == 1 ? "unsigned byte integer" : sizeof(C) == 2 ? "unsigned short" :
                           sizeof(C) == 4 ? "unsigned int" : "unsigned long long";
                }
            }
            return name + (status == 1 ? " is greater than maximum" : " is less than minimum");
        });
    }

    // The native subscript read (emit_source.cpp): an element, or a slice as an array of the same
    // typecode; the `__getitem__` dunder below is what a `Sequence[T]`-typed receiver reaches.
    public: T getitem(int64_t index) const {
        int64_t n = this->natpy_len();
        int64_t safe = index >= 0 ? index : index + n;
        if (safe < 0 || safe >= n) NatPy::rt::natpy_throw_index_error("array index out of range");
        return this->natpy_load(safe);
    }
    public: NatPy::rt::Ref<array<T>> getitem(const NatPy::rt::Slice& slice) const { return this->natpy_slice(slice); }

    // A fresh empty array of this array's own typecode.
    public: NatPy::rt::Ref<array<T>> natpy_fresh() const {
        auto out = NatPy::rt::natpy_make_ref<array<T>>();
        out->_tc = this->_tc;
        out->_itemsize = this->_itemsize;
        return out;
    }

    // Element-wise ordering, as for a list: the first differing pair decides, else the lengths.
    // op: 0 <, 1 <=, 2 >, 3 >=.
    // `==` and the orderings (0 `<`, 1 `<=`, 2 `>`, 3 `>=`) against an array of any item type.
    public: template <typename U> bool natpy_equals(const NatPy::rt::Ref<array<U>>& other) const {
        const int64_t n = this->natpy_len();
        if (n != other->natpy_len()) return false;
        for (int64_t i = 0; i < n; ++i) {
            if (!NatPy::rt::natpy_value_equal(this->natpy_load(i), other->natpy_load(i))) return false;
        }
        return true;
    }
    public: template <typename U> bool natpy_order(int op, const NatPy::rt::Ref<array<U>>& other) const {
        const int64_t la = this->natpy_len();
        const int64_t lb = other->natpy_len();
        int c = 0;  // 2: a NaN decides, and every ordering is False
        for (int64_t i = 0; c == 0 && i < std::min(la, lb); ++i) {
            c = NatPy::rt::natpy_value_compare(this->natpy_load(i), other->natpy_load(i));
        }
        if (c == 0) c = la < lb ? -1 : la > lb ? 1 : 0;
        switch (op) {
            case 0: return c == -1;
            case 1: return c == -1 || c == 0;
            case 2: return c == 1;
            default: return c == 1 || c == 0;
        }
    }

    public: NatPy::rt::Ref<array<T>> natpy_slice(const NatPy::rt::Slice& slice) const {
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, this->natpy_len());
        auto out = this->natpy_fresh();
        size_t isz = static_cast<size_t>(this->_itemsize);
        out->_storage.reserve(static_cast<size_t>(r.length) * isz);
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            const uint8_t* src = this->_storage.data() + static_cast<size_t>(curr) * isz;
            out->_storage.insert(out->_storage.end(), src, src + isz);
            curr += r.step;
        }
        return out;
    }

    // `a[slice] = rep`: `rep` is a snapshot, so `a[:] = a` reads the old items.
    public: void natpy_assign_slice(const NatPy::rt::Slice& slice, const std::vector<uint8_t>& rep) {
        size_t isz = static_cast<size_t>(this->_itemsize);
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, this->natpy_len());
        if (r.step == 1) {
            int64_t stop = std::max(r.start, r.stop);
            this->_storage.erase(this->_storage.begin() + r.start * static_cast<int64_t>(isz),
                                 this->_storage.begin() + stop * static_cast<int64_t>(isz));
            this->_storage.insert(this->_storage.begin() + r.start * static_cast<int64_t>(isz),
                                  rep.begin(), rep.end());
        } else {
            int64_t count = static_cast<int64_t>(rep.size() / isz);
            if (count != r.length) {
                NatPy::rt::natpy_throw_value_error(
                    "attempt to assign array of size " + std::to_string(count) +
                    " to extended slice of size " + std::to_string(r.length));
            }
            int64_t curr = r.start;
            for (int64_t i = 0; i < count; ++i) {
                std::memcpy(this->_storage.data() + static_cast<size_t>(curr) * isz,
                            rep.data() + static_cast<size_t>(i) * isz, isz);
                curr += r.step;
            }
        }
    }

    public: void natpy_delete_slice(const NatPy::rt::Slice& slice) {
        size_t isz = static_cast<size_t>(this->_itemsize);
        NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(slice, this->natpy_len());
        if (r.step == 1) {
            int64_t stop = std::max(r.start, r.stop);
            this->_storage.erase(this->_storage.begin() + r.start * static_cast<int64_t>(isz),
                                 this->_storage.begin() + stop * static_cast<int64_t>(isz));
            return;
        }
        std::vector<bool> drop(static_cast<size_t>(this->natpy_len()), false);
        int64_t curr = r.start;
        for (int64_t i = 0; i < r.length; ++i) {
            drop[static_cast<size_t>(curr)] = true;
            curr += r.step;
        }
        size_t out = 0;
        for (size_t i = 0; i < drop.size(); ++i) {
            if (drop[i]) continue;
            if (out != i) std::memmove(this->_storage.data() + out * isz, this->_storage.data() + i * isz, isz);
            ++out;
        }
        this->_storage.resize(out * isz);
    }
    """)

    _itemsize: int
    _tc: int

    def __init__(
        self,
        typecode: str,
        initializer: bytes | bytearray | Iterable[T] | None = None,
    ) -> None:
        if len(typecode) != 1:
            raise TypeError(f"array() argument 1 must be a unicode character, not a string of length {len(typecode)}")
        code: int = ord(typecode)
        size: int = __emit_cpp__[int]("natpy_tc_size(code)")
        if size == 0:
            raise ValueError(
                "bad typecode (must be b, B, h, H, i, I, l, L, q, Q, f or d)"
            )
        if not __emit_cpp__[bool]("natpy_tc_matches_element(code)"):
            raise ValueError("typecode '" + typecode + "' does not match the element type")
        self._tc = code
        self._itemsize = size
        if initializer is None:
            return
        if isinstance(initializer, bytes):
            self.frombytes(initializer)
        elif isinstance(initializer, bytearray):
            self.frombytes(initializer)
        else:
            self.extend(initializer)

    @property
    def typecode(self) -> str:
        return chr(self._tc)

    @property
    def itemsize(self) -> int:
        return self._itemsize

    def __len__(self) -> int:
        return __emit_cpp__[int]("this->natpy_len()")

    def __bool__(self) -> bool:
        return __emit_cpp__[bool]("!this->_storage.empty()")

    # Mutable, so unhashable, as in CPython.
    def __hash__(self) -> int:
        raise TypeError("unhashable type: 'array.array'")

    # The cold OverflowError of a failed range check (`status` from natpy_range_status), shared by
    # `_check_range` and the native `setitem`.
    def _range_error(self, status: int) -> None:
        raise OverflowError(__emit_cpp__[str]("NatPy::rt::natpy_make_ref<NatPy::builtins::str>(this->natpy_range_message(status))"))

    def _check_range(self, value: T) -> None:
        status: int = __emit_cpp__[int]("this->natpy_range_status(value)")
        if status != 0:
            self._range_error(status)

    def append(self, value: T) -> None:
        self._check_range(value)
        __emit_cpp__("""
        this->_storage.resize(this->_storage.size() + static_cast<size_t>(this->_itemsize));
        this->natpy_store(this->natpy_len() - 1, value);
        """)

    def extend(self, values: Iterable[T]) -> None:
        if isinstance(values, array[T]):
            self._append_array(values)
            return
        # Materialized first, so `a.extend(a)`-like aliasing cannot loop.
        items: list[T] = list(values)
        for v in items:
            self.append(v)

    def _append_array(self, other: array[T]) -> None:
        if other._tc != self._tc:
            raise TypeError("can only extend with array of same kind")
        __emit_cpp__("""
        std::vector<uint8_t> tail = other->_storage;
        this->_storage.insert(this->_storage.end(), tail.begin(), tail.end());
        """)

    @overload
    def insert(self, index: int, value: T) -> None: ...
    @overload
    def insert(self, index: SupportsIndex, value: T) -> None: ...
    def insert(self, index: int | SupportsIndex, value: T) -> None:
        if isinstance(index, int):
            self._insert_at(index, value)
        else:
            self._insert_at(index.__index__(), value)

    # Out-of-range indices clamp to the nearest end, as for `list.insert`.
    def _insert_at(self, index: int, value: T) -> None:
        self._check_range(value)
        __emit_cpp__("""
        int64_t n = this->natpy_len();
        int64_t at = index;
        if (at < 0) { at += n; if (at < 0) at = 0; }
        else if (at > n) at = n;
        this->_storage.insert(this->_storage.begin() + at * static_cast<int64_t>(this->_itemsize),
                              static_cast<size_t>(this->_itemsize), static_cast<uint8_t>(0));
        this->natpy_store(at, value);
        """)

    @overload
    def pop(self, index: int = -1) -> T: ...
    @overload
    def pop(self, index: SupportsIndex) -> T: ...
    def pop(self, index: int | SupportsIndex = -1) -> T:
        if isinstance(index, int):
            return self._pop_at(index)
        else:
            return self._pop_at(index.__index__())

    def _pop_at(self, index: int) -> T:
        n: int = len(self)
        if n == 0:
            raise IndexError("pop from empty array")
        safe: int = index if index >= 0 else index + n
        if safe < 0 or safe >= n:
            raise IndexError("pop index out of range")
        result: T = __emit_cpp__[T]("this->natpy_load(safe)")
        __emit_cpp__("""
        this->_storage.erase(this->_storage.begin() + safe * static_cast<int64_t>(this->_itemsize),
                             this->_storage.begin() + (safe + 1) * static_cast<int64_t>(this->_itemsize));
        """)
        return result

    def remove(self, value: T) -> None:
        found: int = self._find(value, 0, None)
        if found < 0:
            raise ValueError("array.remove(x): x not in array")
        del self[found]

    def reverse(self) -> None:
        __emit_cpp__("""
        size_t isz = static_cast<size_t>(this->_itemsize);
        int64_t n = this->natpy_len();
        std::vector<uint8_t> tmp(isz);
        for (int64_t i = 0, j = n - 1; i < j; ++i, --j) {
            uint8_t* a = this->_storage.data() + static_cast<size_t>(i) * isz;
            uint8_t* b = this->_storage.data() + static_cast<size_t>(j) * isz;
            std::memcpy(tmp.data(), a, isz);
            std::memcpy(a, b, isz);
            std::memcpy(b, tmp.data(), isz);
        }
        """)

    def clear(self) -> None:
        __emit_cpp__("this->_storage.clear();")

    def byteswap(self) -> None:
        __emit_cpp__("""
        size_t isz = static_cast<size_t>(this->_itemsize);
        for (size_t at = 0; at + isz <= this->_storage.size(); at += isz) {
            std::reverse(this->_storage.begin() + static_cast<int64_t>(at),
                         this->_storage.begin() + static_cast<int64_t>(at + isz));
        }
        """)

    def buffer_info(self) -> tuple[int, int]:
        address: int = __emit_cpp__[int]("static_cast<int64_t>(reinterpret_cast<intptr_t>(this->_storage.data()))")
        return (address, len(self))

    # `int` declared first (zero-overhead dispatch), like every other `Sequence[T]` implementer.
    @overload
    def __getitem__(self, index: int) -> T: ...
    @overload
    def __getitem__(self, index: SupportsIndex) -> T: ...
    @overload
    def __getitem__(self, index: slice) -> Sequence[T]: ...
    def __getitem__(self, index: int | SupportsIndex | slice) -> T | Sequence[T]:
        if isinstance(index, slice):
            return self[index]
        elif isinstance(index, int):
            n: int = len(self)
            safe: int = index if index >= 0 else index + n
            if safe < 0 or safe >= n:
                raise IndexError("array index out of range")
            return __emit_cpp__[T]("this->natpy_load(safe)")
        else:
            return self[index.__index__()]

    # The slice arm's value is `Iterable[T]` to match `MutableSequence`; only an array of the same
    # typecode is accepted at runtime, as in CPython.
    @overload
    def __setitem__(self, key: int, value: T) -> None: ...
    @overload
    def __setitem__(self, key: SupportsIndex, value: T) -> None: ...
    @overload
    def __setitem__(self, key: slice, value: Iterable[T]) -> None: ...
    def __setitem__(self, key: int | SupportsIndex | slice, value: T | Iterable[T]) -> None:
        if isinstance(key, slice):
            self._assign_slice(key, value)
        elif isinstance(key, int):
            self._assign_at(key, value)
        else:
            self._assign_at(key.__index__(), value)

    def _assign_at(self, index: int, value: T) -> None:
        n: int = len(self)
        safe: int = index if index >= 0 else index + n
        if safe < 0 or safe >= n:
            raise IndexError("array assignment index out of range")
        self._check_range(value)
        __emit_cpp__("this->natpy_store(safe, value);")

    def _assign_slice(self, key: slice, values: Iterable[T]) -> None:
        if not isinstance(values, array[T]):
            raise TypeError("can only assign array to array slice")
        other: array[T] = values
        if other._tc != self._tc:
            raise TypeError("bad argument type for built-in operation")
        __emit_cpp__("""
        std::vector<uint8_t> snapshot = other->_storage;
        this->natpy_assign_slice(key, snapshot);
        """)

    @overload
    def __delitem__(self, key: int) -> None: ...
    @overload
    def __delitem__(self, key: SupportsIndex) -> None: ...
    @overload
    def __delitem__(self, key: slice) -> None: ...
    def __delitem__(self, key: int | SupportsIndex | slice) -> None:
        if isinstance(key, slice):
            __emit_cpp__("this->natpy_delete_slice(key);")
        elif isinstance(key, int):
            self._delete_at(key)
        else:
            self._delete_at(key.__index__())

    def _delete_at(self, index: int) -> None:
        n: int = len(self)
        safe: int = index if index >= 0 else index + n
        if safe < 0 or safe >= n:
            raise IndexError("array assignment index out of range")
        __emit_cpp__("""
        this->_storage.erase(this->_storage.begin() + safe * static_cast<int64_t>(this->_itemsize),
                             this->_storage.begin() + (safe + 1) * static_cast<int64_t>(this->_itemsize));
        """)

    def __add__(self, other: array[T]) -> array[T]:
        if other._tc != self._tc:
            raise TypeError("bad argument type for built-in operation")
        result: array[T] = __emit_cpp__[array[T]]("this->natpy_fresh()")
        __emit_cpp__("""
        result->_storage = this->_storage;
        result->_storage.insert(result->_storage.end(), other->_storage.begin(), other->_storage.end());
        """)
        return result

    def __iadd__(self, other: array[T]) -> array[T]:
        if other._tc != self._tc:
            raise TypeError("can only extend with array of same kind")
        self._append_array(other)
        return self

    def __mul__(self, n: int) -> array[T]:
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, 1)") < 0:
            raise MemoryError("")
        result: array[T] = __emit_cpp__[array[T]]("this->natpy_fresh()")
        if n > 0:
            __emit_cpp__("NatPy::rt::natpy_append_repeated(result->_storage, this->_storage, static_cast<size_t>(n));")
        return result

    def __rmul__(self, n: int) -> array[T]:
        return self.__mul__(n)

    def __imul__(self, n: int) -> array[T]:
        if n <= 0:
            __emit_cpp__("this->_storage.clear();")
            return self
        if __emit_cpp__[int]("NatPy::rt::natpy_repeated_len(this->_storage.size(), n, 1)") < 0:
            raise MemoryError("")
        __emit_cpp__("NatPy::rt::natpy_append_repeated(this->_storage, this->_storage, static_cast<size_t>(n - 1));")
        return self

    def __copy__(self) -> array[T]:
        result: array[T] = __emit_cpp__[array[T]]("this->natpy_fresh()")
        __emit_cpp__("result->_storage = this->_storage;")
        return result

    # Element-wise, across typecodes too (`array('i', [1]) == array('l', [1])`).
    def __eq__(self, other: array[T]) -> bool:
        return __emit_cpp__[bool]("this->natpy_equals(other)")

    def __lt__(self, other: array[T]) -> bool:
        return __emit_cpp__[bool]("this->natpy_order(0, other)")

    def __le__(self, other: array[T]) -> bool:
        return __emit_cpp__[bool]("this->natpy_order(1, other)")

    def __gt__(self, other: array[T]) -> bool:
        return __emit_cpp__[bool]("this->natpy_order(2, other)")

    def __ge__(self, other: array[T]) -> bool:
        return __emit_cpp__[bool]("this->natpy_order(3, other)")

    def __repr__(self) -> str:
        if len(self) == 0:
            return "array('" + self.typecode + "')"
        return "array('" + self.typecode + "', " + repr(self.tolist()) + ")"

    # `value: object`, like `Sequence`'s own search methods (collections.md §6a): an
    # operand of any type matches when Python `==` says so -- for an array's numeric
    # elements, when it is a number this array's own element type holds exactly.
    def __contains__(self, key: object) -> bool:
        return self._find(key, 0, None) >= 0

    def index(self, value: T, start: int = 0, stop: int | None = None) -> int:
        found: int = self._find(value, start, stop)
        if found < 0:
            raise ValueError("array.index(x): x not in array")
        return found

    def count(self, value: T) -> int:
        total: int = 0
        __emit_cpp__("""
        if (std::optional<T> key = NatPy::rt::natpy_lookup_key<T>(value)) {
            int64_t n = this->natpy_len();
            for (int64_t i = 0; i < n; ++i) {
                if (this->natpy_load(i) == *key) total += 1;
            }
        }
        """)
        return total

    # Generic (not `T`-typed): `__contains__` calls this with an `object` operand,
    # `index` with a `T` one -- `natpy_lookup_key<T>` does the actual match/convert
    # from whichever static type `U` the caller passed, same shape as `_Sequence.index`.
    def _find[U](self, value: U, start: int, stop: int | None) -> int:
        return __emit_cpp__[int]("""[&]() -> int64_t {
            std::optional<T> key = NatPy::rt::natpy_lookup_key<T>(value);
            if (!key) return -1;
            NatPy::rt::NormalizedRange r = NatPy::rt::natpy_normalize_slice(NatPy::rt::Slice(start, stop), this->natpy_len());
            for (int64_t i = r.start; i < r.stop; ++i) {
                if (this->natpy_load(i) == *key) return i;
            }
            return -1;
        }()""")

    def __iter__(self) -> Iterator[T]:
        return __emit_cpp__[Iterator[T]]("NatPy::rt::natpy_make_ref<array_iterator<T>>(NatPy::rt::natpy_self_ref(this))")

    def __reversed__(self) -> Iterator[T]:
        result: list[T] = list()
        i: int = len(self) - 1
        while i >= 0:
            result.append(self[i])
            i = i - 1
        return result.__iter__()

    def tolist(self) -> list[T]:
        result: list[T] = list()
        n: int = len(self)
        i: int = 0
        while i < n:
            result.append(self[i])
            i = i + 1
        return result

    def fromlist(self, items: list[T]) -> None:
        # CPython: "atomic on error" -- validate every item's range before
        # appending any of them, so a bad element leaves `self` unchanged.
        for item in items:
            self._check_range(item)
        for item in items:
            self.append(item)

    def tobytes(self) -> bytes:
        result: bytes = bytes()
        __emit_cpp__("result->natpy_assign_bytes(this->_storage.data(), this->_storage.size());")
        return result

    def frombytes(self, b: bytes | bytearray) -> None:
        if len(b) % self._itemsize != 0:
            raise ValueError("bytes length not a multiple of item size")
        __emit_cpp__("""
        std::vector<uint8_t> tail = b->natpy_storage();
        this->_storage.insert(this->_storage.end(), tail.begin(), tail.end());
        """)


class array_iterator[T](Iterator[T]):
    _index: int

    __emit_cpp__("protected: NatPy::rt::Ref<array<T>> _source;")
    __emit_cpp__("public: explicit array_iterator(NatPy::rt::Ref<array<T>> source) : _source(std::move(source)), _index(-1) {}")

    def __iter__(self) -> Iterator[T]:
        return self

    def __next__(self) -> bool:
        self._index = self._index + 1
        return __emit_cpp__[bool]("this->_index < this->_source->natpy_len()")

    def __value__(self) -> T:
        return __emit_cpp__[T]("this->_source->natpy_load(this->_index)")
