"""pickle -- a narrow CPython pickle protocol 2 subset, over real `object`.

Matches CPython's ``pickle.dumps``/``pickle.loads`` call shape --
``dumps(obj: object, protocol=None) -> bytes`` takes a genuine ``object``
(a native ``dict``/``list``/``str``/``bytes``/``int``/``float``/``bool``/
``None``, not a NatPy-only tagged-union wrapper), and
``loads(data: bytes) -> object`` hands one back, built the same way
``json`` is (``isinstance``/``cast`` with explicit generic arguments over
an already-concrete ``object``, `json.py`).

CPython's ``pickle`` is fundamentally dynamic beyond that: its opcode VM
can reconstruct *arbitrary* types by qualified name at runtime
(``GLOBAL``/``STACK_GLOBAL`` + ``REDUCE``/``BUILD``), which has no sound
translation under NatPy's static type system. What's implemented: a real,
byte-compatible protocol 2 encoder/decoder for `None`/`bool`/`int`/
`float`/`str`/`bytes`/`list[object | None]`/`dict[str, object | None]` --
plain nested data, no class-instance reconstruction. Any opcode requiring
that (``GLOBAL``/``STACK_GLOBAL``/``REDUCE``/``BUILD``/``NEWOBJ*``/``INST``/
``OBJ``/persistent-id opcodes) raises `UnpicklingError` on decode; there is
no way to *construct* such a stream through this module's encoder at all,
so no matching rejection is needed on encode.

## Deviations from CPython

- **No `tuple` support**, on either `dumps` or `loads`. NatPy's `tuple` is
  not `list`'s `list[T]`-shaped generic: `tuple[T0, T1, ..., Tn]` is a
  fixed-arity, per-slot-heterogeneous compiler-synthesized aggregate
  (`std::tuple<T0,...,Tn>`, `docs/02-runtime-library/tuple.md`), with no
  variable-arity, type-erased form an `object`-based decoder could build
  into -- a pickled tuple's arity is only known from the byte stream at
  runtime, and there is no single NatPy type that can hold "a tuple of
  however many elements the stream turns out to have" the way
  `list[object | None]` holds "however many elements a JSON/pickle array
  turns out to have". This is the exact same boundary `json.py`'s own
  `object` model already stops at (json has no tuple type at all either);
  pickling a real NatPy `tuple[...]` value raises `PicklingError`, and
  decoding a real CPython tuple-shaped opcode stream (`EMPTY_TUPLE`/
  `TUPLE1`/`TUPLE2`/`TUPLE3`/`MARK`+`TUPLE`) raises `UnpicklingError`.
- **`dict` keys are always `str`** (`dict[str, object | None]`), same as
  `json.py` -- CPython's real `pickle` allows arbitrary hashable keys.
  Decoding a non-`str`-keyed `SETITEM`/`SETITEMS` pair raises
  `UnpicklingError`.
- **No cycle/aliasing support.** CPython's real `pickle` handles
  self-referential structures via memoization (`BINPUT`/`MEMOIZE` on
  *every* non-atomic value, not just ones that turn out to be shared) --
  building that into this encoder would mean either always emitting memo
  opcodes (extra bytes on every call, and extra decode-side bookkeeping
  this module's decoder doesn't otherwise need) or detecting sharing
  in-band, neither of which this module's `dumps` does. Instead, `dumps`
  detects a genuine reference *cycle* (identity-checked, `json.py`'s own
  `check_circular` mechanism, always on here since `pickle.dumps` has no
  corresponding keyword to gate it) and raises `PicklingError` -- a real,
  documented deviation from CPython's real pickle (which *would* round-trip
  a self-referential `dict`/`list` correctly), not a silent infinite loop
  or a stack overflow.
- **`dict`/`list` encoding always uses the uniform `MARK`+`APPENDS`/
  `SETITEMS` form** (even for 0/1 items), and dict keys are written in
  sorted order (NatPy's `dict[K, V]` is `std::unordered_map`-backed,
  genuinely unordered -- `docs/02-runtime-library/collections.md` --
  unlike CPython's insertion-ordered `dict`, so sorting is this encoder's
  way of making output deterministic across runs; a divergence from
  CPython's insertion-order-preserving pickle output for a `dict`). See
  the opcode-coverage notes below for the byte-level detail.
- **`dump`/`load` are not incremental.** `dump(obj, fp, protocol=None)`
  calls `dumps()` and writes the whole result in one `fp.write()`;
  `load(fp)` calls `fp.read()` and hands the whole stream to `loads()`.
  `fp` is typed as the concrete `io.BytesIO` class.

## Opcode coverage (protocol 2, `Lib/pickle.py` ground truth)

- Scalars: `NONE`, `NEWTRUE`/`NEWFALSE`, `BININT1`/`BININT2`/`BININT`
  (0/1/4-byte-range ints) with `LONG1` (minimal little-endian two's-
  complement body) for anything outside `BININT`'s signed-32-bit range --
  `int` values are NatPy's `int64_t`, so `LONG1`'s length byte never
  exceeds 8 and `LONG4` is never needed. `BINFLOAT` (big-endian IEEE-754
  double -- pickle's `float` is always a C `double`, no `BINFLOAT`-for-
  `float32` variant exists). `BINUNICODE` (4-byte LE length + UTF-8 body,
  through `str.encode`/`bytes.decode`).
- Containers: `EMPTY_LIST`/`MARK`/`APPEND`/`APPENDS`, `EMPTY_DICT`/`MARK`/
  `SETITEM`/`SETITEMS`. This module's own *encoder* always uses the
  uniform `MARK`+`APPENDS`/`SETITEMS` form (even for 0/1 items) rather
  than CPython's single-item `APPEND`/`SETITEM` optimization; real
  `pickle.loads` accepts both forms identically. The *decoder* accepts
  both forms (it must, to read real CPython output).
- Memoization: `BINPUT`/`LONG_BINPUT`/`MEMOIZE`/`BINGET`/`LONG_BINGET` are
  accepted on decode (real CPython output includes them for nearly every
  non-atomic value) but never emitted by this module's encoder -- see the
  "no cycle/aliasing support" deviation above.
- Rejected explicitly, with `UnpicklingError`: `GLOBAL`/`STACK_GLOBAL`/
  `REDUCE`/`BUILD`/`NEWOBJ`/`NEWOBJ_EX`/`INST`/`OBJ`/`PERSID`/`BINPERSID`/
  `EXT1`/`EXT2`/`EXT4` (every opcode that reconstructs an object by
  qualified name or persistent reference), plus `EMPTY_TUPLE`/`TUPLE1`/
  `TUPLE2`/`TUPLE3`/`TUPLE` (see the "no tuple support" deviation above).
  Any other unrecognized opcode byte also raises `UnpicklingError` (a
  closed decoder, not a permissive one that silently skips what it
  doesn't understand).

**`bytes` does not use CPython's protocol-2 `bytes` encoding.** Protocol 2
has no `bytes` opcode (those arrived in protocol 3's `SHORT_BINBYTES`/
`BINBYTES`); CPython's protocol-2 `bytes` pickling goes through
`GLOBAL _codecs.encode` + `REDUCE`, the class-instance-reconstruction
machinery this decoder rejects. This encoder therefore uses
`SHORT_BINBYTES`/`BINBYTES` for `bytes` even under a `PROTO 2` header --
`pickle.loads` decodes such a stream correctly since `Unpickler` opcode
dispatch is not gated by the declared protocol byte. The decoder
understands `SHORT_BINBYTES`/`BINBYTES` regardless of declared protocol.
Interop gap: a literal CPython `pickle.dumps(some_bytes, protocol=2)`
stream encodes `bytes` via `REDUCE` and is *not* decodable here.
"""
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __noexcept__
from typing import cast
import io


