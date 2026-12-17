// bundle_search.cpp -- see bundle_search.h.

#include "bundle_search.h"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <functional>
#include <map>
#include <set>
#include <sstream>

#include "../frontend/json.h"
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

std::string flavor_from_bundle_dirname(std::string_view dirname) {
    const std::optional<BundleDirName> parts = parse_bundle_dirname(dirname);
    return parts.has_value() ? parts->flavor : std::string();
}

namespace {

constexpr const char* kManifestFile = "natpylib-manifest.json";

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

std::string string_field(const json::JsonValue& object, const char* key) {
    const json::JsonValue* value = object.find(key);
    return value != nullptr && value->type() == json::JsonType::String ? value->as_string() : std::string();
}

// A PEP 440 version, also from the raw `git describe` text a build without a tag-derived version carries.
std::optional<package::Version> parse_loose_version(const std::string& text) {
    if (std::optional<package::Version> parsed = package::parse_version(text)) return parsed;
    if (const std::optional<std::string> described = package::version_from_git_describe(text)) {
        return package::parse_version(*described);
    }
    return std::nullopt;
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
    if (a.name != b.name) return a.name < b.name;
    if (a.version != b.version) return a.version < b.version;
    if (a.flavor != b.flavor) return a.flavor < b.flavor;
    return a.dir < b.dir;
}

// Reads the manifest of the bundle directory `dir`. The manifest's name/version/flavor win over the directory
// name's; the directory name fills what the manifest leaves out. nullopt, with `why` set, when the bundle cannot
// be described at all (no readable manifest, or neither source names it).
std::optional<BundleCandidate> read_candidate(const fs::path& dir, std::string& why) {
    std::ifstream manifest_file(extended_path(dir / kManifestFile), std::ios::binary);
    if (!manifest_file) {
        why = std::string("missing ") + kManifestFile;
        return std::nullopt;
    }
    std::ostringstream text;
    text << manifest_file.rdbuf();

    json::JsonValue manifest;
    try {
        manifest = json::parse(text.str());
    } catch (const json::JsonParseError& e) {
        why = std::string("malformed ") + kManifestFile + ": " + e.what();
        return std::nullopt;
    }
    if (manifest.type() != json::JsonType::Object) {
        why = std::string(kManifestFile) + " is not a JSON object";
        return std::nullopt;
    }

    BundleCandidate candidate;
    candidate.dir = dir.string();
    candidate.name = string_field(manifest, "name");
    candidate.version = string_field(manifest, "version");
    candidate.flavor = string_field(manifest, "flavor");
    if (const std::optional<BundleDirName> from_dir = parse_bundle_dirname(leaf_name(dir))) {
        if (candidate.name.empty()) candidate.name = from_dir->name;
        if (candidate.version.empty()) candidate.version = from_dir->version;
        if (candidate.flavor.empty()) candidate.flavor = from_dir->flavor;
    }
    if (candidate.name.empty() || candidate.flavor.empty()) {
        why = std::string(kManifestFile) + " names no library or flavor, and the directory name is not "
              "<name>-<version>+<flavor>.natpylib";
        return std::nullopt;
    }
    candidate.distribution = string_field(manifest, "distribution");
    candidate.compiler_version = string_field(manifest, "natpy_compiler_version");

    if (const json::JsonValue* dependencies = manifest.find("dependencies")) {
        for (const json::JsonValue& entry : dependencies->as_array()) {
            BundleDependency dependency;
            dependency.name = string_field(entry, "name");
            dependency.version = string_field(entry, "version");
            if (!dependency.name.empty()) candidate.dependencies.push_back(std::move(dependency));
        }
    }
    if (const json::JsonValue* targets = manifest.find("targets")) {
        for (const json::JsonValue& entry : targets->as_array()) {
            const std::string platform = string_field(entry, "platform");
            if (!platform.empty() &&
                std::find(candidate.targets.begin(), candidate.targets.end(), platform) == candidate.targets.end()) {
                candidate.targets.push_back(platform);
            }
        }
    }
    return candidate;
}

// The flavor `name` is wanted in: its own `--lib-flavor <name>=<id>`, else the global `--lib-flavor <id>`, else the
// build's. A later entry of the same scope wins.
std::string wanted_flavor(const SearchRequest& request, const std::string& name) {
    const cli::LibFlavor* named = nullptr;
    const cli::LibFlavor* global = nullptr;
    for (const cli::LibFlavor& entry : request.lib_flavors) {
        if (entry.lib == name) {
            named = &entry;
        } else if (entry.lib.empty()) {
            global = &entry;
        }
    }
    if (named != nullptr) return named->flavor;
    if (global != nullptr) return global->flavor;
    return request.build_flavor;
}

std::string absolute_key(const std::string& dir) {
    std::error_code ec;
    const fs::path absolute = fs::absolute(fs::path(dir), ec);
    return (ec ? fs::path(dir) : absolute).lexically_normal().string();
}

// The distinct flavors of `candidates`, sorted, for a "not found (available: ...)" message.
std::string available_flavors(const std::vector<const BundleCandidate*>& candidates) {
    std::set<std::string> flavors;
    for (const BundleCandidate* candidate : candidates) flavors.insert(candidate->flavor);
    return flavors.empty() ? std::string("none") : join(std::vector<std::string>(flavors.begin(), flavors.end()), ", ");
}

// The distinct parent directories of `candidates`, in first-seen order.
std::vector<std::string> parent_dirs(const std::vector<const BundleCandidate*>& candidates) {
    std::vector<std::string> dirs;
    for (const BundleCandidate* candidate : candidates) {
        const std::string parent = fs::path(candidate->dir).parent_path().string();
        if (std::find(dirs.begin(), dirs.end(), parent) == dirs.end()) dirs.push_back(parent);
    }
    return dirs;
}

// One place the implicit stdlib can come from (see the precedence in bundle_search.h).
struct StdlibSource {
    std::vector<BundleCandidate> candidates;  // the stdlib bundles of this source, sorted
    bool pinned = false;                      // searched or virtual-environment: its version must be the compiler's
};

}  // namespace

