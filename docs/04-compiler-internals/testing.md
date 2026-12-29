# Test Harness — Battery, Directives, and the Development Loop

> The test battery that guides NatPy's development and the harness that runs
> it: how fixtures declare their expected outcome, how the runner drives the
> `natpy` executable stage-by-stage, and how the suite is meant to be grown
> alongside the compiler.

The harness is **development-driving**, not just regression-catching. Because
the compiler is built stage by stage ([pipeline.md](pipeline.md)), the harness
can run each fixture only as far as the implemented stages allow, so the same
battery is meaningful from the first day the parser works through to full
native builds.

Two properties make the battery trustworthy:

- **Fixtures are self-checking.** Positive fixtures validate their own logic
  with `assert` statements inside `test_*() -> None` functions (module top
  level is declarations-only — modules.md §6 — so this is where a fixture's
  actual behavior lives), so "it ran" means "its assertions held" — not
  merely "it did not crash". A `cases/` fixture (§2, §5.1) doesn't call these
  itself: it declares a `test_discovery(registry: ITestRegistry) -> None`
  that registers them, and a harness-generated aggregator module is what
  actually invokes every fixture's tests and owns the real `__main__()`.
  `errors/` and `multi/` fixtures still use a plain `__main__() -> int`
  directly — only the `cases/` tier bundles.
- **Fixtures are valid CPython, and the harness differential-tests against it.**
  Every positive fixture also runs under CPython (the *reference oracle*), and
  the harness requires the NatPy-compiled binary to produce the **same exit
  status and stdout** as CPython. CPython is the executable definition of "the
  observable Python semantics" NatPy promises to preserve
  ([design-goals.md](../00-overview/design-goals.md)); differential testing
  turns that promise into an automatic check. This is why fixtures import
  `dataclass` from `dataclasses` and NatPy's own `value_type` from the
  `natpy` shim (§4.1); `cast` is real `typing.cast`, whose runtime-checked
  behavior for the oracle side comes not from a Python-level shim but from a
  harness-level monkeypatch (`tests/harness/run_tests.py`'s `oracle_run`,
  applied after `import typing` and before the fixture module is imported —
  real CPython's own `typing.cast` is a pure static-analysis no-op and would
  never raise). The oracle runs in UTF-8 mode, since a NatPy program's text is
  UTF-8 on every platform, and a fixture spells a `Path` with `as_posix()`:
  CPython's `str(path)` has backslashes on Windows. Fixtures open with `from __future__ import annotations` so
  forward references and the `T | None` syntax evaluate cleanly under
  CPython.

## 1. Layout

```
tests/
├── README.md               # how to run the suite; index of what each fixture covers
├── cases/                  # single-module POSITIVE fixtures (must succeed)
│   ├── test_registry.py    # ITestRegistry/TestRegistry -- not a fixture itself,
│   │                       #   imported by every kind=case expect=run fixture
│   ├── classes_interfaces.py
│   ├── functions_closures.py
│   └── … (one topic per file, each with test_discovery(registry))
├── errors/                 # single-module NEGATIVE fixtures (must be rejected)
│   ├── err_assign_none_to_ref.py
│   └── …
├── check/                  # modules checked line by line against their `# ERR` markers (test_type_check_e2e.py)
├── multi/                  # multi-module PROJECTS (a directory each)
│   ├── basic_import/
│   │   ├── natpy-test.toml  # project-level expectations
│   │   ├── core_math.py
│   │   └── main.py
│   ├── import_cycle/        # NEGATIVE: cycle must be rejected
│   └── …
├── native/                  # hand-written C++ a harness script builds (cross_image_abi/, §8)
├── harness/
│   ├── run_tests.py         # the runner (invokes natpy, checks outcomes)
│   └── directives.py        # shared parser for the fixture directive headers
└── unit/                    # hand-written C++ unit tests, one executable each (§8)
    └── test_check.h         # always-on NATPY_CHECK / NATPY_CHECK_EQ / NATPY_REQUIRE
