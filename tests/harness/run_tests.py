#!/usr/bin/env python3
"""NatPy test harness.

Drives the ``natpy`` compiler over the fixture battery and, for runnable
fixtures, performs **differential testing**: it runs the same NatPy source under
CPython (the reference oracle, via the ``natpy`` compatibility shim in
``runtime/python``) and under the binary the compiler produces, then requires
identical exit status and stdout. See docs/04-compiler-internals/testing.md.

Because the compiler does not exist yet, ``--oracle-only`` runs just the CPython
side, which already validates that every fixture is well-formed, self-checking
NatPy source. Once ``natpy`` is built, drop ``--oracle-only`` and pass
``--natpy`` (and ``--cxx`` for the build/run tiers).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linker  # noqa: E402
from child_process import run_captured  # noqa: E402
from directives import STAGES, Fixture, has_directive_header, parse_case_file, parse_project_file  # noqa: E402
from scheduler import Job, Scheduler, default_memory_budget_mb, machine_cpus  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "tools"))
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

import coverage_measure  # noqa: E402

HARNESS_DIR = Path(__file__).resolve().parent

# Bounds one CPython oracle run, one compiled-binary run, and each helper subprocess.
RUN_TIMEOUT_SECONDS = 200
# Bounds one end-to-end script, whose own steps have limits of their own.
SCRIPT_TIMEOUT_SECONDS = 3600
TESTS_DIR = HARNESS_DIR.parent
REPO_ROOT = TESTS_DIR.parent
FUZZ_SCRIPT = TESTS_DIR / "fuzz" / "fuzz_frontend.py"
FUZZ_PROGRAMS_SCRIPT = TESTS_DIR / "fuzz" / "fuzz_programs.py"
# Every standalone library-bundle round-trip script (testing.md §8): each is
# an independent two-or-more-invocation scenario run_fixture()'s single-
# invocation-per-project model can't express, so each gets its own script
# rather than a `multi/` fixture -- but all are folded into this harness's
# own exit code the same way, via run_library_bundle_e2e_suite() below.
LIBRARY_BUNDLE_E2E_SCRIPTS = [
    HARNESS_DIR / "test_library_bundle_e2e.py",
    HARNESS_DIR / "test_library_bundle_lto_e2e.py",
    HARNESS_DIR / "test_library_bundle_chain_e2e.py",
    HARNESS_DIR / "test_library_bundle_embedded_source_e2e.py",
    HARNESS_DIR / "test_library_bundle_generics_kwonly_e2e.py",
    HARNESS_DIR / "test_library_bundle_defaults_e2e.py",
    HARNESS_DIR / "test_library_bundle_flavors_e2e.py",
    HARNESS_DIR / "test_stdlib_bundle_e2e.py",
    # Not a library-bundle scenario, but the same shape (a standalone
    # multi-step check folded into this harness's exit code): asserts the
    # per-class `type` descriptor stays out of generated headers, which is
    # what keeps `#include`ing a NatPy module cheap. See the script's own
    # docstring.
    HARNESS_DIR / "test_compile_time_budget_e2e.py",
    # Same shape again: links and runs a program at every optimization level that turns linker section GC on, since a
    # flag spelling the linker rejects only shows when something is linked at that level (the harness links at -O0).
    HARNESS_DIR / "test_section_gc_e2e.py",
    # Same shape again: the PCH is built with the optimization flags of the objects using it (cl.exe's C4653).
    HARNESS_DIR / "test_pch_codegen_flags_e2e.py",
    # Same shape again: `@__inline__` members defined in the header, called from another module and from another
    # library bundle at -Os and -O2 (where a definition left in the callee's .cpp is a link error).
    HARNESS_DIR / "test_header_inline_e2e.py",
    # Same shape again: a build, then rebuilds after edits, timestamp rewrites, deleted/modified objects, a corrupt
    # state, --clean and --no-incremental, checking what an incremental build reuses (pipeline.md §7).
    HARNESS_DIR / "test_incremental_e2e.py",
    # Same shape again: builds hand-written C++ in natpy's shapes as three shared libraries and an executable, with
    # the compiler natpy uses, and checks what shared-libraries.md relies on crossing image boundaries.
    HARNESS_DIR / "test_cross_image_abi_e2e.py",
    # Same shape again, over SGCL's own multi-image test: one collector for every image.
    HARNESS_DIR / "test_sgcl_multi_image_e2e.py",
    # No natpy run: the runtime headers define no mutable per-image state (shared-libraries.md I1).
    HARNESS_DIR / "test_runtime_state_lint_e2e.py",
    HARNESS_DIR / "test_no_rtti_lint_e2e.py",
    # No natpy run: every macro of the host toolchain's prelude is a name the code generator renames.
    HARNESS_DIR / "test_reserved_macros_e2e.py",
    # Shared libraries end to end: two shared bundles and the shared stdlib linked into a program (shared-libraries.md).
    HARNESS_DIR / "test_library_bundle_shared_e2e.py",
    # C and C++ hosts of shared libraries: their entry points, entry function and --host-flags (shared-libraries.md §3d).
    HARNESS_DIR / "test_shared_host_e2e.py",
    # `-c` twice, with and without --lib-name: the export macros and header singletons of shared-libraries.md §3a.
    HARNESS_DIR / "test_export_macros_e2e.py",
    # Same shape again: asserts the S5.5 refcount-elision analysis
    # (src/analysis/) builds the CFG / move / borrow facts later phases need.
    HARNESS_DIR / "test_refcount_analysis_e2e.py",
    # Same shape again: refcount-elision Phase 3c -- frozen regions hoist list storage, drop provable bounds checks
    # and borrow `x = L[k]` locals (tests/cases/refcount_frozen_regions.py runs the same functions).
    HARNESS_DIR / "test_frozen_region_e2e.py",
    # Same shape again: Phase 3c element stores -- a region writing a list of plain data keeps it hoisted, through a
    # mutable `begin()` (tests/cases/refcount_frozen_plain_stores.py runs the same functions).
    HARNESS_DIR / "test_frozen_plain_store_e2e.py",
    # Same shape again: Phase 3d -- guarded indexes behind one `C <= len(L)` test and unrolled constant loops
    # (tests/cases/refcount_frozen_guarded.py runs the same functions).
    HARNESS_DIR / "test_frozen_guarded_e2e.py",
    # Same shape again: Phase 3e -- function-frozen lists read their storage once, after the binding
    # (tests/cases/refcount_function_frozen_lists.py runs the same functions).
    HARNESS_DIR / "test_function_frozen_e2e.py",
    # Same shape again: Phases 3e-3g -- arrays, byte sequences, field chains and `while` regions, box guards, loop-safe
    # calls and the allocations removed (tests/cases/refcount_frozen_sequences.py runs the same functions).
    HARNESS_DIR / "test_frozen_sequences_e2e.py",
    # Same shape again: expressions lowered without an object or a call of their own; each fixture it reads also runs.
    HARNESS_DIR / "test_direct_lowerings_e2e.py",
    # Codegen-property check of where the `await` of a conditional operand stands (async.md §5).
    HARNESS_DIR / "test_await_in_place_e2e.py",
    # -fnative-numbers across bundle boundaries: no interface or flavor change, each side keeps its own arithmetic.
    HARNESS_DIR / "test_native_numbers_bundle_e2e.py",
    # Same shape again: fixed tuple and @value_type parameters are `const T&`, copied by the callee that writes them and
    # by the caller whose argument the call could change (tests/cases/aggregate_param_passing.py runs the same code).
    HARNESS_DIR / "test_aggregate_params_e2e.py",
    # Same shape again: S5.10 -- plain arithmetic where int locals are known to stay within 64 bits
    # (tests/cases/int_arithmetic_fits.py and int_arithmetic_wraps_native.py run the same functions).
    HARNESS_DIR / "test_local_ints_e2e.py",
    # Same shape again: plain arithmetic in the indexes a region's entry guard covers
    # (tests/cases/refcount_frozen_index_arithmetic.py runs the same functions).
    HARNESS_DIR / "test_index_arithmetic_e2e.py",
    # Same shape again: the S5.7 noexcept verdicts and the emitted noexcept they decide.
    HARNESS_DIR / "test_noexcept_inference_e2e.py",
    # Same shape again: the S5.8 store-effects summaries and the field / module-variable reads they pin.
    HARNESS_DIR / "test_store_effects_e2e.py",
    # Same shape again: asserts the exact set of definite-assignment
    # (S5.4b) diagnostics -- possibly-unbound / unbound reads and the shapes
    # that must stay silent.
    HARNESS_DIR / "test_definite_assignment_e2e.py",
    # Same shape again: the exact set of static type-check (S5) diagnostics --
    # ill-typed flows/expressions/names rejected, the well-typed ones silent.
    HARNESS_DIR / "test_type_check_e2e.py",
    # Every source type into every target type through every kind of slot: S5 reports exactly the ill-typed flows,
    # and the well-typed ones compile.
    HARNESS_DIR / "test_assignability_matrix_e2e.py",
    # Project mode (pyproject.toml variants, wheels, libraries consumed from a
    # venv tree): one aggregated script, and one that links a stdlib flavor, so
    # it gets the mode flags like the bundle scripts do.
    HARNESS_DIR / "test_project_mode_e2e.py",
    # The stdlib's Xbox recipes (clang-cl): payloads, a game on them, and what its program imports and executes
    # (skipped unless --windows-toolchain clang-cl with the GDK).
    HARNESS_DIR / "test_clangcl_xbox_e2e.py",
    # How a compiled program ends: a returned status, an escaping exception (reported, exit 1) and sys.exit, with
    # atexit callbacks run in every case. Links a stdlib flavor.
    HARNESS_DIR / "test_program_exit_e2e.py",
    # Non-ASCII text in paths and in source: classic and project-mode builds
    # under a directory no single-byte code page can spell, JSON diagnostics,
    # the parser's encoding errors. Links a stdlib flavor too.
    HARNESS_DIR / "test_non_ascii_e2e.py",
    # Whole builds driven through stand-in compilers: the command lines of toolchains this host lacks, what a failing
    # one reports, and files natpy cannot write (skipped on Windows).
    HARNESS_DIR / "test_driver_toolchains_e2e.py",
    # The driver's front end and the modes that build nothing: no toolchain at all.
    HARNESS_DIR / "test_driver_front_end_e2e.py",
]

# Scripts whose independent parts (`--part K/N`, bundle_e2e_common.selected_part) run as jobs of their own, each in its
# own work directory: the script's whole run would otherwise be the harness's longest job. N is the script's own count.
E2E_PARTS = {
    "test_project_mode_e2e": 4,
    "test_library_bundle_shared_e2e": 2,
}
# Scripts that link the tree's `o0` stdlib bundle (--stdlib-bundle) instead of building one.
_STDLIB_BUNDLE_SCRIPTS = ("test_stdlib_bundle_e2e", "test_library_bundle_flavors_e2e")
SHIM_DIR = REPO_ROOT / "runtime" / "python"

# ANSI colors (disabled when stdout is not a TTY).
_TTY = sys.stdout.isatty()
def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _TTY else text
PASS = _c("32", "PASS")
FAIL = _c("31", "FAIL")
SKIP = _c("33", "SKIP")


# Memory-model backends (docs/01-type-system/memory-model.md): the default
# SGCL-backed garbage collector ("gc") and the --no-gc intrusive-refcounting
# opt-out. Both backends emit identical C++ from the compiler's S0-S6 stages
# (natpy_rt/object.h macro-selects the implementation, not codegen) -- only
# the S7 backend invocation differs -- so fixtures whose effective stage
# never reaches S7 (error fixtures, --check, -c/emit) are backend-agnostic
# and only need to run once; see backends_for() below.
BACKENDS = ("gc", "no-gc")

_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._-]")
def _sanitize(name: str) -> str:
    """Replace any char outside [A-Za-z0-9._-] with ``_``.

    Fixture names from directives.py are already simple (e.g.
    ``augmented_assignment``), so this is defensive. Note that ``fx.main`` is a
    dotted module name (``.`` is a valid filename char) and is NOT passed through
    here.
    """
    return _SANITIZE_RE.sub("_", name)


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #
CASES_AGGREGATE_NAME = "cases_aggregate"
CASES_AGGREGATE_MAIN = "cases_aggregate_main"


def build_cases_aggregate_fixture(cases_dir: Path, workdir: Path) -> tuple[Fixture, list[Fixture]]:
    """Bundle every ``kind=case expect=run`` file under ``cases/`` into one
    compiled program instead of one compiler invocation per file (testing.md
    §5): each such file already just registers a batch of ``test_*() -> None``
    functions via its own ``test_discovery(registry)``, so compiling and
    linking them all together, once per memory-model backend, replaces what
    used to be one `natpy` invocation *per file per backend*.

    Returns the single aggregate ``Fixture`` plus the list of individual
    fixtures (``kind=case`` with a lower ``expect``, or ``kind=native-only``)
    that stay on the old one-file-one-invocation path -- they're cheap
    already (capped below `build`/`run`, or have no CPython oracle at all)
    and structurally don't fit the bundle (no `test_discovery` to call, or
    not CPython-importable).
    """
    bundled: list[str] = []
    bundled_paths: list[Path] = []
    leftover: list[Fixture] = []
    for path in sorted(cases_dir.glob("*.py")):
        if not has_directive_header(path):
            continue  # support module (test_registry.py), not a fixture
        fx = parse_case_file(path)
        if fx.kind == "case" and fx.expect == "run" and not fx.natpy_flags:
            bundled.append(fx.main)
            bundled_paths.append(path)
        else:
            leftover.append(fx)

    # `natpy` resolves a bare `import x` only when `x.py` is either passed
    # explicitly on the command line or reachable via a *directory* argument
    # it scans (`-I` alone does not add a module to the compile the way a
    # C/C++ include search path would -- confirmed empirically: `-I cases_dir`
    # plus a single explicit entry file does not resolve sibling
    # `import case_module`). So the bundle can't reuse `cases_dir` directly
    # (it also holds check/emit-capped and native-only fixtures that must
    # NOT be swept into this compile -- the native-only ones aren't even
    # valid outside their own cython.* environment). Instead, copy exactly
    # the bundled modules plus test_registry.py into a fresh generated
    # directory alongside the generated entry module, and pass that whole
    # directory positionally (`is_project=True`) so the compiler's own
    # directory-scan discovers precisely this set.
    gen_dir = workdir / "generated"
    if gen_dir.exists():
        shutil.rmtree(gen_dir)
    gen_dir.mkdir(parents=True)
    for path in bundled_paths:
        (gen_dir / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    (gen_dir / "test_registry.py").write_text(
        (cases_dir / "test_registry.py").read_text(encoding="utf-8"), encoding="utf-8")

    gen_file = gen_dir / f"{CASES_AGGREGATE_MAIN}.py"
    lines = ["from __future__ import annotations"]
    lines.append("from test_registry import ITestRegistry, TestRegistry")
    for mod in bundled:
        lines.append(f"import {mod}")
    lines.append("")
    lines.append("")
    lines.append("def __main__() -> int:")
    lines.append("    registry: TestRegistry = TestRegistry()")
    for mod in bundled:
        lines.append(f"    {mod}.test_discovery(registry)")
    lines.append("    return registry.summary()")
    gen_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    aggregate = Fixture(
        name=CASES_AGGREGATE_NAME,
        kind="case",
        expect="run",
        entry=gen_file,
        main=CASES_AGGREGATE_MAIN,
        source_paths=[gen_dir],
        summary=f"bundled run of every kind=case expect=run tests/cases/*.py fixture ({len(bundled)} modules) "
                 "in one compiled binary per backend",
        exercises=["04-compiler-internals/testing.md"],
        is_project=True,
    )
    return aggregate, leftover


def discover(tests_dir: Path, workdir: Path | None = None) -> list[Fixture]:
    fixtures: list[Fixture] = []
    if workdir is None:
        # --oracle-only and other callers that never touch the compiler
        # still need a discovery list (e.g. listing fixture names); fall
        # back to a throwaway generated dir in that case.
        workdir = tests_dir.parent / ".natpy-test-work"
    cases_dir = tests_dir / "cases"
    if cases_dir.is_dir():
        aggregate, leftover = build_cases_aggregate_fixture(cases_dir, workdir)
        fixtures.append(aggregate)
        fixtures.extend(leftover)
    for path in sorted((tests_dir / "errors").glob("*.py")):
        fixtures.append(parse_case_file(path))
    for toml in sorted((tests_dir / "multi").glob("*/natpy-test.toml")):
        fixtures.append(parse_project_file(toml))
    return fixtures


# --------------------------------------------------------------------------- #
# TESTRESULT/SUMMARY line parsing (the ITestRegistry runner's stdout
# protocol, tests/cases/test_registry.py) -- lets the harness report
# per-sub-test pass/fail even though the whole tests/cases/ suite now
# compiles and runs as a single fixture.
# --------------------------------------------------------------------------- #
_TESTRESULT_RE = re.compile(r"^TESTRESULT (\S+) (PASS|FAIL)$", re.MULTILINE)


def parse_test_results(stdout: str) -> tuple[int, int, list[str]]:
    passed = failed = 0
    failed_names: list[str] = []
    for name, status in _TESTRESULT_RE.findall(stdout):
        if status == "PASS":
            passed += 1
        else:
            failed += 1
            failed_names.append(name)
    return passed, failed, failed_names


# --------------------------------------------------------------------------- #
# Oracle (CPython) execution
# --------------------------------------------------------------------------- #
def _shard_env(env: dict[str, str], shard: tuple[int, int] | None) -> dict[str, str]:
    """`env` running shard (i, n) of a test registry's tests (tests/cases/test_registry.py), or all of them."""
    env.pop("NATPY_TEST_SHARD", None)
    if shard is not None:
        env["NATPY_TEST_SHARD"] = f"{shard[0]}/{shard[1]}"
    return env


