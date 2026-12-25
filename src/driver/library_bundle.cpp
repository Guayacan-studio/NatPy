// library_bundle.cpp -- see library_bundle.h.
#include "library_bundle.h"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <sstream>

#include "../backend/cxx_invoke.h"
#include "../package/pep.h"
#include "../sema/interface_io.h"
#include "bundle_search.h"
#include "install_layout.h"
#include "log.h"
#include "long_path.h"

namespace natpy::driver {

using diagnostics::DiagnosticSink;
using diagnostics::Severity;
using diagnostics::Stage;

namespace fs = std::filesystem;

namespace {

// natpy's PEP 440 version, which a manifest carries; the raw string when it is no `git describe` shape.
std::string pep440_version(const cli::Config& config) {
    return package::version_from_git_describe(config.version).value_or(config.version);
}

// Why the bundle's `compat` does not hold for this build (library-bundles.md §4a), or nullopt. The build's toolchain
// identity is only probed when it can matter (LTO bitcode, or an MSVC bundle's STL version).
std::optional<std::string> compat_refusal(const BundleCompat& compat, const cli::Config& config) {
    backend::CxxInvokeRequest probe;
    probe.cxx = config.cxx;
    probe.windows_toolchain = backend::windows_toolchain_from_name(config.windows_toolchain);
    const backend::ResolvedToolchain rt = backend::resolve_toolchain(probe);
    const bool identity_matters = compat.lto || compat.toolchain.family == "msvc" || compat.toolchain.msvc_stl != 0;
    return compat_mismatch(compat, compat_from_config(config,
                                                      identity_matters ? detect_toolchain_identity(rt)
                                                                       : ToolchainIdentity{},
                                                      backend::uses_msvc_abi(rt)));
}

std::optional<sema::ResolvedInterface> load_interface(const fs::path& path, DiagnosticSink& diagnostics) {
    std::ifstream in(extended_path(path), std::ios::binary);
    std::ostringstream text;
    text << in.rdbuf();
    if (in) return sema::deserialize_interface(text.str(), diagnostics);
    diagnostics.emplace_back(Severity::Error, Stage::Internal, "cannot read '" + path.generic_string() + "'");
    return std::nullopt;
}

}  // namespace

std::string slot_target(const cli::Config& config) {
    return !config.target.empty() ? config.target
                                  : host_triple(backend::windows_toolchain_from_name(config.windows_toolchain));
}

std::string slot_backend(const cli::Config& config) { return config.no_gc ? "no_gc" : "gc"; }

std::optional<LoadedLibraryBundle> load_library_bundle(const std::string& bundle_path, const cli::Config& config,
                                                       DiagnosticSink& diagnostics, bool enforce_link) {
    const std::string subject = "--lib '" + bundle_path + "'";
    const auto refuse = [&](const std::string& why) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal, subject + why);
        return std::nullopt;
    };
    // A bundle installed by uv can sit deeper than a legacy Windows path allows, so every probe of its tree goes
    // through the extended-length spelling (`bundle_dir` itself stays the plain path the messages and the link line use).
    const fs::path bundle_dir(bundle_path);
    std::error_code ec;
    if (!fs::is_directory(extended_path(bundle_dir), ec)) {
        return refuse(": not a directory (expected a .natpylib bundle)");
    }
    std::string why;
    std::optional<BundleManifest> manifest = read_bundle_manifest(bundle_dir, why);
    if (!manifest.has_value()) return refuse(": " + why);
    if (manifest->abi_epoch != kNatpyAbiEpoch) {
        return refuse(": abi_epoch mismatch (bundle=" + std::to_string(manifest->abi_epoch) + ", this compiler=" +
                      std::to_string(kNatpyAbiEpoch) +
                      ") -- rebuild the bundle with a matching natpy version (library-bundles.md §6)");
    }
    if (manifest->compiler_version != config.version && manifest->compiler_version != pep440_version(config)) {
        verbose_log(config, subject + ": natpy_compiler_version mismatch (bundle=" + manifest->compiler_version +
                                ", this compiler=" + config.version + ") -- proceeding since abi_epoch matched");
    }

    LoadedLibraryBundle bundle;
    bundle.bundle_dir = bundle_path;
    bundle.include_dir = (bundle_dir / "include").string();
    bundle.interface_only = !enforce_link;
    const std::string target = slot_target(config);
    const std::string backend = slot_backend(config);
    for (const BundleSlot& slot : manifest->slots) {
        if (slot.platform == target && slot.backend == backend) bundle.slot = slot;
    }
    // Each is joined to the slot's directory, and the runtime and debug files to the output's when deployed (which
    // --clean later deletes): a path could reach outside both.
    for (const std::vector<std::string>* names : {&bundle.slot.link, &bundle.slot.runtime, &bundle.slot.debug}) {
        for (const std::string& name : *names) {
            if (!is_plain_file_name(name)) {
                return refuse(" lists '" + name + "' in its slot, which is not a plain file name");
            }
        }
    }
    if (enforce_link) {
        if (const std::optional<std::string> mismatch = compat_refusal(manifest->compat, config)) {
            return refuse(" (flavor '" + manifest->flavor + "') cannot link into this build: " + *mismatch);
        }
        const fs::path link_dir = bundle_dir / "lib" / target / backend;
        const std::string no_slot = ": no '" + target + "/" + backend + "' slot";
        if (fs::exists(extended_path(link_dir), ec)) {
            bundle.link_dir = link_dir.string();
        } else if (manifest->embeds_source) {
            bundle.source_fallback = true;
            bundle.src_dir = (bundle_dir / "src").string();
            verbose_log(config, subject + no_slot + ", falling back to embedded source (library-bundles.md §5.6)");
        } else {
            return refuse(no_slot + " in this bundle, and it does not embed source to fall back to "
                          "(library-bundles.md §4/§5.5 -- rebuild the producer with --embed-source to allow this)");
        }
    }
    for (const BundleModule& module : manifest->modules) {
        std::string file = module.dotted_name + ".ntpi";
        std::replace(file.begin(), file.end() - 5, '.', '/');
        std::optional<sema::ResolvedInterface> iface =
            load_interface(bundle_dir / "interfaces" / file, diagnostics);
        if (!iface.has_value()) return refuse(": no usable interface of module '" + module.dotted_name + "'");
        bundle.interfaces.emplace(module.dotted_name, std::move(*iface));
    }
    bundle.manifest = std::move(*manifest);
    return bundle;
}