class PickleError(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class PicklingError(PickleError):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class UnpicklingError(PickleError):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


# --- C++ glue: IEEE-754 double <-> bit pattern -------------------------------
# The only spot needing real C++ -- everything else below is ordinary
# shift/mask arithmetic (struct.py's precedent).

__cpp_include__("<bit>")


@__noexcept__
def _double_to_bits(x: float) -> int:
    return __emit_cpp__[int]("static_cast<int64_t>(std::bit_cast<uint64_t>(x))")


@__noexcept__
def _bits_to_double(bits: int) -> float:
    return __emit_cpp__[float]("std::bit_cast<double>(static_cast<uint64_t>(bits))")


def _slice_bytes(data: bytes, start: int, length: int) -> bytes:
    result: bytearray = bytearray()
    i: int = 0
    while i < length:
        result.append(data[start + i])
        i += 1
    return bytes(result)


# --- Opcode constants (protocol 2's data opcodes, plus the memo opcodes and
# the class-instance-reconstruction opcodes this module must reject) --------

_PROTO: int = 0x80
_STOP: int = 0x2E
_NONE_OP: int = 0x4E
_NEWTRUE: int = 0x88
_NEWFALSE: int = 0x89
_BININT: int = 0x4A
_BININT1: int = 0x4B
_BININT2: int = 0x4D
_LONG1: int = 0x8A
_BINFLOAT: int = 0x47
_BINUNICODE: int = 0x58
_SHORT_BINBYTES: int = 0x43
_BINBYTES: int = 0x42
_EMPTY_LIST: int = 0x5D
_MARK: int = 0x28
_APPEND: int = 0x61
_APPENDS: int = 0x65
_EMPTY_DICT: int = 0x7D
_SETITEM: int = 0x73
_SETITEMS: int = 0x75
_EMPTY_TUPLE: int = 0x29
_TUPLE1: int = 0x85
_TUPLE2: int = 0x86
_TUPLE3: int = 0x87
_TUPLE: int = 0x74
_BINPUT: int = 0x71
_LONG_BINPUT: int = 0x72
_MEMOIZE: int = 0x94
_BINGET: int = 0x68
_LONG_BINGET: int = 0x6A

# Class-instance-reconstruction opcodes -- explicitly rejected, never emitted.
_GLOBAL: int = 0x63
_STACK_GLOBAL: int = 0x93
_REDUCE: int = 0x52
_BUILD: int = 0x62
_NEWOBJ: int = 0x81
_NEWOBJ_EX: int = 0x92
_INST: int = 0x69
_OBJ: int = 0x6F
_PERSID: int = 0x50
_BINPERSID: int = 0x51
_EXT1: int = 0x82
_EXT2: int = 0x83
_EXT4: int = 0x84


# --- Encoding -----------------------------------------------------------

def _encode_int(buf: bytearray, v: int) -> None:
    if 0 <= v < 256:
        buf.append(_BININT1)
        buf.append(v)
    elif 0 <= v < 65536:
        buf.append(_BININT2)
        buf.append(v & 0xFF)
        buf.append((v >> 8) & 0xFF)
    elif -2147483648 <= v < 2147483648:
        buf.append(_BININT)
        buf.append(v & 0xFF)
        buf.append((v >> 8) & 0xFF)
        buf.append((v >> 16) & 0xFF)
        buf.append((v >> 24) & 0xFF)
    else:
        body: bytes = _encode_long1_body(v)
        buf.append(_LONG1)
        buf.append(len(body))
        i: int = 0
        n: int = len(body)
        while i < n:
            buf.append(body[i])
            i += 1


def _encode_long1_body(value: int) -> bytes:
    raw: bytearray = bytearray()
    i: int = 0
    while i < 8:
        raw.append((value >> (i * 8)) & 0xFF)
        i += 1
    length: int = 8
    if value >= 0:
        while length > 1 and raw[length - 1] == 0 and (raw[length - 2] & 0x80) == 0:
            length -= 1
    else:
        while length > 1 and raw[length - 1] == 0xFF and (raw[length - 2] & 0x80) != 0:
            length -= 1
    # `bytearray`/`bytes` have no `Slice`-based `__getitem__` (only the
    # int-index form, collections.md §8) -- copy the prefix by hand.
    trimmed: bytearray = bytearray()
    i = 0
    while i < length:
        trimmed.append(raw[i])
        i += 1
    return bytes(trimmed)


def _encode_float(buf: bytearray, v: float) -> None:
    bits: int = _double_to_bits(v)
    buf.append(_BINFLOAT)
    i: int = 7
    while i >= 0:
        buf.append((bits >> (i * 8)) & 0xFF)
        i -= 1


def _encode_str(buf: bytearray, s: str) -> None:
    encoded: bytes = s.encode("utf-8")
    n: int = len(encoded)
    buf.append(_BINUNICODE)
    buf.append(n & 0xFF)
    buf.append((n >> 8) & 0xFF)
    buf.append((n >> 16) & 0xFF)
    buf.append((n >> 24) & 0xFF)
    i: int = 0
    while i < n:
        buf.append(encoded[i])
        i += 1


def _encode_bytes(buf: bytearray, b: bytes) -> None:
    n: int = len(b)
    if n < 256:
        buf.append(_SHORT_BINBYTES)
        buf.append(n)
    else:
        buf.append(_BINBYTES)
        buf.append(n & 0xFF)
        buf.append((n >> 8) & 0xFF)
        buf.append((n >> 16) & 0xFF)
        buf.append((n >> 24) & 0xFF)
    i: int = 0
    while i < n:
        buf.append(b[i])
        i += 1


def _check_and_push_seen(container: object, seen: list[object]) -> None:
    # Always on -- unlike json.dumps's check_circular, dumps() here has no
    # corresponding keyword to gate this (real CPython's pickle.dumps has
    # none either; it just handles cycles via memoization instead, which
    # this encoder doesn't implement -- see the module docstring's "no
    # cycle/aliasing support" deviation).
    i: int = 0
    n: int = len(seen)
    while i < n:
        if seen[i] is container:
            raise PicklingError("circular reference detected (not supported by this module's encoder)")
        i += 1
    seen.append(container)


def _pop_seen(seen: list[object]) -> None:
    seen.pop()


def _encode_list(buf: bytearray, items: list[object | None], seen: list[object]) -> None:
    container: object = items
    _check_and_push_seen(container, seen)
    buf.append(_EMPTY_LIST)
    buf.append(_MARK)
    for item in items:
        _encode_value(buf, item, seen)
    buf.append(_APPENDS)
    _pop_seen(seen)


def _encode_dict(buf: bytearray, d: dict[str, object | None], seen: list[object]) -> None:
    container: object = d
    _check_and_push_seen(container, seen)
    keys: list[str] = []
    for k in d.keys():
        keys.append(k)
    keys.sort()
    buf.append(_EMPTY_DICT)
    buf.append(_MARK)
    for key in keys:
        _encode_str(buf, key)
        _encode_value(buf, d[key], seen)
    buf.append(_SETITEMS)
    _pop_seen(seen)


def _encode_value(buf: bytearray, value: object | None, seen: list[object]) -> None:
    if value is None:
        buf.append(_NONE_OP)
        return
    v: object = cast(object, value)
    if isinstance(v, bool):
        buf.append(_NEWTRUE if cast(bool, v) else _NEWFALSE)
        return
    if isinstance(v, int):
        _encode_int(buf, cast(int, v))
        return
    if isinstance(v, float):
        _encode_float(buf, cast(float, v))
        return
    if isinstance(v, str):
        _encode_str(buf, cast(str, v))
        return
    if isinstance(v, bytes):
        _encode_bytes(buf, cast(bytes, v))
        return
    if isinstance(v, list[object | None]):
        _encode_list(buf, cast(list[object | None], v), seen)
        return
    if isinstance(v, dict[str, object | None]):
        _encode_dict(buf, cast(dict[str, object | None], v), seen)
        return
    raise PicklingError(
        "Can't pickle object: only None/bool/int/float/str/bytes/list/dict are "
        "picklable through this module's object-based API (see the module "
        "docstring's 'no tuple support' deviation for why a tuple isn't)"
    )


def dumps(obj: object | None, protocol: int | None = None) -> bytes:
    """Serialize *obj* to protocol 2 `bytes`. See the module docstring for
    the (narrow, documented) set of deviations from CPython's real
    `dumps`. `protocol`, if given, must be `2` (the only protocol this
    module implements) -- matches real CPython's own explicit
    `pickle.dumps(obj, protocol=2)` call shape byte-for-byte.
    """
    if protocol is not None and protocol != 2:
        raise ValueError("pickle protocol must be 2 (the only protocol this module implements)")
    buf: bytearray = bytearray()
    buf.append(_PROTO)
    buf.append(2)
    seen: list[object] = []
    _encode_value(buf, obj, seen)
    buf.append(_STOP)
    return bytes(buf)


def dump(obj: object | None, fp: io.BytesIO, protocol: int | None = None) -> None:
    """Serialize *obj* as a protocol 2 pickle, writing it to the stream
    *fp* (an `io.BytesIO`) instead of returning `bytes`. `protocol` is
    forwarded to `dumps()` unchanged.
    """
    fp.write(dumps(obj, protocol))


# --- Decoding -------------------------------------------------------------

def _require(n: int, pos: int, count: int) -> None:
    if pos + count > n:
        raise UnpicklingError("truncated pickle stream")


def _read_u32(data: bytes, pos: int) -> int:
    return data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16) | (data[pos + 3] << 24)


