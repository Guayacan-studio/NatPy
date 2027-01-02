# NatPy User Manual

NatPy compiles **statically typed Python** modules to C++ and then to a native
executable. It uses the CPython 3.14 parser, so if you know Python 3.14 you
already know the syntax; this page covers only what is different.

Spanish version: [user-manual-es.md](user-manual-es.md).

## 1. Install

Unpack the release archive and put its `bin/` directory on your `PATH`. (You
can instead install the compiler with `uv` into your
project's virtual environment; see §4.) NatPy also needs a C++20 compiler,
because it hands the generated C++ to one:

| OS | Compiler |
|---|---|
| macOS | Xcode command-line tools (`xcode-select --install`) |
| Windows | LLVM-mingw `clang++` on `PATH`; or Visual Studio Build Tools from a Developer Command Prompt, then add `--windows-toolchain msvc` |
| Linux | Clang 19 or later with `ld.lld` (`apt install clang lld`; on Ubuntu 24.04 `apt install clang-19 lld-19`, with `/usr/lib/llvm-19/bin` on `PATH`), on glibc 2.39 or later |

Check it with `natpy --version`.

## 2. Hello, NatPy

```python
# src/hello.py
def greet(name: str) -> str:
    return f"hello {name}"

def __main__() -> int:          # the program starts here; the return value is the exit code
    print(greet("world"))
    return 0
```

```bash
natpy -O3 -flto -I src --main hello -o hello src/hello.py
./hello
```

There is no `if __name__ == "__main__":`; NatPy calls `__main__()` for you.

> **Why `-O3 -flto`?** The standard library ships precompiled per optimization
> flavor, and releases ship that one. If `natpy` says
> `stdlib flavor 'o0' not found ... (available: o3-lto)`, pass the flags of the
> flavor it lists.

## 3. Everyday commands

| You want to | Run |
|---|---|
| Type-check only (fast, writes nothing) | `natpy --check -I src src` |
| Look at the generated C++ | `natpy -c --out-dir gen -I src src` |
| Build an executable | `natpy -O3 -flto -I src --main app -o app src` |
| Debug info / refcounting instead of GC | add `-g` / `--no-gc` |
| Machine-readable errors | add `--error-format json` |
| See every command natpy runs | add `-v` |

`-I src` says module names start at `src`; the final `src` says *compile
everything inside it*. **Only modules you list as inputs are compiled**, even
if another module imports them. `--main` is needed when more than one module is
compiled. Generated files go to `./natpy-out` (change with `--out-dir`).

Every option is listed in [cli.md](04-compiler-internals/cli.md).

## 4. Projects (`pyproject.toml`)

When the command line grows, describe the build in the `pyproject.toml` at the
root of your project and run `natpy` with no arguments. A minimal project:

```toml
# pyproject.toml
[project]
name = "hello"
version = "0.1.0"

[tool.natpy]
main = "hello"        # the entry module
target = "host"       # build for this machine
optimize = 3
lto = true
```

```bash
natpy                 # builds build/natpy/default/hello from src/
natpy --check         # the same project, type-check only
```

`natpy` looks for a `pyproject.toml` from the current directory upward, and the
first one it finds must have a `[tool.natpy]` table to count. The keys are the
command-line options spelled as settings (`optimize` is `-O`, `lto` is `-flto`,
`defines` is `-D`, ...), and an option you still type wins over the file.

**One recipe per target.** Add a `[tool.natpy.variants.<name>]` table for each
target (compiler, flags, SDK environment) and pick one by name:

```toml
[tool.natpy.variants.arm-linux]
target = "linux-arm64"
cxx = "${TOOLS}/clang++"   # ${NAME} reads an environment variable
ar = "${TOOLS}/llvm-ar"                            # ${NAME:-default} gives it a default
```

```bash
natpy --list-variants           # what the project can build
natpy --variant arm-linux   # build that recipe
```

**Reuse a target recipe.** What is true of a target whatever the program is
(compiler, SDK environment, defines, flags) can be written once as a *recipe*
and named by every variant that builds for that target, or taken from a library
that publishes it: the stdlib publishes one per platform (`windows-gnu`,
`macos`, `linux`, `ios-arm64`, `ios-simulator-arm64`, `android-arm64-v8a`, `android-x86_64`, `web`). The consoles' recipes and stdlib are
not published: see [project-config.md](04-compiler-internals/project-config.md), section 11.3.

```toml
[tool.natpy.recipes.arm-linux]                # your own
target = "linux-arm64"
cxx = "${TOOLS}/clang++"

[tool.natpy.variants.game-linux]
recipe = "arm-linux"
main = "game.main"

[tool.natpy.variants.game-android]
recipe = "natpy-stdlib:android-arm64-v8a"
emit = "shared"

[tool.natpy.variants.game-ios]
recipe = "natpy-stdlib:ios-arm64"             # the stdlib's: the SDK, the target and the flags
main = "game.main"
optimize = 3
```

A recipe says how to build for a target, never what to build or how to optimize:
the program (`main`, `sources`, ...) and the flavor (`optimize`, `lto`, ...) stay
in your variant, which can still override anything the recipe sets. A published
recipe is read from the virtual environment, so run `uv sync` first (`uv sync
--group natpy` for the stdlib's), and it reads the SDK location from an
environment variable you define: `IOS_SDK` and `IOS_SIMULATOR_SDK` for the iOS ones (Xcode's
default paths when unset), `NDK_BIN` for the Android ones (the `bin` directory of the NDK's Clang); the `web` recipe (the browser, through Emscripten) reads none
and finds `em++` and `emar` on `PATH`. You may name the recipes of `natpy-stdlib` and of the
libraries you list in `dependencies`; `natpy -v` prints which recipes a build
used and where it read them. A library publishes its own with
`[tool.natpy.recipes.<name>]` tables and `natpy --emit umbrella-wheel`. Every
recipe of a library project is published, so a local one that names a directory of
the project (`include-dirs = ["third_party/inc"]`) needs `publish = false` to stay
private; the recipes of an application project are always local (see
[project-config.md](04-compiler-internals/project-config.md), sections 4.9 and
12).

**Libraries and the compiler from a registry.** NatPy libraries are installed
with [`uv`](https://docs.astral.sh/uv/): list them in `dependencies`, pick the
targets you build for with an extra, and pin the compiler in a dependency
group:

```toml
[project]
dependencies = ["mylib>=1.2"]

[project.optional-dependencies]
ps5 = ["mylib[ps5]", "natpy-stdlib[ps5]"]    # what `uv sync --extra ps5` installs

[dependency-groups]
natpy = ["natpy-compiler==1.25.0"]           # the compiler (a wheel per platform)

[tool.uv]
package = false

[[tool.uv.index]]                            # the compiler and the stdlib
name = "natpy"
url = "https://pypi.guayacan.studio/simple/"

[[tool.uv.index]]                            # only for libraries of your own registry
name = "myregistry"
url = "https://forgejo.example.org/api/packages/my-org/pypi/simple"

[tool.uv.sources]
natpy-compiler = { index = "natpy" }
natpy-stdlib = { index = "natpy" }
mylib = { index = "myregistry" }
```

```bash
uv sync --group natpy --extra ps5     # compiler, libraries and stdlib for ps5 into .venv
uv run --no-sync natpy --variant ps5  # natpy finds .venv by itself; no --lib needed
```

`mylib[ps5]` installs every flavor of `mylib` for the PS5. To install one flavor
only, add the flavor to the extra: `mylib[ps5-os]` downloads just the `os`
payload of `mylib`, of the libraries it depends on and of the stdlib (they must
all publish `os` for `ps5`, or `natpy` stops with a message that names the
flavors they do publish). A library can pack several flavors of a target in one
payload; the others in it then come along. A project that declares `ps5-os` among its extras
gets `--extra ps5-os` from `--list-variants` for a variant built at `os`.

`natpy --check-lock` checks the lock without building anything: the compiler,
`natpy-stdlib` and the per-target stdlib wheels in `uv.lock` must all be at the
version of the `natpy` you run (exit 0 when they are, 1 with the offending
entries and their lines when they are not):

```bash
uv run --no-sync natpy --check-lock   # reads ./uv.lock; --lock <path> names another
```

### Docs that come with a library

A library can ship its documentation and other files with it: `docs` and `assets`
in its `[tool.natpy]` (globs such as `"docs/**/*.md"`; its `readme` is always
included) go into its wheels, and `uv sync` installs them in your environment as
`.venv/lib/natpy/docs/<library>/` and `.venv/lib/natpy/assets/<library>/`. NatPy's
own manual and specification are installed the same way, as
`.venv/lib/natpy/docs/natpy/`. To see what is there:

```bash
uv run --no-sync natpy --list-docs        # every library's docs and assets, one file per line
uv run --no-sync natpy --list-docs-json   # the same as JSON, for scripts and agents
```

The keys are described in
[project-config.md §4.10](04-compiler-internals/project-config.md#410-docs-and-assets).

A private registry reads its credentials from `UV_INDEX_MYREGISTRY_USERNAME` and
`UV_INDEX_MYREGISTRY_PASSWORD`. Do not mark the index `explicit = true`: the
per-target wheels that `mylib[ps5]` pulls in could then not be found. A commented
starting point is
[`pyproject.toml.example`](../pyproject.toml.example); every setting is in
[project-config.md](04-compiler-internals/project-config.md), and how libraries
travel as wheels is in
[wheel-distribution.md](04-compiler-internals/wheel-distribution.md).

## 5. What differs from plain Python

**1. The module top level holds declarations only:** imports, `def`, `class`,
`name: Type = value` and `type X = ...`. No bare statements or untyped globals.
Imports and classes live at module level, never inside a function.

```python
LIMIT: int = 5          # ok
print("hi")             # error: statement of kind 'Expr' is not allowed at module top level
```

**2. Annotate every parameter and return type.** Locals are inferred, and a
variable keeps its type (`x = 1` then `x = "a"` is an error).

```python
def add(x: int, y: int = 10) -> int:
    return x + y
```

**3. Declare fields in the class body.** Assigning `self.x` without a
declaration is an error.

```python
class Box:
    v: int                       # required
    def __init__(self, v: int) -> None:
        self.v = v
```

**4. `None` needs `T | None`.** Narrow it before use with `if x is not None:` or
`assert x is not None`. Using an un-narrowed value (attribute, method call,
subscript, `for`, `len()`, arithmetic) is a compile error.

```python
def find(items: list[Box], v: int) -> Box | None:
    for b in items:
        if b.v == v:
            return b
    return None
```

**5. `A | B` is allowed only in parameter types** (it is shorthand for overloads),
not in returns, fields or variables. There, use a common base class or `Protocol`,
or `object` narrowed with `isinstance()`; `T | None` is always fine.

**6. `int` is a 64-bit integer.** There are no arbitrary-precision integers.

**7. A local must be assigned on every path before it is read**
(`possibly unbound` is a compile error). `return`, `break` and `continue` inside
`finally` are errors too.

**8. Closures copy what they capture.** Do not change a captured variable
afterwards, and a nested function cannot call itself.

**9. Small immutable data: use `@value_type`.** It is a plain struct with no heap
allocation. Importing `natpy` is NatPy-specific; to run the file under CPython
put `runtime/python` of a NatPy source checkout on `PYTHONPATH`.

```python
from dataclasses import dataclass
from natpy import value_type

@dataclass(frozen=True)
@value_type
class Point:
    x: float
    y: float
```

**10. `_` in an unpacking or `for` target is a wildcard** (`a, _ = pair`,
`for _, _ in rows`) in a function that never reads `_`: it can repeat and have any type.
If the function reads `_`, it is an ordinary variable, as in Python.

**11. `dict` and `set` do not iterate in insertion order.** `for k in d`, `d.items()`,
`list(s)` and `json.dumps(d)` follow the hash table's order, which is unspecified and
differs between runs and builds. If the order reaches output, a file or a test,
use `sorted(d)`, a `list`, or `collections.OrderedDict`.

## 6. What you can use

f-strings, `*args`/`**kwargs`, classes and inheritance, `@dataclass`, enums,
generics (`class Box[T]`), generators, comprehensions, exceptions (including your
own classes), `match` / `case`, `Final`, and real parallel threads (`threading`, no GIL).

`match` takes every pattern of Python. The compiler knows the subject's type, so a pattern that can never match is an
error, and a function whose cases take every member of an enum needs no `return` after them:

```python
def area(s: Shape) -> float:
    match s:
        case Circle(r):
            return 3.14159 * r * r
        case Rect(w, h) if w == h:
            return w * w
        case Rect(w, h):
            return w * h
        case _:
            return 0.0
```

End a `match` that must take every value with `case _: assert_never(x)` (`from typing import assert_never`): it does not
compile while a value is left. A `list` or `dict` pattern needs a subject typed as one, so test an `object` with
`isinstance(x, list[int])` first.

`async` / `await` work as in Python, with `asyncio`'s tasks, groups, timeouts, queues and locks
([async.md](03-semantics/async.md)). `gather` of results of different types gives a tuple.

A subset of the standard library is available: `abc`, `argparse`, `array`,
`asyncio`, `atexit`, `collections`, `copy`, `csv`, `dataclasses`, `datetime`, `enum`,
`functools`, `gc`, `html`, `io`, `itertools`, `json`, `logging`, `math`, `os`,
`pathlib`, `pickle`, `platform`, `random`, `re`, `signal`, `stat`, `string`,
`struct`, `sys`, `threading`, `time`, `types`, `typing`, `unittest`, `uuid`,
`zipfile`, `zlib`. Third-party Python packages cannot be imported; compiled
NatPy libraries can (§4).

## 7. What does not work (yet)

- The builtin `input()` is a compile error, and so is the builtin `open()`: write `from io import open` for
  text files (the usual `open(path, "r", encoding=...)`, usable in a `with`), `io.open_binary(path, "rb")`
  for binary ones, or `pathlib.Path.open()`.
- `asyncio` has no sockets, streams, subprocesses or signals, and there is no `except*` and no asynchronous generator
  expression ([async.md](03-semantics/async.md)).
- `typing.NamedTuple`, `typing.TypedDict` and `collections.namedtuple`
  (use a frozen `@dataclass`, or a plain `tuple[...]`).
- `enum.Flag` / `enum.IntFlag`, and enum members that hold objects or tuples
  (use an `IntEnum` with `RW = R | W` members, and a `dict` keyed by the member).
- Imports must form a tree: a cycle is a compile error. Move the shared code to
  a third module.
- Dynamic Python: `eval`, monkey-patching, runtime class changes.

## 8. Exit codes

| `natpy` exits | Meaning |
|---|---|
| `0` | Success |
| `1` | Your code has an error (the message points at the line), or a NatPy library your project needs is not installed for the target (`uv sync`) |
| `2` | Bad command line, or a mistake in `pyproject.toml` (also: `--main` missing, or no `__main__`) |
| `3` | The C++ compiler failed on generated code: a NatPy bug, please report it |
| `4` | Internal compiler error: please report it |

Your program's own exit code is what `__main__()` returns.

## 9. Reading errors

```
bad.py:1:6: error: parameter 'x' has no type annotation; ... [resolve]
```

That is `file:line:col: severity: message [stage]`. The common ones:

| Message contains | Fix |
|---|---|
| `has no type annotation` | annotate the parameter |
| `declares no field 'x'` | add `x: T` to the class body |
| `possibly-None value` | narrow it first (`if x is not None:` / `assert`) |
| `is not supported` | the construct does not exist in NatPy yet |
| `cannot assign None to a value of type` | write `T \| None` |
| `incompatible type` | the value's type is not the declared one |
| `a union type is only allowed in a parameter annotation` | use it only in parameters; elsewhere a base class or `object` + `isinstance` |
| `possibly unbound` | assign the local on every path |
| `not allowed at module top level` | move it into `__main__()` or annotate it |
| `unknown module` | pass the module (or its directory) as an input |
| `import cycle detected` | break the cycle |
| `missing required argument` / `too many positional arguments` | fix the call |

## 10. Check your program against CPython

A NatPy program is valid Python, so CPython is a free reference:

```bash
cd src && python3 -c "import hello, sys; sys.exit(hello.__main__())"
```

The output should match the compiled program's.

## 11. Going further

- Build for other platforms (consoles, ARM64, Android): variants in `pyproject.toml` (§4) and the [README](../README.md#building-for-other-targets-consoles-arm64-android-).
- Share compiled libraries (`.natpylib`): [library-bundles.md](04-compiler-internals/library-bundles.md) and, as wheels, [wheel-distribution.md](04-compiler-internals/wheel-distribution.md).
- The full specification: [docs/README.md](README.md).
