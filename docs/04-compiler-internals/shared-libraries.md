# Shared Libraries — `.so`, `.dylib`, `.dll`

> How NatPy builds dynamically linked libraries that two kinds of consumer load: other NatPy projects, which link
> them through shared [library bundles](library-bundles.md), and C/C++ hosts that never saw a `.py` file. It also
> covers how the stdlib ships as shared flavors (`o0-shared`, `o3-lto-shared`, `os-shared`, `os-lto-shared`) beside
> its static ones.

A NatPy program is many C++ translation units sharing one runtime: one garbage collector, one thread registry, one
descriptor per class, and one copy of every module variable. Static linking puts all of them in one image. A shared
library splits them across images, the executable and every DSO it loads, and the runtime's state must stay single
across those boundaries. This document states the invariants that keep it single, and what each platform's loader and
C++ ABI guarantee to make them hold.

## 1. Invariants

- **I1 — one owner of runtime state.** The library that defines module `builtins` owns all runtime and SGCL
  process state. That is the executable for static linkage and the stdlib DSO for shared linkage. No mutable `inline`
  variable, static local of an inline function or `inline thread_local` exists in `runtime/include/natpy_rt/` or
  `third_party/sgcl/`. Each one is declared there and defined once, in the owner (§3). The exceptions are SGCL's
  per-type data (§2) -- a type's allocator, page metadata and type index, and each image's cached pointer to the
  thread's `Thread` -- and the few runtime statics whose per-image copies are harmless, each marked `natpy-state:`.
  The largest of these is NTI's per-class TypeInfo (`natpy_type_storage_of<D>()`,
  [runtime-type-info.md §9](../01-type-system/runtime-type-info.md)). It is identity-free: every image's copy binds to
  the same values, and a type test compares ids, never TypeInfo addresses.
- **I2 — observable identity never depends on the loader.** A singleton whose identity Python can observe (a class
  descriptor, a mutable default, `lru_cache` storage) satisfies one of two conditions:
  - it is defined out of line in exactly one translation unit;
  - it is found through the owner's process-wide registry, keyed by a 64-bit value that is the same in every image
    and never a mangled name: a descriptor's NTI type id, or a tag's own static `natpy_registry_key()`
    (runtime-type-info.md §7).
