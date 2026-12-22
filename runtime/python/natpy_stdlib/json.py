"""json -- encode and decode JSON data.

Matches CPython's ``json.dumps``/``json.loads`` signatures and call shape
-- ``dumps(obj: object, ...) -> str`` takes a genuine, dynamically-
dispatched ``object`` (a native ``dict``/``list``/``str``/``int``/``float``/
``bool``/``None``, not a NatPy-only tagged-union wrapper), and
``loads(s: str, ...) -> object`` hands back one. Container ``isinstance``
checks in the recursion use their explicit-argument form
(``isinstance(x, list[object | None])``,
``isinstance(x, dict[str, object | None])``); a bare unparametrized
``isinstance(x, list)`` against an ``object``-typed operand is a still-open
compiler gap (`docs/04-compiler-internals/known-gaps.md`).

## Deviations from CPython

- **`object` cannot hold `None` directly in NatPy** (non-nullable by
  default, `docs/01-type-system/nullability.md`) -- every slot that needs
  to carry a JSON `null` is typed `object | None`, not bare `object`:
  `dumps`'s `obj` parameter, `loads`'s return type, every `list`/`dict`
  element type, and every hook's parameter/return type. CPython's own
  `object` has no such restriction (`None` is just another object), so
  this is a structural difference from the literal CPython signature,
  forced by NatPy's stricter static nullability model.
- **`dict` keys are always `str`** (`dict[str, object | None]`) -- NatPy's
  `dict[K, V]` is statically typed, so `skipkeys` (which in CPython skips
  non-`str`-*and*-non-numeric dict keys instead of raising) has nothing to
  skip here; the parameter is accepted for signature compatibility but is
  always effectively a no-op.
- **The `cls` parameter is spelled `encoder_cls`/`decoder_cls` here, not
  CPython's own `cls`** -- `cls` is a NatPy-reserved identifier (always
  bound to the enclosing classmethod's implicit first parameter, the same
  way `self` is; `resolved_name` in `emit_source.cpp` hard-codes both), so
  an ordinary keyword-only parameter cannot be named `cls` at all, so
  `json.dumps(x, cls=Y)` becomes `json.dumps(x, encoder_cls=Y)` here.
- **`encoder_cls`/`decoder_cls` are zero-argument factories**
  (`Callable[[], JSONEncoder]`/`Callable[[], JSONDecoder]`), not
  CPython's real `cls(**many_kwargs)` contract (which forwards
  `skipkeys`/`ensure_ascii`/`indent`/... into the encoder's own
  constructor and then calls `.encode()`/`.decode()` as the *entire*
  serialization path). Here, `dumps`/`loads` keep full ownership of
  formatting; a custom `encoder_cls` only supplies a
  `JSONEncoder.default()` override hook, consulted the same way the plain
  `default=` callback is (`decoder_cls`'s `JSONDecoder.decode()` is a
  pure delegation to `loads()` with no hooks, currently).
- **`indent` is `str | None` only** -- CPython's real `indent` also
  accepts a plain `int` (interpreted as a space count) or `None`; only the
  literal-indent-string form is supported here.
- **Integers use NatPy's own fixed 64-bit signed `int`**, not CPython's
  arbitrary-precision `int` -- a JSON integer literal outside `int64_t`'s
  range parses without raising but silently wraps (the same bound every
  other NatPy-stdlib module with a `struct`/`array`-shaped `int` boundary
  documents), unless a `parse_int` hook is given, in which case the hook
  receives the raw, unbounded token text and decides for itself.
- **Float formatting** goes through NatPy's own `str(float)` (shortest
  round-trip `std::to_chars` form) rather than CPython's `float.__repr__`
  algorithm -- the two agree for the overwhelming majority of values but
  are not guaranteed byte-identical in every case (`natpy_rt/repr.h`'s own
  documented caveat).
- **`NaN`/`Infinity`/`-Infinity`** are supported symmetrically on both
  `dumps` (guarded by `allow_nan`, CPython's real default behavior) and
  `loads` (as CPython's own non-strict-JSON extension always accepts,
  independent of any `allow_nan`-equivalent switch on the decode side --
  CPython's `loads` has no such switch either); `parse_constant`, when
  given, receives the literal token text (`"NaN"`/`"Infinity"`/
  `"-Infinity"`) instead of a NatPy-constructed float, exactly like
  CPython.
- **Object key order is not preserved.** `loads`'s `object_hook` parameter
  (per this module's own requested signature) is typed as a plain
  `dict[str, object | None]`, not `OrderedDict` -- and NatPy's `dict[K,
  V]` is `std::unordered_map`-backed (`docs/02-runtime-library/
  collections.md`), genuinely unordered, unlike CPython's real `dict`
  (insertion-ordered since 3.7+). A JSON object's key order is therefore
  not guaranteed to round-trip through `loads`/`dumps` the way it does in
  CPython -- pass `sort_keys=True` for deterministic output order, or use
  `object_pairs_hook` (whose `list[tuple[str, object | None]]` argument
  *does* preserve source order, unaffected by this) when order matters.
- **`dump`/`load` are not incremental.** `dump(obj, fp, ...)` calls
  `dumps()` and writes the whole result in one `fp.write()`; `load(fp, ...)`
  calls `fp.read()` and hands the whole stream to `loads()`. `fp` is typed
  as the concrete `io.StringIO` class, not CPython's `SupportsWrite[str]`/
  `SupportsRead[str]` structural protocol, because NatPy's `Protocol` is a
  no-op stub (`typing.py`). No streaming `iterencode()` path.

The only `__emit_cpp__` use is three single-expression float constants
(`NAN`/`INFINITY`/`-INFINITY`, `<cmath>` macros) that NatPy's literal
grammar has no spelling for; number tokens are converted with plain
`int(token)`/`float(token)`.
"""
from __future__ import annotations