def oracle_run(fx: Fixture, shard: tuple[int, int] | None = None) -> tuple[int, str, float]:
    env = _shard_env(os.environ.copy(), shard)
    # Text is UTF-8 in a NatPy program on every platform; CPython before 3.15 uses the ANSI code page on Windows.
    env.pop("PYTHONIOENCODING", None)
    env["PYTHONUTF8"] = "1"
    paths = [str(SHIM_DIR)] + [str(p) for p in fx.source_paths]
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    _t0 = time.monotonic()
    # Module top level is declarations-only (modules.md §6): merely
    # importing the fixture must not run its behavior. Import it under its
    # real dotted module name (fx.main) -- not "__main__", which is what
    # CPython gives a script merely *run* this way, an existing mismatch
    # with NatPy's own module naming (a compiled NatPy module is always
    # under its real name, never "__main__") -- then, if it declares one,
    # call the `__main__() -> int` explicitly and use its return value as
    # the process exit code, exactly like the compiled binary's bootstrap
    # main() (emit_bootstrap.cpp). A `case` fixture capped below `run`
    # (`expect=check`/`emit`/`build`) is never required to declare
    # `__main__` at all -- it's pure declarations, and "imported cleanly"
    # is itself the oracle's whole job for those; importing it is already
    # exit 0, same as the pre-__main__ "ran the script, nothing executed"
    # baseline.
    # Real CPython's `typing.cast` is a pure static-analysis no-op (returns
    # its value unchanged, never checks anything) -- but NatPy's compiled
    # `typing.cast(T, o)` is a genuine runtime-checked downcast/unbox that
    # raises `ValueError` on a mismatch (checker.cpp's bare-`cast` intrinsic,
    # emit_source.cpp's `natpy_cast_object<T>` lowering). A fixture that
    # exercises the failure path (tests/cases/tuples.py, .../builtins_sequence.py)
    # needs the oracle side to match, so `typing.cast` is monkeypatched here
    # -- after `import typing` but before importing the fixture module, so
    # a fixture's own `from typing import cast` picks up the checked version
    # -- rather than shadowing the whole `typing` module with a stub file
    # (which would have to re-implement or proxy every other real `typing`
    # name fixtures already rely on today).
    # A fixture's own module shadows a stdlib one of the same name, as it does
    # in natpy (module-resolution.md §2). On CPython that holds only for a
    # stdlib module found on `sys.path`: one compiled into the interpreter is
    # found by `BuiltinImporter` before any path is searched. Which modules
    # are compiled in depends on the build -- python.org's macOS CPython loads
    # `math` from `lib-dynload/`, the python-build-standalone one `uv` installs
    # (CI's oracle) has it built in -- so `tests/multi/project_math_shadows_stdlib`
    # passed on one and imported the real `math` on the other. A finder ahead
    # of `BuiltinImporter` resolves a built-in module's name against the
    # fixture's own source paths first, so every build sees the project file.
    runner = (
        "import importlib, importlib.machinery, sys, typing\n"
        f"_fixture_paths = {[str(p) for p in fx.source_paths]!r}\n"
        "class _FixtureModulesFirst:\n"
        "    @staticmethod\n"
        "    def find_spec(name, path=None, target=None):\n"
        "        if path is not None or name not in sys.builtin_module_names:\n"
        "            return None\n"
        "        return importlib.machinery.PathFinder.find_spec(name, _fixture_paths)\n"
        "sys.meta_path.insert(0, _FixtureModulesFirst)\n"
        "def _oracle_cast(typ, val):\n"
        "    if not isinstance(val, typ):\n"
        "        name = getattr(typ, '__name__', repr(typ))\n"
        "        raise ValueError(f'cast: object is not a {name}')\n"
        "    return val\n"
        "typing.cast = _oracle_cast\n"
        f"mod = importlib.import_module({fx.main!r})\n"
        "sys.exit(mod.__main__() if hasattr(mod, '__main__') else 0)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", runner],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=RUN_TIMEOUT_SECONDS,
    )
    elapsed = (time.monotonic() - _t0) * 1000
    out = proc.stdout
    if proc.returncode != 0 and proc.stderr:
        # a failing oracle run is reported with its traceback (CI logs are all there is to diagnose an agent-specific failure)
        out = out + "\n--- oracle stderr ---\n" + proc.stderr[-4000:]
    return proc.returncode, out, elapsed


