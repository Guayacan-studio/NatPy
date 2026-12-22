# natpy-test: kind=case expect=run
# summary: json.dumps/loads over real object (dict/list/str/int/float/bool/None), matching CPython's actual call shape and output byte-for-byte
# exercises: 05-stdlib/modules.md's `json` row -- the module was rewritten from
#   a NatPy-only JSONValue tagged-union API to CPython's real object-based
#   dumps/loads signature; see json.py's own module docstring for the (now
#   narrow) set of remaining deviations this fixture works around.

from __future__ import annotations
from typing import cast
import io
import json
from test_registry import ITestRegistry


# ---- primitives ----

def test_dumps_primitives() -> None:
    assert json.dumps(None) == "null"
    assert json.dumps(True) == "true"
    assert json.dumps(False) == "false"
    assert json.dumps(42) == "42"
    assert json.dumps(-7) == "-7"
    assert json.dumps(3.5) == "3.5"
    assert json.dumps("hi") == '"hi"'


def test_loads_primitives() -> None:
    n: object | None = json.loads("null")
    assert n is None

    t: object | None = json.loads("true")
    assert t is not None
    assert isinstance(cast(object, t), bool)
    assert cast(bool, t) == True

    f: object | None = json.loads(" false ")
    assert f is not None
    assert cast(bool, cast(object, f)) == False

    i: object | None = json.loads("123")
    assert i is not None
    iv: object = cast(object, i)
    assert isinstance(iv, int)
    assert cast(int, iv) == 123

    neg: object | None = json.loads("-45")
    assert neg is not None
    assert cast(int, cast(object, neg)) == -45

    fl: object | None = json.loads("1.5e2")
    assert fl is not None
    flv: object = cast(object, fl)
    assert isinstance(flv, float)
    assert cast(float, flv) == 150.0

    s: object | None = json.loads('"hello"')
    assert s is not None
    sv: object = cast(object, s)
    assert isinstance(sv, str)
    assert cast(str, sv) == "hello"


# ---- nested containers ----

# Every `loads()`-result inspection below verifies structure by re-`dumps`-
# ing the loaded value and comparing text, never by downcasting the loaded
# `object`/`object | None` into a parametrized generic container type
# (`cast`/`isinstance` against `list[object | None]`/`dict[str, object |
# None]`/etc). That downcast form is real and correct in NatPy itself
# (verified separately, `json.py`'s own `_encode_into`/`isinstance`
# dispatch uses exactly this) -- but this *fixture* also runs, unmodified,
# under `tests/harness/run_tests.py`'s CPython oracle, which monkeypatches
# `typing.cast` into a genuine `isinstance`-checked cast to match NatPy's
# own checked-cast semantics (`oracle_run`'s own comment) -- and a
# parametrized generic is never a legal `isinstance()`/`cast()` second
# argument in real Python (`TypeError: isinstance() argument 2 cannot be a
# parameterized generic`), regardless of the monkeypatch. Re-serializing
# instead of downcasting needs no such call at all, on either engine.

def test_nested_array() -> None:
    lst: list[object | None] = []
    lst.append(1)
    lst.append(2)
    inner: list[object | None] = []
    inner.append("a")
    inner.append(True)
    lst.append(inner)
    obj: object = lst
    text: str = json.dumps(obj)
    assert text == '[1, 2, ["a", true]]'

    parsed: object | None = json.loads(text)
    assert json.dumps(parsed) == text


def test_nested_object() -> None:
    d: dict[str, object | None] = {}
    d["name"] = "Amy"
    d["age"] = 30
    obj: object = d
    text: str = json.dumps(obj, sort_keys=True)
    assert text == '{"age": 30, "name": "Amy"}'

    parsed: object | None = json.loads(text)
    assert json.dumps(parsed, sort_keys=True) == text


# ---- formatting: indent / separators / sort_keys ----

def test_indent_and_separators() -> None:
    d: dict[str, object | None] = {}
    d["a"] = 1
    obj: object = d
    assert json.dumps(obj, indent="  ") == '{\n  "a": 1\n}'

    lst: list[object | None] = []
    lst.append(1)
    lst.append(2)
    obj2: object = lst
    assert json.dumps(obj2, separators=(",", ":")) == "[1,2]"


def test_sort_keys_multi() -> None:
    d: dict[str, object | None] = {}
    d["c"] = 3
    d["a"] = 1
    d["b"] = 2
    obj: object = d
    assert json.dumps(obj, sort_keys=True) == '{"a": 1, "b": 2, "c": 3}'


# ---- string escapes ----

