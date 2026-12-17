# natpy-test: kind=case expect=run
# summary: regression coverage for 5 real compiler bugs fixed together (list-reassignment typing, list[T] MutableSequence methods, deferred annotation-only declarations, typed Slice expressions, chained comparisons)
# exercises: 04-compiler-internals/known-gaps.md's formerly-tracked gaps (now removed from that doc since they're fixed here)

from __future__ import annotations
from test_registry import ITestRegistry


# ---- list[T] reassigned to a bare `[]` literal keeps its declared T ----

def _scan_words(n: int) -> list[str]:
    chars: list[str] = []
    result: list[str] = []
    i: int = 0
    while i < n:
        chars = []  # reassignment, not a fresh declaration -- must stay list[str]
        chars.append("x")
        chars.append(str(i))
        result.append("".join(chars))
        i += 1
    return result


def test_list_reassign_keeps_declared_type() -> None:
    assert _scan_words(3) == ["x0", "x1", "x2"]
    assert len(_scan_words(0)) == 0


# ---- list[T] MutableSequence methods ----

def test_list_mutable_sequence_methods() -> None:
    items: list[int] = [3, 1, 2]
    items.append(9)
    assert items == [3, 1, 2, 9]
    assert items.pop() == 9
    assert items == [3, 1, 2]
    assert items.pop(0) == 3
    assert items == [1, 2]
    items.insert(1, 99)
    assert items == [1, 99, 2]
    items.insert(-100, -1)
    assert items == [-1, 1, 99, 2]
    items.insert(100, 1000)
    assert items == [-1, 1, 99, 2, 1000]
    items.extend([7, 8])
    assert items == [-1, 1, 99, 2, 1000, 7, 8]
    items.remove(99)
    assert items == [-1, 1, 2, 1000, 7, 8]
    items.__delitem__(0)
    assert items == [1, 2, 1000, 7, 8]
    items.reverse()
    assert items == [8, 7, 1000, 2, 1]
    items.clear()
    assert len(items) == 0
    items += [1, 2, 3]  # dispatches to list[T].__iadd__ (known-gaps.md's
                         # formerly-tracked "augmented assignment never
                         # dispatches to a class's own in-place dunder" gap)
    assert items == [1, 2, 3]

    raised_pop_empty: bool = False
    empty: list[int] = []
    try:
        empty.pop()
    except IndexError:
        raised_pop_empty = True
    assert raised_pop_empty

    raised_remove_missing: bool = False
    try:
        items.remove(999)
    except ValueError:
        raised_remove_missing = True
    assert raised_remove_missing


# ---- annotation-only local declaration (no initializer) ----

def _unpack_pair() -> tuple[str, int]:
    value: str
    count: int
    value, count = ("x", 1)
    return (value, count)


def _seek_like(pos: int, whence: int, cur: int, buf_len: int) -> int:
    # Mirrors io.py's BytesIO.seek shape: declared bare, then assigned on
    # exactly one of several `if`/`elif` branches -- the declaration must
    # stay correctly scoped across the whole function, not be confined to
    # whichever branch happens to assign it first.
    new_pos: int
    if whence == 0:
        new_pos = pos
    elif whence == 1:
        new_pos = cur + pos
    else:
        new_pos = buf_len + pos
    return new_pos


def test_annotation_only_declaration() -> None:
    assert _unpack_pair() == ("x", 1)
    assert _seek_like(5, 0, 100, 100) == 5
    assert _seek_like(5, 1, 100, 100) == 105
    assert _seek_like(-5, 2, 100, 100) == 95


# ---- Slice with attribute/expression bounds ----

class _Parser:
    text: str
    pos: int

    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def literal(self, lit: str) -> bool:
        n: int = len(lit)
        if self.text[self.pos:self.pos + n] == lit:
            self.pos += n
            return True
        return False


