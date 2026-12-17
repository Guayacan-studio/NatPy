# `typing.LiteralString` (PEP 675)

## Summary

`LiteralString` is a **compile-time-only** parameter-type marker, matching
mypy's own model: a value declared `LiteralString` is plain `str` at
runtime and inside the declaring function's own body -- there is no
distinct runtime representation, no new boxing, no codegen difference from
an ordinary `str`-typed parameter. The only thing `LiteralString` adds is a
**call-site check**: every argument bound to a `LiteralString`-typed
parameter must be an expression the compiler can prove is built entirely
from string literals.

## What counts as literal-string

Checked by `is_literal_string_expr` in `src/sema/checker.cpp`, purely from
the argument expression's own AST shape -- never from what a referenced
local variable was last assigned (see *Scope cut*, below):

- A string `Constant` (`"hello"`) -- literal.
- `+` concatenation of two literal-string operands (`"a" + "b"`, and
  transitively `"a" + "b" + c` when `c` is itself literal-string) --
  literal.
- An f-string (`JoinedStr`) whose every interpolation (`FormattedValue`) is
  itself literal-string (`f"a{'b'}c"`) -- literal. A non-literal
  interpolation (`f"hello {name}"` where `name` is a plain `str` variable)
  is **not** literal, even though the f-string's *type* is still `str`.
- Anything else -- a `Name` (a variable, however it was assigned), an
  `Attribute`, a `Subscript`, a `Call` (including one that returns `str`)
  -- is **not** literal-string. Literal-ness is a property of the
  argument expression's own *provenance*, not of its static type: a
  `str`-returning function's result is statically `str`, exactly like a
  literal, but is never literal-string.

`*` repetition (`"x" * 3`) is PEP 675-literal too, but is not recognized
today: `str` has no `__mul__`/`__rmul__` at all yet in NatPy's stdlib
(only `list` does, `natpy_stdlib/builtins.py`), so `"x" * 3` is already a
compile error before the `LiteralString` check would ever matter. Add an
`opkind == "Mult"` arm to `is_literal_string_expr` (mirroring the `Add`
arm, requiring one int-literal operand) the day `str` repetition itself is
implemented.

## Where it's implemented

- `src/sema/types.cpp`'s `resolve_name` -- a bare `LiteralString`
  annotation resolves to the exact same `ResolvedType` as `str` (module
  `"builtins"`, name `"str"`), with `ResolvedType::is_literal_string_param`
  set (`src/sema/types.h`). This is the *only* place `LiteralString`
  diverges from ordinary `str` -- everywhere else (codegen, the parameter's
  own body) sees plain `str`, no special case needed.
- `src/sema/checker.cpp`'s `type_and_bind_args` -- for each bound
  parameter whose `is_literal_string_param` is set, the *argument
  expression itself* (not its resolved type) is checked with
  `is_literal_string_expr`; a non-literal argument is a real compile
  error ("argument to LiteralString parameter '...' must be a string
  literal, ..."). A `*parts: LiteralString` parameter holds every collected
  argument to the same rule, and rejects a `*seq` spread outright: no value
  carries a LiteralString type, so a spread's elements cannot be proved
  literal.
- `runtime/python/natpy_stdlib/typing.py` -- `class LiteralString` exists
  now (previously absent entirely), purely so `from typing import
  LiteralString` resolves; its semantics come from the `sema/types.cpp`
  bare-name case above, matching every other compile-time marker
  (`Any`/`Final`/`Literal`/...) in that file. Re-exported from
  `typing_extensions.py` too.

## Scope cut: no dataflow-wide literal-ness lattice

This implementation checks only the **argument expression's own AST
shape** at each call site -- it does not track literal-ness through
reassignment, branch joins, or a `LiteralString`-typed local variable
carried across statements the way mypy's own PEP 675 support does. A
`LiteralString`-typed *local variable* is not specially recognized; only a
*parameter* declared `LiteralString`, and the expression bound to it at
each call, are checked.

This is a deliberate scope cut, not an oversight: the motivating caller
(a real game's `localization.py::translate(msg: LiteralString, ...)`) never
needs a `LiteralString`-typed local reassigned across control flow --
every real call site passes a literal expression directly at the call.
Extending this to a full dataflow lattice (matching mypy's complete PEP
675 implementation) is a larger, separate effort; revisit if a real
caller needs it.

## Tests

- `tests/cases/literal_string.py` (positive): a plain literal, string
  concatenation of literals, and an f-string of only literals all bind to
  a `LiteralString` parameter; the parameter's own body reads the value as
  an ordinary `str`.
- `tests/errors/err_literal_string_plain_str_variable.py`,
  `err_literal_string_str_returning_call.py`,
  `err_literal_string_fstring_nonliteral_interpolation.py` (negative):
  each must fail to compile with a diagnostic containing "LiteralString".
- `tests/errors/err_call_non_callable_member_and_literal_varargs.py`: a
  non-literal `*args` element and a spread.
