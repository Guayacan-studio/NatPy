# Strings (`str`)

> `str` is mapped to an **immutable reference type**: a reference-counted handle
> (`Ref<str>`) around a heap-allocated, constant payload. This keeps
> `str` fields inside value types flat (8 bytes) while the text data is shared
> safely.

## 1. The immutable `str` layout

The Python-visible `str` is a real, stdlib-compiled Python class —
`class str(Sequence[str])` in `natpy_stdlib/builtins.py` — whose raw storage
is a `StringStorage` field (`_storage`) bridged in via the class-body
`__emit_cpp__` mechanism ([cpp-glue.md](../04-compiler-internals/cpp-glue.md)).
`StringStorage` (the RT `string.h` type) encapsulates the text data and
completely conceals any mutating
operations. `str` is a **reference type**: a reference-counted handle
(`Ref<str>`, i.e. `Ref<NatPy::builtins::str>`) around a
heap-allocated, constant payload.

```cpp
#include <string>
#include <string_view>

// The reference-type payload hidden behind NatPy's 'str' type. The real
// Python-visible `str` (NatPy::builtins::str, natpy_stdlib/builtins.py)
// wraps one of these (string.h).
class StringStorage : public object {
public:
    // By value, so an rvalue caller (a freshly-built slice or concatenation
    // result) moves its buffer in; no `std::string_view` overload exists,
    // deliberately, since it would make `StringStorage("literal")`
    // ambiguous.
    explicit StringStorage(std::string utf8)
        : data_(std::move(utf8)), ncodepoints_(utf8_codepoint_count(data_)) {}

    // data_ IS the UTF-8 buffer -- there is no separate materialized copy to
    // keep in sync, and no boundary re-encoding step anywhere.
    std::string_view bytes() const noexcept { return data_; }
    size_t nbytes() const noexcept { return data_.size(); }
    std::string utf8() const { return data_; }
    std::string view() const { return data_; }
    const char* c_str() const noexcept { return data_.c_str(); }

    // Codepoint count, cached once at construction -- O(1) always, never a
    // decode walk (see §5's complexity contract).
    size_t length() const noexcept { return ncodepoints_; }

private:
    std::string data_;       // UTF-8 bytes; no mutating surface -- immutable by construction.
    size_t ncodepoints_ = 0; // cached at construction; data_ never mutates, so this can't go stale.
};
```

## 2. Physical layout of a mixed `@value_type` dataclass

Because `str` is a reference type, it behaves like any other pointer when
nested inside an immutable structure: it occupies exactly 8 bytes (the size of
the intrusive pointer `Ref<NatPy::builtins::str>`).

```python
# Python (NatPy source)
@dataclass(frozen=True)
@value_type
class UserToken:
    id: int
    secret_key: str
    weight: float
```

```cpp
// C++ (emitted) — flat 24-byte structure.
struct UserToken {
    int64_t  id;          // 8 bytes (value type)
    Ref<str> secret_key;  // 8 bytes (reference-type pointer wrapper)
    double   weight;      // 8 bytes (value type)

    UserToken(int64_t i, Ref<str> s, double w)
        : id(i), secret_key(std::move(s)), weight(w) {}
};
```

Memory map on the stack:

```
Stack Frame [ UserToken Instance ]
├── Offset 0:  [ 64-bit Integer ID ]   (direct data)
├── Offset 8:  [ 64-bit Ref Pointer ] ───► Heap Memory [ str (ref_count=1) ]
└── Offset 16: [ 64-bit Double Weight ] (direct data)
```

The struct is an unfragmented 24-byte block; the strings themselves live safely
on the heap, shared across variables via standard reference counting.

## 3. Structural equality for `str`

To support Python's content-based string comparison, the stdlib class
`str` (`NatPy::builtins::str`) declares friend `operator==` overloads — a
`Ref<str>` x `Ref<str>` pair plus mixed `Ref<str>` x
`Ref<StringStorage>` pairs — comparing the underlying UTF-8 bytes by
content, via `StringStorage::equals`. These operators are reused by the
dataclass `operator==` machinery in
[operators-dunders.md](../03-semantics/operators-dunders.md).

