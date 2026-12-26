// incremental.cpp -- see incremental.h.
#include "incremental.h"

#include <algorithm>
#include <exception>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <system_error>
#include <utility>

#include "../frontend/json.h"
#include "atomic_file.h"
#include "json_member.h"
#include "long_path.h"
#include "pch_freshness.h"

namespace natpy::driver::incremental {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

namespace {

constexpr const char* kStateFile = "state.json";

// The state document of `out_dir` when it is one of this format version.
std::optional<json::JsonValue> read_state(const std::string& out_dir) {
    std::ifstream in(extended_path(state_dir(out_dir) / kStateFile), std::ios::binary);
    std::ostringstream text;
    text << in.rdbuf();
    try {
        json::JsonValue root = json::parse(text.str());
        if (member(root, "format").as_int() == kStateFormatVersion) return root;
    } catch (const json::JsonParseError&) {
        // No state was written here, or it is damaged: this build records a new one.
    }
    return std::nullopt;
}

void write_string_array(std::ostringstream& text, const std::vector<std::string>& items) {
    text << "[";
    for (std::size_t i = 0; i < items.size(); ++i) text << (i == 0 ? "" : ", ") << json::json_quote(items[i]);
    text << "]";
}

}  // namespace

fs::path state_dir(const std::string& out_dir) { return fs::path(out_dir) / "natpy-state"; }

fs::path interface_path(const std::string& out_dir, const std::string& dotted_name) {
    return state_dir(out_dir) / "iface" / (dotted_name + ".ntpi");
}

BuildState load_state(const std::string& out_dir, const std::string& config_key) {
    BuildState state;
    state.config_key = config_key;
    const std::optional<json::JsonValue> document = read_state(out_dir);
    if (!document.has_value() || string_member(*document, "config_key") != config_key) return state;
    state.files = string_list(*document, "files");
    state.redefined_methods = string_list(*document, "redefined_methods");
    for (const auto& [object, record] : member(*document, "tus").as_object()) {
        state.tus[object] = {string_member(record, "key"), string_member(record, "object_hash"),
                             string_list(record, "deps")};
    }
    for (const auto& [name, record] : member(*document, "modules").as_object()) {
        state.modules[name] = {string_member(record, "key"),
                               string_member(record, "fp_own"),
                               string_member(record, "header_hash"),
                               string_member(record, "source_hash"),
                               string_member(record, "ntpi_hash"),
                               string_list(record, "address_taken_methods"),
                               string_list(record, "address_taken_functions")};
    }
    for (const auto& [path, record] : member(*document, "outputs").as_object()) {
        state.outputs[path] = {string_member(record, "key"), string_member(record, "output_hash")};
    }
    return state;
}

std::vector<std::string> recorded_files(const std::string& out_dir) {
    const std::optional<json::JsonValue> document = read_state(out_dir);
    return document.has_value() ? string_list(*document, "files") : std::vector<std::string>{};
}

bool save_state(const std::string& out_dir, const BuildState& state) {
    std::ostringstream text;
    text << "{\n  \"format\": " << kStateFormatVersion << ",\n  \"config_key\": " << json::json_quote(state.config_key)
         << ",\n  \"redefined_methods\": ";
    write_string_array(text, state.redefined_methods);
    text << ",\n  \"tus\": {";
    bool first = true;
    for (const auto& [object, tu] : state.tus) {
        text << (first ? "\n" : ",\n") << "    " << json::json_quote(object) << ": {\"key\": " << json::json_quote(tu.key)
             << ", \"object_hash\": " << json::json_quote(tu.object_hash) << ", \"deps\": ";
        write_string_array(text, tu.deps);
        text << "}";
        first = false;
    }
    text << (first ? "" : "\n  ") << "},\n  \"outputs\": {";
    first = true;
    for (const auto& [path, out] : state.outputs) {
        text << (first ? "\n" : ",\n") << "    " << json::json_quote(path) << ": {\"key\": " << json::json_quote(out.key)
             << ", \"output_hash\": " << json::json_quote(out.output_hash) << "}";
        first = false;
    }
    text << (first ? "" : "\n  ") << "},\n  \"modules\": {";
    first = true;
    for (const auto& [name, module] : state.modules) {
        text << (first ? "\n" : ",\n") << "    " << json::json_quote(name) << ": {\"key\": " << json::json_quote(module.key)
             << ", \"fp_own\": " << json::json_quote(module.fp_own)
             << ", \"header_hash\": " << json::json_quote(module.header_hash)
             << ", \"source_hash\": " << json::json_quote(module.source_hash)
             << ", \"ntpi_hash\": " << json::json_quote(module.ntpi_hash) << ", \"address_taken_methods\": ";
        write_string_array(text, module.address_taken_methods);
        text << ", \"address_taken_functions\": ";
        write_string_array(text, module.address_taken_functions);
        text << "}";
        first = false;
    }
    text << (first ? "" : "\n  ") << "},\n  \"files\": ";
    write_string_array(text, state.files);
    text << "\n}\n";

    return write_atomically(state_dir(out_dir) / kStateFile, text.str());
}

std::optional<std::string> hash_file(const fs::path& path) {
    ContentHash hash;
    if (!hash.field_file(path)) return std::nullopt;
    return hash.hex();
}

std::optional<std::string> hash_tree(const fs::path& root) {
    std::error_code ec;
    if (!fs::is_directory(root, ec)) return std::nullopt;
    ContentHash hash;
    pch_detail::append_tree(hash, "", root);
    return hash.hex();
}

std::optional<std::string> FileHashes::get(const std::string& path) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = hashes_.find(path);
        if (it != hashes_.end()) return it->second;
    }
    std::optional<std::string> hash = hash_file(path);
    std::lock_guard<std::mutex> lock(mutex_);
    return hashes_.emplace(path, std::move(hash)).first->second;
}

