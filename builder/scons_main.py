from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import SCons.Defaults
from SCons.Script import ARGUMENTS
from SCons.Script import Environment
from SCons.Script import GetOption
from SCons.Script import SetOption
from SCons.Defaults import Copy

from builder import coverage_support
from builder import cpython_ast_support, submodule_support
from builder import mingw_support
from builder import packaging_support
from builder import stdlib_support
from builder.model import build_plan_for_request, run_cmd
from builder.model import BUILD_PLAN_ENV_KEY
from builder.model import BackendKind
from builder.model import BuildMode
from builder.model import BuildRequest
from builder.model import HostPlatform
from builder.model import REQUEST_ENV_KEY
from builder.model import TargetPlatform
from builder.model import ToolchainKind

"""SCons entrypoint for NatPy's build: the `natpy` executable, the stdlib
bundle, the tests and the package, using content-hash change detection
instead of a mtime-based one (see builder/BUILDER.md)."""


# --- natpy compiler executable sources -------------------------------------
NATPY_SOURCES = [
    "src/main.cpp",
    "src/backend/cxx_invoke.cpp",
    "src/backend/vcxproj.cpp",
    "src/cli/args.cpp",
    "src/cli/config.cpp",
    "src/cli/terminal.cpp",
    "src/discovery/module_map.cpp",
    "src/frontend/parser_subprocess.cpp",
    "src/frontend/parser.cpp",
    "src/frontend/ast.cpp",
    "src/frontend/json.cpp",
    "src/frontend/canonical_markers.cpp",
    "src/frontend/outline.cpp",
    "src/frontend/glue_call.cpp",
    "src/frontend/desugar_async.cpp",
    "src/frontend/desugar_enum_cls.cpp",
    "src/frontend/desugar_literal.cpp",
    "src/frontend/desugar_with.cpp",
    "src/frontend/desugar_yield_from.cpp",
    "src/frontend/desugar_del.cpp",
    "src/frontend/desugar_method_alias.cpp",
    "src/frontend/desugar_tstring.cpp",
    "src/frontend/unsupported_syntax.cpp",
    "src/graph/import_graph.cpp",
    "src/graph/conditional_imports.cpp",
    "src/graph/module_refs.cpp",
    "src/sema/types.cpp",
    "src/sema/validate.cpp",
    "src/sema/decorators.cpp",
    "src/sema/interface.cpp",
    "src/sema/interface_io.cpp",
    "src/sema/protocol_tests.cpp",
    "src/sema/variance.cpp",
    "src/sema/binding.cpp",
    "src/sema/checker.cpp",
    "src/sema/match_lowering.cpp",
    "src/sema/operator_rules.cpp",
    "src/sema/settle_conversions.cpp",
    "src/sema/instantiation_growth.cpp",
    "src/sema/generic_dispatch.cpp",
    "src/sema/override_binding.cpp",
    "src/sema/redefinitions.cpp",
    "src/ir/conversion.cpp",
    "src/analysis/conversion_verify.cpp",
    "src/analysis/cfg.cpp",
    "src/analysis/ssa.cpp",
    "src/analysis/liveness.cpp",
    "src/analysis/escape.cpp",
    "src/analysis/shape_verify.cpp",
    "src/analysis/definite_init.cpp",
    "src/analysis/definite_assign.cpp",
    "src/analysis/noexcept_inference.cpp",
    "src/analysis/refcount_elision.cpp",
    "src/analysis/store_effects.cpp",
    "src/analysis/class_cycles.cpp",
    "src/analysis/operand_use.cpp",
    "src/analysis/local_ints.cpp",
    "src/analysis/ownership_verify.cpp",
    "src/diagnostics/render.cpp",
    "src/codegen/type_mapping.cpp",
    "src/codegen/coroutine_bodies.cpp",
    "src/codegen/emit_header.cpp",
    "src/codegen/header_deps.cpp",
    "src/codegen/local_decl_plan.cpp",
    "src/codegen/evaluation_order.cpp",
    "src/codegen/int_range.cpp",
    "src/codegen/emit_source.cpp",
    "src/codegen/cpp_text.cpp",
    "src/codegen/noexcept_check.cpp",
    "src/codegen/emit_bootstrap.cpp",
    "src/codegen/emit_runtime_owner.cpp",
    "src/codegen/emit_library_entry.cpp",
    "src/driver/driver.cpp",
    "src/driver/backend_build.cpp",
    "src/driver/backend_settings.cpp",
    "src/driver/bundle_manifest.cpp",
    "src/driver/bundle_merge.cpp",
    "src/driver/bundle_writer.cpp",
    "src/driver/deployment.cpp",
    "src/driver/host_flags.cpp",
    "src/driver/install_layout.cpp",
    "src/driver/library_bundle.cpp",
    "src/driver/request_checks.cpp",
    "src/driver/vs_project.cpp",
    "src/driver/flavor.cpp",
    "src/driver/bundle_search.cpp",
    "src/driver/incremental.cpp",
    "src/driver/compile_cache.cpp",
    "src/backend/process.cpp",
    "src/package/pep.cpp",
    "src/package/sha256.cpp",
    "src/package/zip_writer.cpp",
    "src/package/wheel.cpp",
    "src/project/pyproject.cpp",
    "src/project/recipe_file.cpp",
    "src/project/git_version.cpp",
    "src/project/lock_check.cpp",
    "src/project/installed_docs.cpp",
    "src/project/umbrella_marker.cpp",
    "src/project/build_environment.cpp",
    "src/project/project_wheels.cpp",
    "src/project/project_mode.cpp",
]

# Native AST bridge glue; needs Py_BUILD_CORE scoped to just this one TU (it
# includes CPython's pycore_* internal headers).
NATPY_NATIVE_PARSER_SOURCE = "src/frontend/parser_native.cpp"

# --- natpy_cpython_ast: curated CPython C subset ----------------------------
CPYTHON_AST_SOURCES_COMMON = [
    "Parser/action_helpers.c",
    "Parser/myreadline.c",
    "Parser/parser.c",
    "Parser/peg_api.c",
    "Parser/pegen.c",
    "Parser/pegen_errors.c",
    "Parser/string_parser.c",
    "Parser/token.c",
    "Parser/lexer/buffer.c",
    "Parser/lexer/lexer.c",
    "Parser/lexer/state.c",
    "Parser/tokenizer/file_tokenizer.c",
    "Parser/tokenizer/helpers.c",
    "Parser/tokenizer/readline_tokenizer.c",
    "Parser/tokenizer/string_tokenizer.c",
    "Parser/tokenizer/utf8_tokenizer.c",
    "Objects/abstract.c",
    "Objects/boolobject.c",
    "Objects/bytes_methods.c",
    "Objects/bytearrayobject.c",
    "Objects/bytesobject.c",
    "Objects/call.c",
    "Objects/capsule.c",
    "Objects/cellobject.c",
    "Objects/classobject.c",
    "Objects/codeobject.c",
    "Objects/complexobject.c",
    "Objects/descrobject.c",
    "Objects/enumobject.c",
    "Objects/exceptions.c",
    "Objects/fileobject.c",
    "Objects/floatobject.c",
    "Objects/frameobject.c",
    "Objects/funcobject.c",
    "Objects/genericaliasobject.c",
    "Objects/genobject.c",
    "Objects/iterobject.c",
    "Objects/listobject.c",
    "Objects/longobject.c",
    "Objects/dictobject.c",
    "Objects/memoryobject.c",
    "Objects/methodobject.c",
    "Objects/moduleobject.c",
    "Objects/namespaceobject.c",
    "Objects/object.c",
    "Objects/obmalloc.c",
    "Objects/odictobject.c",
    "Objects/picklebufobject.c",
    "Objects/rangeobject.c",
    "Objects/setobject.c",
    "Objects/sliceobject.c",
    "Objects/structseq.c",
    "Objects/templateobject.c",
    "Objects/tupleobject.c",
    "Objects/typeobject.c",
    "Objects/typevarobject.c",
    "Objects/unicodectype.c",
    "Objects/unicodeobject.c",
    "Objects/unionobject.c",
    "Objects/weakrefobject.c",
    "Python/_contextvars.c",
    "Python/_warnings.c",
    "Python/Python-ast.c",
    "Python/asdl.c",
    "Python/assemble.c",
    "Python/ast.c",
    "Python/ast_preprocess.c",
    "Python/ast_unparse.c",
    "Python/bltinmodule.c",
    "Python/bootstrap_hash.c",
    "Python/brc.c",
    "Python/ceval.c",
    "Python/ceval_gil.c",
    "Python/codecs.c",
    "Python/codegen.c",
    "Python/compile.c",
    "Python/context.c",
    "Python/critical_section.c",
    "Python/crossinterp.c",
    "Python/dtoa.c",
    "Python/dynamic_annotations.c",
    "Python/errors.c",
    "Python/fileutils.c",
    "Python/flowgraph.c",
    "Python/formatter_unicode.c",
    "Python/frame.c",
    "Python/frozenmain.c",
    "Python/future.c",
    "Python/gc.c",
    "Python/getargs.c",
    "Python/getcompiler.c",
    "Python/getcopyright.c",
    "Python/getopt.c",
    "Python/getplatform.c",
    "Python/getversion.c",
    "Python/hamt.c",
    "Python/hashtable.c",
    "Python/import.c",
    "Python/importdl.c",
    "Python/index_pool.c",
    "Python/initconfig.c",
    "Python/instrumentation.c",
    "Python/instruction_sequence.c",
    "Python/interpconfig.c",
    "Python/intrinsics.c",
    "Python/jit.c",
    "Python/legacy_tracing.c",
    "Python/lock.c",
    "Python/marshal.c",
    "Python/modsupport.c",
    "Python/mysnprintf.c",
    "Python/mystrtoul.c",
    "Python/object_stack.c",
    "Python/optimizer.c",
    "Python/optimizer_analysis.c",
    "Python/optimizer_symbols.c",
    "Python/parking_lot.c",
    "Python/pathconfig.c",
    "Python/preconfig.c",
    "Python/pyarena.c",
    "Python/pyctype.c",
    "Python/pyfpe.c",
    "Python/pyhash.c",
    "Python/pylifecycle.c",
    "Python/pymath.c",
    "Python/pystate.c",
    "Python/pystrcmp.c",
    "Python/pystrhex.c",
    "Python/pystrtod.c",
    "Python/pythonrun.c",
    "Python/pytime.c",
    "Python/specialize.c",
    "Python/stackrefs.c",
    "Python/structmember.c",
    "Python/suggestions.c",
    "Python/symtable.c",
    "Python/sysmodule.c",
    "Python/thread.c",
    "Python/traceback.c",
    "Python/tracemalloc.c",
    "Python/uniqueid.c",
]


_HARNESS_MIN_PYTHON = (3, 14)