```cpp
// Friend operator== added to builtins::str (natpy_stdlib/builtins.py),
// comparing the wrapped StringStorage's content directly (string.h carries
// no Ref<StringStorage> operator== of its own).
friend bool operator==(const Ref<str>& lhs, const Ref<str>& rhs) {
    if (!lhs || !rhs) return bool(lhs) == bool(rhs);  // fast path: both null / pointer-identical
    return lhs->_storage.equals(rhs->_storage);  // deep content compare, byte-for-byte
}
```

Ordering (`<`/`<=`/`>`/`>=`) follows the same shape via
`StringStorage::compare`, returning a `std::strong_ordering` from a raw
`data_ <=> other.data_` byte comparison. UTF-8 byte-lexicographic order is
order-isomorphic to codepoint order (see §5), so this is exactly the same
ordering CPython's codepoint comparison produces.

### Mixed nullable/non-nullable comparison

A `str | None`-typed expression (`NullableRef<str>`) compared directly
against a non-nullable `str` (`Ref<str>`) — e.g. `some_optional_str_fn(...)
== "literal"` — needs
`==`/`!=` overloads of its own: neither handle has an implicit conversion to
the other, so the content-equality `operator==` above (which only takes two
`Ref<str>`) doesn't apply directly. `object.h` (not `string.h`, since
the shape is generic to any `T`, not just `str`) adds a small set of
template overloads that compose with it:

```cpp
// object.h -- generic, composes with whatever Ref<T> == Ref<T> overload T
// provides (str's content-equality operator== above, for str).
template <typename T>
bool operator==(const NullableRef<T>& lhs, const Ref<T>& rhs) {
    if (lhs.is_none()) return false;   // None never compares equal to a real value
    return lhs.unwrap() == rhs;
}
template <typename T>
bool operator==(const Ref<T>& lhs, const NullableRef<T>& rhs) { return rhs == lhs; }
template <typename T>
bool operator!=(const NullableRef<T>& lhs, const Ref<T>& rhs) { return !(lhs == rhs); }
template <typename T>
bool operator!=(const Ref<T>& lhs, const NullableRef<T>& rhs) { return !(lhs == rhs); }
```

## 4. Concatenation

A single `str1 + str2` creates a brand-new heap-allocated `str`
immediately, lowered through `builtins::str`'s friend `operator+` (emitted
as `(lhs + rhs)`): the call allocates a fresh immutable payload.

For a **chain** of 3-or-more concatenations (`a + b + c + ...`, detected by
walking the `BinOp` tree's left spine — `emit_source.cpp`'s
`collect_str_add_chain`), the compiler folds the whole chain into a single
builder pass instead of allocating one intermediate `str` per `+`: it
accumulates into one `std::string`-backed buffer of raw UTF-8 bytes via
`->bytes()`/`+=` and only wraps the final result in one `str` at the end.
The reserve is sized in **bytes** (`->nbytes()`), not codepoints
(`->length()`) — reserving by codepoint count would under-size the buffer by
up to 4x for non-ASCII text and reintroduce the reallocations this fold
exists to avoid.

```python
# Python (NatPy source)
result: str = a + b + c + d
```

```cpp
// C++ (emitted) — one buffer, one final allocation, not three intermediates.
Ref<NatPy::builtins::str> result = [&] {
    std::string buf;
    buf.reserve(a->nbytes() + b->nbytes() + c->nbytes() + d->nbytes());
    buf += a->bytes();
    buf += b->bytes();
    buf += c->bytes();
    buf += d->bytes();
    return NatPy::rt::natpy_make_ref<NatPy::builtins::str>(std::move(buf));
}();
```

A plain 2-operand `a + b` (chain length under 3, where folding buys nothing)
falls back to the direct one-allocation-per-`+` lowering, as does a chain
whose operands are not statically known to all be `str` concatenation (e.g.
mixed with a user `__add__` override) — the checker resolves plain
`str + str` before any `resolved_dunder` override could apply, so this
lowering is only ever reached for genuine, statically-plain `str`
concatenation.

`sep.join(items)` over a `list[str]` or a `tuple[str, ...]` reads the items twice, once for the size and
once to copy (`natpy_put_bytes`, `natpy_rt/string.h`); any other iterable is first collected into a list,
so an iterator that changes the list it walks is seen as in CPython. One item comes back itself.
`s * n` likewise builds its bytes once, and both know the result's codepoint count without scanning it.

