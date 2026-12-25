// bundle_writer.h -- the `.natpylib` directory `--emit library` produces
// (docs/04-compiler-internals/library-bundles.md §5.1).
#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../cli/config.h"
#include "../sema/interface.h"
#include "bundle_manifest.h"

namespace natpy::driver {

// The shared library a `--emit library --linkage shared` build linked (shared-libraries.md), by full path: the DSO,
// what consumers link against (the DSO itself, or its import library), and MSVC's program database (empty elsewhere).
struct SharedLibraryOutput {
    std::string dso;
    std::string link;
    std::string debug;
};

// What a build puts into its bundle.
struct BundleContents {
    const cli::Config& config;
    const backend::ResolvedToolchain& toolchain;
    std::string out_dir;
    std::vector<std::string> modules;  // the project's own, never a bundle's or the stdlib's
    const std::map<std::string, sema::ResolvedInterface>& interfaces;
    std::vector<BundleDependency> dependencies;
    // The archive's members: the modules' and the extra sources' objects, and MSVC's PCH object -- its linker wants the
    // object that owns a precompiled header in every link of the objects compiled with it (LNK2011). Never those of a
    // source-fallback dependency: a bundle ships only what its own producer declares.
    std::vector<std::string> objects;
    std::optional<SharedLibraryOutput> shared;  // ships instead of an archive
};

// Writes the bundle directory of the build (library_bundle_dir): one (target, backend) slot, one `.ntpi` and one header
// per module, their sources with --embed-source, and the manifest. Returns why it failed, or empty.
std::string write_library_bundle(const BundleContents& contents);

}  // namespace natpy::driver
