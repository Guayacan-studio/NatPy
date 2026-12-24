# Visual Studio projects (`--emit-vcxproj`)

`natpy --emit-vcxproj <dir>` writes a Visual Studio 2022/2026 project instead of building: natpy runs
S0–S6 as usual (the emitted module `.cpp`/`.h` files, the bootstrap TU, the precompiled-header wrapper), then
writes a `.vcxproj` carrying the very compile and link requests its own MSVC build would have spawned
`cl.exe` with ([pipeline.md §4 S7](pipeline.md#s7--external-c-build-orchestrated)). No compiler runs. The
project builds in the IDE or with `msbuild`, and debugs interactively there: the emitted `#line` directives
map every statement back to its `.py` source.

Source: `src/backend/vcxproj.{h,cpp}` (the MSBuild mapping and the rendering), the S7 hook in
`src/driver/driver.cpp` (`write_visual_studio_project`), and `ProjectRun::emit_visual_studio` in
`src/project/project_mode.cpp`.

## 1. Command line and project key

| Option | Meaning |
|---|---|
| `--emit-vcxproj <dir>` | Write the project into `<dir>` instead of building. Needs `--windows-toolchain msvc` or `clang-cl` (§3a), on any host (writing the project spawns no compiler). Combines with `--emit binary` (an `Application`), `shared` (`DynamicLibrary`), `static` and `library` (`StaticLibrary`, see §7). |
| `--vs-project-name <name>` | Project and solution file name. Default: `--lib-name`, else the last component of `--main`, else `natpy`; in project mode the project's library name. |
| `--vs-config-name <name>` | The configuration this run writes. Default `natpy`; project mode names it after the variant. |
| `--vs-version 2022\|2026\|auto` | `PlatformToolset` `v143` or `v145`. `auto` (default) asks `vswhere` for the newest Visual Studio with the C++ tools and falls back to `v143`, with a note, where there is none (another host, no Visual Studio). |
| `--vs-platform <name>` | The MSBuild platform. Default: from `--target` (§3). |
| `--vs-debug-dir <dir>` | Debugger working directory. Default: the current directory; in project mode the project root. |
| `--vs-debug-args <args>` | Debugger command arguments. |
| `--vs-debug-env NAME=VALUE` | Debugger environment variable (repeatable). `INCLUDE` and `LIB` entries become MSBuild's include and library paths instead; `PATH` becomes its executable path as well (§8). |
| `--vs-game-config <file>` | The `MicrosoftGame.config` of a GDK configuration, an `MGCCompile` item. |
| `--vs-gdk-edition <edition>` | `XdkEditionTarget` of a `Gaming.*` configuration. Default: the newest edition installed. |
| `--error-format msvc` | Diagnostics as `file(line,col): error NP000<n>: message` with an absolute file: MSBuild's canonical form, which the regeneration step (§6) uses so they reach the Error List. |

Usage errors (exit 2): `--emit-vcxproj` with `--check`, `-c`/`--emit cpp`, `--emit wheel`/`umbrella-wheel`,
another toolchain than MSVC or clang-cl (`--windows-toolchain mingw`, a `--cxx` that is not `cl`, or any `--cxx`
with `clang-cl`), an Objective-C extra source, or a sanitizer other than `address` (`address` and `undefined` with
clang-cl).

In project mode, `natpy --project . --emit-vcxproj <dir>` writes one configuration per variant whose
`windows-toolchain` is `msvc` or `clang-cl` (the others are skipped; naming another variant with `--variant` is a
configuration error, and so is a project with neither). The `visual-studio` table, valid in
`[tool.natpy]` and in a variant, sets the companion options:

```toml
[tool.natpy.variants.xbox-series-debug]
recipe = "xbox-series"            # a copy of the stdlib's recipe (project-config.md §11.3)
optimize = 0
debug = true
visual-studio = { version = 2026, game-config = "MicrosoftGame.config", args = "--level 1",
                  env = { GAME_DATA = "${PROJECT_ROOT}/data" } }
```

| Key | Type | Meaning |
|---|---|---|
| `version` | `2022`, `2026` or `"auto"` | `--vs-version` |
| `platform` | string | `--vs-platform` |
| `working-dir` | path | `--vs-debug-dir`, relative to the project root |
| `args` | string | `--vs-debug-args` (may be empty) |
| `env` | table of strings | the debugger's environment, added to the variant's own `env`/`env-script` variables |
| `game-config` | path | `--vs-game-config`, relative to the project root |
| `gdk-edition` | string | `--vs-gdk-edition` |

Each entry replaces the same entry of a lower layer; `env` merges per variable. Values are interpolated like
every other key ([project-config.md §5](project-config.md)). A command-line option wins over the key.

## 2. From the MSVC command line to MSBuild

The driver builds every request exactly as for a classic MSVC build, then hands them over instead of spawning
them: the build's compile request (the item definitions), one request per translation unit (the items), and
the link request. `classify_compile`/`classify_link` turn their flags into MSBuild properties; a flag with no
property goes to `AdditionalOptions`, in its original order.

### Compile (`ClCompile`, one `ItemDefinitionGroup` per configuration)

| natpy's `cl.exe` flags | MSBuild |
|---|---|
| `/nologo` `/EHsc` `/permissive-` `/std:c++20` | `SuppressStartupBanner`, `ExceptionHandling=Sync`, `ConformanceMode=true`, `LanguageStandard=stdcpp20` |
| `/Zc:inline` (C++ only) | `RemoveUnreferencedCodeData=true` |
| `/bigobj` `/Zc:__cplusplus` (no MSBuild property) | `AdditionalOptions` (`/Zc:__cplusplus` for C++ only, as natpy passes it) |
| `/Od` `/O1` `/O2` (`-O 3`) `/O1 /Os` (`-O s`/`z`) | `Optimization=Disabled\|MinSpace\|MaxSpeed`, `FavorSizeOrSpeed=Size` |
| `/Z7` (`-g`) | `DebugInformationFormat`: `EditAndContinue` (`/ZI`) for an `-O 0` x64 configuration without LTO or ASan, `ProgramDatabase` (`/Zi`, one PDB per project) otherwise; `None` without `-g` |
| `/GL` (`-flto`) | `WholeProgramOptimization` (configuration property and item metadata) |
| `/Gy` `/Gw` (section GC, `-O 1` and above) | `FunctionLevelLinking`; `/Gw` in `AdditionalOptions` |
| `/MD` | `RuntimeLibrary=MultiThreadedDLL` in **every** configuration: the stdlib archives are `/MD`, and MSBuild's Debug default `/MDd` would not link with them |
| `/I` (runtime, SGCL, miniz, out_dir, each bundle's `include/`, exported directories, `--include-dir`, in that order) | `AdditionalIncludeDirectories`, absolute |
| `-D`/`/D` (bundle exports, `-D`, `-DNATPY_RT_NO_GC`) | `PreprocessorDefinitions`, without `%(PreprocessorDefinitions)` |
| `/wd<n>` | `DisableSpecificWarnings` |
| `/arch:SSE\|SSE2\|AVX\|AVX2\|AVX512\|IA32` | `EnableEnhancedInstructionSet` |
| `/Yu` `/Fp` `/FI` | `PrecompiledHeader=Use`, `PrecompiledHeaderFile`, `PrecompiledHeaderOutputFile=$(IntDir)natpy_pch.pch`, `ForcedIncludeFiles` |
| `/fsanitize=address` | `EnableASAN` (configuration property) |
| anything else (`--ccflags`, `--cxxflags`, recipe flags such as `/favor:AMD64`) | `AdditionalOptions` |

MSBuild defaults that the classic build does not pass are switched off, so the two compile alike:
`SDLCheck=false`, `BasicRuntimeChecks=Default` (no `/RTC1`), `SupportJustMyCode=false`,
`WarningLevel=Level1` (`cl.exe`'s own default), `CharacterSet=NotSet` (no `UNICODE`), `UseDebugLibraries=false`.
`MultiProcessorCompilation` is on.

Items carry only what differs from the item definitions:

- **Every item** has its own `ObjectFileName`: the source's path below out_dir with `.obj`
  (`$(IntDir)pkg\__init__.obj`). Root-level modules are all `<name>/__init__.cpp`, so MSBuild's default
  `$(IntDir)%(Filename).obj` would make them collide.
- **The PCH** is created by the same wrapper TU natpy compiles (`natpy_pch_<backend>.h.cpp`, item
  `PrecompiledHeader=Create`); its object is linked like the one natpy links. No PCH (`--no-pch`, an LTO
  library) means `NotUsing` throughout.
- **C extra sources** get `CompileAs=CompileAsC`, no exception handling, conformance mode or language
  standard, no PCH, and their own flag list (the C one of project-config.md §7).
- **File-group units** (project-config.md §4.8) get the group's optimization, LTO and flags, and no PCH.

### Link (`Link`, or `Lib` for a static library)

| natpy | MSBuild |
|---|---|
| binary / `/LD` / archive | `ConfigurationType=Application\|DynamicLibrary\|StaticLibrary` |
| `/Fe<output>` | `OutDir`, `TargetName`, `TargetExt` (`.exe`/`.dll` when the output names none, as `/Fe` adds it; a console target's default output has none) |
| `/DEBUG` | `GenerateDebugInformation` |
| `/LTCG` | `LinkTimeCodeGeneration=UseLinkTimeCodeGeneration` |
| `/STACK:8388608` | `StackReserveSize` |
| `/OPT:REF` `/OPT:ICF` | `OptimizeReferences`, `EnableCOMDATFolding`, always spelled `true` or `false` (same rule as the classic link: no folding for a debug or sanitizer link, neither below `-O1` or with `--no-section-gc`) |
| bundle archives (library order), `--native-archive`, `--link-input`, `*.lib`/`*.obj` in the ldflags | `AdditionalDependencies`, **without** `%(AdditionalDependencies)`: MSBuild's default `kernel32.lib user32.lib ...` would defeat an Xbox recipe's `/NODEFAULTLIB` list |
| `/LIBPATH:` | `AdditionalLibraryDirectories` |
| `/NODEFAULTLIB:<lib>`, `/NODEFAULTLIB` | `IgnoreSpecificDefaultLibraries`, `IgnoreAllDefaultLibraries` |
| `/SUBSYSTEM:CONSOLE\|WINDOWS\|NATIVE`, `/ENTRY:` | `SubSystem`, `EntryPointSymbol` |
| other ldflags (`/d2:-vzeroupper`, a versioned `/SUBSYSTEM`) | `AdditionalOptions` |

`LinkIncremental` is on exactly in the Edit and Continue configurations, which need it.

## 3. Toolset and platform

`PlatformToolset` is `v143` (Visual Studio 2022) or `v145` (2026), §1. `WindowsTargetPlatformVersion` is
`10.0` (the newest installed SDK) and `PreferredToolArchitecture` `x64`.

The platform follows the target:

| `--target` | Platform |
|---|---|
| `xbox-series`, `xbox-series-msvc` | `Gaming.Xbox.Scarlett.x64` |
| `xbox-one`, `xbox-one-msvc` | `Gaming.Xbox.XboxOne.x64` |
| `windows-gdk-x64`, `windows-gdk-x64-clang` | `Gaming.Desktop.x64` |
| anything else | `x64` |

The `Gaming.*` platforms are the GDK's own: installing the GDK's Visual Studio extensions registers them
under `$(VCTargetsPath)Platforms\`, and they bring the GDK's include and library paths, deployment and the
console debugger. The recipe's own GXDK include directories and `/LIBPATH`s are still written (redundant
there, and what keeps the project equal to the classic build). A `Gaming.Xbox.*` binary without
`--vs-game-config` builds but cannot deploy, which a warning says. `XdkEditionTarget` is written only when
`--vs-gdk-edition` names one. A console build also copies the GDK's layout files (the console OS image among them)
next to the executable.

**Without the GDK's Visual Studio integration** (a build agent with Build Tools only), the same project builds the
way the GDK documents for building without installing it: copy the Visual Studio's VC targets directory
(`<VS>\MSBuild\Microsoft\VC\v180`, or `v170`), add the GDK's platforms to its `Platforms`
(`<edition>\xbox\build\VS2026\gen9\v180\Platforms\*` and `gen8` likewise, `VS2022`/`v170` for Visual Studio 2022)
and run `msbuild ... -p:VCTargetsPath=<copy>\`. Setting `DisableInstalledVCTargetsUse` as well defeats Visual Studio
2026's toolset discovery (MSB8020); the GDK's own registry entries supply the edition and install path. This is how the
Windows harness check builds both consoles (testing.md, check 28).

### 3a. The ClangCL toolset

A `--windows-toolchain clang-cl` configuration has `PlatformToolset` `ClangCL`: MSBuild compiles with Visual Studio's
`clang-cl.exe`, links with `lld-link.exe` and archives with `llvm-lib.exe` (the "MSBuild support for LLVM
(clang-cl) toolset" component; the GDK ships the ClangCL support of its `Gaming.*` platforms). natpy writes the
configuration from the same cl-syntax requests as an MSVC one, the `/Yc`/`/Yu` precompiled header included, since
clang-cl reads cl.exe's command line. What differs is the variant's own flags, which a clang-cl recipe spells for
Clang's GNU-style driver (project-config.md §12.3):

| Variant flag | In the project |
|---|---|
| `-D`, `-I` | `PreprocessorDefinitions`, `AdditionalIncludeDirectories` |
| `-fsanitize=address` | `EnableASAN` |
| any other `-...` compile flag (`-march=znver2`, `-Wno-...`) | `/clang:<flag>` in `AdditionalOptions` |
| LTO (`-flto`) | `-flto=thin` in `AdditionalOptions`; no `LinkTimeCodeGeneration` (lld-link reads the bitcode objects itself) |
| `-Wl,a,b`, `-Xlinker a` | the lld-link options `a`, `b`, classified as an MSVC link's (`/SUBSYSTEM`, `/ENTRY`, `/NODEFAULTLIB`, ...) |
| `-L<dir>`, `-l<name>` | `AdditionalLibraryDirectories`, `<name>.lib` in `AdditionalDependencies` |
| `-fuse-ld=`, `-fsanitize=`, `-march=`, `-shared` on the link | dropped: only Clang's driver reads them |

MSBuild always passes a warning level, which clang-cl reads as `-Wall` (`/W1` to `/W3`); the configuration adds
`/clang:-Wno-all` before the variant's own flags, so a build warns about what the classic one would.
`--vs-version` still decides nothing about the toolset (the ClangCL of the Visual Studio that opens the project
builds it), and Edit and Continue is never used: clang-cl has no `/ZI`.

## 4. Configurations and files

One run writes one configuration. Configurations accumulate in `<dir>`: each is recorded as
`<dir>/natpy/<config>.json` (the classified requests), and the project files are rendered from every
record there, sorted by name. A project-mode generation of every variant drops the records of variants that
no longer exist; one narrowed by `--variant` keeps them.

```
<dir>/
  <name>.vcxproj           every configuration (Configuration|Platform), items conditioned per configuration
  <name>.vcxproj.filters   Generated C++\<config>\<package>, Native Sources, Python\<package>
  <name>.sln               Format 12.00, one solution configuration per project configuration
  natpy/<config>.json      the recorded configuration
  natpy/<config>.rsp       the classic run's regeneration command (§6)
  natpy/<config>.regen.rsp the project-mode regeneration command (§6)
  natpy/project.stamp      the content stamp of <name>.vcxproj (§6)
```

In project mode the configuration is named after the variant, or `<variant>-<backend>` for a library
variant with two backends (a binary has one). Each configuration's emitted C++ stays in its child's
`<build_dir>/<backend>/out`, `IntDir` is `<out>/__msbuild__/<config>/`, and the output is where
`natpy --project` puts it. `.vcxproj.user` is never written: it is the developer's.

The GUIDs derive from the project and filter names, so a regenerated project keeps the identities Visual
Studio stores. Every file is written only when its content changed.

## 5. Debugging

- **The `.py` sources.** `#line` directives (on unless `--no-line-directives`) name every statement's `.py`
  file, and in this mode by absolute path: the `.py` paths diagnostics and directives use become absolute,
  and so do the directives that return to the generated file after a function body. A debugger therefore
  steps through, and stops at breakpoints set in, the `.py` files, which the project lists under the
  "Python" filter. Stepping into stdlib or library code needs that library's sources at the paths its
  bundle was built with (§9).
- **The generated C++** is listed too (and is what `--no-line-directives` steps through).
- **The local debugger** (`x64`, `Gaming.Desktop.x64`) gets `LocalDebuggerWorkingDirectory`,
  `LocalDebuggerCommandArguments` and `LocalDebuggerEnvironment` from §1; a console platform uses the GDK's
  own debugger settings.

## 6. Regeneration

The project carries a `NatPyRegenerate` target (`BeforeTargets="PrepareForBuild"`) that reruns natpy for
the configuration being built before every build:

- A classic run reruns itself: `natpy @<dir>/natpy/<config>.rsp` (the run's own options, with
  `--error-format msvc`) in the directory it was started from.
- Project mode reruns `natpy @<dir>/natpy/<config>.regen.rsp`: `--project <pyproject.toml> --variant <v>
  --vs-backend <backend> --emit-vcxproj <dir> --error-format msvc` plus the original command line's
  options. `--vs-backend` (project mode only) narrows the run to one backend. The variant's `env-script` and
  `env` run again, so `${NAME}` values resolve as they did; `vcvars` is skipped in this mode, since MSBuild
  sets up its own toolset.

It always runs: deciding whether a `.py` changed is natpy's (content fingerprints), never MSBuild's
`Inputs`/`Outputs`, which compare mtimes (AGENTS.md, rule 11). A rerun with no change rewrites nothing, so
MSBuild's own incremental build recompiles exactly the translation units whose C++ changed. Diagnostics use
`--error-format msvc`, so a type error appears in the Error List and opens the `.py` at its line.

When the rerun changes the project file itself — a module was added or removed, a setting changed — the
stamp the loaded project carries (`NatPyProjectStamp`) no longer matches `natpy/project.stamp`, and the
target fails with "natpy regenerated this project ...: reload it and build again"; Visual Studio offers the
reload because the file changed on disk. A function-body edit never changes the project and builds in one
pass.

## 7. Libraries

`--emit library` (`emit = "library"`) becomes a `StaticLibrary` that compiles and archives the project's
modules into `<output>/<name>.lib`; it does not produce the `.natpylib` bundle (headers, `.ntpi`, manifest),
which only natpy's own build assembles. It is for working on a library's code in the IDE. A program
debugging into a library it links uses the library's bundle, whose debug information names that library's
emitted C++ and `.py` files where they were built.

**Shared linkage** ([shared-libraries.md](shared-libraries.md)) is written like the classic build does it. A
shared library -- `--emit shared`, or `--emit library --linkage shared` -- is a `DynamicLibrary` named as natpy names
it (`<lib>.dll` -- beside `-o` for `--emit shared`; for a library, in the `-o` directory, or the out-dir without one),
with its import library and program database beside it (absolute `/IMPLIB`, `/PDB` among the link options), its
generated entry TU among the compiles and the `NATPY_BUILDING_<lib>` define; the `.natpylib` bundle stays natpy's own
build's to make. A program or shared library with `--linkage shared` links the bundles' import libraries, and natpy
deploys what the classic build deploys (its `--runtime-file` files and the linked libraries' run-time and debug files)
beside the output when it writes the project -- and so before every build, which regenerates it (§6) -- deciding by
content as the classic build does: an MSBuild `Copy` would compare timestamps (AGENTS.md rule 11) or fail on a DLL a
running program holds. Whether a `Gaming.Xbox.*` layout picks the deployed DLLs up from the output directory is
unverified (Open design questions).

## 8. Environment

`vcvars` is skipped: `PlatformToolset` supplies the compiler environment. The variables an `env-script`
and the `env` table produce (and `visual-studio.env`) reach the project through `--vs-debug-env`: `INCLUDE`
and `LIB` entries are prepended to `IncludePath` and `LibraryPath`, `PATH` entries to `ExecutablePath` and
the debugger's `PATH`, everything else to the debugger's environment. Bundle settings that reference
`${NAME}` are expanded when the project is written, as the classic build expands them.

## 9. Known differences from the classic build

- MSBuild compiles with `/Zi` or `/ZI` and one PDB per project where natpy embeds `/Z7` in each object
  (natpy's parallel `cl.exe` processes cannot share a PDB; MSBuild's `/FS` serializes the writes).
- MSBuild spells out options natpy leaves at `cl.exe`'s defaults (`/W1`, `/WX-`, `/sdl-`, `/Gm-`, `/GS`,
  `/fp:precise`, `/Zc:wchar_t`, `/Zc:forScope`, `/Zc:inline`, `/Gd`, `/FC`), adds diagnostics-only ones
  (`/diagnostics:column`, `/errorReport:prompt`) and `/MP`, and links with `/MANIFEST`. The Windows harness
  check compares its `CL.exe` lines with natpy's flags (testing.md, check 27).
- An `o3-lto`/`os-lto` stdlib archive holds `/GL` objects, which only the `cl.exe` version that compiled them
  can link. A configuration with LTO must therefore use the toolset the stdlib release was built with
  ([library-bundles.md §5.7](library-bundles.md#57-lto-bundles-and-toolchain-consistency)); the manifest's
  `compat.toolchain_major` is checked when natpy writes the project only where a `cl.exe` is on its `PATH`
  (project mode skips `vcvars` here), and never again when MSBuild links. A ClangCL configuration's LTO archives
  are ThinLTO bitcode instead, which lld-link of the same LLVM major version links.

## Open design questions

- **Stepping into stdlib and library sources.** A bundle's debug information names the paths its producer
  built from; a consumer has neither those `.py` files nor that emitted C++. Shipping sources in the bundle
  and remapping (`/pathmap`, a source-server index) is undesigned.
- **`.natvis` visualizers** for `Ref<T>`, `str`, `list` and `dict` would show values instead of handles.
- **`.slnx`.** Visual Studio 2026 opens `.sln`, so only `.sln` is written.
- **The exact `cl.exe` version of an LTO bundle.** The manifest records the toolchain's major version; `/GL`
  objects need the exact compiler, so a mismatch inside a major version still fails only at MSBuild's link.
- **Deployed DLLs in a console layout.** A `Gaming.Xbox.*` build deploys to the console from its layout directory;
  that the DLLs natpy places beside the output reach it is unverified without a devkit.
- **The LLVM of a ClangCL configuration.** MSBuild builds it with the Clang of the Visual Studio that opens it
  (or `LLVMInstallDir`); natpy checks `compat.toolchain_major` against the Clang it finds when it writes the
  project, which may not be that one.
- **Solutions of several projects** (a game and the engine library it links, built from source together
  through `ProjectReference`s).