def test_string_escapes_dumps() -> None:
    assert json.dumps("a\"b") == '"a\\"b"'
    assert json.dumps("a\\b") == '"a\\\\b"'
    assert json.dumps("line1\nline2") == '"line1\\nline2"'
    assert json.dumps("tab\there") == '"tab\\there"'
    assert json.dumps("\x01") == '"\\u0001"'


def test_ensure_ascii() -> None:
    assert json.dumps("café") == '"caf\\u00e9"'
    assert json.dumps("café", ensure_ascii=False) == '"café"'


def test_string_escapes_loads() -> None:
    v1: object | None = json.loads('"a\\"b"')
    assert v1 is not None
    assert cast(str, cast(object, v1)) == 'a"b'

    v2: object | None = json.loads('"line1\\nline2"')
    assert v2 is not None
    assert cast(str, cast(object, v2)) == "line1\nline2"

    v3: object | None = json.loads('"\\u0041\\u0042"')
    assert v3 is not None
    assert cast(str, cast(object, v3)) == "AB"


# ---- allow_nan ----

def test_allow_nan() -> None:
    pos_inf: float = float("inf")
    neg_inf: float = float("-inf")
    assert json.dumps(pos_inf) == "Infinity"
    assert json.dumps(neg_inf) == "-Infinity"

    raised: bool = False
    try:
        json.dumps(pos_inf, allow_nan=False)
    except ValueError:
        raised = True
    assert raised


# ---- default= callback ----

class _NotEncodable:
    pass


def test_default_callback() -> None:
    def fallback(o: object) -> object:
        return "fallback"

    obj: object = _NotEncodable()
    assert json.dumps(obj, default=fallback) == '"fallback"'


# ---- hooks: parse_int / parse_float / parse_constant ----

def test_parse_int_float_hooks() -> None:
    def as_marker_int(token: str) -> object | None:
        marker: object = "int:" + token
        return marker

    def as_marker_float(token: str) -> object | None:
        marker: object = "float:" + token
        return marker

    r1: object | None = json.loads("42", parse_int=as_marker_int)
    assert r1 is not None
    assert cast(str, cast(object, r1)) == "int:42"

    r2: object | None = json.loads("3.5", parse_float=as_marker_float)
    assert r2 is not None
    assert cast(str, cast(object, r2)) == "float:3.5"


def test_parse_constant_hook() -> None:
    def as_marker(token: str) -> object | None:
        marker: object = "const:" + token
        return marker

    r1: object | None = json.loads("NaN", parse_constant=as_marker)
    assert r1 is not None
    assert cast(str, cast(object, r1)) == "const:NaN"

    r2: object | None = json.loads("Infinity", parse_constant=as_marker)
    assert r2 is not None
    assert cast(str, cast(object, r2)) == "const:Infinity"


# ---- object_hook / object_pairs_hook ----

def test_object_hook() -> None:
    def counter_hook(d: dict[str, object | None]) -> object | None:
        marker: object = len(d)
        return marker

    r: object | None = json.loads('{"a": 1, "b": 2, "c": 3}', object_hook=counter_hook)
    assert r is not None
    assert cast(int, cast(object, r)) == 3


def test_object_pairs_hook() -> None:
    def keys_in_order(pairs: list[tuple[str, object | None]]) -> object | None:
        keys: list[object | None] = []
        for pair in pairs:
            key_obj: object = pair[0]
            keys.append(key_obj)
        result: object = keys
        return result

    r: object | None = json.loads('{"z": 1, "a": 2, "m": 3}', object_pairs_hook=keys_in_order)
    assert r is not None
    # Verify order (and content) by re-serializing rather than downcasting
    # `r` into `list[object | None]` -- see test_nested_array's comment.
    assert json.dumps(r) == '["z", "a", "m"]'


# ---- circular reference detection ----

def test_check_circular() -> None:
    d: dict[str, object | None] = {}
    self_ref: object = d
    d["self"] = self_ref
    obj: object = d
    raised: bool = False
    try:
        json.dumps(obj)
    except ValueError:
        raised = True
    assert raised


# ---- malformed input raises JSONDecodeError ----

def test_malformed_raises() -> None:
    raised_empty: bool = False
    try:
        json.loads("")
    except json.JSONDecodeError:
        raised_empty = True
    assert raised_empty

    raised_bad_literal: bool = False
    try:
        json.loads("nul")
    except json.JSONDecodeError:
        raised_bad_literal = True
    assert raised_bad_literal

    raised_trailing: bool = False
    try:
        json.loads("123abc")
    except json.JSONDecodeError:
        raised_trailing = True
    assert raised_trailing

    raised_unterminated_string: bool = False
    try:
        json.loads('"abc')
    except json.JSONDecodeError:
        raised_unterminated_string = True
    assert raised_unterminated_string

    raised_bad_array: bool = False
    try:
        json.loads("[1, 2,")
    except json.JSONDecodeError:
        raised_bad_array = True
    assert raised_bad_array

    raised_bad_object: bool = False
    try:
        json.loads('{"a":}')
    except json.JSONDecodeError:
        raised_bad_object = True
    assert raised_bad_object

    # JSONDecodeError is a real ValueError subclass.
    caught_as_value_error: bool = False
    try:
        json.loads("nope")
    except ValueError:
        caught_as_value_error = True
    assert caught_as_value_error