def _resolve_harness_python() -> str:
    """Find a Python interpreter for the test harness -- and, transitively,
    its CPython differential-testing oracle subprocess, which itself launches
    with `sys.executable` (see `tests/harness/run_tests.py`'s `oracle_run()`)
    -- that satisfies this project's actual Python baseline.

    This project's oracle is calibrated against CPython {min}+ semantics,
    matching the pinned AST-bridge version (`cpython_ast_support.py`):
    `os.reload_environ()`, used by `tests/cases/os_wave3.py`, is a real
    example of a stdlib function CPython added only in 3.14, so the same
    fixture set that passes cleanly under 3.14 raises a bare
    `AttributeError` and crashes the oracle under 3.13 -- deterministic, but
    with a confusing root cause if you don't already know to suspect the
    interpreter version.

    `sys.executable` (whichever interpreter happens to be running `scons`
    itself) is NOT a safe default here: on a machine where `scons`'s own
    console-script shebang is pinned to an older Python -- verified for real
    on both this project's dev machine and its Jenkins macOS CI worker, both
    pinned to Python 3.13 even though a separate, newer `python3` exists on
    `PATH` there -- the harness would silently run its oracle under the
    wrong version. So `sys.executable` is tried first (the common case where
    it's already new enough), then `python3.14`/`python3`/`python` on
    `PATH`, each actually queried for its real version rather than trusted
    by name alone. No match found at all is a loud, explicit failure rather
    than a confusing downstream test crash.
    """.format(min=".".join(map(str, _HARNESS_MIN_PYTHON)))
    candidates = [sys.executable, shutil.which("python3.14"), shutil.which("python3"), shutil.which("python")]
    checked: list[str] = []
    for candidate in candidates:
        if not candidate or candidate in checked:
            continue
        checked.append(candidate)
        try:
            probe = subprocess.run(
                [candidate, "-c", "import sys; print('.'.join(map(str, sys.version_info[:2])))"],
                capture_output=True, text=True, check=True,
            )
        except (subprocess.CalledProcessError, OSError):
            continue
        version = tuple(int(part) for part in probe.stdout.strip().split("."))
        if version >= _HARNESS_MIN_PYTHON:
            return candidate
    raise SystemExit(
        f"natpy scons test_harness: no Python >= {'.'.join(map(str, _HARNESS_MIN_PYTHON))} found "
        f"(checked: {', '.join(checked) or '(nothing resolvable)'}) -- the CPython "
        "differential-testing oracle is calibrated against that baseline (e.g. "
        "os.reload_environ(), added in CPython 3.14) and will silently misbehave under "
        "an older interpreter. Install a newer Python."
    )


def _enumerate_test_fixture_files(repo_root: Path) -> list[str]:
    """Enumerate every fixture file under tests/cases, tests/errors, tests/multi
    once in plain Python at graph-construction time (never an SCons glob node --
    same reasoning as builder/stdlib_support.py's MANIFEST enumeration), purely
    so the harness Command below has an explicit source list to Depends on.
    """
    files: list[str] = []
    for subdir in ("cases", "errors", "multi"):
        root = repo_root / "tests" / subdir
        if not root.exists():
            continue
        files.extend(str(p) for p in sorted(root.rglob("*")) if p.is_file())
    return files


