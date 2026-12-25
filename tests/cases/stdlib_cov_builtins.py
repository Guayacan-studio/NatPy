# natpy-test: kind=case expect=run
# summary: the builtin types at their edges -- the abstract interfaces reached through typed references and
#   `__index__`, repr of what contains itself, sets against themselves, zip(strict=True) of two to five iterables,
#   str.format's template errors, bytearray's own copy of every bytes method, and constructor errors
# exercises: 02-runtime-library/collections.md, 02-runtime-library/strings.md, 05-stdlib/builtins.md

from __future__ import annotations
import platform
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, MutableMapping, MutableSequence, Sequence
from typing import Callable, SupportsIndex
from test_registry import ITestRegistry


class _At(SupportsIndex):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except KeyError as e:
        return "KeyError: " + str(e)
    except IndexError as e:
        return "IndexError: " + str(e)
    except OSError as e:
        return type(e).__name__ + ": " + str(e)
    return "nothing"


def _reads[T](s: Sequence[T], at: _At) -> str:
    return f"{s[0]!r} {s[at]!r} {list(s[1:])!r} {len(s)} {s.index(s[1])} {s.count(s[1])} {list(reversed(s))!r}"


def test_sequences_through_the_interface() -> None:
    assert _reads([1, 2, 3], _At(-1)) == "1 3 [2, 3] 3 1 1 [3, 2, 1]"
    assert _reads("a\u00e9b", _At(1)) == "'a' '\u00e9' ['\u00e9', 'b'] 3 1 1 ['b', '\u00e9', 'a']"
    assert _reads(b"abc", _At(1)) == "97 98 [98, 99] 3 1 1 [99, 98, 97]"
    assert _reads(bytearray(b"abc"), _At(1)) == "97 98 [98, 99] 3 1 1 [99, 98, 97]"
    assert _reads(tuple([1, 2, 3]), _At(2)) == "1 3 [2, 3] 3 1 1 [3, 2, 1]"
    assert _reads(range(0, 9, 3), _At(2)) == "0 6 [3, 6] 3 1 1 [6, 3, 0]"
    r: Sequence[int] = range(0, 10, 2)
    assert list(r[3:0:-1]) == [6, 4, 2] and 4 in r and 5 not in r
    x: object = "4"
    assert x not in r


def test_mutation_through_the_interface() -> None:
    m: MutableSequence[int] = [1, 2, 3, 4, 5]
    m[_At(0)] = 10
    m[1:3] = [20, 30, 31]
    del m[_At(-1)]
    del m[0:1]
    m.insert(_At(-99), 7)
    m.insert(-1, 8)
    m.insert(99, 9)
    assert list(m) == [7, 20, 30, 31, 8, 4, 9] and 20 in m
    b: bytearray = bytearray(b"abcd")
    b[_At(1)] = 66
    del b[_At(0)]
    b.__setitem__(_At(0), 66)
    b.insert(_At(-9), 65)
    b.insert(-1, 33)
    assert b == b"ABc!d" and b.pop(_At(0)) == 65


def test_searches_that_fail() -> None:
    assert _error(lambda: [1].index(2)).startswith("ValueError") and _error(lambda: [1].index(1, 1)).startswith("ValueError")
    assert _error(lambda: tuple([1]).index(2)) == "ValueError: tuple.index(x): x not in tuple"
    r: Sequence[int] = range(3)
    assert _error(lambda: r.index(7)).startswith("ValueError") and r.index(2) == 2
    assert "abcabc".count("c", 0, 3) == 1 and "abc".count("", 5) == 0 and "abc".count("c", 2, 1) == 0
    assert not "abc".endswith(("x", "y")) and not "abc".startswith(("x", "y")) and "abc".endswith(("x", "c"))
    letters: Sequence[str] = "abc"
    number: object = 1
    assert "bc" in letters and _error(lambda: number in letters).startswith("TypeError: 'in <string>'")
    assert _error(lambda: "a".split("")) == "ValueError: empty separator"
    assert _error(lambda: b"a".split(b"")) == "ValueError: empty separator"
    assert _error(lambda: "a".rpartition("")) == "ValueError: empty separator"
    assert _error(lambda: b"a".partition(b"")) == _error(lambda: b"a".rpartition(b"")) == "ValueError: empty separator"


