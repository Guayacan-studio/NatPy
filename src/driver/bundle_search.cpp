// bundle_search.cpp -- see bundle_search.h.

#include "bundle_search.h"

#include <algorithm>
#include <filesystem>
#include <map>
#include <set>
#include <tuple>
#include <utility>

#include "../package/pep.h"
#include "long_path.h"

namespace natpy::driver {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

using diagnostics::DiagnosticSink;
using diagnostics::Severity;
using diagnostics::Stage;

std::optional<BundleDirName> parse_bundle_dirname(std::string_view dirname) {
    constexpr std::string_view suffix = ".natpylib";
    if (dirname.size() <= suffix.size() || dirname.substr(dirname.size() - suffix.size()) != suffix) {
        return std::nullopt;
    }
    dirname.remove_suffix(suffix.size());
    const std::size_t plus = dirname.rfind('+');
    if (plus == std::string_view::npos || plus + 1 == dirname.size()) return std::nullopt;
    const std::string_view name_and_version = dirname.substr(0, plus);
    const std::size_t dash = name_and_version.find('-');
    if (dash == std::string_view::npos || dash == 0 || dash + 1 == name_and_version.size()) return std::nullopt;
    BundleDirName parts;
    parts.name = std::string(name_and_version.substr(0, dash));
    parts.version = std::string(name_and_version.substr(dash + 1));
    parts.flavor = std::string(dirname.substr(plus + 1));
    return parts;
}

namespace {

std::string join(const std::vector<std::string>& parts, const std::string& separator) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) out += separator;
        out += parts[i];
    }
    return out;
}

// The last path component, also for a directory given with a trailing separator (`--lib dir/`).
std::string leaf_name(const fs::path& dir) {
    fs::path leaf = dir.filename();
    if (leaf.empty()) leaf = dir.parent_path().filename();
    return leaf.string();
}

// A PEP 440 version, also from the raw `git describe` text a build without a tag-derived version carries.
std::optional<package::Version> parse_loose_version(const std::string& text) {
    if (std::optional<package::Version> version = package::parse_version(text)) return version;
    return package::parse_version(package::version_from_git_describe(text).value_or(""));
}

// Equal after PEP 440 normalization (`1.0` == `1.0.0`, `V1.0RC1` == `1.0rc1`); plain text equality when either side
// is no version at all.
bool same_version(const std::string& a, const std::string& b) {
    if (a == b) return true;
    const std::optional<package::Version> parsed_a = parse_loose_version(a);
    const std::optional<package::Version> parsed_b = parse_loose_version(b);
    return parsed_a.has_value() && parsed_b.has_value() && package::compare_versions(*parsed_a, *parsed_b) == 0;
}

bool candidate_less(const BundleCandidate& a, const BundleCandidate& b) {
    return std::tie(a.name, a.version, a.flavor, a.dir) < std::tie(b.name, b.version, b.flavor, b.dir);
}

// Reads the manifest of the bundle directory `dir`. The manifest's name/version/flavor win over the directory
// name's; the directory name fills what the manifest leaves out. nullopt, with `why` set, when the bundle cannot
// be described at all (no readable manifest, or neither source names it).
std::optional<BundleCandidate> read_candidate(const fs::path& dir, std::string& why) {
    const std::optional<json::JsonValue> document = read_manifest_document(dir, why);
    if (!document.has_value()) return std::nullopt;
    BundleManifest manifest = manifest_from_json(*document);
    if (const std::optional<BundleDirName> from_dir = parse_bundle_dirname(leaf_name(dir))) {
        if (manifest.name.empty()) manifest.name = from_dir->name;
        if (manifest.version.empty()) manifest.version = from_dir->version;
        if (manifest.flavor.empty()) manifest.flavor = from_dir->flavor;
    }
    if (manifest.name.empty() || manifest.flavor.empty()) {
        why = std::string(kBundleManifestFile) + " names no library or flavor, and the directory name is not "
              "<name>-<version>+<flavor>.natpylib";
        return std::nullopt;
    }
    BundleCandidate candidate{dir.string(),          manifest.name,
                              manifest.version,      manifest.flavor,
                              manifest.distribution, manifest.compiler_version,
                              manifest.dependencies, {}};
    for (const BundleSlot& slot : manifest.slots) {
        if (std::find(candidate.targets.begin(), candidate.targets.end(), slot.platform) == candidate.targets.end()) {
            candidate.targets.push_back(slot.platform);
        }
    }
    return candidate;
}