def test_decode_error_position() -> None:
    raised: bool = False
    try:
        json.loads('{"a": 1,\n  "b": }')
    except json.JSONDecodeError as err:
        raised = True
        assert err.pos > 0
        assert err.lineno == 2
    assert raised


# ---- dump / load (real streams, not just dumps/loads's in-memory str) ----

def test_dump_load_stream() -> None:
    d: dict[str, object | None] = {}
    d["a"] = 1
    d["b"] = "x"
    obj: object = d
    buf: io.StringIO = io.StringIO()
    json.dump(obj, buf, sort_keys=True)
    assert buf.getvalue() == '{"a": 1, "b": "x"}'

    buf.seek(0)
    loaded: object | None = json.load(buf)
    assert json.dumps(loaded, sort_keys=True) == '{"a": 1, "b": "x"}'


def test_dump_load_stream_kwargs_forwarded() -> None:
    lst: list[object | None] = []
    lst.append(1)
    lst.append(2)
    obj: object = lst
    buf: io.StringIO = io.StringIO()
    json.dump(obj, buf, separators=(",", ":"))
    assert buf.getvalue() == "[1,2]"

    def as_marker_int(token: str) -> object | None:
        marker: object = "int:" + token
        return marker

    buf2: io.StringIO = io.StringIO("42")
    r: object | None = json.load(buf2, parse_int=as_marker_int)
    assert r is not None
    assert cast(str, cast(object, r)) == "int:42"


def test_dump_appends_to_existing_stream_position() -> None:
    # dump() writes at fp's current position, same as any other
    # io.StringIO.write() call -- it doesn't rewind or truncate.
    buf: io.StringIO = io.StringIO("prefix:")
    buf.seek(7)
    obj: object = 5
    json.dump(obj, buf)
    assert buf.getvalue() == "prefix:5"


class Opaque:
    pass


def test_not_serializable_names_the_type() -> None:
    message = ""
    data: dict[str, object | None] = {"a": Opaque()}
    try:
        json.dumps(data)
    except TypeError as e:
        message = str(e)
    assert message == "Object of type Opaque is not JSON serializable"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dumps_primitives, test_dumps_primitives.__name__)
    registry.add_test_method(test_loads_primitives, test_loads_primitives.__name__)
    registry.add_test_method(test_nested_array, test_nested_array.__name__)
    registry.add_test_method(test_nested_object, test_nested_object.__name__)
    registry.add_test_method(test_indent_and_separators, test_indent_and_separators.__name__)
    registry.add_test_method(test_sort_keys_multi, test_sort_keys_multi.__name__)
    registry.add_test_method(test_string_escapes_dumps, test_string_escapes_dumps.__name__)
    registry.add_test_method(test_ensure_ascii, test_ensure_ascii.__name__)
    registry.add_test_method(test_string_escapes_loads, test_string_escapes_loads.__name__)
    registry.add_test_method(test_allow_nan, test_allow_nan.__name__)
    registry.add_test_method(test_default_callback, test_default_callback.__name__)
    registry.add_test_method(test_parse_int_float_hooks, test_parse_int_float_hooks.__name__)
    registry.add_test_method(test_parse_constant_hook, test_parse_constant_hook.__name__)
    registry.add_test_method(test_object_hook, test_object_hook.__name__)
    registry.add_test_method(test_object_pairs_hook, test_object_pairs_hook.__name__)
    registry.add_test_method(test_check_circular, test_check_circular.__name__)
    registry.add_test_method(test_malformed_raises, test_malformed_raises.__name__)
    registry.add_test_method(test_decode_error_position, test_decode_error_position.__name__)
    registry.add_test_method(test_dump_load_stream, test_dump_load_stream.__name__)
    registry.add_test_method(test_dump_load_stream_kwargs_forwarded, test_dump_load_stream_kwargs_forwarded.__name__)
    registry.add_test_method(test_dump_appends_to_existing_stream_position, test_dump_appends_to_existing_stream_position.__name__)
    registry.add_test_method(test_not_serializable_names_the_type, test_not_serializable_names_the_type.__name__)