from natpy import __emit_cpp__, __noexcept__
from typing import Callable, cast
import io
import math


_HEX_DIGITS: str = "0123456789abcdef"


def _hex4(n: int) -> str:
    """Render the low 16 bits of *n* as 4 lowercase hex digits."""
    d0: str = _HEX_DIGITS[(n >> 12) & 0xF]
    d1: str = _HEX_DIGITS[(n >> 8) & 0xF]
    d2: str = _HEX_DIGITS[(n >> 4) & 0xF]
    d3: str = _HEX_DIGITS[n & 0xF]
    return d0 + d1 + d2 + d3


def _hex_digit_value(c: str) -> int:
    """Return 0-15 for a single hex-digit character, else -1.

    Uses `ord()` comparisons rather than `<=`/`>=` on `str` directly --
    `str` only defines `__eq__`/`__lt__` (operators-dunders.md), so `int`
    comparisons (which have the full set) are used instead.
    """
    code: int = ord(c)
    if code >= ord("0") and code <= ord("9"):
        return code - ord("0")
    if code >= ord("a") and code <= ord("f"):
        return code - ord("a") + 10
    if code >= ord("A") and code <= ord("F"):
        return code - ord("A") + 10
    return -1


@__noexcept__
def _nan_value() -> float:
    return __emit_cpp__[float]("NAN")


@__noexcept__
def _pos_inf_value() -> float:
    return __emit_cpp__[float]("INFINITY")


@__noexcept__
def _neg_inf_value() -> float:
    return __emit_cpp__[float]("-INFINITY")


# --- JSONDecodeError ---------------------------------------------------------
#
# A `super().__init__(...)` call, if present, must be an `__init__`'s first
# statement (emit_source.cpp's `is_super_init_call_stmt`), so the 1-based
# lineno/colno derivation below is factored into module-level helpers
# callable *inside* that first-statement call's own argument expression,
# rather than computed into locals beforehand.

def _decode_error_location(doc: str, pos: int) -> tuple[int, int]:
    lineno: int = 1
    line_start: int = 0
    n: int = len(doc)
    limit: int = pos if pos < n else n
    i: int = 0
    while i < limit:
        if doc[i] == "\n":
            lineno += 1
            line_start = i + 1
        i += 1
    colno: int = pos - line_start + 1
    return (lineno, colno)


