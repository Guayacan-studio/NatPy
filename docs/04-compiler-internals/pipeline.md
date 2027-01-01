# Compiler Pipeline — Incremental, Parallel, Cached

> The general algorithm of the NatPy compiler: how a multi-module program is
> broken into per-module stages with explicit inputs and outputs, how the
> results of each stage are fingerprinted and cached so untouched source files
> cost nothing on rebuild, and how a task queue executes the stages in
> parallel.

This document is the detailed companion to the conceptual 5-stage pipeline in
[architecture.md](../00-overview/architecture.md). That document says *what*
the compiler does (parse → analyze → type-check → emit C++); this one says
*in which order, on which artifacts, with which cache keys, and on how many
threads*.

## 1. The problem shape

NatPy is strictly statically typed, and `import` makes type information flow
across modules: type-checking a translation unit `m` requires the declarations
of every module `m` imports (and, transitively, whatever those declarations
mention). A naive design — "fully process each module, recursing into imports"
— re-analyzes shared dependencies once per importer and serializes the whole
build behind the import graph.

The pipeline below avoids both problems with three principles:

1. **Every stage is a pure function over fingerprinted inputs.** Each stage
   consumes explicitly declared artifacts and produces explicitly declared
   artifacts. An artifact's cache key is a hash of *(stage version, global
   build configuration, input fingerprints)*. Equal key ⇒ equal output ⇒ the
   stage is skipped and its stored output (including diagnostics) is replayed.
