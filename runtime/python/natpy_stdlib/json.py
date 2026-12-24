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
- **`loads` builds `dict[str, object | None]` and `list[object | None]`**;
  `dumps` takes containers of any element type, directly or held in another
  one (`_collect_items`), with CPython's rules for non-`str` keys and
  `skipkeys`.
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
  range raises `OverflowError`, unless a `parse_int` hook is given, in
  which case the hook receives the raw, unbounded token text and decides
  for itself.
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

## How it is built

Both directions work on UTF-8 bytes: `dumps` writes one growing buffer and
`loads` walks the text by byte offset, so neither allocates per character
or per fragment. Escaping, unescaping and number conversion are the
byte-level primitives of `natpy_rt/json_native.h`; the walk over the
values, the options, the hooks and the errors are here. A byte offset
becomes the character position CPython reports only when an error is
raised.
"""
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __noexcept__, unlikely
from typing import Callable, Final, cast
import io
import math

__cpp_include__("<natpy_rt/json_native.h>", cpp_only=False)

# Bytes the parser looks at; `_Parser._at` answers -1 past the end of the text.
_TAB: Final = 0x09
_NEWLINE: Final = 0x0A
_RETURN: Final = 0x0D
_SPACE: Final = 0x20
_QUOTE: Final = 0x22
_COMMA: Final = 0x2C
_MINUS: Final = 0x2D
_ZERO: Final = 0x30
_NINE: Final = 0x39
_COLON: Final = 0x3A
_UPPER_I: Final = 0x49
_UPPER_N: Final = 0x4E
_OPEN_BRACKET: Final = 0x5B
_CLOSE_BRACKET: Final = 0x5D
_LOWER_F: Final = 0x66
_LOWER_N: Final = 0x6E
_LOWER_T: Final = 0x74
_OPEN_BRACE: Final = 0x7B
_CLOSE_BRACE: Final = 0x7D

# Shared, as CPython's `True` and `False` are, so a parsed boolean allocates nothing.
_TRUE: object = True
_FALSE: object = False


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
    colno: int = pos + 1
    __emit_cpp__("""
    const std::string_view text = NatPy::rt::json_rt::first_points(doc->bytes(), pos);
    for (const char c : text) lineno += c == '\\n';
    const size_t line_start = text.rfind('\\n') + 1;  // 0 when there is none
    colno = static_cast<int64_t>(NatPy::rt::json_rt::count_points(text.substr(line_start))) + 1;
    """)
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

_SEQUENCE: Final = 1
_MAPPING: Final = 2


def _collect_items(v: object, items: list[object | None]) -> int:
    """Appends the items of the builtin container `v` to `items` (each key of a mapping, then its value); 0 when `v` is
    no container.
    """
    kind: int = 0
    __emit_cpp__("""
    using Items = NatPy::builtins::list<NatPy::rt::NullableRef<NatPy::rt::object>>;
    struct Collector : NatPy::rt::NatpyItemSink {
        Items* items;
        void natpy_put(int64_t v) override { items->append(NatPy::rt::natpy_box(v)); }
        void natpy_put(double v) override { items->append(NatPy::rt::natpy_box(v)); }
        void natpy_put(bool v) override { items->append(NatPy::rt::natpy_box(v)); }
        void natpy_put(const NatPy::rt::NullableRef<NatPy::rt::object>& v) override { items->append(v); }
        void natpy_put_tuple(void (*feed)(NatPy::rt::NatpyItemSink&, const void*), const void* tuple) override {
            auto inner = NatPy::rt::natpy_make_init<Items>();
            Collector to;
            to.items = inner.operator->();
            feed(to, tuple);
            auto held = NatPy::rt::natpy_make_init<NatPy::builtins::_VarTuple<NatPy::rt::NullableRef<NatPy::rt::object>>>();
            for (const auto& item : *inner) held->natpy_push(item);
            items->append(NatPy::rt::Ref<NatPy::rt::object>(held));
        }
    } collector;
    collector.items = &*items;
    kind = static_cast<int64_t>(v->natpy_dynamic_items(collector));
    """)
    return kind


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
    # The ids of the containers being written, outermost first, which stay alive as long as they are here; the ones
    # past `_LINEAR_DEPTH` are also in `deep`.
    seen: list[int]
    deep: set[int]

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
        self.deep = set()


class _Output:
    """The text being built, as UTF-8 bytes in one buffer, with the options every item needs."""

    item_sep: str
    key_sep: str
    indent: str | None
    ensure_ascii: bool

    __emit_cpp__("""
    public: NatPy::rt::json_rt::Buffer _buffer;
    public: size_t _continuation = 0;  // bytes that are not the first of their character

    // The helpers below take borrowed objects: an owned handle per item would cost a count or a root each.
    public: void write(const NatPy::builtins::str& s) {
        this->_buffer.put(s.bytes());
        this->_continuation += s.nbytes() - s.length();
    }
    public: void write_quoted(const NatPy::builtins::str& s) {
        this->_buffer.put_quoted(s.bytes(), this->ensure_ascii);
        if (!this->ensure_ascii) this->_continuation += s.nbytes() - s.length();
    }

    // Writes a value whose class is exactly one of the scalars, and says whether it did. What is left are the
    // containers, the enums, NaN and the infinities, and whatever needs a hook.
    public: bool write_scalar(NatPy::rt::object* v) {
        if (v == nullptr) {
            this->_buffer.put(std::string_view("null"));
            return true;
        }
        const uint64_t id = v->__natpy_ti__()->id;
        if (id == NatPy::rt::natpy_type_id_v<NatPy::builtins::str>) {
            this->write_quoted(*NatPy::rt::natpy_unchecked_cast<NatPy::builtins::str>(v));
        } else if (id == NatPy::rt::natpy_type_id_v<NatPy::rt::Boxed<int64_t>>) {
            this->_buffer.put(NatPy::rt::natpy_unchecked_cast<NatPy::rt::Boxed<int64_t>>(v)->value);
        } else if (id == NatPy::rt::natpy_type_id_v<NatPy::rt::Boxed<double>>) {
            const double x = NatPy::rt::natpy_unchecked_cast<NatPy::rt::Boxed<double>>(v)->value;
            if (!std::isfinite(x)) return false;
            this->_buffer.put(x);
        } else if (id == NatPy::rt::natpy_type_id_v<NatPy::rt::Boxed<bool>>) {
            const bool b = NatPy::rt::natpy_unchecked_cast<NatPy::rt::Boxed<bool>>(v)->value;
            this->_buffer.put(b ? std::string_view("true") : std::string_view("false"));
        } else {
            return false;
        }
        return true;
    }
    """)

    def __init__(self, item_sep: str, key_sep: str, indent: str | None, ensure_ascii: bool) -> None:
        self.item_sep = item_sep
        self.key_sep = key_sep
        self.indent = indent
        self.ensure_ascii = ensure_ascii

    def byte(self, c: int) -> None:
        __emit_cpp__("this->_buffer.put(static_cast<char>(c));")

    def text(self, s: str) -> None:
        __emit_cpp__("this->write(*s);")

    def null(self) -> None:
        __emit_cpp__("this->_buffer.put(std::string_view(\"null\"));")

    def boolean(self, b: bool) -> None:
        __emit_cpp__("this->_buffer.put(b ? std::string_view(\"true\") : std::string_view(\"false\"));")

    def integer(self, n: int) -> None:
        __emit_cpp__("this->_buffer.put(static_cast<int64_t>(n));")

    def finite(self, x: float) -> None:
        __emit_cpp__("this->_buffer.put(static_cast<double>(x));")

    def quoted(self, s: str) -> None:
        __emit_cpp__("this->write_quoted(*s);")

    def newline(self, depth: int) -> None:
        """A line break and the indentation of `depth` levels, when there is an `indent`."""
        __emit_cpp__("""
        if (!this->indent) return;
        this->_buffer.put('\\n');
        for (int64_t i = 0; i < depth; ++i) this->write(*this->indent.operator->());
        """)

    def separate(self, first: bool, depth: int) -> None:
        """What goes before an item."""
        __emit_cpp__("if (!first) this->write(*this->item_sep);")
        self.newline(depth)

    def finish(self) -> str:
        """The finished text; the buffer is empty afterwards."""
        __emit_cpp__("""
        std::string bytes = this->_buffer.take();
        const size_t points = bytes.size() - this->_continuation;
        return NatPy::rt::natpy_make_ref<NatPy::builtins::str>(NatPy::rt::StringStorage(std::move(bytes), points));
        """)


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
    out: _Output = _Output(opts.item_sep, opts.key_sep, opts.indent, ensure_ascii)
    _encode_into(obj, opts, out, 0)
    return out.finish()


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


def _encode_float(x: float, opts: _EncodeOptions, out: _Output) -> None:
    if math.isfinite(x):
        out.finite(x)
        return
    if not opts.allow_nan:
        raise ValueError("Out of range float values are not JSON compliant: " + repr(x))
    if math.isnan(x):
        out.text("NaN")
    else:
        out.text("Infinity" if x > 0.0 else "-Infinity")


# How many enclosing containers are compared one by one; the ones nested deeper are also looked up by identity, so
# that a deep document stays linear.
_LINEAR_DEPTH: Final = 32


def _enter(container: int, opts: _EncodeOptions) -> None:
    """Notes that the object with this id is being written."""
    if not opts.check_circular:
        return
    seen: list[int] = opts.seen
    depth: int = len(seen)
    i: int = 0
    while i < depth and i < _LINEAR_DEPTH:
        if seen[i] == container:
            raise ValueError("Circular reference detected")
        i += 1
    if depth >= _LINEAR_DEPTH:
        if container in opts.deep:
            raise ValueError("Circular reference detected")
        opts.deep.add(container)
    seen.append(container)


def _leave(container: int, opts: _EncodeOptions) -> None:
    if opts.check_circular:
        opts.seen.pop()
        if len(opts.seen) >= _LINEAR_DEPTH:
            opts.deep.discard(container)


def _encode_list(items: list[object | None], container: int, opts: _EncodeOptions, out: _Output, depth: int) -> None:
    """`container` is the id of the object the items are from."""
    out.byte(_OPEN_BRACKET)
    if len(items) > 0:
        _enter(container, opts)
        i: int = 0
        # The length is read every time: a `default` hook may change the list.
        while i < len(items):
            out.separate(i == 0, depth + 1)
            if not __emit_cpp__[bool]("out->write_scalar(items->natpy_cbegin()[i].operator->())"):
                _encode_into(items[i], opts, out, depth + 1)
            i += 1
        out.newline(depth)
        _leave(container, opts)
    out.byte(_CLOSE_BRACKET)


def _encode_dict(d: dict[str, object | None], opts: _EncodeOptions, out: _Output, depth: int) -> None:
    out.byte(_OPEN_BRACE)
    if len(d) > 0:
        _enter(id(d), opts)
        if opts.encoder is None and opts.default_fn is None:
            _encode_items(d, opts, out, depth + 1)
        else:
            # A `default` hook may change the dict: a list of the keys is walked instead.
            keys: list[str] = []
            for k in d:
                keys.append(k)
            if opts.sort_keys:
                keys.sort()
            first: bool = True
            for key in keys:
                out.separate(first, depth + 1)
                first = False
                out.quoted(key)
                out.text(opts.key_sep)
                _encode_into(d[key], opts, out, depth + 1)
        out.newline(depth)
        _leave(id(d), opts)
    out.byte(_CLOSE_BRACE)


def _encode_items(d: dict[str, object | None], opts: _EncodeOptions, out: _Output, depth: int) -> None:
    """The items of a dict that no user code can change meanwhile, straight from its table: a lookup per key would
    cost more than writing the item. UTF-8 bytes sort as the codepoints they encode.
    """
    __emit_cpp__("""
    bool first = true;
    const auto write_item = [&](const auto& entry) {
        out->separate(first, depth);
        first = false;
        out->write_quoted(*entry.first);
        out->write(*out->key_sep);
        if (!out->write_scalar(entry.second.operator->())) _encode_into(entry.second, opts, out, depth);
    };
    if (opts->sort_keys) {
        std::vector<const std::remove_reference_t<decltype(*d->begin())>*> entries;
        entries.reserve(d->len());
        for (const auto& entry : *d) entries.push_back(&entry);
        std::sort(entries.begin(), entries.end(),
                  [](const auto* a, const auto* b) { return a->first->bytes() < b->first->bytes(); });
        for (const auto* entry : entries) write_item(*entry);
    } else {
        for (const auto& entry : *d) write_item(entry);
    }
    """)


def _key_text(key: object | None, opts: _EncodeOptions) -> str | None:
    """The text of a dict key, or None for one `skipkeys` leaves out."""
    if key is None:
        return "null"
    k: object = key
    if isinstance(k, str):
        return k
    if isinstance(k, bool):
        return "true" if k else "false"
    if isinstance(k, int):
        return str(k)
    if isinstance(k, float):
        text: _Output = _Output("", "", None, True)
        _encode_float(k, opts, text)
        return text.finish()
    if opts.skipkeys:
        return None
    raise TypeError(f"keys must be str, int, float, bool or None, not {type(k).__name__}")


def _number_key(key: object | None) -> float:
    if key is not None:
        k: object = key
        if isinstance(k, bool):
            return 1.0 if k else 0.0
        if isinstance(k, int):
            return float(k)
        if isinstance(k, float):
            return k
    raise TypeError("'<' not supported between instances of the keys")


def _key_str(key: object | None) -> str:
    if key is not None and isinstance(key, str):
        return key
    raise TypeError("'<' not supported between instances of the keys")


def _encode_entries(items: list[object | None], container: int, opts: _EncodeOptions, out: _Output, depth: int) -> None:
    """The entries of a mapping, each key followed by its value in `items`."""
    out.byte(_OPEN_BRACE)
    if len(items) > 0:
        _enter(container, opts)
        order: list[int] = list(range(0, len(items), 2))
        if opts.sort_keys and len(order) > 1:
            head: object | None = items[0]
            if head is not None and isinstance(head, str):
                order.sort(key=lambda i: _key_str(items[i]))
            else:
                order.sort(key=lambda i: _number_key(items[i]))
        first: bool = True
        for i in order:
            key: str | None = _key_text(items[i], opts)
            if key is None:
                continue
            out.separate(first, depth + 1)
            first = False
            out.quoted(key)
            out.text(opts.key_sep)
            _encode_into(items[i + 1], opts, out, depth + 1)
        if not first:
            out.newline(depth)
        _leave(container, opts)
    out.byte(_CLOSE_BRACE)


def _encode_into(value: object | None, opts: _EncodeOptions, out: _Output, depth: int) -> None:
    if value is None:
        out.null()
        return
    v: object = value
    if isinstance(v, str):
        out.quoted(v)
        return
    if isinstance(v, bool):
        out.boolean(v)
        return
    if isinstance(v, int):
        out.integer(v)
        return
    if isinstance(v, float):
        _encode_float(v, opts, out)
        return
    if isinstance(v, list[object | None]):
        _encode_list(v, id(v), opts, out, depth)
        return
    if isinstance(v, dict[str, object | None]):
        _encode_dict(v, opts, out, depth)
        return
    # A container of any other element type: its items as objects.
    items: list[object | None] = []
    kind: int = _collect_items(v, items)
    if kind == _SEQUENCE:
        _encode_list(items, id(v), opts, out, depth)
        return
    if kind == _MAPPING:
        _encode_entries(items, id(v), opts, out, depth)
        return
    # Not a natively-encodable type -- consult the custom encoder's
    # default() (if `encoder_cls` was given) or the plain `default=`
    # callback, exactly like CPython's own fallback order.
    encoder_opt: JSONEncoder | None = opts.encoder
    default_opt: Callable[[object], object] | None = opts.default_fn
    replacement: object | None = None
    _enter(id(v), opts)
    if encoder_opt is not None:
        replacement = encoder_opt.default(v)
    elif default_opt is not None:
        replacement = default_opt(v)
    else:
        raise TypeError(f"Object of type {type(v).__name__} is not JSON serializable")
    _encode_into(replacement, opts, out, depth)
    _leave(id(v), opts)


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
    """Recursive-descent JSON parser over the bytes of `text`, with `pos` a byte offset kept as a plain mutable
    field (NatPy nested-closure capture is by-value-only and rejects mutate-after-capture,
    docs/03-semantics/control-flow.md, so an ordinary stateful class replaces the closure-over-an-index idiom
    CPython's own `Lib/json/decoder.py` uses). Accepts and rejects what CPython's C scanner does, with its messages
    and positions.
    """

    text: str
    pos: int
    opts: _DecodeOptions
    # Object keys seen lately, by hash: the records of a document repeat theirs, and share one `str` as in CPython.
    keys: list[str | None]
    # The size of the last object, a guess at the next one's.
    last_size: int

    __emit_cpp__("""
    public: std::string_view _bytes;  // of `text`, which this object keeps alive
    public: std::string_view _string;  // the contents of the string literal scanned last
    public: NatPy::rt::json_rt::Buffer _scratch;

    // A new leaf as the handle its container stores: every conversion on the way would make one more.
    template <typename T, typename... A>
    static NatPy::rt::NullableRef<NatPy::rt::object> _leaf(A&&... args) {
        return NatPy::rt::NullableRef<NatPy::rt::object>(NatPy::rt::natpy_make_ref<T>(std::forward<A>(args)...));
    }

    public: bool _starts(std::string_view word) const noexcept {
        return this->_bytes.substr(static_cast<size_t>(this->pos), word.size()) == word;
    }
    """)

    def __init__(self, text: str, opts: _DecodeOptions) -> None:
        self.text = text
        self.pos = 0
        self.opts = opts
        self.keys = []
        self.last_size = 0
        __emit_cpp__("this->_bytes = text->bytes();")

    def _error(self, msg: str, at: int) -> JSONDecodeError:
        point: int = __emit_cpp__[int](
            "static_cast<int64_t>(NatPy::rt::json_rt::count_points(this->_bytes.substr(0, static_cast<size_t>(at))))")
        return JSONDecodeError(msg, self.text, point)

    @__noexcept__
    def _at(self, i: int) -> int:
        return __emit_cpp__[int](
            "static_cast<size_t>(i) < this->_bytes.size() ? static_cast<unsigned char>(this->_bytes[static_cast<size_t>(i)]) : -1")

    def _slice(self, start: int, stop: int) -> str:
        """An ASCII token of the text."""
        return __emit_cpp__[str]("""NatPy::rt::natpy_make_ref<NatPy::builtins::str>(NatPy::rt::StringStorage(
            std::string(this->_bytes.substr(static_cast<size_t>(start), static_cast<size_t>(stop - start))),
            static_cast<size_t>(stop - start)))""")

    @__noexcept__
    def skip_ws(self) -> int:
        """Moves to the next byte that is not whitespace, and returns it."""
        i: int = self.pos
        c: int = self._at(i)
        while c == _SPACE or c == _NEWLINE or c == _RETURN or c == _TAB:
            i += 1
            c = self._at(i)
        self.pos = i
        return c

    def _scan_string(self) -> None:
        """Reads the string literal whose opening quote is at `pos` into `_string`, and moves past it."""
        start: int = self.pos
        self.pos += 1
        fault: int = __emit_cpp__[int](
            "static_cast<int64_t>(NatPy::rt::json_rt::scan_string(this->_bytes, this->pos, this->_string, this->_scratch))")
        if unlikely(fault != 0):
            if fault == 1:
                raise self._error("Unterminated string starting at", start)
            if fault == 2:
                raise self._error("Invalid control character at", self.pos)
            if fault == 3:
                raise self._error("Invalid \\escape", self.pos)
            raise self._error("Invalid \\uXXXX escape", self.pos)

    def _scanned(self) -> str:
        return __emit_cpp__[str]("""NatPy::rt::natpy_make_ref<NatPy::builtins::str>(NatPy::rt::StringStorage(
            std::string(this->_string), NatPy::rt::json_rt::count_points(this->_string)))""")

    def _parse_key(self) -> str:
        self._scan_string()
        if __emit_cpp__[bool]("this->_string.size() > 64"):
            return self._scanned()
        if len(self.keys) == 0:
            self.keys = [None] * 64
        slot: int = __emit_cpp__[int](
            "static_cast<int64_t>(NatPy::rt::natpy_hash_bytes(this->_string.data(), this->_string.size()) & 63)")
        known: str | None = self.keys[slot]
        if known is not None and __emit_cpp__[bool]("known->bytes() == this->_string"):
            return known
        key: str = self._scanned()
        self.keys[slot] = key
        return key

    def _constant(self, name: str) -> object | None:
        constant_hook: Callable[[str], object | None] | None = self.opts.parse_constant
        if constant_hook is not None:
            return constant_hook(name)
        if name == "NaN":
            return _nan_value()
        if name == "Infinity":
            return _pos_inf_value()
        return _neg_inf_value()

    def _parse_number(self) -> object | None:
        start: int = self.pos
        digits: int = 0
        is_float: bool = False
        __emit_cpp__("""
        const NatPy::rt::json_rt::Number number = NatPy::rt::json_rt::scan_number(this->_bytes, start);
        digits = number.digits;
        is_float = number.is_float;
        """)
        if digits == 0:
            raise self._error("Expecting value", start)
        __emit_cpp__("this->pos = number.end;")
        if is_float:
            float_hook: Callable[[str], object | None] | None = self.opts.parse_float
            if float_hook is not None:
                return float_hook(self._slice(start, self.pos))
            return __emit_cpp__[object | None]("_leaf<NatPy::rt::Boxed<double>>(number.real(this->_bytes, start))")
        int_hook: Callable[[str], object | None] | None = self.opts.parse_int
        if int_hook is not None:
            return int_hook(self._slice(start, self.pos))
        if __emit_cpp__[bool]("number.is_exact()"):
            return __emit_cpp__[object | None]("_leaf<NatPy::rt::Boxed<int64_t>>(number.integer())")
        return int(self._slice(start, self.pos))

    def _parse_array(self) -> object | None:
        self.pos += 1  # '['
        arr: list[object | None] = []
        if self.skip_ws() == _CLOSE_BRACKET:
            self.pos += 1
            return arr
        while True:
            arr.append(self.parse_value())
            c: int = self.skip_ws()
            if c == _CLOSE_BRACKET:
                self.pos += 1
                return arr
            if c != _COMMA:
                raise self._error("Expecting ',' delimiter", self.pos)
            comma: int = self.pos
            self.pos += 1
            if self.skip_ws() == _CLOSE_BRACKET:
                raise self._error("Illegal trailing comma before end of array", comma)

    def _parse_member_key(self) -> str:
        """A key and its colon, up to the value."""
        if self._at(self.pos) != _QUOTE:
            raise self._error("Expecting property name enclosed in double quotes", self.pos)
        key: str = self._parse_key()
        if self.skip_ws() != _COLON:
            raise self._error("Expecting ':' delimiter", self.pos)
        self.pos += 1
        self.skip_ws()
        return key

    def _more_members(self) -> bool:
        """After a member: moves to the next one's key, or past the closing brace."""
        c: int = self.skip_ws()
        if c == _CLOSE_BRACE:
            self.pos += 1
            return False
        if c != _COMMA:
            raise self._error("Expecting ',' delimiter", self.pos)
        comma: int = self.pos
        self.pos += 1
        if self.skip_ws() == _CLOSE_BRACE:
            raise self._error("Illegal trailing comma before end of object", comma)
        return True

    def _parse_object(self) -> object | None:
        self.pos += 1  # '{'
        more: bool = self.skip_ws() != _CLOSE_BRACE
        if not more:
            self.pos += 1
        pairs_hook: Callable[[list[tuple[str, object | None]]], object | None] | None = self.opts.object_pairs_hook
        if pairs_hook is not None:
            pairs: list[tuple[str, object | None]] = []
            while more:
                name: str = self._parse_member_key()
                pairs.append((name, self.parse_value()))
                more = self._more_members()
            return pairs_hook(pairs)
        d: dict[str, object | None] = {}
        if more:
            __emit_cpp__("d->natpy_reserve(static_cast<size_t>(std::min<int64_t>(this->last_size, 64)));")
        while more:
            key: str = self._parse_member_key()
            d[key] = self.parse_value()
            more = self._more_members()
        self.last_size = len(d)
        obj_hook: Callable[[dict[str, object | None]], object | None] | None = self.opts.object_hook
        if obj_hook is not None:
            return obj_hook(d)
        return d

    @__noexcept__
    def _word(self, length: int, matches: bool) -> bool:
        if matches:
            self.pos += length
        return matches

    def parse_value(self) -> object | None:
        """The value that starts at `pos`, where there is no whitespace left to skip."""
        c: int = self._at(self.pos)
        if c == _QUOTE:
            self._scan_string()
            return __emit_cpp__[object | None]("""_leaf<NatPy::builtins::str>(NatPy::rt::StringStorage(
                std::string(this->_string), NatPy::rt::json_rt::count_points(this->_string)))""")
        if c == _OPEN_BRACE:
            return self._parse_object()
        if c == _OPEN_BRACKET:
            return self._parse_array()
        if (c >= _ZERO and c <= _NINE) or c == _MINUS:
            if c == _MINUS and self._word(9, __emit_cpp__[bool]("this->_starts(\"-Infinity\")")):
                return self._constant("-Infinity")
            return self._parse_number()
        if c == _LOWER_T:
            if self._word(4, __emit_cpp__[bool]("this->_starts(\"true\")")):
                return _TRUE
        elif c == _LOWER_F:
            if self._word(5, __emit_cpp__[bool]("this->_starts(\"false\")")):
                return _FALSE
        elif c == _LOWER_N:
            if self._word(4, __emit_cpp__[bool]("this->_starts(\"null\")")):
                return None
        elif c == _UPPER_N:
            if self._word(3, __emit_cpp__[bool]("this->_starts(\"NaN\")")):
                return self._constant("NaN")
        elif c == _UPPER_I:
            if self._word(8, __emit_cpp__[bool]("this->_starts(\"Infinity\")")):
                return self._constant("Infinity")
        raise self._error("Expecting value", self.pos)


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
    if __emit_cpp__[bool]("s->bytes().starts_with(\"\\xEF\\xBB\\xBF\")"):
        raise JSONDecodeError("Unexpected UTF-8 BOM (decode using utf-8-sig)", s, 0)
    parser.skip_ws()
    value: object | None = parser.parse_value()
    if parser.skip_ws() != -1:
        raise parser._error("Extra data", parser.pos)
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
