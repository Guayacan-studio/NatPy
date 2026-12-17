# Type Aliases (`type X = ...`)

> PEP 695's `type` statement as a pure compile-time substitution: no runtime
> type object, no new C++ construct — everywhere `X` appears in an annotation,
> the compiler resolves straight through to whatever `X`'s value expression
> itself resolves to.

## 1. Semantics

```python
# Python (NatPy source)
type IntList = list[int]
type MaybeInt = int | None


def total(xs: IntList) -> int:
    result: int = 0
    for x in xs:
        result += x
    return result


nums: IntList = [1, 2, 3]
assert total(nums) == 6
```

```cpp
// C++ (emitted) -- IntList never exists as a C++ name; every annotation that
// wrote it is rendered as if it had written list[int] directly.
int64_t total(List<int64_t> xs) {
    int64_t result = 0;
    for (int64_t x : xs) {
        result += x;
    }
    return result;
}

List<int64_t> nums = /* ... */;
assert(total(nums) == 6);
```

This is a deliberate divergence from real CPython, where `type X = ...`
constructs an actual `typing.TypeAliasType` object at runtime (with its own
`__name__`, `__value__`, lazy evaluation, etc.) — NatPy has no runtime type
system to attach that object to, so per design-goals.md's "types are erased,
not represented at runtime" thesis, the alias exists purely at compile time
and produces zero runtime footprint. This is observationally compatible with
every use this compiler's fixtures make of an alias (as an annotation), since
none reads `IntList.__name__` or otherwise treats the alias as a first-class
value at runtime — real CPython's differential oracle run doesn't observe the
difference, only its type-checker-facing metadata would.

## 2. Alias-of-alias chains

An alias may itself be defined in terms of another alias; the compiler
resolves through the whole chain to the underlying non-alias expression
before rendering any C++ type:

```python
# Python (NatPy source)
type IntList = list[int]
type AlsoIntList = IntList

xs: AlsoIntList = [1, 2, 3]
```

A self-referential chain (`type A = B` where `B` eventually resolves back to
`A`) is rejected with a diagnostic rather than looping forever.

An alias whose value expression is a real 2+-non-`None`-member union (`type
Shape = Cat | Dog`) is rejected the same way any other non-parameter union
position is (unions.md §1) -- a union is pure parameter-annotation overload
sugar, never a type an alias (itself usable anywhere a type is) could stand
for. `type MaybeInt = int | None` stays legal: that is plain nullability, not
a real union.

## 3. Scope

`type X = ...` at one module's top level is visible to every annotation in
that module, looked up by name against the module's own top-level `TypeAlias`
statements. It is also visible cross-module: `from m import SomeAlias` makes
`SomeAlias` resolve, in the importing module, exactly as it would inside `m`
itself (chasing `m`'s own alias-of-alias chain first). A same-module alias
always shadows an imported alias of the same name (checked first, before the
cross-module fallback) -- see `tests/multi/cross_module_type_alias/` and
`tests/multi/cross_module_type_alias_shadowing/`.

The alias is reachable through its module too: after `import m` (or `import m as x`), `m.SomeAlias` (`x.SomeAlias`)
is the same substitution, and `m.Generic[int]` instantiates a generic alias the way `from m import Generic` would.
Both paths resolve it: `TypeResolver::resolve_attribute` / `resolve_generic_alias_subscript` consult the bound
module's `type_aliases` / `generic_type_aliases` (and a re-export's origin), and codegen's `qualified_alias_type` /
`lookup_generic_alias` do the same from the annotation AST -- see `tests/multi/qualified_type_alias/`.

## 4. Where this is implemented

Type resolution in this compiler has two independent paths that both needed
the alias lookup wired in separately, since one never routes through the
other:

- The `ResolvedType`-based path (`sema/types.cpp`'s `TypeResolver`, used for
  interface resolution and body type-checking): `resolve_name` falls through
  to `resolve_type_alias` before erroring on an unresolved name. That tries
  `resolve_own_type_alias` first (finds the matching `TypeAlias` statement in
  the module's own outline AST and resolves straight through its `value`
  expression, recursively, so unions like `int | None` resolve exactly as if
  written directly), then, only if nothing local matches, falls back to a
  cross-module lookup: `from m import SomeAlias` resolves through
  `ctx_.imported_modules[m].type_aliases[SomeAlias]`, which
  `sema/interface.cpp` populates onto every module's `ResolvedInterface` by
  eagerly resolving each of its own aliases with that same
  `resolve_own_type_alias` logic during that module's own S4 pass (mirroring
  how `ClassInterface` already crosses module boundaries).