def test_slice_with_attribute_bounds() -> None:
    p: _Parser = _Parser("hello world")
    assert p.literal("hello")
    assert p.pos == 5
    assert p.literal(" ")
    assert p.literal("world")
    assert p.pos == 11

    s: str = "abcdefgh"
    assert s[2:5] == "cde"
    assert s[:3] == "abc"
    assert s[3:] == "defgh"
    assert s[::2] == "aceg"
    assert s[-3:] == "fgh"


# ---- Chained comparisons ----

def test_chained_comparisons() -> None:
    v: int = 70000
    assert not (0 <= v < 256)
    assert (1 < 2 < 3 < 4)
    assert not (1 < 2 < 3 < 0)
    assert (5 <= 5 <= 5)

    calls: list[int] = []

    def side(n: int) -> int:
        calls.append(n)
        return n

    # Short-circuits after the second comparison fails -- side(99) must
    # never be called, matching CPython's own chained-comparison semantics.
    result: bool = side(1) < side(2) < side(0) < side(99)
    assert not result
    assert calls == [1, 2, 0]



# ---- list[object | None] literal elements weren't boxed ----
# Found while rewriting pickle.py to a real object-based API (mirroring
# json.py's own rewrite): a list *literal* (`[a, b, c]`, as opposed to a
# sequence of `.append()` calls) only boxed its elements when the
# declared element type's C++ spelling was exactly the non-nullable
# `Ref<object>` (emit_source.cpp's emit_literal_element, keyed off a
# literal string compare) -- `list[object | None]`'s `NullableRef<object>`
# spelling was never recognized as "this slot is object-typed", so mixed-
# type literal elements (bool/int/str/None together) failed to compile
# with "no viable conversion from 'bool'/'long long' to
# 'NullableRef<object>'". Fixed by also recognizing the nullable spelling.

def test_list_literal_nullable_object_elements() -> None:
    values: list[object | None] = [None, True, False, 1, 3.5, "hi"]
    assert len(values) == 6
    assert values[0] is None
    assert values[3] is not None


# ---- nullable-element container subscript lost nullability for `is None` ----
# Found in the same pass as the list-literal boxing fix above: a generic
# container instantiated with a nullable element type (`list[object |
# None]`/`dict[str, object | None]`) reported its `__getitem__` result as
# non-nullable when checked *directly* with `is None` -- checker.cpp's
# `type_from_id` built a fresh `object`/`int`/`float`/`bool`/`str`
# `ResolvedType` for each of those bare names without ever copying the
# *caller's* `id.nullable` flag onto it (each `make_*` helper defaults
# `nullable` to `false` on the brand-new `TypeId` it constructs), so a
# nested nullable generic argument (`list[T]`'s `T` substituted with
# `object | None`) lost its nullability the moment `type_of_subscript`
# resolved it via `type_from_id(base_type->id.args[0])`. `lst[0] is None`
# would constant-fold straight to the literal `False`, never touching
# `lst[0]` at all.

def test_list_subscript_is_none_direct() -> None:
    lst: list[object | None] = []
    lst.append(None)
    lst.append(1)
    assert lst[0] is None
    assert lst[1] is not None


def test_dict_subscript_is_none_direct() -> None:
    d: dict[str, object | None] = {}
    d["a"] = None
    d["b"] = 1
    assert d["a"] is None
    assert d["b"] is not None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_reassign_keeps_declared_type, test_list_reassign_keeps_declared_type.__name__)
    registry.add_test_method(test_list_mutable_sequence_methods, test_list_mutable_sequence_methods.__name__)
    registry.add_test_method(test_annotation_only_declaration, test_annotation_only_declaration.__name__)
    registry.add_test_method(test_slice_with_attribute_bounds, test_slice_with_attribute_bounds.__name__)
    registry.add_test_method(test_chained_comparisons, test_chained_comparisons.__name__)
    registry.add_test_method(test_list_literal_nullable_object_elements, test_list_literal_nullable_object_elements.__name__)
    registry.add_test_method(test_list_subscript_is_none_direct, test_list_subscript_is_none_direct.__name__)
    registry.add_test_method(test_dict_subscript_is_none_direct, test_dict_subscript_is_none_direct.__name__)