# The CPython oracle's expected output does not depend on the memory-model
# backend (the emitted C++ is identical either way), so a fixture that runs
# under both backends should only invoke CPython once. Guarded by a lock
# since both backend jobs for the same fixture can race into this on the
# thread pool; a rare double-run on that race is harmless (idempotent).
_oracle_cache: dict[str, tuple[int, str, float]] = {}
_oracle_lock = threading.Lock()


def cached_oracle_run(fx: Fixture) -> tuple[int, str, float]:
    with _oracle_lock:
        cached = _oracle_cache.get(fx.name)
    if cached is not None:
        return cached
    result = oracle_run(fx)
    with _oracle_lock:
        _oracle_cache.setdefault(fx.name, result)
        return _oracle_cache[fx.name]


# --------------------------------------------------------------------------- #
# Compiler (natpy) invocation
# --------------------------------------------------------------------------- #
def _inputs_and_includes(fx: Fixture) -> list[str]:
    args: list[str] = []
    for sp in fx.source_paths:
        args += ["-I", str(sp)]
    for d in fx.include_dirs:
        args += ["--include-dir", str(d)]
    if fx.is_project:
        for sp in fx.source_paths:
            args.append(str(sp))
    else:
        args.append(str(fx.entry))
    return args


# Mirrors builder/model.py's BuildMode -> scons_main.py's per-mode
# optimization/LTO flags, so a fixture's generated C++ is compiled with the
# same profile as the natpy binary that's compiling it (passed through via
# --mode when scons_main.py invokes this harness; defaults to local_debug's
# flags for a bare, no-scons invocation). testing is deliberately
# unoptimized -- see BuildMode.TESTING's docstring: a real CI run measured
# -O3 turning MSVC's leg from ~10min to ~1hr for no correctness benefit.
_MODE_FLAGS = {
    "local_debug": ["-O0", "-g"],
    "testing": ["-O0"],
    "retail": ["-O3", "-flto"],
}


# --------------------------------------------------------------------------- #
# Scheduling (testing.md §9)
# --------------------------------------------------------------------------- #
# The aggregate is compiled in unity translation units of this many modules (pipeline.md §7c), and its program runs as
# this many processes, each running a shard of the tests (tests/cases/test_registry.py).
AGGREGATE_UNITY_SIZE = 8
AGGREGATE_SHARDS = 8

# What a job needs at its peak, in MiB, with some margin over what was measured with Clang at -O0. A fixture's build is
# natpy (about 30 MB on a few modules) waiting on one Clang at a time, which peaks around 200 MB on a NatPy translation
# unit; a check is natpy alone, a run a small program. The aggregate's natpy takes about 1.1 GB and its unity units peak
# below 900 MB but average about 250 MB each over the build (4.7 GB in all at -j 16). An end-to-end script runs one
# natpy at a time, over a few modules.
_MEM_CHECK_MB = 100
_MEM_FIXTURE_BUILD_MB = 350
_MEM_AGGREGATE_BASE_MB = 1200
_MEM_AGGREGATE_PER_CPU_MB = 300
_MEM_RUN_MB = 150
_MEM_E2E_BASE_MB = 400
_MEM_E2E_PER_CPU_MB = 250
_MEM_FUZZ_PER_CPU_MB = 250
_MEM_FUZZ_PROGRAMS_PER_CPU_MB = 900  # each builds a program
# An end-to-end script or the fuzzer runs one natpy at a time over a few modules; more CPUs buy them little.
_E2E_MAX_CPUS = 2

