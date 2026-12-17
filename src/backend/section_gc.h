#pragma once

// Linker-side dead-code elimination (docs/04-compiler-internals/cli.md, `-O`): at an optimization level of 1 or
// more (`s` and `z` included) every function and data object gets its own section, and the link drops the
// sections nothing references and folds identical ones. The GNU-style drivers (LLVM-mingw, clang-cl, Apple Clang)
// take their spelling from a `LinkerStyle`; `cl.exe` has its own (`/Gy /Gw`, `/OPT:REF`, `/OPT:ICF`). Header-only and
// free of any host `#if`, so a unit test can drive each spelling directly.

#include <string>
#include <string_view>
#include <vector>

namespace natpy::backend {

/// The linker behind the compile driver, which decides how the flags below are spelled. `None` (the default of a
/// hand-built `ResolvedToolchain`) emits nothing.
enum class LinkerStyle {
    None,     // MSVC (link.exe keeps /OPT:REF itself), GCC, an unknown driver: nothing to add
    LldGnu,   // LLVM-mingw: lld in its GNU (ld.lld-compatible) spelling
    LldLink,  // clang-cl: lld-link behind clang++ --target=x86_64-pc-windows-msvc (link.exe's /OPT spelling)
    AppleLd,  // Apple's ld64 / ld-prime, behind Apple Clang (macOS and iOS)
};

/// Section GC applies from `-O1` up: a level of 0 or an empty one compiles for debugging, where every symbol
/// must stay reachable.
inline bool section_gc_for(std::string_view optimize) { return !optimize.empty() && optimize != "0"; }

/// A flag that turns a sanitizer on. Identical-code folding is withheld from such a link: a function-identity
/// check (UBSan's `function` check) must not see two functions merged.
inline bool names_sanitizer(const std::vector<std::string>& flags) {
    for (const std::string& flag : flags) {
        if (flag.rfind("-fsanitize", 0) == 0 || flag.rfind("/fsanitize", 0) == 0) return true;
    }
    return false;
}

/// Compile-side flags: one section per function and per data object.
inline std::vector<std::string> section_gc_compile_flags(LinkerStyle style, std::string_view optimize) {
    if (style == LinkerStyle::None || !section_gc_for(optimize)) return {};
    return {"-ffunction-sections", "-fdata-sections"};
}

/// Link-side flags. `icf` is false when the link carries a sanitizer. lld's `all` folds every identical function
/// (the build-size goal of the `os` flavors). Apple's linker folds identical code by its own default and has no `-icf`
/// option (ld-prime of Xcode 15 and later rejects it: "unknown option"), so the Apple spelling asks for nothing and
/// only withholds the folding with `-no_deduplicate` when `icf` is false. lld-link has link.exe's defaults, so its side
/// is section_gc_lld_link_flags, which spells the passes whether they are on or off; nothing here.
inline std::vector<std::string> section_gc_link_flags(LinkerStyle style, std::string_view optimize, bool icf) {
    if (style == LinkerStyle::None || style == LinkerStyle::LldLink || !section_gc_for(optimize)) return {};
    std::vector<std::string> flags;
    if (style == LinkerStyle::LldGnu) {
        flags.push_back("-Wl,--gc-sections");
        if (icf) flags.push_back("-Wl,--icf=all");
    } else {
        flags.push_back("-Wl,-dead_strip");
        if (!icf) flags.push_back("-Wl,-no_deduplicate");
    }
    return flags;
}

/// `cl.exe`'s compile side: `/Gy` (COMDAT per function; `/O1` and `/O2` already imply it, but a group's level or
/// the build's may differ from what the flag list shows, so it is spelled) and `/Gw` (COMDAT per data object).
inline std::vector<std::string> section_gc_msvc_compile_flags(std::string_view optimize) {
    if (!section_gc_for(optimize)) return {};
    return {"/Gy", "/Gw"};
}

/// `link.exe`'s side, for every binary or shared-library link. `link.exe` defaults to `/OPT:REF,ICF` without
/// `/DEBUG` and to `/OPT:NOREF,NOICF` with it, so both are spelled: `enabled` is false at `-O0` and with
/// `--no-section-gc`, where the passes are withheld as on every other toolchain (over a large `-O0` link they cost
/// far more than the build saves). `icf` is false for a debug link (folded functions make stepping misleading) and
/// for a sanitizer's.
inline std::vector<std::string> section_gc_msvc_link_flags(bool enabled, std::string_view optimize, bool icf) {
    if (!enabled || !section_gc_for(optimize)) return {"/OPT:NOREF", "/OPT:NOICF"};
    std::vector<std::string> flags = {"/OPT:REF"};
    if (icf) flags.push_back("/OPT:ICF");
    return flags;
}

/// lld-link's side behind a Clang driver (clang-cl): link.exe's options, `/OPT:NOREF,NOICF` included when the passes
/// are withheld (`--no-section-gc`, `-O0`), each forwarded with `-Wl,`.
inline std::vector<std::string> section_gc_lld_link_flags(bool enabled, std::string_view optimize, bool icf) {
    std::vector<std::string> flags;
    for (const std::string& flag : section_gc_msvc_link_flags(enabled, optimize, icf)) flags.push_back("-Wl," + flag);
    return flags;
}

}  // namespace natpy::backend
