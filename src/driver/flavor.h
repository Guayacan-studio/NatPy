#pragma once

// Library-bundle flavors (docs/04-compiler-internals/library-bundles.md §4a): the single place that
// names a flavor, derives it from a build's flags, and decides whether a bundle can link into a build.

#include <filesystem>
#include <optional>
#include <string>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../cli/config.h"
#include "../frontend/json.h"

namespace natpy::driver {

// The backend compiler a bundle was built with / is consumed by. LTO bitcode ties a bundle to a compiler version
// (`major`), and objects compiled against the MSVC STL to the STL's (`msvc_stl`: cl.exe's own `major`, the
// `-fms-compatibility-version` clang-cl derives from the Visual Studio it found).
struct ToolchainIdentity {
    std::string family;  // "apple-clang" | "clang" | "gcc" | "msvc" | ""
    int major = 0;
    int msvc_stl = 0;  // clang-cl only: the MSVC toolset of the STL, `19*100 + minor` (1951); 0 elsewhere
};

// Properties a consumer cannot violate: a mismatch is a hard error naming the field.
struct BundleCompat {
    ToolchainIdentity toolchain;
    bool lto = false;
    std::vector<std::string> sanitizers;  // sorted, canonical (address, thread, undefined)
    std::string std_version;
    std::string crt;  // MSVC runtime ("md"); empty elsewhere
    bool shared = false;  // a shared library (--linkage shared, shared-libraries.md), not archives
};

// Informational: recorded for humans and tooling, never checked.
struct BundleTraits {
    std::string opt;
    bool debug = false;
    bool refcount_opt = true;
    bool line_directives = true;
};

// `<opt>[-lto][-<sanitizer>...][-shared]`, e.g. o0, o3-lto, o2-asan, o0-asan-ubsan, o3-lto-shared. `-g` is not part
// of the id.
std::string flavor_id(const cli::Config& config);

// The `.natpylib` directory `--emit library` writes: `-o` is its parent, and its name carries name, version and flavor
// (library-bundles.md §4a), so bundles of different flavors never collide.
std::filesystem::path library_bundle_dir(const cli::Config& config);

// The platform-triple slot (library-bundles.md §3) a bundle produced or consumed on this host uses when `--target`
// is not given: `macos-universal`, `windows-x86_64-gnu` / `windows-x86_64-msvc` / `windows-x86_64-clangcl`,
// `linux-x86_64` / `linux-arm64` (the
// architecture natpy itself runs on). Only the triples this build is actually validated on are named here; every
// other triple is reachable only through an explicit `--target`.
//
// The Windows toolchain families get distinct suffixes, `-gnu` (LLVM-mingw) vs `-msvc` (native cl.exe/link.exe), as
// Rust does for the same distinction: the two are NOT ABI-compatible (different name-mangling, exception
// personality, CRT). clang-cl shares the MSVC ABI but has a slot of its own, `-clangcl`, so its bundles carry
// ThinLTO bitcode and lld-link spellings that cl.exe's consumers could not link (library-bundles.md §3). `windows_toolchain` is ignored on non-Windows hosts. Each triple's abi_epoch is tracked
// independently.
std::string host_triple(backend::WindowsToolchain windows_toolchain);

// Short sanitizer token (address -> asan, undefined -> ubsan, thread -> tsan).
std::string sanitizer_token(const std::string& sanitizer);

// The toolset version in the banner `cl` prints, as `major * 100 + minor` (19.44.35228 -> 1944); 0 when there is none.
// The banner is localized ("Version 19.44.35228 for x64", "versión 19.44.35228 para x64"), so the version is the first
// `<digits>.<digits>.<digits>` token, whatever the words around it.
int parse_msvc_banner_version(const std::string& banner);

// The compiler family and major version `<cxx> --version` prints; an empty family when it is none natpy knows.
ToolchainIdentity parse_version_banner(const std::string& banner);

// The MSVC STL version in what clang-cl's driver lists for a compile (`-###`): the cc1 command names the Visual Studio
// it found (`-fms-compatibility-version=19.51.36257` -> 1951); 0 when it found none.
int parse_msvc_compatibility_version(const std::string& listing);

// Parses the family/major out of `<cxx> --version` (the banner of `cl` for MSVC), and for clang-cl the MSVC STL
// version its driver derives (`-###`); empty family when the compiler cannot be run.
ToolchainIdentity detect_toolchain_identity(const backend::ResolvedToolchain& rt);

// `msvc_abi`: the build links the MSVC dynamic CRT (cl.exe or clang-cl), recorded as `crt = "md"`.
BundleCompat compat_from_config(const cli::Config& config, const ToolchainIdentity& toolchain, bool msvc_abi);
BundleTraits traits_from_config(const cli::Config& config);

std::string compat_to_json(const BundleCompat& compat);
std::string traits_to_json(const BundleTraits& traits);
BundleCompat compat_from_json(const frontend::json::JsonValue& value);
BundleTraits traits_from_json(const frontend::json::JsonValue& value);

// nullopt when `bundle` can link into a build described by `consumer`; otherwise the first violated rule.
//   linkage:    must be equal: every bundle of a link has the build's linkage (shared-libraries.md I4).
//   lto:        a static bundle compiled with LTO needs an LTO consumer on the same toolchain major; a non-LTO
//               bundle links into either, and so does a shared one, whose LTO ends at its own boundary.
//   sanitizers: the sets must be equal.
//   std / crt:  must be equal when both sides recorded one.
std::optional<std::string> compat_mismatch(const BundleCompat& bundle, const BundleCompat& consumer);

}  // namespace natpy::driver
