#!/usr/bin/env python3
"""natpy_ast_dump.py -- parse a Python source file and dump its AST as JSON.

This is the "out-of-process fallback" mechanism referenced by
docs/00-overview/architecture.md's "CPython 3.14 AST dependency" section:
NatPy does not vendor/build CPython's parser and AST implementation as a
static library (see the empirical investigation summarized in the Phase 1
report -- CPython's Parser/pegen.c and Python/ast.c build AST nodes as
PyObject*-based structures allocated through PyArena/obmalloc and require a
running interpreter, i.e. _PyThreadState_GET()/_PyInterpreterState_GET() and
Py_Initialize()-level state -- so "just the parser" is not actually
separable from the rest of the CPython object system).

Instead, NatPy shells out to a `python3` interpreter already present on the
host at compile time, using ONLY the stdlib `ast` module -- no CPython C
internals, no libpython linkage, no in-process interpreter loop. This script
is that subprocess entry point. Keep it dependency-free (stdlib only) and
free of any NatPy compiler logic: it is purely "source text in, AST-as-JSON
out."

Usage:
    python3 natpy_ast_dump.py <path-to-.py-file>

Output:
    A single JSON object on stdout describing the parsed module, in the
    shape:
        {"kind": "Module", "lineno": null, "col_offset": null, "fields": {
            "body": [ <node>, ... ],
            "type_ignores": []
        }}
    where each <node> recursively has the same {"kind", "lineno",
    "col_offset", "fields"} shape. AST node classes are serialized generically
    via ast.iter_fields()/_fields so this script does not need to be updated
    when new node types are added; it is a thin, generic serializer, not a
    hand-maintained per-node-type mapping.

Exit codes:
    0  success, JSON printed to stdout
    1  usage error (bad/missing argument)
    2  the input file could not be read
    3  the input file failed to parse (SyntaxError et al., or a rejected
       non-finite float literal -- see _find_non_finite_float_literal below);
       a JSON object describing the error is printed to stdout so callers
       can surface it
"""
from __future__ import annotations

import ast
import json
import math
import sys
import warnings


def _serialize(node: object) -> object:
    """Recursively turn an ast.AST node (or list/primitive) into plain JSON data."""
    if isinstance(node, ast.AST):
        fields = {}
        for field_name, value in ast.iter_fields(node):
            fields[field_name] = _serialize(value)
        return {
            "kind": type(node).__name__,
            "lineno": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
            "end_lineno": getattr(node, "end_lineno", None),
            "end_col_offset": getattr(node, "end_col_offset", None),
            "fields": fields,
        }
    if isinstance(node, list):
        return [_serialize(item) for item in node]
    # Primitives: str, int, float, complex, bool, None, bytes (base64-free --
    # bytes constants round-trip through a latin-1 decode, which is a 1:1
    # byte<->codepoint mapping, wrapped in a `{"__bytes__": ...}` marker
    # object so the consumer (ast.h's AstValue) can tell a `b"..."` literal
    # apart from an otherwise-identical `"..."` str literal -- both would
    # otherwise serialize to the same plain JSON string).
    if isinstance(node, bytes):
        return {"__bytes__": node.decode("latin-1")}
    # `...` (the Ellipsis singleton) is not natively JSON-serializable and
    # shows up as a Constant.value in idiomatic abstract-method-stub bodies
    # (`def f(self) -> int: ...`). Represent it as a distinguishable string
    # sentinel rather than crashing json.dump -- the consumer (ast.h's
    # AstValue) only has scalar variants, so a plain string is the simplest
    # representation that round-trips through the existing type system.
    if node is Ellipsis:
        return "Ellipsis"
    return node


def _find_non_finite_float_literal(tree: ast.Module) -> ast.Constant | None:
    """Find a source-level float literal token that overflows to +/-inf.

    `ast.parse` never constant-folds arithmetic (`1e300 * 1e300` stays a
    `BinOp` of two finite `Constant`s -- verified empirically, not just
    assumed), so a `Constant` whose `.value` is a non-finite `float` can only
    come from the literal *token* itself overflowing during parsing (e.g.
    `1e400`); a source-level `-1e400` is `UnaryOp(USub, Constant(inf))`, so
    the `Constant` here is always the positive value regardless of the
    written sign. NatPy deliberately rejects this at compile time (unlike
    CPython, where `1e400 == inf` silently) -- see
    docs/04-compiler-internals/known-gaps.md's entry on why: the CPython AST
    bridge serializes this tree to JSON, and a bare `Infinity`/`NaN` token
    (what Python's own `json.dump` would write for a non-finite float,
    non-standard JSON) is not something the C++ consumer's strict JSON
    parser accepts -- surfacing as a raw "malformed JSON" internal crash
    with no source line instead of a real diagnostic. Catching it here, at
    the one place a non-finite value can legitimately originate, turns that
    crash into an ordinary source-attributed compile error.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float) and not math.isfinite(node.value):
            return node
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: natpy_ast_dump.py <path-to-.py-file>\n")
        return 1

    path = argv[1]
    try:
        with open(path, "r", encoding="utf-8") as f:
            source = f.read()
    except OSError as exc:
        sys.stderr.write(f"natpy_ast_dump: could not read {path!r}: {exc}\n")
        return 2

    # The parser's SyntaxWarnings would reach stderr, which natpy reads together with the JSON.
    warnings.simplefilter("ignore")
    try:
        tree = ast.parse(source, filename=path)
        serialized = _serialize(tree)
    except (MemoryError, RecursionError, ValueError) as exc:
        text = str(exc)
        name = type(exc).__name__
        message = f"{name}: {text}" if text else name
        json.dump({"error": "SyntaxError", "message": message, "lineno": None, "col_offset": None}, sys.stdout)
        sys.stdout.write("\n")
        return 3
    except SyntaxError as exc:
        json.dump(
            {
                "error": "SyntaxError",
                "message": str(exc.msg),
                "lineno": exc.lineno,
                "col_offset": exc.offset,
            },
            sys.stdout,
        )
        sys.stdout.write("\n")
        return 3

    bad_literal = _find_non_finite_float_literal(tree)
    if bad_literal is not None:
        json.dump(
            {
                "error": "OverflowError",
                "message": (
                    "float literal overflows to inf, which is not "
                    "representable as a finite float; NatPy rejects a "
                    "non-finite float literal at compile time (unlike "
                    "CPython, where e.g. 1e400 == inf silently) -- "
                    'construct the value at runtime instead, e.g. '
                    'float("1e400")'
                ),
                "lineno": bad_literal.lineno,
                "col_offset": bad_literal.col_offset,
            },
            sys.stdout,
        )
        sys.stdout.write("\n")
        return 3

    json.dump(serialized, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