- The AST-walking codegen path (`codegen/type_mapping.cpp`, used to render a
  C++ type straight from annotation syntax without going through
  `ResolvedType`): `full_cpp_type` and `unwrap_none_union` both substitute an
  aliased `Name` node for its underlying value node (via a shared
  `resolve_alias_ast` helper) before doing their own structural dispatch —
  needed separately because a `BinOp` union's top-level "is this `X | None`"
  check has to see the *substituted* node, not the original alias name. A
  cross-module alias has no AST node of its own reachable from this path (the
  defining module's raw annotation AST isn't threaded through), so a bare
  `Name` that is *still* unsubstituted after `resolve_alias_ast`'s own-module
  walk is checked against `ResolvedInterface::type_aliases` instead (via the
  same `symbol_table`-based cross-module lookup `resolve_class_name` already
  uses for an imported class), rendering directly from the already-resolved
  `ResolvedType` rather than substituting an AST node. That holds for the
  whole annotation and for an alias that is only one member of it
  (`Triangle | None`, `list[Triangle]`, `bare_type_of`). The resolved type's
  nested arguments carry no category (`TypeId::args`), so rendering it always
  passes the annotation context, which looks each one up: `Vec` in an imported
  `type Triangle = tuple[Vec, Vec, Vec]` is the bare `@value_type` struct, not
  a `Ref<Vec>` (`tests/multi/aggregate_param_cross_module/`).

### Generic aliases

**Status: implemented.** PEP 695 `type Pair[T] = tuple[T, T]` is supported
for both own-module and cross-module use.

A generic alias stores its `type_params` on the `TypeAliasInfo` outline; sema
resolves a subscript like `Pair[int, str]` by activating the alias's type
params, resolving the value expression (`tuple[T, T]`), then substituting the
concrete args for the type-param references in the resolved `TypeId` tree.
Codegen walks the alias's value AST with an active param→concrete-C++-type
substitution map. Cross-module generic aliases are carried in
`ResolvedInterface::generic_type_aliases` and accessed through
`ExternalModuleView`.

An alias with any `type_params` is stored in `generic_type_aliases` (not
`type_aliases`) on the interface, and added to `symbol_table` so that
expression-sema resolves the base name. Header emission produces no C++
symbol for a generic alias (zero runtime footprint, same as a plain alias).

<!-- TODO: add fixture reference to tests/cases/typing_misc.py and
     tests/multi/cross_module_generic_type_alias/ -->

### Class-body aliases

**Status: implemented (non-generic only).** A `type X = <value>` statement in a class body (`class GridBase: type AP =
_GridAP`) is a compile-time binding like a module-level alias: it emits no member of the class or of its `type` singleton.
Reading it (`cls.AP.row` in a `@classmethod`, `GridBase.AP.column` from another module) is typed as the bare `type[C]` the
alias names, so the enum-member, class-constant and property rules of a `type[C]` receiver apply unchanged, and codegen
re-derives `C` by name. The aliases of a class are `ClassInterface::type_aliases`, carried in the `.ntpi` file since format
26, so `GridBase.AP.column` resolves from a `--lib` bundle exactly as it does from source
(`tests/multi/cross_module_class_type_alias/`, and `Grid.AP` in `tests/multi/library_bundle_producer/` consumed by
`library_bundle_consumer/`). They are part of the interface fingerprint, so changing one rebuilds the importers.

### An alias is not a value

Reading a class-body alias's members (`Grid.AP.column`) is the one value-like use NatPy accepts, and it is a deviation:
CPython's `TypeAliasType` has none of the aliased class's attributes. Everything else is rejected at check time, which
matches CPython: *calling* an alias, whether module-level (`Pt(1, 2)` for `type Pt = Point`, own or imported) or
class-body (`Grid.Cell(1, 2)`), and reading an attribute through a module-level alias (`Paint.RED`). The error names
the aliased type to use instead (`tests/errors/err_type_alias_as_value.py`,
`tests/multi/cross_module_type_alias_called_error/`).

## See also

- [control-flow.md](control-flow.md) — the other purely-compile-time-erased
  construct (comprehensions' design doc), for a similar "no new runtime
  concept" precedent.
- [00-overview/design-goals.md](../00-overview/design-goals.md) — the
  types-are-erased-at-compile-time thesis this feature follows.