def _decode_error_message(msg: str, doc: str, pos: int) -> str:
    loc: tuple[int, int] = _decode_error_location(doc, pos)
    return msg + ": line " + str(loc[0]) + " column " + str(loc[1]) + " (char " + str(pos) + ")"


class JSONDecodeError(ValueError):
    """Raised on malformed JSON text. Same shape as CPython's real
    `json.JSONDecodeError`: `msg`/`doc`/`pos`, plus derived `lineno`/
    `colno` (both 1-based, matching CPython), and a formatted message of
    the same "msg: line L column C (char P)" form.
    """

    msg: str
    doc: str
    pos: int
    lineno: int
    colno: int

    def __init__(self, msg: str, doc: str, pos: int) -> None:
        super().__init__(_decode_error_message(msg, doc, pos))
        self.msg = msg
        self.doc = doc
        self.pos = pos
        loc: tuple[int, int] = _decode_error_location(doc, pos)
        self.lineno = loc[0]
        self.colno = loc[1]


# --- JSONEncoder / JSONDecoder -----------------------------------------------

class JSONEncoder:
    """Base encoder hook, matching CPython's real class in spirit (not in
    full constructor-forwarding fidelity -- see the module docstring's
    `encoder_cls`/`decoder_cls` deviation note). Subclass and override
    `default()` to teach `dumps(obj, encoder_cls=MyEncoder)` how to encode
    a type it doesn't natively recognize.
    """

    def default(self, o: object) -> object:
        raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

    def encode(self, o: object) -> str:
        return dumps(o)


class JSONDecoder:
    """Base decoder hook, matching CPython's real class in spirit (see the
    module docstring's `encoder_cls`/`decoder_cls` deviation note).
    `decode()` delegates to the module-level `loads()` with no hooks;
    override it in a subclass for custom behavior.
    """

    def decode(self, s: str) -> object | None:
        return loads(s)


# --- dumps -------------------------------------------------------------------

class _EncodeOptions:
    """Bundles `dumps`'s many keyword options for the recursive encoder --
    `_encode_into`/`_encode_list`/`_encode_dict` must be genuine module-
    level functions (not nested closures) since they recurse into each
    other, so the options are threaded explicitly rather than captured.
    """

    skipkeys: bool
    ensure_ascii: bool
    check_circular: bool
    allow_nan: bool
    encoder: JSONEncoder | None
    default_fn: Callable[[object], object] | None
    sort_keys: bool
    indent: str | None
    item_sep: str
    key_sep: str
    seen: list[object]

    def __init__(self, skipkeys: bool, ensure_ascii: bool, check_circular: bool, allow_nan: bool,
                 encoder: JSONEncoder | None, default_fn: Callable[[object], object] | None,
                 sort_keys: bool, indent: str | None, item_sep: str, key_sep: str) -> None:
        self.skipkeys = skipkeys
        self.ensure_ascii = ensure_ascii
        self.check_circular = check_circular
        self.allow_nan = allow_nan
        self.encoder = encoder
        self.default_fn = default_fn
        self.sort_keys = sort_keys
        self.indent = indent
        self.item_sep = item_sep
        self.key_sep = key_sep
        self.seen = []


def dumps(
    obj: object | None,
    *,
    skipkeys: bool = False,
    ensure_ascii: bool = True,
    check_circular: bool = True,
    allow_nan: bool = True,
    encoder_cls: Callable[[], JSONEncoder] | None = None,
    indent: str | None = None,
    separators: tuple[str, str] | None = None,
    default: Callable[[object], object] | None = None,
    sort_keys: bool = False,
) -> str:
    """Serialize *obj* to a JSON string. See the module docstring for the
    (narrow, documented) set of deviations from CPython's real `dumps`
    -- including why this parameter is `encoder_cls`, not CPython's own
    `cls` (`cls` is a NatPy-reserved identifier, always bound to the
    enclosing classmethod's implicit first parameter; an ordinary keyword
    parameter cannot be named `cls`).
    """
    encoder: JSONEncoder | None = None
    if encoder_cls is not None:
        encoder = encoder_cls()
    item_sep: str = ", "
    key_sep: str = ": "
    if separators is not None:
        item_sep = separators[0]
        key_sep = separators[1]
    elif indent is not None:
        item_sep = ","
    opts: _EncodeOptions = _EncodeOptions(
        skipkeys, ensure_ascii, check_circular, allow_nan, encoder, default, sort_keys, indent, item_sep, key_sep
    )
    parts: list[str] = []
    _encode_into(obj, opts, parts, 0)
    return "".join(parts)