2. **The interface firewall.** The reusable cross-module artifact is the
   module's *declaration surface*, split into two layers: a **syntactic
   outline** (derived from the module's own AST alone) and a **resolved
   interface** (outline + imported interfaces). Dependent modules key their
   work off these artifacts' **content fingerprints**, not off the source
   hash — so an edit inside a function body changes the source hash but not
   the outline fingerprint, and no dependent module is re-checked ("early
   cutoff").
3. **Cross-module analysis never touches foreign ASTs.** Type-checking the
   bodies of module `m` needs only `m`'s AST plus the small, serialized
   resolved interfaces of its imports — the same role OCaml's `.cmi` files or
   Rust's crate metadata play. Foreign source files are never re-parsed on
   behalf of an importer.

## 2. Stage overview

```
             per module (parallel)                 global      per module (parallel)
  .py ──► [S1 Parse] ──► AST ──► [S2 Outline] ──► [S3 Import ──► [S4 Interface
              │                     │              graph +        resolution]
              │                  ModuleOutline     SCC check]        │
              │                  (FP_out)             │        ResolvedInterface
              │                                  topo waves        (FP_iface)
              │                                                 ┌────┴─────────┐
              │                                                 ▼              ▼
              └──────────────────────────────────────► [S5 Body check     [S6a Header
                                                        + lowering]        emission]
                                                            │                  │
                                                       Typed Module IR     module.h
                                                            │           (compare-and-swap)
                                                            ▼
                                                      [S6b Source emission]
                                                            │
                                                        module.cpp
                                                     (compare-and-swap)
                                                            │
                                                            ▼
                                             [S7 External C++ compiler]
```

- **S1, S2** run for every module immediately, fully in parallel.
- **S2.6** (conditional-import selection) and **S2.5** (implicit builtins
  import) are cheap sequential passes over the finished outlines, in that
  order, before S3.
- **S3** is a single cheap global barrier (graph assembly + cycle check).
- **S4** runs per module in topological waves of the import DAG.
- **S5, S6a, S6b** run per module, in parallel, as soon as their inputs exist.
- **S7** is the external C++ compiler; NatPy's job ends at emitting files
  whose timestamps only change when their content changes.

## 3. Artifacts and cache keys

| Artifact | Producer | Cache key inputs | Persisted | Fingerprint |
|---|---|---|---|---|
| `SrcHash(m)` | S0 | file bytes | manifest only | — |
| AST | S1 | `(PARSE_VER, SrcHash)` | **no** (re-parse on demand) | — |
| ModuleOutline | S2 | `(OUTLINE_VER, SrcHash)` | yes | `FP_out(m)` |
| Import graph + topo waves | S3 | `(GRAPH_VER, all import lists)` | derived, cheap | — |
| ResolvedInterface | S4 | `(RESOLVE_VER, FP_out(m), {FP_iface(d) : d ∈ imports(m)})` | yes | `FP_iface(m)` |
| Typed Module IR + diagnostics | S5 | `(TYPECK_VER, SrcHash(m), FP_iface(m), {FP_iface(d)})` | yes, **full IR** (not diagnostics-only) | — |
| `<module>.h` | S6a | `(HGEN_VER, FP_iface(m))` | output tree | content hash |
| `<module>.cpp` | S6b | `(CPPGEN_VER, S5 key)` | output tree | content hash |

Conventions used throughout:

- `SrcHash(m)` — content hash (e.g. BLAKE3) of the module's source bytes.
- `FP_out(m)` — fingerprint of the **canonical serialization** of the
  ModuleOutline. Canonical means independent of formatting, comments, and
  body content; two sources with the same declaration surface produce the
  same `FP_out`. natpy does not compute it today: the incremental build keys on
  the source's content and on the saved interfaces (§7).
- `FP_iface(m)` — fingerprint of the canonical serialization of the
  ResolvedInterface. Because S4's key contains the imports' `FP_iface`
  values, interface fingerprints **chain through the import DAG** — and an
  interface that resolves to identical content stops invalidation from
  propagating any further downstream.
- Every key additionally folds in the **global configuration hash**: compiler
  version, per-stage version constants (`PARSE_VER`, `OUTLINE_VER`, …, bumped
  whenever a stage's algorithm changes), target configuration, and the
  runtime-library version. Changing any of these invalidates everything —
  intentionally.
- **Diagnostics are artifacts too.** Each persisted artifact stores the
  warnings/errors its stage produced; a cache hit replays them, so a warm
  rebuild prints the same messages as a cold one.

**The stdlib is a library bundle.** The stdlib is not a special root with its
own artifacts; it is built once into an ordinary `.natpylib`
([library-bundles.md](library-bundles.md), §1) by running
`natpy --emit library --no-stdlib --lib-name natpy_stdlib …` over
`runtime/python/natpy_stdlib/` — the same S1–S7 pipeline as any project,
whose S6/S7 outputs are packaged instead of linked. The SCons build does this
once per memory-model backend and merges the two with `natpy --bundle-merge`
into one bundle per **flavor**
(`<build>/stdlib/bundles/natpy_stdlib-<natpy version>+<flavor>.natpylib`; a build tree
holds the flavor of its own mode: `o0` for `local_debug`/`testing`, `o3-lto`
for `retail`; other flavors come from invoking natpy directly). Flavor ids
(`<opt>[-lto][-<sanitizer>...]`, `-g` excluded) and their consumer-side
compatibility rules are specified in
[library-bundles.md §4a](library-bundles.md#4a-flavors). No stdlib-specific
generated C++ tree, umbrella header or per-flavor archive naming exists. The
PCH is never shipped: each project builds its own from the runtime prelude
(see "Precompiled header (PCH)" below).

**How the stdlib bundle is consumed by a project build.** natpy implicitly
registers the bundle as the lowest-priority library root, after every
explicit `--lib` and searched bundle
([module-resolution.md §2](../05-stdlib/module-resolution.md)),
so a project module or another bundle shadows a stdlib module by name (the
project's interface replaces the bundle's). The bundle's flavor is derived
from the consumer's flags (`--stdlib-flavor` overrides) and looked up in a
fixed directory (`<prefix>/lib/natpy/stdlib/` installed,
`<exe>/../stdlib/bundles/` in the dev tree) — or, for a project's virtual
environment, among the installed `natpy-stdlib` payloads
([module-resolution.md §2.1](../05-stdlib/module-resolution.md#21-where-the-bundle-is-found-and-which-flavor-is-used)).
A bundle module is an
already-resolved, already-compiled import:

- **S1/S2 and S4 do not run for stdlib modules.** Their
  `ResolvedInterface`s are deserialized from the bundle's `.ntpi` files
  (S3's wave scheduling treats them as wave-0 inputs). S2.5's implicit
  `builtins` import takes `builtins`' names from the bundle's interface when
  `builtins` is not a source module of the build.
- **S6 and S7 never touch stdlib modules.** The driver emits
  `<module>.h`/`<module>.cpp` only for the project's own modules and
  compiles only those plus the bootstrap TU. Bundle headers are found on the
  ordinary include path (`-I <bundle>/include` / `/I` on MSVC). A plain `-I`
  is safe even though stdlib module names collide with C headers (`string`,
  `math`, `types`): every root-level module is emitted wrapped in its own
  directory as `<name>/__init__.h`, never as a bare `<name>.h`, so nothing
  there can shadow `<string.h>`/`<math.h>` for the C++ standard library's
  own angle-bracket includes. This is what lets the same mechanism work on
  every toolchain, MSVC included. `ccache` therefore sees only project TUs
  change across fixture builds.
- **Linking follows the manifest.** The link step links the archives named by
  the manifest's `targets[].link` for the build's `(platform, backend)` slot
  — the stdlib archive plus the bundled miniz archive. Link-time
  compatibility (LTO, sanitizer set, `std`, `crt`) is checked as in
  library-bundles.md §4a.3.
- **Flavor selection is strict where it must be.** A missing flavor is a hard
  error listing the available flavors; there is no fallback to another
  flavor and none to compiling the stdlib in place. Interface-only runs
  (`--check`, `-c`/`--emit cpp`, and `--emit library`, which links none of its
  dependencies) need no archive: they use the exact flavor if present, else
  any available one, and skip the compatibility check.
- **`--emit cpp` (`-c`) emits only the project's own modules.** It does not
  regenerate the stdlib.
- **`--no-stdlib`** disables the implicit registration (needed to build the
  stdlib itself, or to supply a custom stdlib bundle via `--lib`).

This is the same mechanism as any explicit `--lib` bundle — see
[library-bundles.md](library-bundles.md), which also defines the `.ntpi`
persistence of `ResolvedInterface` that lets a bundle consumer skip S1/S2/S4
for bundled modules. An incremental build persists a project module's
`ResolvedInterface` the same way, in `<out-dir>/natpy-state/iface/` (§7).

### 3a. Per-function cache granularity

S5 (body check + lowering) and S6b (source emission) are extended to key
their work per function rather than per module, shrinking rebuilds of large
modules:

- **`FP_body(f)`** — a new fingerprint over a single function/method's own
  body AST (statement list, not the enclosing class/module), independent of
  sibling functions' bodies.
- S5's cache key becomes `(TYPECK_VER, FP_body(f), FP_iface(m), {FP_iface(d)
  : d ∈ imports(m)})` **per function** `f`, instead of per whole module —
  editing one function's body no longer invalidates its siblings' cached
  Typed IR.
- A **per-function dependency map** (`m` → `{f: FP_body(f)}`) is persisted
  alongside `FP_out(m)` so S5 can diff which functions actually changed
  between builds without re-hashing the whole module body indiscriminately.
- S6b emission is likewise keyed per function; `<module>.cpp`'s
  compare-and-swap write (§4, S6b) still happens once per module (a single
  file), but the *decision* to re-lower a given function's statements comes
  from that function's own cache key, not the module's.
- This trades finer-grained artifacts (more cache objects, one dependency
  map per module) for smaller warm-rebuild spans on large modules — a
  worthwhile trade once a module's function count grows large enough that
  "one changed function invalidates the whole module" becomes the dominant
  warm-build cost.

### Why the AST is not persisted

The AST is CPython 3.14's in-memory C structure (see
[architecture.md](../00-overview/architecture.md)); serializing it faithfully
is more work and more fragility than re-running the vendored parser, which is
fast. Therefore any stage that needs an AST and misses the in-memory cache
simply re-parses (S1 is re-entrant and keyed by `SrcHash`, so re-parsing an
unchanged file is cheap and deterministic). Revisit only if parse time is
shown to dominate warm-build time.

## 4. The stages in detail

### S0 — Discovery

- **Inputs:** entry module(s) / source roots, project configuration.
- **Outputs:** the module set: dotted module name ↔ file path map, plus
  `SrcHash(m)` for every file.
- **Work:** walk the source roots (or chase imports from the entry modules),
  apply the package-layout mapping from
  [modules.md §1](../03-semantics/modules.md) (`a.b.c` ⇔ `a/b/c.py`), and hash
  every file. No parsing.

### S1 — Parse (per module, embarrassingly parallel)

- **Inputs:** source bytes.
- **Outputs:** CPython 3.14 AST (in-memory), syntax diagnostics.
- **Work:** invoke the vendored CPython parser. No NatPy-specific analysis;
  the surface grammar is exactly Python 3.14's.

### S2 — Outline extraction (per module, parallel; needs only the module's own AST)

A single **read-only walk of the top level of the AST** (class bodies are
walked only to the depth of member declarations; function bodies are *not*
entered). It produces the **ModuleOutline**, the syntactic declaration
surface with all type references left unresolved:

- **Imports** — for each `import a.b.c` / `from a.b.c import S [as T]`: the
  target module, the imported symbols, and their aliases. These entries are
  simultaneously the *edges of the import graph* consumed by S3 and the
  source of the `#include` + `using` emission in S6a
  ([modules.md §1–2](../03-semantics/modules.md)).
- **Classes** — for each top-level class:
  - name, and the base-class list as unresolved **type expressions**;
  - decorator interpretation: `@dataclass(frozen=…, eq=…)`, `@value_type`,
    and whether the class is an interface shape
    ([classes-inheritance.md](../01-type-system/classes-inheritance.md));
  - fields: name + type expression, **in declaration order** (order is
    layout-relevant for value types, see
    [value-vs-reference.md](../01-type-system/value-vs-reference.md));
  - methods: name; `@staticmethod` / `@classmethod` / `@overload` flags;
    parameters with type expressions and, where present, the **default
    expression** (kept as a syntactic expression — defaults are part of the
    interface because they are emitted into the C++ header as native default
    arguments, [functions-and-calls.md §2](../03-semantics/functions-and-calls.md));
    return type expression.
- **Free functions** — same signature shape as methods.
- **Module-level variables** — name + type expression.
- **Source spans** for every declaration, for diagnostics.

A **type expression** is a small syntactic tree preserved from the AST:
a bare `Name`, a dotted `Attribute` path (`core_math.Token`), a `Subscript`
generic (`list[T]`, `dict[K, V]`, `Callable[[A], R]`), or a `X | None`
union. No name is resolved at this stage — resolution needs other modules'
interfaces and belongs to S4.

**The normative outline rule:** *the ModuleOutline contains everything that
can affect the compilation of a dependent module, and nothing else.* No
statement inside a function body can enter the outline; anything a header
needs (including default expressions and field order) must. This rule is what
makes `FP_out` a correct firewall: dependents are re-processed **iff**
`FP_out` changes.

### S2.6 — Conditional-import selection (single global task; after S2)

- **Inputs:** every module's outline — for other modules only their
  literal `Final` values (`ModuleVar::literal_final_value`) and import
  lists; library-bundle interfaces' `literal_final_values` and `reexports`.
- **Outputs:** each module's outline with every module-level conditional
  import block ([modules.md §9](../03-semantics/modules.md)) replaced by its
  selected arm: the arm's import statements are spliced into the AST in
  place of the `if` and appended to `imports`.
- **Work:** evaluate each block's condition (int/bool literals, imported
  constants, comparisons, `and`/`or`/`not`), following `from … import`
  re-exports to the defining module and selecting that module's own blocks
  first when a re-export is itself conditional. Modules are processed on
  demand with memoization; a re-export chain that loops back to a module
  still being selected is a `Stage::Graph` error.
- **Why before S2.5 and S3:** S2.5 skips names a module already binds and S3
  turns imports into edges, so both must see only the selected imports.
  Untaken arms never become edges, so their modules need not exist.
- **Keys:** the selection depends on the constants it reads, so it keys on
  `FP_out` of the module and of every module a condition consulted — a
  constant's literal value is part of its module's `FP_out`.

### S3 — Import-graph assembly (single global task; barrier)

- **Inputs:** every module's outline import list.
- **Outputs:** the import DAG, its topological wave schedule for S4, and
  graph-level diagnostics.
- **Work:**
  - build the directed graph (edge `m → d` for each import of `d` by `m`);
  - report **unknown module** errors for imports that resolve to no file;
  - run SCC detection (Tarjan). **Any cycle is a compile error in v1**: the
    diagnostic names the modules on the cycle. This matches the
    `import` → `#include` lowering ([modules.md](../03-semantics/modules.md)),
    where a header cycle would be ill-formed C++. Fixed-point SCC
    resolution and forward-declaration headers to support cycles are
    deliberately not pursued;
  - compute topological **waves**: wave 0 = modules with no imports, wave
    *n* = modules all of whose imports are in waves < *n*. Modules within a
    wave have no ordering constraints among themselves and run S4 in
    parallel.

This stage is O(edges) and never worth caching persistently; it recomputes
from the (cached) outlines on every build.

### S4 — Interface resolution (per module, in topo waves)

- **Inputs:** the module's ModuleOutline + the **ResolvedInterface** of every
  imported module (guaranteed present by wave ordering).
- **Outputs:** the module's **ResolvedInterface** (persisted, fingerprinted
  as `FP_iface(m)`), plus resolution/validation diagnostics.
- **Work — resolution:**
  - build the module symbol table: own declarations + the aliases introduced
    by `from … import` ([modules.md §1](../03-semantics/modules.md));
  - resolve every type expression in the outline to a global `TypeId`
    (defining module + name + resolved generic arguments);
  - classify each referenced type: **value type** (primitive or `@value_type`
    dataclass), **reference type**, or **interface** — and route `T | None`
    accordingly (`std::optional<T>` vs `NullableRef<T>`,
    [nullability.md §3](../01-type-system/nullability.md)).
- **Work — validation** (declaration-level rules; body-level checks belong to
  S5):
  - value-type inheritance only from value types; no method override on value
    types; no static-method override
    ([modules.md §5](../03-semantics/modules.md));
  - single concrete base + any number of interfaces; interface members are
    abstract ([classes-inheritance.md](../01-type-system/classes-inheritance.md));
  - `Ref<T>` parameters may not default to `None` — a signature error
    ([functions-and-calls.md §2](../03-semantics/functions-and-calls.md));
  - defaulted parameters form a trailing suffix (same document, §1).
- **Work — C++-facing signature computation:** for every function and method,
  the emitted parameter category per
  [value-vs-reference.md §4](../01-type-system/value-vs-reference.md)
  (`int64_t`, `Ref<T>`, `NullableRef<T>`, `const T&`, `std::optional<T>`),
  `self` → implicit `this`, `cls` stripped, and the **lowered default
  expression** for each defaulted parameter (these strings/trees appear in
  the header, so they are interface content).
- **Work — inheritance shape:** the linearized base chain, which methods are
  virtual/override at the C++ level, and the virtual-inheritance-of-`object`
  shape for interface implementers
  ([classes-inheritance.md](../01-type-system/classes-inheritance.md)).

The ResolvedInterface is everything S5 (in this module *and in importers*)
and S6a need to know about the module — and it is the **only** thing
importers ever see.

### S5 — Body type-check and lowering (per module, parallel)

Its first step is the lowering of `match` (`src/sema/match_lowering.cpp`): each becomes the `if` chain it means, in the AST,
once the classes its patterns name are resolved ([pattern-matching.md §1](../03-semantics/pattern-matching.md)). The walk
below never sees a `match`.

- **Inputs:** the module's AST (function bodies included), its own
  ResolvedInterface, and the ResolvedInterfaces of its imports. Ready as
  soon as those S4 tasks are done — independent of any other module's S5.
- **Outputs:** the **Typed Module IR** + type diagnostics.
- **Work:** a flow-sensitive walk of every function/method body. The walk does **not** mutate the
  AST; the result is a lowered, typed IR (nodes annotated
  with resolved types and lowering decisions), from which S6b emits C++
  without re-doing analysis. Per body the checker computes:
  - **local type inference** — an unannotated but initialized local
    (`n = 5`, `xs = list[A | None]()`) takes the static type of its
    initializer; an unannotated parameter or an uninitialized field with no
    annotation is a strict-typing error (parameters are not inferred — the
    signature is the cross-module interface resolved in S4);
  - **expression types and overload/dunder selection** — every operator
    resolves against the operand types' dunder signatures, including
    reflected operands and the division lowering marks for `/` and `//`
    ([operators-dunders.md](../03-semantics/operators-dunders.md));
  - **call binding plans** — positional + keyword arguments bound to
    parameter slots and reordered into the positional C++ call, with the
    compile-time call errors (unknown keyword, duplicate, missing required,
    too many positional) reported here
    ([functions-and-calls.md §3, §5](../03-semantics/functions-and-calls.md));
  - **nullability narrowing plans** — the flow analysis of
    `if x is not None:` / `assert x is not None` that decides where shadow
    `Ref<T>` variables are introduced
    ([nullability.md §4](../01-type-system/nullability.md));
  - **closure capture sets** — which locals are captured by value into
    lambdas/nested functions, and the mutate-after-capture check that
    rejects any program depending on Python's shared-cell semantics; lambda
    parameter/return types are inferred from the target type
    ([control-flow.md §2](../03-semantics/control-flow.md));
  - **box/unbox insertion points** — where a value type flows into an
    `object`-typed slot and a `natpy_box(...)` call is required, and where
    `typing.cast(T, o)` lowers to `natpy_unbox<T>`
    ([value-vs-reference.md §6](../01-type-system/value-vs-reference.md));
  - **augmented-assignment expansion** — `x += y` → `x = x + y` unless an
    in-place dunder is defined
    ([operators-dunders.md §4](../03-semantics/operators-dunders.md));
  - **type checking** — every value flowing into a typed slot (assignment,
    return, call argument, container element, dict key, `yield`, each branch
    of a ternary/`or`) must be assignable to it: the same type, a subclass,
    numeric promotion (`bool` → `int` → `float`), a fixed tuple into
    `tuple[T, ...]` and the classes it derives from, a callable object into a
    `Callable`, anything into `object`; generic type arguments by declared
    variance. Unknown names, members, unary/ordering operands, non-callable
    callees, non-subscriptable and non-iterable values are rejected too. An
    untyped container display infers the join of all its elements (their
    nearest common class, else `object`), never just the first one's type.

**Every ill-typed program is an S5 diagnostic.** A C++ compiler error on
emitted code is a NatPy bug — either a missing check here or wrong codegen —
never an acceptable way to reject a program. Only a type S5 genuinely cannot
judge (an unresolved/opaque type, a type parameter, a native C++ type) is left
unchecked.

Because S5 consumes interfaces rather than foreign ASTs, all modules'
S5 tasks are mutually independent: the whole program's body checking is
embarrassingly parallel once S4 has swept through.

### S5.4 — Flow checks (per module, parallel, after S5)

Two whole-typed-module checks that need only the S5 output and run before
`--check` returns (so `--check` catches them) and before S5.5 mutates the
typed IR:

- **Definite field initialization** over every `__init__`
  ([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)).
- **Definite assignment of function locals**
  ([control-flow.md §5](../03-semantics/control-flow.md)): every function and
  method of every typed module — stdlib included — and every `def` nested in
  them. A forward must-analysis (plus a may-analysis that only selects the
  message) run as an abstract interpreter over the statement tree
  (`src/analysis/definite_assign.{h,cpp}`), independent of
  `-fno-refcount-opt`. A failure stops the run before S6.

They start by checking natpy itself, on every run: each typed node has its
syntax and the number of children its kind promises (`verify_shape`,
`src/analysis/shape_verify.{h,cpp}`; `TypedNodeKind` in `src/ir/typed_ir.h`).
The passes and codegen after it read children by position and do not test
again for one that every node of the kind has. A type may still be missing:
an annotation, a bare function name or code that never runs has none.

With `NATPY_VERIFY_IR` set ([cli.md](cli.md)) a third check follows: every
value's conversions end at its slot's type
([conversion-ir.md §4](conversion-ir.md)). It judges natpy, not the program: a
report is a checker bug. The harness and the stdlib build set it.

### S5.7 — Noexcept inference (whole-program, after S5.4)

[noexcept-inference.md](noexcept-inference.md): decides which functions
cannot exit through an exception, in import-wave order with a per-module
fixpoint, records the facts on the interfaces (`.ntpi`, `FP_iface`) and
emits `noexcept` for the non-overridable ones. It runs before `--check`
returns, because it enforces the noexcept-by-default getter contract — its
only diagnostics — and before S5.5, whose exception edges read the per-node
`may_throw` facts it stamps. Despite the number, it runs before S5.6 and
S5.5.

### S5.5 — Refcount elision (whole-program, after S5)

The ownership/borrow analysis
([refcount-elision.md](refcount-elision.md)). It runs once over every
module's Typed IR plus the whole build's `ResolvedInterface`s, after S5 has
type-checked cleanly and before any S6 emission (`--check` returns first and
skips it). Per function it builds a CFG (with exception edges), pruned SSA
over reference values, liveness, and an escape analysis, then annotates
`TypedAnnotations` with `std::move`-at-last-use and cursor decisions; a
whole-program escape fixpoint then sets `ParamOwnership::Borrowed` on
**free-function and `@staticmethod`** parameters that are only read, mutating
`ResolvedInterface` in place. A no-op under `-fno-refcount-opt`; never fails
(any function it cannot analyze is left exactly as S5 produced it). The
interprocedural borrowed-parameter summary is a genuine cross-module input:
it is
serialized into `.ntpi` (exact-match format version, `kNtpiFormatVersion` in
`sema/interface_io.cpp`), and folded into
`fp_iface` — the driver recomputes `fp_iface` in import-wave order right
after this pass so a callee's borrowed-set change invalidates its importers.

### S5.8 — Store effects (whole-program, after S5.5)

[store-effects.md](store-effects.md): per function, which fields and module
variables a call may store (its callees' included), in import-wave order with
a per-module least fixpoint; then the field and module-variable reads whose
own expression may store into them, which S6b emits through an owning copy
(`TypedAnnotations::pin_read`, `pin_callee`, `assign_value_first`). The
summaries are recorded on the interfaces (`.ntpi`, `FP_iface`, recomputed with
S5.5's facts). Always on, never fails; skipped by `--check`, which emits
nothing.

### S5.9 — Operand uses (per module, after S5.8)

[ownership-ir.md](ownership-ir.md): what each expression does with the value
of its operands (reach the object, take the value whole, or anything), from
which S6b picks the form of a temporary before it writes the expression, and
which closures read their receiver. Always on; it reads S5.5's
`ParamOwnership` and changes no interface. With `NATPY_VERIFY_IR` set, a check
that the moves, borrows, pins and uses of the typed IR agree follows
([ownership-ir.md §7](ownership-ir.md)).

### S5.10 — What int locals hold (per module, parallel, after S5.9)

[operator-ir.md §4](operator-ir.md#4-what-an-int-can-hold): the values each `int`
local can hold where it is read, by which S6b writes `a + b` for
`natpy_iadd(a, b)`. Always on; it reads the values of `Final` constants from the
interfaces (S5.6) and changes none.

### S6a — Header emission (per module, parallel)

- **Inputs:** the module's ResolvedInterface + its import/alias list.
  **Not** the typed bodies — headers depend only on the interface, except
  for the bodies the header itself holds: a generic class's or function's, and
  an `@__inline__` member's (`inline R f(...) {...}` after every declaration of
  the header, [cpp-glue.md](cpp-glue.md), `@__inline__`; the module's `.cpp`
  then defines nothing for it). Editing one of those rewrites `<module>.h`, so
  S7 recompiles every includer.
- **Outputs:** `<module>.h` in the output tree.
- **Work:** emit the `namespace NatPy::<module> { … }` wrapper, the
  `#include` per import, the `using S = NatPy::…::S;` aliases, and every
  class/struct/function declaration with its C++ default arguments — exactly
  the shapes specified in [modules.md](../03-semantics/modules.md) and
  [functions-and-calls.md](../03-semantics/functions-and-calls.md).
- **Import includes and forward declarations** (`src/codegen/header_deps.{h,cpp}`,
  `-f[no-]forward-decl-imports`, on by default): which imported modules the
  header includes whole and which it only forward-declares
  ([modules.md §1](../03-semantics/modules.md)) is decided twice.
  `plan_header_deps` decides structurally from the interface before any text
  exists (and names the classes whose trivial constructor and destructor go out
  of line, [classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)); the header body is then
  emitted behind an include placeholder, and `finalize_header_includes` audits
  the finished text (a brace/statement tracker accepts a mention only in a
  declaration at namespace or plain-`class` scope, spelled `Ref<NatPy::m::X>`,
  `NullableRef<NatPy::m::X>`, `X*` or `X&`) and demotes any module it cannot
  prove declaration-only, plus every module the bodies the header itself emits
  (generic, `@__inline__`, value/enum/dataclass members) can need, to a plain
  include. The `.cpp` (S6b) gets the matching include set from
  `plan_source_includes`. The decision reads only the module's own interface,
  typed IR and the interfaces of the modules it mentions, so it is part of the
  module's existing incremental key; the flag is part of the global config
  hash.
- **Compare-and-swap write:** the file is rendered to a buffer and written
  **only if its content differs** from what is on disk. A body-only edit
  therefore leaves the header's bytes and mtime untouched, and the external
  C++ build (S7) does not recompile any TU that includes it. This is how
  NatPy's incrementality composes with an external build's (MSBuild, make).

### S6b — Source emission (per module, parallel)

- **Inputs:** the Typed Module IR.
- **Outputs:** `<module>.cpp` in the output tree (same compare-and-swap
  write).
- **Work:** a mechanical walk of the typed IR emitting statements and
  expressions: `natpy_make_ref` construction, `Ref`/`NullableRef` declarations,
  shadow narrowing variables, by-value closure captures, `box`/`unbox`
  calls, glue operator usage, range-based `for`, `try`/`catch` — every
  transform in
  [mapping-tables.md](../99-codegen-reference/mapping-tables.md). No typing
  decisions are made here; if S6b needs to "figure something out", that logic
  belongs in S5.

### S7 — External C++ build (orchestrated)

NatPy stops at C++ ([architecture.md §5](../00-overview/architecture.md)).
The compiler orchestrates an external C++ compiler (clang++/g++) to turn
emitted `.cpp` files into a binary. Two optimizations are applied by
default to avoid redundant C++ work across builds and test runs:

**Compile only what the project owns.** The backend compiles just the
project's emitted `.cpp`s and the bootstrap TU, then links the archives the
stdlib bundle's manifest names for the build's `(platform, backend)` slot
(§3) to satisfy the stdlib symbols the bootstrap and the project TUs
reference. Stdlib modules are *not* re-emitted into the output tree and
their `.cpp`s are *not* compiled per project — that work happened once, when
the stdlib bundle was built.

**Explicit per-module initialization.** `main()` (in the generated
bootstrap TU) starts the runtime (`natpy_rt_process_init`), calls the
`--main` entry module's `__natpy_init_module__()` under the import lock,
then its `__main__()`, and ends with `natpy_rt_process_shutdown`
([shared-libraries.md I6](shared-libraries.md)) (module top level is declarations-only —
modules.md §6 — so `__main__() -> int` is the required program body, its
return value the process exit code). `__natpy_init_module__()` (emitted into
every module, including stdlib modules in the bundle's archive) recursively
calls each of its own direct imports' `__natpy_init_module__()` first, then
placement-news its own module-level variables in source order, guarded by a
static "already initialized" flag — matching CPython's own guarantee that
every import finishes initializing before the importer's own top-level code
runs. See modules.md §6.4.

**Precompiled header (PCH).** Before compiling any source file, natpy
generates `natpy_pch_<backend>.gch` in `natpy-out/` (the build output
directory). The file is a precompiled header for a tiny wrapper that
includes `natpy_rt/natpy.h` — the umbrella runtime header that every
source file transitively includes. GCC auto-discovers
`natpy_pch_<backend>.gch` when forced-included via `-include
natpy_pch_<backend>.h`; Clang does **not** — it silently parses the
wrapper as ordinary text — so Clang is given `-include-pch <path>`
explicitly instead. Either way the compiler skips re-parsing the entire
runtime header chain on every source TU. The wrapper embeds a
compile-flag fingerprint line (`// flags: <hash>`) and a constant `// pch-abi: <n>` tag, bumped when the way a PCH is built changes (so an older PCH is rebuilt). Whether a PCH built
earlier is reused is decided by content, never by mtime: a fingerprint of the
wrapper text, the compiler and the content of every runtime (`natpy_rt/`) and
SGCL header the prelude includes is recorded next to the PCH
(`<pch>.fingerprint`, `src/driver/pch_freshness.h`) and compared on the next
run, so the PCH is regenerated when a header's content, the compiler, or
`-O`/`-g`/`-flto`/`--no-gc`/`--cxxflags`/`--windows-toolchain` change, and not
when a checkout merely rewrites the headers. Clang is passed
`-fpch-validate-input-files-content` (when it builds the PCH and in every
compile that loads it; Clang 11 or newer, Apple Clang 12.0.5 or newer, far
below the C++20 library support natpy needs anyway), and the PCH is built with
`-Xclang -fno-pch-timestamp`, so that it does not refuse a PCH whose headers were only rewritten: Clang also
identifies a header by its recorded mtime when it applies `#pragma once`, so a rewritten, unchanged header would be
read a second time over the PCH's copy ("redefinition"). Without recorded mtimes Clang's own check only compares
sizes: it does not notice a header edited to the same size, so natpy's fingerprint is the one guard against a stale
PCH.
`--rebuild-pch` forces regeneration. Backend-specific filenames (`gc` vs
`no_gc`) allow switching memory-model backends without losing the cached PCH
for the other backend.

A translation unit that a file group selects (project-config.md §4.8) is compiled with the group's own
optimization, LTO setting and flags, which the PCH was not built with, so it compiles without the PCH: no
`-include-pch`/`-include`, and no `/Yu` on MSVC. The PCH itself is built from the build's own flags, so a group never
invalidates it.

**Section GC.** At `-O1` and above (`s` and `z` included), a Clang driver on an LLVM-mingw (lld) or Apple (ld64) host
compiles every object with `-ffunction-sections -fdata-sections` and links a binary or shared library with
`-Wl,--gc-sections -Wl,--icf=all` (lld) or `-Wl,-dead_strip` (Apple ld). The linker is a property of the
resolved toolchain (`ResolvedToolchain::linker_style`, `src/backend/section_gc.h`): GCC carries none and gets no
flag. `cl.exe` is its own case: `/Gy /Gw` per object and `/OPT:REF /OPT:ICF` on the link (no `/OPT:ICF` for a `-g`
link, since `/DEBUG` would default both off and folding hurts stepping), before `--ldflags`. Below `-O1` and with
`--no-section-gc` its link spells `/OPT:NOREF /OPT:NOICF`, because `link.exe` runs both passes by default without
`/DEBUG`; over a large `-O0` program they dominate the build (the `cases_aggregate` fixture's link took 26 minutes
with them, 2 without). The `-O` flags (and on MSVC `/Gy /Gw`) go to the PCH too, from the same flag list as the objects on MSVC (Clang and GCC
reject a PCH built with another `-O`, and check no section option, so the section flags stay off their PCH): a header precompile has no code, but `cl.exe` still checks the optimization flags of
every `/Yu` compile against those of the `/Yc` compile, and on a mismatch it only warns (C4653), ignores the
command-line option and compiles the unit unoptimized (measured: an accessor loop at 3.3 ns/row instead of 0.8). So
the MSVC PCH is built with the build's own `/O*`, `/Gy`, `/Gw`, and every `/Yu` compile passes `/we4653 /we4605` (C4605 best effort), which
turns a mismatch into a build error instead of a silent slowdown; the projects `--emit-vcxproj` writes pass neither. `/GL` is the one exception: it stays off the PCH
(and an MSVC LTO library is built without a PCH). `tests/harness/test_pch_codegen_flags_e2e.py` guards this. The flags
are already in the PCH fingerprint above (`-O`, `-g`, `-flto`, `--cxxflags`); the identical-code folding is dropped when `-fsanitize` is on the command line, and
`--no-section-gc` drops everything. Library objects carry the sections, so a consumer's link removes the stdlib code
it never calls. The flags are placed before `--ldflags`, so a user flag can still follow them.

The wrapper includes `natpy_rt/natpy.h` and deliberately *not* any
whole-stdlib umbrella header (none exists), on every backend. A PCH is
deserialized in full by each TU that uses it, so precompiling all stdlib
module headers would make a module that imports only `builtins` pay for all
of them — measurably worse than using no PCH at all, while precompiling just
the runtime prelude roughly halves a small TU. The stdlib module headers stay
ordinary `#include`s from the bundle's `include/`.

**Compiler cache wrapping (ccache).** When `ccache` 4.8 or newer is found on
`PATH` and the build has no compile cache of its own (§7b), natpy wraps the
C++ compiler with it: `ccache compiler_check=content inode_cache=false
sloppiness=pch_defines,time_macros,include_file_mtime,include_file_ctime
[depend_mode=true] <compiler> ...`. Those settings make every decision
ccache takes one of content (AGENTS.md rule 11): the compiler is identified
by its executable's content, not its size and time, no inode cache is kept,
and a header is not refused for a recent time; with a depfile requested,
ccache takes the files a compile read from it instead of running the
preprocessor. Older versions are not used (they take no settings on the
command line), and on Windows a command with a non-ASCII argument needs 4.12.
A PCH is never compiled through ccache when a compile cache shares it.

**Unity builds.** `--unity-build <n>` compiles the project's modules a few
to a translation unit (§7c).

**Compile cache.** `--compile-cache <dir>` stores every object compiled in a
cache shared by builds in other output directories and checkouts, and with
another version of natpy or of a library bundle (§7b).

**A Visual Studio project instead of a build.** `--emit-vcxproj <dir>` runs S7 up to the point where it
would spawn the compiler: the bootstrap TU and the PCH wrapper are written and every compile and link request
is assembled exactly as above, then the requests are written as an MSBuild project rather than run
([visual-studio.md](visual-studio.md)).

## 5. Incremental behavior — worked scenarios

| Edit in module `m` | What re-runs | What is reused |
|---|---|---|
| Formatting / comment change | S1 + S2 for `m` only. `FP_out(m)` is unchanged, so every downstream key is identical. | S4/S5/S6 of `m` **and everything else** — full cache hits. |
| Function-body-only change | S1 + S2 for `m` (outline unchanged) → S5 + S6b for `m`. | `m`'s S4/S6a (interface untouched); **all** other modules; `m.h` not rewritten, so S7 recompiles only `m.cpp` (unless the body is a generic or `@__inline__` one, which `m.h` holds: it is rewritten and every includer recompiles). |
| Signature / class-shape change | `FP_out(m)` changes → S4–S6 for `m`; `FP_iface(m)` changes → S4 for every direct importer. If an importer's interface resolves to identical content, its `FP_iface` is unchanged and propagation **stops** (early cutoff); its S5/S6b still re-run (they key on `m`'s `FP_iface`), but transitive dependents stay cached. | Modules not on the import path from `m`; every stage whose key stabilized. |
| Adding / removing an import | S2 for `m`, S3 graph rebuild (cheap), then the affected keys as above; cycle check re-runs. | All modules whose key inputs are unchanged. |
| Compiler / stage-version / config change | Everything (global configuration hash is folded into every key). | Nothing — by design. |

## 6. Orchestration — the task queue

> **Implementation status.** What's built today (`src/driver/thread_pool.h`,
> `driver.cpp`'s `run()`) is coarser than the fine-grained, cache-probing
> per-task scheduler this section describes: each stage below fans its
> independent per-module (or, for S4, per-module-within-a-wave) work out
> across a `-j`-sized worker pool and joins before moving to the next
> stage/wave — "stage-batched parallelism". This already gets a from-scratch
> build using multiple cores for S1/S2, each S4 wave, S5, S6a/S6b, and S7's
> per-translation-unit compiles (confirmed via `docs/../` fixture-battery
> byte-diffing between `-j1` and `-jN` runs, and a synthetic 200-module
> timing run: ~5.6x wall-clock at `-j8` on 8 cores, CPU-seconds roughly
> conserved). What's *not* built yet is the per-task readiness/priority
> queue and the cache-probe-at-dequeue step below — those only pay off once
> the persistent content-addressed cache (§7) exists to make a warm rebuild
> actually skip work; until then, stage-batched parallelism captures nearly
> all of the wall-clock win for the dominant cost (a from-scratch build).
> One real implementation wrinkle worth noting: S1's native (in-process)
> CPython AST bridge (`src/frontend/parser_native.cpp`) gives each worker
> thread its own CPython **subinterpreter with an independent GIL**
> (`Py_NewInterpreterFromConfig` + `PyInterpreterConfig_OWN_GIL`, PEP 684)
> rather than serializing behind one shared interpreter — the
> `--ast-bridge python` subprocess fallback needs no such mechanism, since
> each `python3` subprocess is already independent.

A **task** is the pair *(stage, module)* (S3 is the one global task). The
scheduler holds the dependency DAG and a ready queue drained by a worker
pool:

- **Readiness:**
  - S1(m), S2(m): ready immediately for every discovered module
    (S2 chains directly after S1 on the same worker — the AST is hot).
  - S3: ready when all S2 are done (global barrier; runs in microseconds).
  - S4(m): ready when S4(d) is done for every import `d` — i.e. released in
    topological waves.
  - S5(m): ready when S4(m) and S4(d) for all imports are done.
  - S6a(m): ready when S4(m) is done. S6b(m): ready when S5(m) is done.
- **Priority:** among ready tasks, prefer the module with the most transitive
  dependents — unblocking the critical path of the import DAG first keeps the
  S4 waves short.
- **Cache probe at dequeue:** when a worker picks up a task it first computes
  the task key from the (now available) input fingerprints and probes the
  store. On a hit it loads the artifact, replays its diagnostics, and marks
  the task done without executing the stage — which in turn lets dependents
  compute *their* keys, which are usually hits too. A warm no-change build is
  therefore a wave of key computations and store lookups, no analysis.
- **Error propagation:** a task that produced errors marks its output
  *poisoned*. Dependent tasks do not run; they are reported as *skipped due
  to errors in `<module>`*. Independent subgraphs continue, so one broken
  module does not suppress diagnostics elsewhere in the program.

```
      workers ──► [ ready queue ] ◄── scheduler releases tasks as deps finish
         │              ▲
         ▼              │ done / poisoned
   compute key ── hit ──┼──► load artifact + replay diagnostics
         │              │
        miss            │
         ▼              │
   run stage ► persist artifact + diagnostics ► fingerprint ► mark done
```

## 7. The cache store

> **Implementation status: the build state.** What is built today is an
> incremental build of one build tree. The content-addressed object store
> below, diagnostic replay and the remote cache (§7a) are still future work.
>
> **Where.** A successful build records `<out-dir>/natpy-state/state.json`.
> It is an ordinary intermediate output next to the objects it describes,
> written through a temporary file and a rename.
>
> **Config key.** The state is valid only under its config key: a content
> hash of the natpy executable's bytes, the run's options without `-o`,
> `-v`, `-j`, `--error-format`, `--check`, `--clean` and `--no-incremental`,
> and the environment variables compilers and linkers read for search paths,
> SDKs and flags (`CPATH`, `LIBRARY_PATH`, `SDKROOT`, the deployment targets,
> MSVC's `INCLUDE`/`LIB`/`LIBPATH`/`CL`/`LINK`, ...). A state of another
> format, under another key, or unreadable, is no state at all.
>
> **Translation units.** For each translation unit the state records:
> - the TU's key: its full compile command line (output and depfile paths
>   included), the compiler's identity (its path and the version banner it
>   prints), the PCH it loads, and the content of every file the compiler
>   reported reading (`-MD -MF <obj>.d`, or MSVC's
>   `/sourceDependencies <obj>.deps.json`);
> - the content hash of the object it produced.
>
> **Reuse.** S7 skips a compile when the recorded object's content and the
> recomputed key both match. It skips the link, or the rewrite of an
> `--emit library` bundle, when its command line, the content of every file
> it names (an archive named `-l<name>` is found in the command's own `-L`
> directories) and of its output are unchanged. Two inputs are outside every
> key: a library found only on the linker's default search path (covered by
> the tool's identity), and a header newly created earlier on the include
> path than the one a TU read last time; `--clean` rebuilds after either. `-v` reports `S7: N/M objects up to date` and
> `S7: link: up to date` / `S7: bundle up to date`.
>
> **Content only.** Every decision compares content hashes. No file time is
> read anywhere (AGENTS.md convention 11). A checkout that only rewrites
> timestamps rebuilds nothing; an edit that leaves an older timestamp is
> still rebuilt.
>
> **Front end.** S1–S3 run for every module, because they build the import
> graph. With a reusable state, S4–S5.5 then go wave by wave in import order:
> - **Clean module:** its key equals its record, and its emitted `.h`/`.cpp`
>   and saved interface (`natpy-state/iface/<module>.ntpi`) still have their
>   recorded content. It reloads that interface and skips S4–S6. Its key
>   covers its source's content and `fp_own` (below) of every module it
>   reaches through imports, transitively.
> - **Dirty module:** it runs S4–S5.5 against the final interfaces of the
>   earlier waves. Afterwards its `fp_own` is computed, the content hash of
>   `interface_content_text`: its `.ntpi` encoding without spans (which only
>   place diagnostics) and without `fp_iface` (which folds in the imports'
>   fingerprints).
>
> **Early cutoff.** A body-only edit leaves `fp_own` unchanged, so the edited
> module's importers stay clean -- unless it flips one of the module's
> noexcept facts (noexcept-inference.md §3), which are part of its
> interface: then its importers rebuild, as their headers or verdicts may
> change.
>
> **Refcount elision across modules.** S5.5 runs over the dirty modules
> only, and reads a clean callee's recorded `ParamOwnership`. Its one input
> that crosses modules the other way is the address-taken set: a function
> referenced without a call keeps its parameters owning. The set is
> recorded per module. If it differs from the last build's, or any
> front-end diagnostic appears, the build runs the front end cold again
> (`run_with(..., cold_front_end=true)`). Its diagnostics and output are
> then exactly a cold build's. No successful front end reports a
> non-error diagnostic, so nothing needs replaying.
>
> **Redefinitions across modules.** What the subclasses of a class redefine
> (`sema/redefinitions.h`, [classes-inheritance.md §5e](../01-type-system/classes-inheritance.md))
> is read by S5 and S6 of the class's own module. It is computed once every
> module's S4 is done, and recorded for the whole program: an incremental
> build starts from the recorded set and runs the front end cold when the
> set it ends with differs.
>
> **Testing.** `tests/harness/test_incremental_e2e.py` checks after every
> incremental build that the emitted modules are byte-identical to a cold
> emission's (`-c --no-incremental`).
>
> **Flags.** `--no-incremental` builds from scratch and records nothing.
> `--clean` deletes every file the recorded build wrote, and its state, then
> builds ([cli.md](cli.md)).

```
.natpy-cache/
├── manifest            # module → {SrcHash, last known artifact keys}
└── objects/
    └── ab/abcdef…      # content-addressed: serialized artifact + diagnostics
```

- **Content-addressed:** an object's file name is its cache key; writing is
  create-temp + atomic rename, so concurrent builds sharing a cache are safe
  (the worst case is duplicated work, never corruption).
- **The manifest is an accelerator, not a source of truth:** it records, per
  module, the keys of the artifacts last built, so a warm run can probe the
  likely keys first. Nothing in it says a file is unchanged: every source file
  is hashed from its bytes on every run (a fast hash, a small fraction of the
  parse it saves), because a size or a timestamp can agree with a stale record
  after a checkout, a copy or a network share. Staleness is never decided by
  mtime ([AGENTS.md](../../AGENTS.md) convention 11). Deleting `.natpy-cache/`
  entirely is always safe and simply forces a cold build.
- **Eviction:** objects unreferenced by the last *N* builds may be
  garbage-collected (policy is an implementation detail; correctness never
  depends on eviction).

### 7a. Shared / remote cache

Because every cache key already folds in the global configuration hash
(§3) and every fingerprint is content-derived (never a path or a
timestamp), the content-addressed store is machine-independent by
construction — the same key on two different machines, with the same
compiler version and configuration, names the same artifact. This is
designed to support a **remote cache backend** in addition to (not instead
of) the local `.natpy-cache/`:

- A remote cache is addressed by the same `(objects/<key>)` layout as the
  local store — conceptually a key-value blob store (HTTP PUT/GET, or an
  S3-compatible bucket), not a bespoke protocol.
- Lookup order: local cache first, then remote on a local miss (a remote hit
  populates the local cache too, so a second local build doesn't re-fetch).
  A build never blocks on the remote cache being reachable — a
  network/auth failure degrades to "treat as a miss," never a hard error,
  so a remote cache is always a pure performance optimization, never a
  correctness dependency.
- Writes are best-effort and asynchronous: a build does not wait for a
  remote upload to complete before finishing.
- `--cache-dir` continues to configure the local store; a separate
  (unspecified name pending implementation) flag/config-file section
  configures the remote endpoint — orthogonal to, not a replacement for,
  `--cache-dir`.

### 7b. The compile cache (`--compile-cache`)

S7's own cache, implemented apart from the front-end store above
(`src/driver/compile_cache.{h,cpp}`). `--compile-cache <dir>` (or
`NATPY_COMPILE_CACHE`, cli.md) names a directory any number of natpy
processes share; every write goes to a temporary name renamed into place, so
a reader never sees a partial file and a lost race only costs a later miss.

- **Key.** A translation unit is looked up by a hash of its compile command
  in portable form (below), its compiler's identity (the executable's file
  name and content and what `--version` says, never its path), its source's
  content and the key of the PCH it loads.
- **Variants.** Under a key the cache keeps up to eight variants, newest
  first: each an object and the files the compile read (its depfile: `-MD
  -MF`, MSVC `/sourceDependencies`) with their content hashes. A variant
  serves a compile when every one of those files, mapped to this build's
  paths, still has the recorded content; the object is copied out and its
  content checked against the recorded hash. Nothing is decided by a file's
  time.
- **Portable paths.** The build's output directory, the runtime's header
  directories, the shared PCH's and each library bundle on the include path
  become named roots in keys and recorded paths (`{out}`, `{rt}`, `{sgcl}`,
  `{pch}`, `{natpy_stdlib+o0.natpylib}`): a bundle is named by its name and
  flavor, without its version or where it is installed. Builds in other
  directories, checkouts and machines, and against a bundle of another
  version, therefore share entries; the content of every file read is still
  compared, so a bundle whose headers changed does not serve them. The
  emitted sources' `#line` directives name files relative to their source
  roots, so they hold no checkout path either. A build with debug
  information (`-g`, `/Z7`, `/Zi`) keeps its paths as they are, since its
  objects record them.
  Only a path that is an argument itself or follows a flag that takes one
  (`-I`, `/Fo`, ...) is mapped: the value of a `-D` may end up in the object,
  so it stays part of the key.
- **Shared PCH** (Clang). The PCH is compiled with the runtime's include
  directories only (the prelude reads nothing else) and stored in the cache
  under the key of its inputs: the wrapper text, the compiler, the runtime
  headers and its portable command; neither the natpy version nor the output
  directory is among them, so every build with the same inputs loads one PCH.
  Its bytes record the absolute paths of the headers it read, so it is
  stored once per spelling of those paths, while the objects compiled with it
  are keyed by its portable key.
- **Size.** The cache is never pruned by natpy; its users bound it (the test
  harness empties it whole past a size, testing.md §9).

### 7c. Unity builds (`--unity-build`)

`--unity-build <n>` compiles the project's emitted modules in translation
units of about `n` modules each, written to `<out-dir>/__natpy_unity__/`:
each unit only `#include`s its modules' `.cpp` files, by paths relative to
itself, so the same modules give the same unit in any output directory. The
headers every module includes (the stdlib's, the runtime's) are then parsed
once per unit instead of once per module, which is most of what compiling a
NatPy module costs: the test harness's aggregate of a few hundred modules
compiles in a third of the time with units of 8. Modules are taken in name
order, and a unit ends after a module whose name hashes to a multiple of `n`
(or once it holds `2n` modules), so adding or removing a module changes its
own unit only and every other object stays as it was for the incremental
build (§7) and the compile cache (§7b). A build with file groups
(project-config.md §4.8) or `--emit-vcxproj` keeps one translation unit per
module. Each module's code lives in its own namespace, so modules compile
together without collisions.

## 8. What each stage is allowed to know

A summary of the information-flow discipline that keeps the cache keys
honest:

| Stage | May read | Must NOT read |
|---|---|---|
| S2 Outline | own AST (top level + member declarations) | function bodies' statements; any other module |
| S2.6 Conditional imports | own outline; other outlines' literal `Final` values and import lists | anything else in other outlines |
| S3 Graph | all outlines' import lists | anything else in the outlines |
| S4 Resolve | own outline; imports' **ResolvedInterfaces** | any AST; imports' outlines directly |
| S5 Bodies | own AST; own + imports' ResolvedInterfaces | any foreign AST or outline |
| S6a Header | own ResolvedInterface + alias list | typed bodies |
| S6b Source | own Typed IR | anything needing new type decisions |

If an implementation change requires a stage to read something outside its
column, the artifact boundary (and its key) must be changed with it — never
smuggle an input past the fingerprint.

## 9. Correctness invariants

1. **Key completeness.** Every bit of information that can change a stage's
   output is either in the artifact inputs or in the global configuration
   hash. (Violations show up as stale-cache bugs; the discipline in §8 exists
   to prevent them.)
2. **Canonical serialization.** `FP_out` / `FP_iface` are computed over a
   canonical form: stable field order, no source spans, no formatting
   residue. Source spans are stored *beside* the fingerprinted content (they
   are needed for diagnostics but must not defeat early cutoff when only
   line numbers shift). Note the consequence: a pure formatting edit still
   re-runs S5 for that module (S5 keys on `SrcHash`), but never anything in
   any other module.
3. **Determinism.** Stages are deterministic functions; parallel execution
   order never changes any artifact's content. Diagnostics are ordered by
   (module, source span), not by completion order, before being shown.
4. **Replay equivalence.** A fully warm build prints the same diagnostics and
   produces byte-identical output files as a cold build of the same tree.

## Open design questions

(none remaining in this document)

## See also

- [architecture.md](../00-overview/architecture.md) — the conceptual pipeline
  and the CPython 3.14 parser dependency this design builds on.
- [modules.md](../03-semantics/modules.md) — import → `#include` mapping,
  namespaces, and the structural validation rules enforced in S4.
- [functions-and-calls.md](../03-semantics/functions-and-calls.md) —
  signature emission and call binding, split here between S4 (signatures)
  and S5 (call sites).
- [nullability.md](../01-type-system/nullability.md) — the narrowing analysis
  computed in S5.
- [control-flow.md](../03-semantics/control-flow.md) — by-value closure
  capture sets and the mutate-after-capture compile-time check, computed in
  S5.
- [value-vs-reference.md](../01-type-system/value-vs-reference.md) — type
  categorization (S4) and boxing insertion (S5).
- [mapping-tables.md](../99-codegen-reference/mapping-tables.md) — the
  transform tables S6 implements.
- [library-bundles.md](library-bundles.md) — the bundle format §3's stdlib
  is an instance of (one implicit root) and that any number of explicit
  third-party roots use, and which gives
  `ResolvedInterface` its first real on-disk serialization — the piece §7's
  cache store also needs and does not yet have.
