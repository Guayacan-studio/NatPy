# natpy-test: kind=case expect=run
# summary: json.dumps/loads over real object (dict/list/str/int/float/bool/None), matching CPython's actual call shape and output byte-for-byte
# exercises: runtime/python/natpy_stdlib/json.py -- the module was rewritten from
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


def failure(doc: str) -> str:
    """The error of a malformed document, "" for a valid one."""
    try:
        json.loads(doc)
    except json.JSONDecodeError as e:
        assert str(e) == e.msg + ": line " + str(e.lineno) + " column " + str(e.colno) + " (char " + str(e.pos) + ")"
        return e.msg + " " + str(e.lineno) + ":" + str(e.colno) + ":" + str(e.pos)
    return ""


# ---- the message and position of every error, as the C scanner reports them ----

def test_error_messages() -> None:
    assert failure("") == "Expecting value 1:1:0"
    assert failure(" \n ") == "Expecting value 2:2:3"
    assert failure("\ufeff1") == "Unexpected UTF-8 BOM (decode using utf-8-sig) 1:1:0"
    assert failure("[1,]") == "Illegal trailing comma before end of array 1:3:2"
    assert failure("[1,,2]") == "Expecting value 1:4:3"
    assert failure("[1 2]") == "Expecting ',' delimiter 1:4:3"
    assert failure("[1") == "Expecting ',' delimiter 1:3:2"
    assert failure("[") == "Expecting value 1:2:1"
    assert failure('{"a":1,}') == "Illegal trailing comma before end of object 1:7:6"
    assert failure('{"a":1,\n') == "Expecting property name enclosed in double quotes 2:1:8"
    assert failure("{a:1}") == "Expecting property name enclosed in double quotes 1:2:1"
    assert failure('{"a" 1}') == "Expecting ':' delimiter 1:6:5"
    assert failure('{"a":}') == "Expecting value 1:6:5"
    assert failure('{"a":1 "b"}') == "Expecting ',' delimiter 1:8:7"
    assert failure("1 x") == "Extra data 1:3:2"
    assert failure("nul") == "Expecting value 1:1:0"
    assert failure("truex") == "Extra data 1:5:4"


def test_number_errors() -> None:
    for doc in ["-", "+1", ".5", "-Inf", "\u0663"]:
        assert failure(doc) == "Expecting value 1:1:0"
    for doc in ["1.", "1e", "1e+", "01", "1.e5", "1\u0663"]:
        assert failure(doc) == "Extra data 1:2:1"
    assert failure("-01") == "Extra data 1:3:2"


def test_string_errors() -> None:
    assert failure('["abc') == "Unterminated string starting at 1:2:1"
    assert failure('["abc\\') == "Unterminated string starting at 1:2:1"
    assert failure('"a\nb"') == "Invalid control character at 1:3:2"
    assert failure('"\x1f"') == "Invalid control character at 1:2:1"
    assert failure('"a\\xb"') == "Invalid \\escape 1:3:2"
    for doc in ['"\\u12"', '"\\u12g4"', '"\\u 123"', '"\\u+123"', '"\\u']:
        assert failure(doc) == "Invalid \\uXXXX escape 1:3:2"
    # CPython before 3.14.11 may still blame the complete escape that ends the text.
    assert failure('"\\u1234') in ["Unterminated string starting at 1:1:0", "Invalid \\uXXXX escape 1:3:2"]
    assert failure('"\\ud800\\uzzzz"') == "Invalid \\uXXXX escape 1:9:8"
    assert failure('"' + "a" * 40 + '\\n' + "b" * 40 + "\x01") == "Invalid control character at 1:84:83"


def test_error_positions_count_characters() -> None:
    assert failure('["\u00e9\u20ac\U0001f600",\n"\\q"]') == "Invalid \\escape 2:2:9"
    assert failure('{"\u00f1": "\u4e2d",\r\n "\u00f1\u00f1" 1}') == "Expecting ':' delimiter 2:7:18"
    assert failure('"' + "\u00f1" * 700 + '\n"') == "Invalid control character at 1:702:701"
    assert failure("[" + '"\u00f1",\n' * 500 + "x]") == "Expecting value 501:1:2501"