def _decode_signed_le(data: bytes, start: int, length: int) -> int:
    if length == 0:
        return 0
    take: int = length if length < 8 else 8
    result: int = 0
    i: int = 0
    while i < take:
        result = result | (data[start + i] << (i * 8))
        i += 1
    if take < 8:
        sign_bit: int = 1 << (take * 8 - 1)
        if result & sign_bit != 0:
            result = result - (1 << (take * 8))
    if length > 8:
        expect: int = 255 if result < 0 else 0
        j: int = 8
        while j < length:
            if data[start + j] != expect:
                raise UnpicklingError("pickled int exceeds supported 64-bit range")
            j += 1
    return result


class _Mark:
    """Internal-only stack sentinel for a decoded `MARK` opcode -- never
    returned to a caller. A real object (not e.g. a bare `int` tag) so it
    can share the `object | None`-typed stack with genuinely decoded
    values and be told apart from them by identity (`is`), the same way
    `None` itself already is."""
    pass


_MARK_SENTINEL: _Mark = _Mark()


def _require_list(v: object | None) -> list[object | None]:
    if v is None or not isinstance(cast(object, v), list[object | None]):
        raise UnpicklingError("malformed pickle stream: stack type mismatch")
    return cast(list[object | None], v)


def _require_dict(v: object | None) -> dict[str, object | None]:
    if v is None or not isinstance(cast(object, v), dict[str, object | None]):
        raise UnpicklingError("malformed pickle stream: stack type mismatch")
    return cast(dict[str, object | None], v)