def dump(
    obj: object | None,
    fp: io.StringIO,
    *,
    skipkeys: bool = False,
    ensure_ascii: bool = True,
    check_circular: bool = True,
    allow_nan: bool = True,
    encoder_cls: Callable[[], JSONEncoder] | None = None,
    indent: str | None = None,
    separators: tuple[str, str] | None = None,
    default: Callable[[object], object] | None = None,
    sort_keys: bool = False,
) -> None:
    """Serialize *obj* as JSON, writing it to the stream *fp* (an
    `io.StringIO` -- see the module docstring's "real streams" section for
    why the parameter is concretely typed rather than a `SupportsWrite[str]`
    protocol) instead of returning a `str`. Every other parameter is
    forwarded to `dumps()` unchanged, including the `encoder_cls`-not-`cls`
    deviation `dumps`'s own docstring documents.
    """
    text: str = dumps(
        obj,
        skipkeys=skipkeys,
        ensure_ascii=ensure_ascii,
        check_circular=check_circular,
        allow_nan=allow_nan,
        encoder_cls=encoder_cls,
        indent=indent,
        separators=separators,
        default=default,
        sort_keys=sort_keys,
    )
    fp.write(text)


def _append_newline_indent(parts: list[str], indent: str, depth: int) -> None:
    parts.append("\n")
    i: int = 0
    while i < depth:
        parts.append(indent)
        i += 1


def _encode_float(x: float, allow_nan: bool) -> str:
    if math.isnan(x):
        if not allow_nan:
            raise ValueError("Out of range float values are not JSON compliant")
        return "NaN"
    if math.isinf(x):
        if not allow_nan:
            raise ValueError("Out of range float values are not JSON compliant")
        return "Infinity" if x > 0.0 else "-Infinity"
    return str(x)


def _encode_string(s: str, ensure_ascii: bool) -> str:
    # A run of characters that need no escape is sliced out whole and the pieces are joined once: appending to one
    # growing str copied all of it for every character, quadratic in the length of the string.
    parts: list[str] = ['"']
    n: int = len(s)
    run: int = 0
    i: int = 0
    while i < n:
        c: str = s[i]
        code: int = ord(c)
        escaped: str = ""
        if c == '"':
            escaped = '\\"'
        elif c == "\\":
            escaped = "\\\\"
        elif c == "\n":
            escaped = "\\n"
        elif c == "\r":
            escaped = "\\r"
        elif c == "\t":
            escaped = "\\t"
        elif c == "\b":
            escaped = "\\b"
        elif c == "\f":
            escaped = "\\f"
        elif code < 0x20:
            escaped = "\\u" + _hex4(code)
        elif ensure_ascii and code > 0x7E:
            if code > 0xFFFF:
                v: int = code - 0x10000
                hi: int = 0xD800 + (v >> 10)
                lo: int = 0xDC00 + (v & 0x3FF)
                escaped = "\\u" + _hex4(hi) + "\\u" + _hex4(lo)
            else:
                escaped = "\\u" + _hex4(code)
        i += 1
        if escaped != "":
            if run < i - 1:
                parts.append(s[run:i - 1])
            parts.append(escaped)
            run = i
    if run < n:
        parts.append(s[run:n])
    parts.append('"')
    return "".join(parts)


def _check_and_push_seen(container: object, opts: _EncodeOptions) -> None:
    if not opts.check_circular:
        return
    i: int = 0
    n: int = len(opts.seen)
    while i < n:
        if opts.seen[i] is container:
            raise ValueError("Circular reference detected")
        i += 1
    opts.seen.append(container)