# ---- strings ----

def test_strings_round_trip() -> None:
    alphabet = "ab\"\\/\b\f\n\r\t\x00\x1f\x7f\u0080\u00f1\u07ff\u0800\u2028\uffff\U00010000\U0010ffff"
    for start in range(len(alphabet)):
        for n in [1, 2, 7, 8, 9, 40, 200]:
            s = (alphabet[start:] + "plain text " + alphabet[:start]) * (n // 20 + 1)
            s = s[:n]
            for ascii_only in [True, False]:
                back = json.loads(json.dumps(s, ensure_ascii=ascii_only))
                assert isinstance(back, str) and back == s and len(back) == n


def test_escapes_written() -> None:
    assert json.dumps("\x00\x1f\x7f/\u0080") == '"\\u0000\\u001f\\u007f/\\u0080"'
    assert json.dumps("\x00\x1f\x7f/\u0080", ensure_ascii=False) == '"\\u0000\\u001f\x7f/\u0080"'
    assert json.dumps("\U0001f600\uabcd") == '"\\ud83d\\ude00\\uabcd"'
    plain = "x" * 100
    assert json.dumps(plain + "\n" + plain) == '"' + plain + "\\n" + plain + '"'
    items: list[object | None] = ["\u4e2d", 1]
    record: dict[str, object | None] = {"\u00f1": items}
    mixed = json.dumps(record, ensure_ascii=False)
    assert mixed == '{"\u00f1": ["\u4e2d", 1]}' and len(mixed) == 15


def test_surrogates() -> None:
    lone = json.loads('"\\ud800x\\udc00\\ud83d\\ud83d\\ude00"')
    assert isinstance(lone, str) and len(lone) == 5
    assert [ord(c) for c in lone][0] == 0xD800 and ord(lone[2]) == 0xDC00 and ord(lone[4]) == 0x1F600
    assert json.dumps(lone) == '"\\ud800x\\udc00\\ud83d\\ud83d\\ude00"'


# ---- numbers ----

def int_of(doc: str) -> int:
    v = json.loads(doc)
    assert isinstance(v, int)
    return v


def float_of(doc: str) -> float:
    v = json.loads(doc)
    assert isinstance(v, float)
    return v


def test_numbers() -> None:
    assert int_of("9223372036854775807") == (1 << 63) - 1 and int_of("-9223372036854775808") == -(1 << 63)
    assert int_of("999999999999999999") == 999999999999999999 and int_of("-0") == 0
    assert repr(float_of("-0.0")) == "-0.0" and repr(float_of("-0e5")) == "-0.0"
    assert float_of("1E2") == 100.0 and float_of("1e+2") == 100.0 and float_of("25e-1") == 2.5
    assert repr(float_of("1E400")) == "inf" and float_of("1e-400") == 0.0
    assert float_of("0e99999999999999999999") == 0.0 and repr(float_of("-1e99999999999999999999")) == "-inf"
    for text in ["0.1", "3.14159", "8.5e-07", "1e+22", "1e+23", "5e-324", "1.7976931348623157e+308",
                 "9007199254740993.0", "0.30000000000000004", "123456.789012345678", "2.2250738585072014e-308"]:
        assert float_of(text) == float(text) and float_of("-" + text) == -float(text)
    # Mantissas over 2**53 with every scale from -1 to -18: exact quotients and rounded ones.
    for digits in ["900719925474099300", "999999999999999999", "123456789012345678", "500000000000000000", "288230376151711744"]:
        for places in range(1, 19):
            text = "0." + digits if places == 18 else digits[:18 - places] + "." + digits[18 - places:]
            assert float_of(text) == float(text), text
    floats: list[object | None] = [1e16, 1e-7, 100.0, -0.0]
    assert json.dumps(floats) == "[1e+16, 1e-07, 100.0, -0.0]"


# ---- containers ----

def test_objects() -> None:
    d = json.loads('{"a": 1, "b": 2, "a": 3}')
    assert json.dumps(d, sort_keys=True) == '{"a": 3, "b": 2}'
    keys = ["\U0001f600", "\uffff", "b", "", "\u00f1", "ab", "a"]
    many: dict[str, object | None] = {}
    for i in range(len(keys)):
        many[keys[i]] = i
    ordered = ", ".join([json.dumps(k) + ": " + str(keys.index(k)) for k in sorted(keys)])
    assert json.dumps(many, sort_keys=True) == "{" + ordered + "}"
    long_key = "k" * 100
    twice = json.loads('[{"' + long_key + '": 1}, {"' + long_key + '": 2}]')
    assert json.dumps(twice) == '[{"' + long_key + '": 1}, {"' + long_key + '": 2}]'


def test_empty_containers_and_indent() -> None:
    no_items: list[object | None] = []
    no_keys: dict[str, object | None] = {}
    v: list[object | None] = [no_items, no_keys, 1]
    assert json.dumps(v, indent="  ") == "[\n  [],\n  {},\n  1\n]"
    assert json.dumps(v, indent="") == "[\n[],\n{},\n1\n]"
    assert json.dumps(v, indent="\u00f1", ensure_ascii=False) == "[\n\u00f1[],\n\u00f1{},\n\u00f11\n]"
    two: list[object | None] = [1, 2]
    assert json.dumps(two, separators=("\u20ac", ":")) == "[1\u20ac2]"


def test_nesting() -> None:
    depth = 400
    text = "[" * depth + "]" * depth
    v = json.loads(text)
    assert json.dumps(v) == text
    wide = '{"a": ' * 100 + "null" + "}" * 100
    assert json.dumps(json.loads(wide)) == wide


def test_circular_at_any_depth() -> None:
    for depth in [0, 1, 31, 32, 33, 100]:
        inner: list[object | None] = [1]
        outer: list[object | None] = inner
        for _ in range(depth):
            outer = [outer, 2]
        shared: list[object | None] = [outer, outer]
        assert len(json.dumps(shared)) > 0  # the same list twice is no cycle
        inner.append(outer)
        message = ""
        try:
            json.dumps(outer)
        except ValueError as e:
            message = str(e)
        assert message == "Circular reference detected"


def grow(o: object) -> object:
    GROWING.append(7)
    return "grown"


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


GROWING: list[object | None] = []


def test_default_may_change_the_list() -> None:
    GROWING.append(Opaque())
    assert json.dumps(GROWING, default=grow) == '["grown", 7]'


def test_nan_is_refused() -> None:
    values = [float("nan"), float("inf"), float("-inf")]
    for i in range(3):
        message = ""
        try:
            json.dumps(values[i], allow_nan=False)
        except ValueError as e:
            message = str(e)
        assert message == "Out of range float values are not JSON compliant: " + ["nan", "inf", "-inf"][i]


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
    registry.add_test_method(test_error_messages, test_error_messages.__name__)
    registry.add_test_method(test_number_errors, test_number_errors.__name__)
    registry.add_test_method(test_string_errors, test_string_errors.__name__)
    registry.add_test_method(test_error_positions_count_characters, test_error_positions_count_characters.__name__)
    registry.add_test_method(test_strings_round_trip, test_strings_round_trip.__name__)
    registry.add_test_method(test_escapes_written, test_escapes_written.__name__)
    registry.add_test_method(test_surrogates, test_surrogates.__name__)
    registry.add_test_method(test_numbers, test_numbers.__name__)
    registry.add_test_method(test_objects, test_objects.__name__)
    registry.add_test_method(test_empty_containers_and_indent, test_empty_containers_and_indent.__name__)
    registry.add_test_method(test_nesting, test_nesting.__name__)
    registry.add_test_method(test_circular_at_any_depth, test_circular_at_any_depth.__name__)
    registry.add_test_method(test_default_may_change_the_list, test_default_may_change_the_list.__name__)
    registry.add_test_method(test_nan_is_refused, test_nan_is_refused.__name__)