def test_str_methods_called_by_name() -> None:
    assert "a\u00e9".__add__("b") == "a\u00e9b" and "a".__lt__("b") and not "b".__lt__("a")
    assert "abc".rjust(2) == "abc" and "abc".ljust(3) == "abc" and "5".zfill(1) == "5"
    assert "a\rb\r\nc\n".splitlines() == ["a", "b", "c"] and "a\tb\rc\td".expandtabs(4) == "a   b\rc   d"
    it: Iterator[str] = iter("ab")
    back: Iterator[str] = reversed("ab")
    assert iter(it) is it and iter(back) is back
    assert repr(it).startswith("<") and repr(back).startswith("<")
    assert ascii("a\u00e9\u20ac\U0001f600") == "'a\\xe9\\u20ac\\U0001f600'" and ascii(None) == "None"


def test_exhausted_iterators_stay_exhausted() -> None:
    items: list[int] = [1]
    many: list[Iterator[int]] = [
        iter(items), reversed(items), iter({1}), iter({1: 2}), iter(tuple([1])), iter(range(1, 2)), iter(b"\x01"),
        reversed(tuple([1])),
    ]
    for it in many:
        assert iter(it) is it
        assert next(it, -1) == 1 and next(it, -1) == -1 and next(it, -1) == -1
    shrinking: list[int] = [1, 2, 3]
    back: Iterator[int] = reversed(shrinking)
    shrinking.clear()
    assert next(back, -1) == -1


def test_ranges_and_slices() -> None:
    assert repr(range(1, 5)) == "range(1, 5)" and repr(range(1, 5, 2)) == "range(1, 5, 2)"
    assert range(0, 3, 2) == range(0, 4, 2) and range(0, 3) != range(1, 4) and range(0, 9, 3) != range(0, 6, 2)
    assert 1 not in range(2, 5) and 5 not in range(2, 5) and 3 in range(5, 0, -2) and 2 not in range(5, 0, -2)
    assert 6 not in range(5, 0, -1) and 0 not in range(5, 0, -1)
    three: list[int] = [1, 9, 4]
    assert list(range(*three)) == [1, 5] and _slice(three) == slice(1, 9, 4)
    assert _error(lambda: slice(1).indices(-1)) == "ValueError: length should not be negative"


def _slice(parts: list[int]) -> slice:
    return slice(*parts)


def test_zip_strict() -> None:
    def short(n: int, at: int, size: int) -> str:
        parts: list[list[int]] = [[1, 2] for _ in range(n)]
        parts[at] = [1] * size
        a, b = parts[0], parts[1]
        try:
            if n == 2:
                return str(len(list(zip(a, b, strict=True))))
            if n == 3:
                return str(len(list(zip(a, b, parts[2], strict=True))))
            if n == 4:
                return str(len(list(zip(a, b, parts[2], parts[3], strict=True))))
            return str(len(list(zip(a, b, parts[2], parts[3], parts[4], strict=True))))
        except ValueError as e:
            return str(e)

    ranks: dict[int, str] = {1: "argument 1", 2: "arguments 1-2", 3: "arguments 1-3", 4: "arguments 1-4"}
    for n in range(2, 6):
        assert short(n, 0, 2) == "2" and short(n, 0, 1) == "zip() argument 2 is longer than argument 1"
        for at in range(1, n):
            assert short(n, at, 1) == f"zip() argument {at + 1} is shorter than {ranks[at]}"
            assert short(n, at, 3) == f"zip() argument {at + 1} is longer than {ranks[at]}"