## 5. Indexing, slicing, iteration

These three primitives are a prerequisite for
[the stdlib string methods](../05-stdlib/scope-triage.md) (`upper`, `split`,
`strip`, `join`, and the rest) — every one of those is written as ordinary
NatPy-stdlib Python looping over `str` via these operations, not as a new C++
method per stdlib function.

**Decision: indexing, `len`, slicing, and iteration are codepoint-addressed**,
matching CPython's own Unicode-codepoint-oriented `str` semantics — *not*
byte-oriented. `s[i]` is the `i`-th codepoint, `len(s)` is a codepoint count,
`s[a:b]` slices by codepoint offsets, and `for ch in s:` yields one
length-1-`str` codepoint per step — all identical to CPython's own
observable behavior. Only the **complexity** of getting there depends on
encoding: `StringStorage` stores the text as UTF-8 bytes (`std::string data_`)
plus a codepoint count cached once at construction. This is the headline
trade-off, so it is worth stating precisely:

- `len()`/`length()` is **O(1) always** — it reads the cached count, never
  decodes.
- `is_ascii()` is `ncodepoints_ == nbytes()`. This equivalence holds because
  every codepoint occupies at least one byte, so `ncodepoints_ <= nbytes()`
  always; equality is only possible when every codepoint is exactly one
  byte, i.e. the whole string is ASCII.