// The flavor `name` is wanted in: its own `--lib-flavor <name>=<id>`, else the global `--lib-flavor <id>`, else the
// build's. A later entry of the same scope wins.
std::string wanted_flavor(const SearchRequest& request, const std::string& name) {
    std::string flavor = request.build_flavor;
    for (const std::string& scope : {std::string(), name}) {
        for (const cli::LibFlavor& entry : request.lib_flavors) {
            if (entry.lib == scope) flavor = entry.flavor;
        }
    }
    return flavor;
}

std::string absolute_key(const std::string& dir) {
    std::error_code ec;
    return fs::absolute(fs::path(dir), ec).lexically_normal().string();
}

using Candidates = std::vector<const BundleCandidate*>;

Candidates pointers_to(const std::vector<BundleCandidate>& candidates) {
    Candidates pointers;
    for (const BundleCandidate& candidate : candidates) pointers.push_back(&candidate);
    return pointers;
}

// The candidate of flavor `wanted`; with `any`, else the one of the smallest flavor id, which keeps the choice stable
// (every flavor carries the same interfaces and headers); nullptr when neither exists.
const BundleCandidate* pick_flavor(const Candidates& candidates, const std::string& wanted, bool any) {
    for (const BundleCandidate* candidate : candidates) {
        if (candidate->flavor == wanted) return candidate;
    }
    if (!any || candidates.empty()) return nullptr;
    return *std::min_element(candidates.begin(), candidates.end(), [](const BundleCandidate* a, const BundleCandidate* b) {
        return a->flavor < b->flavor;
    });
}

// One "<version>: <directory>" per distinct version of `candidates`.
std::vector<std::string> version_labels(const Candidates& candidates) {
    Candidates distinct;
    std::vector<std::string> labels;
    for (const BundleCandidate* candidate : candidates) {
        const bool seen = std::any_of(distinct.begin(), distinct.end(), [&](const BundleCandidate* other) {
            return same_version(other->version, candidate->version);
        });
        if (seen) continue;
        distinct.push_back(candidate);
        labels.push_back(candidate->version + ": " + candidate->dir);
    }
    return labels;
}

std::string stale_install(const std::string& subject, const std::vector<std::string>& labels) {
    return subject + " is installed in more than one version (" + join(labels, "; ") +
           "): stale install; run `uv sync`";
}

// "<directory> (available: <flavors>)" for each directory that holds one of `candidates`, in first-seen order.
std::string available_flavors(const Candidates& candidates) {
    std::vector<std::string> dirs;
    std::map<std::string, std::set<std::string>> flavors;
    for (const BundleCandidate* candidate : candidates) {
        const std::string dir = fs::path(candidate->dir).parent_path().string();
        if (flavors.count(dir) == 0) dirs.push_back(dir);
        flavors[dir].insert(candidate->flavor);
    }
    for (std::string& dir : dirs) {
        const std::set<std::string>& here = flavors[dir];
        dir += " (available: " + join({here.begin(), here.end()}, ", ") + ")";
    }
    return join(dirs, ", ");
}

// One place the implicit stdlib can come from (see the precedence in bundle_search.h).
struct StdlibSource {
    std::vector<BundleCandidate> candidates;  // the stdlib bundles of this source
    bool pinned = false;                      // searched or virtual-environment: its version must be the compiler's
};