def test_zip_stops_at_the_shortest() -> None:
    two: list[int] = [1, 2]
    one: list[str] = ["x"]
    assert list(zip(one)) == [("x",)]
    assert list(zip(two, one)) == [(1, "x")] and list(zip(one, two)) == [("x", 1)]
    assert [len(list(zip(one, two, two))), len(list(zip(two, one, two))), len(list(zip(two, two, one)))] == [1, 1, 1]
    assert [len(list(zip(one, two, two, two))), len(list(zip(two, one, two, two))), len(list(zip(two, two, one, two))),
            len(list(zip(two, two, two, one)))] == [1, 1, 1, 1]
    assert [len(list(zip(one, two, two, two, two))), len(list(zip(two, one, two, two, two))),
            len(list(zip(two, two, one, two, two))), len(list(zip(two, two, two, one, two))),
            len(list(zip(two, two, two, two, one)))] == [1, 1, 1, 1, 1]


def _format(template: str) -> str:
    try:
        return template.format(7, "b", name="n")
    except ValueError as e:
        return "ValueError: " + str(e)
    except IndexError as e:
        return "IndexError: " + str(e)
    except KeyError as e:
        return "KeyError: " + str(e)


def test_format_templates_at_run_time() -> None:
    texts: list[str] = [
        "{}-{}", "{1}{0}", "{name}", "{{}}", "{0!r}{1!r}{1!s}{1!a}", "{0:>{0}}|", "{0:{1}}", "{0:>3}{1:<3}|",
    ]
    assert [_format(t) for t in texts] == ["7-b", "b7", "n", "{}", "7'b'b'b'", "      7|", "111", "  7b  |"]
    bad: list[str] = [
        "}", "{", "a}b", "{0", "{0{", "{0[a", "{0!", "{0!r", "{0!rx}", "{0!x}", "{0:>3", "{0:{1}", "{}{0}", "{0}{}",
        "{}{}{}", "{5}", "{other}", "{0:{0:{0}}}",
    ]
    for t in bad:
        print(t, "->", _format(t))


def test_containers_that_hold_themselves() -> None:
    d: dict[str, object] = {}
    d["me"] = d
    o: OrderedDict[str, object] = OrderedDict()
    o["me"] = o
    assert repr(d) == "{'me': {...}}" and repr(o) == "OrderedDict({'me': ...})"


def test_ordered_dict() -> None:
    d: OrderedDict[str, int] = OrderedDict()
    assert _error(lambda: d.popitem()) == "KeyError: 'dictionary is empty'"
    for k, v in (("a", 1), ("b", 2), ("c", 3)):
        d[k] = v
    assert repr(d) == "OrderedDict({'a': 1, 'b': 2, 'c': 3})" and list(reversed(d)) == ["c", "b", "a"]
    other: OrderedDict[str, int] = OrderedDict()
    for k in ("c", "b", "a"):
        other[k] = d[k]
    assert d != other
    other.move_to_end("b")
    other.move_to_end("c")
    assert d == other and other.pop("a", 9) == 1 and other.pop("a", 9) == 9 and d != other
    d["a"] = 5
    assert d != OrderedDict([("a", 1), ("b", 2), ("c", 3)])
    assert _error(lambda: d.move_to_end("z")) == "KeyError: 'z'" and _error(lambda: _delete(d, "z")) == "KeyError: 'z'"
    m: Mapping[str, int] = d
    assert list(d.__reversed__()) == ["c", "b", "a"] and d.get("a") == 5 and d.get("q") is None
    values: Iterator[int] = iter({1: 2}.values())
    assert iter(values) is values
    assert m.get("a", 0) == 5 and m.get("z", 0) == 0 and "a" in m and "z" not in m


def _delete(m: MutableMapping[str, int], key: str) -> None:
    del m[key]


class _Lengths(Mapping[str, int]):
    """Knows more keys than it lists."""

    def __getitem__(self, key: str) -> int:
        known: dict[str, int] = {"a": 1, "ab": 2, "abc": 3}
        return known[key]

    def __iter__(self) -> Iterator[str]:
        return iter(["a"])

    def __len__(self) -> int:
        return 1


def test_mapping_mixins() -> None:
    m: Mapping[str, int] = _Lengths()
    number: object = 3
    assert "abc" in m and "" not in m and number not in m and m.get("ab") == 2 and m.get("", -1) == -1
    empty: dict[str, int] = {}
    assert _error(lambda: empty.popitem()) == "KeyError: 'popitem(): dictionary is empty'"
    assert {"a": 1} != {"b": 1} and {"a": 1} != {"a": 2} and {"a": 1} == {"a": 1}