def _pop_to_mark(stack: list[object | None]) -> list[object | None]:
    result: list[object | None] = []
    while True:
        if len(stack) == 0:
            raise UnpicklingError("malformed pickle stream: missing MARK")
        top: object | None = stack.pop()
        if top is not None and cast(object, top) is _MARK_SENTINEL:
            break
        result.append(top)
    # `result` collects in pop order (reverse of push order) -- flip it back
    # to source order.
    result.reverse()
    return result


def _memo_put(memo: list[object | None], idx: int, value: object | None) -> None:
    n: int = len(memo)
    if idx == n:
        memo.append(value)
    elif 0 <= idx < n:
        memo[idx] = value
    else:
        while len(memo) < idx:
            memo.append(None)
        memo.append(value)


def _memo_get(memo: list[object | None], idx: int) -> object | None:
    if idx < 0 or idx >= len(memo):
        raise UnpicklingError("pickle GET references an unknown memo index")
    return memo[idx]


_REJECTED_OPCODES: list[int] = [
    _GLOBAL,
    _STACK_GLOBAL,
    _REDUCE,
    _BUILD,
    _NEWOBJ,
    _NEWOBJ_EX,
    _INST,
    _OBJ,
    _PERSID,
    _BINPERSID,
    _EXT1,
    _EXT2,
    _EXT4,
]