struct StdlibChoice {
    const BundleCandidate* bundle = nullptr;
    bool pinned = false;
    std::string error;
};

// The first source holding the wanted flavor, else (interface-only runs without an explicit --stdlib-flavor) the first
// source holding any.
StdlibChoice choose_stdlib(const SearchRequest& request, const std::vector<StdlibSource>& sources) {
    const std::string wanted = request.stdlib_flavor.empty() ? request.build_flavor : request.stdlib_flavor;
    Candidates all;
    StdlibChoice any;  // of the first source that has one
    for (const StdlibSource& source : sources) {
        const Candidates candidates = pointers_to(source.candidates);
        all.insert(all.end(), candidates.begin(), candidates.end());
        // Two builds of the stdlib in one source cannot both be right: a stale install, or two bundles of one flavor in
        // the fixed directory.
        const std::vector<std::string> labels = version_labels(candidates);
        if (source.pinned && labels.size() > 1) {
            return {nullptr, false, stale_install("the stdlib '" + request.stdlib_name + "'", labels)};
        }
        std::vector<std::string> exact;
        for (const BundleCandidate* candidate : candidates) {
            if (candidate->flavor == wanted) exact.push_back(candidate->dir);
        }
        if (!source.pinned && exact.size() > 1) {
            return {nullptr, false, "ambiguous stdlib flavor '" + wanted + "': " + join(exact, " and ")};
        }
        const BundleCandidate* pick = pick_flavor(candidates, wanted, true);
        if (!exact.empty()) return {pick, source.pinned, ""};
        if (any.bundle == nullptr) any = {pick, source.pinned, ""};
    }
    if (all.empty()) {
        std::vector<std::string> looked_in = request.search_dirs;
        looked_in.insert(looked_in.end(), request.stdlib_candidates.begin(), request.stdlib_candidates.end());
        return {nullptr, false, "no stdlib bundles found (looked in: " + join(looked_in, ", ") +
                                    "); build the stdlib bundle or pass --no-stdlib --lib <bundle>"};
    }
    if (request.interface_only && request.stdlib_flavor.empty()) return any;
    return {nullptr, false, "stdlib flavor '" + wanted + "' not found in " + available_flavors(all) +
                                ". Use --stdlib-flavor <id> or --no-stdlib --lib <bundle>."};
}

}  // namespace

std::vector<BundleCandidate> scan_bundle_dir(const std::string& dir, DiagnosticSink& diagnostics) {
    std::vector<BundleCandidate> found;
    std::error_code ec;  // a missing directory, or an empty name, lists nothing
    for (const fs::directory_entry& entry : fs::directory_iterator(extended_path(fs::path(dir)), ec)) {
        const std::string leaf = entry.path().filename().string();
        if (!entry.is_directory(ec) || !leaf.ends_with(".natpylib")) continue;
        const fs::path bundle_dir = fs::path(dir) / leaf;
        std::string why;
        if (std::optional<BundleCandidate> candidate = read_candidate(bundle_dir, why)) {
            found.push_back(std::move(*candidate));
        } else {
            diagnostics.emplace_back(Severity::Warning, Stage::Resolve,
                                     "skipping library bundle '" + bundle_dir.string() + "': " + why);
        }
    }
    std::sort(found.begin(), found.end(), candidate_less);
    return found;
}

