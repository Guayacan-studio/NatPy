# natpy-test: kind=case expect=run
# summary: identifiers that spell a reserved C++ keyword (`default`, `new`,
#   `template`, `this`, `explicit`, `virtual`) or an object-like C standard
#   library macro (`errno`, `SEEK_SET`) are legal Python names and must
#   round-trip through codegen unchanged at the Python level -- the emitted
#   C++ spelling gets a deterministic `_npy7` suffix (cpp_safe_identifier,
#   src/codegen/type_mapping.cpp), applied symmetrically at every
#   declaration and reference: module variable, class field, method
#   parameter, and local. Also covers a field/parameter/local named `type`,
#   which stays spelled `type` (not a keyword) and no longer collides with
#   the per-class nested type-descriptor (now emitted as `type_npy7`).
#   Also covers an `enum.StrEnum`/`Enum` member literally named `default`
#   (plus `new`/`delete`) -- emit_enum_struct (emit_header.cpp) emits both
#   the `enum class Value { ... }` enumerator and the nested `type`
#   singleton's per-member `const <Class> <member>;` field from the raw
#   Python member name; both must route through cpp_safe_identifier, and
#   emit_source.cpp's class-level enum-member read (`Color.default`) must
#   use the same escaped spelling to match the declaration.
# exercises: docs/04-compiler-internals/known-gaps.md (former gaps 6 and 7)

from __future__ import annotations

from enum import Enum, StrEnum, auto

from test_registry import ITestRegistry

# Module-level variables whose names are object-like C macros
# (`<cerrno>` / `<cstdio>`, both reachable in every generated TU).
errno: int = 13
SEEK_SET: int = 2


# A field/parameter/local literally named `type` also round-trips. `type`
# is not a C++ keyword, so the reserved-identifier mangler leaves it spelled
# `type`; the potential clash was with the per-class nested type-descriptor
# struct, which codegen now emits as `type_npy7` (src/codegen/emit_header.cpp),
# so a user `type` member no longer collides. `HasType` below writes/reads a
# `type` field, takes a `type` parameter, uses a `type` local, and is still
# introspectable via `type(x)` / `x.__class__` / `isinstance`.
class HasType:
    type: int

    def __init__(self, type: int) -> None:
        self.type = type

    def bumped(self, type: int) -> int:
        # `type` parameter + `type` local, both shadowing the builtin.
        type = type + self.type
        return type


class Reserved:
    # Every field name here is a C++ keyword.
    default: int
    new: str
    template: int
    this: str

    def __init__(self) -> None:
        self.default = 1
        self.new = "n"
        self.template = 2
        self.this = "t"

    def bump(self) -> None:
        # self.<keyword> read + write.
        self.default = self.default + 10
        self.template = self.template + 20

    def joined(self) -> str:
        return self.new + self.this


def probe(explicit: int) -> int:
    # `explicit` is a C++ keyword used as a parameter; `virtual` is a C++
    # keyword used as a local. Both are read after being written.
    virtual: int = explicit * 2
    virtual = virtual + 1
    return virtual


def read_module_macros() -> int:
    return errno + SEEK_SET


# An enum member literally named `default` (a C++ keyword, but an ordinary
# Python identifier -- `class`/`import`/etc. are Python keywords too and
# could never appear here as a bare member name). `new`/`delete` cover two
# more common C++ keyword collisions on the same enum.
class KeywordStrEnum(StrEnum):
    default = auto()
    new = auto()
    delete = auto()


# A plain (non-str) `Enum` with the same member name, covering the
# `enum class Value { default, ... }` enumerator path independent of the
# StrEnum-specific string-construction/conversion machinery above.
class KeywordEnum(Enum):
    default = 1
    new = 2


def test_enum_keyword_members() -> None:
    assert KeywordStrEnum.default == 'default'
    assert KeywordStrEnum.default.name == 'default'
    assert KeywordStrEnum.default.value == 'default'
    assert KeywordStrEnum.new == 'new'
    assert KeywordStrEnum.delete == 'delete'
    e: KeywordStrEnum = KeywordStrEnum.default
    assert e.value == 'default'
    assert e == KeywordStrEnum.default
    assert e != KeywordStrEnum.new
    members = KeywordStrEnum.__members__
    assert len(members) == 3
    assert members['default'] == KeywordStrEnum.default
    assert members['new'] == KeywordStrEnum.new
    assert repr(KeywordStrEnum.default) == "<KeywordStrEnum.default: 'default'>"


def test_plain_enum_keyword_member() -> None:
    assert KeywordEnum.default.value == 1
    assert KeywordEnum.default.name == 'default'
    assert KeywordEnum.new.value == 2
    m: KeywordEnum = KeywordEnum.default
    assert m == KeywordEnum.default
    assert m != KeywordEnum.new


def test_module_macro_vars() -> None:
    assert errno == 13
    assert SEEK_SET == 2
    assert read_module_macros() == 15


def test_keyword_fields_roundtrip() -> None:
    r: Reserved = Reserved()
    assert r.default == 1
    assert r.new == "n"
    assert r.template == 2
    assert r.this == "t"
    r.default = 5
    r.this = "z"
    assert r.default == 5
    assert r.joined() == "nz"


def test_keyword_field_mutation_method() -> None:
    r: Reserved = Reserved()
    r.bump()
    assert r.default == 11
    assert r.template == 22


def test_keyword_param_and_local() -> None:
    assert probe(3) == 7
    assert probe(0) == 1


def test_type_member_roundtrip() -> None:
    h: HasType = HasType(5)
    assert h.type == 5
    h.type = 8
    assert h.type == 8
    assert h.bumped(2) == 10


def test_type_descriptor_still_works() -> None:
    # The `type` member does not shadow the nested type-descriptor: `type(x)`,
    # `x.__class__`, and `isinstance` all still resolve `HasType` itself.
    h: HasType = HasType(1)
    assert isinstance(h, HasType)
    assert type(h) == HasType
    assert h.__class__ == HasType
    assert type(h).__name__ == 'HasType'
    assert type(h) == type(HasType(2))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_macro_vars, test_module_macro_vars.__name__)
    registry.add_test_method(test_keyword_fields_roundtrip, test_keyword_fields_roundtrip.__name__)
    registry.add_test_method(test_keyword_field_mutation_method, test_keyword_field_mutation_method.__name__)
    registry.add_test_method(test_keyword_param_and_local, test_keyword_param_and_local.__name__)
    registry.add_test_method(test_type_member_roundtrip, test_type_member_roundtrip.__name__)
    registry.add_test_method(test_type_descriptor_still_works, test_type_descriptor_still_works.__name__)
    registry.add_test_method(test_enum_keyword_members, test_enum_keyword_members.__name__)
    registry.add_test_method(test_plain_enum_keyword_member, test_plain_enum_keyword_member.__name__)