bool load_build_bundles(const cli::Config& config, const std::string& executable_path,
                        const std::string& install_prefix, bool interface_only, bool static_library_emit,
                        BuildBundles& bundles, RunResult& result) {
    SearchRequest search;
    search.target = slot_target(config);
    search.search_dirs = config.lib_search;
    if (!config.venv.empty()) {
        search.search_dirs.push_back((fs::path(config.venv) / "lib" / "natpy" / "bundles" / search.target).string());
    }
    search.explicit_libs = config.lib_paths;
    search.build_flavor = flavor_id(config);
    search.lib_flavors = config.lib_flavors;
    search.interface_only = interface_only;
    search.use_stdlib = !config.no_stdlib;
    search.stdlib_flavor = config.stdlib_flavor;
    search.compiler_version = pep440_version(config);
    const StdlibLocations stdlib = stdlib_locations(executable_path, install_prefix, search.target);
    search.venv_stdlib_dir = stdlib.venv_dir;
    search.fixed_stdlib_dir = stdlib.fixed_dir;
    search.stdlib_candidates = stdlib.candidates;

    SearchResult found = select_bundles(search);
    const bool search_ok = found.ok();
    for (diagnostics::Diagnostic& diagnostic : found.diagnostics) result.diagnostics.push_back(std::move(diagnostic));
    if (!search_ok) {
        result.exit_code = 1;
        return false;
    }
    for (std::size_t i = 0; i < found.lib_dirs.size(); ++i) {
        verbose_log(config, "S0: loading library bundle " + found.lib_dirs[i]);
        // An explicit --lib is checked for its slot and compatibility whenever the build can link it -- also by
        // --check and -c; a library build links none of its bundles. Every other bundle is checked only when the
        // build links.
        const bool explicit_lib = i < config.lib_paths.size();
        std::optional<LoadedLibraryBundle> bundle = load_library_bundle(
            found.lib_dirs[i], config, result.diagnostics, explicit_lib ? !static_library_emit : !interface_only);
        if (!bundle.has_value()) {
            result.exit_code = 1;
            return false;
        }
        bundles.loaded.push_back(std::move(*bundle));
    }
    if (found.stdlib.has_value()) bundles.stdlib_index = bundles.loaded.size() - 1;
    return true;
}

