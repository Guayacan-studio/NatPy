#!/usr/bin/env python3
"""The export model of the code natpy emits (shared-libraries.md §3a).

Emits one module covering every declaration shape twice with `-c`: with `--lib-name exportlib` and without. Checks
that the library's header defines `NATPY_API_exportlib` and marks each declaration its .cpp defines -- module init,
free functions, overloads, an lru_cache implementation, module variables, methods, `__init__`, a value type's and an
enum's methods, dataclass default getters, class descriptors -- and none of a generic class's members; that the
singletons a header defines go through the process registry (a generic class's descriptor, a hoisted mutable default
in a generic body) or, for a generic class without properties, the runtime's `natpy_generic_class_of`; that module storage is private to the .cpp; and that the two headers differ only by the macro, so
a program's headers carry none.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, toolchain_flag

API = "NATPY_API_exportlib "

MODULE = '''from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import Final, overload

from natpy import value_type

names: list[str] = ["a"]


def plain(x: int) -> int:
    return x + 1


@lru_cache
def memo(x: int) -> int:
    return x * 2


@overload
def pick(x: int) -> int: ...
@overload
def pick(x: str) -> str: ...
def pick(x: int | str) -> int | str:
    return x


def with_default(items: list[int] = []) -> int:
    return len(items)


class Shape:
    LIMIT: Final[int] = 3
    sides: int

    def __init__(self, sides: int) -> None:
        self.sides = sides

    def area(self) -> float:
        return 0.0

    @staticmethod
    def make() -> Shape:
        return Shape(0)


@value_type
class Point:
    x: int
    y: int

    def norm(self) -> int:
        return self.x + self.y


class Color(Enum):
    RED = 1

    def code(self) -> int:
        return 7


@dataclass
class Config:
    name: str = "x"
    tags: list[str] = field(default_factory=list)


@dataclass
class Tagged[T]:
    item: T
    label: str = "x" + "y"


class Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def get(self, fallback: list[T] = []) -> T:
        return self.item


class Shelf[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    @property
    def top(self) -> T:
        return self.item


def __main__() -> int:
    return 0
'''

# (what, regex over the library header) -- each must match.
MARKED = [
    ("module init", r"NATPY_API_exportlib void __natpy_init_module__\(\);"),
    ("module variable", r"extern NATPY_API_exportlib [^;\n]*& names;"),
    ("free function", r"NATPY_API_exportlib int64_t plain\("),
    ("lru_cache implementation", r"NATPY_API_exportlib int64_t memo__natpy_lru_impl\("),
    ("first overload", r"NATPY_API_exportlib int64_t pick\("),
    ("second overload", r"NATPY_API_exportlib [^;\n]*str[^;\n]* pick\("),
    ("function with a hoisted default", r"NATPY_API_exportlib int64_t with_default\("),
    ("once-evaluated default cell", r"NATPY_API_exportlib [^;\n]*& __natpy_default_12with_default_5items\(\);"),
    ("__init__", r"NATPY_API_exportlib void __init__\(int64_t sides\)(?: noexcept)?;"),
    ("method", r"NATPY_API_exportlib (?:virtual )?double area\(\)"),
    ("static method", r"NATPY_API_exportlib static [^;\n]* make\(\)(?: noexcept)?;"),
    ("value-type method", r"NATPY_API_exportlib int64_t norm\(\) const(?: noexcept)?;"),
    ("enum method", r"NATPY_API_exportlib int64_t code\(\) const(?: noexcept)?;"),
    ("dataclass default getter", r"NATPY_API_exportlib static [^;\n]* __natpy_default_name\(\);"),
    ("descriptor constructor", r"NATPY_API_exportlib type_npy7\(\);"),
    ("descriptor accessor", r"NATPY_API_exportlib static NatPy::rt::Ref<type_npy7> s__class__\(\);"),
    ("key function of a class", r"(?m)^    NATPY_API_exportlib void __natpy_key_function__\(\) override;$"),
    ("key function of a descriptor", r"(?m)^        NATPY_API_exportlib void __natpy_key_function__\(\) override;$"),
    ("generic dataclass default through the registry",
     r"__natpy_default_label\(\) \{ struct __natpy_tag \{ static constexpr uint64_t natpy_registry_key\(\) \{ return [^;]+; \} \}; "
     r"return NatPy::rt::natpy_process_static<__natpy_tag, "),
    ("class constant, an immutable value, stays inline", r"static inline const int64_t LIMIT = 3;"),
    ("generic descriptor through the registry",
     r"s__class__\(\) \{ return NatPy::rt::natpy_process_static<type_npy7, NatPy::rt::Ref<type_npy7>>"),
    ("erased generic descriptor through the runtime",
     r"s__class__\(\) \{ return NatPy::rt::natpy_generic_class_of\(NatPy::rt::natpy_type_info<[^>]*Box<T>>\(\), "),
    ("hoisted default in a generic method through the registry",
     r"static [^;\n]*& Box_get_fallback_default = NatPy::rt::natpy_process_static<Box_get_fallback_default__natpy_tag"),
]


def emit(args, src: Path, out: Path, library: bool) -> tuple[str, str]:
    command = [args.natpy, str(src), "--main", "exportmod", "-c", "--out-dir", str(out), *toolchain_flag(args)]
    if library:
        command += ["--lib-name", "exportlib"]
    print("running: " + " ".join(command))
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        raise SystemExit("FAIL: natpy could not emit the module")
    module = out / "exportmod"
    return ((module / "__init__.h").read_text(encoding="utf-8"), (module / "__init__.cpp").read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "export_macros")
    args = parser.parse_args()
    work = reset_workdir(Path(args.workdir).resolve())
    src = work / "src"
    src.mkdir()
    (src / "exportmod.py").write_text(MODULE, encoding="utf-8")
    lib_header, lib_source = emit(args, src, work / "lib", library=True)
    exe_header, _ = emit(args, src, work / "exe", library=False)

    failures = []
    if "#define NATPY_API_exportlib NATPY_DSO_EXPORT" not in lib_header:
        failures.append("the library header does not define NATPY_API_exportlib")
    for what, pattern in MARKED:
        if not re.search(pattern, lib_header):
            failures.append(f"{what}: no match for {pattern}")
    generic = lib_header[lib_header.index("class Box :"):]
    generic = generic[:generic.index("\n};")]
    if API in generic:
        failures.append("a generic class member is marked, though the header defines it")
    if "__natpy_key_function__" in generic:
        failures.append("a generic class with one key-function base overrides the key function (needs_key_function_override)")
    if "__natpy_storage_" in lib_header or not re.search(r"alignas\([^)]*\) static unsigned char __natpy_storage_names",
                                                         lib_source):
        failures.append("module storage is not private to the .cpp")
    if "NATPY_API_" in exe_header:
        failures.append("a program's header carries an export macro")
    stripped = re.sub(r"#if !defined\(NATPY_API_exportlib\)\n(?:.*\n)*?#endif\n#endif\n", "", lib_header, count=1)

    def without_line_numbers(text: str) -> str:
        # The prologue shifts the header's own line numbers, which its #line resets name.
        return re.sub(r'#line \d+ "exportmod/__init__.h"', '#line N "exportmod/__init__.h"', text)

    if without_line_numbers(stripped.replace(API, "")) != without_line_numbers(exe_header):
        failures.append("the library and program headers differ by more than the export macro")

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: export macros mark the {len(MARKED)} out-of-line declaration shapes, header singletons go through the "
          "registry, and only the macro distinguishes a library's header")
    return 0


if __name__ == "__main__":
    sys.exit(main())