```

## 2. Fixture directives (single-module)

Every single-module fixture begins with a directive block of `#` comments the
harness parses, then is ordinary, self-checking NatPy source. Positive
`cases/` fixture (§5.1 explains why it's `test_discovery`, not `__main__`):

```python
# natpy-test: kind=case expect=run
# summary: single-inheritance virtual dispatch
# exercises: memory-model.md, classes-inheritance.md
from __future__ import annotations
from test_registry import ITestRegistry


class Animal:
    def speak(self) -> str:
        return "Generic"


class Dog(Animal):
    def speak(self) -> str:
        return "Bark"


def test_classes_inheritance() -> None:
    a: Animal = Dog()
    assert a.speak() == "Bark"      # the fixture proves its own logic


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_classes_inheritance, test_classes_inheritance.__name__)
```

`errors/` and `multi/` fixtures are unaffected by this — a `kind=error`
fixture is never compiled to a running binary at all, and each `multi/`
project is already its own single compiler invocation, so neither needed
bundling. They keep the plain `__main__() -> int` shape shown in the
`kind=error` example just below.

Negative fixture:

```python
# natpy-test: kind=error expect=error
# summary: assigning None to a non-nullable reference is rejected
# expect-error: None
from __future__ import annotations


class A:
    pass


a: A = None
```

Fields:

- `kind` — `case` (must succeed) or `error` (must be rejected).
- `expect` — the **highest stage** the fixture asserts (see §3):
  `parse` · `check` · `emit` · `build` · `run` · `error`.
- `summary` — one human-readable line.
- `exercises` — the doc(s) the fixture pins, so a spec change can find its
  tests.
- `expect-error:` — for `kind=error`, a substring the diagnostic **must**
  contain; repeat the directive (a TOML list in `natpy-test.toml`) to require several substrings, each of which must appear. Optional `error-stage=<stage>` pins *where* it must be caught (e.g.
  a cycle at `graph`, a bad default at `resolve`).
- `natpy-flags:` — *optional*; options every `natpy` invocation of the fixture gets, space-separated
  (`# natpy-flags: -fnative-numbers`; `natpy-flags = [...]` in a `natpy-test.toml`). A fixture with flags is never
  folded into the `cases_aggregate` bundle (§5.1), which compiles with the run's flags only. An option that makes a
  module deviate from CPython (`-fnative-numbers`, primitives.md §5) goes with `kind=native-only`: the fixture
  checks itself with `assert` and has no oracle.
- `expect-stdout:` — *optional*; one expected output line per directive, in
  order. Usually omitted: positive fixtures self-check with `assert` and the
  differential run (§4.1) already compares stdout against CPython, so an
  explicit expected stdout is only needed when a fixture deliberately prints
  and the value is format-stable across both backends.

## 3. Expectation stages

The `expect` value names the last pipeline stage the fixture requires to pass,
so a fixture is only as demanding as the feature it tests — and the harness can
cap every fixture at the highest stage the compiler currently implements.

| `expect` | Runs `natpy` as | Passes when |
|---|---|---|
| `parse` | (internal) up to S1 | source parses |
| `check` | `natpy --check` | type-checks (S0–S5), no output |
| `emit` | `natpy -c` | C++ emitted (S0–S6), no backend |
| `build` | `natpy` (default) | emitted C++ compiles (S7) |
| `run` | `natpy` then run artifact | asserts hold (exit 0) **and** exit status + stdout match the CPython oracle (§4.1) |
| `error` | the stage under test | compilation fails with `expect-error` substring |

A `run` fixture implies `build` implies `emit` implies `check` implies
`parse` — passing a higher stage subsumes the lower ones.

## 4. Multi-module projects

A directory under `tests/multi/` is one project. Its `natpy-test.toml`
declares the invocation and expectation for the whole project:

```toml
# tests/multi/basic_import/natpy-test.toml
kind = "case"                 # or "error"
expect = "run"                # parse | check | emit | build | run | error
main = "main"                 # entry module (relative dotted name)
source-paths = ["."]          # roots passed as -I
summary = "importing a symbol from another module and using its type"
exercises = ["modules.md", "pipeline.md"]
expect-stdout = ["42"]        # for expect = run

# for kind = "error":
# expect-error = "import cycle"
# error-stage = "graph"
```

The harness invokes `natpy` once for the whole project (all its `.py` files /
source roots), mirroring a real build, so multi-module tests exercise S3 (the
import graph and cycle check), S4 wave ordering, and cross-module interface
consumption end to end.

### 4.1 Differential testing against CPython

Positive fixtures are dual-runnable: valid NatPy source *and* valid CPython. For
each `case`/project fixture the harness performs two runs and compares them:

1. **Oracle run** — import the fixture under the host CPython (with the
   `natpy` compatibility shim on `PYTHONPATH`) as its real dotted module
   name — not `"__main__"`, which is what merely *running* the file as a
   script would give it, an incompatibility with NatPy's own module
   naming — then explicitly call its `__main__()` and use the return value
   as the process exit code, exactly mirroring the compiled binary's
   bootstrap `main()` (§6.3 of modules.md). This is the reference for "what
   the program should observably do".
2. **Compiled run** — build the fixture with `natpy` and execute the resulting
   binary.

The fixture passes only if **both exit 0** (the fixture's own `assert`s held on
both sides) **and their stdout is identical**. A divergence means the emitted
C++ does not preserve Python's observable semantics — exactly the class of bug
NatPy must not have.

The shim lives at `runtime/python/natpy/` ([project-layout.md](project-layout.md))
and provides the NatPy-specific names a fixture imports so the same source runs
under CPython:

- `value_type` — a no-op class decorator under CPython (the paired
  `@dataclass(frozen=True)` already gives the observable value-type behavior);
  in NatPy it selects the flat-struct code path.

`cast` is real `typing.cast(T, o)` — not part of this shim. Under NatPy it's
a runtime-checked downcast/natpy_unbox (checker.cpp's bare-name `cast` intrinsic,
emit_source.cpp's `natpy_cast_object<T>` lowering); under real CPython
`typing.cast` is a pure no-op, so the oracle side gets its matching
runtime-checked behavior (identity plus an `isinstance` check, raising
`ValueError` on a mismatch) from a `tests/harness/run_tests.py`-level
monkeypatch of `typing.cast` instead — applied after `import typing` but
before the fixture module is imported, so a fixture's own `from typing
import cast` picks up the checked version.

A fixture's own module shadows a stdlib module of the same name, as in natpy
([module-resolution.md §2](../05-stdlib/module-resolution.md)). CPython only
lets a module on `sys.path` do that when the stdlib one is not compiled into
the interpreter, and which ones are depends on the build: python.org's macOS
CPython loads `math` from `lib-dynload/`, the python-build-standalone CPython
`uv` installs (the one CI runs) has it built in. So `oracle_run` puts a finder
ahead of CPython's `BuiltinImporter` that looks a built-in module's name up in
the fixture's source paths first (`tests/multi/project_math_shadows_stdlib`).

`@dataclass` is imported from the standard `dataclasses`, and every fixture
opens with `from __future__ import annotations` so forward references (`-> Node`
inside `Node`) and `T | None` annotations never need runtime evaluation. NatPy
treats a `from __future__ import …` line as a recognized no-op.

## 5. The runner

`tests/harness/run_tests.py` (with `directives.py`) is a dependency-free
Python 3 script:

1. **Discover** fixtures: glob `cases/*.py`, `errors/*.py`, and each
   `multi/*/natpy-test.toml`; parse their directives. Every `cases/` file with
   `kind=case expect=run` is bundled into one generated `cases_aggregate`
   fixture rather than kept as N independent fixtures (§5.1); a `cases/` file
   capped below `run`, or `kind=native-only`, stays on the ordinary
   one-file-one-fixture path alongside `errors/` and `multi/`.
2. **Cap** each fixture's `expect` at `--max-stage` (default `run`; set lower
   early in development, e.g. `--max-stage=check`).
3. **Oracle** (positive fixtures): run under CPython with the shim; a nonzero
   exit is an immediate fail (the fixture's own asserts must hold under the
   reference). Cached per fixture (not per backend, see below — CPython's
   expected output does not depend on which memory-model backend `natpy`
   targets); the `cases_aggregate` oracle runs once per shard (§5.1).
4. **Compiler**: invoke `natpy` with `--error-format json` (diagnostics parse
   reliably; S1-S6 have no persistent cache to worry about yet; see
   [cli.md](cli.md) "Open design questions"):
   - `case` at `--max-stage=run`: build + run the binary, then require exit 0
     **and** stdout identical to the oracle (§4.1);
   - `case` below `run`: require the capped stage (`--check` / `-c`) to exit 0;
   - `error`: require a nonzero exit whose diagnostic contains `expect-error`
     (at `error-stage` if given). A `case` that errors, or an `error` that
     compiles, both fail.
5. **Report**: a `PASS/FAIL/SKIP` line per fixture per backend run, printed
   as the run completes (SKIP when `expect` exceeds `--max-stage`, or an
   `error` fixture under `--oracle-only`), with the whole output of a failing
   one after its line; at the end, a per-backend and overall summary count,
   the names of the failed runs, and nonzero exit on any failure. The runs,
   the fuzzer and the end-to-end scripts are jobs of one scheduler (§9).

### 5.1 The `cases/` bundle

Compiling `tests/cases/` one file at a time is expensive purely from process
overhead: each fixture whose `expect` reaches `build`/`run` pays a full
`natpy` invocation *and* backend compile+link *and* binary execution, twice
(once per memory-model backend, below) — on a slow toolchain (MSVC in CI) a
single such compile can take on the order of 40 seconds, and the tier has
dozens of files. So instead of each file owning its own `def __main__() ->
int:`, a `kind=case expect=run` file under `cases/` declares

```python
def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_some_case, test_some_case.__name__)
    ...
```

(`ITestRegistry`, `tests/cases/test_registry.py`) instead. Before compiling,
`run_tests.py`'s `build_cases_aggregate_fixture()` globs every such file,
copies them plus `test_registry.py` into a fresh generated directory
(`.natpy-test-work/generated/`), and writes one more module there —
`cases_aggregate_main.py` — that imports all of them and drives a single
`TestRegistry`:

```python
from test_registry import ITestRegistry, TestRegistry
import classes_interfaces
import functions_closures
...

def __main__() -> int:
    registry: TestRegistry = TestRegistry()
    classes_interfaces.test_discovery(registry)
    functions_closures.test_discovery(registry)
    ...
    return registry.summary()
```

This single generated module becomes **one ordinary `case expect=run`
fixture** (`cases_aggregate`) discovered and run exactly like any other —
oracle diff, dual-backend build, the works — so `natpy` is invoked once per
backend for the *entire* `cases/` tier instead of once per file per backend.
`TestRegistry.add_test_method` runs its test immediately (catching
`AssertionError`) rather than storing it for a later pass, because
`Callable`-typed values aren't storable in a NatPy `list[T]`/`dict[K, V]`
today (`T` must be equality-comparable for `count`/`index`/`__contains__`,
and a lambda or closure `Callable` has no identity to compare, operators-dunders.md §9) — so registration and execution are the same
step, and every result prints a `TESTRESULT <name> PASS|FAIL` line plus a
final `SUMMARY <passed>/<total>` line. This still gives per-sub-test
visibility: the harness's `parse_test_results()` scans the binary's stdout
for these lines so a `FAIL` on the `cases_aggregate` fixture reports exactly
which of the ~180 registered tests broke, not just "the fixture failed".

A `cases/` file capped below `run` (`expect=check`/`emit`) or marked
`kind=native-only` (the `cython.*`-only fixtures, which either aren't valid
CPython or don't need the oracle) is excluded from the bundle and keeps
running as its own individual fixture — bundling only pays off for the
`build`/`run` tier, and native-only sources can't share a CPython-importable
aggregator module anyway.

The aggregate is compiled in unity translation units of 8 modules
(`--unity-build 8`, [pipeline.md §7c](pipeline.md#7c-unity-builds---unity-build)): its few hundred modules
would otherwise each pay for parsing the stdlib headers they include, which
was most of its compile time. Its program then runs as 8 processes at once,
each a **shard** of the tests: `NATPY_TEST_SHARD=i/n` makes `TestRegistry`
run only the tests whose registration index is `i` modulo `n`, under CPython
and natpy alike, and the harness compares each shard's stdout with the
oracle's run of the same shard. Every module still registers all its tests,
in order, so the shards are the same on both sides. A shard runs a module's
tests apart from each other, so **a test must not depend on another test**:
one that reads what an earlier one wrote (a file, a module variable) builds
it itself. A test that is slow on its own is split in ranges, one test each
(`tests/cases/str_unicode.py`'s every-code-point checksums), so the shards
share its work.
On Linux every test program, the C++ unit tests included, is linked with `lld` where `ld.lld` is on `PATH`
(`tests/harness/linker.py`): GNU ld takes over 15 GB of memory for the instrumented aggregate, more than a CI machine
has.

### Dual memory-model backend runs

Every `case`/`proj` fixture whose effective stage reaches `build` or `run`
runs **twice** by default — once under the default SGCL-backed GC memory
model and once under `--no-gc` (docs/01-type-system/memory-model.md) —
since that is the one pipeline stage (S7, the backend compile) the two
memory-model backends actually differ at; the emitted `.h`/`.cpp` through S6
are byte-identical either way. `error` fixtures and anything capped at
`--check`/`-c` never reach S7, so they run once (`backends_for()` in
`run_tests.py` decides this per fixture). Per-backend work directories
(`emit-{fixture}-gc` / `emit-{fixture}-no-gc`, `prog-{fixture}-gc` /
`prog-{fixture}-no-gc`) keep the two passes from colliding when they run
concurrently. Report lines are tagged with the backend
(`[gc]` / `[no-gc]`, and `[gc-sh]` for a run against the shared stdlib, below)
so a backend-specific regression is easy to spot; the summary prints a
per-backend pass/fail count in addition to the combined total.

With `--shared-subset` (what `scons test` passes) every fixture that builds a
program is built and run once more, under the default backend, against the
stdlib's `-shared` twin (`emit-{fixture}-gc-shared`): what the shared stdlib
can break is a symbol that does not cross the library boundary, which a
program built shows and a rejected or checked-only fixture cannot, and one
backend shows it as well as two. `--linkage shared` (`scons test_shared`)
runs the whole battery that way instead: every fixture, both backends
([shared-libraries.md §3c](shared-libraries.md)).

Key flags: `--natpy <path>` (executable under test), `--cxx <path>` (for
`build`/`run`), `--max-stage <stage>`, `--oracle-only` (run just the CPython
reference — needs no compiler, so it validates the fixtures themselves today),
`--filter <glob>`, `-j/--jobs <n>` and `--memory-budget <MiB>` (the CPUs and
memory the run may use at once, by default the machine's: §9),
`--shared-subset` and `--linkage shared` (above), `--compile-cache <dir>` /
`--no-compile-cache` (§9), `-vf` (one job at a time, stopping at the first
failure).

```bash
# Validate the fixtures today (no compiler needed): CPython oracle only.
python tests/harness/run_tests.py --oracle-only

# Early development: assert through type-checking against the compiler.
python tests/harness/run_tests.py --natpy build/natpy --max-stage check

# Full differential suite once codegen + backend exist.
python tests/harness/run_tests.py --natpy build/natpy --cxx clang++
```

## 6. Using the battery to drive development

The suite is ordered by pipeline stage so it lights up progressively — this is
the intended TDD loop:

1. **Parser online (S1):** every fixture reaches `parse`. Run
   `--max-stage parse`; all `case` fixtures pass, syntax-error fixtures (if
   any) caught.
2. **Front end (S2–S3):** the `multi/` graph tests — especially
   `import_cycle` — start passing at `--max-stage graph`; outline-affecting
   error fixtures caught.
3. **Semantics (S4–S5):** raise to `--max-stage check`. Now the bulk of
   `errors/` (nullability, argument binding, value-type rules) and every
   `expect=check` case must pass. This is the milestone where NatPy is a
   working type checker.
4. **Codegen (S6):** `--max-stage emit`; every `case` emits C++.
5. **Backend (S7):** `--max-stage build`, then `run` — the emitted C++
   compiles under each CI toolchain and runnable fixtures match their stdout.

CI ([project-layout.md §5](project-layout.md)) runs the whole battery at the
current `--max-stage` on all three platforms. A new language feature lands with
its fixture(s) in the same change; a spec change greps `exercises:` to find the
fixtures it must update.

## 6a. Random programs compared with CPython

The fixtures hold what someone thought of writing. `tests/fuzz/fuzz_programs.py` writes programs nobody thought of:
`program_generator.py` builds random modules that are well typed by construction (classes with inheritance and operators,
dataclasses, value types, `T | None`, `object`, narrowing, closures, containers, exceptions), whose cases print what they
compute. Each runs under CPython and then as natpy compiled it, on both memory backends. A finding is a program natpy
rejects, one whose C++ does not compile, one that crashes, or one that prints something else.

```bash
# 500 programs from a seed taken from the clock; --reduce cuts each kind of finding down to the statements that matter
python3 tests/fuzz/fuzz_programs.py --natpy <natpy> -n 500 --reduce --out fuzz-findings
# The program of one seed again, and a saved finding again
python3 tests/fuzz/fuzz_programs.py --natpy <natpy> --seed 17 -n 1
python3 tests/fuzz/fuzz_programs.py --natpy <natpy> --replay fuzz-findings/output_17.py
```

The battery runs the same 8 programs every time (`--fuzz-programs`), so that a change is not judged by the luck of a
draw; after a change to the type rules or to codegen, run some hundreds with a new seed too. Like the grammar fuzzer, it
is not measured for coverage (§11.4).

**A difference is not a bug by itself.** NatPy gives up some semantics on purpose (AGENTS.md, "Deliberate deviations").
The generator keeps away from them, or marks where they act: `_F(e)` and `_I(e)` in a program are an int or a bool stored
in a `float` or `int` slot, which NatPy converts, and CPython runs them as `float(e)` and `int(e)`. CPython also stops at an
int that needs more than 64 bits, and the case is left out. A new finding is one of three things: a bug, fixed with a
fixture of its own (`tests/cases/fuzz_programs_findings.py` groups them); a mistake of the generator; or a semantic not
worth its cost at run time, which is then documented as a deviation and kept out of the generator.

## 7. What the battery covers

Single-module `cases/` pin one feature each: inheritance and virtual dispatch,
interfaces and upcasting, `@value_type` layout and inheritance, nullability and
control-flow narrowing, nullable value types (`std::optional`), lists
(append / iterate / slice / negative index), dicts, strings (content equality,
concatenation), exceptions, value-type and reflected operators, division
semantics, function defaults and keyword binding, static/class methods,
closures (by-value capture; mutate-after-capture is a rejection case, see
`errors/`), boxing/`cast`, dataclass equality (`eq=True`/`eq=False`),
custom subscripting, augmented assignment, local type inference (from
parameterized constructors and literals), and mixed value/reference layouts.

`errors/` pin one rejection each: `None` into a non-nullable reference, a
`Ref<T>` parameter defaulted to `None`, value-type inheritance and
method-override violations, the three call-binding errors (unknown keyword,
missing required, too many positional), operator type mismatch, `==` on an
`eq=False` type, and an unannotated parameter (the case inference cannot save)
under strict typing.

`multi/` pin cross-module behaviour: basic `import`, `from … import … as`
aliasing, cross-module inheritance and value types, deep transitive chains, a
diamond (DAG) import, nested package layout, and — as a negative — an import
cycle that S3 must reject.

## 8. Library bundle round trip

Standalone scripts under `tests/harness/` exercise
[library-bundles.md](library-bundles.md) end to end, each a distinct
scenario (further same-shaped scripts are noted after the table):

| Script | Scenario |
|---|---|
| `test_library_bundle_e2e.py` | The baseline round trip: `tests/multi/library_bundle_producer/` built with `--emit library`, `tests/multi/library_bundle_consumer/` built with `--lib` against an isolated copy that never has the producer's `.py` source on its search path. |
| `test_library_bundle_lto_e2e.py` | The same round trip with `-flto` on both sides (§5.7's bitcode-archive case), then with the bundle's own archive split into several (`NATPY_ARCHIVE_SPLIT_BYTES`, §5.1): the slot lists every part in order and a consumer using code from each links and runs. |
| `test_header_inline_e2e.py` | `@__inline__` members ([cpp-glue.md](cpp-glue.md)) with real `__emit_cpp__` glue, built at `-Os` and `-O2` where a definition left in the callee's `.cpp` is a link error: two modules of one program (the emitted `.h` holds the `inline` definitions, the `.cpp` none, the program runs) and two bundles (a library built with `--emit library`, a consumer built with `--lib`). `tests/cases/header_inline_members.py`, `tests/multi/header_inline_cross_module/` and `tests/errors/err_inline_*.py` cover the language side. |
| `test_section_gc_e2e.py` | A program linked and run at `-Os`, `-O1` and `-O2` (linker section GC on) and with `--no-section-gc`: the linker's own flag spelling is only exercised when something is linked above `-O0`. |
| `test_pch_codegen_flags_e2e.py` | A program built at `-Os` with `--verbose`: the PCH command line carries the optimization (and, on MSVC, `/Gy /Gw`) flags the object compiles carry; on MSVC the `/Yu` compiles carry `/we4653 /we4605`, the output has no C4653 and (with `dumpbin`) the generated loop is not an unoptimized one. |
| `test_cross_image_abi_e2e.py` | No natpy run: `tests/native/cross_image_abi/` (hand-written C++ in the shapes natpy emits, with the real foreign-exception classifier, `natpy_rt/detail/foreign_impl.h`, in the owner) built with the compiler natpy uses as three shared libraries and an executable, at `-O0`, at `-O2` with natpy's section GC and identical-code folding, at `-O3` with LTO, at `-O2` with RTTI off, and at `-O2` with RTTI only in the raising, the catching or the translating image; on an Apple silicon Mac the RTTI mixes run as x86_64 too, under Rosetta. It checks that exceptions raised as the carrier in one image are caught and told apart in another (header-only, key-function and generic classes), that every C++ library exception of the classifier's table, thrown by inline library code in any image or by the C++ library itself, is translated to the class CPython raises, that an object made in one image answers virtual calls in another, that a 64-bit registry key is the same in every image and names one object, and that exported module variables read and write across images ([shared-libraries.md §2](shared-libraries.md)). |
| `test_sgcl_multi_image_e2e.py` | No natpy run: `third_party/sgcl/tests/multi_image/` built the same three ways as the cross-image probe's RTTI-on builds: `core` defines SGCL's process state (`sgcl/state_impl.h`), and two libraries and an executable use it. It checks that every image shares one process state, collector and `Thread` per thread, and that objects built, linked and dropped across images, threads and a library loaded by a worker thread are collected exactly once; the full list is in [shared-libraries.md §2](shared-libraries.md). Each run is killed after 600 s. |
| `test_no_rtti_lint_e2e.py` | No natpy run: scans the runtime headers, the stdlib source (its `__emit_cpp__` text) and the string literals of `src/codegen/` for `dynamic_cast<`, `dynamic_pointer_cast<`, `typeid(`, `std::type_index` and `std::type_info`, and for a `catch` of any class but the `NatpyThrown` carrier and the generator close signal, skipping comments and the foreign-exception classifier (`natpy_rt/detail/foreign_impl.h`, which reads typeinfo through the C++ ABI), so a use of C++ RTTI or a typed catch fails on every host and not only in the no-RTTI MSVC/LLVM-mingw builds ([runtime-type-info.md §8](../01-type-system/runtime-type-info.md), [exceptions.md §7](../02-runtime-library/exceptions.md)). |
| `test_reserved_macros_e2e.py` | No natpy run: lists the macros the runtime prelude leaves defined on the host toolchain (`-dM -E`; skipped for MSVC and clang-cl) and fails for any missing from `src/codegen/reserved_macros.inc`, whose names the code generator renames ([mapping-tables.md](../99-codegen-reference/mapping-tables.md#reserved-identifier-mangling)). |
| `test_runtime_state_lint_e2e.py` | No natpy run: scans `runtime/include/natpy_rt/` for a mutable inline variable, a static local of an inline function or a `thread_local`, any of which every image of a process could get its own copy of; process-wide state is declared `NATPY_RT_API` and defined once in `detail/state_impl.h`, and a deliberate exception carries a `natpy-state:` comment ([shared-libraries.md §3](shared-libraries.md)). |
| `test_export_macros_e2e.py` | One module covering every declaration shape, emitted with `-c` with and without `--lib-name` ([shared-libraries.md §3a](shared-libraries.md)): the library header defines `NATPY_API_<lib>` and marks each declaration its `.cpp` defines but no generic class member, header singletons go through the process registry, module storage is private to the `.cpp`, and the two headers differ only by the macro. |
| `test_library_bundle_shared_e2e.py` | Shared libraries end to end, on both backends ([shared-libraries.md §3b, §3c](shared-libraries.md)): libraries A and B (built against A) as `--linkage shared` bundles (flavor, schema-4 slot, B's exact dependency on A, the C entry header, `include/` equal to a static build's), and a program linking both and the stdlib's `-shared` twin. Exceptions, subclasses, a generic's descriptor, a module variable, a thread and finalizers cross the three libraries; the libraries deploy beside the program, which runs from another directory with A's and B's bundles moved away; both backends' programs share one directory; on Windows the stdlib DLL's export table stays within the PE limit of 65535 entries; a rebuild relinks and recopies nothing; `--no-deploy` places nothing; a build records for `--clean` the libraries it placed, not those another program placed there first; B with another version of A is refused. |
| `test_program_exit_e2e.py` | Builds `tests/multi/program_exit/` once and runs it four ways: a returned status; an exception escaping `__main__` from inside a handler, reported on stderr with its context chain and exit status 1; a runtime-raised `IndexError` escaping likewise; `sys.exit(3)`. The atexit callback runs every time ([exceptions.md §6](../02-runtime-library/exceptions.md), [modules.md §6](../03-semantics/modules.md)). |
| `test_shared_host_e2e.py` | C and C++ hosts of shared libraries, on both backends ([shared-libraries.md §3d](shared-libraries.md)), with the hosts of `tests/native/shared_host/`: a C host of an `--emit shared --main --entry-name` library (repeated starts, the renamed entry function, `sys.argv`, the header and run-time files beside the library); a library whose module initialization raises (both starts return 1, the error once on stderr); a host that loads a shared bundle's library from a worker thread that exits, starts it from eight threads at once and runs `natpy_<lib>_main`; and a C++ host compiled and linked with `natpy --host-flags-json` that calls the library's functions through its module header. |
| (the browser) | No harness script: the battery runs host binaries. CI's Windows job runs `scons web_smoke`, which builds the `web-o0` stdlib payload with the Emscripten SDK of `builder/emscripten_support.py`, compiles `tests/web/smoke.py` against it with the settings of the stdlib's `web` recipe and runs it under the SDK's Node: exceptions unwinding through `finally`, a generator, the C source archived in the bundle (`zlib`), text files and the containers, checked by the program's own `assert`s. |
| (iOS frameworks, Xbox DLLs) | No harness script: neither runs on a CI agent (the iOS simulator needs an Apple-silicon host, the Xbox a devkit). CI's macOS job builds the `ios-*-o0` stdlib bundles, running nothing, and no CI job builds for the Xbox; `test_clangcl_xbox_e2e.py`, in a harness run with `--windows-toolchain clang-cl` where `GXDKLatest` is set, builds each console's payload wheel and links a program against it; the framework layout, `Info.plist`, install names and search paths are unit-tested in `bundle_search_test.cpp`, and a program built against the `ios-simulator-arm64-o0-shared` stdlib was run in the simulator when the support landed ([shared-libraries.md §3e](shared-libraries.md)). |
| `test_library_bundle_chain_e2e.py` | `tests/multi/library_bundle_producer_b/` — a library that itself consumes `library_bundle_producer`'s bundle via `--lib` and is built with `--emit library` — plus `tests/multi/library_bundle_consumer_chain/`, which registers **both** bundles together (and is shown to need both, not just the one it directly imports). |
| `test_library_bundle_embedded_source_e2e.py` | `--embed-source`, built for a target no real host matches, proving the consumer falls back to compiling the bundle's `src/` tree (§5.5/§5.6) rather than failing, and that the bundle directory itself is never written into. |
| `test_library_bundle_generics_kwonly_e2e.py` | `tests/multi/library_bundle_producer_generics/genlib/pair.py` — a generic free function and a generic class declaring every keyword-only-parameter-bundling shape the compiler supports (functions-and-calls.md's keyword-only-parameter section) — built with `--emit library` and instantiated/compiled by `tests/multi/library_bundle_consumer_generics/`, proving §2's "the consumer still instantiates and compiles" claim for a generic body carrying a kwonly bundle struct, not just an ordinary generic body. |
| `test_library_bundle_defaults_e2e.py` | Default arguments across a bundle: a trailing omitted argument (bytes, str, int and method defaults) takes the C++ default argument of the bundle's header, and a call that skips a defaulted parameter while passing a later one fills the default expression from the serialized AST the bundle's `.ntpi` carries. |
| `test_library_bundle_flavors_e2e.py` | Bundle flavors (library-bundles.md §4a): producer naming `<name>-<version>+<flavor>.natpylib` and manifest `flavor`/`compat`/`traits`/`link` for plain, `-O3 -flto` and `-fsanitize=address` builds; the consumer compat rules (an LTO bundle needs `-flto`, sanitizer sets must be equal, a non-LTO bundle links into an LTO build); `--bundle-merge` of backends vs different flavors; flag validation; an ASan round trip. The plain builds link the tree's `o0` stdlib when the harness passes it (`--stdlib-bundle`), the ASan ones a stdlib the script builds at `-O0` (compat holds only LTO and the sanitizer set). |
| `test_stdlib_bundle_e2e.py` | The stdlib itself as a bundle: `runtime/python/natpy_stdlib` built with `--emit library --no-stdlib` (or, with `--stdlib-bundle`, the `o0` bundle the SCons build already made that way, which the harness passes on), then `tests/multi/stdlib_bundle_consumer/` (implicit builtins, exceptions, generics, `math`, `collections`) and `tests/multi/stdlib_bundle_shadow/` (a project `math` shadowing the bundled one) built with `--no-stdlib --lib <that bundle>`. |
| `test_driver_toolchains_e2e.py` | Whole builds through stand-in compilers (`fake_toolchain.py`) that write the files their command lines ask for: the MSVC, GCC and iOS shapes this host lacks, incremental and cached; what a failing compiler, archiver or linker reports; places that cannot be written. Skipped on Windows |
| `test_driver_front_end_e2e.py` | What the driver does before any C++ compiler runs, with `-c` and `--check` only: each fallback of an incremental front end (a new module, an edited emitted file, a damaged saved interface, an error after an edit) against a cold build, names shared by a package and its submodules, both AST bridges, and the modes that build nothing (`--check-lock`, `--lib-version git`, `--require-tag`) |
| `test_project_mode_e2e.py` | Project mode and wheel distribution ([project-config.md](project-config.md), [wheel-distribution.md](wheel-distribution.md)), one aggregated script over `tests/multi/project_{app,lib_a,lib_b,consumer}/` — see the list below the table. |

`test_project_mode_e2e.py` runs these checks in order, each reporting one
`PASS <n>`, `SKIP <n>` or `FAIL <n>: reason` line (`--only 9,12` runs the chosen
checks and, transitively, the checks they build on):

1. the app project's variants `alpha` (the `gc` backend) and `beta` (`inherits`
   `alpha`, builds only `no_gc`, another define): each reaches a native `.c`
   source (compiled as C), a `.cpp` source and an include directory through the
   cpp-glue primitives and prints its own value (`41/100/1`, `41/200/2`);
2. the `--list-variants` document — schema, project, `ci`, the sorted variants
   with their merged flavor, `uv_sync_args` and `output` — also reached by
   implicit discovery from a subdirectory;
3. a misspelled key: exit 2, `pyproject.toml:2:1` in human output, a
   `"stage":"config"` record at line 2 column 1 in JSON;
4. usage errors, all exit 2: `--project` with an input, `--project` with
   `--bundle-merge`, `--emit wheel` of a binary variant, several variants with no
   default;
5. library A (a native C source, an export flag): its payload and umbrella
   wheels — file names, `RECORD` re-hashed with `hashlib`, `METADATA`, the
   bundle byte for byte, the manifest's `distribution`, `ldflags` and
   `natpy_compiler_version`, the marker — and a deterministic umbrella
   (including under `SOURCE_DATE_EPOCH`);
6. a fake virtual environment made by extracting the wheels' `.data/data/`
   trees, as `uv` does;
7. library B built through `--venv` against A: target extras on its dependency,
   the manifest's `dependencies`;
8. a classic `--emit library --target <label> --lib A` for a target A has no
   slot of: exit 0, because the dependencies load interface-only;
9. the consumer with `-v`: B's archive before A's on the link line, A's expanded
   export flag after A's archive, the application's own object before both, the
   binary runs; the environment is also found through `UV_PROJECT_ENVIRONMENT`;
10. an undefined export variable: exit 2 naming it, with the replay line of the
    failed child;
11. a variant for a target no payload serves: it fails before any child build,
    with the `D[<extra>]` hint;
12. a real `uv venv` plus `uv pip install --no-index --find-links` round trip
    (a metadata-only `natpy-stdlib` stands in for the stdlib's umbrella), then
    the consumer built against it — skipped without `uv`;
13. `--list-variants` of `runtime/python/natpy_stdlib`: the library variants of
    the four targets at `o0` and `o3-lto`;
14. on macOS a variant with an Objective-C and an Objective-C++ source
    (`-fobjc-arc`, `-framework Foundation`); on Windows with
    `--windows-toolchain msvc` a `.m` source refused with exit 2; skipped
    elsewhere;
15. a deep virtual environment, one whose file paths pass 260 characters (the
    check asserts that library B's manifest path does), with the consumer built
    against it through `--venv`: both bundles load through extended-length
    paths, and with the Clang toolchains the consumer links and runs. With MSVC
    the check stops at `--check`, because `cl.exe` opens the bundles' headers
    itself and fails with C1083 on a path that deep whatever `LongPathsEnabled`
    says ([wheel-distribution.md §11](wheel-distribution.md#11-operational-notes));
16. the uv project flow of a consumer, with a real `uv`
    ([wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv)):
    a copy of the consumer with `[tool.uv] package = false` and an extra of its
    own for the host target (`[project.optional-dependencies]`); `uv lock` and
    `uv sync --extra <target>` install both bundles and their markers into
    `<project>/.venv` (check 12's stand-in serves as the stdlib's umbrella), and
    `uv sync --locked --extra <target>`, the Jenkins template's command, accepts
    the lock; then a plain `natpy` in the project directory, with no
    `--project`, `--variant` or `--venv`, builds the default variant and the
    binary runs; skipped without `uv`;
17. `env-script` ([project-config.md §5.4](project-config.md#54-the-build-environment))
    on a small project the check writes itself: the script receives its
    arguments (the shell's positional parameters on POSIX, `call` arguments on
    Windows), the environment it leaves reaches the child builds with the `env`
    table applied on top (`-v` prints every override), and a failing script is a
    configuration error: exit 2, with the script's exit code and its output in
    the message;
18. file groups ([project-config.md §4.8](project-config.md#48-file-groups)) in the app's `delta` variant: a
    `.c` source and a `.py` module selected by a group get the group's optimization (and, for the C source, its
    flag), the module compiles without the precompiled header, a file outside every group keeps the build's
    settings, the program prints what `alpha` prints, and a group whose pattern selects nothing is a `config`
    error (exit 2);
19. the version from git ([project-config.md §3.2](project-config.md#32-the-project-table)) on a library in a throwaway
    repository the check creates: `--lib-version git` and `version-source = "git"` give `0+g<hash>` with a warning when
    untagged, `1.1` on the tag `v1.1`, `1.1+dirty` with a modified tracked file and `1.1.post1+g<hash>` one commit later
    (also in classic mode, where the bundle is named after it); `--require-tag v1.1` passes only on the clean tag
    and an empty value, a tag that is not a release, a different version and each mismatch exit 2; a directory
    outside any repository and an emptied `PATH` exit 2 naming the problem; skipped without `git`;
20. `natpy --check-lock` ([wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv)) on locks the
    check writes: a lock whose `natpy`, `natpy-stdlib` and payload entries are at the compiler's version exits 0, one
    with a stale payload exits 1 and names the payload and its line (human and `--error-format json`), a missing lock, a
    lock that is not TOML and a mix with `--variant`, `--list-variants`, an input or `--project` exit 2, and the
    discovery of `./uv.lock` and of the one beside the `pyproject.toml` above; then the `uv.lock` that real uv wrote for
    check 16 passes, and fails once a payload is behind its umbrella (it depends on check 16, so on uv);
21. flavor extras ([wheel-distribution.md §4.2](wheel-distribution.md#42-the-umbrella-wheel)) on a small library the check
    writes, with the flavors o0, o3-lto and os and a dependency on library A: the umbrella's METADATA lists the target
    extra and one `<target>-<flavor>` extra per variant with exactly the payload, the stdlib's extra and the
    dependency's extra of that name, `--list-variants` reports `project.flavor_extras` and `variants[].flavor_extra`,
    a consumer built at a flavor the installed libraries do not publish stops before compiling and names the flavors
    they do, and (with uv, over metadata-only payload stand-ins and library A's real wheels) `lib[<target>-o0]`
    installs the o0 payload and the dependency's, `lib[<target>-os]` installs the dependency without a payload
    instead of failing;
22. exported compile settings ([project-config.md §7](project-config.md#7-native-sources)): library A exports a compiler
    flag, a define and an include directory (`${NATPY_E2E_EXPORT_INC}`, stored unexpanded) and library B overrides the
    define; an application on B reads all three from a `.c` and a `.cpp` extra source and from a NatPy module with
    the variable expanded in its own environment; another value regenerates the precompiled header (the verbose log and
    the wrapper's `// flags:` line); an undefined variable exits 2 naming the bundle before any compile; a library
    that exports an absolute path warns (an error with `--strict-exports`), while `${VAR}`, `/W4` and a
    `${VAR:-default}` do not, and a relative include directory is an error; manifests are `schema_version` 3 only when a
    slot carries compile exports, through the merged and the single-build writers, and a manifest of a newer
    `schema_version` than the compiler reads is refused;
23. `entry-name` / `--entry-name` ([project-config.md §4.1](project-config.md#41-identity-layout-and-outputs)) on a
    small project the check writes itself: a C stub's `main` calls the generated `natpy_main` and the process exit
    code is `__main__()`'s return value (project and classic mode), the same project without the stub fails to link
    (exit 3), invalid names are a usage error (exit 2) and a config error at the value's line and column, and library
    builds ignore the key with a warning;
24. published target recipes ([project-config.md §4.9 and §12](project-config.md#12-published-recipes)): library A
    publishes a recipe `e2e-host` built on a private helper, its umbrella wheel carries `recipes/natpy-e2e-liba.toml`
    (the exact flattened text, LF only, the helper inlined) and its marker lists the recipe, `--list-variants` names it
    under `project.recipes`, real `uv` installs the file with the marker (checks 12 and 16), a second umbrella build
    writes the same file, and a small project the check writes itself shows a local recipe's define, `ccflags` and
    include directory reaching the build and `--list-variants` reporting the chain, and an application with no
    `target` of its own (`tests/multi/project_recipe_consumer/`) builds on `natpy-e2e-liba:e2e-host` from the fake
    virtual environment: the target comes from the recipe, its define is expanded in the application's environment
    (`NATPY_E2E_RECIPE_VALUE`, with the recipe's own default), `-v` names the recipe and its file and the listing the
    chain;
25. a recipe that cannot be used (project-config.md §9 and §12.3): extras in the reference and an undeclared distribution
    exit 2 at the value; no environment, a distribution that is not installed, a marker without recipes, a missing,
    truncated, other-schema or forbidden-key recipe file exit 1 with the command that fixes it; an unknown name exits 2 with
    the suggestion; the reader's errors point at their line and column inside the recipe file (also in the JSON
    diagnostic's `file`/`line`/`col`) and the reference gets a note; a recipe file another natpy wrote only warns; an
    undefined variable inside a recipe exits 2 before any child build starts;
26. the recipes of the stdlib ([project-config.md §12.3](project-config.md#123-using-a-recipe-another-distribution-published)):
    the umbrella natpy writes for `runtime/python/natpy_stdlib` carries exactly the five published recipes, no console's among them
    (marker and file agree), a consumer naming `natpy-stdlib:web` and `natpy-stdlib:ios-arm64` gets each one's target,
    extra and `uv sync` arguments, the host's desktop
    recipe (`windows-gnu`, `windows-msvc`; `--check` only on macOS) builds and runs against the tree's stdlib, a recipe
    file written by another natpy exits 1 with the "align the pins" message, and a project with no virtual environment
    gets the `uv sync --group natpy` hint. Check 16 also runs `uv sync --locked --group natpy` (what the Jenkins
    template's plan step does) and asserts it installs the umbrellas' markers and recipe files and no payload.
27. `--emit-vcxproj` ([visual-studio.md](visual-studio.md)): the app's variants `alpha`, `beta` (`no_gc`) and `delta`
    (file groups) generated one at a time into one directory become three configurations of one project (`/MD`
    everywhere, no inherited `%(AdditionalDependencies)`, the C source compiled as C, the group's define on its
    source, unique object names, absolute `#line` paths naming the `.py`); every host writes it (with
    `--windows-toolchain msvc`). With MSVC on Windows, `msbuild` (found through `vswhere`) builds each configuration,
    the programs print what the classic builds print, the `CL.exe` lines carry `/std:c++20 /permissive- /EHsc /MD
    /Zc:inline /bigobj` and none of `/MDd /RTC1 /sdl /JMC`, the link carries no `user32.lib`, a function-body edit rebuilds in one
    pass and a new module fails the build with the reload message, after which it builds. The project is copied to
    a directory on the machine's own disk (as a developer's tree is): MSBuild's file tracking fails intermittently
    on the network share the CI workspace lives on, and its up-to-date check compares the share server's timestamps
    with the local clock's. Check 28 keeps its objects (`IntDir`) there for the same reason.
28. `--emit-vcxproj` for the consoles (with MSVC on Windows and `GXDKLatest` set, else SKIP): natpy builds the stdlib's
    `xbox-one-o0` and `xbox-series-o0` variants, a game whose variants use copies of the stdlib's own Xbox recipe tables
    (and search those bundles) becomes one project with `Gaming.Xbox.XboxOne.x64` and `Gaming.Xbox.Scarlett.x64`
    configurations, and `msbuild` builds both against a copy of Visual Studio's VC targets with the GDK's platforms
    added ([visual-studio.md §3](visual-studio.md#3-toolset-and-platform)); the compiles carry the console's define, the
    link the stdlib's console libraries. Build only: nothing is deployed or run, and the outputs are removed.

The fixtures write their target as `@HOST_TARGET@`, replaced with the host
triple when they are copied to the work directory, because the build tree's
stdlib has only the host slot, and the harness's `--mode-flags` reach the script
as command-line overrides so every variant uses the tree's own flavor.

On Windows the script moves a work directory longer than 134 characters (a CI
workspace on a network share is) to `%TEMP%\natpy-e2e\<hash of the requested
directory>` and says so in its first line. `link.exe` opens an installed
bundle's archive, and `uv` writes its cache entry for a payload wheel, by plain
Win32 paths, which stop at 259 characters, and both sit about 125 characters
below the work directory.

`test_non_ascii_e2e.py` is the regression test of non-ASCII text in paths and
in source ([project-layout.md §4](project-layout.md#4-cross-platform-build),
"Text encoding"). Every check works under one directory named with an accented
Latin word and a CJK one, which no single-byte ANSI code page can spell, and
reports one `PASS <n>` or `FAIL <n>: reason` line:

1. classic mode, invoked as `natpy -I <dir> <dir>`: three modules — one in a
   package, one declaring the Latin-1 source encoding — build with their
   emitted C++, precompiled header, objects and executable all under the
   directory, and the program prints non-ASCII text;
2. `--check --error-format json` of a file outside every source root: the
   diagnostic names the file by its absolute path, in UTF-8;
3. source text the native AST bridge reports instead of crashing on: a lone
   surrogate in a `str` literal checks clean, a truncated `\x` escape and an
   encoding declaration naming a codec the bridge cannot decode are parse
   errors with CPython's message (the latter without a position); an unreadable
   source and a host `python3` that is missing or prints no AST are internal errors;
4. project mode: `tests/multi/project_app` (a native C and a C++ source, an
   include directory) copied under the directory, its variant `alpha` built
   through `--project` and run.

Its work directory moves to the temporary directory by the same rule, for its
own depth (about 70 characters below the work directory).

Each is a *script*, not a `multi/` fixture with a `natpy-test.toml` — every
one is an inherently multi-invocation scenario (independent producer
build(s), then a consumer build against a different, non-overlapping
search root) that `run_fixture()`'s single-invocation-per-project model
(§4) cannot express. None of `library_bundle_producer{,_b,_generics}`/
`library_bundle_consumer{,_chain,_generics}`/`project_{app,lib_a,lib_b,consumer}`
has a `natpy-test.toml`, so
`run_tests.py`'s own `multi/*/natpy-test.toml` glob skips them as ordinary
fixtures. Each script's intermediate artifacts (bundles, copied consumer
source, emitted C++, binaries) land under
`.natpy-test-work/<script-stem>/` — a subdirectory of the same persistent
`.natpy-test-work/` root every other fixture's emit-dir/binary already
uses (`run_tests.py main()`'s `args.workdir`) — rather than a
separately-rooted scratch location.

More scripts ride the same `LIBRARY_BUNDLE_E2E_SCRIPTS` list despite not
being library-bundle scenarios — they are the same *shape* (a standalone
multi-step check folded into this harness's exit code):
`test_compile_time_budget_e2e.py` (the per-class `type` descriptor stays out
of generated headers) and `test_refcount_analysis_e2e.py` (the S5.5
refcount-elision pass builds the expected CFG / SSA / liveness / escape
facts and emits `std::move` at last use, `T*` cursor aliases, `T*` borrowed
parameters, and the synchronous-HOF closure-capture carve-out — asserted
**both directions**, once with `-frefcount-opt` and once with
`-fno-refcount-opt`), and `test_noexcept_inference_e2e.py` (the S5.7 verdict
per function and the `noexcept` it emits in the header and source, both with
and without `-fno-noexcept-inference`), `test_definite_assignment_e2e.py`
(the exact set of S5.4b possibly-unbound / unbound diagnostics, and PEP 765's
jumps out of a `finally`, with the shapes that must stay silent) and
`test_type_check_e2e.py` (the exact set of S5 type-check diagnostics, each
`# ERR <substring>` marker in its source, with the well-typed shapes beside
them silent; every file of `tests/check/` is held to such markers too, one per
diagnostic of the line, and its functions without one must compile) and
`test_assignability_matrix_e2e.py` (every source type against
every target type in every kind of typed slot: `--check` must report exactly the
flows its own small relation forbids, and every flow it allows must compile).
A new kind of type or slot belongs in that matrix. Behavioural coverage of the passes lives in
`tests/cases/refcount_elision_{moves,cursors,borrow,closures}.py` and
`tests/cases/noexcept_inference.py` (dual-backend, differential vs CPython —
including objects with a `__del__` that must run once and never before their last use, and a `threading.Thread`-capture
escape). Codegen itself rejects a `noexcept` definition whose emitted body
may throw, on every build (noexcept-inference.md §8), so the whole battery
exercises that check. The harness also sets `NATPY_VERIFY_IR` for every natpy
run, so the whole battery checks that each value reaches its slot's type
([conversion-ir.md §4](conversion-ir.md)) and that the facts on who owns it
agree ([ownership-ir.md §7](ownership-ir.md)).

The harness forwards `--mode-flags` (the optimization/LTO flavor of its
`--mode`) only to the scripts whose name contains `bundle`, `project` or
`non_ascii`: those link a stdlib flavor, while the analysis scripts run
`--check` or `-c`.

All these **are** folded into `run_tests.py`'s own exit code, the same way
the grammar fuzzer (`run_fuzz()`) is: each script is a job of the harness's
scheduler (§9), run by `run_e2e_script()` beside the fixtures, with
`NATPY_JOBS` set to the CPUs the job was granted and no compile cache (a
script that counts what a build compiled must see every compile), so a
plain

```bash
python3 tests/harness/run_tests.py --natpy build/natpy --cxx clang++
```

— the same invocation CI already runs (`scons test`) —
exercises the whole library-bundle mechanism with no separate CI step
needed. Skipped under `--oracle-only` (no `natpy` binary to build with)
and under a narrowed `--filter` (a targeted single-fixture debugging run
shouldn't also pay for this unrelated suite), same conditions as the
fuzzer; disable explicitly with `--no-library-bundle-e2e`. Each script can
also be run standalone, e.g.:

```bash
python3 tests/harness/test_library_bundle_chain_e2e.py --natpy build/natpy
```

### C++ unit tests

The `.ntpi` serialization format itself (interface_io.{h,cpp}) has its own
unit test, `natpy_interface_io_roundtrip_test`: one of the hand-written C++
unit-test executables `builder/scons_main.py` declares via `env.Program()` +
`env.Alias()`, which `scons test_cpp` runs — so `scons test` covers them
independent of any `natpy` invocation. Each links the `src/` translation units
its subject can call ([`builder/BUILDER.md`](../../builder/BUILDER.md) lists the
wiring):

| Alias | Subject |
|---|---|
| `natpy_interface_io_roundtrip_test` | the `.ntpi` round trip |
| `natpy_cxx_invoke_msvc_test` | toolchain classification (MSVC vs Clang/GCC) without spawning `cl` |
| `natpy_json_test` | `json_quote` and its round trip through the parser |
| `natpy_vcxproj_test` | `--emit-vcxproj`: the MSVC-flag-to-MSBuild classification, the recorded configuration's round trip, the rendered project, filters and solution, and the accumulation of configurations in a directory ([visual-studio.md](visual-studio.md)) |
| `natpy_cli_args_test` | option parsing, the `given` set, the `to_argv` / `format_response_file` round trip, the `--file-group` / `--group-*` options, `--no-section-gc`, `--entry-name` (the accepted and rejected names), `--require-tag`, `--check-lock` and the `--export-*` options |
| `natpy_backend_process_test` | `run_process` (environment, working directory, quoting, non-ASCII arguments, the response file of a long command line: UTF-8 for a GNU-style tool, UTF-16LE after a byte order mark for an MSVC-style one named bare, `cl`'s `/link` tail on one line), the cut of a failed tool's output for a diagnostic, `current_executable_path`, the compiler argv per source language (C, C++, Objective-C, Objective-C++), the section-GC compile and link flags per linker and optimization level (`src/backend/section_gc.h`), and on Windows the UTF-8 active code page `src/natpy.manifest` gives natpy's executables |
| `natpy_package_test` | PEP 440/503/508 names, versions and requirements, the `git describe` vectors, the `--require-tag` release gate, SHA-256, the zip writer, METADATA/WHEEL/RECORD and byte-identical wheels |
| `natpy_pyproject_test` | loading `pyproject.toml` (typo keys at the right line and column, types, scopes, `[project]` metadata and its errors, the `[build-system]` and own-extra warnings), `inherits`, the layer matrix, interpolation (forms, errors, empty expansions, the lazy resolution `--list-variants` relies on), globs, file groups (`file-groups`: the reader, its errors at the line and column, the `inherits` chain, interpolation, the command line's groups, the LTO rule) and `section-gc`, defaults and backends, versions, the duplicate `(target, flavor)` and extra-collision checks, `"host"`, Objective-C sources, `uv_sync_args` (the flavor extra preferred), the flavor extras and their collisions with target extras and project groups, the virtual-environment-inside-inputs check, `entry-name`, target recipes (`[tool.natpy.recipes]`: the key allowlist and its errors at the key, the `recipe` references and their grammar errors, parents and cycles, the rules for a published recipe, the layer order recipe chain < `inherits` chain < variant < command line, `recipe` inherited down `inherits` and cleared by `""`, interpolation in the consumer's environment) and the flattened recipe file text (golden output, string quoting), the recipe file read back by `attach_recipes` through a fake locator (every setting and tricky string round-trips, every locator status and its exit class, schema and natpy-version rules, a cycle across distributions, errors at the file's own line and column with a note at the reference, relative paths after expansion, the own-extras warning once the target is known), the `venv` key's expansion, and the exported compile settings (`export-ccflags`, `export-defines`, `export-include-dirs`, `strict-exports`: scopes, merging, no interpolation), the version from git (`version-source = "git"`, `--lib-version git` through a fake hook, `--require-tag`) |
| `natpy_project_run_test` | project mode with the test program as its own child natpy: how an invocation selects a project, the children's environment (`cmd.exe` and `vcvarsall.bat` included, through stand-ins), the check of the installed libraries and recipes, failing children and unwritable places, wheel groups, `--list-variants`, the umbrella, `--emit-vcxproj`, git versions and `--list-docs` |
| `natpy_driver_bundles_test` | a bundle's manifest, flavors and link compatibility, loading and merging bundles, deploying their run-time files |
| `natpy_driver_layout_test` | where natpy finds its runtime, stdlib and caches in an install prefix, a macOS app, a virtual environment and a build tree, for every platform |
| `natpy_driver_requests_test` | module discovery, the refusals of a command line and of the entry function, the settings a build shares, `--host-flags`, and the Visual Studio configuration of a build |
| `natpy_driver_toolchain_test` | how each platform's toolchain, archiver, linker and compile-cache wrapper are found and what their command lines are, for every host platform |
| `natpy_lock_check_test` | `natpy --check-lock` ([wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv)): `check_lock` over `uv.lock` texts — the `natpy-compiler`, `natpy-stdlib` and `natpy-stdlib-*` entries against the compiler (1.10 equals 1.10.0), every resolution fork, the development-compiler fallback to the locked `natpy-compiler`, an umbrella's payloads, TOML errors and the shapes it ignores |
| `natpy_incremental_test` | `src/driver/incremental.cpp`: the build state's round trip (translation units, outputs, modules, written files) and when it is discarded, the depfile and MSVC `/sourceDependencies` parsers, and the content keys incremental builds decide by (`test_incremental_e2e.py` covers whole builds) |
| `natpy_compile_cache_test` | `src/driver/compile_cache.cpp` ([pipeline.md §7b](pipeline.md#7b-the-compile-cache---compile-cache)): the portable form of paths (the output directory, the runtime and each library bundle named, a bundle's version dropped) and their way back in another build, and the store's variants, objects and atomic writes |
| `natpy_noexcept_check_test` | `src/codegen/noexcept_check.cpp`: what codegen's check finds in an emitted `noexcept` definition and what it leaves to S5.7 ([noexcept-inference.md §8](noexcept-inference.md)) |
| `natpy_cpp_text_test` | `src/codegen/cpp_text.cpp`: blanking comments and literals in rendered C++, and which lambdas of a value rendered where no block scope encloses it (a default argument) lose their capture-default: the outermost ones, not those nested in another lambda's body |
| `natpy_invariants_test` | `src/codegen/invariants.h`: a value S5 settled is returned as it is, and one that is missing raises an internal compiler error that names it |
| `natpy_conversion_verify_test` | `src/analysis/conversion_verify.cpp`: which conversion chains reach their slot and which are reported ([conversion-ir.md §4](conversion-ir.md)); and the slots of `src/sema/settle_conversions.cpp` that no program shows |
| `natpy_operator_rules_test` | `src/sema/operator_rules.cpp`: how an operator computes where a type is missing, a type parameter is another scope's or a base has no interface ([operator-ir.md](operator-ir.md)) |
| `natpy_ownership_verify_test` | `src/analysis/operand_use.cpp` and `ownership_verify.cpp`: what an expression does with its operands, and which moves, borrows and uses are reported as contradictory ([ownership-ir.md](ownership-ir.md)) |
| `natpy_terminal_test` | `src/cli/terminal.cpp` and the diagnostic renderers (`src/diagnostics/render.cpp`: human, JSON, MSBuild): when `--color` styles output, the plain and styled text, and a `-v` log line's icon |
| `natpy_runtime_process_test_gc` / `_no_gc` | `natpy_rt/process.h` ([shared-libraries.md §3](shared-libraries.md)): `natpy_rt_intern` makes once per 64-bit key, `natpy_process_static` is one object per tag and is reached through the registry by the tag's `natpy_registry_key()`, the import lock is recursive and excludes other threads, and only the last of several `natpy_rt_process_shutdown`s runs the `atexit` callbacks, while the first `argv` given stays `sys.argv`. Every runtime test executable links `tests/unit/rt_state_tu.cpp`, the state's owner where no `builtins` is linked |
| `natpy_foreign_exception_test_gc` / `_no_gc` | `natpy_classify_foreign` (`natpy_rt/detail/foreign_impl.h`, [exceptions.md](../02-runtime-library/exceptions.md) §7): the Python class, message, errno and file name of every C++ library exception, also as a second or a virtual base of the class thrown |
| `natpy_runtime_helpers_test_gc` / `_no_gc` | What generated code reaches only through a null handle or the compiler evaluates while it compiles: text, truth, order and equality of a None handle, casts and type tests of an `object`, native integers of every width, callables without an identity, the NTI tables |
| `natpy_runtime_containers_test_gc` / `_no_gc` | `natpy_rt/collections.h` over small containers of the stdlib's shape: equality, order, search and key lookup between two element types, a None container, an order that decides nothing, the LRU store |
| `natpy_runtime_objects_test_gc` / `_no_gc` | What the runtime does with any object: text, `format` and `%` of rare operands, exception chains and reports, a class's type table, fixed tuples, generators, thread and future state, overflow-checked loop indices |
| `natpy_runtime_native_test_gc` / `_no_gc` | The stdlib's glue to the platform (`os_native.h`, `json_native.h`, `text_scan.h`, ...): refused system calls and the errno each gives, malformed text, numbers under a locale with a decimal comma. What only Windows or only POSIX has runs there alone |
| `natpy_type_info_test_gc` / `_no_gc` | NTI (`natpy_rt/type_info.h`, [runtime-type-info.md](../01-type-system/runtime-type-info.md)): primary-chain and secondary-table lookups return the subobject C++'s own `static_cast` gives, through diamonds, stateless mixins, colliding secondary slots, a stateless type over a primary base, a primary chain deeper than the inline display, variance views (which answer only for their target) and run-time targets; eight threads binding one type at once all see it bound; the type-argument ids (`Ref`, `NullableRef`/`optional`, tuples, scalars) are distinct |
| `natpy_bundle_search_test` | bundle directory names, scanning, flavor choice, stdlib precedence, dependency order and cycles; and the header-only `src/driver/native_build.h` (compile flags per source language, export-flag expansion, a bundle's share of the link line, the compile settings bundles export — ordering, de-duplication, overrides, the undefined-variable error, the absolute-path scanner — library link inputs) `src/driver/file_groups.h` (the files each group selects, and what a selected file is compiled with), and `src/driver/pch_freshness.h` (the precompiled header's content fingerprint: it changes with the content of any runtime or SGCL header the prelude includes, never with timestamps) |
| `natpy_ref_list_storage_test_gc` / `_no_gc` | `RefListStorage` (`natpy_rt/detail/ref_list_storage.h`, [collections.md §1](../02-runtime-library/collections.md#memory-model-backend-dependent-storage)), the `--no-gc` storage of a list of handles: every vector operation the stdlib uses keeps the elements in order and each reference count balanced, a list's own range inserted into itself included (the `_gc` build checks nothing) |
| `natpy_small_alloc_test_gc` / `_no_gc` | The `--no-gc` small-block allocator (`natpy_rt/detail/small_alloc.h`, [memory-model.md §4a](../01-type-system/memory-model.md#4a-small-blocks-on---no-gc)): blocks of every size aligned and disjoint while alive, reused after being freed on another thread or by a thread that has ended, and intact under eight threads at once (the `_gc` build checks nothing) |
| `natpy_runtime_tests_gc`, `natpy_runtime_tests_no_gc` | the runtime library, one source compiled for each memory-model backend |
| `natpy_string_storage_test_gc`, `natpy_string_storage_test_no_gc` | `StringStorage::byte_offset` and its checkpoint table ([strings.md §5](../02-runtime-library/strings.md)): the 256-codepoint threshold, the 64-codepoint stride, mixed 1- to 4-byte codepoints, contiguous slices, invalid and truncated UTF-8, copies, concurrent first access, under both memory models |
| `natpy_wheel_support_test` | not a C++ test: `python builder/wheel_support.py`, the standard-library self-test of the compiler-wheel support — the `git describe` mapping against the shared vectors (`tests/unit/data/pep440_git_describe_vectors.txt`, which `natpy_package_test` reads too), the Mach-O minimum-OS reader behind the macOS tag, the `objdump` import scan, the stdlib project's variants, the compiler-wheel writer and the release gate. It rides in `test_cpp` and needs no build output |

The tests under `tests/unit/` check through `tests/unit/test_check.h`:
`NATPY_CHECK(cond)`, `NATPY_CHECK_EQ(a, b)` (the failure shows both values) and
`NATPY_REQUIRE(cond)` (ends the test at once), with `main` returning
`natpy::test::finish("name")`. These macros evaluate in **every** build mode. A
plain `assert` would not: the `testing` and `retail` modes define `NDEBUG`,
which compiles `assert` to nothing, so a unit test written with it checks
nothing in CI. Under MSVC the header also sends the debug CRT's reports to
stderr: a failed debug-STL check (an iterator from another container, an
index out of range) or an `abort` still ends the test with a failure, but
prints its message instead of opening a dialog that would wait for a click.

## 9. Scheduling: CPUs, memory and the compile cache

Every piece of work of a run is a job of one scheduler
(`tests/harness/scheduler.py`): each fixture run (a fixture under one backend
and linkage), each build of the aggregate and each of its shards, each
oracle shard, the fuzzer and each end-to-end script. A job asks for a range
of CPUs and an amount of memory that grows with the CPUs it gets
(`_MEM_*` in `run_tests.py`, from what Clang and natpy were measured to
take), and starts only when both fit in what the running jobs leave of the
budget: by default every CPU the harness may run on (`-j`) and the physical
memory available when the run starts less 1 GiB (`--memory-budget`), so a
machine with many CPUs and little memory runs fewer jobs at once instead of
swapping. A natpy build passes the CPUs it was granted as its `-j`; a script
gets them as `NATPY_JOBS` (cli.md).

Jobs start longest first, by the durations the previous run measured
(`harness-durations.json` in the compile cache, which outlives the work
directory, else in the work directory; a first estimate per kind of job
until then), so the long ones never end up alone at the end of the run. A job that
does not fit yet does not hold back shorter ones that do, except one that
needs several CPUs at the head of the queue: what frees up goes to it first.
A script whose run would be the longest job is split into independent parts
(`E2E_PARTS`: project mode's checks in four groups, the shared-library
script per backend), each a job of its own with its own work directory
(`--part K/N`; without it a script runs every part).
The aggregate's builds head the queue; as many of them as the memory holds
start together, sharing the CPUs, the others as they finish, and its run
shards are queued as soon as both a build and the oracle's run of the shard
are there.

`--part K/N` runs the K-th of N parts of the battery, one per machine; `scons test test_part=K/N` passes it on and runs
the C++ unit tests in the last part only. `split_jobs` deals the jobs out, the costliest first, each to the part with
least to do; `_PART_COSTS` holds what the long ones cost. The split depends on the names and those costs alone, so the
machines agree on it without talking, and every job is in exactly one part. A new job that takes minutes gets a cost there.

Fixture builds share a compile cache ([pipeline.md §7b](pipeline.md#7b-the-compile-cache---compile-cache)):
`--compile-cache <dir>`, by default `$NATPY_COMPILE_CACHE` or
`~/.cache/natpy/compile-cache`, which outlives the work directory and the
checkout, so a run recompiles only the translation units whose inputs
changed since any earlier run on the machine. It is emptied whole before a
run once it holds more than `--compile-cache-limit` MiB (8 GiB), unless another
run on the machine is using it (a lock file beside it says so): nothing
records which entries are used, and a file's times decide nothing
(AGENTS.md rule 11).

## Catching driver concurrency bugs with `tsan=1`

The driver (`src/driver/driver.cpp`) fans S1-S6 out across a `-j` worker
pool. A bug there is a data race, not a logic error, and races are
fundamentally probabilistic: they need enough concurrent threads hitting
the exact contended code at once, so they reproduce reliably only at
aggregate scale (or not at all, depending on the machine/scheduler) and are
next to useless to chase by rerunning the harness and hoping for a visibly
corrupt result. `scons mode=local_debug tsan=1` rebuilds the natpy compiler
itself (not a fixture's generated program -- that's what `--no-gc`/the `gc`
default backend already cover) with ThreadSanitizer, into its own
`build/scons/<...>-tsan/` tree (keyed by `BuildRequest.tsan`, alongside
`universal`) so it never collides with a plain dev build. Point the harness
at it exactly like any other build:

```bash
scons mode=local_debug tsan=1
python3 tests/harness/run_tests.py --natpy build/scons/<cache_key>-tsan/bin/natpy \
    --no-fuzz --no-library-bundle-e2e --filter cases_aggregate
```

TSan reports a race deterministically (with both threads' stacks) the
moment it happens, rather than requiring the race to actually corrupt
something observable -- this is how the S1 native-AST-bridge subinterpreter-
creation race was actually found and fixed: `tests/cases/exceptions.py`'s
`super().__init__(msg)` losing its `msg` argument only inside the full
~150-fixture harness run (or the ~103-module `cases_aggregate` bundle) was
the visible symptom, but a plain rebuild-and-rerun on a quiet machine
reproduced it 0/15 times -- a `tsan=1` build reproduced the underlying race
on the very first `cases_aggregate` run, with `ensure_thread_interpreter`
(`src/frontend/parser_native.cpp`) and CPython's own
`new_interpreter`/`_PyExc_InitTypes`/`init_static_exctypes`/
`_PyBuiltins_AddExceptions` named on both sides of the race. The fix was a
`std::mutex` around just the `Py_NewInterpreterFromConfig` call (interpreter
*creation* touches CPython's process-global builtin-exception-type table;
interpreter *use* afterward is genuinely independent per PEP 684, so only
creation needed serializing) -- confirmed by rerunning the same `tsan=1`
build 3x with zero races reported, then confirming `cases_aggregate` and
the full harness both still pass under the normal (non-tsan) build.

`tsan=1` only supports `mode=local_debug` with a non-MSVC toolchain (see
`BuildRequest.tsan`'s docstring) -- LOCAL_DEBUG's unoptimized `-g` profile
is what TSan wants, and MSVC's sanitizer story is a different, unrelated
mechanism this project hasn't wired up.

## 10. Benchmarks against CPython

`bench/compare.py` builds each program of `bench/programs/` at `-O 3` and runs
it next to CPython, checking that both print the same. For each it reports the
speedup, the C++ compile time, and what the emitted C++ is like to read: lines
per line of Python, immediately invoked lambdas, casts and the longest line.

```bash
python3 bench/compare.py --natpy build/scons/<cache_key>/bin/natpy --json before.json
python3 bench/compare.py --natpy build/scons/<cache_key>/bin/natpy --baseline before.json
```

It is no part of the battery: its numbers depend on the machine. A change to
code generation or to the runtime is measured with it before and after, on both
backends (`--no-gc`), and a program slower than CPython is a finding.

## 11. Coverage

What the tests leave untested is measured, limited per file by a committed baseline, and summed up in one figure, the
badge of the README. Four components count:

| Component | Files | Exercised by |
|---|---|---|
| `compiler` | `src/` without `frontend/cpython_glue/` | the whole battery, the stdlib builds and the C++ unit tests |
| `runtime` | `runtime/include/natpy_rt/` | the fixtures' programs and the runtime's C++ tests, on both backends |
| `stdlib` | `runtime/python/natpy_stdlib/**/*.py` | the fixtures' programs, on both backends |
| `sgcl` | the headers of `third_party/sgcl` | SGCL's own tests, in its own repository |

### 11.1 What is counted

An **item** is a line that has code, or a condition: a leaf of a boolean expression (`a && b` has two).

- A line is covered once any test on any platform executes it.
- A condition is covered once it was seen true and seen false, whichever tests and platforms saw each side.
- An item is in the total as soon as one platform of CI compiles it. The platforms are macOS arm64, Windows x64
  (LLVM-mingw) and Linux x64, so `#ifdef _WIN32` code counts once, and what covers it is the Windows job. No platform
  can reach 100 % alone; their union can.
- Instantiations of a template, the overloads natpy expands a union into and the two memory backends are one item
  each, covered when any of them is.
- **What no test instantiates is uncovered, never absent.** Clang keeps no counters for a template that no program
  instantiates, nor for an `if constexpr` arm that none selects; the gate finds their lines and conditions in the
  source.

**The figure** is `covered items / all items` over lines and conditions of the four components together: a sum of
items, never a mean of percentages, so a file weighs what its code weighs. It is rounded down to one decimal, and
100 % means every line and both sides of every condition. The table beside it (`tests/coverage/README.md`) gives lines and
conditions of each component. SGCL's numbers are the ones its repository committed at the pinned submodule commit; while
that commit has none, the table says so and the figure leaves SGCL out.

### 11.2 What is left out, and shown

Two things are not in the total. Both are counted next to the figure, never silently dropped.

1. **Code that no platform of CI compiles**: lines under a preprocessor condition that is false on all three (MSVC and
   clang-cl, consoles, mobile, the browser). It is found, not declared, and listed by file. C++ that CI compiles stays in
   the total even when it serves such a target: natpy writes a command line for `cl.exe` on any machine, so a unit
   test can check it.
2. **Code that cannot run by design**, declared in `tests/coverage/unreachable.txt`. Only two reasons are accepted:
   - `invariant`: it runs only if natpy or the runtime has a bug. It must end in the failure (abort, throw of an internal
     error); code that recovers is not one, it is a path to test or to delete.
   - `system`: it runs only if the system refuses what it never refuses in a healthy process (an allocation, a lock, a
     thread, the clock), and nothing a test can set up makes it refuse. A missing file, a full pipe, a killed child or a
     bad argument can be set up, so they are not reasons.

An entry names one file, the reason, a sentence that argues it, and the exact source lines (at most eight). It excuses
only the uncovered items on those lines. The gate rejects an entry whose text is no longer in the file, or whose items a
test covers, so the list cannot outlive its cause. It excuses the missing side of a condition only if the other side was
seen: a check that no test even reaches is untested, not unreachable. There are no ignore comments in the sources, no
excluded files or directories, and no reason "hard to test".

First ask whether the code should exist: a check that cannot fail because the line above decides it is deleted, not
listed.

### 11.3 The gate

`tests/coverage/baseline.txt` holds each file's uncovered lines and conditions, over the union. A pull request that
raises a number fails, and the gate names the new items.

- **Counts, not percentages**: deleting tested code is no regression, and untested new code is one however large its
  file.
- **A rise fails**: add a test that reaches the items, or commit the higher baseline, which the pull request then shows.
- **A fall passes** and asks for a new baseline.
- **Moved code is not new**: an item one file gained and another lost, with the same text, counts for neither.
- **A platform without a measurement is no regression.** `tests/coverage/uncovered.txt` holds what each platform saw of
  every item that some platform leaves uncovered. When a job gave no measurement, the baseline is recomputed for the
  platforms that did, and those are compared; the gate says which one is missing. This is also how one machine alone
  checks a change.
- **An item that depends on a race** gets a test that decides it. One that no test can decide is listed with the reason
  `race` in `unreachable.txt`: it stays in the total as uncovered, and the gate does not judge it.

### 11.4 Measuring

```bash
scons coverage mode=testing coverage=1            # the whole battery here, compared with the baseline
scons coverage_baseline mode=testing coverage=1   # the whole battery here, recorded in tests/coverage/
python3 tools/coverage_gate.py self-test
```

One machine is one platform. `coverage_baseline` replaces what the baseline holds of it, keeps what the others last saw,
and leaves the figure as it was, since a figure needs all of them. The exact files of a pull request are the
`coverage-baseline` artifact of its CI run:

```bash
gh run download <run id> -n coverage-baseline -D build/coverage-ci    # gh overwrites no file
cp build/coverage-ci/* tests/coverage/
```

Take either side of a merge conflict in `tests/coverage/` and do the same. `report.txt`, beside the artifact's files and
in the build tree's `coverage/`, lists everything uncovered; it is not committed.

To raise the coverage of the stdlib or the runtime without a battery for each try, put the new cases and
`test_registry.py` in `<dir>/cases/`, and ask what they still leave on top of a whole battery's measurement:

```bash
B=build/scons/testing-macos-desktop-clang-coverage
scons coverage_stdlib mode=testing coverage=1
python3 tests/harness/run_tests.py --natpy $B/bin/natpy --cxx clang++ --mode testing --tests-dir <dir> \
    --workdir <dir>/work --no-fuzz --no-library-bundle-e2e \
    --coverage-stdlib $B/stdlib/coverage/bundles --coverage-out <dir>/programs.json
python3 tools/coverage_gate.py left <measurement.json> --build $B --programs <dir>/programs.json \
    --file '*natpy_stdlib/statistics.py'
```

`coverage=1` has a tree of its own (`builder/coverage_support.py`), for `toolchain=clang` and `mingw`, `mode=testing`:

- **natpy** and its unit tests are instrumented. Nothing natpy links into a program is, nor CPython's sources. A digest
  ties each run's profile to the natpy it ran, and a failed run is refused.
- **An instrumented stdlib** is built next to the ordinary ones, in `stdlib/coverage/`, from which nothing is packaged.
  Its bundle exports the compiler flags, so each fixture of the static battery that links it, on both backends, is an
  instrumented program. The end-to-end scripts and the shared-library runs use the ordinary stdlib, and what only they
  run of the runtime counts as uncovered. The harness turns each program's profiles into counts when its runs end.
- **The runtime's C++ tests** are instrumented too.

`tools/coverage_measure.py` turns the counts into `coverage/measurement.json`, what this platform saw of each item.
Clang places its counters in the C++ natpy emitted and ignores `#line`; `tools/coverage_source.py` applies the
directives, so an item of the stdlib is a line of a `.py`, or of the C++ inside its `__emit_cpp__`. What natpy adds of
its own (the loop over an iterator, the sorting of a caught exception) is no item. The same file finds the code that
Clang has no counters for. Where Clang did measure a line, its word is the one that counts, with one known error: it
reports the `else` arm of an `if constexpr` as executed although another arm was chosen. A `consteval` function never
runs in a program and is no item. `line_counts` follows llvm-cov's rule for lines but where some instantiations discard
an `if constexpr` arm: llvm-cov then drops the line of the arm, and gives the next line the count of the blank before it.

What would make two runs differ is kept out:

- the fuzzer runs but is not measured: its seed is the time, and a fixed seed would still give other mutants whenever a
  fixture is added;
- the harness starts without the build states and the compile cache of earlier runs, which skip work of natpy;
- a path that is taken only when two threads or builds meet has a test that makes them meet (`check_compile_cache` in
  `test_incremental_e2e.py`, `stdlib_cov_condition_blocked.py`); give the next one that comes and goes the same;
- the counters are atomic, because the count of one side of a condition is a difference of two counters.

### 11.5 In CI, and in SGCL

The battery of each platform runs in three parts, each on a machine of its own, with `coverage=1`. A part uploads what
it saw, and `check` joins the parts: what one of them saw, the battery saw. A platform without all its parts is not
judged, because what the missing one covers would read as untested. The job `Test (<platform>)` passes when every part
did, and the `Coverage` job judges the platforms together. The macOS job, which is required to merge, also compares its own platform with the baseline restricted to it. It
can fail where the union does not, when only another platform covers new code: the union's `coverage-baseline` artifact,
committed, says so to the next run. The gate needs no secret, no service and no write access: the badge is an SVG that the tool writes with the baseline,
and the gate rejects one that does not show the baseline's figure.

SGCL's repository has the same gate over its own tests: its `tests/coverage/coverage.toml` describes the project, and
its CI runs this `tools/coverage_gate.py` from a pinned commit of NatPy, so there is one copy of the tool. After moving
the submodule, write the baseline again: the figure includes the numbers of the pinned commit.

## Open design questions

(none remaining in this document)

## See also

- [pipeline.md](pipeline.md) — the stages the `expect` values map onto and the
  incremental scenarios a cache-correctness tier would assert.
- [cli.md](cli.md) — the `--check`, `-c`, `--error-format json`, and
  `--cxx` flags the runner drives.
- [project-layout.md](project-layout.md) — the `tests/` tree location and the
  CI matrix that runs this harness.
- [project-config.md](project-config.md) and
  [wheel-distribution.md](wheel-distribution.md) — what
  `test_project_mode_e2e.py` and the `package`/`pyproject`/`bundle_search`
  unit tests pin.
