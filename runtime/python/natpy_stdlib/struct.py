"""struct -- interpret bytes as packed binary data.

NatPy's ``struct`` module (docs/05-stdlib/modules.md's `struct` row).
Classification **(c)**: pure format-string parsing plus byte-level packing
over the existing `bytes`/`bytearray` core
(docs/02-runtime-library/collections.md §8) -- no new runtime storage
primitive is needed. The only C++ glue this module uses is a single
`<bit>` include (`std::endian`/`std::bit_cast`) for native-endianness
detection and IEEE-754 float<->bit-pattern reinterpretation; every byte
order (`<`/`>`/`!`) is otherwise produced by explicit shift/mask
arithmetic in ordinary NatPy Python, never by reading raw memory layout,
so the result is correct regardless of what the host CPU's *own* byte
order happens to be.

Scope -- only CPython's "standard size, no alignment" mode is
implemented (the modes selected by a `<`/`>`/`!`/`=` prefix character;
`@`, native alignment/padding, is accepted but treated identically to
`=`, i.e. native byte order with *no* padding -- CPython's `@` padding
rules exist to mirror the host C compiler's struct layout, which has no
equivalent here since NatPy field layout is never described through
`struct` format strings). A missing prefix character is also treated as
native byte order with no padding, rather than CPython's native
size/alignment default -- documented deviation, since NatPy has no
native/standard size distinction to begin with (`i`/`l` and `I`/`L` are
always 4 bytes here, matching CPython's own *standard* size table, not
its native one).

Supported format characters: `x` (pad byte), `b`/`B` (int8/uint8),
`h`/`H` (int16/uint16), `i`/`I`/`l`/`L` (int32/uint32 -- `i` and `l` are
not distinguished, both 4 bytes, matching CPython's standard-size mode),
`q`/`Q` (int64/uint64), `f`/`d` (float32/float64), `?` (bool, 1 byte),
`s` (fixed-length byte string; the repeat count means "one string of
that many bytes", the one CPython repeat-count special case -- every
other format character's repeat count means "N separate values").
Also provided: `pack_into` (into a `bytearray`), `iter_unpack` (an iterator of
`tuple[object, ...]` records, length-checked up front) and the `Struct` class
(`format`/`size` plus the same five operations as methods).
Not implemented, no known consumer: `c`, `n`/`N` (native ssize_t/size_t),
`e` (half float), `p` (Pascal string), struct-of-structs via `(`/`)`
(not a real struct.py feature anyway), and native-mode alignment padding.

Note on `Q` (uint64): the *bytes on the wire* cover the full unsigned
64-bit range (unpacking recovers any bit pattern, since `_unpack_uint`
just reassembles bytes), but *packing* a value into a `Q` field takes a
NatPy `int`, which is a signed `int64_t` -- there is no NatPy `int`
value that can ever hold the top half of the real uint64 range (anything
at or above 2**63), so `pack`'s `Q` support is implicitly bounded by
`int64_t`'s positive range on the way in. This mirrors a real constraint
of NatPy's numeric tower, not a `struct`-specific shortcut.

API shape -- `pack`/`unpack`/`unpack_from` design decision:

CPython's `pack(fmt, *values)` takes truly variadic, heterogeneously-typed
arguments, and `unpack(fmt, data)` returns a tuple of the same arity as
the format string. Neither shape is directly expressible for an arbitrary,
call-site-dependent format string in NatPy: variadic parameters are real
(`*args`), but per functions-and-calls.md §8 a *heterogeneous* `*args` is
typed `list[object]`, boxing every element -- it is not a family of
per-arity concrete signatures. There is no analogous mechanism for a
variadic-arity *return* value at all (tuple arity is fixed per static
type, not generic over a runtime string).

Rather than hand-writing a fixed menu of concrete-arity overloads (which
would only ever cover the shapes anticipated ahead of time and silently
fail to extend to a new call site's format string), this module leans
into the one variadic mechanism NatPy does have: `pack(fmt, *values)`
takes `*values: object`, and `unpack`/`unpack_from` return `tuple[object, ...]`.
Each element is boxed/unboxed via ordinary implicit-box-on-append
(value-vs-reference.md §6) and explicit `typing.cast` at the call site --
exactly the pattern the game framing use case already exercises
manually (`struct.unpack_from(">I", buf, 1)[0]` immediately narrowed to
a concrete type by the caller). This keeps `pack`/`unpack`/`unpack_from`
fully generic over any format string -- the actual, load-bearing
requirement -- at the cost of requiring an explicit `cast(...)` on the
caller's side to get a concretely-typed value back out, which is no
worse than CPython's own dynamic-typing cost at this boundary (CPython
callers already know which tuple slot holds what type; NatPy callers
`cast` it instead of relying on runtime dynamic typing).

`calcsize(fmt) -> int` needs none of this -- it never touches a value,
only the format string -- and is implemented straightforwardly.
"""
from __future__ import annotations

