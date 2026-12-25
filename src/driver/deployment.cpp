// deployment.cpp -- see deployment.h.
#include "deployment.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <regex>

#include "atomic_file.h"
#include "incremental.h"

namespace natpy::driver {

namespace fs = std::filesystem;

namespace {

// The content of a file, or of a framework, which is a directory; nullopt when there is nothing to read.
std::optional<std::string> content_hash(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(extended_path(path), ec) ? incremental::hash_tree(path) : incremental::hash_file(path);
}

}  // namespace

std::string framework_bundle_id(const cli::Config& config) {
    if (!config.lib_bundle_id.empty()) return config.lib_bundle_id;
    std::string name = config.lib_name;
    std::replace(name.begin(), name.end(), '_', '-');  // an identifier may not hold an underscore
    return "org.natpy." + name;
}

std::string framework_version(const std::string& version) {
    static const std::regex accepted(R"([0-9]+(\.[0-9]+){0,2})");
    return std::regex_match(version, accepted) ? version : std::string("1.0");
}

bool same_file_name(const std::string& a, const std::string& b) {
    return std::equal(a.begin(), a.end(), b.begin(), b.end(), [](char x, char y) {
        return std::tolower(static_cast<unsigned char>(x)) == std::tolower(static_cast<unsigned char>(y));
    });
}

std::optional<std::vector<DeployedFile>> runtime_deployment(const std::vector<LoadedLibraryBundle>& bundles,
                                                            const std::optional<std::set<std::string>>& linked,
                                                            const std::vector<std::string>& runtime_files,
                                                            std::string& error) {
    std::vector<std::pair<std::string, std::vector<std::string>>> files;
    for (const std::string& file : runtime_files) {
        files.push_back({fs::path(file).parent_path().string(), {fs::path(file).filename().string()}});
    }
    for (const LoadedLibraryBundle& bundle : bundles) {
        if (!bundle.links_into(linked)) continue;
        files.emplace_back(bundle.link_dir, bundle.slot.runtime);
        files.emplace_back(bundle.link_dir, bundle.slot.debug);
    }
    std::pair<std::string, std::string> collision;
    std::optional<std::vector<DeployedFile>> plan = plan_deployment(files, collision);
    if (!plan.has_value()) {
        error = "cannot deploy both '" + collision.first + "' and '" + collision.second +
                "' next to the output: they share a file name";
    }
    return plan;
}

std::string deploy_files(const std::vector<DeployedFile>& plan, const std::string& output, bool into_frameworks,
                         const std::vector<std::string>& previously_written, std::vector<std::string>& written) {
    const fs::path output_dir = fs::path(output).parent_path();
    for (const DeployedFile& file : plan) {
        const bool framework = into_frameworks && is_framework_name(file.name);
        if (!framework && same_file_name(file.name, fs::path(output).filename().string())) {
            return "cannot deploy '" + file.source + "': it has the output's own name";
        }
        const std::optional<std::string> source = content_hash(file.source);
        if (!source.has_value()) return "cannot read '" + file.source + "' to deploy it";

        const fs::path destination = (framework ? output_dir / "Frameworks" : output_dir) / file.name;
        std::error_code ec;
        const std::string recorded = fs::absolute(destination, ec).lexically_normal().string();
        const bool ours = std::find(previously_written.begin(), previously_written.end(), recorded) !=
                          previously_written.end();
        // Builds sharing an output directory deploy the same files at once, and a program may already run from the old
        // copy, so the destination is never seen half written. Windows refuses to replace a loaded library; one that
        // another build made identical meanwhile is placed all the same.
        const bool copied = content_hash(destination) != source && copy_whole(file.source, destination);
        if (!copied && content_hash(destination) != source) {
            return "failed to deploy '" + file.source + "' to '" + destination.string() +
                   "': it cannot be written (a running program may have it open)";
        }
        if (copied || ours) written.push_back(destination.string());
    }
    return {};
}

std::vector<std::string> shared_library_side_files(const std::string& dir, const SharedLibraryNames& names) {
    std::vector<std::string> found;
    std::error_code ec;
    // Only MSVC's linker, the one with a program database, writes an export file; elsewhere `<stem>.exp` is the user's.
    const std::string exports = names.debug.empty() ? "" : fs::path(names.dso).stem().string() + ".exp";
    for (const std::string& name : {names.link, names.debug, exports}) {
        const fs::path file = fs::path(dir) / name;
        if (name != names.dso && !name.empty() && fs::exists(extended_path(file), ec)) found.push_back(file.string());
    }
    return found;
}

}  // namespace natpy::driver