std::vector<std::string> parse_make_depfile(std::string_view text) {
    std::vector<std::string> deps;
    // The prerequisites follow the first unescaped `:` that ends the target (a drive letter's `C:` is followed by a
    // path separator, never by whitespace or the end of the line).
    std::size_t start = std::string_view::npos;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == ':' && (i + 1 == text.size() || text[i + 1] == ' ' || text[i + 1] == '\t' ||
                               text[i + 1] == '\n' || text[i + 1] == '\r')) {
            start = i + 1;
            break;
        }
    }
    if (start == std::string_view::npos) return deps;
    std::string current;
    auto flush = [&] {
        if (!current.empty()) deps.push_back(std::move(current));
        current.clear();
    };
    for (std::size_t i = start; i < text.size(); ++i) {
        const char c = text[i];
        if (c == '\\' && i + 1 < text.size()) {
            const char next = text[i + 1];
            if (next == '\n' || next == '\r') {  // line continuation
                flush();
                ++i;
                if (next == '\r' && i + 1 < text.size() && text[i + 1] == '\n') ++i;
                continue;
            }
            if (next == ' ' || next == '#') {
                current += next;
                ++i;
                continue;
            }
            current += c;
        } else if (c == '$' && i + 1 < text.size() && text[i + 1] == '$') {
            current += '$';
            ++i;
        } else if (c == ' ' || c == '\t' || c == '\r') {
            flush();
        } else if (c == '\n') {
            flush();
            // A further rule (a phony `header:` target from -MP) ends the first rule's prerequisites.
            break;
        } else {
            current += c;
        }
    }
    flush();
    return deps;
}

std::vector<std::string> parse_msvc_source_dependencies(std::string_view text) {
    std::vector<std::string> deps;
    json::JsonValue root;
    try {
        root = json::parse(std::string(text));
    } catch (const json::JsonParseError&) {
        return deps;
    }
    const json::JsonValue& data = member(root, "Data");
    deps.push_back(string_member(data, "Source"));
    for (std::string& include : string_list(data, "Includes")) deps.push_back(std::move(include));
    deps.push_back(string_member(data, "PCH"));
    deps.erase(std::remove(deps.begin(), deps.end(), std::string()), deps.end());
    return deps;
}

std::optional<std::string> work_key(const std::vector<std::string>& parts, const std::vector<std::string>& inputs,
                                    FileHashes& hashes) {
    ContentHash hash;
    hash.field("parts");
    for (const std::string& part : parts) hash.field(part);
    hash.field("inputs");
    for (const std::string& input : inputs) {
        std::optional<std::string> content = hashes.get(input);
        if (!content.has_value()) return std::nullopt;
        hash.field(input);
        hash.field(*content);
    }
    return hash.hex();
}

std::vector<std::string> link_inputs(const std::vector<std::string>& argv) {
    std::vector<std::string> inputs;
    std::vector<std::string> search_dirs;
    std::vector<std::vector<std::string>> libraries;  // the file names each one may have in a search directory
    // `name` in `dir` when that is a regular file. A token no path can spell (a narrow string that is not UTF-8 throws
    // when Windows converts it to UTF-16) names none.
    auto existing_file = [](const std::string& dir, const std::string& name) -> std::optional<std::string> {
        try {
            const fs::path path = fs::path(dir) / name;
            std::error_code ec;
            if (fs::is_regular_file(extended_path(path), ec)) return path.string();
        } catch (const std::exception&) {
        }
        return std::nullopt;
    };
    for (std::size_t i = 0; i < argv.size(); ++i) {
        const std::string& token = argv[i];
        // The rest of a token that begins with `flag`, or the next token when it is `flag` alone.
        std::string value;
        auto takes = [&](std::string_view flag) {
            if (token.rfind(flag, 0) != 0) return false;
            value = token.size() > flag.size() ? token.substr(flag.size()) : i + 1 < argv.size() ? argv[++i] : "";
            return true;
        };
        // What `-o` names is written, never read: counting it would put the previous link's result into the key.
        if (token == "-o") {
            ++i;
        } else if (existing_file("", token).has_value()) {
            inputs.push_back(token);
        } else if (takes("/LIBPATH:") || takes("-LIBPATH:") || takes("-L")) {
            search_dirs.push_back(value);
        } else if (takes("-l") && value.starts_with(':')) {
            libraries.push_back({value.substr(1)});
        } else if (!value.empty()) {
            // `<name>.lib` is what the MSVC-ABI Clang driver (clang-cl) looks for.
            const std::string unix_name = "lib" + value;
            libraries.push_back(
                {unix_name + ".tbd", unix_name + ".dylib", unix_name + ".so", unix_name + ".a", value + ".lib"});
        } else if (token.ends_with(".lib")) {
            libraries.push_back({token});
        }
    }
    for (const std::vector<std::string>& names : libraries) {
        for (const std::string& dir : search_dirs) {
            const std::size_t before = inputs.size();
            for (const std::string& name : names) {
                if (std::optional<std::string> found = existing_file(dir, name)) inputs.push_back(std::move(*found));
            }
            if (inputs.size() != before) break;  // the linker stops at the first directory holding the library
        }
    }
    return inputs;
}

}  // namespace natpy::driver::incremental
