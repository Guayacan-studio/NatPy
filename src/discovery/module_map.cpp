#include "module_map.h"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <tuple>

namespace natpy::discovery {

namespace fs = std::filesystem;

// FNV-1a constants
static constexpr uint64_t FNV_OFFSET_BASIS = 14695981039346656037ULL;
static constexpr uint64_t FNV_PRIME = 1099511628211ULL;

uint64_t fnv1a_hash(const std::string& bytes) {
    uint64_t hash = FNV_OFFSET_BASIS;
    for (unsigned char byte : bytes) {
        hash ^= byte;
        hash *= FNV_PRIME;
    }
    return hash;
}

uint64_t hash_file_contents(const std::string& path) {
    std::ifstream file(path, std::ios::binary);
    if (!file.is_open()) {
        throw std::runtime_error("Cannot open file: " + path);
    }

    std::string contents;
    file.seekg(0, std::ios::end);
    contents.reserve(file.tellg());
    file.seekg(0, std::ios::beg);
    contents.assign((std::istreambuf_iterator<char>(file)),
                    std::istreambuf_iterator<char>());

    return fnv1a_hash(contents);
}

std::string dotted_name_to_path(const std::string& dotted_name, const std::string& source_root) {
    fs::path result(source_root);

    // Split dotted name by '.' and append each component
    std::istringstream iss(dotted_name);
    std::string component;
    while (std::getline(iss, component, '.')) {
        result /= component;
    }

    result += ".py";
    return result.string();
}

std::string path_to_dotted_name(const std::string& file_path, const std::string& source_root) {
    fs::path abs_file = fs::absolute(file_path);
    fs::path abs_root = fs::absolute(source_root);

    // Try to compute relative path
    try {
        fs::path rel = fs::relative(abs_file, abs_root);
        std::string rel_str = rel.string();

        // Check if the path tries to escape the root (contains ..)
        if (rel_str.find("..") != std::string::npos) {
            return "";
        }

        // Remove .py extension if present
        if (rel_str.size() >= 3 && rel_str.substr(rel_str.size() - 3) == ".py") {
            rel_str = rel_str.substr(0, rel_str.size() - 3);
        } else {
            return "";
        }

        // Replace path separators with dots
        std::string dotted;
        for (char c : rel_str) {
            if (c == '/' || c == '\\') {
                dotted += '.';
            } else {
                dotted += c;
            }
        }

        // A package's `__init__.py` is the package itself; one directly in the root has no package to name.
        const std::string init = ".__init__";
        if (dotted.size() > init.size() && dotted.compare(dotted.size() - init.size(), init.size(), init) == 0) {
            dotted.resize(dotted.size() - init.size());
        }

        return dotted;
    } catch (...) {
        return "";
    }
}

// Path relative to matched_root for diagnostics/#line (stable across
// checkouts, unlike an absolute path); falls back to abs_file when no root
// matched (e.g. an ad-hoc single-file input outside any source root).
std::string relative_display_path(const fs::path& abs_file, const std::string& matched_root) {
    if (matched_root.empty()) return abs_file.string();
    std::error_code ec;
    fs::path rel = fs::relative(abs_file, fs::path(matched_root), ec);
    return ec ? abs_file.string() : rel.string();
}

namespace {

// Which file a dotted name means when several have it, as `sys.path` decides: the earliest root, then a package over a
// module. The path only makes the order total, so the walk order of a directory never matters.
struct Candidate {
    std::size_t root = 0;
    bool is_module = false;  // false for a package's `__init__.py`
    std::string file_path;
    std::string display_root;  // empty: shown by absolute path

    bool operator<(const Candidate& other) const {
        return std::tie(root, is_module, file_path) < std::tie(other.root, other.is_module, other.file_path);
    }
};

}  // namespace

std::map<std::string, ModuleEntry> discover_modules(
    const std::vector<std::string>& source_roots,
    const std::vector<std::string>& explicit_inputs) {
    std::map<std::string, Candidate> chosen;
    auto add = [&](const fs::path& abs_file, const std::string& root_path, std::size_t root, bool absolute_display = false) {
        const std::string dotted_name = path_to_dotted_name(abs_file.string(), root_path);
        if (dotted_name.empty()) return false;
        Candidate candidate{root, abs_file.filename() != "__init__.py", abs_file.string(),
                            absolute_display ? std::string() : root_path};
        auto [it, inserted] = chosen.emplace(dotted_name, candidate);
        if (!inserted && candidate < it->second) it->second = std::move(candidate);
        return true;
    };
    // A file belongs to the first source root that contains it, else to `fallback_root`: the directory it was found
    // through, which ranks after every source root, in input order.
    auto add_file = [&](const fs::path& file, const fs::path& fallback_root, std::size_t input, bool lone_file) {
        const fs::path abs_file = fs::absolute(file);
        for (std::size_t r = 0; r < source_roots.size(); ++r) {
            if (add(abs_file, fs::absolute(source_roots[r]).string(), r)) return;
        }
        add(abs_file, fs::absolute(fallback_root).string(), source_roots.size() + input, lone_file);
    };

    for (std::size_t i = 0; i < explicit_inputs.size(); ++i) {
        const fs::path input_path(explicit_inputs[i]);
        if (fs::is_regular_file(input_path) && input_path.extension() == ".py") {
            add_file(input_path, fs::absolute(input_path).parent_path(), i, true);
        } else if (fs::is_directory(input_path)) {
            for (const auto& entry : fs::recursive_directory_iterator(input_path)) {
                if (fs::is_regular_file(entry) && entry.path().extension() == ".py") {
                    add_file(entry.path(), input_path, i, false);
                }
            }
        } else {
            // A dotted module name. One that no root has is left for S3 to report as unknown.
            for (std::size_t r = 0; r < source_roots.size(); ++r) {
                const std::string root = fs::absolute(source_roots[r]).string();
                const fs::path module = dotted_name_to_path(explicit_inputs[i], root);
                const fs::path package = fs::path(module).replace_extension() / "__init__.py";
                const bool is_package = fs::is_regular_file(package);
                if (!is_package && !fs::is_regular_file(module)) continue;
                add(is_package ? package : module, root, r);
                break;
            }
        }
    }

    std::map<std::string, ModuleEntry> result;
    for (const auto& [dotted_name, candidate] : chosen) {
        ModuleEntry entry;
        entry.dotted_name = dotted_name;
        entry.file_path = candidate.file_path;
        entry.display_path = relative_display_path(candidate.file_path, candidate.display_root);
        entry.src_hash = hash_file_contents(candidate.file_path);
        result.emplace(dotted_name, std::move(entry));
    }
    return result;
}

}  // namespace natpy::discovery