std::string shared_dependency_refusal(const std::vector<LoadedLibraryBundle>& bundles,
                                      const std::optional<std::set<std::string>>& linked) {
    for (const LoadedLibraryBundle& bundle : bundles) {
        if (!bundle.manifest.compat.shared || !bundle.links_into(linked)) continue;
        for (const BundleDependency& pin : bundle.manifest.dependencies) {
            const std::string subject = "shared library '" + bundle.manifest.name + "' " + bundle.manifest.version +
                                        " was linked against '" + pin.name + "' " + pin.version;
            const auto used = std::find_if(bundles.begin(), bundles.end(), [&](const LoadedLibraryBundle& b) {
                return b.manifest.name == pin.name;
            });
            if (used == bundles.end()) return subject + ", which this build does not link";
            const bool same_version = used->manifest.version == pin.version;
            if (same_version && used->manifest.headers_fingerprint == pin.headers) continue;
            return subject + ", but this build links " +
                   (same_version ? "a rebuild with other headers" : used->manifest.version) + " (" + used->bundle_dir +
                   "): a shared library runs only with the dependencies it was built against";
        }
    }
    return {};
}

std::vector<BundleCompileExports> bundle_compile_exports(const std::vector<LoadedLibraryBundle>& bundles) {
    std::vector<BundleCompileExports> exports;
    for (const LoadedLibraryBundle& bundle : bundles) {
        const SlotExports& slot = bundle.slot.exports;
        exports.push_back({bundle.manifest.name, slot.ccflags, slot.defines, slot.include_dirs});
    }
    return exports;
}

bool append_bundle_links(const std::vector<LoadedLibraryBundle>& bundles,
                         const std::optional<std::set<std::string>>& linked, bool msvc_abi,
                         std::vector<std::string>& ldflags, RunResult& result) {
    for (const LoadedLibraryBundle& bundle : bundles) {
        if (bundle.source_fallback || !bundle.links_into(linked)) continue;
        const BundleLinkResult link =
            bundle_link_arguments(bundle.manifest.name, bundle.link_dir, bundle.slot.link, bundle.slot.exports.ldflags,
                                  msvc_abi, process_environment, ldflags, bundle.manifest.compat.shared);
        if (link.ok) continue;
        result.diagnostics.emplace_back(Severity::Error, Stage::Backend, link.error);
        result.exit_code = link.exit_code;
        return false;
    }
    return true;
}

std::vector<BundleDependency> collect_bundle_dependencies(
    const std::vector<std::string>& emitted_modules, const std::map<std::string, frontend::ModuleOutline>& outlines,
    const BuildBundles& bundles, bool shared) {
    std::set<std::size_t> used;
    for (const std::string& dotted_name : emitted_modules) {
        for (const frontend::ImportDecl& decl : outlines.at(dotted_name).imports) {
            if (outlines.count(decl.module) != 0) continue;
            for (std::size_t i = 0; i < bundles.loaded.size(); ++i) {
                if (bundles.loaded[i].interfaces.count(decl.module) == 0) continue;
                used.insert(i);
                break;
            }
        }
    }
    std::map<std::string, BundleDependency> dependencies;
    for (std::size_t i = 0; i < bundles.loaded.size(); ++i) {
        // A shared library is linked against the stdlib's shared library too, which it then needs at run time,
        // whether or not a module imports from it: the implicit one, or one given by name with --no-stdlib.
        const bool stdlib = bundles.is_stdlib(i);
        if (stdlib ? !shared : used.count(i) == 0) continue;
        const BundleManifest& manifest = bundles.loaded[i].manifest;
        dependencies.try_emplace(manifest.name, BundleDependency{manifest.name, manifest.version,
                                                                 shared ? manifest.headers_fingerprint : ""});
    }
    std::vector<BundleDependency> sorted;
    for (const auto& [name, dependency] : dependencies) sorted.push_back(dependency);
    return sorted;
}

std::set<std::string> shared_link_closure(const std::vector<BundleDependency>& dependencies,
                                          const std::vector<LoadedLibraryBundle>& bundles) {
    std::set<std::string> closure;
    std::vector<BundleDependency> pending = dependencies;
    while (!pending.empty()) {
        const std::string name = pending.back().name;
        pending.pop_back();
        if (!closure.insert(name).second) continue;
        for (const LoadedLibraryBundle& bundle : bundles) {
            if (bundle.manifest.name != name) continue;
            pending.insert(pending.end(), bundle.manifest.dependencies.begin(), bundle.manifest.dependencies.end());
        }
    }
    return closure;
}

}  // namespace natpy::driver