std::vector<BundleCandidate> scan_bundle_dir(const std::string& dir, DiagnosticSink& diagnostics) {
    std::vector<BundleCandidate> found;
    if (dir.empty()) return found;
    std::error_code ec;
    fs::directory_iterator it(extended_path(fs::path(dir)), ec);
    if (ec) return found;
    for (const fs::directory_entry& entry : it) {
        std::error_code entry_ec;
        if (!entry.is_directory(entry_ec) || entry_ec) continue;
        const std::string leaf = entry.path().filename().string();
        constexpr std::string_view suffix = ".natpylib";
        if (leaf.size() <= suffix.size() || leaf.compare(leaf.size() - suffix.size(), suffix.size(), suffix) != 0) {
            continue;
        }
        const fs::path bundle_dir = fs::path(dir) / leaf;
        std::string why;
        std::optional<BundleCandidate> candidate = read_candidate(bundle_dir, why);
        if (!candidate.has_value()) {
            diagnostics.emplace_back(Severity::Warning, Stage::Resolve,
                                     "skipping library bundle '" + bundle_dir.string() + "': " + why);
            continue;
        }
        found.push_back(std::move(*candidate));
    }
    std::sort(found.begin(), found.end(), candidate_less);
    return found;
}

std::optional<std::vector<BundleCandidate>> topo_order(std::vector<BundleCandidate> bundles, std::string* error) {
    const std::size_t count = bundles.size();

    // The position of each bundle in the (name, version, flavor, dir) order: the tie-break among bundles that are
    // ready at the same time.
    std::vector<std::size_t> by_rank(count);
    for (std::size_t i = 0; i < count; ++i) by_rank[i] = i;
    std::stable_sort(by_rank.begin(), by_rank.end(),
                     [&](std::size_t a, std::size_t b) { return candidate_less(bundles[a], bundles[b]); });
    std::vector<std::size_t> rank(count);
    for (std::size_t r = 0; r < count; ++r) rank[by_rank[r]] = r;

    std::map<std::string, std::vector<std::size_t>> by_name;
    for (std::size_t i = 0; i < count; ++i) by_name[bundles[i].name].push_back(i);

    // dependencies[i]: the bundles i depends on; dependents[j]: the bundles that depend on j. A dependency outside
    // `bundles` is ignored.
    std::vector<std::set<std::size_t>> dependencies(count), dependents(count);
    for (std::size_t i = 0; i < count; ++i) {
        for (const BundleDependency& dependency : bundles[i].dependencies) {
            const auto found = by_name.find(dependency.name);
            if (found == by_name.end()) continue;
            for (const std::size_t j : found->second) {
                dependencies[i].insert(j);
                dependents[j].insert(i);
            }
        }
    }

    // Kahn's algorithm from the bundles nothing depends on, smallest rank first.
    std::vector<std::size_t> waiting(count);
    std::set<std::size_t> ready;  // ranks
    for (std::size_t i = 0; i < count; ++i) {
        waiting[i] = dependents[i].size();
        if (waiting[i] == 0) ready.insert(rank[i]);
    }
    std::vector<BundleCandidate> ordered;
    ordered.reserve(count);
    std::vector<char> emitted(count, 0);
    while (!ready.empty()) {
        const std::size_t node = by_rank[*ready.begin()];
        ready.erase(ready.begin());
        emitted[node] = 1;
        ordered.push_back(bundles[node]);
        for (const std::size_t dependency : dependencies[node]) {
            if (--waiting[dependency] == 0) ready.insert(rank[dependency]);
        }
    }
    if (ordered.size() == count) return ordered;

    // What is left holds a cycle (and the bundles only the cycle's members depend on). A depth-first walk over the
    // dependency edges of the unemitted bundles finds one, starting from the smallest name.
    if (error != nullptr) {
        std::vector<char> color(count, 0);  // 0 = unvisited, 1 = on the stack, 2 = done
        std::vector<std::size_t> stack;
        std::vector<std::size_t> cycle;
        std::function<bool(std::size_t)> visit = [&](std::size_t node) -> bool {
            color[node] = 1;
            stack.push_back(node);
            std::vector<std::size_t> next(dependencies[node].begin(), dependencies[node].end());
            std::sort(next.begin(), next.end(), [&](std::size_t a, std::size_t b) { return rank[a] < rank[b]; });
            for (const std::size_t dependency : next) {
                if (emitted[dependency] != 0) continue;
                if (color[dependency] == 1) {
                    const auto from = std::find(stack.begin(), stack.end(), dependency);
                    cycle.assign(from, stack.end());
                    cycle.push_back(dependency);
                    return true;
                }
                if (color[dependency] == 0 && visit(dependency)) return true;
            }
            stack.pop_back();
            color[node] = 2;
            return false;
        };
        for (const std::size_t node : by_rank) {
            if (emitted[node] == 0 && color[node] == 0 && visit(node)) break;
        }
        std::vector<std::string> names;
        for (const std::size_t node : cycle) names.push_back(bundles[node].name);
        *error = "library bundles depend on each other in a cycle: " + join(names, " -> ");
    }
    return std::nullopt;
}

