// incremental.cpp -- see incremental.h.
#include "incremental.h"

#include <algorithm>
#include <exception>
#include <fstream>
#include <sstream>
#include <system_error>
#include <utility>

#include "../frontend/json.h"
#include "long_path.h"
#include "pch_freshness.h"

namespace natpy::driver::incremental {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

namespace {

constexpr const char* kStateFile = "state.json";

std::optional<std::string> read_file(const fs::path& path) {
    std::ifstream in(extended_path(path), std::ios::binary);
    if (!in) return std::nullopt;
    std::ostringstream text;
    text << in.rdbuf();
    if (in.bad()) return std::nullopt;
    return text.str();
}

std::string string_member(const json::JsonValue& object, const char* key) {
    const json::JsonValue* value = object.find(key);
    return value != nullptr && value->type() == json::JsonType::String ? value->as_string() : std::string();
}

std::vector<std::string> string_array(const json::JsonValue& object, const char* key) {
    std::vector<std::string> out;
    const json::JsonValue* value = object.find(key);
    if (value == nullptr || value->type() != json::JsonType::Array) return out;
    for (const json::JsonValue& item : value->as_array()) {
        if (item.type() == json::JsonType::String) out.push_back(item.as_string());
    }
    return out;
}

// The state document of `out_dir` when it is one of this format version.
std::optional<json::JsonValue> read_state(const std::string& out_dir) {
    std::optional<std::string> text = read_file(state_dir(out_dir) / kStateFile);
    if (!text.has_value()) return std::nullopt;
    json::JsonValue root;
    try {
        root = json::parse(*text);
    } catch (const json::JsonParseError&) {
        return std::nullopt;
    }
    const json::JsonValue* format = root.find("format");
    if (format == nullptr || format->type() != json::JsonType::Int || format->as_int() != kStateFormatVersion) {
        return std::nullopt;
    }
    return root;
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
    BuildState empty;
    empty.config_key = config_key;
    std::optional<json::JsonValue> document = read_state(out_dir);
    if (!document.has_value() || string_member(*document, "config_key") != config_key) return empty;
    const json::JsonValue& root = *document;
    BuildState state;
    state.config_key = config_key;
    state.files = string_array(root, "files");
    state.redefined_methods = string_array(root, "redefined_methods");
    if (const json::JsonValue* tus = root.find("tus"); tus != nullptr && tus->type() == json::JsonType::Object) {
        for (const auto& [object, record] : tus->as_object()) {
            TuRecord tu;
            tu.key = string_member(record, "key");
            tu.object_hash = string_member(record, "object_hash");
            tu.deps = string_array(record, "deps");
            if (!tu.key.empty() && !tu.object_hash.empty()) state.tus.emplace(object, std::move(tu));
        }
    }
    if (const json::JsonValue* modules = root.find("modules");
        modules != nullptr && modules->type() == json::JsonType::Object) {
        for (const auto& [name, record] : modules->as_object()) {
            ModuleRecord module;
            module.key = string_member(record, "key");
            module.fp_own = string_member(record, "fp_own");
            module.header_hash = string_member(record, "header_hash");
            module.source_hash = string_member(record, "source_hash");
            module.ntpi_hash = string_member(record, "ntpi_hash");
            module.address_taken_methods = string_array(record, "address_taken_methods");
            module.address_taken_functions = string_array(record, "address_taken_functions");
            if (!module.key.empty() && !module.fp_own.empty()) state.modules.emplace(name, std::move(module));
        }
    }
    if (const json::JsonValue* outputs = root.find("outputs");
        outputs != nullptr && outputs->type() == json::JsonType::Object) {
        for (const auto& [path, record] : outputs->as_object()) {
            OutputRecord out{string_member(record, "key"), string_member(record, "output_hash")};
            if (!out.key.empty() && !out.output_hash.empty()) state.outputs.emplace(path, std::move(out));
        }
    }
    return state;
}

std::vector<std::string> recorded_files(const std::string& out_dir) {
    std::optional<json::JsonValue> document = read_state(out_dir);
    return document.has_value() ? string_array(*document, "files") : std::vector<std::string>{};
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

    std::error_code ec;
    const fs::path dir = state_dir(out_dir);
    fs::create_directories(dir, ec);
    const fs::path target = dir / kStateFile;
    fs::path temp = target;
    temp += ".tmp";
    {
        std::ofstream out(extended_path(temp), std::ios::binary | std::ios::trunc);
        if (!out) return false;
        out << text.str();
        if (!out.flush()) return false;
    }
    fs::rename(temp, target, ec);
    if (ec) {
        fs::remove(temp, ec);
        return false;
    }
    return true;
}

std::optional<std::string> hash_file(const fs::path& path) {
    std::ifstream in(extended_path(path), std::ios::binary | std::ios::ate);
    if (!in) return std::nullopt;
    const std::streamoff size = static_cast<std::streamoff>(in.tellg());
    ContentHash hash;
    if (size < 0 || !in.seekg(0) || !hash.field_from(in, static_cast<std::uint64_t>(size))) return std::nullopt;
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

void FileHashes::forget(const std::string& path) {
    std::lock_guard<std::mutex> lock(mutex_);
    hashes_.erase(path);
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
    const json::JsonValue* data = root.find("Data");
    if (data == nullptr) return deps;
    if (const json::JsonValue* source = data->find("Source"); source != nullptr && source->type() == json::JsonType::String) {
        deps.push_back(source->as_string());
    }
    for (const char* list : {"Includes", "PCH"}) {
        const json::JsonValue* entries = data->find(list);
        if (entries == nullptr) continue;
        if (entries->type() == json::JsonType::String) {
            if (!entries->as_string().empty()) deps.push_back(entries->as_string());
            continue;
        }
        if (entries->type() != json::JsonType::Array) continue;
        for (const json::JsonValue& entry : entries->as_array()) {
            if (entry.type() == json::JsonType::String) deps.push_back(entry.as_string());
        }
    }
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

std::vector<std::string> link_inputs(const std::vector<std::string>& argv, const std::string& output) {
    std::vector<std::string> inputs;
    std::vector<std::string> search_dirs;
    std::vector<std::string> libraries;  // file names to find in `search_dirs`, each a list of alternatives joined by '|'
    auto starts_with = [](const std::string& text, std::string_view prefix) {
        return text.size() > prefix.size() && text.compare(0, prefix.size(), prefix) == 0;
    };
    // Whether `path` names a regular file; false for a token no path can spell (a narrow string that is not UTF-8
    // throws when Windows converts it to UTF-16).
    auto is_file = [](const std::string& path) {
        try {
            std::error_code ec;
            return fs::is_regular_file(extended_path(fs::path(path)), ec);
        } catch (const std::exception&) {
            return false;
        }
    };
    for (std::size_t i = 0; i < argv.size(); ++i) {
        const std::string& token = argv[i];
        // What `-o` names is written, never read, even where the driver spelled it differently from `output` (the
        // clang-cl link adds `.exe` to a bare name): counting it would put the previous link's result into the key.
        if (token == "-o" && i + 1 < argv.size()) {
            ++i;
            continue;
        }
        if (token != output && is_file(token)) {
            inputs.push_back(token);
            continue;
        }
        std::string library;
        if (token == "-L" && i + 1 < argv.size()) {
            search_dirs.emplace_back(argv[++i]);
        } else if (starts_with(token, "-L")) {
            search_dirs.emplace_back(token.substr(2));
        } else if (starts_with(token, "/LIBPATH:") || starts_with(token, "-LIBPATH:")) {
            search_dirs.emplace_back(token.substr(9));
        } else if (token == "-l" && i + 1 < argv.size()) {
            library = argv[++i];
        } else if (starts_with(token, "-l")) {
            library = token.substr(2);
        } else if (token.size() > 4 && token.compare(token.size() - 4, 4, ".lib") == 0 && token[0] != '-' &&
                   token[0] != '/') {
            libraries.push_back(token);
        }
        if (library.empty()) continue;
        if (library[0] == ':') {
            libraries.push_back(library.substr(1));
        } else {
            // `<name>.lib` is what the MSVC-ABI Clang driver (clang-cl) looks for.
            libraries.push_back("lib" + library + ".tbd|lib" + library + ".dylib|lib" + library + ".so|lib" + library +
                                ".a|" + library + ".lib");
        }
    }
    for (const std::string& alternatives : libraries) {
        bool found = false;
        for (const std::string& dir : search_dirs) {
            std::size_t start = 0;
            while (start <= alternatives.size()) {
                const std::size_t bar = std::min(alternatives.find('|', start), alternatives.size());
                std::string candidate;
                try {
                    candidate = (fs::path(dir) / alternatives.substr(start, bar - start)).string();
                } catch (const std::exception&) {
                    break;  // a directory no path can spell holds nothing
                }
                if (is_file(candidate)) {
                    inputs.push_back(candidate);
                    found = true;
                }
                start = bar + 1;
            }
            if (found) break;  // the linker stops at the first directory holding the library
        }
    }
    return inputs;
}

}  // namespace natpy::driver::incremental