# First estimates of a job's duration in seconds, which order the queue (longest first) until a run has measured the
# job; measured durations are kept for the next run beside the compile cache, which outlives the work directory (CI
# empties that after every run), else in the work directory.
_DEFAULT_WEIGHTS = {
    "check": 2.0, "build": 6.0, "aggregate-build": 400.0, "oracle-shard": 20.0, "run-shard": 10.0, "e2e": 60.0,
    "fuzz": 60.0,
    "fuzz_programs": 60.0,
}
_DURATIONS_FILE = "harness-durations.json"

# The program of every fixture links the static stdlib, or its `-shared` twin (shared-libraries.md).
LINKAGES = ("static", "shared")


def _variant_label(backend: str, linkage: str) -> str:
    return backend if linkage == "static" else f"{backend}-sh"


def _extra_flags(args, linkage: str = "static", cpus: int = 1) -> list[str]:
    """The flags of every natpy invocation of a fixture: the mode's, `-j` with the CPUs the scheduler granted the job
    (a single-module fixture has nothing to run in parallel), the linkage and the options of this run."""
    flags = list(_MODE_FLAGS[getattr(args, "mode", None) or "local_debug"])
    flags += ["-j", str(max(1, cpus))]
    if linkage == "shared":
        # The fixture links the shared stdlib and runs with it deployed beside it (shared-libraries.md).
        flags += ["--linkage", "shared"]
    elif getattr(args, "coverage_stdlib", None):
        flags += ["--lib-search", args.coverage_stdlib]
    if args is not None and (getattr(args, 'verbose', False) or getattr(args, 'verbose_failfast', False)):
        flags.append("-v")
    if args is not None and getattr(args, 'windows_toolchain', None):
        flags += ["--windows-toolchain", args.windows_toolchain]
    if args is not None:
        flags += list(getattr(args, "natpy_flag", None) or [])
    return flags


def _build_flags(args, fx: Fixture) -> list[str]:
    """The flags of a fixture build only: the linker, the compile cache the run shares (pipeline.md §7b), and unity
    translation units for the aggregate, whose hundreds of modules otherwise each pay for the stdlib headers they
    include."""
    flags = list(linker.NATPY_FLAGS)
    if getattr(args, "compile_cache", None):
        flags += ["--compile-cache", str(args.compile_cache)]
    if fx.name == CASES_AGGREGATE_NAME:
        flags += ["--unity-build", str(AGGREGATE_UNITY_SIZE)]
    return flags


def _backend_flag(backend: str) -> list[str]:
    return ["--no-gc"] if backend == "no-gc" else []


def _build_timeout_seconds(args) -> int:
    """Just for avoid running forever on hanging (p.e. on SGCL thread deadlock)."""
    return 2000


def _run_capture(argv: list[str], timeout: int | None, env: dict[str, str] | None = None,
                 cwd: Path | None = None) -> subprocess.CompletedProcess:
    return run_captured(argv, timeout, env, cwd)


def compiler_check(natpy: str, fx: Fixture, args=None) -> subprocess.CompletedProcess:
    argv = [natpy, "--check", "--error-format", "json"] + _extra_flags(args) + fx.natpy_flags + _inputs_and_includes(fx)
    return _run_capture(argv, timeout=RUN_TIMEOUT_SECONDS)


def compiler_emit(natpy: str, fx: Fixture, args=None) -> subprocess.CompletedProcess:
    # -O/-g/-flto come from _extra_flags()'s _MODE_FLAGS, matching whatever
    # --mode this harness run was given (default local_debug's -O0 -g, the
    # cheapest to compile, for a bare no-scons invocation).
    argv = [natpy, "-c", "--error-format", "json"] + _extra_flags(args) + fx.natpy_flags + _inputs_and_includes(fx)
    return _run_capture(argv, timeout=RUN_TIMEOUT_SECONDS)


def _variant_tag(fx: Fixture, backend: str, linkage: str) -> str:
    return f"{_sanitize(fx.name)}-{backend}" + ("-shared" if linkage == "shared" else "")


def compiler_build(natpy: str, cxx: str, fx: Fixture, workdir: Path, backend: str, args, linkage: str = "static",
                   cpus: int = 1) -> tuple[subprocess.CompletedProcess, Path, float]:
    """Builds the fixture's program; returns natpy's process, the program's path and the build's milliseconds."""
    tag = _variant_tag(fx, backend, linkage)
    binary = workdir / (f"prog-{tag}.exe" if os.name == "nt" else f"prog-{tag}")
    emit_dir = workdir / f"emit-{tag}"
    emit_dir.mkdir(parents=True, exist_ok=True)
    argv = [natpy, "-o", str(binary), "--out-dir", str(emit_dir), "--main", fx.main, "--error-format", "json"]
    argv += _extra_flags(args, linkage, cpus)
    argv += _backend_flag(backend)
    argv += _build_flags(args, fx)
    argv += fx.natpy_flags
    if cxx:
        argv += ["--cxx", cxx]
    argv += _inputs_and_includes(fx)
    t0 = time.monotonic()
    proc = _run_capture(argv, timeout=_build_timeout_seconds(args))
    return proc, binary, (time.monotonic() - t0) * 1000


def _profile_dir(binary: Path) -> Path:
    return binary.with_name(binary.name + ".profile")


def run_binary(binary: Path, shard: tuple[int, int] | None = None) -> tuple[subprocess.CompletedProcess, float]:
    env = _shard_env(os.environ.copy(), shard)
    if "LLVM_PROFILE_FILE" in env:
        # A coverage run: natpy's own profile stays natpy's, and each program has a directory for its processes.
        env["LLVM_PROFILE_FILE"] = str(_profile_dir(binary) / "%4m.profraw")
    t0 = time.monotonic()
    proc = _run_capture([str(binary)], timeout=RUN_TIMEOUT_SECONDS, env=env)
    return proc, (time.monotonic() - t0) * 1000


def collect_coverage(binary: Path, args, linkage: str) -> None:
    """Adds what the program's runs covered of the stdlib and the runtime, and drops its profiles: each is as large as
    the program's counters."""
    profiles = sorted(_profile_dir(binary).glob("*.profraw"))
    if args.program_coverage is not None and linkage == "static" and profiles:
        args.program_coverage.add(coverage_measure.export_program(binary, profiles, args.cxx or "clang++"))
        shutil.rmtree(_profile_dir(binary), ignore_errors=True)


# --------------------------------------------------------------------------- #
# Per-fixture checks
# --------------------------------------------------------------------------- #
def effective_stage_for(fx: Fixture, args) -> str:
    """The pipeline stage this fixture actually drives, capped at --max-stage.

    Returns "below-check" if even --check is out of reach at this --max-stage.
    """
    max_i = STAGES.index(args.max_stage)
    if max_i < STAGES.index("check"):
        return "below-check"
    effective_stage_index = min(fx.stage_index(), max_i)
    return STAGES[effective_stage_index]


def backends_for(fx: Fixture, args) -> list[str]:
    """Which memory-model backend(s) a fixture needs to run under.

    Both backends emit identical C++ through S6; only the S7 backend
    invocation differs (see BACKENDS' comment above). So error fixtures and
    anything capped at --check/-c never reach S7 and only need one
    (arbitrary) representative run -- duplicating those would just re-run
    the exact same natpy invocation twice for no signal.
    """
    if args.oracle_only or fx.kind in ("error", "native-only"):
        return [BACKENDS[0]]
    stage = effective_stage_for(fx, args)
    if stage in ("check", "emit", "below-check"):
        return [BACKENDS[0]]
    return list(BACKENDS)


def variants_for(fx: Fixture, args) -> list[tuple[str, str]]:
    """The (backend, linkage) pairs a fixture runs under.

    `--linkage shared` runs the whole battery against the shared stdlib. `--shared-subset` adds, to the static battery,
    one shared run (default backend) of every fixture whose program is built: what the shared stdlib can break is a
    symbol that does not cross the library boundary, which the programs built show and a rejected or checked-only
    fixture cannot.
    """
    backends = backends_for(fx, args)
    if args.linkage == "shared":
        return [(backend, "shared") for backend in backends]
    variants = [(backend, "static") for backend in backends]
    if (args.shared_subset and not args.oracle_only and fx.kind != "error"
            and effective_stage_for(fx, args) in ("build", "run")):
        variants.append((BACKENDS[0], "shared"))
    return variants