SearchResult select_bundles(const SearchRequest& request) {
    SearchResult result;
    DiagnosticSink& diagnostics = result.diagnostics;
    const auto error = [&](std::string message) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, std::move(message));
    };
    const auto warn = [&](std::string message) {
        diagnostics.emplace_back(Severity::Warning, Stage::Resolve, std::move(message));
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
    std::vector<std::string> search_dirs;
    std::set<std::string> listed_dirs;
    for (const std::string& dir : request.search_dirs) {
        if (!dir.empty() && listed_dirs.insert(absolute_key(dir)).second) search_dirs.push_back(dir);
    }
    std::vector<BundleCandidate> pool;
    for (const std::string& dir : search_dirs) {
        for (BundleCandidate& candidate : scan_bundle_dir(dir, diagnostics)) pool.push_back(std::move(candidate));
    }

    // 3. One bundle per library name. The stdlib is selected separately below, and only when the build uses one:
    //    under --no-stdlib a stdlib sitting in a search directory is not registered either.
    std::map<std::string, std::vector<const BundleCandidate*>> groups;
    std::set<std::string> known_names = explicit_names;
    for (const BundleCandidate& candidate : pool) {
        known_names.insert(candidate.name);
        if (explicit_names.count(candidate.name) != 0 || candidate.name == request.stdlib_name) continue;
        groups[candidate.name].push_back(&candidate);
    }
    if (request.use_stdlib) known_names.insert(request.stdlib_name);

    std::vector<BundleCandidate> chosen;
    for (const auto& [name, candidates] : groups) {
        std::vector<std::string> versions;
        std::vector<std::string> version_labels;
        for (const BundleCandidate* candidate : candidates) {
            const bool seen = std::any_of(versions.begin(), versions.end(), [&](const std::string& version) {
                return same_version(version, candidate->version);
            });
            if (seen) continue;
            versions.push_back(candidate->version);
            version_labels.push_back(candidate->version + ": " + candidate->dir);
        }
        if (versions.size() > 1) {
            error("library '" + name + "' is installed in more than one version (" + join(version_labels, "; ") +
                  "): stale install; run `uv sync`");
            continue;
        }

        const std::string wanted = wanted_flavor(request, name);
        const BundleCandidate* pick = nullptr;
        for (const BundleCandidate* candidate : candidates) {
            if (candidate->flavor == wanted) {
                pick = candidate;
                break;
            }
        }
        if (pick == nullptr && request.interface_only) {
            // Every flavor carries the same interfaces and headers; the smallest id keeps the choice stable.
            for (const BundleCandidate* candidate : candidates) {
                if (pick == nullptr || candidate->flavor < pick->flavor) pick = candidate;
            }
        }
        if (pick == nullptr) {
            error("library '" + name + "' flavor '" + wanted + "' not found in " + join(parent_dirs(candidates), ", ") +
                  " (available: " + available_flavors(candidates) + "). Use --lib-flavor " + name +
                  "=<id>, or install that flavor (run `uv sync`).");
            continue;
        }
        chosen.push_back(*pick);
    }

    // 4. Every dependency a manifest names must be among the libraries of the build.
    const auto check_dependencies = [&](const BundleCandidate& bundle) {
        std::set<std::string> reported;
        for (const BundleDependency& dependency : bundle.dependencies) {
            if (known_names.count(dependency.name) != 0 || !reported.insert(dependency.name).second) continue;
            error("library '" + bundle.name + "' (" + bundle.dir + ") depends on '" + dependency.name + "'" +
                  (dependency.version.empty() ? std::string() : " " + dependency.version) +
                  ", which is neither among the --lib bundles nor in the searched directories" +
                  (request.target.empty() ? std::string() : " for target '" + request.target + "'") +
                  "; install it (run `uv sync`) or pass it with --lib");
        }
    };
    for (const BundleCandidate& bundle : explicit_bundles) check_dependencies(bundle);
    for (const BundleCandidate& bundle : chosen) check_dependencies(bundle);

    // 5. Dependents first: the order a static link needs.
    {
        std::string cycle;
        if (std::optional<std::vector<BundleCandidate>> ordered = topo_order(chosen, &cycle)) {
            chosen = std::move(*ordered);
        } else {
            error(cycle);
        }
    }

    // 6. The stdlib: the first source holding the wanted flavor, else (interface-only runs without an explicit
    //    --stdlib-flavor) the first source holding any.
    std::optional<BundleCandidate> stdlib;
    bool stdlib_pinned = false;
    if (request.use_stdlib) {
        std::vector<StdlibSource> sources;
        std::set<std::string> source_dirs = listed_dirs;  // a directory already searched is not a source of its own
        {
            StdlibSource searched;
            searched.pinned = true;
            for (const BundleCandidate& candidate : pool) {
                if (candidate.name == request.stdlib_name) searched.candidates.push_back(candidate);
            }
            sources.push_back(std::move(searched));
        }
        const auto add_source = [&](const std::string& dir, bool pinned) {
            if (dir.empty() || !source_dirs.insert(absolute_key(dir)).second) return;
            StdlibSource source;
            source.pinned = pinned;
            for (BundleCandidate& candidate : scan_bundle_dir(dir, diagnostics)) {
                if (candidate.name == request.stdlib_name) source.candidates.push_back(std::move(candidate));
            }
            sources.push_back(std::move(source));
        };
        add_source(request.venv_stdlib_dir, true);
        add_source(request.fixed_stdlib_dir, false);

        const std::string wanted = request.stdlib_flavor.empty() ? request.build_flavor : request.stdlib_flavor;
        const bool relaxed = request.interface_only && request.stdlib_flavor.empty();
        bool failed = false;
        const BundleCandidate* pick = nullptr;
        const StdlibSource* picked_from = nullptr;

        for (const StdlibSource& source : sources) {
            if (source.candidates.empty()) continue;
            // Two builds of the stdlib in one source cannot both be right: a stale install, or two bundles of one
            // flavor in the fixed directory.
            std::vector<std::string> versions;
            for (const BundleCandidate& candidate : source.candidates) {
                const bool seen = std::any_of(versions.begin(), versions.end(), [&](const std::string& version) {
                    return same_version(version, candidate.version);
                });
                if (!seen) versions.push_back(candidate.version);
            }
            if (versions.size() > 1 && source.pinned) {
                std::vector<std::string> labels;
                for (const BundleCandidate& candidate : source.candidates) {
                    labels.push_back(candidate.version + ": " + candidate.dir);
                }
                error("the stdlib '" + request.stdlib_name + "' is installed in more than one version (" +
                      join(labels, "; ") + "): stale install; run `uv sync`");
                failed = true;
                break;
            }
            const BundleCandidate* exact = nullptr;
            for (const BundleCandidate& candidate : source.candidates) {
                if (candidate.flavor != wanted) continue;
                if (exact != nullptr && !source.pinned) {
                    error("ambiguous stdlib flavor '" + wanted + "' in " +
                          fs::path(candidate.dir).parent_path().string() + ": " + exact->dir + " and " +
                          candidate.dir);
                    failed = true;
                    break;
                }
                if (exact == nullptr) exact = &candidate;
            }
            if (failed) break;
            if (exact != nullptr) {
                pick = exact;
                picked_from = &source;
                break;
            }
        }
        if (!failed && pick == nullptr && relaxed) {
            for (const StdlibSource& source : sources) {
                if (source.candidates.empty()) continue;
                // Every flavor carries the same interfaces and headers; the smallest id keeps the choice stable.
                for (const BundleCandidate& candidate : source.candidates) {
                    if (pick == nullptr || candidate.flavor < pick->flavor) pick = &candidate;
                }
                picked_from = &source;
                break;
            }
        }
        if (!failed && pick == nullptr) {
            std::vector<std::string> looked_in;
            for (const std::string& dir : search_dirs) looked_in.push_back(dir);
            if (!request.venv_stdlib_dir.empty()) looked_in.push_back(request.venv_stdlib_dir);
            if (!request.fixed_stdlib_dir.empty()) looked_in.push_back(request.fixed_stdlib_dir);

            std::vector<const BundleCandidate*> all;
            for (const StdlibSource& source : sources) {
                for (const BundleCandidate& candidate : source.candidates) all.push_back(&candidate);
            }
            if (all.empty()) {
                error("no stdlib bundles found (looked in: " + join(looked_in, ", ") +
                      "); build the stdlib bundle or pass --no-stdlib --lib <bundle>");
            } else {
                // One "<dir> (available: ...)" per directory that holds a stdlib bundle.
                std::vector<std::string> places;
                for (const std::string& dir : parent_dirs(all)) {
                    std::vector<const BundleCandidate*> here;
                    for (const BundleCandidate* candidate : all) {
                        if (fs::path(candidate->dir).parent_path().string() == dir) here.push_back(candidate);
                    }
                    places.push_back(dir + " (available: " + available_flavors(here) + ")");
                }
                error("stdlib flavor '" + wanted + "' not found in " + join(places, ", ") +
                      ". Use --stdlib-flavor <id> or --no-stdlib --lib <bundle>.");
            }
            failed = true;
        }
        if (!failed && pick != nullptr) {
            stdlib = *pick;
            stdlib_pinned = picked_from->pinned;
        }
    }

    // 7. The version a searched or virtual-environment stdlib must have, and the warning for any other bundle.
    if (stdlib.has_value() && stdlib_pinned && !request.compiler_version.empty()) {
        const bool version_matches = same_version(stdlib->version, request.compiler_version);
        const bool built_by_matches =
            stdlib->compiler_version.empty() || same_version(stdlib->compiler_version, request.compiler_version);
        if (!version_matches || !built_by_matches) {
            const std::string found = !version_matches ? "is version " + stdlib->version
                                                       : "was built by natpy " + stdlib->compiler_version;
            error("the stdlib bundle " + stdlib->dir + " " + found + ", but this natpy is " +
                  request.compiler_version + ": align the `natpy` and `natpy-stdlib` pins");
        }
    }
    if (!request.compiler_version.empty()) {
        const auto warn_on_mismatch = [&](const BundleCandidate& bundle) {
            if (bundle.compiler_version.empty() || same_version(bundle.compiler_version, request.compiler_version)) {
                return;
            }
            warn("library '" + bundle.name + "' (" + bundle.dir + ") was built by natpy " + bundle.compiler_version +
                 ", this is natpy " + request.compiler_version +
                 "; building anyway, since the interface format and the ABI epoch match");
        };
        for (const BundleCandidate& bundle : explicit_bundles) warn_on_mismatch(bundle);
        for (const BundleCandidate& bundle : chosen) warn_on_mismatch(bundle);
        if (stdlib.has_value() && !stdlib_pinned) warn_on_mismatch(*stdlib);
    }

    for (const BundleCandidate& bundle : chosen) result.lib_dirs.push_back(bundle.dir);
    result.searched = std::move(chosen);
    if (stdlib.has_value()) result.lib_dirs.push_back(stdlib->dir);
    result.stdlib = std::move(stdlib);
    return result;
}

}  // namespace natpy::driver