def _resolve_config_cpp_stamped_version(repo_root: Path) -> str:
    """Resolve the git-derived version string stamped into src/cli/config.cpp
    only (via a per-file CPPDEFINES override -- see main()'s natpy_objects
    loop). Computed once, here, as a plain Python subprocess call at SCons
    graph-construction time -- this is metadata about the current checkout
    state, cheap to compute upfront, not something that needs to re-run as an
    SCons build action.

    `git describe --tags` (no `--always`, unlike packaging_support.py's
    resolve_version() -- that one is fine falling back to a bare commit hash
    for a package name, this one falls back to config.cpp's own existing
    "unknown" default instead) plus a `-dirty` suffix whenever `git status
    --porcelain` reports anything outstanding (tracked or untracked). Falls
    back to "unknown" -- matching config.cpp's own `#ifndef NATPY_VERSION`
    default -- for every failure mode (no tags reachable, not a git repo, git
    not installed) rather than failing the build over what is, at worst,
    cosmetic version metadata.
    """
    try:
        describe = run_cmd(
            ["git", "describe", "--tags"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return "unknown"

    version = describe.stdout.strip()
    if not version:
        return "unknown"

    try:
        status = run_cmd(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
        if status.stdout.strip():
            version += "-dirty"

        return version
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        # A git describe that succeeded but a status that failed is exceedingly
        # unlikely (same repo, one command over), but if it happens, report
        # the describe result plain rather than losing it over a dirty-check
        # that couldn't run.
        return version


def _with_path_prefix(environment: dict, directories: list[Path]) -> dict:
    """A copy of `environment` whose PATH starts with `directories`, in that order (a directory PATH already holds
    moves to the front). The runners of freshly built programs use it: Windows resolves a program's DLLs from PATH
    when none sits next to it, and a stale copy of a runtime DLL earlier on the agent's PATH would shadow the
    toolchain's own."""
    result = dict(environment)
    if not directories:
        return result
    key = next((name for name in result if name.upper() == "PATH"), "PATH")
    prefix = [str(directory) for directory in directories]
    wanted = {os.path.normcase(os.path.normpath(entry)) for entry in prefix}
    rest = [
        entry
        for entry in str(result.get(key, "")).split(os.pathsep)
        if entry and os.path.normcase(os.path.normpath(entry)) not in wanted
    ]
    result[key] = os.pathsep.join(prefix + rest)
    return result


def _get_bool_argument(name: str, default: bool = False) -> bool:
    """Normalize SCons string arguments into the boolean semantics used by the builder."""
    value = ARGUMENTS.get(name)
    if value is None:
        return default
    return str(value).lower() in {"1", "true", "yes", "on"}


def _repo_root() -> Path:
    # SConstruct lives at the repo root and does `from builder.scons_main import main`,
    # so this file's grandparent directory is always the repo root.
    return Path(__file__).resolve().parent.parent


def _cpython_source_dir() -> Path:
    """Resolve the native AST bridge's CPython source tree, fetching and
    extracting it into the cache if it isn't already there (see
    builder/cpython_ast_support.py). NATPY_CPYTHON_SOURCE_DIR still overrides
    the canonical cache path, e.g. to point at a hand-populated tree offline.
    """
    override = os.environ.get("NATPY_CPYTHON_SOURCE_DIR")
    cpython_dir = Path(override) if override else cpython_ast_support.default_cpython_cache_dir()
    return cpython_ast_support.ensure_cpython_source(cpython_dir)


def _gnu_tempfile_arg_esc_func(arg: str) -> str:
    """TEMPFILEARGESCFUNC for a GNU-toolchain (clang/ld, via llvm-mingw)
    Windows response file.

    SCons's own TempFileMunge docs call this out directly: GNU tools parse an
    `@file`'s content with backslash as an escape character, so a literal
    single-backslash Windows path (as opposed to a doubled one) gets its
    separators silently eaten -- confirmed for real here, object paths like
    `...\\Python\\frame.o` arrived at clang as `...Pythonframe.o`. The
    single-backslash-only regex SCons's own docs suggest for this (preserving
    doubled backslashes, meant for ordinary local paths) leaves a UNC path's
    leading `\\\\host\\...` with one stray unconverted backslash, which
    clang's own @file parser then eats too, dropping the UNC prefix entirely
    -- these are plain filesystem paths with no literal backslash-escapes to
    preserve, so a blanket replace is correct and simpler: every backslash
    becomes a forward slash, `\\\\host\\share` becomes `//host/share`, which
    Windows and llvm-mingw's clang both accept as an equivalent UNC prefix.
    """
    from SCons.Subst import quote_spaces

    arg = quote_spaces(arg)
    return arg.replace("\\", "/")


def _msvc_environment_arguments() -> dict[str, str]:
    """`Environment` keywords that select the Visual Studio 2026 (version 18) toolset.

    The install is located with vswhere and its own vcvarsall.bat drives SCons, so the choice does not depend on SCons's
    table of known Visual Studio layouts, and Visual Studio and Build Tools installs are found alike. Without vswhere or
    without a version 18 install, SCons's own detection of the 14.5 toolset decides.
    """
    program_files = os.environ.get("ProgramFiles(x86)")
    if program_files:
        vswhere = Path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        if vswhere.is_file():
            found = subprocess.run(
                [
                    str(vswhere),
                    "-latest",
                    "-products",
                    "*",
                    "-version",
                    "[18.0,19.0)",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property",
                    "installationPath",
                    "-utf8",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            install = found.stdout.strip().splitlines()[0] if found.stdout.strip() else ""
            script = Path(install) / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat" if install else None
            if script is not None and script.is_file():
                logging.info("natpy msvc: using %s", script)
                return {"MSVC_USE_SCRIPT": str(script), "MSVC_USE_SCRIPT_ARGS": "x64"}

    logging.info("natpy msvc: no Visual Studio 2026 install found through vswhere, using SCons's MSVC_VERSION=14.5")
    return {"MSVC_VERSION": "14.5"}


def _clang_cl_llvm_dir(environment: dict) -> Path | None:
    """The `VC/Tools/Llvm/x64` directory natpy's `--windows-toolchain clang-cl` autodetects (cli.md): the Clang tools of
    the Visual Studio whose environment is active (`VCINSTALLDIR`), else those of the newest Visual Studio with the
    "C++ Clang Compiler for Windows" component, found through vswhere. None when there is neither."""
    def llvm_under(vc_dir: Path) -> Path | None:
        llvm = vc_dir / "Tools" / "Llvm" / "x64"
        return llvm if (llvm / "bin" / "clang++.exe").is_file() else None

    vc_install = environment.get("VCINSTALLDIR") or os.environ.get("VCINSTALLDIR")
    if vc_install and (found := llvm_under(Path(vc_install))) is not None:
        return found
    program_files = os.environ.get("ProgramFiles(x86)")
    vswhere = Path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe" if program_files else None
    if vswhere is None or not vswhere.is_file():
        return None
    query = subprocess.run(
        [str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Llvm.Clang",
         "-property", "installationPath", "-utf8"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
    )
    install = query.stdout.strip().splitlines()[0] if query.stdout.strip() else ""
    return llvm_under(Path(install) / "VC") if install else None


def _clang_cl_runtime_dirs(environment: dict) -> list[Path]:
    """Where the sanitizer runtime DLLs of clang-cl's LLVM live (`lib/clang/<version>/lib/windows`), which a program
    built with `-fsanitize=address` loads at run time."""
    llvm = _clang_cl_llvm_dir(environment)
    if llvm is None:
        return []
    return sorted((path for path in (llvm / "lib" / "clang").glob("*/lib/windows") if path.is_dir()), reverse=True)


def _wrap_windows_response_file(env: Environment, com_key: str, toolchain: ToolchainKind) -> None:
    """Wrap a long Windows command-line construction variable (e.g. LINKCOM,
    ARCOM) in a response file, mutating `env` in place.

    Both natpy's own link step and the curated CPython C subset's archive
    step pass ~140 object files at long UNC-path lengths (the shared Jenkins
    workspace); SCons's link/gnulink/ar tools never wrap these in a response
    file by default (only the win32 Platform's TEMPFILE/MAXLINELENGTH
    plumbing is made available, unused unless a tool opts in) -- past
    Windows's ~32K command-line limit this fails with "The command line is
    too long." Capture the original template before overwriting it, since
    embedding a literal "$<com_key>" reference inside its own replacement
    value would make SCons's substitution recurse into itself indefinitely.
    """
    original = env[com_key]
    env[com_key] = f'${{TEMPFILE("{original}")}}'
    if toolchain == ToolchainKind.MINGW:
        # GNU tools (clang/ld/ar here) parse an @file's content treating
        # backslash as an escape character -- SCons's own TempFileMunge docs
        # warn about exactly this and provide TEMPFILEARGESCFUNC as the fix.
        # Confirmed for real: without this, object paths like
        # `...\Python\frame.o` arrive mangled to `...Pythonframe.o`.
        env["TEMPFILEARGESCFUNC"] = _gnu_tempfile_arg_esc_func


# Memory one parallel compile of the build may take (Clang on natpy's largest sources, the stdlib's modules at -O3).
_MEMORY_PER_BUILD_JOB_MB = 1500


def _default_job_count() -> None:
    """Without `-j` (on the command line or in SCONSFLAGS), builds as many jobs at once as there are CPUs and the
    memory available holds, rather than SCons's one: the same default as natpy's and the test harness's own."""
    given = [*sys.argv[1:], *os.environ.get("SCONSFLAGS", "").split()]
    if any(arg.startswith(("-j", "--jobs")) for arg in given):
        return
    sys.path.insert(0, str(_repo_root() / "tests" / "harness"))
    from scheduler import default_memory_budget_mb, machine_cpus

    SetOption("num_jobs", max(1, min(machine_cpus(), default_memory_budget_mb() // _MEMORY_PER_BUILD_JOB_MB)))


def setup_logging() -> None:
    stream = sys.stderr
    format_str = "%(asctime)s %(levelname)s %(filename)s:%(lineno)d %(funcName)s() %(message)s"
    logging.basicConfig(level=logging.INFO, format=format_str, stream=stream)


def main() -> None:
    setup_logging()

    # Force SCons's global DefaultEnvironment() singleton (SCons/Defaults.py's
    # module-level `_default_env`) to be constructed here, on the single
    # thread that runs this whole SConscript, before SCons's own Taskmaster
    # ever dispatches a `-j`-parallel Task. Every build node -- regardless of
    # which Environment it was built with -- calls env.get_CacheDir()
    # (SCons/Environment.py) as part of ordinary build bookkeeping, and none
    # of this build's Environments ever call env.CacheDir(...), so every one
    # of them falls back to SCons.Defaults.DefaultEnvironment(). That
    # fallback is an unguarded check-then-act on a bare module global
    # (`if not _default_env: _default_env = Environment(...)`, no lock) that
    # does full platform tool auto-detection. Under `-j` on a cold
    # build/scons dir, multiple worker threads can race into it
    # simultaneously; a second thread can then observe a Tool submodule
    # (e.g. SCons.Tool.msvc) mid-import -- registered in sys.modules before
    # its own module body finishes running -- and crash with
    # `AttributeError: module 'SCons.Tool.msvc' has no attribute 'generate'`,
    # aborting the entire build ("scons: building terminated because of
    # errors") even though every real build artifact (stdlib archives
    # included) is otherwise fine. Reproduced directly on the real Windows
    # llvm-mingw CI worker under `scons -j6` on a clean build/scons. Priming
    # the singleton here closes the race: by the time any worker thread
    # reaches get_CacheDir(), it already exists and every thread just
    # returns the cached reference instead of racing to build it.
    SCons.Defaults.DefaultEnvironment()
    _default_job_count()
    logging.info("scons: %d parallel job(s)", GetOption("num_jobs"))

    request = BuildRequest.create(
        mode=ARGUMENTS.get("mode", "local_debug"),
        target_platform=ARGUMENTS.get("target_platform"),
        toolchain=ARGUMENTS.get("toolchain"),
        universal=_get_bool_argument("universal"),
        tsan=_get_bool_argument("tsan"),
        coverage=_get_bool_argument("coverage"),
        backend=ARGUMENTS.get("backend"),
    )

    if request.backend == BackendKind.CLANG_CL and request.target_platform != TargetPlatform.WINDOWS_DESKTOP:
        # clang-cl is a Windows backend of natpy (--windows-toolchain clang-cl); natpy itself keeps its own toolchain.
        raise SystemExit(
            f"backend=clang-cl is only supported for target_platform=windows-desktop "
            f"(got target_platform={request.target_platform.value})"
        )

    if request.universal:
        # macOS-Clang-only: no LLVM-mingw/MSVC toolchain in this build ships
        # a Windows-arm64 story, and "universal" (per Apple's own term) only
        # ever means arm64+x86_64 fat Mach-O output.
        if request.target_platform != TargetPlatform.MACOS_DESKTOP or request.toolchain != ToolchainKind.CLANG:
            raise SystemExit(
                "universal=1 is only supported for target_platform=macos-desktop "
                "toolchain=clang (got target_platform="
                f"{request.target_platform.value} toolchain={request.toolchain.value})"
            )

    if request.tsan:
        # See BuildRequest.tsan's docstring: only meaningful for a plain
        # (non-MSVC) LOCAL_DEBUG build -- MSVC's toolchain has a different,
        # incompatible sanitizer story, and TESTING/RETAIL's stripped/LTO'd
        # profiles serve no purpose for a diagnostic build.
        if request.toolchain == ToolchainKind.MSVC or request.mode != BuildMode.LOCAL_DEBUG:
            raise SystemExit(
                "tsan=1 is only supported for mode=local_debug with a non-MSVC toolchain "
                f"(got mode={request.mode.value} toolchain={request.toolchain.value})"
            )

    if request.coverage and (request.toolchain == ToolchainKind.MSVC or request.backend == BackendKind.CLANG_CL
                             or request.mode != BuildMode.TESTING):
        raise SystemExit(
            "coverage=1 is only supported for mode=testing with toolchain=clang or mingw "
            f"(got mode={request.mode.value} toolchain={request.toolchain.value})"
        )

    repo_root = _repo_root()
    # The header-only submodules the build compiles against are inputs like the CPython tree: resolved here, not by
    # whatever pipeline step happens to run before scons (builder/submodule_support.py).
    submodule_support.ensure_submodules(repo_root)
    plan = build_plan_for_request(request, repo_root)
    directories = plan.directories

    mingw_toolchain_root = None
    if request.toolchain == ToolchainKind.MSVC:
        env = Environment(ENV=dict(os.environ), tools=["msvc", "mslink", "mslib"], **_msvc_environment_arguments())

    elif request.toolchain == ToolchainKind.MINGW:
        mingw_toolchain_root = mingw_support.prepare_llvm_mingw_toolchain()
        mingw_variables = mingw_support.resolve_llvm_mingw_tool_variables(mingw_toolchain_root)
        env = Environment(ENV=dict(os.environ), tools=["mingw"], **mingw_variables)

    elif request.toolchain == ToolchainKind.CLANG:
        env = Environment(ENV=dict(os.environ), tools=['default', 'clang', 'clang++'])

    else:
        raise Exception(f"Unknown toolchain {request.toolchain}")

    if request.toolchain == ToolchainKind.MINGW:
        _wrap_windows_response_file(env, "ARCOM", request.toolchain)
        _wrap_windows_response_file(env, "LINKCOM", request.toolchain)

    env[REQUEST_ENV_KEY] = request
    env[BUILD_PLAN_ENV_KEY] = plan
    cxx = env.subst(env["CXX"])
    ar = env.subst(env["AR"])

    # --- Windows target-wide compile definitions ----------------------------
    # Applied to the base env (before any .Clone()) so every downstream
    # environment inherits them -- the curated CPython C subset (thread.c,
    # fileutils.c) needs these just as much as natpy's own sources.
    if request.target_platform == TargetPlatform.WINDOWS_DESKTOP:
        env.Append(CPPDEFINES=[
            ("_WIN32_WINNT", "0x0A00"),
            ("WINVER", "0x0A00"),
            # Selects Python/thread_nt.h
            "NT_THREADS",
            # Backs sys._vpath (Python/sysmodule.c, under `#ifdef MS_WINDOWS`)
            ("VPATH", '\\"\\"'),
        ])

    # --- content-hash based change detection ------------------------------
    env.Decider("content")

    # --- CPython AST support ----------------------------------------------
    cpython_dir = _cpython_source_dir()
    glue_dir = repo_root / "src" / "frontend" / "cpython_glue"

    cpython_ast_sources = list(CPYTHON_AST_SOURCES_COMMON)
    if request.target_platform == request.target_platform.WINDOWS_DESKTOP:
        cpython_ast_sources.append("Python/dynload_win.c")
        if request.toolchain == ToolchainKind.MSVC:
            cpython_ast_sources.append("PC/invalid_parameter_handler.c")
    else:
        cpython_ast_sources.append("Python/dynload_shlib.c")

    cpython_include_dirs = [
        str(cpython_dir),
        str(cpython_dir / "Include"),
        str(cpython_dir / "Include" / "internal"),
        str(cpython_dir / "Include" / "internal" / "mimalloc"),
        str(glue_dir),
    ]
    if request.target_platform == request.target_platform.WINDOWS_DESKTOP:
        cpython_include_dirs.append(str(cpython_dir / "PC"))

    env.Append(CPPPATH=cpython_include_dirs)

    # --- language-standard, exception/RTTI-model, and mode-driven optimization
    # flags -----------------------------------------------------------------
    # These land on the base `env`, so every later `.Clone()` (cpython_ast,
    # natpy, the stdlib flavors, the unit tests) inherits them -- one uniform
    # optimization profile applied project-wide, rather than a per-target
    # opt-in/opt-out scheme; simpler to reason about for a build this size, at
    # the cost of every target sharing one optimization level instead of
    # picking its own.
    #
    # BuildMode is the single axis controlling optimization/LTO/debug-info
    # (see model.py's BuildMode docstring):
    #   LOCAL_DEBUG -- no optimization, debug info (local edit/compile/debug).
    #   TESTING     -- no optimization, no LTO, no debug info (CI Build/Test).
    #                  A real CI run measured -O3 turning MSVC's CI leg from
    #                  ~10min to ~1hr (already-slow MSVC optimizer, applied
    #                  both to natpy itself and every fixture's own compile
    #                  via run_tests.py --mode) -- not worth it when this
    #                  mode only needs correctness, not throughput.
    #   RETAIL      -- full optimization + LTO, no debug info (packaging).
    if request.toolchain == ToolchainKind.MSVC:
        # SCons's msvc Tool only sets CXXFLAGS to "/TP" ("compile as C++") by
        # default -- no exception-unwind model (/EHsc) or RTTI (/GR) the way
        # this codebase (and ordinary cl.exe usage) assumes, so both are
        # added explicitly here.
        env.Append(CXXFLAGS=["/std:c++20", "/EHsc", "/GR", "/bigobj"])
        if request.mode == BuildMode.LOCAL_DEBUG:
            # /MDd (debug CRT) + /Z7 (debug info embedded in each object, never
            # a shared vcNNN.pdb that parallel cl.exe processes would contend
            # for, C1041) + /Ob0 (disable inlining) + /Od (no optimization);
            # /DEBUG tells link.exe to emit the executable's .pdb.
            env.Append(CCFLAGS=["/MDd", "/Z7", "/Ob0", "/Od"])
            env.Append(LINKFLAGS=["/DEBUG"])
        elif request.mode == BuildMode.TESTING:
            # /MD (release CRT) + /Od (no optimization, no debug info) + NDEBUG.
            env.Append(CCFLAGS=["/MD", "/Od"])
            env.Append(CPPDEFINES=["NDEBUG"])
        else:
            # RETAIL: /O2 ("maximize speed", MSVC's closest equivalent to
            # -O3) + /Ob2 (full inlining) + /GL (whole-program optimization,
            # MSVC's compile-time half of LTO) + /LTCG (its link-time
            # counterpart).
            env.Append(CCFLAGS=["/MD", "/O2", "/Ob2", "/GL"])
            env.Append(CPPDEFINES=["NDEBUG"])
            env.Append(ARFLAGS=["/LTCG"])
            env.Append(LINKFLAGS=["/LTCG"])
    else:
        env.Append(CXXFLAGS=["-std=c++20"])
        if request.mode == BuildMode.LOCAL_DEBUG:
            env.Append(CCFLAGS=["-g", "-O0"])
            if request.tsan:
                # See BuildRequest.tsan's docstring / testing.md's "Catching
                # driver concurrency bugs with tsan=1": rebuilds natpy itself
                # (the compiler binary, not a fixture's generated program)
                # against ThreadSanitizer to catch data races in the -j
                # worker-pool stages (S1-S6 parallel_for in driver.cpp).
                env.Append(CCFLAGS=["-fsanitize=thread"])
                env.Append(LINKFLAGS=["-fsanitize=thread"])
        elif request.mode == BuildMode.TESTING:
            env.Append(CCFLAGS=["-O0"])
            env.Append(CPPDEFINES=["NDEBUG"])
        else:
            env.Append(CCFLAGS=["-O3", "-flto"])
            env.Append(CPPDEFINES=["NDEBUG"])
            env.Append(LINKFLAGS=["-flto"])

    # --- universal (arm64+x86_64) macOS build -------------------------------
    # Applied on the base env, after the mode-flag block above and before
    # every later .Clone() (cpython_ast, natpy, both stdlib backends, miniz,
    # the unit tests, link_env), so one build produces fat Mach-O objects/
    # archives/executable end to end. Apple Clang compiles each -arch's own
    # object code in one invocation and folds them into a single fat file at
    # both the -c and link steps (its own internal lipo-equivalent) -- no
    # separate per-arch build + external `lipo -create` merge needed, unlike
    # a from-scratch two-pass approach. `ar`/`ranlib` on macOS already
    # understand fat .o members, so `env.Library()`'s stdlib archives come
    # out fat too, with no extra flags of their own.
    #
    # The deployment target is pinned to packaging_support.MACOS_MIN_VERSION:
    # the compiler wheel's tag (`macosx_13_0_universal2`) is read back from the
    # executable's own minimum OS, and the same floor must hold for the stdlib
    # archives it ships. The flag covers SCons's own compiles; the environment
    # variable covers the compiles natpy drives (the stdlib bundle).
    if request.universal:
        macos_min_version_flag = f"-mmacosx-version-min={packaging_support.MACOS_MIN_VERSION}"
        env.Append(CCFLAGS=["-arch", "x86_64", "-arch", "arm64", macos_min_version_flag])
        env.Append(LINKFLAGS=["-arch", "x86_64", "-arch", "arm64", macos_min_version_flag])
        env["ENV"]["MACOSX_DEPLOYMENT_TARGET"] = packaging_support.MACOS_MIN_VERSION

    # --- CPython sources ----------------------------------------------------
    cpython_ast_defines = [("Py_BUILD_CORE", None)]
    if request.host_platform == HostPlatform.MACOS:
        cpython_ast_defines.append(("SOABI", '\\"cpython-314-darwin\\"'))
    elif request.host_platform == HostPlatform.LINUX:
        # dynload_shlib.c's extension-module suffix table needs it; the parser subset never loads an extension.
        cpython_ast_defines.append(("SOABI", '\\"cpython-314-linux-gnu\\"'))

    # Vendored CPython C has its own warnings; suppress them
    # (-Wno-everything / /w) without affecting NatPy's own sources below.
    cpython_ast_env = env.Clone()
    cpython_ast_env.Append(CPPDEFINES=cpython_ast_defines)
    if request.toolchain == ToolchainKind.MSVC:
        cpython_ast_env.Append(CFLAGS=["/w"])
    else:
        cpython_ast_env.Append(CFLAGS=["-Wno-everything"])

    cpython_ast_obj_dir = directories.obj_dir / "cpython_ast"
    cpython_ast_objects = []
    for relative_source in cpython_ast_sources + ["stubs.c"]:
        if relative_source == "stubs.c":
            source_path = glue_dir / "stubs.c"
            target_stem = "cpython_glue_stubs"
        else:
            source_path = cpython_dir / relative_source
            target_stem = relative_source[:-2]  # strip ".c"

        target_path = cpython_ast_obj_dir / (target_stem + cpython_ast_env["OBJSUFFIX"])
        cpython_ast_objects += cpython_ast_env.Object(target=str(target_path), source=str(source_path))

    cpython_ast_lib = cpython_ast_env.Library(
        target=str(directories.obj_dir / "natpy_cpython_ast"), source=cpython_ast_objects
    )

    # --- natpy compiler sources ---------------------------------------------
    natpy_env = env.Clone()
    natpy_env.Append(CPPPATH=[
        str(repo_root / "src"),
        # toml++ (pyproject.toml, header-only) and miniz (the wheel zip writer): third_party submodule/vendored trees.
        str(repo_root / "third_party" / "tomlplusplus" / "include"),
        str(repo_root / "third_party" / "miniz"),
    ])
    natpy_env.Append(CPPDEFINES=[
        ("NATPY_NATIVE_AST", "1"),
        # Keeps miniz's zlib-lookalike macros (crc32, compress, ...) out of every natpy translation unit.
        "MINIZ_NO_ZLIB_COMPATIBLE_NAMES",
    ])

    if request.coverage:
        # natpy's environment and not the base one: the miniz archive that goes into users' programs and CPython's sources
        # stay as they are in the plain build.
        natpy_env.Append(CCFLAGS=coverage_support.compile_flags(directories.profile_dir))
        natpy_env.Append(LINKFLAGS=coverage_support.link_flags(directories.profile_dir))

    natpy_obj_dir = directories.obj_dir / "natpy"
    # An explicit `version=` (the one `package` takes) wins: a source tree without git metadata, such as the copy a
    # container build works from, has nothing to describe.
    natpy_version = ARGUMENTS.get("version") or _resolve_config_cpp_stamped_version(repo_root)
    natpy_objects = []
    for relative_source in NATPY_SOURCES + [NATPY_NATIVE_PARSER_SOURCE]:
        source_path = repo_root / relative_source
        target_path = natpy_obj_dir / (relative_source[:-4] + natpy_env["OBJSUFFIX"])  # strip ".cpp"

        if relative_source == "src/cli/config.cpp":
            # src/cli/config.cpp only: stamp NATPY_VERSION
            config_cpp_env = natpy_env.Clone()
            config_cpp_env.Append(CPPDEFINES=[("NATPY_VERSION", f'\\"{natpy_version}\\"')])
            natpy_objects += config_cpp_env.Object(target=str(target_path), source=str(source_path))
        elif relative_source == NATPY_NATIVE_PARSER_SOURCE:
            # parser_native.cpp needs Py_BUILD_CORE
            parser_native_env = natpy_env.Clone()
            parser_native_env.Append(CPPDEFINES=[("Py_BUILD_CORE", None)])
            natpy_objects += parser_native_env.Object(target=str(target_path), source=str(source_path))
        else:
            natpy_objects += natpy_env.Object(target=str(target_path), source=str(source_path))

    # natpy's own compile of miniz.c (the stdlib's miniz archive below is a separate build of the same file);
    # the unit tests that exercise the zip writer link this same object.
    miniz_natpy_objects = natpy_env.Object(
        target=str(natpy_obj_dir / "third_party" / "miniz" / ("miniz" + natpy_env["OBJSUFFIX"])),
        source=str(repo_root / "third_party" / "miniz" / "miniz.c"),
    )
    natpy_objects += miniz_natpy_objects

    # --- Windows resources ----------------------------------------------------
    # natpy.exe and every C++ unit test embed src/natpy.manifest through src/natpy.rc: UTF-8 as the process's active
    # code page, so main's argv, the environment and std::filesystem's narrow paths carry the UTF-8 natpy keeps in
    # every narrow string (docs/04-compiler-internals/project-layout.md section 4). The NatPy runtime tests stand for
    # the programs natpy builds, which do not embed it. The resource compile takes none of the C/C++ defines or include
    # directories (rc.exe and windres find the manifest next to the script); the RC scanner does not see the manifest
    # the script names, hence the explicit dependency.
    windows_resources = []
    if request.target_platform == TargetPlatform.WINDOWS_DESKTOP:
        windows_resources = env.RES(
            target=str(natpy_obj_dir / "natpy_rc"),
            source=str(repo_root / "src" / "natpy.rc"),
            CPPDEFINES=[],
            CPPPATH=[],
        )
        env.Depends(windows_resources, str(repo_root / "src" / "natpy.manifest"))

    # --- link ----------------------------------------------------------------
    link_env = env.Clone()
    link_libs: list[str] = []
    if request.coverage:
        link_env.Append(LINKFLAGS=coverage_support.link_flags(directories.profile_dir))
    if request.host_platform == HostPlatform.MACOS:
        link_env.Append(LINKFLAGS=["-framework", "CoreFoundation"])
        # dlopen lives in libSystem on macOS -- no explicit -ldl needed.
    elif request.host_platform == HostPlatform.LINUX:
        link_libs += ["dl"]
        # A compiler wheel runs on every distribution with its glibc (wheel_support.linux_platform_tag), whatever its
        # libstdc++; GNU ld reads no LLVM bitcode without a plugin, so an LTO build links with lld.
        if request.mode == BuildMode.RETAIL:
            link_env.Append(LINKFLAGS=["-static-libstdc++", "-static-libgcc"])
            if request.toolchain == ToolchainKind.CLANG:
                link_env.Append(LINKFLAGS=["-fuse-ld=lld"])

    if request.target_platform != TargetPlatform.WINDOWS_DESKTOP:
        link_libs += ["pthread"]
    else:
        link_libs += ["pathcch", "bcrypt", "advapi32"]
        # src/driver/thread_pool.h's parallel_for uses std::thread; llvm-mingw's
        # libstdc++/libc++ threading support is backed by winpthreads and needs
        # explicit linkage (MSVC's CRT has native thread support built in and
        # needs nothing extra here).
        if request.toolchain == ToolchainKind.MINGW:
            link_libs += ["pthread"]
        # BodyChecker's recursive-descent S5 type-checking (checker.cpp) walks
        # a nested if/elif chain one C++ stack frame per Python `elif` --
        # completely ordinary for a real-world module (the stdlib's own
        # pickle.py's opcode dispatch is 60+ elif branches deep, and S0's
        # discovery compiles every stdlib module for every project
        # regardless of use, so this is exercised on every single build, not
        # just pickle-importing ones), and unavoidably deeper still on this
        # -O0 mode=testing/local_debug natpy build (no inlining/frame
        # coalescing). A brand-new process's default main-thread stack
        # reserve is a *linker* setting, not a language/ABI guarantee: it's
        # 8 MiB by default on macOS/Linux (pthread's/the kernel's default)
        # but only 1 MiB from the PE header on Windows unless requested
        # otherwise -- so the exact same recursion depth that fits
        # comfortably on macOS/Linux overflows the stack (STATUS_STACK_
        # OVERFLOW, 0xC00000FD) on Windows alone. Confirmed via a real
        # Windows/llvm-mingw natpy build+lldb backtrace: the crash is
        # ___chkstk_ms inside BodyChecker::type_expr, reached through a
        # check_if -> walk_block_stmts -> check_stmt recursion chain while
        # checking pickle's body -- reproduces identically regardless of
        # which project is being built (confirmed on both a virtual-base
        # fixture and the unrelated `diamond` fixture, and predates any
        # virtual-base-forwarding compiler change). Matching Unix's own
        # 8 MiB default (rather than shrinking the recursion, a much larger
        # change) via the linker restores parity instead of leaving Windows
        # on a platform-specific smaller budget for no functional reason.
        # `--stack` is an lld/GNU-ld flag (works for llvm-mingw's lld and for
        # MSVC's link.exe, which additionally understands `/STACK`) --
        # reserve (not just commit) 8 MiB so real usage grows into it
        # on demand, the same as the Unix default already does.
        stack_reserve_bytes = 8 * 1024 * 1024
        if request.toolchain == ToolchainKind.MSVC:
            link_env.Append(LINKFLAGS=[f"/STACK:{stack_reserve_bytes}"])
        else:
            link_env.Append(LINKFLAGS=[f"-Wl,--stack,{stack_reserve_bytes}"])

    executable = link_env.Program(
        target=str(directories.executable_file),
        source=natpy_objects + windows_resources + cpython_ast_lib,
        LIBS=link_libs,
    )

    if request.toolchain == ToolchainKind.MINGW:
        for runtime_dll in mingw_support.resolve_llvm_mingw_runtime_dlls(mingw_toolchain_root):
            copy_cmd = link_env.Command(
                target=str(directories.executable_file.parent / runtime_dll.name),
                source=str(runtime_dll),
                action=Copy("$TARGET", "$SOURCE"),
            )
            link_env.Depends(executable, copy_cmd)

    def _run_profiled(argv: list[str], run_env: dict, profile: str, runs_natpy: bool = True) -> int:
        """Runs a test or a stdlib build. With coverage=1 its instrumented processes write their profiles to the
        directory `profile`, emptied first and stamped once the run passed."""
        if not request.coverage:
            return run_cmd(argv, cwd=repo_root, env=run_env).returncode
        run_env = {**run_env, **coverage_support.begin_run(directories.profile_dir, profile)}
        code = run_cmd(argv, cwd=repo_root, env=run_env).returncode
        if code == 0:
            coverage_support.end_run(
                directories.profile_dir, profile, directories.executable_file if runs_natpy else None)
        return code

    # =========================================================================
    # Stdlib bundle
    # =========================================================================
    stdlib_modules = stdlib_support.enumerate_stdlib_modules(repo_root)
    stdlib_py_root = stdlib_support.stdlib_python_root(repo_root)
    stdlib_py_sources = [str(module.python_source) for module in stdlib_modules]

    stdlib_lib_dir = directories.stdlib_lib_dir

    # The zlib stdlib module needs the vendored miniz static lib; it ships inside the stdlib bundle's slots
    # (`--native-archive`, declared in the manifest's `link` list). Backend-agnostic (plain vendored C, no
    # NATPY_RT_NO_GC branch anywhere in it), so one copy serves both backends.
    miniz_env = env.Clone()
    miniz_env.Append(CPPPATH=[str(repo_root / "third_party" / "miniz")])
    miniz_obj_target = directories.stdlib_obj_dir / "miniz" / ("miniz" + miniz_env["OBJSUFFIX"])
    miniz_objects = miniz_env.Object(
        target=str(miniz_obj_target), source=str(repo_root / "third_party" / "miniz" / "miniz.c")
    )
    miniz_library = miniz_env.Library(
        target=str(stdlib_lib_dir / stdlib_support.MINIZ_ARCHIVE_NAME),
        source=miniz_objects,
    )

    # --- the stdlib as a `.natpylib` bundle -------------------------------------------------------------
    # One natpy invocation per memory-model backend builds the stdlib with `--emit library --no-stdlib`; the two
    # backends are then merged into the single bundle of this build mode's flavor.
    stdlib_flavor, stdlib_flavor_flags = stdlib_support.stdlib_flavor_for_mode(request.mode.value)
    bundle_work_dir = directories.stdlib_bundle_work_dir
    miniz_archive_path = stdlib_lib_dir / (
        (stdlib_support.MINIZ_ARCHIVE_NAME + ".lib")
        if request.toolchain == ToolchainKind.MSVC
        else ("lib" + stdlib_support.MINIZ_ARCHIVE_NAME + ".a")
    )
    miniz_source = repo_root / "third_party" / "miniz" / "miniz.c"
    bundle_toolchain_flags = ["--cxx", cxx, "--ar", ar]
    if request.toolchain == ToolchainKind.MSVC:
        bundle_toolchain_flags += ["--windows-toolchain", "msvc"]
    clang_cl_backend = request.backend == BackendKind.CLANG_CL
    if clang_cl_backend:
        # natpy finds clang-cl's compiler and archiver itself (no --cxx/--ar), as every user of the toolchain does.
        bundle_toolchain_flags = ["--windows-toolchain", "clang-cl"]
    if request.universal:
        # --ccflags (every language) rather than --cxxflags: the shared stdlib compiles miniz.c itself, and a C
        # source takes no --cxxflags, so it would come out host-arch only and be skipped by the other slice's link.
        bundle_toolchain_flags += ["--ccflags", "-arch x86_64 -arch arm64"]
    runtime_headers = sorted(str(p) for p in (repo_root / "runtime" / "include").rglob("*.h"))
    runtime_headers += sorted(str(p) for p in (repo_root / "third_party" / "sgcl").rglob("*.h"))

    # The build tree holds this mode's flavor twice: static, and shared (`-shared`, shared-libraries.md), each its own
    # bundle merged from one natpy invocation per memory-model backend.
    stdlib_bundles = []
    for linkage in stdlib_support.STDLIB_LINKAGES:
        flavor = stdlib_support.stdlib_flavor_with_linkage(stdlib_flavor, linkage)
        bundle_dirname = stdlib_support.stdlib_bundle_dirname(natpy_version, flavor)
        linkage_work = bundle_work_dir / linkage
        final_bundle_dir = directories.stdlib_bundles_dir / bundle_dirname

        def _make_stdlib_bundle_action(backend: str, linkage: str = linkage, linkage_work: Path = linkage_work):
            backend_work = linkage_work / backend

            def _run_stdlib_bundle(target, source, env):  # noqa: ANN001, ARG001
                shutil.rmtree(backend_work, ignore_errors=True)
                backend_work.mkdir(parents=True, exist_ok=True)
                # A static stdlib ships miniz as an archive in its slot; a shared one compiles it into the library,
                # position-independent like the rest. The archive is the one of the toolchain natpy is built with, so a
                # clang-cl backend compiles miniz with its own toolchain into the stdlib's archive instead.
                miniz_input = (
                    ["--native-archive", str(miniz_archive_path)]
                    if linkage == "static" and not clang_cl_backend
                    else ["--extra-source", str(miniz_source)]
                )
                argv = [
                    str(directories.executable_file), "--emit", "library", "--no-stdlib",
                    "--linkage", linkage,
                    "--lib-name", stdlib_support.STDLIB_BUNDLE_NAME,
                    "--lib-version", natpy_version,
                    *stdlib_flavor_flags,
                    *(["--no-gc"] if backend == "no_gc" else []),
                    *miniz_input,
                    "-I", str(stdlib_py_root),
                    "--out-dir", str(backend_work / "out"),
                    "--cache-dir", str(backend_work / "cache"),
                    "-o", str(backend_work),
                    *bundle_toolchain_flags,
                    str(stdlib_py_root),
                ]
                # The stdlib's own typed IR is checked too (conversion-ir.md §4).
                return _run_profiled(argv, {**env["ENV"], "NATPY_VERIFY_IR": "1"}, f"stdlib-{linkage}-{backend}")

            return _run_stdlib_bundle

        backend_manifests = {
            backend: str(linkage_work / backend / bundle_dirname / "natpylib-manifest.json")
            for backend in stdlib_support.STDLIB_BACKENDS
        }
        for backend, manifest in backend_manifests.items():
            backend_cmd = env.Command(
                target=manifest, source=stdlib_py_sources + runtime_headers, action=_make_stdlib_bundle_action(backend)
            )
            env.Depends(backend_cmd, [executable, miniz_library])

        def _merge_stdlib_bundle(target, source, env, flavor: str = flavor, bundle_dirname: str = bundle_dirname,  # noqa: ANN001, ARG001
                                 linkage_work: Path = linkage_work):
            # Only this build's bundle of each flavor may be present: a bundle of an older version would shadow it.
            directories.stdlib_bundles_dir.mkdir(parents=True, exist_ok=True)
            for stale in directories.stdlib_bundles_dir.glob(f"{stdlib_support.STDLIB_BUNDLE_NAME}-*+{flavor}.natpylib"):
                shutil.rmtree(stale, ignore_errors=True)
            argv = [
                str(directories.executable_file), "--bundle-merge",
                *(str(linkage_work / backend / bundle_dirname) for backend in stdlib_support.STDLIB_BACKENDS),
                "-o", str(directories.stdlib_bundles_dir),
            ]
            return _run_profiled(argv, dict(env["ENV"]), f"stdlib-merge-{flavor}")

        stdlib_bundle = env.Command(
            target=str(final_bundle_dir / "natpylib-manifest.json"),
            source=list(backend_manifests.values()),
            action=_merge_stdlib_bundle,
        )
        # The per-backend manifests list file names, not contents, so a source edit that leaves them unchanged would
        # leave the merge looking current and the merged bundle stale: re-merge whenever any input changes.
        env.Depends(stdlib_bundle, stdlib_py_sources + runtime_headers + [executable, miniz_library])
        stdlib_bundles.append(stdlib_bundle)
    env.Clean(stdlib_bundles, [str(directories.stdlib_bundles_dir), str(bundle_work_dir)])
    env.Alias("stdlib_bundle", stdlib_bundles)

    env.Alias("stdlib", stdlib_bundles)

    # The instrumented stdlib of a coverage=1 build. The fixtures link it instead of the static one, which stays as it is
    # for the scripts. It lives apart, in a tree that nothing is packaged from.
    coverage_stdlib_dir = directories.build_root / "stdlib" / "coverage"
    coverage_stdlib = []
    if request.coverage:
        def _run_coverage_stdlib(target, source, env):  # noqa: ANN001, ARG001
            shutil.rmtree(coverage_stdlib_dir, ignore_errors=True)
            # These two natpy runs repeat the ones above, which are the measured ones.
            run_env = {**env["ENV"], "LLVM_PROFILE_FILE": os.devnull}
            bundle_dirname = stdlib_support.stdlib_bundle_dirname(natpy_version, stdlib_flavor)
            for backend in stdlib_support.STDLIB_BACKENDS:
                work = coverage_stdlib_dir / backend
                code = run_cmd([
                    str(directories.executable_file), "--emit", "library", "--no-stdlib",
                    "--lib-name", stdlib_support.STDLIB_BUNDLE_NAME, "--lib-version", natpy_version,
                    *coverage_support.stdlib_flags(), *(["--no-gc"] if backend == "no_gc" else []),
                    "--native-archive", str(miniz_archive_path), "-I", str(stdlib_py_root),
                    "--out-dir", str(work / "out"), "--cache-dir", str(work / "cache"), "-o", str(work),
                    *bundle_toolchain_flags, str(stdlib_py_root),
                ], cwd=repo_root, env=run_env).returncode
                if code != 0:
                    return code
            return run_cmd([
                str(directories.executable_file), "--bundle-merge",
                *(str(coverage_stdlib_dir / backend / bundle_dirname) for backend in stdlib_support.STDLIB_BACKENDS),
                "-o", str(coverage_stdlib_dir / "bundles"),
            ], cwd=repo_root, env=run_env).returncode

        coverage_stdlib = env.Command(
            target=str(coverage_stdlib_dir / "bundles" / stdlib_support.stdlib_bundle_dirname(
                natpy_version, stdlib_flavor) / "natpylib-manifest.json"),
            source=stdlib_py_sources + runtime_headers, action=_run_coverage_stdlib)
        env.Depends(coverage_stdlib, [executable, miniz_library])
        env.Alias("coverage_stdlib", coverage_stdlib)

    # =========================================================================
    # Tests (opt-in aliases only -- never part of env.Default()).
    # =========================================================================

    # --- 3a: the Python-driven fixture harness ------------------------------
    fixture_files = _enumerate_test_fixture_files(repo_root)
    # The interpreter is resolved when a harness alias runs, not here: a build of `natpy` alone (or of the stdlib)
    # must not require the oracle's Python on a machine that has none, e.g. a container building the toolchain.
    # No -j: the harness schedules its jobs over every CPU and the memory available (testing.md §9).
    harness_argv = [
        "tests/harness/run_tests.py",
        "--natpy",
        str(directories.executable_file),
        "--cxx",
        cxx,
        "--ar",
        ar,
        # Same optimization/LTO/debug-info flavor as the natpy binary being
        # tested -- see run_tests.py's _MODE_FLAGS and builder/model.py's
        # BuildMode.
        "--mode",
        request.mode.value,
        # A well-known, per-build-request work directory (already unique per
        # mode/target/toolchain via cache_key(), see model.py), not the
        # harness's own default REPO_ROOT/.natpy-test-work -- CI runs the
        # mingw and MSVC legs against the same checkout in parallel, and a
        # single shared .natpy-test-work would let one toolchain's emitted
        # C++/binaries collide with (and corrupt) the other's.
        "--workdir",
        str(directories.build_root / "test-work"),
        # Every fixture that builds a program also runs once against the shared stdlib (shared-libraries.md);
        # `scons test_shared` runs the whole battery that way.
        "--shared-subset",
    ]
    if stdlib_flavor == "o0":
        # test_stdlib_bundle_e2e consumes this build's own stdlib bundle rather than building another one.
        harness_argv += ["--stdlib-bundle", str(directories.stdlib_bundles_dir / stdlib_support.stdlib_bundle_dirname(
            natpy_version, stdlib_support.stdlib_flavor_with_linkage(stdlib_flavor, "static")))]
    # `test_part=K/N`: one of the N parts of the battery, for as many machines (testing.md §9). The last one has the C++
    # unit tests.
    test_part = ARGUMENTS.get("test_part", "1/1")
    if re.fullmatch(r"[1-9]\d*/[1-9]\d*", test_part) is None:
        raise SystemExit(f"test_part must be K/N, not {test_part!r}")
    harness_argv += ["--part", test_part]
    has_unit_tests = len(set(test_part.split("/"))) == 1
    coverage_compile_cache = directories.build_root / "compile-cache"
    if request.coverage:
        # A compile cache or a build state left by an earlier run would skip work of natpy that the profile has to see.
        harness_argv += ["--compile-cache", str(coverage_compile_cache),
                         "--coverage-stdlib", str(coverage_stdlib_dir / "bundles"),
                         "--coverage-out", str(directories.profile_dir / "programs.json")]
    if request.toolchain == ToolchainKind.MSVC:
        harness_argv += ["--windows-toolchain", "msvc"]
    if clang_cl_backend:
        # natpy autodetects clang-cl's compiler and archiver; the harness passes the toolchain on to every natpy run.
        for option in ("--cxx", "--ar"):
            at = harness_argv.index(option)
            del harness_argv[at:at + 2]
        harness_argv += ["--windows-toolchain", "clang-cl"]

    # The directories whose DLLs the programs this build produces import: the toolchain's own runtime (LLVM-mingw
    # only) comes first on the PATH of everything that runs a built program (the harness and its fixtures, the C++
    # tests), so a stale copy of those DLLs elsewhere on the agent's PATH never wins.
    toolchain_runtime_dirs = (
        mingw_support.resolve_llvm_mingw_runtime_dirs(mingw_toolchain_root) if mingw_toolchain_root is not None else []
    )
    # A clang-cl backend's programs load no LLVM-mingw DLL, but a sanitized one loads its LLVM's sanitizer runtime.
    harness_runtime_dirs = [
        *toolchain_runtime_dirs, *(_clang_cl_runtime_dirs(dict(env["ENV"])) if clang_cl_backend else [])
    ]

    def _run_test_harness(target, source, env):  # noqa: ANN001, ARG001
        # natpy's own directory holds the runtime DLLs next to natpy.exe; the toolchain's follow it.
        run_env = _with_path_prefix(
            dict(env["ENV"]), [plan.directories.executable_file.parent, *harness_runtime_dirs]
        )
        if request.coverage:
            shutil.rmtree(directories.build_root / "test-work", ignore_errors=True)
            shutil.rmtree(coverage_compile_cache, ignore_errors=True)
        return _run_profiled([_resolve_harness_python(), *harness_argv], run_env, "harness")

    test_harness_cmd = env.Alias(
        "test_harness",
        [executable, *stdlib_bundles, *coverage_stdlib] + fixture_files,
        _run_test_harness,
    )
    env.AlwaysBuild(test_harness_cmd)
    env.Clean(test_harness_cmd, str(directories.build_root / "test-work"))

    # The same fixtures against the stdlib's `-shared` twin (shared-libraries.md §3c): each one then checks that what
    # it uses crosses the library boundary. Its own work directory, so it can run beside test_harness.
    shared_harness_argv = [
        *[arg if arg != str(directories.build_root / "test-work") else str(directories.build_root / "test-work-shared")
          for arg in harness_argv if arg != "--shared-subset"],
        "--linkage", "shared", "--no-fuzz", "--no-library-bundle-e2e",
    ]

    def _run_shared_test_harness(target, source, env):  # noqa: ANN001, ARG001
        run_env = _with_path_prefix(
            dict(env["ENV"]), [plan.directories.executable_file.parent, *harness_runtime_dirs]
        )
        return run_cmd([_resolve_harness_python(), *shared_harness_argv], cwd=repo_root, env=run_env).returncode

    test_shared_cmd = env.Alias("test_shared", [executable, *stdlib_bundles] + fixture_files, _run_shared_test_harness)
    env.AlwaysBuild(test_shared_cmd)
    env.Clean(test_shared_cmd, str(directories.build_root / "test-work-shared"))

    # --- 3b: the hand-written C++ unit tests --------------------------------
    # The tests' linker (tests/harness/linker.py).
    test_link_flags = (["-fuse-ld=lld"] if request.host_platform == HostPlatform.LINUX
                       and request.toolchain == ToolchainKind.CLANG and shutil.which("ld.lld") else [])
    unit_test_env = natpy_env.Clone()
    unit_test_env.Append(LINKFLAGS=test_link_flags)
    unit_test_obj_dir = directories.obj_dir / "unit_tests"

    # A source shared by several tests is compiled once: every test links the same object node.
    unit_test_objects: dict[str, list] = {}

    def _compile_and_link_cpp_test(name: str, extra_sources: list[str], extra_objects: list | None = None):
        """tests/unit/<name>.cpp plus `extra_sources` (.cpp or .c files, compiled with the unit-test environment)
        and `extra_objects` (object nodes built elsewhere, e.g. the natpy-only miniz object), linked into one
        executable named <name>."""
        sources = [str(repo_root / "tests" / "unit" / f"{name}.cpp")] + extra_sources
        objects = []
        for source_path in sources:
            if source_path not in unit_test_objects:
                relative = os.path.relpath(source_path, repo_root)
                stem = os.path.splitext(relative)[0].replace(os.sep, "_").replace("/", "_")
                target_path = unit_test_obj_dir / (stem + unit_test_env["OBJSUFFIX"])
                unit_test_objects[source_path] = unit_test_env.Object(target=str(target_path), source=source_path)
            objects += unit_test_objects[source_path]
        objects += list(extra_objects or [])
        return unit_test_env.Program(target=str(directories.output_dir / name), source=objects + windows_resources)

    def _src(*parts: str) -> str:
        return str(repo_root.joinpath("src", *parts))

    # Source groups the unit tests link: each test gets the translation units its subject can call, so a test can
    # grow without changes to this wiring.
    json_sources = [_src("frontend", "json.cpp")]
    terminal_sources = [_src("cli", "terminal.cpp")]
    cli_sources = [_src("cli", "args.cpp"), _src("cli", "config.cpp")] + terminal_sources
    flavor_sources = [_src("driver", "flavor.cpp")]
    process_sources = [_src("backend", "process.cpp")] + terminal_sources
    cxx_invoke_sources = [_src("backend", "cxx_invoke.cpp")]
    package_sources = [
        _src("package", "pep.cpp"),
        _src("package", "sha256.cpp"),
        _src("package", "zip_writer.cpp"),
        _src("package", "wheel.cpp"),
    ]

    interface_io_test = _compile_and_link_cpp_test("interface_io_roundtrip_test", [_src("sema", "interface_io.cpp")])
    cxx_invoke_test = _compile_and_link_cpp_test("cxx_invoke_msvc_test", cxx_invoke_sources + process_sources)
    driver_toolchain_test = _compile_and_link_cpp_test("driver_toolchain_test", cxx_invoke_sources + process_sources)
    json_test = _compile_and_link_cpp_test("json_test", json_sources)
    vcxproj_test = _compile_and_link_cpp_test(
        "vcxproj_test",
        [_src("backend", "vcxproj.cpp")] + cxx_invoke_sources + process_sources + json_sources,
    )
    cli_args_test = _compile_and_link_cpp_test("cli_args_test", cli_sources)
    backend_process_test = _compile_and_link_cpp_test("backend_process_test", process_sources + cxx_invoke_sources)
    package_test = _compile_and_link_cpp_test(
        "package_test", package_sources + json_sources, extra_objects=miniz_natpy_objects
    )
    pyproject_test = _compile_and_link_cpp_test(
        "pyproject_test",
        [_src("project", "pyproject.cpp"), _src("project", "recipe_file.cpp")]
        + package_sources
        + json_sources
        + cli_sources
        + flavor_sources
        + [_src("backend", "process.cpp")],
        extra_objects=miniz_natpy_objects,
    )
    lock_check_test = _compile_and_link_cpp_test(
        "lock_check_test",
        [_src("project", "lock_check.cpp"), _src("package", "pep.cpp")],
    )
    bundle_search_test = _compile_and_link_cpp_test(
        "bundle_search_test",
        [_src("driver", "bundle_search.cpp"), _src("driver", "bundle_manifest.cpp"), _src("package", "pep.cpp")]
        + json_sources
        + flavor_sources
        + process_sources,
    )
    # The driver's and project mode's own tests link natpy's objects, all but main's: what they test calls into most of
    # the compiler.
    def _link_against_natpy(name: str):
        objects = unit_test_env.Object(
            target=str(unit_test_obj_dir / (name + unit_test_env["OBJSUFFIX"])),
            source=str(repo_root / "tests" / "unit" / f"{name}.cpp"),
        )
        return link_env.Program(
            target=str(directories.output_dir / name),
            source=objects + natpy_objects[1:] + windows_resources + cpython_ast_lib,
            LIBS=link_libs,
            LINKFLAGS=link_env["LINKFLAGS"] + test_link_flags,
        )

    driver_bundles_test = _link_against_natpy("driver_bundles_test")
    driver_layout_test = _link_against_natpy("driver_layout_test")
    driver_requests_test = _link_against_natpy("driver_requests_test")
    project_run_test = _link_against_natpy("project_run_test")
    int_range_test = _link_against_natpy("int_range_test")
    terminal_test = _compile_and_link_cpp_test("terminal_test", terminal_sources + [_src("diagnostics", "render.cpp")] + json_sources)
    incremental_test = _compile_and_link_cpp_test("incremental_test", [_src("driver", "incremental.cpp")] + json_sources)
    compile_cache_test = _compile_and_link_cpp_test(
        "compile_cache_test", [_src("driver", "compile_cache.cpp"), _src("driver", "incremental.cpp")] + json_sources
    )
    noexcept_check_test = _compile_and_link_cpp_test(
        "noexcept_check_test", [_src("codegen", "noexcept_check.cpp"), _src("codegen", "cpp_text.cpp")]
    )
    conversion_verify_test = _compile_and_link_cpp_test(
        "conversion_verify_test",
        [_src("analysis", "conversion_verify.cpp"), _src("ir", "conversion.cpp"), _src("sema", "variance.cpp"),
         _src("sema", "types.cpp"), _src("sema", "settle_conversions.cpp")],
    )
    operator_rules_test = _compile_and_link_cpp_test(
        "operator_rules_test", [_src("sema", "operator_rules.cpp"), _src("ir", "conversion.cpp"), _src("sema", "types.cpp")]
    )
    ownership_verify_test = _compile_and_link_cpp_test(
        "ownership_verify_test",
        [_src("analysis", "ownership_verify.cpp"), _src("analysis", "operand_use.cpp"), _src("ir", "conversion.cpp"),
         _src("sema", "types.cpp")],
    )
    shape_verify_test = _compile_and_link_cpp_test(
        "shape_verify_test",
        [_src("analysis", "shape_verify.cpp"), _src("ir", "conversion.cpp"), _src("sema", "types.cpp")],
    )
    class_cycles_test = _compile_and_link_cpp_test(
        "class_cycles_test",
        [_src("analysis", "class_cycles.cpp"), _src("ir", "conversion.cpp"), _src("sema", "types.cpp")],
    )
    cpp_text_test = _compile_and_link_cpp_test("cpp_text_test", [_src("codegen", "cpp_text.cpp")])
    invariants_test = _compile_and_link_cpp_test("invariants_test", [])

    runtime_test_libs = [] if request.target_platform == request.target_platform.WINDOWS_DESKTOP else ["pthread"]

    runtime_test_env_gc = env.Clone()
    runtime_test_env_gc.Append(
        CPPPATH=[str(repo_root / "runtime" / "include"), str(repo_root / "third_party" / "sgcl")]
    )
    runtime_test_env_no_gc = env.Clone()
    runtime_test_env_no_gc.Append(CPPPATH=[str(repo_root / "runtime" / "include")])
    runtime_test_env_no_gc.Append(CPPDEFINES=[("NATPY_RT_NO_GC", None)])
    # The runtime compiles here with the RTTI setting emitted code gets (compile_rtti, runtime-type-info.md §8):
    # off except where libc++ compares exception typeinfo by address (the macOS host).
    for rt_env in (runtime_test_env_gc, runtime_test_env_no_gc):
        rt_env.Append(LINKFLAGS=test_link_flags)
        if request.toolchain == ToolchainKind.MSVC:
            rt_env["CXXFLAGS"] = [f for f in rt_env["CXXFLAGS"] if f != "/GR"] + ["/GR-"]
        elif request.target_platform != request.target_platform.MACOS_DESKTOP:
            rt_env.Append(CXXFLAGS=["-fno-rtti"])

        if request.coverage:
            rt_env.Append(CCFLAGS=coverage_support.program_flags(), LINKFLAGS=["-fprofile-instr-generate"])

    # Every runtime test executable links tests/unit/rt_state_tu.cpp, the owner of the runtime's process-wide state
    # where no `builtins` is linked (shared-libraries.md I1), compiled once per backend.
    unit_test_dir = str(repo_root / "tests" / "unit")
    runtime_test_exes: dict[str, object] = {}
    for backend, base_env in (("gc", runtime_test_env_gc), ("no_gc", runtime_test_env_no_gc)):
        backend_env = base_env.Clone()
        backend_env.Append(CPPPATH=[unit_test_dir])
        state_obj = backend_env.Object(
            target=str(unit_test_obj_dir / (f"rt_state_tu_{backend}" + backend_env["OBJSUFFIX"])),
            source=str(repo_root / "tests" / "unit" / "rt_state_tu.cpp"),
        )
        for exe_name, source in (
            ("natpy_runtime_tests", repo_root / "runtime" / "tests" / "runtime_tests.cpp"),
            # StringStorage's checkpoint table (tests/unit/string_storage_test.cpp).
            ("natpy_string_storage_test", repo_root / "tests" / "unit" / "string_storage_test.cpp"),
            ("natpy_runtime_process_test", repo_root / "tests" / "unit" / "runtime_process_test.cpp"),
            # NTI lookups and binding (runtime/include/natpy_rt/type_info.h).
            ("natpy_type_info_test", repo_root / "tests" / "unit" / "type_info_test.cpp"),
            # The Python class of a C++ library exception (runtime/include/natpy_rt/detail/foreign_impl.h).
            ("natpy_foreign_exception_test", repo_root / "tests" / "unit" / "foreign_exception_test.cpp"),
            # Runtime helpers with no NatPy program to reach them: null handles, constexpr tables, native integers.
            ("natpy_runtime_helpers_test", repo_root / "tests" / "unit" / "runtime_helpers_test.cpp"),
            # The comparisons and searches behind the containers, over operand types few programs combine.
            ("natpy_runtime_containers_test", repo_root / "tests" / "unit" / "runtime_containers_test.cpp"),
            # What the runtime does with any object: text, exceptions, type tables, tuples, threads.
            ("natpy_runtime_objects_test", repo_root / "tests" / "unit" / "runtime_objects_test.cpp"),
            # Coroutines and their driver (runtime/include/natpy_rt/async.h).
            ("natpy_async_test", repo_root / "tests" / "unit" / "async_test.cpp"),
            # The stdlib's glue to the platform: refused system calls and malformed text.
            ("natpy_runtime_native_test", repo_root / "tests" / "unit" / "runtime_native_test.cpp"),
            # The no-GC storage of a list of handles (runtime/include/natpy_rt/detail/ref_list_storage.h).
            ("natpy_ref_list_storage_test", repo_root / "tests" / "unit" / "ref_list_storage_test.cpp"),
            # The no-GC small-block allocator (runtime/include/natpy_rt/detail/small_alloc.h).
            ("natpy_small_alloc_test", repo_root / "tests" / "unit" / "small_alloc_test.cpp"),
            # The no-GC bounded release (runtime/include/natpy_rt/detail/release.h).
            ("natpy_release_test", repo_root / "tests" / "unit" / "release_test.cpp"),
        ):
            obj = backend_env.Object(
                target=str(unit_test_obj_dir / (f"{exe_name}_{backend}" + backend_env["OBJSUFFIX"])),
                source=str(source),
            )
            runtime_test_exes[f"{exe_name}_{backend}"] = backend_env.Program(
                target=str(directories.output_dir / f"{exe_name}_{backend}"),
                source=obj + state_obj,
                LIBS=runtime_test_libs,
            )

    def _make_run_cpp_test_action(executable_node):
        def _run_cpp_test(target, source, env):  # noqa: ANN001, ARG001
            # The test binary finds its runtime DLLs through PATH, so the toolchain's own directories come first.
            run_env = _with_path_prefix(dict(env["ENV"]), toolchain_runtime_dirs)
            return _run_profiled([str(executable_node)], run_env, Path(str(executable_node)).stem, runs_natpy=False)

        return _run_cpp_test

    cpp_test_runs = []
    for test_name, test_exe in (
        ("natpy_interface_io_roundtrip_test", interface_io_test),
        ("natpy_cxx_invoke_msvc_test", cxx_invoke_test),
        ("natpy_driver_toolchain_test", driver_toolchain_test),
        ("natpy_json_test", json_test),
        ("natpy_vcxproj_test", vcxproj_test),
        ("natpy_cli_args_test", cli_args_test),
        ("natpy_backend_process_test", backend_process_test),
        ("natpy_package_test", package_test),
        ("natpy_pyproject_test", pyproject_test),
        ("natpy_bundle_search_test", bundle_search_test),
        ("natpy_driver_bundles_test", driver_bundles_test),
        ("natpy_driver_layout_test", driver_layout_test),
        ("natpy_int_range_test", int_range_test),
        ("natpy_driver_requests_test", driver_requests_test),
        ("natpy_project_run_test", project_run_test),
        ("natpy_incremental_test", incremental_test),
        ("natpy_compile_cache_test", compile_cache_test),
        ("natpy_noexcept_check_test", noexcept_check_test),
        ("natpy_cpp_text_test", cpp_text_test),
        ("natpy_invariants_test", invariants_test),
        ("natpy_conversion_verify_test", conversion_verify_test),
        ("natpy_operator_rules_test", operator_rules_test),
        ("natpy_ownership_verify_test", ownership_verify_test),
        ("natpy_shape_verify_test", shape_verify_test),
        ("natpy_class_cycles_test", class_cycles_test),
        ("natpy_terminal_test", terminal_test),
        ("natpy_lock_check_test", lock_check_test),
        *sorted(runtime_test_exes.items()),
    ):
        run_test_cmd = env.Alias(test_name, test_exe, _make_run_cpp_test_action(test_exe[0]))
        env.AlwaysBuild(run_test_cmd)
        cpp_test_runs.append(run_test_cmd)

    # The stdlib-only Python self-test of builder/wheel_support.py (PEP 440 mapping, compiler-wheel writer, Mach-O
    # platform tag, release gate) rides along with the C++ unit tests; it needs no build output.
    def _run_wheel_support_selftest(target, source, env):  # noqa: ANN001, ARG001
        return run_cmd(
            [sys.executable, str(repo_root / "builder" / "wheel_support.py")], cwd=repo_root, check=False
        ).returncode

    wheel_support_test_cmd = env.Alias(
        "natpy_wheel_support_test",
        [
            str(repo_root / "builder" / "wheel_support.py"),
            str(repo_root / "tests" / "unit" / "data" / "pep440_git_describe_vectors.txt"),
            str(repo_root / "runtime" / "python" / "natpy_stdlib" / "pyproject.toml"),
        ],
        _run_wheel_support_selftest,
    )
    env.AlwaysBuild(wheel_support_test_cmd)
    cpp_test_runs.append(wheel_support_test_cmd)

    env.Alias("test_cpp", cpp_test_runs)
    test_cmd = env.Alias("test", [test_harness_cmd] + (cpp_test_runs if has_unit_tests else []))

    # --- 3c: coverage (coverage=1) -------------------------------------------
    if request.coverage:
        coverage_gate = [sys.executable, str(repo_root / "tools" / "coverage_gate.py")]
        coverage_out = directories.build_root / "coverage"
        measurement = str(coverage_out / "measurement.json")

        def _measure_coverage(target, source, env):  # noqa: ANN001, ARG001
            return run_cmd([*coverage_gate, "measure", "--build", str(directories.build_root), "--cxx", cxx,
                            "--part", test_part, "--out", measurement], cwd=repo_root, check=False, env=dict(env["ENV"])).returncode

        def _coverage_gate_action(arguments: list[str]):
            def _run_coverage_gate(target, source, env):  # noqa: ANN001, ARG001
                return run_cmd([*coverage_gate, *arguments], cwd=repo_root, check=False).returncode

            return _run_coverage_gate

        # A passing `test` leaves what this platform saw; CI judges the union of the platforms' files.
        env.AddPostAction(test_cmd, _measure_coverage)
        for alias, arguments in (("coverage", ["check", measurement, "--out", str(coverage_out)]),
                                 ("coverage_baseline", ["update", measurement])):
            env.AlwaysBuild(env.Alias(alias, test_cmd, _coverage_gate_action(arguments)))

    # =========================================================================
    # Packaging (opt-in alias only -- never part of env.Default()). See
    # builder/BUILDER.md's "Packaging" section for what this produces per
    # platform, and builder/packaging_support.py for the staging/archive
    # logic itself.
    # =========================================================================
    dist_dir = repo_root / "dist"
    package_version = packaging_support.resolve_version(ARGUMENTS.get("version"))
    # `wheel=1` makes `package` also write the compiler wheel from the same staged tree
    # (docs/04-compiler-internals/packaging.md section 5).
    wheel_requested = _get_bool_argument("wheel")

    def _run_package(target, source, env):  # noqa: ANN001, ARG001
        if request.target_platform == TargetPlatform.WINDOWS_DESKTOP:
            output_path = packaging_support.build_windows_zip(
                plan, repo_root, dist_dir, package_version, mingw_toolchain_root
            )
        elif request.target_platform == TargetPlatform.MACOS_DESKTOP:
            output_path = packaging_support.build_macos_dmg(plan, repo_root, dist_dir, package_version)
        else:
            # A Linux release is its wheels: there is no archive format of its own.
            output_path = None
            if not wheel_requested:
                print(f"[package] {request.target_platform.value} has no archive; wheel=1 writes the compiler wheel")
        if output_path is not None:
            print(f"[package] wrote {output_path}")

        if wheel_requested:
            try:
                wheel_path = packaging_support.build_compiler_wheel(
                    plan, repo_root, dist_dir, natpy_version, mingw_toolchain_root, dict(env["ENV"])
                )
            except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
                print(f"[package] cannot write the compiler wheel: {error}", file=sys.stderr)
                return 1
            print(f"[package] wrote {wheel_path}")
        return None

    package_cmd = env.Alias(
        "package",
        [executable, *stdlib_bundles] + stdlib_py_sources,
        _run_package,
    )
    env.AlwaysBuild(package_cmd)

    # --- the stdlib's wheels ----------------------------------------------------------------------------------
    # The stdlib is a NatPy library project of its own (runtime/python/natpy_stdlib/pyproject.toml). Both aliases run
    # the `natpy` this build produced in project mode, with the toolchain's environment (env["ENV"] carries MSVC's
    # INCLUDE/LIB/PATH), and write into dist/natpy-stdlib. `stdlib_wheels` builds the payload wheels of the variants
    # for this toolchain's host triple; `stdlib_umbrella_wheel` writes the metadata-only `natpy-stdlib` wheel, which
    # is published after the payloads of every leg.
    stdlib_pyproject = packaging_support.stdlib_project_dir(repo_root) / "pyproject.toml"

    def _stdlib_variant_patterns() -> list[str] | None:
        """`stdlib_variants=ios-*-o0,macos-o0`: fnmatch patterns restricting `stdlib_wheels` to some variants."""
        text = ARGUMENTS.get("stdlib_variants", "")
        return [pattern.strip() for pattern in text.split(",") if pattern.strip()] or None

    def _run_stdlib_wheels(target, source, env):  # noqa: ANN001, ARG001
        try:
            variants = packaging_support.build_stdlib_wheels(
                plan, repo_root, dist_dir, cxx, ar, dict(env["ENV"]), only=_stdlib_variant_patterns()
            )
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            print(f"[stdlib_wheels] failed: {error}", file=sys.stderr)
            return 1
        print(f"[stdlib_wheels] built {', '.join(variants)}; wheels in {packaging_support.stdlib_wheel_dir(dist_dir)}")
        return None

    stdlib_wheels_cmd = env.Alias("stdlib_wheels", [executable, str(stdlib_pyproject)], _run_stdlib_wheels)
    env.AlwaysBuild(stdlib_wheels_cmd)

    # `web_smoke`: the one check that runs a WebAssembly program (tests/web/smoke.py, under the Node of the Emscripten
    # SDK), built against the `web-o0` stdlib payload it builds first.
    def _run_web_smoke(target, source, env):  # noqa: ANN001, ARG001
        try:
            packaging_support.run_web_smoke(plan, repo_root, dict(env["ENV"]))
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            print(f"[web_smoke] failed: {error}", file=sys.stderr)
            return 1
        print("[web_smoke] tests/web/smoke.py passed")
        return None

    web_smoke_cmd = env.Alias(
        "web_smoke",
        [executable, str(stdlib_pyproject), str(repo_root / "tests" / "web" / "smoke.py")],
        _run_web_smoke,
    )
    env.AlwaysBuild(web_smoke_cmd)

    # `web_compiler`: natpy itself as WebAssembly, for a page that compiles in the browser, and its test under Node.
    def _run_web_compiler(target, source, env):  # noqa: ANN001, ARG001
        try:
            out = packaging_support.run_web_compiler(
                plan, repo_root, natpy_version, GetOption("num_jobs"), dict(env["ENV"]))
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            print(f"[web_compiler] failed: {error}", file=sys.stderr)
            return 1
        print(f"[web_compiler] tests/web/compiler.mjs passed; natpy.mjs and natpy.wasm are in {out}")
        return None

    web_compiler_cmd = env.Alias(
        "web_compiler",
        [executable, str(stdlib_pyproject), str(repo_root / "tests" / "web" / "compiler.mjs")],
        _run_web_compiler,
    )
    env.AlwaysBuild(web_compiler_cmd)
    # Both build the `web-o0` bundle in the same directory: a shared side effect keeps SCons from running them together.
    env.SideEffect(str(repo_root / "build" / "natpy-stdlib" / "web-o0.serial"), [web_smoke_cmd, web_compiler_cmd])

    # `android_smoke`: the check that runs Android programs and a library (tests/android/), on this machine and on the
    # device `ANDROID_SERIAL` names, against the `android-*-o0` stdlib payloads it builds first.
    def _run_android_smoke(target, source, env):  # noqa: ANN001, ARG001
        try:
            packaging_support.run_android_smoke(plan, repo_root, dict(env["ENV"]))
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            print(f"[android_smoke] failed: {error}", file=sys.stderr)
            return 1
        print("[android_smoke] tests/android/smoke.py passed")
        return None

    env.AlwaysBuild(env.Alias(
        "android_smoke",
        [executable, str(stdlib_pyproject), *(str(repo_root / "tests" / "android" / name) for name in ("smoke.py", "host.c"))],
        _run_android_smoke,
    ))

    def _run_stdlib_umbrella_wheel(target, source, env):  # noqa: ANN001, ARG001
        try:
            packaging_support.build_stdlib_umbrella_wheel(plan, repo_root, dist_dir, dict(env["ENV"]))
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
            print(f"[stdlib_umbrella_wheel] failed: {error}", file=sys.stderr)
            return 1
        print(f"[stdlib_umbrella_wheel] wrote the umbrella wheel into {packaging_support.stdlib_wheel_dir(dist_dir)}")
        return None

    stdlib_umbrella_wheel_cmd = env.Alias(
        "stdlib_umbrella_wheel", [executable, str(stdlib_pyproject)], _run_stdlib_umbrella_wheel
    )
    env.AlwaysBuild(stdlib_umbrella_wheel_cmd)

    env.Default(executable)