def _pop_seen(opts: _EncodeOptions) -> None:
    if opts.check_circular:
        opts.seen.pop()


def _encode_list(items: list[object | None], opts: _EncodeOptions, parts: list[str], depth: int) -> None:
    container: object = items
    _check_and_push_seen(container, opts)
    n: int = len(items)
    if n == 0:
        parts.append("[]")
        _pop_seen(opts)
        return
    parts.append("[")
    child_depth: int = depth + 1
    indent_opt: str | None = opts.indent
    i: int = 0
    while i < n:
        if i > 0:
            parts.append(opts.item_sep)
        if indent_opt is not None:
            _append_newline_indent(parts, indent_opt, child_depth)
        _encode_into(items[i], opts, parts, child_depth)
        i += 1
    if indent_opt is not None:
        _append_newline_indent(parts, indent_opt, depth)
    parts.append("]")
    _pop_seen(opts)


def _encode_dict(d: dict[str, object | None], opts: _EncodeOptions, parts: list[str], depth: int) -> None:
    container: object = d
    _check_and_push_seen(container, opts)
    keys: list[str] = []
    for k in d.keys():
        keys.append(k)
    if opts.sort_keys:
        keys.sort()
    n: int = len(keys)
    if n == 0:
        parts.append("{}")
        _pop_seen(opts)
        return
    parts.append("{")
    child_depth: int = depth + 1
    indent_opt: str | None = opts.indent
    i: int = 0
    while i < n:
        if i > 0:
            parts.append(opts.item_sep)
        if indent_opt is not None:
            _append_newline_indent(parts, indent_opt, child_depth)
        key: str = keys[i]
        parts.append(_encode_string(key, opts.ensure_ascii))
        parts.append(opts.key_sep)
        _encode_into(d[key], opts, parts, child_depth)
        i += 1
    if indent_opt is not None:
        _append_newline_indent(parts, indent_opt, depth)
    parts.append("}")
    _pop_seen(opts)


def _encode_into(value: object | None, opts: _EncodeOptions, parts: list[str], depth: int) -> None:
    if value is None:
        parts.append("null")
        return
    v: object = cast(object, value)
    if isinstance(v, bool):
        parts.append("true" if cast(bool, v) else "false")
        return
    if isinstance(v, int):
        parts.append(str(cast(int, v)))
        return
    if isinstance(v, float):
        parts.append(_encode_float(cast(float, v), opts.allow_nan))
        return
    if isinstance(v, str):
        parts.append(_encode_string(cast(str, v), opts.ensure_ascii))
        return
    if isinstance(v, list[object | None]):
        _encode_list(cast(list[object | None], v), opts, parts, depth)
        return
    if isinstance(v, dict[str, object | None]):
        _encode_dict(cast(dict[str, object | None], v), opts, parts, depth)
        return
    # Not a natively-encodable type -- consult the custom encoder's
    # default() (if `encoder_cls` was given) or the plain `default=`
    # callback, exactly like CPython's own fallback order.
    encoder_opt: JSONEncoder | None = opts.encoder
    if encoder_opt is not None:
        replacement: object | None = encoder_opt.default(v)
        _encode_into(replacement, opts, parts, depth)
        return
    default_opt: Callable[[object], object] | None = opts.default_fn
    if default_opt is not None:
        replacement2: object | None = default_opt(v)
        _encode_into(replacement2, opts, parts, depth)
        return
    raise TypeError(f"Object of type {type(v).__name__} is not JSON serializable")


# --- loads ---------------------------------------------------------------

class _DecodeOptions:
    object_hook: Callable[[dict[str, object | None]], object | None] | None
    parse_float: Callable[[str], object | None] | None
    parse_int: Callable[[str], object | None] | None
    parse_constant: Callable[[str], object | None] | None
    object_pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None

    def __init__(self,
                 object_hook: Callable[[dict[str, object | None]], object | None] | None,
                 parse_float: Callable[[str], object | None] | None,
                 parse_int: Callable[[str], object | None] | None,
                 parse_constant: Callable[[str], object | None] | None,
                 object_pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None) -> None:
        self.object_hook = object_hook
        self.parse_float = parse_float
        self.parse_int = parse_int
        self.parse_constant = parse_constant
        self.object_pairs_hook = object_pairs_hook