def _judge_run(code: int, out: str, err: str, build_failed: bool, orc_out: str | None,
               timing: str) -> tuple[str, str, str]:
    """(status, detail, full output) of a built program's run against the oracle's stdout (None: no oracle)."""
    passed_n, failed_n, failed_names = parse_test_results(out)
    if code != 0:
        # build_failed: `code`/`out`/`err` are natpy's own compile/link failure, not the program's; both streams are
        # combined, since --error-format json sends the diagnostic to stdout.
        label = "natpy build" if build_failed else "binary"
        combined = (out.strip() + "\n" + err.strip()).strip()
        full = f"{label} exited {code}:\n{combined}"
        if failed_names:
            full += "\n\nFailing sub-tests:\n" + "\n".join(f"  {n}" for n in failed_names)
        return FAIL, f"{label} exited {code}: {combined[:200]}", full
    if orc_out is not None and out != orc_out:
        full = f"stdout differs between CPython and the binary\n\n--- Oracle output ---\n{orc_out}\n\n--- Binary output ---\n{out}"
        if failed_names:
            full += "\n\nFailing sub-tests:\n" + "\n".join(f"  {n}" for n in failed_names)
        return FAIL, "stdout differs between CPython and the binary", full
    sub_detail = f"  {passed_n}/{passed_n + failed_n} sub-tests" if (passed_n or failed_n) else ""
    return PASS, ("differential ok" if orc_out is not None else "native ok") + sub_detail + "  " + timing, ""


def _oracle_failure(orc_code: int, orc_out: str) -> tuple[str, str, str]:
    _, _, failed_names = parse_test_results(orc_out)
    detail = f"oracle (CPython) exited {orc_code}"
    full = orc_out
    if failed_names:
        detail += f" ({len(failed_names)} sub-test(s) failed)"
        full = "Failing sub-tests:\n" + "\n".join(f"  {n}" for n in failed_names) + "\n\n" + orc_out
    return FAIL, detail, full


def run_fixture(fx: Fixture, args, backend: str, linkage: str = "static", cpus: int = 1) -> tuple[str, str, str]:
    """Return (status, detail, full_output): the full stdout/stderr of the failing step, or the empty string."""
    max_i = STAGES.index(args.max_stage)

    # Error fixtures: assert the compiler rejects with the expected message.
    # Most error-stages (parse/graph/resolve/check) are caught by S0-S5 alone,
    # so --check (never reaching S7) is enough and backend-agnostic (see
    # backends_for). `error-stage = "build"` is the one exception: some
    # rejections (e.g. the deep-inheritance super().__init__() forwarding
    # `#error` guard in emit_source.cpp) are only detectable once codegen has
    # run and the emitted C++ is actually compiled (S7) -- --check can't see
    # them, so those fixtures drive a real (single-backend) build instead.
    if fx.kind == "error":
        if args.oracle_only:
            return SKIP, "needs the compiler (error fixture)", ""
        if max_i < STAGES.index("check"):
            return SKIP, "below max-stage", ""
        if fx.error_stage == "build":
            if max_i < STAGES.index("build"):
                return SKIP, "below max-stage", ""
            proc, _, _ = compiler_build(args.natpy, args.cxx, fx, args.workdir, backend, args, linkage, cpus)
        else:
            proc = compiler_check(args.natpy, fx, args)
        full = (proc.stdout + proc.stderr).strip()
        if proc.returncode == 0:
            return FAIL, "expected a compile error, but it compiled", full
        blob = full.lower()
        missing = [e for e in (fx.expect_errors or ([fx.expect_error] if fx.expect_error else []))
                   if e.lower() not in blob]
        if missing:
            # The diagnostic natpy did give tells a wording difference between toolchains from a capture bug.
            return FAIL, f"diagnostic missing {missing[0]!r}", full
        return PASS, f"rejected ({fx.expect_error})", ""

    if fx.kind not in ("case", "native-only"):
        return FAIL, f"unknown kind '{fx.kind}'", ""

    # Case fixtures are differential (oracle + natpy); native-only ones have no CPython oracle (cython.* modules).
    orc_out: str | None = None
    orc_ms = 0.0
    if fx.kind == "case":
        try:
            orc_code, orc_out, orc_ms = cached_oracle_run(fx)
        except subprocess.TimeoutExpired:
            return FAIL, "oracle timed out", ""
        if orc_code != 0:
            return _oracle_failure(orc_code, orc_out)
        if args.oracle_only:
            return PASS, "oracle ok", ""
    elif args.oracle_only:
        return SKIP, "native-only (no oracle)", ""

    if max_i < STAGES.index("check"):
        return SKIP, "below max-stage (check)", ""
    effective_stage = effective_stage_for(fx, args)
    if effective_stage == "check":
        proc = compiler_check(args.natpy, fx, args)
        if proc.returncode != 0:
            full = (proc.stdout + proc.stderr).strip()
            return FAIL, f"--check failed: {full[:200]}", full
        return PASS, "check ok", ""
    if effective_stage == "emit":
        proc = compiler_emit(args.natpy, fx, args)
        if proc.returncode != 0:
            full = (proc.stdout + proc.stderr).strip()
            return FAIL, f"emit (-c) failed: {full[:200]}", full
        return PASS, "emit ok", ""

    build, binary, build_ms = compiler_build(args.natpy, args.cxx, fx, args.workdir, backend, args, linkage, cpus)
    if build.returncode != 0 and effective_stage == "build":
        full = (build.stdout + build.stderr).strip()
        return FAIL, f"build failed: {full[:200]}", full
    if build.returncode != 0:
        return _judge_run(build.returncode, build.stdout, build.stderr, True, orc_out, "")
    if effective_stage == "build":
        return PASS, "build ok", ""
    run, native_ms = run_binary(binary)
    collect_coverage(binary, args, linkage)
    timing = (f"python: {orc_ms:.0f}ms  " if fx.kind == "case" else "") + f"build: {build_ms:.0f}ms  native: {native_ms:.0f}ms"
    return _judge_run(run.returncode, run.stdout, run.stderr, False, orc_out, timing)


# --------------------------------------------------------------------------- #
# Fuzzing and end-to-end scripts
# --------------------------------------------------------------------------- #
def _script_env(cpus: int) -> dict[str, str]:
    """The environment of a script the harness runs: natpy's default `-j` is the CPUs the job was granted (cli.md
    NATPY_JOBS), and no compile cache, whose hits would change what a script that counts compiles sees."""
    env = os.environ.copy()
    env["NATPY_JOBS"] = str(max(1, cpus))
    for name in ("NATPY_COMPILE_CACHE", "NATPY_TEST_SHARD"):
        env.pop(name, None)
    return env


def _script_result(proc: subprocess.CompletedProcess) -> tuple[str, str, str]:
    output = (proc.stdout or "") + (proc.stderr or "")
    lines = [line for line in output.splitlines() if line.strip()]
    last = lines[-1].strip() if lines else ""
    if proc.returncode != 0:
        return FAIL, f"exited {proc.returncode}: {last[:200]}", output
    return PASS, last[:200], ""


def run_fuzz(natpy: str, count: int, cpus: int) -> tuple[str, str, str]:
    """Runs tests/fuzz/fuzz_frontend.py, a separate script so it stays runnable on its own; its exit code is 0 when it
    found no crash, and its output names a crash's saved mutant and how to reproduce it."""
    env = _script_env(cpus)
    if "LLVM_PROFILE_FILE" in env:
        # What random mutants happen to reach is not covered by a test, and changes from run to run (testing.md §11).
        env["LLVM_PROFILE_FILE"] = os.devnull
    proc = _run_capture(
        [sys.executable, str(FUZZ_SCRIPT), "--natpy", natpy, "-n", str(count), "-j", str(max(1, cpus))],
        timeout=None, env=env, cwd=REPO_ROOT,
    )
    return _script_result(proc)


def run_fuzz_programs(args, cpus: int) -> tuple[str, str, str]:
    """Runs tests/fuzz/fuzz_programs.py over the same few programs every time: a change is judged by what it did, not by
    the luck of a draw. A longer run with other seeds is a command of its own (testing.md §7)."""
    env = _script_env(cpus)
    if "LLVM_PROFILE_FILE" in env:
        env["LLVM_PROFILE_FILE"] = os.devnull
    toolchain_args = ["--windows-toolchain", args.windows_toolchain] if args.windows_toolchain else []
    proc = _run_capture(
        [sys.executable, str(FUZZ_PROGRAMS_SCRIPT), "--natpy", args.natpy, "--cxx", args.cxx, *toolchain_args,
         "--seed", "1", "-n", str(args.fuzz_programs), "-j", str(max(1, cpus)),
         "--out", str(Path(args.workdir) / "fuzz-findings"), *(f"--natpy-flag={flag}" for flag in linker.NATPY_FLAGS)],
        timeout=None, env=env, cwd=REPO_ROOT,
    )
    return _script_result(proc)


