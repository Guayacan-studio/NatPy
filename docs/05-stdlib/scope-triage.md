# Scope: what NatPy provides of CPython's builtins and `Lib/`

> What of CPython 3.14's [built-in types](https://docs.python.org/3.14/library/stdtypes.html) and `Lib/` NatPy provides,
> what it leaves out, and why. How a type or function behaves is specified in the document linked here; what a module
> covers and where it differs from CPython's is in the module's own docstring (`runtime/python/natpy_stdlib/`).

## Built-in types

| Type | Specified in | Not provided |
|---|---|---|
| `int`, `float`, `bool` | [operators-dunders.md §5](../03-semantics/operators-dunders.md), [builtins.md §3c](builtins.md) | integers beyond 64 bits; `as_integer_ratio`, `float.hex`, `float.fromhex` |
| `str` | [strings.md](../02-runtime-library/strings.md) | the two-argument `str(b, encoding)`: write `b.decode()` |
| `bytes`, `bytearray` | [collections.md §8](../02-runtime-library/collections.md) | the buffer protocol; the `%(key)` form of `bytes %`; codecs other than utf-8, ascii and latin-1 |
| `list`, `dict`, `set`, `frozenset` | [collections.md](../02-runtime-library/collections.md) | insertion order of `dict` (§1 there); a set operation that widens the element type (`{1} \| {"a"}`) |
| `tuple` | [tuple.md](../02-runtime-library/tuple.md), methods in [05-stdlib/tuple.md](tuple.md) | named tuples (tuple.md §6) |
| `range` | [builtins.md §3a](builtins.md), its loops in [control-flow.md §3](../03-semantics/control-flow.md) | |
| `type`, `property` | [builtins.md §3b](builtins.md), [classes-inheritance.md §7](../01-type-system/classes-inheritance.md) | `type(name, bases, dict)`, metaclasses, `property(...)` called as a constructor |
| exceptions | [builtins.md §2](builtins.md), [exceptions.md](../02-runtime-library/exceptions.md) | `BaseException`, exception groups, the `Warning` family, the socket and process subclasses of `OSError` |

`str`'s case conversions and `is*` predicates follow the full Unicode tables (`runtime/include/natpy_rt/unicode_tables.h`,
which `tools/gen_unicode_tables.py` generates from the host CPython): `"Straße".upper()` is `"STRASSE"`. ASCII text takes
a path without tables. `tests/cases/str_unicode.py` compares every code point with CPython.

A `UnicodeDecodeError` or `UnicodeEncodeError` has CPython's class and message, but no `encoding`, `object`, `start`,
`end` or `reason` attributes.

## Built-in functions

[builtins.md](builtins.md) specifies them: §3 the functions that consume sequences, §4 the ones the compiler lowers itself.
A use of a CPython builtin that NatPy does not provide is a compile error that names the reason
(`unsupported_builtin_reason`, `src/sema/checker.cpp`):

| Builtins | Why not |
|---|---|
| `getattr`, `setattr`, `delattr`, `hasattr`, `vars`, `dir`, `globals`, `locals` | Attributes and variables have no names at run time. |
| `eval`, `exec`, `compile`, `__import__` | There is no compiler at run time; imports are resolved at compile time. |
| `memoryview` | It aliases raw memory under several layouts, which the static memory model has no place for. |
| `complex` | There is no complex number type; nothing has needed one. |
| `NotImplemented` | Operators are dispatched at compile time, so an operand cannot hand over to the other one at run time. |
| `open` | `builtins` cannot import `io`: write `from io import open`. |
| `input`, `help`, `breakpoint`, `exit`, `quit`, `copyright`, `credits`, `license` | They serve an interactive interpreter; a program ends with `sys.exit`. |

## Parts of a module left out by design

The rule is that of [overview.md §3](overview.md): what needs classes made at run time, the descriptor protocol or the
method resolution order at run time is not provided.

| Name | Why not, and what to use |
|---|---|
| `collections.namedtuple`, `typing.NamedTuple` | They make a class at run time. Use a `@value_type` dataclass. |
| `enum.Flag`, `enum.IntFlag`, the functional `Enum("Name", ...)` | [value-vs-reference.md §7](../01-type-system/value-vs-reference.md). |
| `functools.total_ordering`, `singledispatch`, `cached_property`, `partialmethod` | Descriptors, or a class changed after it is made. `functools.wraps` is only a marker for the compiler ([function-decorators.md §10](../03-semantics/function-decorators.md)). |
| `string.Template`, `string.Formatter` | They look attributes up by name. Use a t-string ([strings.md §9](../02-runtime-library/strings.md#9-template-strings-t-pep-750)) or `str.format` with a literal template. |
| `abc.ABCMeta.register` | A class implements an interface by deriving from it; one with the methods of a `@runtime_checkable` `Protocol` is made to ([runtime-type-info.md §5b](../01-type-system/runtime-type-info.md)). |
| `types`, beyond the names the compiler knows | It exists to make and inspect types and code objects at run time. |
| the interpreter's side of `sys` (`modules`, `path`, `settrace`, `_getframe`, ...) | There is no interpreter. |
| `os.system`, `fork`, `exec*`, `spawn*`, `wait*` | Starting processes is limited to `os.popen`. |

`Counter`, `defaultdict`, `ChainMap`, `deque`, `UserDict` and `UserList` are not implemented yet. They are to be composed
over `dict` and `list` and to derive from `MutableMapping` and `MutableSequence`, since the concrete containers are final
([collections.md §4a](../02-runtime-library/collections.md)); so `isinstance(Counter(), dict)` will be `False`. A `deque`
is to be a ring buffer over a `list`, for constant-time operations at both ends.

## Modules NatPy does not provide, and what to use

| CPython module | Why it is not in the stdlib | Use instead |
|---|---|---|
| `socket`, `http.client`, `urllib.request`, `urllib.error` | Network I/O is OS surface, and TLS needs a library to bind. | A native library through [cpp-glue.md](../04-compiler-internals/cpp-glue.md); `urllib.parse` builds the URLs. |
| `asyncio`'s streams, transports, subprocesses and signals, `contextvars`, event loop policies | They stand on sockets and processes, which are OS surface; context variables and policies have had no use. `asyncio` has the rest ([async.md](../03-semantics/async.md) §9). | `asyncio.to_thread` around a blocking call; a native library that reports through `call_soon_threadsafe`. |
| `subprocess` | Starting processes and piping to them is OS surface. | `os.popen(cmd).read()`. |
| `webbrowser` | It launches a shell handler. | The platform's API through glue. |
| `inspect`, `importlib` | Reflection and dynamic loading have no meaning in a statically compiled program. | A list of functions or classes that the module itself declares. |
| `ctypes` | It is the FFI of a dynamic interpreter; compiled code calls C directly. | [cpp-glue.md](../04-compiler-internals/cpp-glue.md). |
| `re` | The types and `re.escape` exist, so that annotations compile; every matching call raises `NotImplementedError`, since there is no engine. | `str.find`, `split`, `startswith`, `replace`, or a scanner written by hand. |
| `shelve`, `dbm` | They need a database library. | `pickle` or `json` and a file. |
| `gzip`, `zlib.compressobj` and `decompressobj` | Only the one-shot calls are provided. | `zlib.compress(data, level)` and `zlib.decompress`. |

Any other module that is missing (`heapq`, `bisect`, `decimal`, `fractions`, `textwrap`, ...) has not been written yet:
nothing in the language prevents it.

## See also

- [overview.md](overview.md) — the rule for what is written in Python and what in C++.
- [module-resolution.md](module-resolution.md) — how a stdlib module is found.