- **Indexing/slicing a pure-ASCII string is O(1)**: codepoint index == byte
  index (`is_ascii()`'s invariant), so `getitem_storage`/slicing index
  straight into `data_` with no decode.
- **Indexing/slicing a non-ASCII string is O(1) amortized, after a one-time O(n) index build.**
  A codepoint index maps to a byte offset through `byte_offset()`: the first lookup on a
  non-ASCII string of at least 256 codepoints builds a table with one byte offset per 64
  codepoints (`offset_index()`, `4 * n / 64` bytes), and every lookup then walks fewer than 64
  codepoints from a checkpoint. The table is published once through a compare-exchange (a string
  is shared across threads and never changes, so every thread would build the same table) and
  freed with the string; shorter non-ASCII strings are walked from the front, which is cheaper
  than building a table. A contiguous slice (`s[a:b]`, step 1) of non-ASCII text is the bytes
  between two `byte_offset()` results -- no walk of the whole string, and the result's
  codepoint count is the slice length, so it is not recounted. A stepped or reversed slice of
  non-ASCII text still builds one `(byte_offset, length)` span table over the whole string,
  O(n) per slice.
- **What the table costs.** Every `StringStorage` carries the table pointer, 8 bytes whether or
  not it is ever built (ASCII and short strings never build one). Building it is one O(n) pass over
  the string at its first non-ASCII index or contiguous slice, plus `4 * ceil(n / 64)` bytes that
  live as long as the string -- a few percent of a long string's own size. A program that indexes a
  long non-ASCII string once pays that pass for nothing; one that indexes it many times pays it
  once. Building is not locked: threads that race on the first access each build a table and one
  wins (the others free theirs), so no reader ever waits. Invalid UTF-8 (a stray continuation byte,
  a truncated final sequence) is indexed by the same rule the codepoint count uses (an invalid lead
  byte is one codepoint of one byte, a truncated sequence at the end is one codepoint), so
  `byte_offset` never reads past the buffer. Tests: `tests/cases/str_non_ascii_indexing.py` (a
  200k-codepoint string indexed and sliced 200k times) and `tests/unit/string_storage_test.cpp`
  (the 255/256-codepoint boundary, stride boundaries, invalid and truncated UTF-8, concurrent first
  access).
- Methods written over slices (`find`, `rfind`, `count`, `replace`, ...) are O(n * m) by
  construction -- one slice per candidate position -- whatever the encoding; prefer
  `in`/`split`/`startswith` where they fit.

```cpp
// StringStorage (runtime/include/natpy_rt/string.h) — the RT core
// `builtins::str` (natpy_stdlib/builtins.py) bridges into via a class-body
// `__emit_cpp__` storage field; it is the sole RT spelling of the string
// primitive.
class StringStorage : public object {
private:
    std::string data_;       // UTF-8 bytes; the sole representation, no boundary re-encoding.
    size_t ncodepoints_ = 0; // cached at construction; O(1) length() forever after.

public:
    explicit StringStorage(std::string utf8)
        : data_(std::move(utf8)), ncodepoints_(utf8_codepoint_count(data_)) {}

    std::string_view bytes() const noexcept { return data_; }
    size_t nbytes() const noexcept { return data_.size(); }
    std::string utf8() const { return data_; }
    size_t length() const noexcept { return ncodepoints_; }

    // ncodepoints_ == nbytes()  <=>  pure ASCII (every codepoint is exactly
    // 1 byte); see the complexity contract above.
    bool is_ascii() const noexcept { return ncodepoints_ == data_.size(); }

    // __getitem__(self, index: int) -> str — single codepoint, returned as
    // a fresh string (str has no scalar "char" type). O(1) on ASCII text
    // (codepoint index == byte index); otherwise byte_offset(): a checkpoint
    // table lookup plus a walk of fewer than 64 codepoints.
    StringStorage getitem_storage(int64_t index) const {
        size_t n = length();
        size_t safe_idx = natpy_normalize_and_check_index(index, n);
        if (is_ascii()) {
            return StringStorage(data_.substr(safe_idx, 1), 1);
        }
        size_t off = byte_offset(safe_idx);
        size_t cp_len = utf8_codepoint_length(static_cast<unsigned char>(data_[off]));
        return StringStorage(data_.substr(off, cp_len), 1);
    }

    // __getitem__(self, index: slice) -> str — reuses the same
    // natpy_normalize_slice used by list[T]; see collections.md §4. ASCII text
    // slices `data_` directly (O(1) per element); contiguous non-ASCII slices
    // are the bytes between two byte_offset() results; a stepped non-ASCII
    // slice builds one (byte_offset, length) span table in a single decode
    // pass, then indexes it in O(1) per element.
    StringStorage getitem_storage(const Slice& slice) const {
        // ... (see string.h for the full ASCII fast path / span-table body)
    }
};
```

A compiled `for ch in s:` — and `str.index`/`str.count`, which are themselves
written as ordinary `for ch in self:` loops — takes `builtins::str`'s member
`begin()`/`end()` pair (`emit_source.cpp`'s `is_str_iter`) rather than the
generic `Iterable[T]`/`Iterator[T]` dispatch. That pair returns a
`CharIterator` (natpy_stdlib/builtins.py) holding a **byte** cursor, advanced
by the current codepoint's encoded length, so a full traversal is **O(n)
total regardless of encoding**. Addressing by codepoint index instead would
make each step an O(index) decode walk from the front and a whole loop O(n²)
on any non-ASCII string — the same cost curve as the repeated single
indexing above, which is exactly what iteration must not inherit.

`str_iterator` (below) is the same byte-cursor traversal exposed through the
generic `Iterator[str]` protocol path — an explicit `s.__iter__()` call, or a
`str` value flowing through code statically typed as
`Iterator[str]`/`Iterable[str]`. Both routes are single-pass:

```cpp
// str_iterator (natpy_stdlib/builtins.py) — a byte cursor, not a codepoint
// index, so advancing by one step walks exactly one codepoint's worth of
// bytes: single-pass, O(n) total over the whole string. Reached through the
// generic Iterator[str] protocol dispatch; the compiled `for ch in s:` sugar
// uses CharIterator, which carries the same kind of cursor.
class str_iterator : public Iterator<Ref<str>> {
    Ref<str> _source;
    int64_t _byte_pos = -1;  // -1 = not started; otherwise the current codepoint's first byte

    bool __next__() {
        std::string_view bytes = _source->bytes();
        if (_byte_pos < 0) {
            _byte_pos = 0;
        } else {
            _byte_pos += static_cast<int64_t>(
                utf8_codepoint_length(static_cast<unsigned char>(bytes[_byte_pos])));
        }
        return _byte_pos < static_cast<int64_t>(bytes.size());
    }
    // __value__() decodes exactly the codepoint at _byte_pos, no re-walk.
};
```

```python
# Python (NatPy source)
name: str = "hello"
first: str = name[0]
tail: str = name[1:]
for ch in name:
    print(ch)
```

```cpp
// C++ (emitted) — actual output of `natpy --emit cpp` on the snippet above.
// The literal is a StaticStr descriptor (§7 below), not a raw narrow string.
Ref<str> name = NatPy::rt::natpy_make_ref<str>(NatPy::rt::StaticStr{"hello", 5, 5});
Ref<str> first = name->getitem(INT64_C(0));
Ref<str> tail  = name->getitem(NatPy::rt::Slice(INT64_C(1), std::nullopt, std::nullopt));
for (auto ch : *name) {  // CharIterator yields one Ref<str> per codepoint
    NatPy::rt::natpy_print(ch);
}
```

## 6. `Sequence<Ref<str>>` — `str` as a real `Sequence` interface

`str` genuinely implements `Sequence[str]`: `class str(Sequence[str])` in
`natpy_stdlib/builtins.py`, where `Sequence[T]` is itself a real compiled
Python interface (an ordinary class in the same file, not an
annotation-only marker) — see
[01-type-system/generics.md](../01-type-system/generics.md)'s "Resolved"
section for the full design writeup. `str`'s own `getitem(int64_t)` (the
bridged `StringStorage::getitem_storage`) already returns a length-1
`Ref<str>`, not a scalar "char" type (`str` has none, matching CPython
where `s[i]` is itself a length-1 `str`) — so `Ref<str>` is the
type-correct `Sequence` element type, not a forced mismatch. `len()` is a
thin override forwarding to the pre-existing `length()` (§5 above), which
stays the primary spelling every other call site uses:

```cpp
// class str(Sequence[str]) in natpy_stdlib/builtins.py — the emitted C++
// inheritance is real (Sequence[T] compiles to a C++ class template).
class str : public Sequence<Ref<str>> {
    // ...
    Ref<str> getitem(int64_t index) const override { /* unchanged body */ }
    size_t len() const override { return length(); }
};
```

`isinstance(some_str, Sequence[str])` — spelled as `Sequence[str]`, since
`str` itself already denotes `Ref<str>` at the type-check layer —
lowers to a genuine NTI test, `natpy_isa<Sequence<Ref<str>>>(...)`
([runtime-type-info.md](../01-type-system/runtime-type-info.md)).

## 7. Literal emission

Every `str` literal (`emit_source.cpp`'s `render_str_literal` /
`render_static_str_literal`, `type_mapping.cpp`'s `utf8_codepoint_count`)
emits a `NatPy::rt::StaticStr{bytes, nbytes, ncodepoints}` aggregate, not a
bare narrow string — the compiler already knows both the byte count and the
codepoint count at compile time, so building the descriptor costs nothing at
runtime.

```cpp
// Python: "café"  ->  C++ (verified against actual `natpy --emit cpp` output):
NatPy::rt::StaticStr{"caf\303\251", 5, 4}
```

`StaticStr` (`string.h`) is a plain, non-`object`-derived aggregate:

- **Deliberately not derived from `object`.** It has no vtable and no
  refcount/GC header, and must never be reachable through `Ref<T>`: the GC
  backend's `Ref<T>` has no raw-pointer adopt constructor, and the
  refcounting backend's `object::release()` unconditionally `delete`s
  `this` — so a static-storage `object` whose refcount reached zero would
  be undefined behavior. Keeping `StaticStr` outside the `object` hierarchy
  makes that failure mode unrepresentable rather than merely avoided by
  convention.
- **A literal used purely as a comparison/containment operand allocates
  nothing at all** — `StaticStr` converts implicitly to `std::string_view`
  and has its own `equals`/`compare`/`contains` overloads against both
  `StaticStr` and `StringStorage`.
- **Where an owning `Ref<str>` is required**, `str(StaticStr)` copies the
  bytes but takes the codepoint count straight from the descriptor,
  skipping the O(n) decode walk `str(std::string)` would otherwise pay.
  Every evaluation of a literal yields the one object built the first time, as
  in CPython: `natpy_literal<str, "paid">()` returns it from a function-local
  static that nothing destroys (equal literals of an image share it). A literal
  longer than 48 bytes is held by a static of its own at the place it is written.
  `bytes` literals are shared the same way.

**Escaping rule**, normative: every byte `< 0x20`, `0x7f`, or `>= 0x80` (when
narrow-string escaping applies, which it always does for `str` literals) is
rendered as a **fixed 3-digit octal escape** (`\303\251`, never `\xc3`).
Octal escapes are capped at 3 digits by the C++ grammar, so a literal digit
immediately following an escape can never be maximal-munched into it —
`\xc3` has no such cap and would swallow a following digit character. Two
consequences worth stating explicitly:

- The emitted `.cpp` is pure ASCII end to end, so a literal's runtime value
  does not depend on the host C++ compiler's own input-charset setting.
- An embedded NUL byte in a Python string literal survives the whole
  source → AST → codegen → literal path intact (it becomes `\000`, one
  escape among the others — `StaticStr`/`StringStorage` carry an explicit
  length, never relying on NUL-termination).

## 8. Formatting: `format()`, `str.format()`, f-string specs, `%`

Python's format-spec mini-language
(`[[fill]align][sign][z][#][0][width][grouping][.precision[grouping]][type]`,
including Python 3.14's fractional-part grouping `{:.4_f}`) is
implemented once, in the runtime header `natpy_rt/format_spec.h`, and every
formatting entry point goes through it:

| Source | Lowering |
|---|---|
| `format(x, spec)` (builtin) | `NatPy::rt::natpy_format(x, spec)` |
| `f"{x:spec}"`, `f"{x!r}"` | `natpy_format_utf8(x, spec)` (`natpy_format_repr_utf8`/`_str_utf8`/`_ascii_utf8` under `!r`/`!s`/`!a`) as one piece of the f-string's `natpy_str_concat` (modules.md §7) |
| `"<literal>".format(...)` | compile-time lowering, below |
| `template.format(...)` (non-literal) | stdlib `str.format` runtime interpreter |
| `fmt % args` | `natpy_percent_format*` (printf-style, below) |

`natpy_format_utf8(value, spec)` dispatches on the value's static C++ type:
`int64_t`, `double`, `bool` (an `int` form for any non-empty spec, `str()`
for an empty one), `Ref<str>`, `std::optional`/`NullableRef` (`None` accepts
only an empty spec), and any class instance. A class declaring
`__format__(self, spec: str) -> str` gets it called — also for a spec-less
`f"{x}"`/`"{}"`, exactly like CPython, and also through an `object`-typed
slot, via `object`'s `natpy_dynamic_format_utf8` dispatch: the `format` entry of
the most-derived class's `NatpyDynOps` table
([runtime-type-info.md §3a](../01-type-system/runtime-type-info.md)), which
`Boxed<T>` fills with the boxed value's formatting and every compiled class with
`natpy_dynamic_format_utf8_of`. `IntEnum`/`StrEnum` members format
their value and a plain `Enum` member its `str()`. Any other value accepts
only an empty spec (`str(x)`); a non-empty one raises CPython's
`TypeError: unsupported format string passed to T.__format__`. Grouping (`,`/`_`, including the zero-padded
`{:010,}` form), `#` prefixes, `c` (`OverflowError` out of range), `%`, `z`,
`n` (the C locale — CPython's own `LC_NUMERIC` default; NatPy has no
`locale` module to change it), and the
typeless float form (`{:.3}`, `%g` with at least one fractional digit) all
follow CPython, as do the `ValueError` messages for invalid specs. Float
`repr()`/`str()` shares the same code (`natpy_float_repr_abs` in `repr.h`):
shortest round-trip digits, scientific notation iff the decimal exponent is
`< -4` or `>= 16`.

**Literal `str.format()` is lowered at compile time.** When the receiver is a
string literal and the call has no `*`/`**` spreads, the checker parses the
template (CPython's own grammar, including `!r`/`!s`/`!a` and nested
`{:{w}.{p}f}` specs up to CPython's two-level limit) into a
`TypedNodeKind::StrFormat` node. Each argument is evaluated exactly once, in
order, into a synthetic local; each replacement field becomes an ordinary,
statically-typed accessor chain over that local — `{0.x}` an attribute read,
`{0[1]}` an int subscript, `{0[key]}` a `str` subscript (CPython's own
all-digits rule) — so a missing attribute or an ill-typed key is a
compile-time error, like any other expression. Bare-name/constant arguments
are read in place; otherwise the arguments are bound inside an
immediately-invoked lambda:

```python
"{0.x:>4}|{name!r}".format(p, name=get_name())
```

```cpp
[&]() -> Ref<str> {
    auto&& __natpy_fmt0_0 = p; auto&& __natpy_fmt0_1 = get_name();
    return natpy_make_ref<str>(natpy_str_concat({
        std::string_view(natpy_format_utf8(__natpy_fmt0_0->x, std::string(std::string_view(">4", 2)))),
        std::string_view("|", 1), std::string_view(natpy_format_repr_utf8(__natpy_fmt0_1, ""))}));
}()
```

A malformed literal template, an out-of-range index, a missing keyword, or
mixed automatic/manual numbering is *not* diagnosed: the call falls back to
the runtime path, which raises CPython's own exception at the same point.

**Deliberate deviation — a non-literal template cannot access attributes or
indexes.** The runtime interpreter's arguments are erased to `object`, and
NatPy has no dynamic `getattr`/`__getitem__` (scope-triage.md), so `{0.x}` /
`{0[1]}` in a template that is not a string literal raises
`NotImplementedError`. Everything else (specs, conversions, nested specs,
numbering, escapes) behaves identically on both paths.

**printf-style `fmt % args`.** The checker types `str % x` as `str` for any
right operand (CPython's `str.__mod__` always applies). Codegen passes a
tuple display's elements directly (`natpy_percent_format_tuple`), unpacks a
tuple value, treats a `dict[str, V]` as a `%(key)` mapping
(`natpy_percent_format_mapping`), and passes anything else as a single
argument — at runtime an `object`-typed operand holding a tuple or a
str-keyed dict is still unpacked / looked up, through `object`'s virtual
`natpy_dynamic_percent_tuple`/`natpy_dynamic_percent_mapping` hooks. Each
operand reaches the engine type-erased as a `NatpyPercentArg`
(`format_spec.h`): an int, float, bool, `str` or None as its payload, any
other reference as the object it formats through `object`'s dynamic
`str`/`repr`, so only another value type carries per-type thunks. Every
conversion (`s r a d i u x X o e E f F g G c %`), flag (`- + space # 0`),
`*` width/precision, and `h`/`l`/`L` modifier follows CPython, including its
`TypeError`/`ValueError`/`OverflowError` messages (`not enough arguments for
format string`, `not all arguments converted during string formatting`,
`unsupported format character 'z' (0x7a) at index N`, ...).

**`bytes % args`** runs the same engine in bytes mode (`natpy_percent_format_bytes*`,
`TypedAnnotations::percent_bytes`): the result is the left operand's own kind
(`bytes` or `bytearray`), `%s`/`%b` splice the raw payload of a bytes-like operand
(via `object::natpy_dynamic_bytes_payload`; any other operand is `TypeError: %b
requires a bytes-like object, ...`), `%r`/`%a` splice the ASCII repr, `%c` takes an
int in `range(256)` or a one-byte `bytes`, and lengths/padding count bytes. The
`%(key)` mapping form is not supported (a `dict[bytes, V]` operand raises
`TypeError: format requires a mapping`). Conversions and error texts otherwise match
CPython, with `... during bytes formatting`.

**Encoding.** `str.encode(encoding="utf-8", errors="strict") -> bytes` and
`bytes.decode(...) -> str` (`builtins.py`, one codec in `_Codecs`) cover `utf-8`,
`ascii` and `latin-1` under CPython's aliases, with the `strict`, `replace`, `ignore`
and `backslashreplace` handlers (plus `xmlcharrefreplace` when encoding). The UTF-8
decoder follows CPython's maximal-subpart error ranges and messages; a failure is a
`UnicodeDecodeError`/`UnicodeEncodeError` carrying CPython's message text but not its
`start`/`end`/`reason` attributes. Encoding names are normalized as CPython's
`encodings.normalize_encoding` does (case, runs of `-`/space/`_`), and a handler is only
consulted when an error occurs: `xmlcharrefreplace` while decoding is CPython's
`TypeError` on the first bad byte. `bytes(text, encoding, errors)` uses the same
codec (an omitted encoding is `None`, so an empty name is a real, unknown encoding),
and `io.TextIOWrapper`, `pickle` and `zipfile` call these methods rather than
carrying UTF-8 code of their own. Other codecs raise `LookupError: unknown encoding`.
A `bytes(n)`/`bytearray(n)` size the allocator refuses raises `MemoryError`.

A function, a lambda or a bound method formats as `<function at 0x...>`, `<function <lambda>>` or `<bound method at
0x...>`: what it is and where, without the name CPython writes, which a C++ function does not carry. A class method
named through its class is a function here.

## 9. Template strings (`t"..."`, PEP 750)

A t-string evaluates to a `string.templatelib.Template` (a stdlib module,
`natpy_stdlib/string/templatelib.py`), not a `str`. The frontend lowers it
before outline extraction (`src/frontend/desugar_tstring.cpp`): the module
gains `import string.templatelib as __natpy_templatelib`, and each
`t"Hi {name!r:>{w}}"` becomes an ordinary call

```python
__natpy_templatelib.Template("Hi ", __natpy_templatelib.Interpolation(name, "name", "r", f">{w}"))
```

so checking and codegen need nothing t-string-specific. Each interpolated
expression is moved into the call, never copied, so it is evaluated exactly
once, left to right; a format spec with nested fields is itself an f-string
evaluated eagerly, as in CPython. `Template.strings` is a `tuple[str, ...]`,
`.interpolations` a `tuple[Interpolation, ...]` and `.values` a
`tuple[object | None, ...]` ([tuple.md §6](tuple.md)); iteration yields the
non-empty strings and the interpolations as `object`. `Interpolation.value`
is `object | None` — the static type of an arbitrary expression's value — so
code rendering a template narrows it with `isinstance`, exactly as with any
`object`. `Template + Template`, `repr`, direct `Template(*parts)`
construction and `convert(value, conversion)` follow CPython.

### Appending in a loop is still quadratic

`s += piece` (or `s = s + piece`) in a loop copies the accumulated string for every piece, so building a string
of `n` bytes in pieces costs O(n²/piece) bytes of `memcpy`. Measured at `-O0` on an Apple M-series, 10-byte pieces:
20 000 pieces 0.21 s, 40 000 pieces 0.86 s, 80 000 pieces 4.0 s (the codepoint count is carried, so the cost is
the copy alone). The stdlib itself never builds text this way (it collects pieces in a `list[str]` and joins them
once); user code written the CPython way does, where CPython's in-place resize of a uniquely referenced `str`
hides the cost.

Two fixes have been evaluated; neither is implemented, because neither is both correct and small:

- **Compiler lowering of `x = x + y`** to an in-place append needs proof that the string object `x` names is not
  referenced from anywhere else (a plain `t = x`, a store into a container or a field, a captured closure, a value
  already handed to `print`), on every path, with SGCL (no reference count to ask). It would be a flow-sensitive
  "fresh since the last assignment" fact, an extension of S5.5's escape analysis; or a rewrite of a loop whose only
  uses of `x` are `x += ...` and a read after the loop into a hidden `list[str]` builder. Both are sound only for
  locals, and the first needs a mutable `StringStorage`.
- **A capacity-slack `StringStorage`** (an append that finds its operand ending exactly at the used end of a shared
  buffer extends that buffer in place, as Go's `append` does) keeps `str` immutable and handles every alias, but
  `StringStorage::data_` is a `std::string` that `c_str()`, `utf8()` and `bytes()` hand out as a NUL-terminated,
  exactly-sized buffer; sharing a tail breaks all three.

## Open design questions

- Whether to give `str` an append fast path, by one of the two designs above (measurements in "Appending in a loop
  is still quadratic").

## See also

- [value-vs-reference.md](../01-type-system/value-vs-reference.md) — `str` inside
  value types.
- [operators-dunders.md](../03-semantics/operators-dunders.md) — structural
  equality generation for dataclasses, which reuses the `str` `operator==`.
- [collections.md](collections.md) — strings as `dict` keys (hashed by
  content); the `Slice`/`natpy_normalize_slice` machinery §5 reuses.
- [../05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md) — the stdlib
  `str` methods built on top of §5's primitives.
- [../05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md) —
  the stdlib-as-library-bundle mechanism and the class-body
  `__emit_cpp__` primitive that lets stdlib Python bridge into hand-written
  C++ storage primitives.