class _Parser:
    """Recursive-descent JSON parser over `self.text`, tracking `self.pos`
    as a plain mutable field (NatPy nested-closure capture is by-value-
    only and rejects mutate-after-capture, docs/03-semantics/
    control-flow.md, so an ordinary stateful class replaces the
    closure-over-an-index idiom CPython's own `Lib/json/decoder.py` uses).
    """

    text: str
    pos: int
    opts: _DecodeOptions

    def __init__(self, text: str, opts: _DecodeOptions) -> None:
        self.text = text
        self.pos = 0
        self.opts = opts

    def _error(self, msg: str) -> JSONDecodeError:
        return JSONDecodeError(msg, self.text, self.pos)

    def _skip_ws(self) -> None:
        n: int = len(self.text)
        while self.pos < n:
            c: str = self.text[self.pos]
            if c == " " or c == "\t" or c == "\n" or c == "\r":
                self.pos += 1
            else:
                break

    def _read_hex4(self) -> int:
        n: int = len(self.text)
        if self.pos + 4 > n:
            raise self._error("Invalid \\uXXXX escape")
        value: int = 0
        i: int = 0
        while i < 4:
            d: int = _hex_digit_value(self.text[self.pos + i])
            if d < 0:
                raise self._error("Invalid \\uXXXX escape")
            value = value * 16 + d
            i += 1
        self.pos += 4
        return value

    def _try_consume(self, lit: str) -> bool:
        end: int = self.pos + len(lit)
        if end > len(self.text) or self.text[self.pos:end] != lit:
            return False
        self.pos = end
        return True

    def _parse_string(self) -> str:
        start_pos: int = self.pos
        self.pos += 1  # opening quote
        # Like `_encode_string`: plain characters are sliced out in runs (`run` is where the pending one starts) and
        # the pieces joined once, instead of growing one str a character at a time.
        parts: list[str] = []
        run: int = self.pos
        n: int = len(self.text)
        while True:
            if self.pos >= n:
                raise JSONDecodeError("Unterminated string starting at", self.text, start_pos)
            c: str = self.text[self.pos]
            if c == '"':
                if len(parts) == 0:
                    plain: str = self.text[run:self.pos]
                    self.pos += 1
                    return plain
                parts.append(self.text[run:self.pos])
                self.pos += 1
                return "".join(parts)
            if c == "\\":
                parts.append(self.text[run:self.pos])
                self.pos += 1
                if self.pos >= n:
                    raise JSONDecodeError("Unterminated string starting at", self.text, start_pos)
                esc: str = self.text[self.pos]
                if esc == '"':
                    parts.append('"')
                    self.pos += 1
                elif esc == "\\":
                    parts.append("\\")
                    self.pos += 1
                elif esc == "/":
                    parts.append("/")
                    self.pos += 1
                elif esc == "b":
                    parts.append("\b")
                    self.pos += 1
                elif esc == "f":
                    parts.append("\f")
                    self.pos += 1
                elif esc == "n":
                    parts.append("\n")
                    self.pos += 1
                elif esc == "r":
                    parts.append("\r")
                    self.pos += 1
                elif esc == "t":
                    parts.append("\t")
                    self.pos += 1
                elif esc == "u":
                    self.pos += 1
                    code: int = self._read_hex4()
                    if code >= 0xD800 and code <= 0xDBFF and self.pos + 1 < n and \
                            self.text[self.pos] == "\\" and self.text[self.pos + 1] == "u":
                        save_pos: int = self.pos
                        self.pos += 2
                        low: int = self._read_hex4()
                        if low >= 0xDC00 and low <= 0xDFFF:
                            code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                        else:
                            self.pos = save_pos
                    parts.append(chr(code))
                else:
                    raise self._error("Invalid \\escape")
                run = self.pos
            else:
                if ord(c) < 0x20:
                    raise self._error("Invalid control character")
                self.pos += 1

    def _constant(self, name: str) -> object | None:
        constant_hook: Callable[[str], object | None] | None = self.opts.parse_constant
        if constant_hook is not None:
            return constant_hook(name)
        if name == "NaN":
            v: object = _nan_value()
            return v
        if name == "Infinity":
            v2: object = _pos_inf_value()
            return v2
        v3: object = _neg_inf_value()
        return v3

    def _parse_number(self) -> object | None:
        start: int = self.pos
        n: int = len(self.text)
        if self.pos < n and self.text[self.pos] == "-":
            self.pos += 1
        if self.pos >= n or not self.text[self.pos].isdigit():
            raise self._error("Expecting value")
        if self.text[self.pos] == "0":
            self.pos += 1
        else:
            while self.pos < n and self.text[self.pos].isdigit():
                self.pos += 1
        is_float: bool = False
        if self.pos < n and self.text[self.pos] == ".":
            is_float = True
            self.pos += 1
            if self.pos >= n or not self.text[self.pos].isdigit():
                raise self._error("Expecting digit after decimal point")
            while self.pos < n and self.text[self.pos].isdigit():
                self.pos += 1
        if self.pos < n and (self.text[self.pos] == "e" or self.text[self.pos] == "E"):
            is_float = True
            self.pos += 1
            if self.pos < n and (self.text[self.pos] == "+" or self.text[self.pos] == "-"):
                self.pos += 1
            if self.pos >= n or not self.text[self.pos].isdigit():
                raise self._error("Expecting digit in exponent")
            while self.pos < n and self.text[self.pos].isdigit():
                self.pos += 1
        token: str = self.text[start:self.pos]
        if is_float:
            float_hook: Callable[[str], object | None] | None = self.opts.parse_float
            if float_hook is not None:
                return float_hook(token)
            # JSON's number grammar (already validated by the scanning
            # above -- no leading zeros, a digit always follows `.`/`e`)
            # is a strict subset of what float(str) accepts
            # (natpy_rt/numeric.h's natpy_parse_float), so this is just a
            # plain string-to-float conversion, not a second parser.
            f: object = float(token)
            return f
        int_hook: Callable[[str], object | None] | None = self.opts.parse_int
        if int_hook is not None:
            return int_hook(token)
        iv: object = int(token)
        return iv

    def _parse_array(self) -> object | None:
        self.pos += 1  # '['
        arr: list[object | None] = []
        self._skip_ws()
        if self.pos < len(self.text) and self.text[self.pos] == "]":
            self.pos += 1
            result: object = arr
            return result
        while True:
            item: object | None = self.parse_value()
            arr.append(item)
            self._skip_ws()
            if self.pos >= len(self.text):
                raise self._error("Expecting ',' delimiter")
            c: str = self.text[self.pos]
            if c == ",":
                self.pos += 1
                self._skip_ws()
                continue
            if c == "]":
                self.pos += 1
                result2: object = arr
                return result2
            raise self._error("Expecting ',' delimiter")

    def _finish_object(self, pairs: list[tuple[str, object | None]]) -> object | None:
        pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None = self.opts.object_pairs_hook
        if pairs_hook is not None:
            return pairs_hook(pairs)
        d: dict[str, object | None] = {}
        n: int = len(pairs)
        i: int = 0
        while i < n:
            pair: tuple[str, object | None] = pairs[i]
            d[pair[0]] = pair[1]
            i += 1
        obj_hook: Callable[[dict[str, object | None]], object | None] | None = self.opts.object_hook
        if obj_hook is not None:
            return obj_hook(d)
        result: object = d
        return result

    def _parse_object(self) -> object | None:
        self.pos += 1  # '{'
        pairs: list[tuple[str, object | None]] = []
        self._skip_ws()
        if self.pos < len(self.text) and self.text[self.pos] == "}":
            self.pos += 1
            return self._finish_object(pairs)
        while True:
            self._skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != '"':
                raise self._error("Expecting property name enclosed in double quotes")
            key: str = self._parse_string()
            self._skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != ":":
                raise self._error("Expecting ':' delimiter")
            self.pos += 1
            value: object | None = self.parse_value()
            pairs.append((key, value))
            self._skip_ws()
            if self.pos >= len(self.text):
                raise self._error("Expecting ',' delimiter")
            c: str = self.text[self.pos]
            if c == ",":
                self.pos += 1
                continue
            if c == "}":
                self.pos += 1
                return self._finish_object(pairs)
            raise self._error("Expecting ',' delimiter")

    def parse_value(self) -> object | None:
        self._skip_ws()
        if self.pos >= len(self.text):
            raise self._error("Expecting value")
        c: str = self.text[self.pos]
        if c == "{":
            return self._parse_object()
        if c == "[":
            return self._parse_array()
        if c == '"':
            s: object = self._parse_string()
            return s
        if c == "t":
            if self._try_consume("true"):
                b1: object = True
                return b1
            raise self._error("Expecting value")
        if c == "f":
            if self._try_consume("false"):
                b2: object = False
                return b2
            raise self._error("Expecting value")
        if c == "n":
            if self._try_consume("null"):
                return None
            raise self._error("Expecting value")
        if c == "N":
            if self._try_consume("NaN"):
                return self._constant("NaN")
            raise self._error("Expecting value")
        if c == "I":
            if self._try_consume("Infinity"):
                return self._constant("Infinity")
            raise self._error("Expecting value")
        if c == "-":
            if self._try_consume("-Infinity"):
                return self._constant("-Infinity")
            return self._parse_number()
        if c.isdigit():
            return self._parse_number()
        raise self._error("Expecting value")