def test_sets_against_themselves() -> None:
    s: set[int] = {1, 2}
    s -= s
    assert s == set()
    assert _error(lambda: s.pop()) == "KeyError: 'pop from an empty set'"
    s = {1, 2}
    s.symmetric_difference_update(s)
    assert len(s) == 0
    a: set[int] = {1, 2}
    assert not a < {1, 2} and a < {1, 2, 3} and not a < {1, 3, 4} and a <= {1, 2} and not a <= {1}
    assert not a > {1, 2} and a > {1} and not a > {3} and a >= {2} and not a >= {3}
    assert a != {1, 3} and a == {2, 1} and not a.issubset([1, 3]) and a.issubset([3, 2, 1])
    assert repr({1}) == "{1}" and sorted(repr({1, 2})[1:-1].split(", ")) == ["1", "2"]
    assert frozenset() == frozenset([]) and repr(frozenset([5])) == "frozenset({5})"
    assert frozenset(i for i in (1, 1, 2)) == frozenset({1, 2}) and frozenset(range(2)) == frozenset([0, 1])


def test_tuples_of_any_length() -> None:
    t: tuple[int, ...] = tuple([1, 2])
    assert t * 0 == tuple([0][1:]) and 2 * t == t + t and list(t * -1) == []
    assert t.__ge__(tuple([1, 1])) and t >= t and not t >= tuple([1, 3])
    refused: bool = False
    try:
        t * (1 << 60)
    except MemoryError:
        refused = True
    assert refused


def test_bytes_arguments() -> None:
    assert _error(lambda: bytes(encoding="utf-8")) == "TypeError: encoding without a string argument"
    assert _error(lambda: bytearray(errors="strict")) == "TypeError: errors without a string argument"
    assert b"b" in b"abc" and b"" in b"" and 97 in b"abc" and b"ac" not in b"abc"
    odd: object = "a"
    assert _error(lambda: odd in b"abc").startswith("TypeError: a bytes-like object is required")
    assert _error(lambda: b"a".count(odd)).startswith("TypeError: argument should be integer or bytes-like object")
    assert _error(lambda: b"abc".hex(b"::")) == "ValueError: sep must be length 1."
    assert _error(lambda: b"abc".hex("\u00e9")) == "ValueError: sep must be ASCII."
    assert _error(lambda: b"abc".hex("::")) == "ValueError: sep must be length 1."
    assert _error(lambda: b"abc".hex(b"\xff")) == "ValueError: sep must be ASCII."
    assert b"abcd".hex("-", 2) == "6162-6364" and b"abc".hex(b":", -2) == "6162:63"
    assert _error(lambda: b"a".center(5, b"xy")).startswith("TypeError")
    assert b"abc".removesuffix(b"bc") == b"a" and b"abc".removesuffix(b"x") == b"abc"
    assert b"aXbX".count(b"X") == 2 and b"abca".count(97) == 2 and b"abca".rfind(97) == 3


def test_bytearray_methods() -> None:
    b: bytearray = bytearray(b" Ab\tc ")
    assert b.upper() == b" AB\tC " and b.lower() == b" ab\tc " and b.capitalize() == b" ab\tc "
    assert b.swapcase() == b" aB\tC " and b.title() == b" Ab\tC " and b.expandtabs(4) == b" Ab c "
    assert b.strip() == b"Ab\tc" and b.lstrip() == b"Ab\tc " and b.rstrip() == b" Ab\tc"
    c: bytearray = bytearray(b"a,b,c")
    assert c.center(7) == b" a,b,c " and c.ljust(7, b".") == b"a,b,c.." and c.rjust(7, b".") == b"..a,b,c"
    assert c.removeprefix(b"a") == b",b,c" and c.removesuffix(b",c") == b"a,b" and c.zfill(6) == b"0a,b,c"
    assert c.split(b",", 1) == [b"a", b"b,c"] and c.rsplit(b",", 1) == [b"a,b", b"c"]
    head, comma, tail = c.partition(b",")
    assert head == b"a" and comma == b"," and tail == b"b,c"
    head, comma, tail = c.rpartition(b",")
    assert head == b"a,b" and comma == b"," and tail == b"c"
    assert bytearray(b"a\nb").splitlines() == [b"a", b"b"] and c.replace(b",", b"") == b"abc"
    assert c.translate(bytearray.maketrans(b"abc", b"xyz")) == b"x,y,z" and bytearray(b"-").join([c, c]) == b"a,b,c-a,b,c"
    assert 2 * bytearray(b"ab") == b"abab" and bytearray(b"ab") * 0 == b""
    c += b"!"
    assert c == b"a,b,c!" and isinstance(c.strip(), bytearray)
    c *= 0
    assert c == b""


