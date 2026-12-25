// library_bundle.h -- the library bundles a build uses (docs/04-compiler-internals/library-bundles.md §5.2): loading
// each one with the slot this build links, what they add to the build's compiles and link, and the dependencies a
// library records on them.
#pragma once

#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../cli/config.h"
#include "../frontend/outline.h"
#include "../sema/interface.h"
#include "bundle_manifest.h"
#include "driver.h"
#include "native_build.h"

namespace natpy::driver {

struct LoadedLibraryBundle {
    std::string bundle_dir;
    BundleManifest manifest;
    std::string include_dir;  // <bundle>/include
    std::map<std::string, sema::ResolvedInterface> interfaces;  // dotted_name -> deserialized .ntpi

    // The slot this build uses and its directory, <bundle>/lib/<target>/<backend>. Of a bundle loaded for its interfaces
    // and headers only (`interface_only`, a build that links nothing) just the slot's compile exports count: a library
    // build compiles code that includes its dependencies' headers.
    bool interface_only = false;
    std::string link_dir;
    BundleSlot slot;

    // True when the bundle has no slot for this build and ships its sources (library-bundles.md §5.5/§5.6): its modules
    // compile from `src_dir` with the build's own, and there is no `link_dir`.
    bool source_fallback = false;
    std::string src_dir;

    // Whether the bundle's slot is on the link line of a build that links the libraries in `linked` (nullopt: every
    // one).
    bool links_into(const std::optional<std::set<std::string>>& linked) const {
        return !interface_only && (!linked.has_value() || linked->count(manifest.name) != 0);
    }
};

// The slot label of this build: `--target`, or the host's.
std::string slot_target(const cli::Config& config);

// The slot's backend directory, `gc` or `no_gc`.
std::string slot_backend(const cli::Config& config);

// Loads the bundle directory `bundle_path`: its manifest and every module's `.ntpi`, which stands in for the whole S1-S4
// chain. With `enforce_link` the build links it, so its slot and compatibility are checked too. nullopt, with the reason
// in `diagnostics`, when the build cannot use it.
std::optional<LoadedLibraryBundle> load_library_bundle(const std::string& bundle_path, const cli::Config& config,
                                                       diagnostics::DiagnosticSink& diagnostics, bool enforce_link);

// The bundles of a build, in link order.
struct BuildBundles {
    std::vector<LoadedLibraryBundle> loaded;
    std::optional<std::size_t> stdlib_index;  // the implicit stdlib's position, the last one, when the build registers it

    bool is_stdlib(std::size_t index) const {
        return stdlib_index == index || loaded[index].manifest.name == "natpy_stdlib";
    }
};

// Every explicit --lib, then the bundles found by --lib-search and --venv, then the implicit stdlib, each loaded and
// checked. An `interface_only` build accepts any flavor of a searched bundle; a `static_library_emit` checks no explicit
// bundle either. False, with the errors and exit code in `result`, when one fails.
bool load_build_bundles(const cli::Config& config, const std::string& executable_path,
                        const std::string& install_prefix, bool interface_only, bool static_library_emit,
                        BuildBundles& bundles, RunResult& result);

// A shared library was linked against its dependencies' shared libraries, so it runs only with those exact ones
// (shared-libraries.md I4): for each one the build links, every recorded dependency must be loaded, at the recorded
// version and with the headers it was compiled against. The refusal, or empty.
std::string shared_dependency_refusal(const std::vector<LoadedLibraryBundle>& bundles,
                                      const std::optional<std::set<std::string>>& linked);

// The compile settings the bundles export, in library order, under the name a message gives each.
std::vector<BundleCompileExports> bundle_compile_exports(const std::vector<LoadedLibraryBundle>& bundles);

// Appends to `ldflags` what the link line carries for each linked bundle (library-bundles.md §5.2): the files its slot
// lists, then the slot's export flags expanded from the environment. False, with the error and exit code in `result`,
// when a flag cannot be expanded or a slot lists nothing to link.
bool append_bundle_links(const std::vector<LoadedLibraryBundle>& bundles,
                         const std::optional<std::set<std::string>>& linked, bool msvc_abi,
                         std::vector<std::string>& ldflags, RunResult& result);

// The non-stdlib bundles whose modules `emitted_modules` import, sorted by name (library-bundles.md §4 `dependencies`).
// A module name is mapped to the first loaded bundle that provides it, which is the bundle the build resolved it from; a
// project module shadows a bundle module of the same name. The stdlib is every build's implicit dependency and is listed
// only by a `shared` library, which pins each dependency to the `headers_fingerprint` it was compiled against
// (shared-libraries.md §3b). `outlines` hold the imports after the submodule-reference rewrite and the conditional-import
// selection, so they name every module the emitted code includes.
std::vector<BundleDependency> collect_bundle_dependencies(
    const std::vector<std::string>& emitted_modules, const std::map<std::string, frontend::ModuleOutline>& outlines,
    const BuildBundles& bundles, bool shared);

// `dependencies` and what those libraries were linked against in turn: the shared libraries a shared build links and
// deploys. Every other bundle the search found would become a load-time dependency of the output for nothing.
std::set<std::string> shared_link_closure(const std::vector<BundleDependency>& dependencies,
                                          const std::vector<LoadedLibraryBundle>& bundles);

}  // namespace natpy::driver