def loads(
    s: str,
    *,
    decoder_cls: Callable[[], JSONDecoder] | None = None,
    object_hook: Callable[[dict[str, object | None]], object | None] | None = None,
    parse_float: Callable[[str], object | None] | None = None,
    parse_int: Callable[[str], object | None] | None = None,
    parse_constant: Callable[[str], object | None] | None = None,
    object_pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None = None,
) -> object | None:
    """Deserialize *s* (JSON text) to `None`/`bool`/`int`/`float`/`str`/
    `list[object | None]`/`dict[str, object | None]`, boxed as `object`.

    Raises `JSONDecodeError` on malformed input. See the module docstring
    for the (narrow, documented) set of deviations from CPython's real
    `loads` -- including why this parameter is `decoder_cls`, not
    CPython's own `cls` (`cls` is a NatPy-reserved identifier, always
    bound to the enclosing classmethod's implicit first parameter).
    """
    if decoder_cls is not None:
        decoder: JSONDecoder = decoder_cls()
        return decoder.decode(s)
    opts: _DecodeOptions = _DecodeOptions(object_hook, parse_float, parse_int, parse_constant, object_pairs_hook)
    parser: _Parser = _Parser(s, opts)
    value: object | None = parser.parse_value()
    parser._skip_ws()
    if parser.pos != len(s):
        raise parser._error("Extra data")
    return value


def load(
    fp: io.StringIO,
    *,
    decoder_cls: Callable[[], JSONDecoder] | None = None,
    object_hook: Callable[[dict[str, object | None]], object | None] | None = None,
    parse_float: Callable[[str], object | None] | None = None,
    parse_int: Callable[[str], object | None] | None = None,
    parse_constant: Callable[[str], object | None] | None = None,
    object_pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None = None,
) -> object | None:
    """Deserialize the entire remaining content of stream *fp* (an
    `io.StringIO` -- see the module docstring's "real streams" section)
    as JSON, the same way `loads()` deserializes an in-memory `str`. Every
    other parameter is forwarded to `loads()` unchanged, including the
    `decoder_cls`-not-`cls` deviation `loads()`'s own docstring documents.
    """
    return loads(
        fp.read(),
        decoder_cls=decoder_cls,
        object_hook=object_hook,
        parse_float=parse_float,
        parse_int=parse_int,
        parse_constant=parse_constant,
        object_pairs_hook=object_pairs_hook,
    )
