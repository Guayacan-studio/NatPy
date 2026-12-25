// bundle_merge.cpp -- see bundle_merge.h.
#include "bundle_merge.h"

#include <filesystem>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "bundle_files.h"
#include "bundle_manifest.h"
#include "incremental.h"
#include "log.h"
#include "pch_freshness.h"

namespace natpy::driver {

namespace fs = std::filesystem;

namespace {

// Every regular file under `root`, by its path relative to it.
std::map<std::string, fs::path> tree_files(const fs::path& root) {
    std::map<std::string, fs::path> files;
    for (auto& [relative, path] : pch_detail::sorted_files(extended_path(root))) files.emplace(relative, path);
    return files;
}

// Copies every file under `from` into `to`; one that is already there must have the same content.
void copy_tree_union(const fs::path& from, const fs::path& to) {
    for (const auto& [relative, path] : tree_files(from)) {
        const fs::path target = to / relative;
        if (!path_exists(target)) {
            place(path, target);
        } else if (incremental::hash_file(target) != incremental::hash_file(path)) {
            throw BundleError("conflicting content for '" + relative + "' across inputs");
        }
    }
}

// What the inputs of a merge must agree on, each with how a message calls it: they are one producer build that differs
// in --target and the backend only (library-bundles.md §5.4a).
std::vector<std::pair<std::string, std::string>> producer_identity(const BundleManifest& manifest,
                                                                   const fs::path& dir) {
    // The same dependencies listed in another order are the same dependencies.
    std::set<std::string> dependencies;
    for (const BundleDependency& dependency : manifest.dependencies) {
        dependencies.insert(dependency.name + " " + dependency.version +
                            (dependency.headers.empty() ? "" : "#" + dependency.headers));
    }
    std::string dependency_text;
    for (const std::string& dependency : dependencies) {
        dependency_text += (dependency_text.empty() ? "" : ", ") + dependency;
    }
    return {{"library", manifest.name},
            {"version", manifest.version},
            {"flavor", manifest.flavor},
            {"compat properties", compat_to_json(manifest.compat)},
            {"abi_epoch", std::to_string(manifest.abi_epoch)},
            {"distribution", manifest.distribution},
            {"headers", manifest.headers_fingerprint},
            {"dependencies", dependency_text},
            {"content of interfaces/", incremental::hash_tree(extended_path(dir / "interfaces")).value_or("none")},
            {"content of include/", incremental::hash_tree(extended_path(dir / "include")).value_or("none")}};
}

BundleManifest input_manifest(const std::string& input) {
    std::string why;
    std::optional<BundleManifest> manifest = read_bundle_manifest(input, why);
    if (!manifest.has_value()) throw BundleError("'" + input + "': " + why);
    return std::move(*manifest);
}

void merge_bundles(const cli::Config& config) {
    const std::vector<std::string>& inputs = config.inputs;
    BundleManifest merged = input_manifest(inputs.front());
    const auto expected = producer_identity(merged, inputs.front());
    std::vector<BundleSlot> slots;
    std::set<std::pair<std::string, std::string>> seen;
    for (const std::string& input : inputs) {
        const BundleManifest manifest = input_manifest(input);
        const auto identity = producer_identity(manifest, input);
        for (std::size_t i = 0; i < identity.size(); ++i) {
            if (identity[i] == expected[i]) continue;
            throw BundleError("'" + input + "' and '" + inputs.front() + "' differ in their " + identity[i].first +
                              " ('" + identity[i].second + "' and '" + expected[i].second +
                              "') -- inputs must be the same producer build, differing only in --target and the "
                              "backend; bundles of different flavors are separate bundles");
        }
        merged.embeds_source = merged.embeds_source || manifest.embeds_source;
        // Each slot keeps the link list and the export flags of the bundle it came from.
        for (const BundleSlot& slot : manifest.slots) {
            if (seen.emplace(slot.platform, slot.backend).second) slots.push_back(slot);
        }
    }
    merged.slots = std::move(slots);

    // `-o` is the parent directory, as for `--emit library`: the merged bundle keeps the canonical name.
    const fs::path out =
        fs::path(config.output) / (merged.name + "-" + merged.version + "+" + merged.flavor + ".natpylib");
    for (const std::string& input : inputs) {
        for (const char* part : {"interfaces", "include", "lib", "src"}) {
            copy_tree_union(fs::path(input) / part, out / part);
        }
    }
    write(out / kBundleManifestFile, manifest_text(merged));
    verbose_log(config, "--bundle-merge: merged " + std::to_string(inputs.size()) + " bundle(s) -> " + out.string() +
                            " (" + std::to_string(merged.slots.size()) + " target(s))");
}

}  // namespace

RunResult run_bundle_merge(const cli::Config& config) {
    RunResult result;
    const auto fail = [&](const std::string& message, int exit_code) {
        result.diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Internal, message);
        result.exit_code = exit_code;
        return result;
    };
    if (config.output.empty()) return fail("--bundle-merge requires -o <directory> for the merged bundle", 2);
    if (config.inputs.empty()) return fail("--bundle-merge requires at least one input bundle directory", 2);
    try {
        merge_bundles(config);
    } catch (const BundleError& error) {
        return fail(std::string("--bundle-merge: ") + error.what(), 1);
    }
    return result;
}

}  // namespace natpy::driver