std::optional<std::vector<BundleCandidate>> topo_order(std::vector<BundleCandidate> bundles, std::string& error) {
    std::sort(bundles.begin(), bundles.end(), candidate_less);
    const std::size_t count = bundles.size();
    std::vector<bool> placed(count, false);
    // The first bundle not placed yet that depends on `bundles[i]`, or `count`.
    const auto waits_for = [&](std::size_t i) {
        for (std::size_t j = 0; j < count; ++j) {
            const std::vector<BundleDependency>& needs = bundles[j].dependencies;
            if (!placed[j] && std::any_of(needs.begin(), needs.end(), [&](const BundleDependency& dependency) {
                    return dependency.name == bundles[i].name;
                })) {
                return j;
            }
        }
        return count;
    };
    std::vector<BundleCandidate> ordered;
    while (ordered.size() < count) {
        std::size_t next = 0;
        while (next < count && (placed[next] || waits_for(next) != count)) ++next;
        if (next < count) {
            placed[next] = true;
            ordered.push_back(bundles[next]);
            continue;
        }
        // Something still depends on every bundle left, so going from one to its dependent never ends: the walk comes
        // back to a bundle of a cycle.
        std::vector<std::size_t> walk;
        std::size_t at = static_cast<std::size_t>(std::find(placed.begin(), placed.end(), false) - placed.begin());
        for (; std::find(walk.begin(), walk.end(), at) == walk.end(); at = waits_for(at)) walk.push_back(at);
        std::vector<std::size_t> cycle(std::find(walk.begin(), walk.end(), at), walk.end());
        std::reverse(cycle.begin(), cycle.end());  // from each bundle to its dependency
        std::rotate(cycle.begin(), std::min_element(cycle.begin(), cycle.end()), cycle.end());
        cycle.push_back(cycle.front());
        std::vector<std::string> names;
        for (const std::size_t i : cycle) names.push_back(bundles[i].name);
        error = "library bundles depend on each other in a cycle: " + join(names, " -> ");
        return std::nullopt;
    }
    return ordered;
}

