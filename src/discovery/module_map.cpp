#include "module_map.h"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>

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

std::map<std::string, ModuleEntry> discover_modules(
    const std::vector<std::string>& source_roots,
    const std::vector<std::string>& explicit_inputs) {
    std::map<std::string, ModuleEntry> result;

    for (const auto& input : explicit_inputs) {
        fs::path input_path(input);
        bool is_regular_file = false;
        bool is_directory = false;

        // Check if input exists on disk
        if (fs::exists(input_path)) {
            is_regular_file = fs::is_regular_file(input_path);
            is_directory = fs::is_directory(input_path);
        }

        if (is_regular_file && input_path.extension() == ".py") {
            // Handle .py file
            fs::path abs_file = fs::absolute(input_path);
            std::string dotted_name;
            std::string matched_root;

            // Find which source_root (if any) contains this file
            for (const auto& root : source_roots) {
                fs::path abs_root = fs::absolute(root);
                try {
                    fs::path rel = fs::relative(abs_file, abs_root);
                    std::string rel_str = rel.string();

                    // Check if path doesn't escape root
                    if (rel_str.find("..") == std::string::npos) {
                        dotted_name = path_to_dotted_name(abs_file.string(), abs_root.string());
                        if (!dotted_name.empty()) {
                            matched_root = abs_root.string();
                            break;
                        }
                    }
                } catch (...) {
                    // continue to next root
                }
            }

            // If no source_root matched, use the file's parent directory as ad-hoc root
            if (dotted_name.empty()) {
                std::string parent = abs_file.parent_path().string();
                dotted_name = abs_file.stem().string();
            }

            if (!dotted_name.empty()) {
                ModuleEntry entry;
                entry.dotted_name = dotted_name;
                entry.file_path = abs_file.string();
                entry.display_path = relative_display_path(abs_file, matched_root);
                entry.src_hash = hash_file_contents(abs_file.string());
                result[dotted_name] = entry;
            }
        } else if (is_directory) {
            // Walk directory recursively for .py files
            for (const auto& entry : fs::recursive_directory_iterator(input_path)) {
                if (fs::is_regular_file(entry) && entry.path().extension() == ".py") {
                    fs::path abs_file = fs::absolute(entry.path());
                    std::string dotted_name;
                    std::string matched_root;

                    // Find which source_root (if any) contains this file
                    for (const auto& root : source_roots) {
                        fs::path abs_root = fs::absolute(root);
                        try {
                            fs::path rel = fs::relative(abs_file, abs_root);
                            std::string rel_str = rel.string();

                            // Check if path doesn't escape root
                            if (rel_str.find("..") == std::string::npos) {
                                dotted_name = path_to_dotted_name(abs_file.string(), abs_root.string());
                                if (!dotted_name.empty()) {
                                    matched_root = abs_root.string();
                                    break;
                                }
                            }
                        } catch (...) {
                            // continue to next root
                        }
                    }

                    // If no source_root matched, use the input directory as ad-hoc root
                    if (dotted_name.empty()) {
                        fs::path abs_input = fs::absolute(input_path);
                        matched_root = abs_input.string();
                        try {
                            fs::path rel = fs::relative(abs_file, abs_input);
                            std::string rel_str = rel.string();

                            // Remove .py extension
                            if (rel_str.size() >= 3 && rel_str.substr(rel_str.size() - 3) == ".py") {
                                rel_str = rel_str.substr(0, rel_str.size() - 3);
                            }

                            // Replace separators with dots
                            for (char& c : rel_str) {
                                if (c == '/' || c == '\\') {
                                    c = '.';
                                }
                            }

                            dotted_name = rel_str;
                        } catch (...) {
                            dotted_name = "";
                        }
                    }

                    if (!dotted_name.empty()) {
                        ModuleEntry mod_entry;
                        mod_entry.dotted_name = dotted_name;
                        mod_entry.file_path = abs_file.string();
                        mod_entry.display_path = relative_display_path(abs_file, matched_root);
                        mod_entry.src_hash = hash_file_contents(abs_file.string());
                        result[dotted_name] = mod_entry;
                    }
                }
            }
        } else {
            // Treat as dotted module name and resolve against source_roots
            for (const auto& root : source_roots) {
                fs::path resolved = fs::absolute(fs::path(dotted_name_to_path(input, root)));

                if (fs::exists(resolved) && fs::is_regular_file(resolved)) {
                    fs::path abs_file = fs::absolute(resolved);
                    std::string dotted_name = path_to_dotted_name(abs_file.string(), fs::absolute(root).string());

                    if (!dotted_name.empty()) {
                        ModuleEntry entry;
                        entry.dotted_name = dotted_name;
                        entry.file_path = abs_file.string();
                        entry.display_path = relative_display_path(abs_file, fs::absolute(root).string());
                        entry.src_hash = hash_file_contents(abs_file.string());
                        result[dotted_name] = entry;
                    }
                    break;  // Use first matching root
                }
            }
            // If no source_root had the module, skip silently (S3's job to report unknown)
        }
    }

    return result;
}

}  // namespace natpy::discovery