_REJECTED_TUPLE_OPCODES: list[int] = [
    _EMPTY_TUPLE,
    _TUPLE1,
    _TUPLE2,
    _TUPLE3,
    _TUPLE,
]


def loads(data: bytes) -> object | None:
    """Deserialize protocol 2 `bytes` to `None`/`bool`/`int`/`float`/
    `str`/`bytes`/`list[object | None]`/`dict[str, object | None]`, boxed
    as `object`. Raises `UnpicklingError` for a malformed stream, for any
    opcode requiring class-instance reconstruction, or for a pickled
    tuple/non-`str`-keyed dict (see the module docstring's deviations).
    """
    n: int = len(data)
    if n < 2:
        raise UnpicklingError("pickle data too short")
    if data[0] != _PROTO:
        raise UnpicklingError("pickle stream does not start with a PROTO opcode")
    pos: int = 2
    stack: list[object | None] = []
    memo: list[object | None] = []

    while pos < n:
        op: int = data[pos]
        pos += 1

        if op == _STOP:
            if len(stack) != 1:
                raise UnpicklingError("malformed pickle stream: STOP with stack size != 1")
            return stack[-1]
        elif op == _NONE_OP:
            stack.append(None)
        elif op == _NEWTRUE:
            true_v: object = True
            stack.append(true_v)
        elif op == _NEWFALSE:
            false_v: object = False
            stack.append(false_v)
        elif op == _BININT1:
            _require(n, pos, 1)
            i1: object = data[pos]
            stack.append(i1)
            pos += 1
        elif op == _BININT2:
            _require(n, pos, 2)
            i2: object = data[pos] | (data[pos + 1] << 8)
            stack.append(i2)
            pos += 2
        elif op == _BININT:
            _require(n, pos, 4)
            i4: object = _decode_signed_le(data, pos, 4)
            stack.append(i4)
            pos += 4
        elif op == _LONG1:
            _require(n, pos, 1)
            length: int = data[pos]
            pos += 1
            _require(n, pos, length)
            il: object = _decode_signed_le(data, pos, length)
            stack.append(il)
            pos += length
        elif op == _BINFLOAT:
            _require(n, pos, 8)
            bits: int = 0
            i: int = 0
            while i < 8:
                bits = bits | (data[pos + i] << ((7 - i) * 8))
                i += 1
            fv: object = _bits_to_double(bits)
            stack.append(fv)
            pos += 8
        elif op == _BINUNICODE:
            _require(n, pos, 4)
            slen: int = _read_u32(data, pos)
            pos += 4
            _require(n, pos, slen)
            sv: object = _slice_bytes(data, pos, slen).decode("utf-8")
            stack.append(sv)
            pos += slen
        elif op == _SHORT_BINBYTES:
            _require(n, pos, 1)
            blen: int = data[pos]
            pos += 1
            _require(n, pos, blen)
            bv: object = _slice_bytes(data, pos, blen)
            stack.append(bv)
            pos += blen
        elif op == _BINBYTES:
            _require(n, pos, 4)
            blen = _read_u32(data, pos)
            pos += 4
            _require(n, pos, blen)
            bv2: object = _slice_bytes(data, pos, blen)
            stack.append(bv2)
            pos += blen
        elif op == _EMPTY_LIST:
            empty_list_items: list[object | None] = []
            lv: object = empty_list_items
            stack.append(lv)
        elif op == _EMPTY_DICT:
            empty_dict_items: dict[str, object | None] = {}
            dv: object = empty_dict_items
            stack.append(dv)
        elif op == _MARK:
            mark_v: object = _MARK_SENTINEL
            stack.append(mark_v)
        elif op == _APPEND:
            if len(stack) < 2:
                raise UnpicklingError("malformed pickle stream: APPEND with empty stack")
            top: object | None = stack.pop()
            lst: list[object | None] = _require_list(stack[-1])
            lst.append(top)
        elif op == _APPENDS:
            popped: list[object | None] = _pop_to_mark(stack)
            if len(stack) == 0:
                raise UnpicklingError("malformed pickle stream: APPENDS with empty stack")
            lst = _require_list(stack[-1])
            for it in popped:
                lst.append(it)
        elif op == _SETITEM:
            if len(stack) < 3:
                raise UnpicklingError("malformed pickle stream: SETITEM with too-small stack")
            item_v: object | None = stack.pop()
            item_k: object | None = stack.pop()
            if item_k is None or not isinstance(cast(object, item_k), str):
                raise UnpicklingError("this module's dict decoding requires str keys")
            d: dict[str, object | None] = _require_dict(stack[-1])
            d[cast(str, cast(object, item_k))] = item_v
        elif op == _SETITEMS:
            popped = _pop_to_mark(stack)
            if len(stack) == 0:
                raise UnpicklingError("malformed pickle stream: SETITEMS with empty stack")
            d = _require_dict(stack[-1])
            if len(popped) % 2 != 0:
                raise UnpicklingError("malformed pickle stream: SETITEMS with odd item count")
            j: int = 0
            while j < len(popped):
                key_v: object | None = popped[j]
                if key_v is None or not isinstance(cast(object, key_v), str):
                    raise UnpicklingError("this module's dict decoding requires str keys")
                d[cast(str, cast(object, key_v))] = popped[j + 1]
                j += 2
        elif op == _BINPUT:
            _require(n, pos, 1)
            if len(stack) == 0:
                raise UnpicklingError("malformed pickle stream: BINPUT with empty stack")
            _memo_put(memo, data[pos], stack[-1])
            pos += 1
        elif op == _LONG_BINPUT:
            _require(n, pos, 4)
            if len(stack) == 0:
                raise UnpicklingError("malformed pickle stream: LONG_BINPUT with empty stack")
            _memo_put(memo, _read_u32(data, pos), stack[-1])
            pos += 4
        elif op == _MEMOIZE:
            if len(stack) == 0:
                raise UnpicklingError("malformed pickle stream: MEMOIZE with empty stack")
            memo.append(stack[-1])
        elif op == _BINGET:
            _require(n, pos, 1)
            stack.append(_memo_get(memo, data[pos]))
            pos += 1
        elif op == _LONG_BINGET:
            _require(n, pos, 4)
            stack.append(_memo_get(memo, _read_u32(data, pos)))
            pos += 4
        elif op in _REJECTED_TUPLE_OPCODES:
            raise UnpicklingError(
                "pickled tuples are not supported by this module's object-based API "
                "(NatPy has no generic/erasable variable-arity tuple type -- see the "
                "module docstring's 'no tuple support' deviation)"
            )
        elif op in _REJECTED_OPCODES:
            raise UnpicklingError(
                "pickle opcode requires class-instance reconstruction, unsupported by this module"
            )
        else:
            raise UnpicklingError("unsupported pickle opcode")

    raise UnpicklingError("pickle stream ended without a STOP opcode")


def load(fp: io.BytesIO) -> object | None:
    """Deserialize the entire remaining content of stream *fp* (an
    `io.BytesIO`) as a protocol 2 pickle, the same way `loads()`
    deserializes an in-memory `bytes` object.
    """
    return loads(fp.read())