SearchResult select_bundles(const SearchRequest& request) {
    SearchResult result;
    DiagnosticSink& diagnostics = result.diagnostics;
    const auto error = [&](std::string message) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, std::move(message));
    };

    // 1. The explicit --lib bundles come first, as given. Only their manifests' names (to skip a searched bundle of
    //    the same name) and dependencies are read here; an unreadable one is reported by whoever loads it.
    std::set<std::string> explicit_names;
    std::vector<BundleCandidate> explicit_bundles;
    for (const std::string& lib : request.explicit_libs) {
        result.lib_dirs.push_back(lib);
        std::string why;
        if (std::optional<BundleCandidate> candidate = read_candidate(fs::path(lib), why)) {
            explicit_names.insert(candidate->name);
            explicit_bundles.push_back(std::move(*candidate));
        }
    }

    // 2. Every bundle directly inside a search directory. A directory named twice (`--venv X` next to
    //    `--lib-search X/lib/natpy/bundles/<target>`) is listed once.
    std::vector<BundleCandidate> pool;
    std::set<std::string> listed_dirs;
    for (const std::string& dir : request.search_dirs) {
        if (!listed_dirs.insert(absolute_key(dir)).second) continue;
        for (BundleCandidate& candidate : scan_bundle_dir(dir, diagnostics)) pool.push_back(std::move(candidate));
    }

    // 3. One bundle per library name. The stdlib is selected separately below, and only when the build uses one:
    //    under --no-stdlib a stdlib sitting in a search directory is not registered either.
    std::map<std::string, Candidates> groups;
    std::set<std::string> known_names = explicit_names;
    std::vector<StdlibSource> stdlib_sources(1);
    stdlib_sources[0].pinned = true;
    for (const BundleCandidate& candidate : pool) {
        known_names.insert(candidate.name);
        if (explicit_names.count(candidate.name) != 0) continue;
        if (candidate.name == request.stdlib_name) {
            stdlib_sources[0].candidates.push_back(candidate);
        } else {
            groups[candidate.name].push_back(&candidate);
        }
    }
    if (request.use_stdlib) known_names.insert(request.stdlib_name);

    std::vector<BundleCandidate> chosen;
    for (const auto& [name, candidates] : groups) {
        const std::vector<std::string> versions = version_labels(candidates);
        const std::string wanted = wanted_flavor(request, name);
        const BundleCandidate* pick = pick_flavor(candidates, wanted, request.interface_only);
        if (versions.size() > 1) {
            error(stale_install("library '" + name + "'", versions));
        } else if (pick == nullptr) {
            error("library '" + name + "' flavor '" + wanted + "' not found in " + available_flavors(candidates) +
                  ". Use --lib-flavor " + name + "=<id>, or install that flavor (run `uv sync`).");
        } else {
            chosen.push_back(*pick);
        }
    }

    // 4. Every dependency a manifest names must be among the libraries of the build.
    const auto check_dependencies = [&](const std::vector<BundleCandidate>& bundles) {
        for (const BundleCandidate& bundle : bundles) {
            for (const BundleDependency& dependency : bundle.dependencies) {
                if (known_names.count(dependency.name) != 0) continue;
                error("library '" + bundle.name + "' (" + bundle.dir + ") depends on '" + dependency.name + "' " +
                      dependency.version + ", which is neither among the --lib bundles nor in the searched directories "
                      "for target '" + request.target + "'; install it (run `uv sync`) or pass it with --lib");
            }
        }
    };
    check_dependencies(explicit_bundles);
    check_dependencies(chosen);

    // 5. Dependents first: the order a static link needs.
    std::string cycle;
    if (std::optional<std::vector<BundleCandidate>> ordered = topo_order(chosen, cycle)) {
        chosen = std::move(*ordered);
    } else {
        error(cycle);
    }

    // 6. The version of natpy each bundle was built by, only a warning for a library: the interface format and the ABI
    //    epoch are the hard gates.
    const auto warn_on_mismatch = [&](const std::vector<BundleCandidate>& bundles) {
        for (const BundleCandidate& bundle : bundles) {
            if (bundle.compiler_version.empty() || same_version(bundle.compiler_version, request.compiler_version)) {
                continue;
            }
            diagnostics.emplace_back(
                Severity::Warning, Stage::Resolve,
                "library '" + bundle.name + "' (" + bundle.dir + ") was built by natpy " + bundle.compiler_version +
                    ", this is natpy " + request.compiler_version +
                    "; building anyway, since the interface format and the ABI epoch match");
        }
    };
    warn_on_mismatch(explicit_bundles);
    warn_on_mismatch(chosen);
    for (const BundleCandidate& bundle : chosen) result.lib_dirs.push_back(bundle.dir);
    result.searched = std::move(chosen);
    if (!request.use_stdlib) return result;

    // 7. The stdlib. A directory already searched is not a source of its own.
    for (const auto& [dir, pinned] : {std::pair(request.venv_stdlib_dir, true), std::pair(request.fixed_stdlib_dir, false)}) {
        if (dir.empty() || !listed_dirs.insert(absolute_key(dir)).second) continue;
        StdlibSource source;
        source.pinned = pinned;
        for (BundleCandidate& candidate : scan_bundle_dir(dir, diagnostics)) {
            if (candidate.name == request.stdlib_name) source.candidates.push_back(std::move(candidate));
        }
        stdlib_sources.push_back(std::move(source));
    }
    const StdlibChoice choice = choose_stdlib(request, stdlib_sources);
    if (choice.bundle == nullptr) {
        error(choice.error);
        return result;
    }
    const BundleCandidate& stdlib = *choice.bundle;
    if (!choice.pinned) {
        warn_on_mismatch({stdlib});
    } else if (!same_version(stdlib.version, request.compiler_version)) {
        error("the stdlib bundle " + stdlib.dir + " is version " + stdlib.version + ", but this natpy is " +
              request.compiler_version + ": align the `natpy` and `natpy-stdlib` pins");
    } else if (!stdlib.compiler_version.empty() && !same_version(stdlib.compiler_version, request.compiler_version)) {
        error("the stdlib bundle " + stdlib.dir + " was built by natpy " + stdlib.compiler_version +
              ", but this natpy is " + request.compiler_version + ": align the `natpy` and `natpy-stdlib` pins");
    }
    result.lib_dirs.push_back(stdlib.dir);
    result.stdlib = stdlib;
    return result;
}

}  // namespace natpy::driver