def run_e2e_script(script: Path, args, cpus: int, part: tuple[int, int] | None = None) -> tuple[str, str, str]:
    """Runs one LIBRARY_BUNDLE_E2E_SCRIPTS entry, or one `part` (K, N) of it: a multi-invocation scenario
    run_fixture()'s single invocation per project cannot express, folded into this harness's exit code. Its `--workdir`
    is its own subdirectory of the harness's (one per part), so the scripts' builds never collide."""
    toolchain_args = ["--windows-toolchain", args.windows_toolchain] if args.windows_toolchain else []
    ar_args = ["--ar", args.ar] if args.ar else []
    argv = [sys.executable, str(script), "--natpy", args.natpy, *toolchain_args, "--cxx", args.cxx, *ar_args]
    # The bundle, project, program-exit, non-ASCII and store-effects scripts link a stdlib flavor; the analysis
    # scripts run --check/-c.
    if any(word in script.stem for word in ("bundle", "project", "non_ascii", "program_exit", "store_effects")):
        argv.append(f"--mode-flags={' '.join(_MODE_FLAGS[args.mode])}")
    if script.stem in _STDLIB_BUNDLE_SCRIPTS and args.stdlib_bundle:
        argv += ["--stdlib-bundle", args.stdlib_bundle]
    workdir = args.workdir / script.stem
    if part is not None:
        argv += ["--part", f"{part[0]}/{part[1]}"]
        workdir = args.workdir / f"{script.stem}-{part[0]}"
    argv += ["--workdir", str(workdir)]
    try:
        return _script_result(_run_capture(argv, SCRIPT_TIMEOUT_SECONDS, env=_script_env(cpus), cwd=REPO_ROOT))
    except subprocess.TimeoutExpired as expired:
        return FAIL, f"timed out after {SCRIPT_TIMEOUT_SECONDS} s", f"{expired.stdout}{expired.stderr}"


# --------------------------------------------------------------------------- #
# The run
# --------------------------------------------------------------------------- #
class Reporter:
    """Prints each result as its job completes, one whole block at a time, and keeps the tallies."""

    def __init__(self, failfast: bool) -> None:
        self._lock = threading.Lock()
        self.failfast = failfast
        self.stop = threading.Event()
        self.tallies: dict[str, list[int]] = {}
        self.failures: list[str] = []
        self.runs = 0

    def report(self, status: str, variant: str, kind: str, name: str, elapsed_ms: float, detail: str,
               full: str = "") -> None:
        with self._lock:
            print(f"{status}  [{variant:8}] [{kind:5}] {name:32} {elapsed_ms:8.1f}ms  {detail}")
            tally = self.tallies.setdefault(variant, [0, 0, 0])
            self.runs += 1
            if status == PASS:
                tally[0] += 1
            elif status == FAIL:
                tally[1] += 1
                self.failures.append(f"{name} [{variant}]")
                print(f"\n{'=' * 72}\nFAIL: {name} [{variant}]\n{'=' * 72}\n{full}\n{'=' * 72}\n")
                if self.failfast:
                    self.stop.set()
            else:
                tally[2] += 1
            sys.stdout.flush()


