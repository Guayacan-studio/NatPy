# Local Wheels — Trying a Change Before It Is Released

> How to use a change to the compiler, the stdlib or a NatPy library in the
> project that needs it **without** a pull request, a tag and a release build
> (an hour or more). The wheels of [wheel-distribution.md](wheel-distribution.md)
> are built on this machine and installed into the consumer's virtual
> environment over whatever `uv sync` put there. This is the standard way for a
> compiler fix, a stdlib fix, a library and a program to be developed together.

## 1. The idea

Everything a project consumes from NatPy is a wheel: the compiler (`natpy-compiler`), the
stdlib (`natpy-stdlib` plus its payloads, one or two per target and linkage) and every library
(`mylib` plus its payloads). A wheel built locally is the same file the registry
would serve, with a *local* version (`1.18.2.post2+gb054546e`: the commits since
the tag and the hash, `+dirty` for uncommitted changes). Installing it with
`uv pip install --no-deps --reinstall --no-index` replaces the registry's copy in
that one environment; nothing is published, `uv.lock` and `pyproject.toml` stay
as they are, and `uv sync --locked` puts the registry's versions back.

```
NatPy checkout ──build──► compiler + stdlib wheels ────┐
                                                       ├─install──► consumer's .venv ──► `uv run --no-sync …`
library checkout ─build──► mylib payload + umbrella ───┘
```

## 2. The compiler and the stdlib

`tools/local_wheels.py` (Python standard library and `uv` only) wraps it:

```sh
# In the NatPy checkout. Retail by default: a project's builds run the compiler a lot.
python tools/local_wheels.py build                                     # the whole stdlib matrix (many minutes)
python tools/local_wheels.py build --stdlib-variant macos-os-lto \     # or just the variants the project links
                                   --stdlib-variant macos-o0

# In any checkout, name the project (or its virtual environment):
python /path/to/NatPy/tools/local_wheels.py install ~/repos/mygame --target macos-universal
python /path/to/NatPy/tools/local_wheels.py status  ~/repos/mygame

cd ~/repos/mygame && uv run --no-sync scons test      # or: UV_NO_SYNC=1 scons test
uv sync --locked                                       # back to the registry's versions
```

`build` runs `scons package wheel=1 stdlib_wheels stdlib_umbrella_wheel`
([BUILDER.md](../../builder/BUILDER.md) "Wheels") or, with `--stdlib-variant`, the compiler wheel and
`natpy --project runtime/python/natpy_stdlib --variant <v> --emit wheel` for the named variants
(`--list-variants` names them) and the umbrella. The stdlib's payloads hold several flavors (`wheel-group`,
[project-config.md §4.6](project-config.md#46-variant-only-keys)), so one variant builds the others of its wheel too:
`macos-o0` also `macos-os`. Use a separate worktree for it when
another build of the same checkout is running: SCons state is per checkout.
`install` takes `--target <t>` to install only the stdlib payloads of that target
(the compiler, the umbrella and the other wheels always go) and `--wheels <dir>`
(repeatable) for other wheel directories; the default is this checkout's `dist/` and
`dist/natpy-stdlib/`.

## 3. A library, and a program that uses it

A library is developed the same way, one link further down the chain. In the
library's checkout build its wheels with `natpy` as for a release, without publishing
(`natpy --variant <v> --emit wheel -o dist`, then `natpy --emit umbrella-wheel -o dist`;
a library with a build graph of its own, like a real game's `scons engine_wheels`, has a
target for it), then install them, **after** the compiler and stdlib wheels they were
built with:

```sh
python NatPy/tools/local_wheels.py install ~/repos/mygame --target macos-universal   # the compiler and stdlib
python NatPy/tools/local_wheels.py install ~/repos/mygame --wheels ~/repos/mylib/dist  # then the library
```

Because `--no-deps` installs exactly the files named, the dependency closure of the
program (`uv sync` before the first install) supplies everything else, and a
same-version wheel on the registry can never shadow a local one (`--no-index`).

`install` also removes what the new wheels leave stale: a payload of a family it replaced at another version
(`natpy-stdlib-macos-universal-lto==1.18.2` when only the other payload was rebuilt), because NatPy refuses an
environment that holds one library at two versions. Build the payloads the project links, or accept that the others
disappear until `uv sync`.

## 4. What to know

- **`NATPY_LOCAL_WHEELS=1` is the convention** for a project whose own build graph syncs or checks the environment
  (a real game's `engine_link`: `uv sync --locked`, `natpy --check-lock`): with it set, those steps are skipped. A
  project with such steps honours it; every other command is run with `uv run --no-sync`.

- **Run with `--no-sync`.** `uv run` and `uv sync` make the environment match
  `uv.lock` and would remove the local wheels; `uv run --no-sync` (or `UV_NO_SYNC=1`)
  does not touch it. `uv sync --locked` is the way back.
- **`natpy --check-lock` fails** on a local version (it checks the installed packages
  against `uv.lock`); skip it in local runs. Never commit a `uv.lock` that names a local version.
- **A local version is refused by the registry** (`+…` segment); a release is built from a tag. Once the change
  is released, bump the pin with `uv lock --upgrade-package natpy-compiler` and drop the local install.
- **Rebuild when the source changes.** The wheels are snapshots: build again after
  every compiler or stdlib change, then install again (`--reinstall` is cheap).
- **One host.** `build` produces what this machine's toolchain can: the macOS stdlib
  payloads (and the iOS ones, with Xcode) on a Mac, the Windows ones on Windows. A target built elsewhere is
  checked by that platform's CI leg or the machine in `troubleshoot-windows-build-errors`.
- **A library in the chain** builds its own wheels with whatever graph it has (mygame: `scons engine_wheels
  engine_local_release engine_targets=macos flavors=o0` writes the payloads, the umbrella and the builder wheel to
  `dist/`) and the program installs that `dist/` with `--wheels`.
- **Self-test:** `python tools/local_wheels.py --self-test`.
- **Several projects.** Install into each one's environment; the wheels are read-only inputs, so one build serves all.