from typing import Final, Iterator

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


__cpp_include__("<bit>")


class error(Exception):
    """Raised on a malformed format string or a pack/unpack size mismatch."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


# --- C++ glue: native endianness + IEEE-754 bit reinterpretation ----------
# Everything else in this module is ordinary shift/mask arithmetic; these
# five leaf functions are the only spots that need real C++ (there is no
# portable way to ask "is this float's bit pattern X" from pure Python-level
# arithmetic).

@__noexcept__
def _native_little_endian() -> bool:
    return __emit_cpp__[bool]("std::endian::native == std::endian::little")


@__noexcept__
def _float_to_bits(x: float) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(std::bit_cast<uint32_t>(static_cast<float>(x)))"
    )


@__noexcept__
def _bits_to_float(bits: int) -> float:
    return __emit_cpp__[float](
        "static_cast<double>(std::bit_cast<float>(static_cast<uint32_t>(static_cast<uint64_t>(bits))))"
    )


@__noexcept__
def _double_to_bits(x: float) -> int:
    return __emit_cpp__[int]("static_cast<int64_t>(std::bit_cast<uint64_t>(x))")


@__noexcept__
def _bits_to_double(bits: int) -> float:
    return __emit_cpp__[float]("std::bit_cast<double>(static_cast<uint64_t>(bits))")


# --- Format-string parsing -------------------------------------------------

_VALID_CODES: str = "xbBhHiIlLqQfd?s"
_SIGNED_CODES: str = "bhilq"
_FLOAT32_LIMIT: Final = 3.4028235677973366e38  # the smallest double that rounds past the largest float32


def _size_of(code: str) -> int:
    if code == "x" or code == "b" or code == "B" or code == "?" or code == "s":
        return 1
    if code == "h" or code == "H":
        return 2
    if code == "i" or code == "I" or code == "l" or code == "L" or code == "f":
        return 4
    if code == "q" or code == "Q" or code == "d":
        return 8
    raise error("bad char in struct format")


def _byte_order_little(fmt: str) -> bool:
    if len(fmt) == 0:
        return _native_little_endian()
    c: str = fmt[0]
    if c == "<":
        return True
    if c == ">" or c == "!":
        return False
    # '=', '@', and "no prefix at all" all mean native byte order here --
    # see module docstring's "Scope" section.
    return _native_little_endian()


def _format_body(fmt: str) -> str:
    if len(fmt) > 0:
        c: str = fmt[0]
        if c == "<" or c == ">" or c == "!" or c == "=" or c == "@":
            return fmt[1:]
    return fmt


def _tokens(body: str) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    n: int = len(body)
    i: int = 0
    while i < n:
        ch: str = body[i]
        if ch == " ":
            i += 1
            continue
        count: int = 0
        has_count: bool = False
        while i < n and body[i].isdigit():
            has_count = True
            count = count * 10 + (ord(body[i]) - ord("0"))
            i += 1
        if i >= n:
            raise error("repeat count given without format specifier")
        code: str = body[i]
        i += 1
        if not has_count:
            count = 1
        if code not in _VALID_CODES:
            raise error("bad char in struct format")
        result.append((count, code))
    return result


def calcsize(fmt: str) -> int:
    """Return the number of bytes *fmt* packs to/unpacks from."""
    tokens = _tokens(_format_body(fmt))
    total: int = 0
    for count, code in tokens:
        total += _size_of(code) * count
    return total


# --- Byte-level read/write helpers -----------------------------------------

def _pack_uint(buf: bytearray, value: int, size: int, little_endian: bool) -> None:
    i: int = 0
    while i < size:
        shift: int = (i * 8) if little_endian else ((size - 1 - i) * 8)
        buf.append((value >> shift) & 0xFF)
        i += 1


def _unpack_uint(buf: bytes | bytearray, offset: int, size: int, little_endian: bool, is_signed: bool) -> int:
    result: int = 0
    i: int = 0
    while i < size:
        b: int = buf[offset + i]
        shift: int = (i * 8) if little_endian else ((size - 1 - i) * 8)
        result = result | (b << shift)
        i += 1
    # `size == 8` (q/Q) already reconstructs the full 64 bits of `result`
    # above -- the OR-in loop just built the exact two's-complement int64_t
    # bit pattern one byte at a time, so it's already correct as a signed
    # value with no further adjustment. Skipping this matters for
    # correctness, not just style: `1 << (size * 8)` below would be `1 <<
    # 64`, a shift-by-width-of-type that is undefined behavior for a
    # 64-bit `int`.
    if is_signed and size < 8:
        sign_bit: int = 1 << (size * 8 - 1)
        if result & sign_bit != 0:
            result = result - (1 << (size * 8))
    return result


# --- pack / unpack / unpack_from --------------------------------------------

def _item_count(tokens: list[tuple[int, str]]) -> int:
    """How many values the format takes: a `s` is one whatever its count, a pad byte none."""
    total: int = 0
    for count, code in tokens:
        if code == "s":
            total += 1
        elif code != "x":
            total += count
    return total


def _int_operand(value: object, code: str, size: int) -> int:
    n: int = 0
    if isinstance(value, bool):
        n = 1 if value else 0
    elif isinstance(value, int):
        n = value
    else:
        raise error("required argument is not an integer")
    is_signed: bool = code in _SIGNED_CODES
    if size == 8:
        if n < 0 and not is_signed:
            raise error("'Q' format requires 0 <= number <= 18446744073709551615")
        return n
    span: int = 1 << (size * 8)
    low: int = -(span // 2) if is_signed else 0
    high: int = low + span - 1
    if n < low or n > high:
        raise error(f"'{code}' format requires {low} <= number <= {high}")
    return n


def _float_operand(value: object) -> float:
    if isinstance(value, float):
        return value
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, int):
        return float(value)
    raise error("required argument is not a float")


def _bytes_operand(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    raise error("argument for 's' must be a bytes object")


def pack(fmt: str, *values: object) -> bytes:
    """Pack *values against *fmt*, returning the packed `bytes`.

    See the module docstring for why `*values: object` (rather than a
    CPython-style truly-variadic-and-heterogeneous signature) is the shape
    used here.
    """
    little: bool = _byte_order_little(fmt)
    tokens = _tokens(_format_body(fmt))
    buf: bytearray = bytearray()
    value_index: int = 0
    n_values: int = len(values)
    expected: int = _item_count(tokens)
    if n_values != expected:
        raise error(f"pack expected {expected} items for packing (got {n_values})")
    for count, code in tokens:
        if code == "x":
            i: int = 0
            while i < count:
                buf.append(0)
                i += 1
        elif code == "s":
            sval: bytes = _bytes_operand(values[value_index])
            value_index += 1
            n_s: int = len(sval)
            i = 0
            while i < count:
                buf.append(sval[i] if i < n_s else 0)
                i += 1
        else:
            size: int = _size_of(code)
            i = 0
            while i < count:
                v: object = values[value_index]
                value_index += 1
                if code == "f":
                    x: float = _float_operand(v)
                    if abs(x) >= _FLOAT32_LIMIT and x - x == 0.0:
                        raise OverflowError("float too large to pack with f format")
                    _pack_uint(buf, _float_to_bits(x), 4, little)
                elif code == "d":
                    _pack_uint(buf, _double_to_bits(_float_operand(v)), 8, little)
                elif code == "?":
                    buf.append(1 if v else 0)
                else:
                    _pack_uint(buf, _int_operand(v, code, size), size, little)
                i += 1
    return bytes(buf)


def unpack_from(fmt: str, buffer: bytes | bytearray, offset: int = 0) -> tuple[object, ...]:
    """Unpack from *buffer* starting at *offset*, per *fmt*.

    Returns a `tuple[object, ...]`, one boxed element per unpacked value (`s`
    fields excluded, since a `s` field yields a single `bytes` value for
    its whole repeat count) -- see the module docstring for why a fixed
    tuple-typed return isn't available here.
    """
    little: bool = _byte_order_little(fmt)
    tokens = _tokens(_format_body(fmt))
    total: int = calcsize(fmt)
    size: int = len(buffer)
    real_offset: int = offset
    if real_offset < 0:
        if real_offset + total > 0:
            raise error(f"not enough data to unpack {total} bytes at offset {offset}")
        real_offset += size
        if real_offset < 0:
            raise error(f"offset {offset} out of range for {size}-byte buffer")
    if real_offset + total > size:
        raise error(f"unpack_from requires a buffer of at least {total + real_offset} bytes for unpacking {total} bytes "
                    f"at offset {real_offset} (actual buffer size is {size})")
    result: list[object] = []
    pos: int = real_offset
    for count, code in tokens:
        if code == "x":
            pos += count
        elif code == "s":
            sval: bytearray = bytearray()
            i: int = 0
            while i < count:
                sval.append(buffer[pos + i])
                i += 1
            result.append(bytes(sval))
            pos += count
        else:
            width: int = _size_of(code)
            i = 0
            while i < count:
                if code == "f":
                    bits32: int = _unpack_uint(buffer, pos, 4, little, False)
                    result.append(_bits_to_float(bits32))
                elif code == "d":
                    bits64: int = _unpack_uint(buffer, pos, 8, little, False)
                    result.append(_bits_to_double(bits64))
                elif code == "?":
                    result.append(buffer[pos] != 0)
                else:
                    is_signed: bool = code in _SIGNED_CODES
                    result.append(_unpack_uint(buffer, pos, width, little, is_signed))
                pos += width
                i += 1
    return tuple(result)


def unpack(fmt: str, data: bytes | bytearray) -> tuple[object, ...]:
    """Unpack the whole of *data* per *fmt* -- *data* must be exactly `calcsize(fmt)` bytes."""
    if calcsize(fmt) != len(data):
        raise error(f"unpack requires a buffer of {calcsize(fmt)} bytes")
    return unpack_from(fmt, data, 0)


def pack_into(fmt: str, buffer: bytearray, offset: int, *values: object) -> None:
    """Pack *values* against *fmt* into *buffer* starting at *offset* (negative counts from the end)."""
    data: bytes = pack(fmt, *values)
    n: int = len(data)
    size: int = len(buffer)
    real_offset: int = offset
    if real_offset < 0:
        if real_offset < -size:
            raise error("offset " + str(offset) + " out of range for " + str(size) + "-byte buffer")
        real_offset = size + real_offset
        if size - real_offset < n:
            raise error("no space to pack " + str(n) + " bytes at offset " + str(offset))
    elif real_offset + n > size:
        raise error(
            "pack_into requires a buffer of at least " + str(real_offset + n) + " bytes for packing " + str(n)
            + " bytes at offset " + str(offset) + " (actual buffer size is " + str(size) + ")"
        )
    i: int = 0
    while i < n:
        buffer[real_offset + i] = data[i]
        i += 1


def _iter_unpack_records(fmt: str, buffer: bytes | bytearray, size: int) -> Iterator[tuple[object, ...]]:
    offset: int = 0
    while offset < len(buffer):
        yield unpack_from(fmt, buffer, offset)
        offset += size


def iter_unpack(fmt: str, buffer: bytes | bytearray) -> Iterator[tuple[object, ...]]:
    """Iterate over the consecutive `calcsize(fmt)`-byte records of *buffer*; its length is checked up front."""
    size: int = calcsize(fmt)
    if size == 0:
        raise error("cannot iteratively unpack with a struct of length 0")
    if len(buffer) % size != 0:
        raise error("iterative unpacking requires a buffer of a multiple of " + str(size) + " bytes")
    return _iter_unpack_records(fmt, buffer, size)


class Struct:
    """A format string parsed once: CPython's ``struct.Struct`` over the module functions above."""

    format: str
    size: int

    def __init__(self, format: str) -> None:
        self.format = format
        self.size = calcsize(format)

    def pack(self, *values: object) -> bytes:
        return pack(self.format, *values)

    def pack_into(self, buffer: bytearray, offset: int, *values: object) -> None:
        pack_into(self.format, buffer, offset, *values)

    def unpack(self, buffer: bytes | bytearray) -> tuple[object, ...]:
        return unpack(self.format, buffer)

    def unpack_from(self, buffer: bytes | bytearray, offset: int = 0) -> tuple[object, ...]:
        return unpack_from(self.format, buffer, offset)

    def iter_unpack(self, buffer: bytes | bytearray) -> Iterator[tuple[object, ...]]:
        return iter_unpack(self.format, buffer)