class AggregatePlan:
    """The aggregate's jobs: one oracle run per shard, one build per variant, and one run per shard and variant
    submitted once both the shard's oracle and the variant's program are there."""

    def __init__(self, fx: Fixture, args, reporter: Reporter, scheduler: Scheduler, make_job) -> None:
        self.fx = fx
        self.args = args
        self.reporter = reporter
        self.scheduler = scheduler
        self.make_job = make_job
        self._lock = threading.Lock()
        self.oracle: dict[int, str] = {}
        self.programs: dict[tuple[str, str], Path] = {}
        self.shards_left: dict[tuple[str, str], int] = {}

    def oracle_job(self, shard: int):
        def run(cpus: int) -> None:
            t0 = time.monotonic()
            if self.reporter.stop.is_set():
                return
            name = f"{self.fx.name}[{shard + 1}/{AGGREGATE_SHARDS}]"
            try:
                code, out, _ = oracle_run(self.fx, (shard, AGGREGATE_SHARDS))
            except subprocess.TimeoutExpired:
                self.reporter.report(FAIL, "python", "case", name, (time.monotonic() - t0) * 1000, "oracle timed out")
                return
            if code != 0:
                status, detail, full = _oracle_failure(code, out)
                self.reporter.report(status, "python", "case", name, (time.monotonic() - t0) * 1000, detail, full)
                return
            if self.args.oracle_only:
                self.reporter.report(PASS, "python", "case", name, (time.monotonic() - t0) * 1000, "oracle ok")
                return
            with self._lock:
                self.oracle[shard] = out
                ready = list(self.programs.items())
            for variant, program in ready:
                self._submit_run(variant, program, shard)

        return self.make_job(f"{self.fx.name}[oracle {shard + 1}/{AGGREGATE_SHARDS}]", "oracle-shard", run,
                             mem_base_mb=_MEM_RUN_MB)

    def build_job(self, backend: str, linkage: str, cpus_share: int):
        label = _variant_label(backend, linkage)

        def run(cpus: int) -> None:
            if self.reporter.stop.is_set():
                return
            build, program, build_ms = compiler_build(self.args.natpy, self.args.cxx, self.fx, self.args.workdir,
                                                      backend, self.args, linkage, cpus)
            if build.returncode != 0:
                status, detail, full = _judge_run(build.returncode, build.stdout, build.stderr, True, None, "")
                self.reporter.report(status, label, "proj", f"{self.fx.name}[build]", build_ms, detail, full)
                return
            self.reporter.report(PASS, label, "proj", f"{self.fx.name}[build]", build_ms, f"build ok on {cpus} CPU(s)")
            with self._lock:
                self.programs[(backend, linkage)] = program
                self.shards_left[(backend, linkage)] = AGGREGATE_SHARDS
                ready = list(self.oracle)
            for shard in ready:
                self._submit_run((backend, linkage), program, shard)

        return self.make_job(f"{self.fx.name}[{label} build]", "aggregate-build", run,
                             cpus_min=max(1, cpus_share // 2), cpus_max=cpus_share,
                             mem_base_mb=_MEM_AGGREGATE_BASE_MB, mem_per_cpu_mb=_MEM_AGGREGATE_PER_CPU_MB)

    def _submit_run(self, variant: tuple[str, str], program: Path, shard: int) -> None:
        label = _variant_label(*variant)
        name = f"{self.fx.name}[{shard + 1}/{AGGREGATE_SHARDS}]"

        def run(cpus: int) -> None:
            if self.reporter.stop.is_set():
                return
            proc, native_ms = run_binary(program, (shard, AGGREGATE_SHARDS))
            status, detail, full = _judge_run(proc.returncode, proc.stdout, proc.stderr, False, self.oracle[shard],
                                              f"native: {native_ms:.0f}ms")
            self.reporter.report(status, label, "proj", name, native_ms, detail, full)
            with self._lock:
                self.shards_left[variant] -= 1
                last = self.shards_left[variant] == 0
            if last:
                collect_coverage(program, self.args, variant[1])

        self.scheduler.submit(self.make_job(f"{self.fx.name}[{label} {shard + 1}/{AGGREGATE_SHARDS}]", "run-shard",
                                            run, mem_base_mb=_MEM_RUN_MB))


def _aggregate_cpu_share(cpus: int, memory_mb: int, builds: int) -> int:
    """The CPUs each of the aggregate's builds asks for. They head the queue, and natpy's -j is fixed when it starts:
    as many builds as the memory holds start together, sharing the CPUs, and the others follow as those finish. A
    quarter of the memory is left to the small jobs that fill the CPUs a build leaves idle (its front end, its link)."""
    for together in range(max(1, builds), 0, -1):
        share = max(1, -(-cpus // together))
        need = _MEM_AGGREGATE_BASE_MB + _MEM_AGGREGATE_PER_CPU_MB * share
        if together * need <= memory_mb * 3 // 4:
            return share
    return cpus


# --------------------------------------------------------------------------- #
# A part of the battery (testing.md §9)
# --------------------------------------------------------------------------- #
# What a job costs, in CPU seconds on a CI runner. Only the balance between the parts depends on it.
_PART_COSTS = {
    "cases_aggregate[gc]": 1550.0, "cases_aggregate[no-gc]": 1300.0, "cases_aggregate[gc-sh]": 1000.0,
    "fuzz_programs": 400.0, "fuzz_frontend": 30.0,
    "test_library_bundle_flavors_e2e": 100.0, "test_type_check_e2e": 100.0, "test_incremental_e2e": 90.0,
    "test_assignability_matrix_e2e": 65.0, "test_driver_toolchains_e2e": 60.0,
}
_PART_E2E_COST = 20.0
_PART_BUILD_COST = 6.0
_PART_CHECK_COST = 0.1
# The last part also builds and runs the C++ unit tests (builder/scons_main.py).
_PART_UNIT_TESTS_COST = 500.0


def parse_part(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", text)
    if match is None or int(match[1]) > int(match[2]):
        raise argparse.ArgumentTypeError(f"expected K/N with 1 <= K <= N, not {text!r}")
    return int(match[1]), int(match[2])


def split_jobs(costs: dict[str, float], count: int) -> dict[str, int]:
    """The part, from 1, of every job: each goes to the part with least to do so far, the costliest first. It depends on
    the names and the costs alone, so the machines that run one part each agree on it."""
    loads = [0.0] * count
    if count > 1:
        loads[-1] = _PART_UNIT_TESTS_COST
    parts: dict[str, int] = {}
    for name in sorted(costs, key=lambda n: (-_PART_COSTS.get(n, costs[n]), n)):
        lightest = loads.index(min(loads))
        loads[lightest] += _PART_COSTS.get(name, costs[name])
        parts[name] = lightest + 1
    return parts


def _load_durations(directory: Path) -> dict[str, float]:
    try:
        data = json.loads((directory / _DURATIONS_FILE).read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_durations(directory: Path, durations: dict[str, float]) -> None:
    path = directory / _DURATIONS_FILE
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(durations, indent=0, sort_keys=True), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        pass


def _default_compile_cache() -> Path:
    return Path(os.environ.get("NATPY_COMPILE_CACHE") or Path.home() / ".cache" / "natpy" / "compile-cache")


def _share_compile_cache(path: Path, limit_mb: int):
    """Holds a shared lock beside the cache until this process ends, and empties the cache only when no other run
    holds one: a precompiled header must not disappear under a compile. Windows has no such lock and no shared runs."""
    if fcntl is None:
        _limit_compile_cache(path, limit_mb)
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(path.parent / (path.name + ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _limit_compile_cache(path, limit_mb)
    except OSError:
        pass
    fcntl.flock(lock, fcntl.LOCK_SH)
    return lock


def _limit_compile_cache(path: Path, limit_mb: int) -> None:
    """Empties the compile cache when it holds more than `limit_mb`. The cache keeps no access record to evict by (a
    file's times decide nothing, AGENTS.md rule 11), so it is emptied whole and refills with what this run compiles."""
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass
    if total > limit_mb * 1024 * 1024:
        print(f"compile cache {path}: {total // (1024 * 1024)} MiB is over {limit_mb} MiB, emptied")
        shutil.rmtree(path, ignore_errors=True)


def main() -> int:
    # diagnostics are UTF-8; a cp1252 console (Windows CI) would otherwise mangle or reject them
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    # natpy styles a pipe only when a variable forces it (cli.md --color); every script here reads plain output.
    for name in ("CLICOLOR_FORCE", "FORCE_COLOR"):
        os.environ.pop(name, None)
    # Every natpy run here checks its typed IR as well (conversion-ir.md §4).
    os.environ.setdefault("NATPY_VERIFY_IR", "1")

    ap = argparse.ArgumentParser(description="Run the NatPy fixture battery.")
    ap.add_argument("--natpy", help="path to the natpy compiler executable")
    ap.add_argument("--cxx", default="", help="C++ compiler for the build/run tiers")
    ap.add_argument("--ar", default="", help="archiver (e.g. llvm-ar) for the library-bundle e2e suite's --emit library")
    ap.add_argument("--windows-toolchain", choices=["mingw", "msvc", "clang-cl"], default=None,
                    help="Windows-only: forwarded to every natpy invocation as "
                         "--windows-toolchain (default: unset, natpy's own default applies)")
    ap.add_argument("--natpy-flag", action="append", default=[], metavar="FLAG",
                    help="an extra flag passed to every natpy invocation of the fixtures (repeatable), e.g. "
                         "--natpy-flag=-fno-store-effect-pins to run a subset under an option")
    ap.add_argument("--max-stage", default="run", choices=STAGES[:-1],
                    help="highest pipeline stage to assert (default: run)")
    ap.add_argument("--oracle-only", action="store_true",
                    help="run only the CPython reference oracle (no compiler needed)")
    ap.add_argument("--filter", default="*", help="glob over fixture names")
    ap.add_argument("--tests-dir", default=str(TESTS_DIR), help="tests/ directory")
    ap.add_argument("-j", "--jobs", type=int, default=0,
                    help="CPUs the run may use at once (default: every CPU this process may run on)")
    ap.add_argument("--memory-budget", type=int, default=0, metavar="MIB",
                    help="memory the run's jobs may use at once, in MiB (default: the physical memory available "
                         "when the run starts, less 1 GiB)")
    ap.add_argument("-v", "--verbose", action="store_true",
                     help="pass -v to every natpy invocation (see cxx_invoke.cpp's "
                          "log_external_command: this prints the exact compiler/linker "
                          "command line natpy spawns, to stderr, for every fixture -- "
                          "unlike -vf, this doesn't imply fail-fast or single-threaded")
    ap.add_argument("-vf", "--verbose-failfast", action="store_true",
                     help="one job at a time, stopping at the first failure, whose output is shown "
                          "(implies --verbose)")
    ap.add_argument("--mode", choices=list(_MODE_FLAGS), default="local_debug",
                     help="optimization/LTO/debug-info flavor for the fixtures' own generated C++ "
                          "(mirrors builder/model.py's BuildMode; passed through by scons_main.py "
                          "so a fixture compiles with the same profile as the natpy binary building "
                          "it -- default local_debug for a bare, no-scons invocation)")
    ap.add_argument("--linkage", choices=list(LINKAGES), default="static",
                     help="link every fixture against the static or the shared stdlib (shared-libraries.md); "
                          "shared turns each fixture into a check that every symbol it uses crosses the library "
                          "boundary")
    ap.add_argument("--shared-subset", action="store_true",
                     help="with --linkage static: also build and run every fixture that builds a program against "
                          "the shared stdlib, under the default backend only")
    ap.add_argument("--compile-cache", default=None, metavar="DIR",
                     help="the compile cache the fixture builds share (pipeline.md §7b; default: $NATPY_COMPILE_CACHE, "
                          "else ~/.cache/natpy/compile-cache)")
    ap.add_argument("--no-compile-cache", action="store_true", help="compile every fixture without a compile cache")
    ap.add_argument("--compile-cache-limit", type=int, default=8192, metavar="MIB",
                     help="empty the compile cache before the run when it holds more than this (default: 8192)")
    ap.add_argument("--stdlib-bundle", default="",
                     help="the `o0` stdlib bundle this natpy's build produced, which test_stdlib_bundle_e2e checks "
                          "and test_library_bundle_flavors_e2e links instead of building their own")
    ap.add_argument("--coverage-stdlib", default="", metavar="DIR",
                     help="link the fixtures of the static battery against the instrumented stdlib bundle in this "
                          "directory (testing.md §11.4)")
    ap.add_argument("--coverage-out", default="", metavar="FILE",
                     help="with --coverage-stdlib: write here what the fixtures' programs covered")
    ap.add_argument("--part", type=parse_part, default=(1, 1), metavar="K/N",
                    help="run only the K-th of the N parts the battery splits into, one per machine; together they are "
                         "the whole battery (testing.md §9)")
    ap.add_argument("--no-fuzz", action="store_true",
                     help="skip the fuzzers, tests/fuzz/fuzz_frontend.py and tests/fuzz/fuzz_programs.py")
    ap.add_argument("--fuzz-programs", type=int, default=8,
                     help="random programs compared with CPython by tests/fuzz/fuzz_programs.py (default: 8)")
    ap.add_argument("--fuzz-count", type=int, default=200,
                     help="mutants for the fuzzing step (default: 200, matching fuzz_frontend.py's own default)")
    ap.add_argument("--no-library-bundle-e2e", action="store_true",
                     help="skip the library-bundle round-trip scripts (--emit library / --lib, LTO, "
                          "chained bundles, --embed-source fallback)")
    ap.add_argument("--workdir", default=None,
                     help="work directory for emitted C++/binaries (default: "
                          f"{REPO_ROOT / '.natpy-test-work'}). Pass a build-specific path "
                          "(e.g. under build/scons/<cache_key>/) when running more than one "
                          "toolchain/flavor combination against the same checkout, so their "
                          "test-work directories don't collide.")
    args = ap.parse_args()

    if not args.oracle_only and not args.natpy:
        ap.error("provide --natpy PATH, or use --oracle-only")
    if args.natpy and Path(args.natpy).is_file():
        # Absolute: Windows does not run a relative path spelled with `/`, and the scripts run from REPO_ROOT.
        args.natpy = str(Path(args.natpy).resolve())

    # Use a stable work directory so emitted C++/binaries persist between
    # invocations: each fixture's out-dir keeps its build state (pipeline.md
    # §7), so an unchanged fixture reuses its objects and link.
    args.workdir = Path(args.workdir) if args.workdir else REPO_ROOT / ".natpy-test-work"
    args.workdir.mkdir(parents=True, exist_ok=True)
    if args.no_compile_cache or args.oracle_only:
        args.compile_cache = None
    else:
        args.compile_cache = Path(args.compile_cache) if args.compile_cache else _default_compile_cache()
        args.compile_cache_lock = _share_compile_cache(args.compile_cache, args.compile_cache_limit)

    args.program_coverage = coverage_measure.Counts() if args.coverage_out else None
    if args.program_coverage is not None:
        os.environ.setdefault("LLVM_PROFILE_FILE", os.devnull)      # natpy's own profile, outside a whole battery

    fixtures = [f for f in discover(Path(args.tests_dir), args.workdir)
                if fnmatch.fnmatch(f.name, args.filter)]

    reporter = Reporter(args.verbose_failfast)
    cpus = 1 if args.verbose_failfast else (args.jobs if args.jobs > 0 else machine_cpus())
    memory_mb = args.memory_budget if args.memory_budget > 0 else default_memory_budget_mb()
    print(f"scheduler: {cpus} CPU(s), {memory_mb} MiB"
          + (f", compile cache {args.compile_cache}" if args.compile_cache else ""))
    sys.stdout.flush()

    durations_dir = args.compile_cache if args.compile_cache else args.workdir
    known = _load_durations(durations_dir)
    measured: dict[str, float] = {}
    measured_lock = threading.Lock()

    def make_job(name: str, category: str, body, cpus_min: int = 1, cpus_max: int = 1, mem_base_mb: int = 256,
                 mem_per_cpu_mb: int = 0) -> Job:
        def run(granted: int) -> None:
            t0 = time.monotonic()
            try:
                body(granted)
            finally:
                with measured_lock:
                    measured[name] = round(time.monotonic() - t0, 2)
        return Job(name=name, run=run, weight=known.get(name, _DEFAULT_WEIGHTS[category]), cpus_min=cpus_min,
                   cpus_max=cpus_max, mem_base_mb=mem_base_mb, mem_per_cpu_mb=mem_per_cpu_mb)

    def on_done(_scheduler: Scheduler, job: Job) -> None:
        if job.error is not None:
            reporter.report(FAIL, "harness", "error", job.name, 0.0, f"{type(job.error).__name__}: {job.error}",
                            "".join(traceback.format_exception(job.error)))

    scheduler = Scheduler(cpus, memory_mb, on_done)

    # Fuzzing and the scripts are skipped under --oracle-only (no natpy binary) and under a narrowed --filter (a targeted
    # debugging run over a few fixtures should not also pay for these).
    whole = not args.oracle_only and args.filter == "*"
    scripts: dict[str, tuple[Path, tuple[int, int] | None]] = {}
    if whole and not args.no_library_bundle_e2e:
        for script in LIBRARY_BUNDLE_E2E_SCRIPTS:
            count = E2E_PARTS.get(script.stem)
            for part in [(k, count) for k in range(1, count + 1)] if count else [None]:
                scripts[script.stem if part is None else f"{script.stem}[{part[0]}/{part[1]}]"] = (script, part)
    costs = {f"{fx.name}[{_variant_label(*variant)}]": _PART_CHECK_COST if fx.kind == "error" else _PART_BUILD_COST
             for fx in fixtures for variant in variants_for(fx, args)}
    costs |= dict.fromkeys(scripts, _PART_E2E_COST)
    if whole and not args.no_fuzz:
        costs |= dict.fromkeys(("fuzz_frontend", "fuzz_programs"), 0.0)
    part_of = split_jobs(costs, args.part[1])

    def is_mine(name: str) -> bool:
        return part_of[name] == args.part[0]

    def fixture_job(fx: Fixture, backend: str, linkage: str) -> Job:
        label = _variant_label(backend, linkage)
        kind = "proj" if fx.is_project else fx.kind
        builds = fx.kind != "error" or fx.error_stage == "build"
        stage = effective_stage_for(fx, args)
        builds = builds and not args.oracle_only and stage in ("build", "run")

        def body(granted: int) -> None:
            t0 = time.monotonic()
            if reporter.stop.is_set():
                return
            try:
                status, detail, full = run_fixture(fx, args, backend, linkage, granted)
            except subprocess.TimeoutExpired as timeout:
                status, detail, full = FAIL, f"timed out: {timeout.cmd}", ""
            reporter.report(status, label, kind, fx.name, (time.monotonic() - t0) * 1000, detail, full)

        return make_job(f"{fx.name}[{label}]", "build" if builds else "check", body,
                        mem_base_mb=_MEM_FIXTURE_BUILD_MB if builds else _MEM_CHECK_MB)

    for fx in fixtures:
        variants = [v for v in variants_for(fx, args) if is_mine(f"{fx.name}[{_variant_label(*v)}]")]
        if not variants:
            continue
        if fx.name == CASES_AGGREGATE_NAME and fx.kind == "case":
            plan = AggregatePlan(fx, args, reporter, scheduler, make_job)
            for shard in range(AGGREGATE_SHARDS):
                scheduler.submit(plan.oracle_job(shard))
            if not args.oracle_only and effective_stage_for(fx, args) == "run":
                share = _aggregate_cpu_share(cpus, memory_mb, len(variants))
                for backend, linkage in variants:
                    scheduler.submit(plan.build_job(backend, linkage, share))
            continue
        for backend, linkage in variants:
            scheduler.submit(fixture_job(fx, backend, linkage))

    if whole:
        if not args.no_fuzz:
            def fuzz_body(granted: int) -> None:
                t0 = time.monotonic()
                if reporter.stop.is_set():
                    return
                status, detail, full = run_fuzz(args.natpy, args.fuzz_count, granted)
                reporter.report(status, "fuzz", "fuzz", "fuzz_frontend", (time.monotonic() - t0) * 1000, detail, full)

            if is_mine("fuzz_frontend"):
                scheduler.submit(make_job("fuzz_frontend", "fuzz", fuzz_body, cpus_max=_E2E_MAX_CPUS,
                                          mem_base_mb=256, mem_per_cpu_mb=_MEM_FUZZ_PER_CPU_MB))

            def fuzz_programs_body(granted: int) -> None:
                t0 = time.monotonic()
                if reporter.stop.is_set():
                    return
                status, detail, full = run_fuzz_programs(args, granted)
                reporter.report(status, "fuzz", "fuzz", "fuzz_programs", (time.monotonic() - t0) * 1000, detail, full)

            if is_mine("fuzz_programs"):
                scheduler.submit(make_job("fuzz_programs", "fuzz_programs", fuzz_programs_body, cpus_max=6,
                                          mem_base_mb=256, mem_per_cpu_mb=_MEM_FUZZ_PROGRAMS_PER_CPU_MB))
        for name, (script, part) in scripts.items():
            def e2e_body(granted: int, script: Path = script, part=part, name: str = name) -> None:
                t0 = time.monotonic()
                if reporter.stop.is_set():
                    return
                status, detail, full = run_e2e_script(script, args, granted, part)
                reporter.report(status, "e2e", "e2e", name, (time.monotonic() - t0) * 1000, detail, full)

            if is_mine(name):
                scheduler.submit(make_job(name, "e2e", e2e_body, cpus_max=_E2E_MAX_CPUS,
                                          mem_base_mb=_MEM_E2E_BASE_MB, mem_per_cpu_mb=_MEM_E2E_PER_CPU_MB))

    started = time.monotonic()
    scheduler.run()
    _save_durations(durations_dir, {**known, **measured})
    if args.program_coverage is not None:
        args.program_coverage.save(Path(args.coverage_out))

    print()
    for variant in sorted(reporter.tallies):
        p, f, s = reporter.tallies[variant]
        print(f"  [{variant:8}] {p} passed, {f} failed, {s} skipped")
    n_pass = sum(t[0] for t in reporter.tallies.values())
    n_fail = sum(t[1] for t in reporter.tallies.values())
    n_skip = sum(t[2] for t in reporter.tallies.values())
    print(f"\n{n_pass} passed, {n_fail} failed, {n_skip} skipped "
          f"({reporter.runs} results over {len(fixtures)} fixtures in {time.monotonic() - started:.0f}s)")
    if reporter.failures:
        print("\nFailed:\n" + "\n".join(f"  {name}" for name in reporter.failures))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