def test_int_from_bytes_limits() -> None:
    top: int = 0x7FFFFFFFFFFFFFFF
    for n in (0, 1, -1, 255, -256, top, -top - 1):
        assert int.from_bytes(n.to_bytes(8, "big", signed=True), "big", signed=True) == n
        assert int.from_bytes(n.to_bytes(8, "little", signed=True), "little", signed=True) == n
    assert int.from_bytes(b"\x00\x00" + b"\x7f" * 7, "big") == 0x7f7f7f7f7f7f7f and int.from_bytes(b"", "big") == 0
    assert int.from_bytes(b"", "big", signed=True) == 0 and int.from_bytes(b"\xff" * 12, "big", signed=True) == -1


def test_os_errors_by_number() -> None:
    for number in (1, 2, 13, 17, 20, 21, 5):
        print(_raised(number))
    system: str = platform.system()
    timed_out: OSError = OSError(60 if system == "Darwin" else 110, "late")
    assert isinstance(timed_out, TimeoutError) or system == "Windows"
    bare: OSError = _os_error(None, "text")
    coded: OSError = OSError("a", "b")
    assert coded.strerror == "b" and _os_error(5, None).strerror is None
    assert str(timed_out).endswith("] late") and bare.errno is None and bare.strerror == "text"
    assert str(OSError("only")) == "only" and OSError("only").strerror is None


def _os_error(number: int | None, text: str | None) -> OSError:
    return OSError(number, text)


def _raised(number: int) -> str:
    return _error(lambda: _raise(OSError(number, "text", "file")))


def _raise(e: OSError) -> None:
    raise e


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sequences_through_the_interface, test_sequences_through_the_interface.__name__)
    registry.add_test_method(test_mutation_through_the_interface, test_mutation_through_the_interface.__name__)
    registry.add_test_method(test_searches_that_fail, test_searches_that_fail.__name__)
    registry.add_test_method(test_str_methods_called_by_name, test_str_methods_called_by_name.__name__)
    registry.add_test_method(test_exhausted_iterators_stay_exhausted, test_exhausted_iterators_stay_exhausted.__name__)
    registry.add_test_method(test_ranges_and_slices, test_ranges_and_slices.__name__)
    registry.add_test_method(test_zip_strict, test_zip_strict.__name__)
    registry.add_test_method(test_zip_stops_at_the_shortest, test_zip_stops_at_the_shortest.__name__)
    registry.add_test_method(test_format_templates_at_run_time, test_format_templates_at_run_time.__name__)
    registry.add_test_method(test_containers_that_hold_themselves, test_containers_that_hold_themselves.__name__)
    registry.add_test_method(test_ordered_dict, test_ordered_dict.__name__)
    registry.add_test_method(test_mapping_mixins, test_mapping_mixins.__name__)
    registry.add_test_method(test_sets_against_themselves, test_sets_against_themselves.__name__)
    registry.add_test_method(test_tuples_of_any_length, test_tuples_of_any_length.__name__)
    registry.add_test_method(test_bytes_arguments, test_bytes_arguments.__name__)
    registry.add_test_method(test_bytearray_methods, test_bytearray_methods.__name__)
    registry.add_test_method(test_int_from_bytes_limits, test_int_from_bytes_limits.__name__)
    registry.add_test_method(test_os_errors_by_number, test_os_errors_by_number.__name__)