- **I3 — exception typeinfo across images.** NatPy code never uses `dynamic_cast` or `typeid` and compiles with RTTI
  off (runtime-type-info.md §8). Its type tests are NTI's, which do not depend on the loader (I1). The C++ ABI matches
  one NatPy class only: the `NatpyThrown` carrier every `raise` throws (exceptions.md §2), a plain struct with no
  vtable, so every object that throws or catches it emits the same weak copy of its typeinfo, with or without RTTI,
  and no key function anchors it. Its copies have to agree across images: Mach-O and ELF merge the weak default-
  visibility copies (on Apple arm64 the copies are hidden and compare by name, libc++'s non-unique typeinfo), and
  MSVC and LLVM-mingw compare names. A C++ library exception crosses images as itself and is classified by the
  `builtins` owner by its mangled name on libc++ (exceptions.md §7); the probe checks both (§2).

  NatPy never builds with `-fvisibility=hidden`, `-fvisibility-inlines-hidden` or `-Bsymbolic`. These flags would
  stop ELF and Mach-O from merging those copies.

  An executable that links NatPy shared libraries exports its dynamic symbols: `-Wl,-export_dynamic` on Apple
  platforms, `-Wl,--export-dynamic` on ELF. Without that flag, ld64's LTO internalizes the executable's weak
  typeinfo. On macOS x86_64, where libc++ compares typeinfo by address, an exception thrown in a library could then
  miss the executable's handlers.
- **I4 — one linkage per link.** Every NatPy bundle in one link, the stdlib included, has the build's linkage. There
  are two reasons:
  - Objects compiled for static linkage reference data without `dllimport`, so on Windows they cannot link against a
    DLL.
  - A static bundle linked into a DSO duplicates its module state in every DSO that links it.
- **I5 — NatPy DSOs are never unloaded.** The collector, `thread_local` destructors and finalizers can all run code of
  any NatPy image until the process exits. Each DSO pins itself when it loads (`natpy_rt/pin.h`, called from its
  generated entry TU), and an ELF one is also linked with `-z nodelete`.
- **I6 — one explicit process lifecycle.**
  - `natpy_rt_process_init` starts the process and `natpy_rt_process_shutdown` ends it. They count users: only the
    last shutdown ends the process, and an init after it aborts.
  - Shutdown drains executor pools, waits for non-daemon threads, runs `atexit` callbacks, waits for the threads
    those started, and then terminates the collector. From the drain on, executors refuse new work; after the last
    wait, `Thread.start()` refuses too, since nothing would wait for that thread.
  - The executable's bootstrap calls them, and so do a shared library's C entry points (§3b, §3d).
  - Nothing relies on `std::atexit` or static destructors: inside a DLL those run under the loader lock after
    `ExitProcess` has killed every other thread, where waiting for the collector or joining a thread deadlocks.
- **I7 — headers do not vary by build.** A bundle's module headers are byte-identical across backends (`gc`/`no_gc`)
  and linkages; a shared bundle's `include/` adds only the C entry header `natpy_<lib>.h`. Everything that differs comes
  from `-D` defines the slot exports.

## 2. What the platforms guarantee

`tests/harness/test_cross_image_abi_e2e.py` builds `tests/native/cross_image_abi/` with the compiler natpy uses. That
directory holds hand-written C++ in the shapes natpy emits:
- `core`, the runtime owner, which exports the registry and translates foreign C++ exceptions with the real
  classifier (`core.cpp` includes `natpy_rt/detail/foreign_impl.h`, as the owner's `.cpp` does);
- `a`;
- `b`, which imports `a`;
- an executable linking all three, with its dynamic symbols exported (I3).

The script builds them seven times (`tests/harness/native_shared.py` names the builds):
- at `-O0`, at `-O2` with natpy's section GC and identical-code folding, and at `-O3` with LTO, RTTI on everywhere;
- at `-O2` with RTTI off everywhere -- the way natpy compiles (runtime-type-info.md §8);
- at `-O2` with RTTI only in `a`, only in `b` and the executable, and only in `core`, so the raising, catching and
  translating images disagree.
On an Apple silicon Mac the last four also build as x86_64 and run under Rosetta.

The probe uses no RTTI, so every build compiles. The executable checks five things across images:
- an exception raised as the carrier in one image is caught in another and told apart by its id, for a header-only
  class, a class with an out-of-line key function and a generic instantiation;
- a C++ library exception is translated by the owner into the NatPy class CPython raises, whether inline library
  code throws it in another image or in the owner itself (`std::string::at`'s `std::out_of_range`,
  `std::vector::reserve`'s `std::length_error`, which leave hidden typeinfo copies in a TU without RTTI) or the C++
  library throws it from its own shared library (`std::stoi`'s `std::invalid_argument`, `operator new`'s
  `std::bad_alloc`, `file_size`'s `filesystem_error`, `use_facet`'s `std::bad_cast`), and so is every other class of
  the classifier's table (errno and filename included), a class with a virtual `std::runtime_error` base and a thrown
  `int` ([exceptions.md §7](../02-runtime-library/exceptions.md));
- an object made in one image answers a virtual call in another with its own id, for a header-only class, a class
  with an out-of-line key function (made in its own image and in the executable) and a generic instantiation;
- a generic class descriptor's registry key, a 64-bit id built as natpy builds one (I2), is the same in every image,
  and the registry hands every image the same object for it;
- a module variable exported as a reference reads and writes across images.

| Toolchain | Exceptions, virtual calls | Registry key and object | Plain inline static | RTTI mixes |
|---|---|---|---|---|
| Apple Clang, macOS arm64 | agree | one | one object (dyld coalesces) | agree |
| Apple Clang, macOS x86_64 (Rosetta) | agree | one | one object (dyld coalesces) | agree |
| MSVC `cl.exe` (`/MD`) | agree (names compared) | one | **one per DLL** | agree |
| LLVM-mingw clang | agree (names compared) | one | **one per DLL** | agree |
| clang-cl (`clang++ --target=x86_64-pc-windows-msvc`, `/MD`) | agree (names compared) | one | **one per DLL** | agree |
| Clang 19 and GCC 14, libstdc++, Linux arm64 | agree (names compared) | one | one object | agree |

Every build that has run passes. On macOS arm64 a classifier built from typed `catch` clauses, even compiled with
RTTI, fails the RTTI-off and mixed builds -- `operator new`'s `std::bad_alloc` and every exception thrown by inline library code
in an image without RTTI -- which is why it classifies by name on libc++.
A plain inline static is not a check, only a report. Windows keeps one copy per DLL
at every optimization level, and so does macOS under LTO when the executable does not export its dynamic symbols. That
is why I1 and I2 never rely on the loader.

The Linux row comes from containers, not CI (AGENTS.md): Debian 13 for the probe, Debian with libstdc++ and GNU ld
for the fixture battery against the shared stdlib. With libc++,
ELF compares typeinfo by address too, so a C host must load a NatPy DSO with `RTLD_GLOBAL` (I3).

### SGCL across images

The `third_party/sgcl` fork has one process-wide state, which gives I1 to the collector
(`third_party/sgcl/SPEC.md` §4.9):
- One translation unit of the owner includes `sgcl/state_impl.h`. It defines the process state, the collector
  and each thread's `Thread`, exported through `SGCL_API`.
- Every other image reaches them through that one definition. Only per-type data may stay per image: a type's
  allocator, its page metadata, its child layout and its type index. The collector reaches that data only
  through each page's metadata, so a page and its allocator always agree. Type indices come from the process-wide
  counter, so two types never share an allocator slot. On Windows each image therefore uses its own slots for the
  types it shares with other images, while ELF and Mach-O may merge them.
- Each image caches a pointer to the thread's `Thread`, which lives in the owner's thread-local storage.
- No thread's exit stops the collector, and static destruction never destroys it: only an explicit
  `sgcl::collector::terminate()` stops it (I6).
- The exported names carry `SGCL_MAX_TYPES_NUMBER`, which sizes `Thread`, so an image built with another value fails
  to link or load. Every image shares one C++ runtime and heap: on Windows `/MD` with one `_ITERATOR_DEBUG_LEVEL`,
  which natpy's MSVC command line already guarantees.

`tests/harness/test_sgcl_multi_image_e2e.py` builds the fork's `tests/multi_image/` the same three ways as the probe's RTTI-on builds.
That program has an owner, two libraries, an executable linking all three, and a fourth library the executable loads
from a worker thread. It checks:
- every image reaches one process state, one collector, and one `Thread` per thread;
- a ring of objects allocated by every image is finalized and destroyed exactly once when dropped, and survives while
  rooted;
- a subclass one library allocates keeps alive what the members built by another library's base-class constructor
  point to;
- the same holds under concurrent churn on four threads and on threads started inside the libraries;
- a library loaded by a worker thread allocates, and that thread's exit leaves the collector running;
- an explicit terminate stops the collector.

It passes with Apple Clang on macOS arm64 and x86_64, MSVC and LLVM-mingw, and with GCC 13 and Clang 18 in an Ubuntu
24.04 container. SGCL itself needs GCC 12 or later.

## 3. The runtime owner

The owner's definitions are one header, `runtime/include/natpy_rt/detail/state_impl.h`. Module `builtins` ends its
generated `.cpp` by including it (`src/codegen/emit_runtime_owner.cpp`), so every build that compiles `builtins`
defines the runtime's state exactly once, with no separate translation unit to keep track of: the stdlib bundle, a
`--no-stdlib` build and a bundle's embedded sources alike. The same text defines `natpy_throw_zero_division` and
`natpy_throw_overflow_error`, the runtime's throwers of `builtins.ZeroDivisionError` and `builtins.OverflowError`.
A test executable that links no `builtins` includes it from `tests/unit/rt_state_tu.cpp` instead.

`runtime/include/natpy_rt/export.h` defines `NATPY_RT_API`: exported where the owner is built as a shared library
(`NATPY_RT_BUILDING`), imported by every image linking it (`NATPY_RT_SHARED`), and empty under static linkage. The runtime includes SGCL only through `detail/sgcl_external.h`, which sets `SGCL_API` to `NATPY_RT_API` and
`SGCL_FINALIZE_HOOK` to the `natpy_finalize` hook codegen emits.

What the owner defines:
- the class descriptors whose identity Python observes: `type`, `object`, `int`, `float`, `bool`, `NoneType`, the
  runtime's exception classes, and `id(None)`'s address;
- `sys.argv`, the `atexit` callbacks, the threading counters and registries, the `random` engine, and the refcount
  statistics of a statistics build;
- `natpy_rt/process.h`, the process services:
  - the lifecycle (`natpy_rt_process_init` / `natpy_rt_process_shutdown`, I6);
  - the import lock (`natpy_rt_import_lock`) that module initialization runs under;
  - the intern registry (`natpy_rt_intern`, and `natpy_process_static<Tag, T>` over it, I2).

Every object it defines is immortal or trivially destructible, since static destruction must not free what a
finalizer or the collector may still reach. `tests/harness/test_runtime_state_lint_e2e.py` keeps new per-image
state out of the runtime headers. A deliberate exception, such as Windows' invalid-parameter handler installed by
whichever image runs first, carries a `natpy-state:` comment saying why.

### 3a. The code natpy emits

`--lib-name` names the library every module of the build belongs to. Each of their headers defines that library's
macro, `NATPY_API_<lib>` (`<lib>` reduced to an identifier), right after `natpy_rt/natpy.h`:
- `NATPY_DSO_EXPORT` when the library itself is compiled as a shared library (`NATPY_BUILDING_<lib>`);
- `NATPY_DSO_IMPORT` when a consumer links it as one (`NATPY_SHARED_<lib>`);
- empty otherwise, so one header serves every linkage (I7).

A build with no library name, a program, writes no macro at all.

**Marked declarations.** The macro marks every declaration whose definition the module's `.cpp` holds:
- `__natpy_init_module__`;
- each non-generic free function, overload and `lru_cache` implementation;
- each module variable's `extern T& x;`. Its aligned storage is `static` in the `.cpp`, and only the reference is
  the variable's name.
- each out-of-line member of a non-generic class: methods, `__init__`, a value type's custom constructor and
  destructor, the dataclass default getters;
- each class descriptor's constructor and `s__class__()`.

It is member-level, never on a class, except for a module's `@__instantiate__` instantiations (cpp-glue.md), which
are exported whole. A class-level export would export every inline member, including the stdlib's
tens of thousands, which is past a DLL's 65,535-export limit. It would also export template bases implicitly, and
MSVC warns about unexported bases and members (C4251, C4275). Member-level, plus every member of the stdlib's `@__instantiate__` instantiations (cpp-glue.md), the stdlib DLL exports a few thousand entries (`windows-gnu-o3-lto-shared`);
`test_library_bundle_shared_e2e.py` prints the count and fails past the limit.

**Singletons that stay in a header.** Anything a header defines exists once per image. Where Python can observe its
identity, it goes through the owner's registry (`natpy_process_static`, I2):
- a generic class's descriptor (`s__class__()`), keyed by the descriptor's NTI type id;
- a hoisted mutable default (functions-and-calls.md §6), keyed by a tag local to its function whose
  `natpy_registry_key()` mixes the module's site counter with the ids of the type parameters in scope;
- a generic dataclass's non-literal field default, keyed by a tag local to its getter
  (`<module>.<Class>:<getter>` mixed with the class's type-argument ids).
- a property descriptor (`C.prop`), built by its class descriptor's inline `__prop_<name>()` accessor and keyed by
  `<module>.<Class>.property:<name>` mixed with the class's type-argument ids.

A hoisted string literal and a class constant stay per image: both are immutable, a class constant is always a value
(interface.cpp's is_class_constant_field), and CPython makes no promise about literal identity.

**Key functions.** Every non-generic class, interface and descriptor declares `void __natpy_key_function__() override`,
defined empty in the module's `.cpp`. The runtime's own classes (`type`, the enum descriptor bases, `StringStorage`, the
exceptions) need no such function: the owner defines their `__natpy_ti__`, which is out of line and so anchors the vtable
(`NATPY_RT_TYPE_INFO_OF_OWNER`). Itanium makes a class's vtable strong in the image that defines its key
function, its first out-of-line virtual, and weak copies elsewhere then defer to it. With RTTI off the vtable carries
no typeinfo; no NatPy class's typeinfo is needed, since only the carrier is ever thrown (I3).

A generic class has no single image to anchor its vtable to, and an inline function is never a key function, so it
declares the override (inline) only where two of its bases each provide one, which needs a single final overrider
there (`needs_key_function_override`, emit_header.cpp); elsewhere every translation unit using the class would
compile the override, and a thunk per vtable holding the slot, for nothing.

**Module initialization.** A module's init guard is a plain flag, because every caller holds
`natpy_rt_import_lock()` (modules.md §6.4).

### 3b. Building a shared library

`--linkage shared` gives the build the `-shared` flavor ([library-bundles.md §4a](library-bundles.md)). With
`--emit library` it links the library like a program, against its dependencies' shared slots, which it therefore
loads with their slots and compatibility checked rather than interface-only. Its compiles are position-independent on
ELF; on COFF they define `NATPY_BUILDING_<lib>`, plus `NATPY_RT_BUILDING` in a build of `builtins`, so that library's
macro (and the runtime's) exports. The object format comes from the toolchain and the `--target` label:
`object_format_for`, in `src/driver/native_build.h`.

The library's files are named per format: `lib<lib>.so` with that soname on ELF, `lib<lib>.dylib` with an
`@rpath/` install name on Mach-O, and on Windows `<lib>.dll` with its import library (`<lib>.lib` and `<lib>.pdb` for
MSVC and clang-cl, whose Clang driver hands lld-link the same `/IMPLIB:` and `/PDB:` through `-Wl,`; `lib<lib>.dll.a` for
MinGW). A `--no-gc` library carries a `_no_gc` suffix, because both backends' libraries may
be deployed into one directory. Each library finds its dependencies next to itself (`$ORIGIN`, `@loader_path`), and
an ELF one is linked `-z nodelete` (I5).

The bundle's slot lists:
- `link`: the file consumers link against;
- `runtime`: what a program loads -- the library, and the files it loads in turn (`--runtime-file`, a third-party
  DLL, `.so` or `.dylib` it was linked against; its link inputs of every kind are linked into the library);
- `debug`: an MSVC debug build's `.pdb`;
- on COFF, the `NATPY_SHARED_<lib>` define (and `NATPY_RT_SHARED` for the stdlib) that makes its headers import.

Its manifest is schema 4, and `--bundle-merge` keeps those lists. Each listed file is a plain file name inside the
slot: a manifest naming a path is refused when it loads, since the file is later copied beside a program, and removed
from there by `--clean`. A `--lib-name` of a shared library must be an identifier, since its macro, entry points and
files are named after it.

A shared library runs only with the dependencies it was compiled and linked against. Its manifest records a
`headers_fingerprint`, the content of its `include/` tree, and lists every shared library it links -- the stdlib
included -- with the version and the `headers_fingerprint` it was compiled against. A consumer that loads another
version, a rebuild with other headers, or none of a listed library is refused before anything links. A version number
alone would not do: `--lib-version` defaults to `0.0.0`, so a rebuilt dependency keeps its version.

A shared build -- a library or a program -- links, and deploys, only the shared libraries it uses: those its modules
import, the stdlib, and what those were linked against in turn (their manifests' `dependencies`). The other bundles
`--lib-search` and `--venv` find would otherwise become load-time dependencies of the output for nothing. Linker
options that drop unused libraries (`--as-needed`, `-dead_strip_dylibs`) are not used: they would also drop the
build's own native libraries that are needed only for their constructors or the Objective-C runtime.

Every shared library links a generated entry TU (`__natpy_library.cpp`, `src/codegen/emit_library_entry.cpp`):
- It pins the library when it loads.
- It defines `int natpy_<lib>_init(int argc, char** argv)`, which starts the process lifecycle (I6) and initializes
  the library's modules in dependency order under the import lock. It returns 0.
- If a module raises, init prints the error to stderr, undoes the start and returns 1. A module's guard already reads
  "initialized" when its code runs (modules.md §6.4), and the guards are process-wide, so the failure is too: the
  runtime records it (`natpy_rt_mark_module_init_failed`), and from then on every NatPy library's init returns 1
  without starting anything. The check and the start happen under the import lock, so no start races a failure, and
  no init aborts on a runtime the failure's undone start ended for good.
- It defines `int natpy_<lib>_shutdown(void)`, the lifecycle's end.
- With `--main <module>`, it also defines the library's entry function (§3d).

`natpy_<lib>.h` declares them for a C or C++ host, in the bundle's `include/` and, for `--emit shared`, beside the
library; the entry TU includes it, so the two cannot disagree. The host never unloads the library and, on ELF, loads
it `RTLD_GLOBAL` (I3).

### 3c. Linking shared libraries into a program

A program built with `--linkage shared` links, by full path, the shared libraries of the bundles it imports and of
what those were linked against, the stdlib's `-shared` twin included (§3b). It also gets two link flags:
- its own directory as a run-time search path (`$ORIGIN`, `@loader_path`; Windows always searches it);
- its dynamic symbols exported (I3).

**Deployment.** After the link, the runtime and debug files of every shared library it links, and its own
`--runtime-file` files, are copied next to the output, so it runs from any directory with nothing installed.
- A file whose content is already there is left alone, so a rebuild with nothing changed copies nothing.
- A file is copied beside its destination and renamed over it, so builds deploying into one directory at once, and a
  program already running from it, never see it half written. Windows refuses to replace a loaded library; a
  destination that another build already made identical counts as placed.
- Two libraries shipping different files of one name are an error.
- The build state records each file the build placed (copied now, or recorded by its previous build), and `--clean`
  removes those. A file another build placed first stays that build's.
- `--no-deploy` skips deployment for a build that places the files itself.

A build tree ships the stdlib's static flavor and its `-shared` twin, so `natpy --linkage shared` works in it as it
does installed. `tests/harness/run_tests.py --linkage shared` runs the whole fixture battery against the shared stdlib:
every fixture then checks that what it uses crosses the library boundary. `scons test_shared` runs it. `scons test`
(CI's) runs a subset of it, `--shared-subset`: every fixture that builds a program, under the default backend only
(testing.md §5).

### 3d. C and C++ hosts

A program that is not NatPy uses a NatPy shared library through its C entry points (§3b).

- **A bare library.** `--emit shared --lib-name <lib>` links the library alone, named as in §3b unless `-o` names it,
  writes `natpy_<lib>.h` beside it and deploys the stdlib's run-time files there too (§3c). A C host includes the
  header and links the library (its import library on Windows); its own directory, or an rpath to it, finds the rest.
- **A bundle.** `--emit library --linkage shared` writes the same library into a bundle slot. `natpy --host-flags
  --lib <bundle>` prints what a C++ host that also calls the library's functions through its module headers needs,
  for the build the other options describe (`--target`, `--no-gc`, `--linkage`, `--windows-toolchain`, `-D`, ...):
  - `compile`: C++20 and, on MSVC, the exception model, the conforming parser, a truthful `__cplusplus` and `/MD`;
    with clang-cl, the MSVC target and its DLL CRT (`--target=x86_64-pc-windows-msvc -fms-runtime-lib=dll`)
    (`host_language_flags`); NatPy headers included after the host's own undefine the CRT's legacy `isascii`,
    `toascii`, `iscsymf` and `iscsym` macros, which would break their declarations; the bundles' exported settings, the build's own and the memory model's (`-DNATPY_RT_NO_GC`
    with `--no-gc`); and the include directories -- the runtime's, SGCL's, each bundle's `include/`, then exported
    and `--include-dir` ones.
  - `link`: what a program's link carries after its objects (§3c): each bundle's libraries by full path, the exported
    and `--ldflags` flags, with shared linkage the rpath and the exported dynamic symbols, and with a static LTO
    flavor the LTO option its bitcode archives need (`-flto=thin`, `-flto`, `/LTCG`). On MSVC they belong after
    `/link`; with clang-cl the list starts with the MSVC target and `-fuse-ld=lld`, so a host built with `cl.exe`
    can use a clang-cl bundle only in a flavor without LTO (link.exe cannot read ThinLTO bitcode).
  - `runtime`: with shared linkage, the files to place beside the host, as deployment would (an iOS-family host's
    frameworks go into its `Frameworks/`).

  `--host-flags-json` prints the same as `{"compile": [...], "link": [...], "runtime": [...]}`; the human form quotes
  each argument for the host's shell (POSIX single quotes, the C runtime's double quotes on Windows). Both are a
  distinct mode: no input, no `--emit`/`-c`, no project, and a target without shared linkage refuses `--linkage
  shared` as a build does. A bundle without a compiled slot for the target is refused, since its
  source fallback would need natpy to compile it.
- **Starting it.** A host calls `natpy_<lib>_init(argc, argv)` before anything else of the library and
  `natpy_<lib>_shutdown()` once per successful init, the last before the process exits. Init may be called from any
  thread, concurrently, and from a thread that exits afterwards: the collector belongs to the process, not to the
  thread that first loaded it (§2, "SGCL across images"). `sys.argv` is the argv of the first start that initializes
  the `sys` module, or the process's own arguments when that start passes none.
- **Its program.** `--main <module>` gives the library an entry function, `int natpy_<lib>_main(int argc, char**
  argv)`, renamed by `--entry-name`: a whole program run, as a binary's `main` would do it (modules.md §6.3) --
  start, module initialization, `__main__()`, end -- returning its exit status. It returns 1 once a module
  initialization failed (its own one is recorded like init's), and when `__main__()` raises: the exception is printed
  to stderr, since none may escape to a C caller. A `sys.exit()` during the initialization returns its code, as in a
  program, but the modules it left half made are marked failed all the same, so later starts return 1. It may run while the host holds starts of its own. `--entry-name`
  refuses `main`, which the host has, and `natpy_<lib>_init`/`_shutdown`.

### 3e. Apple embedded targets and consoles

**iOS, tvOS, watchOS, visionOS** (`apple_embedded_target`, `src/driver/native_build.h`). An app can embed only
frameworks, so a shared library for these targets is `<lib>.framework/`:
- the library binary `<lib>.framework/<lib>`, with the install name `@rpath/<lib>.framework/<lib>` and the run-time
  search paths `@loader_path/..` (the frameworks beside it) and `@executable_path/Frameworks`;
- an `Info.plist`: the bundle identifier (`--lib-bundle-id` / `bundle-id`, default `org.natpy.<lib>`, underscores
  turned into hyphens), the version (`--lib-version` when it is one to three dot-separated numbers, else `1.0`), the supported platform
  (`iPhoneOS`, `iPhoneSimulator`, ...) and `MinimumOSVersion`, the deployment target the compiles name
  (`-target arm64-apple-ios16.3`, `-mios-version-min=16.3`); a shared library build without one is refused;
- an ad hoc signature over the whole bundle when `codesign` exists (a macOS host): the linker signs only the binary,
  and an app embedding the framework re-signs it with its own identity anyway. natpy never edits a linked binary
  (`install_name_tool` would break its signature).

The framework directory is the slot's `link` and `runtime` entry, the file a bundle links being the binary inside
it. A program for these targets finds its frameworks in `Frameworks/` beside it (its run-time search path is
`@executable_path/Frameworks`), where deployment copies them whole -- other run-time files stay beside the program --:
the layout of an app bundle, whose executable sits at its root. A framework exactly when the target is one of these:
`-o` of `--emit shared` names `<name>.framework` there and is refused elsewhere. Mac Catalyst (`-apple-ios<v>-macabi`)
runs on macOS, whose frameworks are versioned bundles, and is not one of these targets. A framework built with `--emit shared` gets its dependencies beside it, as frameworks of one
`Frameworks/` directory.

**Xbox** (`xbox-one`, `xbox-series`, compiled by clang-cl, and their MSVC templates `xbox-one-msvc`,
`xbox-series-msvc`) shared libraries are ordinary DLLs of clang-cl or of the MSVC toolchain. A program's own link
options -- the console's GUI subsystem and C runtime entry point -- are `binary-ldflags` in the recipes, so a DLL's
link never gets them, while the console's libraries and `/NODEFAULTLIB`s, which the recipe exports to consumers
(`export-ldflags`), reach the DLL's own link too: a shared library's link applies the export flags it hands its
consumers, since that link is where its code is linked. They are built, not run: running needs a devkit.

### 3f. Android

An Android app loads each of its libraries by name (`System.loadLibrary`), into a namespace of its own, so a target
labelled `android*` (`self_contained_shared_library`, `src/cli/args.h`) has no shared linkage between NatPy libraries.
`--emit shared` links one self-contained `lib<lib>.so` there:
- **It holds the stdlib and the C++ library.** The bundles are the static flavors, and the recipes link libc++ statically,
  so the library loads nothing but Android's own `libc`, `libm` and `libdl`: there is no `libc++_shared.so` to ship, and I1
  and I3 hold because there is a single image. `--exclude-libs,ALL` keeps what comes from those archives out of its
  exported symbols, which section GC then drops when nothing uses it.
- **Two of them do not share a runtime.** Each has its own collector, module variables and classes, and an object of one
  means nothing to the other. An app that needs several NatPy libraries imports them all into one.
- **It is started like any other** (§3d): `natpy_<lib>.h` beside it declares the C entry points. JNI functions are an extra
  source of the library ([project-config.md §11.2](project-config.md#112-android-ndk)).
- `--linkage shared` is refused, and there are no `-shared` flavors.

**Requirements.** The recipes target API level 29 (Android 10), the first whose loader has ELF thread-locals and whose
system-call filter lets an app call `membarrier`, the collector's process-wide fence; an older Android kills an app that
calls it. Pages may be 16 KiB.

**Tagged pointers.** From Android 11 on, `malloc` on arm64 returns pointers with a tag in their top byte, and SGCL finds an
object's page by its address within 48 bits. `natpy_rt_process_init` therefore turns heap tagging off for the process
(`mallopt`, API level 31) before the collector allocates; the `no_gc` backend leaves it alone. Android 11 itself has no such
call: an app that runs there sets `android:allowNativeHeapPointerTagging="false"` on `<application>`, and without it the
start aborts with a message that says so.

`scons android_smoke` runs a program and a library on both backends (`builder/BUILDER.md`).

## 4. Open design questions

- **Console shared objects.** PlayStation PRX and Switch NRO modules are out of scope: they cannot be designed or
  validated without their SDKs. A `ps4`, `ps5` or `switch` target with shared linkage is an explicit error.
- **Tagged heap pointers in SGCL.** A collector that took its pages from `mmap`, or looked them up without the tag, would
  need neither the `mallopt` call nor Android 11's manifest attribute (§3f).

## See also

- [library-bundles.md](library-bundles.md) — the bundle format whose slots carry shared libraries.
- [memory-model.md](../01-type-system/memory-model.md) — the SGCL collector whose state I1 makes single.
- [modules.md §6.4, §6.6](../03-semantics/modules.md) — module initialization and library output.
- [testing.md §8](testing.md) — the harness scripts, the cross-image probe among them.
