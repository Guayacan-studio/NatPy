// bundle_search.h -- finding precompiled library bundles (`<name>-<version>+<flavor>.natpylib` directories,
// docs/04-compiler-internals/library-bundles.md) by searching directories instead of naming each one with `--lib`:
// `--lib-search <dir>` and `--venv <dir>` (= `--lib-search <dir>/lib/natpy/bundles/<target>`), with the implicit
// stdlib selected by precedence and the bundles ordered for the linker.
//
// Order of the libraries a build uses:
//   1. every explicit `--lib`, as given;
//   2. the searched bundles, sorted topologically by their manifests' `dependencies` (dependents first -- the link
//      order -- ties by name; a cycle is an error);
//   3. the stdlib.
// A searched bundle whose name was given with `--lib` is skipped. Two versions of one searched name are an error
// ("stale install; run `uv sync`"). The flavor of a searched bundle is, in order, its own `--lib-flavor <lib>=<id>`,
// the global `--lib-flavor <id>`, then the build's flavor; interface-only builds accept any flavor when the wanted
// one is absent, every other build lists the flavors that do exist. A dependency named by a manifest but not found
// is an error that names it and hints at `uv sync`.
//
// The stdlib comes from, in precedence order: nothing (`--no-stdlib`); a `natpy_stdlib` bundle among the searched
// directories; `venv_stdlib_dir` (`<prefix>/lib/natpy/bundles/<target>` when natpy itself is installed in a venv);
// `fixed_stdlib_dir` (the stdlib directory of the install or build tree). A stdlib from the first two whose version
// differs from the compiler's is an error ("align the `natpy` and `natpy-stdlib` pins"); another bundle's
// `natpy_compiler_version` mismatch is a warning, since the `.ntpi` format check and `abi_epoch` remain the hard gates.
#pragma once

#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "../cli/args.h"
#include "../diagnostics/diagnostic.h"

namespace natpy::driver {

/// The three parts of a bundle directory name `<name>-<version>+<flavor>.natpylib`.
struct BundleDirName {
    std::string name;      // an identifier: it holds no '-'
    std::string version;   // may hold '+' (a PEP 440 local version such as `1.1.post88+geb61997`) or '-' (a raw
                           // `git describe` version such as `v1.1-88-geb61997`)
    std::string flavor;
};

/// Splits a directory name at its LAST '+' into `<name>-<version>` and the flavor (a local version holds a '+' of
/// its own), then the former at its first '-' (a name is an identifier, a version may hold '-'). nullopt when
/// `dirname` does not end in `.natpylib` or lacks either separator.
std::optional<BundleDirName> parse_bundle_dirname(std::string_view dirname);

/// The flavor part of a bundle directory name; empty when `dirname` is not a bundle directory name.
std::string flavor_from_bundle_dirname(std::string_view dirname);

/// One dependency of a bundle: `natpylib-manifest.json` `dependencies[]`.
struct BundleDependency {
    std::string name;
    std::string version;
    std::string headers;  // a shared bundle's only: the dependency's `headers_fingerprint` it was compiled against
};

/// A bundle found on disk. The manifest's values win over the directory name's.
struct BundleCandidate {
    std::string dir;                  // the `.natpylib` directory
    std::string name;
    std::string version;
    std::string flavor;
    std::string distribution;         // manifest `distribution` (the umbrella dist name); empty when absent
    std::string compiler_version;     // manifest `natpy_compiler_version`; empty when absent
    std::vector<BundleDependency> dependencies;   // manifest `dependencies`
    std::vector<std::string> targets;             // distinct manifest `targets[].platform` values, in manifest order
};

/// Lists the `*.natpylib` directories directly inside `dir`, sorted by name, then version, then flavor. A missing
/// directory yields nothing; a bundle whose manifest cannot be read is skipped with a warning in `diagnostics`.
std::vector<BundleCandidate> scan_bundle_dir(const std::string& dir, diagnostics::DiagnosticSink& diagnostics);

/// What to look for.
struct SearchRequest {
    std::vector<std::string> search_dirs;     // each `--lib-search`, then `<--venv>/lib/natpy/bundles/<target>`
    std::vector<std::string> explicit_libs;   // `--lib` bundle directories, as given

    std::string target;                       // the slot target, for messages
    std::string build_flavor;                 // flavor_id(config)
    std::vector<cli::LibFlavor> lib_flavors;  // `--lib-flavor`: an empty `lib` is the global default
    bool interface_only = false;              // --check, -c, --emit library: nothing links

    bool use_stdlib = true;                   // false for --no-stdlib
    std::string stdlib_name = "natpy_stdlib";
    std::string stdlib_flavor;                // --stdlib-flavor; empty = the build flavor
    std::string compiler_version;             // natpy's PEP 440 version
    std::string venv_stdlib_dir;              // see the stdlib precedence above; empty = none
    std::string fixed_stdlib_dir;             // empty = none
};

struct SearchResult {
    /// Bundle directories in the order the build uses them: explicit, searched (topological), stdlib.
    std::vector<std::string> lib_dirs;

    /// The searched bundles only, in `lib_dirs` order, and the stdlib (which is `lib_dirs.back()` when set).
    std::vector<BundleCandidate> searched;
    std::optional<BundleCandidate> stdlib;

    /// Errors and warnings; the search failed iff one of them is an error.
    diagnostics::DiagnosticSink diagnostics;

    bool ok() const {
        for (const diagnostics::Diagnostic& diagnostic : diagnostics) {
            if (diagnostic.severity == diagnostics::Severity::Error) return false;
        }
        return true;
    }
};

SearchResult select_bundles(const SearchRequest& request);

/// Orders `bundles` so each precedes the bundles it depends on (dependents first), ties broken by name; a
/// dependency outside `bundles` is ignored. nullopt, naming the cycle in `*error` when given, if the dependencies
/// form one.
std::optional<std::vector<BundleCandidate>> topo_order(std::vector<BundleCandidate> bundles,
                                                       std::string* error = nullptr);

}  // namespace natpy::driver
