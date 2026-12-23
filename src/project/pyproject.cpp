// pyproject.cpp -- see pyproject.h.
//
// The file follows the order the work happens in: text and filesystem helpers; typed readers over toml++ nodes; the
// readers of `[tool.natpy]` and `[project]` and the cross-checks behind load_project; the layer merge and the `${...}`
// interpolation; the Resolver behind resolve_variant and resolve_all_variants.

#include "pyproject.h"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <initializer_list>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <string_view>
#include <system_error>

// toml++ is only used to read, never to write: dropping the formatters keeps this translation unit small.
// Its user-defined literals are declared `operator"" _toml` with a space, which clang 20 and later deprecate.
#define TOML_ENABLE_FORMATTERS 0
//
// A few malformed files (a table header that does not start with a key character, `[.variants]`; a `}` where an array
// element starts) reach a precondition toml++ asserts, although the parser has an ordinary error path for them right
// after. With assertions on that aborts natpy; under NDEBUG toml++ turns the same check into __builtin_assume/__assume,
// which is undefined behavior once it is false. TOML_ASSERT is the library's own hook: made a no-op, and the header
// included with NDEBUG undefined (the other assertion macro is TOML_ASSUME under NDEBUG, TOML_ASSERT otherwise), such
// a file reaches that error path and is reported like any other syntax error.
#pragma push_macro("NDEBUG")
#undef NDEBUG
#define TOML_ASSERT(expr) static_cast<void>(0)
#if defined(__clang__)
#if __has_warning("-Wdeprecated-literal-operator")
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-literal-operator"
#define NATPY_TOML_RESTORE_DIAGNOSTICS
#endif
#endif
#include <toml++/toml.hpp>
#ifdef NATPY_TOML_RESTORE_DIAGNOSTICS
#pragma clang diagnostic pop
#undef NATPY_TOML_RESTORE_DIAGNOSTICS
#endif
#pragma pop_macro("NDEBUG")
#include <cassert>  // assert() follows NDEBUG again for whatever is included after the library

#include "../backend/cxx_invoke.h"
#include "../cli/config.h"
#include "../driver/flavor.h"
#include "../driver/glob.h"
#include "../driver/long_path.h"
#include "../driver/native_build.h"
#include "../package/pep.h"
#include "recipe_file.h"

namespace natpy::project {

namespace fs = std::filesystem;

namespace {

using diagnostics::DiagnosticSink;
using diagnostics::Severity;

// ---------------------------------------------------------------------------------------------------------------
// Text helpers
// ---------------------------------------------------------------------------------------------------------------

bool is_alpha(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'); }
bool is_digit(char c) { return c >= '0' && c <= '9'; }
bool is_alnum(char c) { return is_alpha(c) || is_digit(c); }

bool all_chars(std::string_view text, bool (*accepts)(char)) {
    return std::all_of(text.begin(), text.end(), accepts);
}

// [A-Za-z_][A-Za-z0-9_]*
bool is_identifier(std::string_view text) {
    return !text.empty() && !is_digit(text.front()) && all_chars(text, [](char c) { return is_alnum(c) || c == '_'; });
}

// Identifiers joined by single dots: `game.main`.
bool is_dotted_name(std::string_view text) {
    std::size_t start = 0;
    while (true) {
        const std::size_t dot = text.find('.', start);
        const std::size_t length = dot == std::string_view::npos ? std::string_view::npos : dot - start;
        if (!is_identifier(text.substr(start, length))) return false;
        if (dot == std::string_view::npos) return true;
        start = dot + 1;
    }
}

// [A-Za-z0-9._-]+ -- a `target` label; it becomes a directory name inside bundles and part of a wheel name.
bool is_target_label(std::string_view text) {
    return !text.empty() && all_chars(text, [](char c) { return is_alnum(c) || c == '.' || c == '_' || c == '-'; });
}

// [A-Za-z0-9_-]+ -- a variant name; it becomes a directory name of the build tree.
bool is_variant_name(std::string_view text) {
    return !text.empty() && all_chars(text, [](char c) { return is_alnum(c) || c == '_' || c == '-'; });
}

bool contains_variable(std::string_view text) { return text.find('$') != std::string_view::npos; }

bool starts_with(std::string_view text, std::string_view prefix) {
    return text.size() >= prefix.size() && text.compare(0, prefix.size(), prefix) == 0;
}

bool iequals(std::string_view a, std::string_view b) {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        const char x = a[i] >= 'A' && a[i] <= 'Z' ? static_cast<char>(a[i] - 'A' + 'a') : a[i];
        const char y = b[i] >= 'A' && b[i] <= 'Z' ? static_cast<char>(b[i] - 'A' + 'a') : b[i];
        if (x != y) return false;
    }
    return true;
}

bool has_separator(std::string_view text) { return text.find_first_of("/\\") != std::string_view::npos; }

std::string squote(std::string_view text) { return "'" + std::string(text) + "'"; }

std::string join(const std::vector<std::string>& items, std::string_view separator) {
    std::string out;
    for (const std::string& item : items) {
        if (!out.empty()) out += separator;
        out += item;
    }
    return out;
}

bool one_of(std::string_view value, std::initializer_list<std::string_view> allowed) {
    return std::find(allowed.begin(), allowed.end(), value) != allowed.end();
}

std::string list_of(std::initializer_list<std::string_view> allowed) {
    std::string out;
    for (std::string_view item : allowed) {
        if (!out.empty()) out += ", ";
        out += item;
    }
    return out;
}

std::size_t edit_distance(std::string_view a, std::string_view b) {
    std::vector<std::size_t> previous(b.size() + 1);
    std::vector<std::size_t> current(b.size() + 1);
    for (std::size_t j = 0; j <= b.size(); ++j) previous[j] = j;
    for (std::size_t i = 1; i <= a.size(); ++i) {
        current[0] = i;
        for (std::size_t j = 1; j <= b.size(); ++j) {
            const std::size_t substitution = previous[j - 1] + (a[i - 1] == b[j - 1] ? 0 : 1);
            current[j] = std::min({previous[j] + 1, current[j - 1] + 1, substitution});
        }
        std::swap(previous, current);
    }
    return previous[b.size()];
}

// The candidate nearest to a mistyped key, or empty when none is close. An underscore counts as the hyphen every key
// is spelled with.
std::string closest(std::string_view word, const std::vector<std::string>& candidates) {
    std::string hyphenated(word);
    std::replace(hyphenated.begin(), hyphenated.end(), '_', '-');
    std::string best;
    std::size_t best_distance = static_cast<std::size_t>(-1);
    for (const std::string& candidate : candidates) {
        const std::size_t distance = edit_distance(hyphenated, candidate);
        if (distance < best_distance) {
            best_distance = distance;
            best = candidate;
        }
    }
    const std::size_t allowed = hyphenated.size() <= 4 ? 1 : 2;
    return best_distance <= allowed ? best : std::string();
}

// "unknown key 'targt' in [tool.natpy] (did you mean 'target'?)"
std::string unknown_key_message(const std::string& key, const std::string& where,
                                const std::vector<std::string>& candidates) {
    std::string message = "unknown key " + squote(key) + " in " + where;
    const std::string guess = closest(key, candidates);
    if (!guess.empty()) message += " (did you mean " + squote(guess) + "?)";
    return message;
}

template <typename T>
Setting<T> make_setting(T value, Pos pos) {
    Setting<T> setting;
    setting.value = std::move(value);
    setting.pos = pos;
    return setting;
}

// ---------------------------------------------------------------------------------------------------------------
// Diagnostics
// ---------------------------------------------------------------------------------------------------------------

/// Reports into a sink and remembers whether an error was reported. A position names its file through `sources`
/// (ProjectFile::sources); `file` is the pyproject.toml, which positions without a source and the ones that name no
/// known source belong to.
class Diag {
public:
    Diag(const std::string& file, const std::vector<std::string>& sources, DiagnosticSink& sink)
        : file_(file), sources_(sources), sink_(sink) {}

    void error(Pos pos, std::string message) {
        pos = placed(pos);
        sink_.push_back(config_diagnostic(Severity::Error, file_of(pos), pos, std::move(message)));
        ++errors_;
        if (pos.source != 0 && has_context_) {
            sink_.push_back(config_diagnostic(Severity::Note, file_of(context_pos_), context_pos_, context_text_));
        }
    }
    void warning(Pos pos, std::string message) {
        pos = placed(pos);
        sink_.push_back(config_diagnostic(Severity::Warning, file_of(pos), pos, std::move(message)));
    }
    int errors() const { return errors_; }

    /// An error inside a recipe file is followed by a note at `pos` (the reference in the project that led to the file)
    /// saying `text`, until clear_context().
    void set_context(Pos pos, std::string text) {
        context_pos_ = pos;
        context_text_ = std::move(text);
        has_context_ = true;
    }
    void clear_context() { has_context_ = false; }

    /// While reading a file, the positions the TOML parser reports (source 0) belong to `source`.
    void set_reading(int source) { reading_ = source; }

private:
    Pos placed(Pos pos) const {
        if (pos.source == 0) pos.source = reading_;
        return pos;
    }
    const std::string& file_of(Pos pos) const {
        return pos.source > 0 && static_cast<std::size_t>(pos.source) < sources_.size()
                   ? sources_[static_cast<std::size_t>(pos.source)]
                   : file_;
    }

    const std::string& file_;
    const std::vector<std::string>& sources_;
    DiagnosticSink& sink_;
    int errors_ = 0;
    int reading_ = 0;
    bool has_context_ = false;
    Pos context_pos_;
    std::string context_text_;
};

// ---------------------------------------------------------------------------------------------------------------
// Filesystem helpers
// ---------------------------------------------------------------------------------------------------------------

// lexically_normal without the empty trailing element it leaves for "a/b/".
fs::path normalized(const fs::path& path) {
    fs::path result = path.lexically_normal();
    if (!result.empty() && !result.has_filename() && result != result.root_path()) result = result.parent_path();
    return result;
}

// Every query goes through extended_path: a bundle inside a uv cache can be deeper than a legacy Windows path allows.
bool path_exists(const fs::path& path) {
    std::error_code ec;
    return fs::exists(driver::extended_path(path), ec);
}

bool is_directory_path(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(driver::extended_path(path), ec);
}

bool is_file_path(const fs::path& path) {
    std::error_code ec;
    return fs::is_regular_file(driver::extended_path(path), ec);
}

std::optional<std::string> read_file(const std::string& file) {
    std::ifstream stream(driver::extended_path(fs::path(file)), std::ios::binary);
    if (!stream) return std::nullopt;
    std::ostringstream contents;
    contents << stream.rdbuf();
    return contents.str();
}

// Whether `path` stays inside `root` once `.` and `..` are resolved.
bool is_inside(const fs::path& root, const fs::path& path) {
    const fs::path relative = normalized(root / path).lexically_relative(normalized(root));
    return !relative.empty() && *relative.begin() != "..";
}

// ---------------------------------------------------------------------------------------------------------------
// Globbing (src/driver/glob.h): `*` and `?` inside one path segment, `**` as a whole segment.
// ---------------------------------------------------------------------------------------------------------------

using driver::expand_glob;
using driver::glob_has_wildcard;

// ---------------------------------------------------------------------------------------------------------------
// Typed readers over toml++ nodes
// ---------------------------------------------------------------------------------------------------------------

Pos pos_of(const toml::source_region& region) {
    return {static_cast<int>(region.begin.line), static_cast<int>(region.begin.column)};
}

const char* kind_of(const toml::node& node) {
    switch (node.type()) {
        case toml::node_type::string:
            return "a string";
        case toml::node_type::integer:
            return "an integer";
        case toml::node_type::floating_point:
            return "a float";
        case toml::node_type::boolean:
            return "a boolean";
        case toml::node_type::array:
            return "an array";
        case toml::node_type::table:
            return "a table";
        case toml::node_type::date:
        case toml::node_type::time:
        case toml::node_type::date_time:
            return "a date or time";
        default:
            return "an unknown value";
    }
}

/// One `key = value` entry of a table.
struct Field {
    std::string name;
    Pos key_pos;
    Pos pos;  // where the value starts
    const toml::node* node = nullptr;
};

/// The entries of `table` in the order they were written: toml++ iterates its tables sorted by key.
std::vector<Field> fields_of(const toml::table& table) {
    std::vector<Field> fields;
    for (auto&& [key, node] : table) {
        Field field;
        field.name = std::string(key.str());
        field.key_pos = pos_of(key.source());
        field.pos = pos_of(node.source());
        field.node = &node;
        fields.push_back(std::move(field));
    }
    std::stable_sort(fields.begin(), fields.end(), [](const Field& a, const Field& b) {
        return a.key_pos.line != b.key_pos.line ? a.key_pos.line < b.key_pos.line : a.key_pos.column < b.key_pos.column;
    });
    return fields;
}

bool expect_string(Diag& d, const Field& f, std::string& out) {
    if (const toml::value<std::string>* text = f.node->as_string()) {
        out = text->get();
        return true;
    }
    d.error(f.pos, squote(f.name) + " must be a string, found " + kind_of(*f.node));
    return false;
}

bool expect_bool(Diag& d, const Field& f, bool& out) {
    if (const toml::value<bool>* flag = f.node->as_boolean()) {
        out = flag->get();
        return true;
    }
    d.error(f.pos, squote(f.name) + " must be true or false, found " + kind_of(*f.node));
    return false;
}

const toml::table* expect_table(Diag& d, const Field& f, const char* what) {
    if (const toml::table* table = f.node->as_table()) return table;
    d.error(f.pos, squote(f.name) + " must be " + what + ", found " + kind_of(*f.node));
    return nullptr;
}

/// An array of strings with the position of each element. All elements are checked before `out` is touched.
bool read_text_array(Diag& d, const Field& f, std::vector<Text>& out) {
    const toml::array* array = f.node->as_array();
    if (array == nullptr) {
        d.error(f.pos, squote(f.name) + " must be an array of strings, found " + kind_of(*f.node));
        return false;
    }
    bool ok = true;
    std::vector<Text> items;
    for (const toml::node& element : *array) {
        if (const toml::value<std::string>* text = element.as_string()) {
            items.push_back(Text{text->get(), pos_of(element.source())});
        } else {
            d.error(pos_of(element.source()), squote(f.name) + " entries must be strings, found " + kind_of(element));
            ok = false;
        }
    }
    if (ok) out = std::move(items);
    return ok;
}

// ---------------------------------------------------------------------------------------------------------------
// The keys valid in `[tool.natpy]` and in a variant table
// ---------------------------------------------------------------------------------------------------------------

using BuildReader = void (*)(Diag&, BuildSettings&, const Field&);

struct BuildKey {
    std::string_view name;
    BuildReader read;
};

template <Setting<std::string> BuildSettings::*Member>
void read_string_key(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (value.empty()) {
        d.error(f.pos, squote(f.name) + " must not be empty");
        return;
    }
    s.*Member = make_setting(std::move(value), f.pos);
}

template <Setting<bool> BuildSettings::*Member>
void read_bool_key(Diag& d, BuildSettings& s, const Field& f) {
    bool value = false;
    if (expect_bool(d, f, value)) s.*Member = make_setting(value, f.pos);
}

// A list of paths or arguments: an empty entry is never meant.
template <std::vector<Text> BuildSettings::*Member>
void read_list_key(Diag& d, BuildSettings& s, const Field& f) {
    std::vector<Text> items;
    if (!read_text_array(d, f, items)) return;
    bool ok = true;
    for (const Text& item : items) {
        if (item.value.empty()) {
            d.error(item.pos, squote(f.name) + " entries must not be empty");
            ok = false;
        }
    }
    if (ok) s.*Member = std::move(items);
}

// `cxxflags` and `ccflags`: the command line refuses a sanitizer here because the stdlib flavor is derived from
// `-fsanitize=<list>`, so the recipe says it through `sanitize` and is refused at the line that tried otherwise. A
// flag that only reads `-fsanitize` once its variables are expanded is refused after that (Resolver::settle).
bool refuse_sanitizer_flags(Diag& d, std::string_view key, const std::vector<Text>& flags) {
    bool ok = true;
    for (const Text& flag : flags) {
        if (!starts_with(flag.value, "-fsanitize")) continue;
        d.error(flag.pos, squote(key) + " cannot carry " + squote(flag.value) +
                              ": the stdlib flavor follows the sanitizers, so write sanitize = [...] instead");
        ok = false;
    }
    return ok;
}

template <std::vector<Text> BuildSettings::*Member>
void read_compile_flags_key(Diag& d, BuildSettings& s, const Field& f) {
    BuildSettings scratch;
    read_list_key<Member>(d, scratch, f);
    if (refuse_sanitizer_flags(d, f.name, scratch.*Member)) s.*Member = std::move(scratch.*Member);
}

// The entry module: a dotted name. A name that holds a variable can only be checked once it is expanded.
void read_main(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (!contains_variable(value) && !is_dotted_name(value)) {
        d.error(f.pos, "'main' must be a dotted module name such as \"app.main\", found " + squote(value));
        return;
    }
    s.main_module = make_setting(std::move(value), f.pos);
}

// The C symbol of the generated entry function. It is validated where it is written (the rules are cli::
// is_valid_entry_name's) and is not interpolated; an empty string is the way a variant goes back to `main`.
void read_entry_name(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    std::string why;
    if (!value.empty() && !cli::is_valid_entry_name(value, &why)) {
        d.error(f.pos, "'entry-name' " + squote(value) + " " + why);
        return;
    }
    s.entry_name = make_setting(std::move(value), f.pos);
}

void read_emit(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (!one_of(value, {"binary", "library", "static", "shared"})) {
        d.error(f.pos, "'emit' must be one of " + list_of({"binary", "library", "static", "shared"}) + ", found " +
                           squote(value));
        return;
    }
    s.emit = make_setting(std::move(value), f.pos);
}

void read_windows_toolchain(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (!one_of(value, {"mingw", "msvc", "clang-cl"})) {
        d.error(f.pos, "'windows-toolchain' must be 'mingw', 'msvc' or 'clang-cl', found " + squote(value));
        return;
    }
    s.windows_toolchain = make_setting(std::move(value), f.pos);
}

void read_linkage(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (!one_of(value, {"static", "shared"})) {
        d.error(f.pos, "'linkage' must be 'static' or 'shared', found " + squote(value));
        return;
    }
    s.linkage = make_setting(std::move(value), f.pos);
}

// A target selects the extra, the payload wheel's name and a directory of bundles, so it is known before anything is
// interpolated.
void read_target(Diag& d, BuildSettings& s, const Field& f) {
    std::string value;
    if (!expect_string(d, f, value)) return;
    if (value != "host" && !is_target_label(value)) {
        d.error(f.pos, "'target' must be \"host\" or a label of letters, digits, '.', '_' and '-' (it is never "
                       "interpolated), found " + squote(value));
        return;
    }
    s.target = make_setting(std::move(value), f.pos);
}

void read_optimize(Diag& d, BuildSettings& s, const Field& f) {
    std::string text;
    if (const toml::value<std::string>* str = f.node->as_string()) {
        text = str->get();
    } else if (const toml::value<std::int64_t>* num = f.node->as_integer()) {
        text = std::to_string(num->get());
    } else {
        d.error(f.pos, "'optimize' must be a string or an integer, found " + std::string(kind_of(*f.node)));
        return;
    }
    if (!one_of(text, {"0", "1", "2", "3", "s", "z"})) {
        d.error(f.pos, "'optimize' must be 0, 1, 2, 3, \"s\" or \"z\", found " + squote(text));
        return;
    }
    s.optimize = make_setting(std::move(text), f.pos);
}

void read_sanitize(Diag& d, BuildSettings& s, const Field& f) {
    std::vector<Text> items;
    if (!read_text_array(d, f, items)) return;
    bool ok = true;
    for (const Text& item : items) {
        if (!one_of(item.value, {"address", "undefined", "thread"})) {
            d.error(item.pos, "'sanitize' entries must be address, undefined or thread, found " + squote(item.value));
            ok = false;
        }
    }
    if (ok) s.sanitize = make_setting(std::move(items), f.pos);
}

void read_backends(Diag& d, BuildSettings& s, const Field& f) {
    std::vector<Text> items;
    if (!read_text_array(d, f, items)) return;
    if (items.empty()) {
        d.error(f.pos, "'backends' must name at least one of gc, no_gc");
        return;
    }
    bool ok = true;
    std::set<std::string> seen;
    for (const Text& item : items) {
        if (!one_of(item.value, {"gc", "no_gc"})) {
            d.error(item.pos, "'backends' entries must be gc or no_gc, found " + squote(item.value));
            ok = false;
        } else if (!seen.insert(item.value).second) {
            d.error(item.pos, "'backends' lists " + squote(item.value) + " twice");
            ok = false;
        }
    }
    if (ok) s.backends = make_setting(std::move(items), f.pos);
}

void read_lto_cache(Diag& d, BuildSettings& s, const Field& f) {
    if (const toml::value<std::string>* path = f.node->as_string()) {
        if (path->get().empty()) {
            d.error(f.pos, "'lto-cache' must not be empty");
            return;
        }
        s.lto_cache = make_setting(PathOrOff{false, path->get()}, f.pos);
    } else if (const toml::value<bool>* flag = f.node->as_boolean()) {
        if (flag->get()) {
            d.error(f.pos, "'lto-cache' is a directory, or false to switch the cache off; omit it for the default "
                           "directory");
            return;
        }
        s.lto_cache = make_setting(PathOrOff{true, std::string()}, f.pos);
    } else {
        d.error(f.pos, "'lto-cache' must be a path or false, found " + std::string(kind_of(*f.node)));
    }
}

void read_jobs(Diag& d, BuildSettings& s, const Field& f) {
    const toml::value<std::int64_t>* number = f.node->as_integer();
    if (number == nullptr) {
        d.error(f.pos, "'jobs' must be an integer, found " + std::string(kind_of(*f.node)));
        return;
    }
    if (number->get() < -1 || number->get() > std::numeric_limits<int>::max()) {
        d.error(f.pos, "'jobs' must be -1 (all cores) or a non-negative integer that fits an int");
        return;
    }
    s.jobs = make_setting(static_cast<std::int64_t>(number->get()), f.pos);
}

void read_sources(Diag& d, BuildSettings& s, const Field& f) {
    std::vector<Text> patterns;
    if (!read_text_array(d, f, patterns)) return;
    bool ok = true;
    for (const Text& pattern : patterns) {
        const std::size_t cut = pattern.value.find_last_of("/\\");
        const std::string_view tail = cut == std::string::npos ? std::string_view(pattern.value)
                                                               : std::string_view(pattern.value).substr(cut + 1);
        if (pattern.value.empty()) {
            d.error(pattern.pos, "'sources' entries must not be empty");
            ok = false;
            continue;
        }
        // A variable in the last segment may supply the extension; otherwise the extension picks the language.
        if (!contains_variable(tail) && !backend::source_language_for_path(pattern.value).has_value()) {
            d.error(pattern.pos, "'sources' entry " + squote(pattern.value) +
                                     " must name .c, .cpp, .cc, .cxx, .c++, .m or .mm files");
            ok = false;
        }
    }
    if (ok) s.sources = std::move(patterns);
}

template <std::vector<DefineEntry> BuildSettings::*Member>
void read_defines_key(Diag& d, BuildSettings& s, const Field& f) {
    const toml::table* table = expect_table(d, f, "a table of NAME = value");
    if (table == nullptr) return;
    bool ok = true;
    std::vector<DefineEntry> entries;
    for (const Field& entry : fields_of(*table)) {
        if (!is_identifier(entry.name)) {
            d.error(entry.key_pos, squote(entry.name) + " is not a valid macro name");
            ok = false;
            continue;
        }
        DefineEntry define;
        define.name = entry.name;
        define.pos = entry.key_pos;
        if (const toml::value<std::string>* text = entry.node->as_string()) {
            define.kind = DefineEntry::Kind::Value;
            define.value = Text{text->get(), entry.pos};
        } else if (const toml::value<std::int64_t>* number = entry.node->as_integer()) {
            define.kind = DefineEntry::Kind::Value;
            define.value = Text{std::to_string(number->get()), entry.pos};
        } else if (const toml::value<bool>* flag = entry.node->as_boolean()) {
            define.kind = flag->get() ? DefineEntry::Kind::Defined : DefineEntry::Kind::Removed;
        } else {
            d.error(entry.pos, "define " + squote(entry.name) + " must be a string, an integer or a boolean, found " +
                                   kind_of(*entry.node));
            ok = false;
            continue;
        }
        entries.push_back(std::move(define));
    }
    if (ok) s.*Member = std::move(entries);
}

void read_env(Diag& d, BuildSettings& s, const Field& f) {
    const toml::table* table = expect_table(d, f, "a table of NAME = \"value\"");
    if (table == nullptr) return;
    bool ok = true;
    std::vector<NamedText> entries;
    for (const Field& entry : fields_of(*table)) {
        if (entry.name.empty() || entry.name.find('=') != std::string::npos) {
            d.error(entry.key_pos, squote(entry.name) + " is not a valid environment variable name");
            ok = false;
        } else if (const toml::value<std::string>* text = entry.node->as_string()) {
            entries.push_back(NamedText{entry.name, entry.key_pos, Text{text->get(), entry.pos}});
        } else {
            d.error(entry.pos, "environment variable " + squote(entry.name) + " must be a string, found " +
                                   kind_of(*entry.node));
            ok = false;
        }
    }
    if (ok) s.env = std::move(entries);
}

void read_visual_studio(Diag& d, BuildSettings& s, const Field& f) {
    const toml::table* table = expect_table(d, f, "a table (version, platform, working-dir, args, env, game-config, "
                                                  "gdk-edition)");
    if (table == nullptr) return;
    const std::pair<std::string_view, Setting<std::string> BuildSettings::*> strings[] = {
        {"platform", &BuildSettings::vs_platform},       {"working-dir", &BuildSettings::vs_working_dir},
        {"args", &BuildSettings::vs_args},               {"game-config", &BuildSettings::vs_game_config},
        {"gdk-edition", &BuildSettings::vs_gdk_edition},
    };
    for (const Field& entry : fields_of(*table)) {
        if (entry.name == "version") {
            std::string version;
            if (const toml::value<std::int64_t>* number = entry.node->as_integer()) {
                version = std::to_string(number->get());
            } else if (!expect_string(d, entry, version)) {
                continue;
            }
            if (version != "2022" && version != "2026" && version != "auto") {
                d.error(entry.pos, "'visual-studio.version' must be 2022, 2026 or \"auto\", found " + squote(version));
                continue;
            }
            s.vs_version = make_setting(std::move(version), entry.pos);
            continue;
        }
        if (entry.name == "env") {
            BuildSettings scratch;
            read_env(d, scratch, entry);
            s.vs_env = std::move(scratch.env);
            continue;
        }
        const auto known = std::find_if(std::begin(strings), std::end(strings),
                                        [&](const auto& key) { return key.first == entry.name; });
        if (known == std::end(strings)) {
            d.error(entry.key_pos, "unknown key " + squote(entry.name) + " in 'visual-studio' (expected version, "
                                   "platform, working-dir, args, env, game-config or gdk-edition)");
            continue;
        }
        std::string value;
        if (!expect_string(d, entry, value)) continue;
        if (value.empty() && entry.name != "args") {
            d.error(entry.pos, "'visual-studio." + entry.name + "' must not be empty");
            continue;
        }
        s.*(known->second) = make_setting(std::move(value), entry.pos);
    }
}

void read_env_script(Diag& d, BuildSettings& s, const Field& f) {
    std::vector<Text> items;
    if (!read_text_array(d, f, items)) return;
    if (items.empty() || items.front().value.empty()) {
        d.error(f.pos, "'env-script' must start with the script to run: [script, args...]");
        return;
    }
    s.env_script = make_setting(std::move(items), f.pos);
}

void read_lib_flavor(Diag& d, BuildSettings& s, const Field& f) {
    if (const toml::value<std::string>* text = f.node->as_string()) {
        if (text->get().empty()) {
            d.error(f.pos, "'lib-flavor' must not be empty");
            return;
        }
        s.lib_flavor = make_setting(text->get(), f.pos);
        return;
    }
    const toml::table* table = f.node->as_table();
    if (table == nullptr) {
        d.error(f.pos, "'lib-flavor' must be a flavor id or a table of library = flavor, found " +
                           std::string(kind_of(*f.node)));
        return;
    }
    bool ok = true;
    std::vector<NamedText> entries;
    for (const Field& entry : fields_of(*table)) {
        const toml::value<std::string>* text = entry.node->as_string();
        if (text == nullptr || text->get().empty()) {
            d.error(entry.pos, "the flavor of " + squote(entry.name) + " must be a non-empty string");
            ok = false;
            continue;
        }
        entries.push_back(NamedText{entry.name, entry.key_pos, Text{text->get(), entry.pos}});
    }
    if (ok) s.lib_flavors = std::move(entries);
}

const std::vector<BuildKey>& build_keys() {
    static const std::vector<BuildKey> keys = {
        {"emit", &read_emit},
        {"main", &read_main},
        {"entry-name", &read_entry_name},
        {"source-paths", &read_list_key<&BuildSettings::source_paths>},
        {"inputs", &read_list_key<&BuildSettings::inputs>},
        {"output", &read_string_key<&BuildSettings::output>},
        {"libs", &read_list_key<&BuildSettings::libs>},
        {"target", &read_target},
        {"windows-toolchain", &read_windows_toolchain},
        {"linkage", &read_linkage},
        {"deploy", &read_bool_key<&BuildSettings::deploy>},
        {"bundle-id", &read_string_key<&BuildSettings::bundle_id>},
        {"cxx", &read_string_key<&BuildSettings::cxx>},
        {"cc", &read_string_key<&BuildSettings::cc>},
        {"ar", &read_string_key<&BuildSettings::ar>},
        {"optimize", &read_optimize},
        {"lto", &read_bool_key<&BuildSettings::lto>},
        {"debug", &read_bool_key<&BuildSettings::debug>},
        {"embed-source", &read_bool_key<&BuildSettings::embed_source>},
        {"no-stdlib", &read_bool_key<&BuildSettings::no_stdlib>},
        {"refcount-opt", &read_bool_key<&BuildSettings::refcount_opt>},
        {"store-effect-pins", &read_bool_key<&BuildSettings::store_effect_pins>},
        {"native-numbers", &read_bool_key<&BuildSettings::native_numbers>},
        {"noexcept-inference", &read_bool_key<&BuildSettings::noexcept_inference>},
        {"forward-decl-imports", &read_bool_key<&BuildSettings::forward_decl_imports>},
        {"rtti", &read_bool_key<&BuildSettings::rtti>},
        {"line-directives", &read_bool_key<&BuildSettings::line_directives>},
        {"pch", &read_bool_key<&BuildSettings::pch>},
        {"section-gc", &read_bool_key<&BuildSettings::section_gc>},
        {"sanitize", &read_sanitize},
        {"backends", &read_backends},
        {"stdlib-flavor", &read_string_key<&BuildSettings::stdlib_flavor>},
        {"lto-cache", &read_lto_cache},
        {"jobs", &read_jobs},
        {"include-dirs", &read_list_key<&BuildSettings::include_dirs>},
        {"link-inputs", &read_list_key<&BuildSettings::link_inputs>},
        {"runtime-files", &read_list_key<&BuildSettings::runtime_files>},
        {"lib-search", &read_list_key<&BuildSettings::lib_search>},
        {"sources", &read_sources},
        {"cflags", &read_list_key<&BuildSettings::cflags>},
        {"cxxflags", &read_compile_flags_key<&BuildSettings::cxxflags>},
        {"ccflags", &read_compile_flags_key<&BuildSettings::ccflags>},
        {"objcflags", &read_list_key<&BuildSettings::objcflags>},
        {"ldflags", &read_list_key<&BuildSettings::ldflags>},
        {"binary-ldflags", &read_list_key<&BuildSettings::binary_ldflags>},
        {"extra-args", &read_list_key<&BuildSettings::extra_args>},
        {"export-ldflags", &read_list_key<&BuildSettings::export_ldflags>},
        {"export-ccflags", &read_list_key<&BuildSettings::export_ccflags>},
        {"export-defines", &read_defines_key<&BuildSettings::export_defines>},
        {"export-include-dirs", &read_list_key<&BuildSettings::export_include_dirs>},
        {"strict-exports", &read_bool_key<&BuildSettings::strict_exports>},
        {"defines", &read_defines_key<&BuildSettings::defines>},
        {"env", &read_env},
        {"env-script", &read_env_script},
        {"vcvars", &read_string_key<&BuildSettings::vcvars>},
        {"visual-studio", &read_visual_studio},
        {"lib-flavor", &read_lib_flavor},
    };
    return keys;
}

const BuildKey* find_build_key(std::string_view name) {
    for (const BuildKey& key : build_keys()) {
        if (key.name == name) return &key;
    }
    return nullptr;
}

const std::vector<std::string>& base_only_names() {
    static const std::vector<std::string> names = {"lib-name",       "version-source",     "out-dir", "wheel-dir",
                                                   "venv",           "default-variant",    "plain-dependencies",
                                                   "variants",       "recipes",            "ci",
                                                   "docs",           "assets"};
    return names;
}

const std::vector<std::string>& variant_only_names() {
    static const std::vector<std::string> names = {"inherits", "recipe", "ci-label", "publish", "wheel-group",
                                                   "file-groups", "docs", "assets"};
    return names;
}

// ---------------------------------------------------------------------------------------------------------------
// Recipes: the build keys a recipe may carry, and the references that name one
// ---------------------------------------------------------------------------------------------------------------

// A recipe says how to build for a target (toolchain, SDK environment, include directories, defines, flags), never
// what to build and never the flavor, so these keys are all it takes. The order is `build_keys()`'s, which is the order
// a recipe file lists them in.
const std::vector<std::string_view>& published_recipe_keys() {
    static const std::vector<std::string_view> keys = {
        "target",   "windows-toolchain", "cxx",      "cc",       "ar",      "section-gc", "lto-cache",
        "include-dirs", "cflags",        "cxxflags", "ccflags",  "objcflags", "ldflags",  "binary-ldflags",
        "defines",
        "env",      "env-script",        "vcvars"};
    return keys;
}

// The `export-*` keys: a recipe table may carry them for the producer's own variants, but they reach consumers through
// the bundle manifest, never through a recipe file.
const std::vector<std::string_view>& producer_recipe_keys() {
    static const std::vector<std::string_view> keys = {"export-ldflags", "export-ccflags", "export-defines",
                                                       "export-include-dirs"};
    return keys;
}

bool in_keys(const std::vector<std::string_view>& keys, std::string_view name) {
    return std::find(keys.begin(), keys.end(), name) != keys.end();
}

// A key that names part of the flavor, or something that follows from it.
bool is_flavor_key(std::string_view name) {
    return one_of(name, {"optimize", "lto", "sanitize", "debug", "backends", "stdlib-flavor", "lib-flavor"});
}

/// A recipe reference: `name` for a recipe of the same origin, `dist:name` for one a distribution published.
struct RecipeRef {
    std::string dist;   // PEP 503 normalized; empty = the origin of whoever wrote the reference
    std::string name;
};

std::string reference_text(const RecipeRef& ref) { return ref.dist.empty() ? ref.name : ref.dist + ":" + ref.name; }

// Parses `[<dist> ":"] <name>`; on failure `why` completes the sentence "<value> is not a recipe reference".
std::optional<RecipeRef> parse_recipe_reference(std::string_view text, std::string& why) {
    why.clear();
    if (text.find_first_of("[]") != std::string_view::npos) {
        // `natpy-stdlib[xbox]:xbox-one`: the extras of a distribution select payloads, not recipes.
        const std::string_view dist = text.substr(0, text.find('['));
        const std::size_t colon = text.rfind(':');
        const std::string_view name = colon == std::string_view::npos ? std::string_view() : text.substr(colon + 1);
        why = ": extras do not select recipes; write " +
              squote(dist.empty() || name.empty() ? std::string("<distribution>:<recipe>")
                                                  : std::string(dist) + ":" + std::string(name));
        return std::nullopt;
    }
    RecipeRef ref;
    const std::size_t colon = text.find(':');
    if (colon != std::string_view::npos && text.find(':', colon + 1) != std::string_view::npos) {
        why = ": a recipe reference has at most one ':' (\"<distribution>:<recipe>\")";
        return std::nullopt;
    }
    const std::string_view name = colon == std::string_view::npos ? text : text.substr(colon + 1);
    if (colon != std::string_view::npos) {
        const std::string_view dist = text.substr(0, colon);
        if (dist.empty()) {
            why = ": the distribution before ':' is empty";
            return std::nullopt;
        }
        if (!package::is_valid_project_name(dist)) {
            why = ": " + squote(dist) + " is not a distribution name";
            return std::nullopt;
        }
        ref.dist = package::normalize_name(dist);
    }
    if (name.empty()) {
        why = colon == std::string_view::npos ? ": it is empty" : ": the recipe name after ':' is empty";
        return std::nullopt;
    }
    if (!is_variant_name(name)) {
        why = ": " + squote(name) + " is not a recipe name (letters, digits, '_' and '-')";
        return std::nullopt;
    }
    ref.name = std::string(name);
    return ref;
}

// A reference that was validated where it was written.
RecipeRef reference_of(const std::string& text) {
    std::string why;
    return parse_recipe_reference(text, why).value_or(RecipeRef{});
}

bool is_named(const std::vector<std::string>& names, std::string_view name) {
    return std::find(names.begin(), names.end(), name) != names.end();
}

// ---------------------------------------------------------------------------------------------------------------
// Model helpers shared by loading and resolving
// ---------------------------------------------------------------------------------------------------------------

std::string_view trim(std::string_view text) {
    while (!text.empty() && (text.front() == ' ' || text.front() == '\t')) text.remove_prefix(1);
    while (!text.empty() && (text.back() == ' ' || text.back() == '\t')) text.remove_suffix(1);
    return text;
}

const VariantDecl* find_variant(const ProjectFile& project, std::string_view name) {
    for (const VariantDecl& variant : project.variants) {
        if (variant.name == name) return &variant;
    }
    return nullptr;
}

/// The variants `decl` builds on, root first and ending with `decl`; empty for the base recipe (`decl == nullptr`).
/// Stops at a repeated link, so a cycle can never loop (load_project rejects them anyway).
std::vector<const VariantDecl*> inheritance_chain(const ProjectFile& project, const VariantDecl* decl) {
    std::vector<const VariantDecl*> chain;
    std::set<const VariantDecl*> seen;
    for (const VariantDecl* link = decl; link != nullptr && seen.insert(link).second;
         link = link->inherits.has() ? find_variant(project, *link->inherits.value) : nullptr) {
        chain.push_back(link);
    }
    std::reverse(chain.begin(), chain.end());
    return chain;
}

/// The recipe named `name` published by `dist` ("" = this project's own).
const RecipeDecl* find_recipe(const ProjectFile& project, const std::string& dist, const std::string& name) {
    const std::vector<RecipeDecl>& pool = dist.empty() ? project.recipes : project.external_recipes;
    for (const RecipeDecl& recipe : pool) {
        if (recipe.name == name && (dist.empty() || recipe.dist == dist)) return &recipe;
    }
    return nullptr;
}

/// The (distribution, name) of the recipe `recipe` inherits; a reference without a distribution is the recipe's own.
std::optional<std::pair<std::string, std::string>> recipe_parent(const RecipeDecl& recipe) {
    if (!recipe.inherits.has()) return std::nullopt;
    const RecipeRef ref = reference_of(*recipe.inherits.value);
    return std::make_pair(ref.dist.empty() ? recipe.dist : ref.dist, ref.name);
}

/// The `recipe` setting a variant ends up with along its `inherits` chain (the nearest one wins); nullptr when none
/// is set or the nearest is the empty string that clears it.
const Setting<std::string>* effective_recipe(const ProjectFile& project, const VariantDecl* decl) {
    const Setting<std::string>* found = nullptr;
    for (const VariantDecl* link : inheritance_chain(project, decl)) {
        if (link->recipe.has()) found = &link->recipe;
    }
    return found != nullptr && !found->value->empty() ? found : nullptr;
}

/// The recipes `decl` builds on, root first. A parent that is not available (an external recipe not attached yet, an
/// unknown name) ends the chain and is named in `missing` with the position of the reference that led to it; a
/// repeated link ends it too, so a cycle can never loop.
std::vector<const RecipeDecl*> recipe_chain(const ProjectFile& project, const VariantDecl* decl, std::string* missing,
                                            Pos* missing_pos) {
    std::vector<const RecipeDecl*> chain;
    const Setting<std::string>* start = effective_recipe(project, decl);
    if (start == nullptr) return chain;
    const auto note_missing = [&](const std::string& reference, Pos pos) {
        if (missing != nullptr) *missing = reference;
        if (missing_pos != nullptr) *missing_pos = pos;
    };
    const RecipeRef first = reference_of(*start->value);
    const RecipeDecl* link = find_recipe(project, first.dist, first.name);
    if (link == nullptr) {
        note_missing(reference_text(first), start->pos);
        return chain;
    }
    std::set<const RecipeDecl*> seen;
    while (link != nullptr && seen.insert(link).second) {
        chain.push_back(link);
        const auto parent = recipe_parent(*link);
        if (!parent.has_value()) break;
        const RecipeDecl* next = find_recipe(project, parent->first, parent->second);
        if (next == nullptr) {
            note_missing(parent->first.empty() ? parent->second : parent->first + ":" + parent->second,
                         link->inherits.pos);
            break;
        }
        link = next;
    }
    std::reverse(chain.begin(), chain.end());
    return chain;
}

// "(defined: a, b)" or "(the project defines no variants)", for the end of a message about an unknown variant.
std::string defined_variants(const ProjectFile& project) {
    if (project.variants.empty()) return "(the project defines no variants)";
    std::vector<std::string> names;
    for (const VariantDecl& variant : project.variants) names.push_back(variant.name);
    return "(defined: " + join(names, ", ") + ")";
}

// ---------------------------------------------------------------------------------------------------------------
// `[project]` (PEP 621)
// ---------------------------------------------------------------------------------------------------------------

const std::vector<std::string>& project_keys() {
    static const std::vector<std::string> keys = {
        "name",        "version",         "description",          "readme",       "license",
        "license-files", "authors",       "maintainers",          "keywords",     "classifiers",
        "urls",        "requires-python", "dependencies",         "optional-dependencies", "dynamic"};
    return keys;
}

// A single-line, non-control-character string: it ends up in a one-line METADATA header.
bool is_single_line(std::string_view text) {
    return std::none_of(text.begin(), text.end(), [](char c) { return c == '\n' || c == '\r'; });
}

// The SPDX license expression grammar of PEP 639 (identifiers are not checked against the license list).
class SpdxParser {
public:
    explicit SpdxParser(std::string_view text) : text_(text) {}

    bool valid() {
        if (!expression()) return false;
        skip_spaces();
        return pos_ == text_.size();
    }

private:
    static bool id_char(char c) { return is_alnum(c) || c == '.' || c == '-' || c == '+' || c == ':'; }

    void skip_spaces() {
        while (pos_ < text_.size() && text_[pos_] == ' ') ++pos_;
    }
    std::string_view peek_word() const {
        std::size_t end = pos_;
        while (end < text_.size() && id_char(text_[end])) ++end;
        return text_.substr(pos_, end - pos_);
    }
    bool expression() {
        if (!term()) return false;
        while (true) {
            const std::size_t save = pos_;
            skip_spaces();
            const std::string_view word = peek_word();
            if (!iequals(word, "AND") && !iequals(word, "OR")) {
                pos_ = save;
                return true;
            }
            pos_ += word.size();
            if (!term()) return false;
        }
    }
    bool term() {
        skip_spaces();
        if (pos_ < text_.size() && text_[pos_] == '(') {
            // No real license nests this deep; an endless one would exhaust the stack.
            if (++depth_ > kMaxDepth) return false;
            ++pos_;
            if (!expression()) return false;
            skip_spaces();
            if (pos_ >= text_.size() || text_[pos_] != ')') return false;
            ++pos_;
            --depth_;
            return true;
        }
        const std::string_view id = peek_word();
        if (id.empty() || iequals(id, "AND") || iequals(id, "OR") || iequals(id, "WITH")) return false;
        pos_ += id.size();
        const std::size_t save = pos_;
        skip_spaces();
        const std::string_view word = peek_word();
        if (!iequals(word, "WITH")) {
            pos_ = save;
            return true;
        }
        pos_ += word.size();
        skip_spaces();
        const std::string_view exception = peek_word();
        if (exception.empty()) return false;
        pos_ += exception.size();
        return true;
    }

    static constexpr int kMaxDepth = 32;

    std::string_view text_;
    std::size_t pos_ = 0;
    int depth_ = 0;
};

// `>=3.12`, `~=3.10,<4`: comma-separated clauses, each an operator and a version.
bool valid_specifier_set(std::string_view text) {
    if (trim(text).empty()) return false;
    std::size_t start = 0;
    while (start <= text.size()) {
        const std::size_t comma = text.find(',', start);
        std::string_view clause = trim(text.substr(start, comma == std::string_view::npos ? std::string_view::npos
                                                                                           : comma - start));
        std::size_t op = 0;
        for (std::string_view candidate : {"===", "~=", "==", "!=", "<=", ">=", "<", ">"}) {
            if (starts_with(clause, candidate)) {
                op = candidate.size();
                break;
            }
        }
        const std::string_view version = trim(clause.substr(op));
        if (op == 0 || version.empty() ||
            !all_chars(version, [](char c) { return is_alnum(c) || c == '.' || c == '*' || c == '+' || c == '!' ||
                                                    c == '_' || c == '-'; })) {
            return false;
        }
        if (comma == std::string_view::npos) break;
        start = comma + 1;
    }
    return true;
}

std::string lowercase(std::string text) {
    for (char& c : text) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return text;
}

void read_readme(Diag& d, const fs::path& root, const Field& f, ProjectMetadata& meta) {
    std::string file;
    std::string content_type;
    if (const toml::value<std::string>* text = f.node->as_string()) {
        file = text->get();
    } else if (const toml::table* table = f.node->as_table()) {
        bool ok = true;
        bool has_file = false;
        for (const Field& entry : fields_of(*table)) {
            if (entry.name == "file") {
                has_file = true;
                ok = expect_string(d, entry, file) && ok;
            } else if (entry.name == "content-type") {
                ok = expect_string(d, entry, content_type) && ok;
            } else if (entry.name == "text") {
                d.error(entry.key_pos, "an inline readme text is not supported; use readme = { file = \"...\", "
                                       "content-type = \"...\" }");
                ok = false;
            } else {
                d.error(entry.key_pos, unknown_key_message(entry.name, "'readme'", {"file", "content-type"}));
                ok = false;
            }
        }
        if (!ok) return;
        if (!has_file) {
            d.error(f.pos, "'readme' needs a 'file'");
            return;
        }
    } else {
        d.error(f.pos, "'readme' must be a path or a table, found " + std::string(kind_of(*f.node)));
        return;
    }
    const fs::path path(file);
    if (file.empty() || path.is_absolute() || !is_inside(root, path)) {
        d.error(f.pos, "readme " + squote(file) + " must be a file inside the project directory");
        return;
    }
    if (!is_file_path(root / path)) {
        d.error(f.pos, "readme file " + squote(file) + " does not exist");
        return;
    }
    if (content_type.empty()) {
        const std::string extension = lowercase(path.extension().string());
        if (extension == ".md" || extension == ".markdown") {
            content_type = "text/markdown";
        } else if (extension == ".rst") {
            content_type = "text/x-rst";
        } else if (extension == ".txt") {
            content_type = "text/plain";
        } else {
            d.error(f.pos, "the content type of readme " + squote(file) +
                               " is unknown; write readme = { file = \"...\", content-type = \"text/markdown\" }");
            return;
        }
    } else {
        const std::string_view media = trim(std::string_view(content_type).substr(0, content_type.find(';')));
        if (!one_of(media, {"text/markdown", "text/x-rst", "text/plain"})) {
            d.error(f.pos, "the readme content type must be text/markdown, text/x-rst or text/plain, found " +
                               squote(content_type));
            return;
        }
    }
    meta.readme_file = path.generic_string();
    meta.readme_content_type = content_type;
}

void read_license(Diag& d, const Field& f, ProjectMetadata& meta) {
    if (const toml::value<std::string>* text = f.node->as_string()) {
        if (!SpdxParser(text->get()).valid()) {
            d.error(f.pos, "'license' must be an SPDX license expression such as \"MIT\" or \"Apache-2.0 OR MIT\", "
                           "found " + squote(text->get()));
            return;
        }
        meta.license_expression = text->get();
        return;
    }
    const toml::table* table = f.node->as_table();
    if (table == nullptr) {
        d.error(f.pos, "'license' must be an SPDX expression or { text = \"...\" }, found " +
                           std::string(kind_of(*f.node)));
        return;
    }
    for (const Field& entry : fields_of(*table)) {
        if (entry.name == "text") {
            std::string text;
            if (expect_string(d, entry, text)) meta.license_text = std::move(text);
        } else if (entry.name == "file") {
            d.error(entry.key_pos, "license files belong in 'license-files'; 'license' takes an SPDX expression or "
                                   "{ text = \"...\" }");
        } else {
            d.error(entry.key_pos, unknown_key_message(entry.name, "'license'", {"text"}));
        }
    }
}

void read_license_files(Diag& d, const fs::path& root, const Field& f, ProjectMetadata& meta) {
    std::vector<Text> patterns;
    if (!read_text_array(d, f, patterns)) return;
    const fs::path base = normalized(root);
    std::vector<std::string> files;
    for (const Text& pattern : patterns) {
        const fs::path parsed(pattern.value);
        if (pattern.value.empty() || parsed.is_absolute() || !is_inside(root, parsed)) {
            d.error(pattern.pos, "'license-files' entry " + squote(pattern.value) +
                                     " must be relative to, and inside, the project directory");
            continue;
        }
        const std::vector<fs::path> matches = expand_glob(base, pattern.value);
        if (matches.empty()) {
            d.error(pattern.pos, "'license-files' entry " + squote(pattern.value) + " matches no file");
            continue;
        }
        for (const fs::path& match : matches) {
            const std::string relative = match.lexically_relative(base).generic_string();
            if (std::find(files.begin(), files.end(), relative) == files.end()) files.push_back(relative);
        }
    }
    meta.license_files.insert(meta.license_files.end(), files.begin(), files.end());
}

void read_people(Diag& d, const Field& f, std::vector<package::Person>& out) {
    const toml::array* array = f.node->as_array();
    if (array == nullptr) {
        d.error(f.pos, squote(f.name) + " must be an array of { name = \"...\", email = \"...\" } tables, found " +
                           kind_of(*f.node));
        return;
    }
    for (const toml::node& element : *array) {
        const toml::table* table = element.as_table();
        if (table == nullptr) {
            d.error(pos_of(element.source()), squote(f.name) + " entries must be tables, found " + kind_of(element));
            continue;
        }
        package::Person person;
        bool ok = true;
        for (const Field& entry : fields_of(*table)) {
            if (entry.name != "name" && entry.name != "email") {
                d.error(entry.key_pos, unknown_key_message(entry.name, squote(f.name) + " entry", {"name", "email"}));
                ok = false;
                continue;
            }
            std::string& slot = entry.name == "name" ? person.name : person.email;
            if (!expect_string(d, entry, slot)) {
                ok = false;
            } else if (!is_single_line(slot)) {
                d.error(entry.pos, squote(entry.name) + " must be a single line");
                ok = false;
            } else if (entry.name == "email" &&
                       (slot.find_first_of(" \t<>,") != std::string::npos || slot.find('@') == std::string::npos)) {
                d.error(entry.pos, squote(slot) + " is not a valid email address");
                ok = false;
            }
        }
        if (ok && person.name.empty() && person.email.empty()) {
            d.error(pos_of(element.source()), squote(f.name) + " entries need a name or an email");
            ok = false;
        }
        if (ok) out.push_back(std::move(person));
    }
}

void read_requirements(Diag& d, const Field& f, std::vector<Text>& out) {
    std::vector<Text> items;
    if (!read_text_array(d, f, items)) return;
    bool ok = true;
    for (const Text& item : items) {
        std::string error;
        if (!package::parse_requirement(item.value, &error).has_value()) {
            d.error(item.pos, error);
            ok = false;
        }
    }
    if (ok) out.insert(out.end(), items.begin(), items.end());
}

void read_optional_dependencies(Diag& d, const Field& f, std::vector<OptionalDependencyGroup>& out) {
    const toml::table* table = expect_table(d, f, "a table of extra = [requirements]");
    if (table == nullptr) return;
    std::map<std::string, std::string> spelled;  // normalized extra -> first spelling
    for (const Field& entry : fields_of(*table)) {
        if (!package::is_valid_project_name(entry.name)) {
            d.error(entry.key_pos, squote(entry.name) + " is not a valid extra name");
            continue;
        }
        const auto [it, inserted] = spelled.emplace(package::normalize_extra(entry.name), entry.name);
        if (!inserted) {
            d.error(entry.key_pos, "extras " + squote(it->second) + " and " + squote(entry.name) +
                                       " are the same extra once normalized (" + squote(it->first) + ")");
            continue;
        }
        OptionalDependencyGroup group;
        group.extra = entry.name;
        group.pos = entry.key_pos;
        read_requirements(d, entry, group.requirements);
        out.push_back(std::move(group));
    }
}

void read_project_table(Diag& d, const fs::path& root, const toml::table& table, Pos table_pos,
                        ProjectMetadata& meta) {
    meta.pos = table_pos;
    bool has_name = false;
    bool has_dynamic_version = false;
    Pos dynamic_pos;
    for (const Field& f : fields_of(table)) {
        if (f.name == "name") {
            has_name = true;  // a bad name is reported at its value, so it is not also reported as missing
            std::string value;
            if (!expect_string(d, f, value)) continue;
            if (!package::is_valid_project_name(value)) {
                d.error(f.pos, "'name' " + squote(value) + " is not a valid project name (letters, digits, '-', '_' "
                               "and '.', starting and ending with a letter or digit)");
                continue;
            }
            meta.name = Text{value, f.pos};
        } else if (f.name == "version") {
            std::string value;
            if (!expect_string(d, f, value)) continue;
            std::string error;
            if (!package::parse_version(value, &error).has_value()) {
                d.error(f.pos, "'version' " + squote(value) + " is not a PEP 440 version: " + error);
                continue;
            }
            meta.version = make_setting(std::move(value), f.pos);
        } else if (f.name == "description") {
            std::string value;
            if (!expect_string(d, f, value)) continue;
            if (!is_single_line(value)) {
                d.error(f.pos, "'description' must be a single line (put longer text in the readme)");
                continue;
            }
            meta.description = std::move(value);
        } else if (f.name == "readme") {
            read_readme(d, root, f, meta);
        } else if (f.name == "license") {
            read_license(d, f, meta);
        } else if (f.name == "license-files") {
            read_license_files(d, root, f, meta);
        } else if (f.name == "authors") {
            read_people(d, f, meta.authors);
        } else if (f.name == "maintainers") {
            read_people(d, f, meta.maintainers);
        } else if (f.name == "keywords" || f.name == "classifiers") {
            std::vector<Text> items;
            if (!read_text_array(d, f, items)) continue;
            for (const Text& item : items) {
                if (item.value.empty() || !is_single_line(item.value) ||
                    (f.name == "keywords" && item.value.find(',') != std::string::npos)) {
                    d.error(item.pos, squote(f.name) + " entry " + squote(item.value) +
                                          (f.name == "keywords" ? " must be a non-empty single-line word without commas"
                                                                : " must be a non-empty single line"));
                    continue;
                }
                (f.name == "keywords" ? meta.keywords : meta.classifiers).push_back(item.value);
            }
        } else if (f.name == "urls") {
            const toml::table* urls = expect_table(d, f, "a table of label = \"url\"");
            if (urls == nullptr) continue;
            for (const Field& entry : fields_of(*urls)) {
                std::string url;
                if (!expect_string(d, entry, url)) continue;
                if (entry.name.empty() || url.empty() || !is_single_line(url) ||
                    entry.name.find_first_of(",\n\r") != std::string::npos) {
                    d.error(entry.pos, "url " + squote(entry.name) + " needs a label without commas and a single-line "
                                       "address");
                    continue;
                }
                meta.urls.emplace_back(entry.name, std::move(url));
            }
        } else if (f.name == "requires-python") {
            std::string value;
            if (!expect_string(d, f, value)) continue;
            if (!valid_specifier_set(value)) {
                d.error(f.pos, "'requires-python' " + squote(value) + " is not a version specifier such as \">=3.12\"");
                continue;
            }
            meta.requires_python = std::move(value);
        } else if (f.name == "dependencies") {
            read_requirements(d, f, meta.dependencies);
        } else if (f.name == "optional-dependencies") {
            read_optional_dependencies(d, f, meta.optional_dependencies);
        } else if (f.name == "dynamic") {
            std::vector<Text> items;
            if (!read_text_array(d, f, items)) continue;
            for (const Text& item : items) {
                if (item.value == "version") {
                    has_dynamic_version = true;
                    dynamic_pos = item.pos;
                } else {
                    d.error(item.pos, "only 'version' may be dynamic, found " + squote(item.value));
                }
            }
        } else if (f.name == "scripts" || f.name == "gui-scripts" || f.name == "entry-points") {
            d.error(f.key_pos, squote(f.name) + " is not supported: a NatPy library ships no Python entry points");
        } else {
            d.error(f.key_pos, unknown_key_message(f.name, "[project]", project_keys()));
        }
    }
    if (!has_name) {
        d.error(table_pos, "[project] needs a 'name': the wheel and library names derive from it");
    }
    if (has_dynamic_version && meta.version.has()) {
        d.error(dynamic_pos, "'version' is listed in 'dynamic' but is also set");
    }
    meta.dynamic_version = has_dynamic_version;
}

// ---------------------------------------------------------------------------------------------------------------
// `[tool.natpy]`: the structure around the build keys
// ---------------------------------------------------------------------------------------------------------------

void read_recipe_table(Diag& d, const toml::table& table, ProjectFile& project, VariantDecl* variant);

// The reference a `recipe` or a recipe's `inherits` carries, validated where it is written.
bool read_reference(Diag& d, const Field& f, std::string& out) {
    std::string value;
    if (!expect_string(d, f, value)) return false;
    std::string why;
    if (!parse_recipe_reference(value, why).has_value()) {
        d.error(f.pos, squote(f.name) + " " + squote(value) + " is not a recipe reference" + why);
        return false;
    }
    out = std::move(value);
    return true;
}

// One recipe table: the allowlisted build keys, `inherits` and `publish`. `file_scope` is a recipe file another
// distribution published, which has neither `publish` nor the producer-local `export-*` keys.
void read_recipe_decl_table(Diag& d, const toml::table& table, RecipeDecl& decl, bool file_scope) {
    const std::string where =
        file_scope ? "recipe " + squote(decl.name) : "[tool.natpy.recipes." + decl.name + "]";
    for (const Field& f : fields_of(table)) {
        if (f.name == "inherits") {
            std::string value;
            if (read_reference(d, f, value)) decl.inherits = make_setting(std::move(value), f.pos);
            continue;
        }
        if (f.name == "publish" && !file_scope) {
            bool value = true;
            if (expect_bool(d, f, value)) decl.publish = make_setting(value, f.pos);
            continue;
        }
        const BuildKey* key = find_build_key(f.name);
        if (key == nullptr) {
            if (f.name == "docs" || f.name == "assets") {
                d.error(f.key_pos, squote(f.name) + " is not a recipe key: write it in [tool.natpy] (the umbrella wheel) "
                                                    "or in a variant (its payload wheel)");
            } else if (is_named(variant_only_names(), f.name)) {
                d.error(f.key_pos, squote(f.name) + " is only valid in a [tool.natpy.variants.<name>] table, not in a "
                                                    "recipe");
            } else if (is_named(base_only_names(), f.name)) {
                d.error(f.key_pos, squote(f.name) + " is only valid in [tool.natpy], not in a recipe");
            } else {
                std::vector<std::string> candidates = {"inherits"};
                if (!file_scope) candidates.push_back("publish");
                for (std::string_view name : published_recipe_keys()) candidates.emplace_back(name);
                if (!file_scope) {
                    for (std::string_view name : producer_recipe_keys()) candidates.emplace_back(name);
                }
                d.error(f.key_pos, unknown_key_message(f.name, where, candidates));
            }
            continue;
        }
        if (in_keys(producer_recipe_keys(), f.name)) {
            if (file_scope) {
                d.error(f.key_pos, squote(f.name) + " cannot be set in a recipe file: export settings reach consumers "
                                                    "through the bundle manifest");
                continue;
            }
        } else if (!in_keys(published_recipe_keys(), f.name)) {
            d.error(f.key_pos,
                    squote(f.name) + " cannot be set in a recipe: " +
                        (is_flavor_key(f.name) ? "the flavor comes from the consumer's settings"
                                               : "a recipe says how to build for a target, not what to build"));
            continue;
        }
        key->read(d, decl.settings, f);
        if (f.name == "lto-cache" && decl.settings.lto_cache.has() && !decl.settings.lto_cache.value->off) {
            d.error(f.pos, "'lto-cache' in a recipe can only be false: a directory belongs to the consumer's build");
            decl.settings.lto_cache = {};
        }
    }
}

void read_recipes(Diag& d, const toml::table& table, ProjectFile& project) {
    for (const Field& f : fields_of(table)) {
        if (!is_variant_name(f.name)) {
            d.error(f.key_pos, "recipe name " + squote(f.name) + " must consist of letters, digits, '_' and '-'");
            continue;
        }
        const toml::table* body = f.node->as_table();
        if (body == nullptr) {
            d.error(f.pos, "recipe " + squote(f.name) + " must be a table ([tool.natpy.recipes." + f.name +
                               "]), found " + kind_of(*f.node));
            continue;
        }
        RecipeDecl recipe;
        recipe.name = f.name;
        recipe.pos = f.pos;
        read_recipe_decl_table(d, *body, recipe, false);
        project.recipes.push_back(std::move(recipe));
    }
}

void read_ci(Diag& d, const toml::table& table, CiSettings& ci) {
    static const std::vector<std::string> keys = {"default-label", "natpy-group", "index-url", "publish-url"};
    for (const Field& f : fields_of(table)) {
        Setting<std::string>* slot = nullptr;
        if (f.name == "default-label") {
            slot = &ci.default_label;
        } else if (f.name == "natpy-group") {
            slot = &ci.natpy_group;
        } else if (f.name == "index-url") {
            slot = &ci.index_url;
        } else if (f.name == "publish-url") {
            slot = &ci.publish_url;
        } else {
            d.error(f.key_pos, unknown_key_message(f.name, "[tool.natpy.ci]", keys));
            continue;
        }
        std::string value;
        if (!expect_string(d, f, value)) continue;
        if (value.empty()) {
            d.error(f.pos, squote(f.name) + " must not be empty");
            continue;
        }
        *slot = make_setting(std::move(value), f.pos);
    }
}

void read_variants(Diag& d, const toml::table& table, ProjectFile& project) {
    for (const Field& f : fields_of(table)) {
        if (!is_variant_name(f.name)) {
            d.error(f.key_pos, "variant name " + squote(f.name) + " must consist of letters, digits, '_' and '-'");
            continue;
        }
        const toml::table* body = f.node->as_table();
        if (body == nullptr) {
            d.error(f.pos, "variant " + squote(f.name) + " must be a table ([tool.natpy.variants." + f.name +
                               "]), found " + kind_of(*f.node));
            continue;
        }
        VariantDecl variant;
        variant.name = f.name;
        variant.pos = f.pos;
        read_recipe_table(d, *body, project, &variant);
        project.variants.push_back(std::move(variant));
    }
}

// `docs` / `assets` (project-config.md §4.10): pattern strings or `{ from, include, exclude, to }` tables. Only the
// shape is checked here; the files are found by check_assets, which knows the project root.
bool has_dotdot_component(std::string_view text) {
    std::size_t start = 0;
    while (start <= text.size()) {
        std::size_t end = text.find_first_of("/\\", start);
        if (end == std::string_view::npos) end = text.size();
        if (text.substr(start, end - start) == "..") return true;
        start = end + 1;
    }
    return false;
}

bool check_asset_path(Diag& d, const Text& text, const std::string& key, const char* what, bool may_be_empty) {
    const std::string& value = text.value;
    if (value.empty()) {
        if (may_be_empty) return true;
        d.error(text.pos, squote(key) + " " + what + " must not be empty");
        return false;
    }
    // Before the root check: on Windows `a:b` has a root name, and a ':' is refused on every host alike.
    if (value.find(':') != std::string::npos) {
        d.error(text.pos, squote(key) + " " + what + " " + squote(value) + " must not contain ':'");
        return false;
    }
    if (fs::path(value).has_root_path() || value.front() == '/' || value.front() == '\\') {
        d.error(text.pos, squote(key) + " " + what + " " + squote(value) + " must be relative to the project directory");
        return false;
    }
    if (has_dotdot_component(value)) {
        d.error(text.pos, squote(key) + " " + what + " " + squote(value) + " must not contain '..'");
        return false;
    }
    return true;
}

void read_asset_entries(Diag& d, const Field& f, std::vector<AssetEntry>& out) {
    static const std::vector<std::string> keys = {"from", "include", "exclude", "to"};
    const toml::array* array = f.node->as_array();
    if (array == nullptr) {
        d.error(f.pos, squote(f.name) + " must be an array of patterns and { from, include, exclude, to } tables, "
                       "found " + kind_of(*f.node));
        return;
    }
    for (const toml::node& element : *array) {
        AssetEntry entry;
        entry.pos = pos_of(element.source());
        if (const toml::value<std::string>* text = element.as_string()) {
            Text pattern{text->get(), entry.pos};
            if (!check_asset_path(d, pattern, f.name, "pattern", false)) continue;
            entry.include.push_back(std::move(pattern));
            out.push_back(std::move(entry));
            continue;
        }
        const toml::table* table = element.as_table();
        if (table == nullptr) {
            d.error(entry.pos, squote(f.name) + " entries must be patterns or tables, found " + kind_of(element));
            continue;
        }
        entry.table_form = true;
        const int errors_before = d.errors();
        bool has_include = false;
        for (const Field& g : fields_of(*table)) {
            if (g.name == "from" || g.name == "to") {
                std::string value;
                if (!expect_string(d, g, value)) continue;
                Text text{std::move(value), g.pos};
                if (!check_asset_path(d, text, f.name, g.name == "from" ? "'from'" : "'to'", true)) continue;
                (g.name == "from" ? entry.from : entry.to) = std::move(text);
            } else if (g.name == "include" || g.name == "exclude") {
                std::vector<Text> patterns;
                if (g.node->is_string()) {
                    patterns.push_back(Text{g.node->as_string()->get(), g.pos});
                } else if (!read_text_array(d, g, patterns)) {
                    continue;
                }
                if (g.name == "include") {
                    has_include = true;
                    if (patterns.empty()) d.error(g.pos, squote(f.name) + " 'include' must name at least one pattern");
                }
                for (const Text& pattern : patterns) check_asset_path(d, pattern, f.name, "pattern", false);
                (g.name == "include" ? entry.include : entry.exclude) = std::move(patterns);
            } else {
                d.error(g.key_pos, unknown_key_message(g.name, "a " + squote(f.name) + " entry", keys));
            }
        }
        if (d.errors() != errors_before) continue;
        if (!has_include) {
            d.error(entry.pos, "a " + squote(f.name) + " table needs 'include': the patterns of its files");
            continue;
        }
        out.push_back(std::move(entry));
    }
}

// The keys only `[tool.natpy]` has. Returns false for a name that is not one of them.
bool read_base_only_key(Diag& d, const Field& f, ProjectFile& project) {
    if (f.name == "lib-name") {
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (!is_identifier(value)) {
            d.error(f.pos, "'lib-name' must be an identifier (letters, digits and '_'), found " + squote(value));
            return true;
        }
        project.lib_name = make_setting(std::move(value), f.pos);
    } else if (f.name == "version-source") {
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (!one_of(value, {"project", "compiler", "git"})) {
            d.error(f.pos, "'version-source' must be 'project', 'compiler' or 'git', found " + squote(value));
            return true;
        }
        project.version_source = make_setting(std::move(value), f.pos);
    } else if (f.name == "out-dir" || f.name == "wheel-dir" || f.name == "venv" || f.name == "default-variant") {
        Setting<std::string>& slot = f.name == "out-dir"     ? project.out_dir
                                     : f.name == "wheel-dir" ? project.wheel_dir
                                     : f.name == "venv"      ? project.venv
                                                             : project.default_variant;
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (value.empty()) {
            d.error(f.pos, squote(f.name) + " must not be empty");
            return true;
        }
        slot = make_setting(std::move(value), f.pos);
    } else if (f.name == "plain-dependencies") {
        std::vector<Text> items;
        if (!read_text_array(d, f, items)) return true;
        bool ok = true;
        for (const Text& item : items) {
            if (!package::is_valid_project_name(item.value)) {
                d.error(item.pos, squote(item.value) + " is not a valid distribution name");
                ok = false;
            }
        }
        if (ok) project.plain_dependencies = make_setting(std::move(items), f.pos);
    } else if (f.name == "variants") {
        if (const toml::table* table = expect_table(d, f, "a table of variants")) read_variants(d, *table, project);
    } else if (f.name == "recipes") {
        if (const toml::table* table = expect_table(d, f, "a table of recipes")) read_recipes(d, *table, project);
    } else if (f.name == "ci") {
        if (const toml::table* table = expect_table(d, f, "a table")) read_ci(d, *table, project.ci);
    } else if (f.name == "docs" || f.name == "assets") {
        read_asset_entries(d, f, f.name == "docs" ? project.docs : project.assets);
    } else {
        return false;
    }
    return true;
}

// `file-groups`: an array of tables, written `[[tool.natpy.variants.<name>.file-groups]]`.
void read_file_groups(Diag& d, const Field& f, VariantDecl& variant) {
    static const std::vector<std::string> keys = {"globs", "optimize", "lto", "flags", "override-flags"};
    const toml::array* array = f.node->as_array();
    if (array == nullptr) {
        d.error(f.pos, "'file-groups' must be an array of tables ([[tool.natpy.variants." + variant.name +
                           ".file-groups]]), found " + kind_of(*f.node));
        return;
    }
    const std::string where = "[[tool.natpy.variants." + variant.name + ".file-groups]]";
    for (const toml::node& element : *array) {
        const toml::table* table = element.as_table();
        if (table == nullptr) {
            d.error(pos_of(element.source()),
                    "'file-groups' entries must be tables, found " + std::string(kind_of(element)));
            continue;
        }
        FileGroupDecl group;
        group.pos = pos_of(table->source());
        const int errors_before = d.errors();
        bool has_globs = false;
        for (const Field& g : fields_of(*table)) {
            BuildSettings scratch;  // the readers of the build keys fill one member of it
            if (g.name == "globs") {
                has_globs = true;
                std::vector<Text> globs;
                if (!read_text_array(d, g, globs)) continue;
                if (globs.empty()) d.error(g.pos, "'globs' must name at least one pattern");
                for (const Text& glob : globs) {
                    if (glob.value.empty()) d.error(glob.pos, "'globs' entries must not be empty");
                }
                group.globs = std::move(globs);
            } else if (g.name == "optimize") {
                read_optimize(d, scratch, g);
                group.optimize = scratch.optimize;
            } else if (g.name == "lto") {
                read_bool_key<&BuildSettings::lto>(d, scratch, g);
                group.lto = scratch.lto;
            } else if (g.name == "flags") {
                read_compile_flags_key<&BuildSettings::ccflags>(d, scratch, g);
                group.flags = std::move(scratch.ccflags);
            } else if (g.name == "override-flags") {
                const int before = d.errors();
                read_compile_flags_key<&BuildSettings::cxxflags>(d, scratch, g);
                if (d.errors() == before) group.override_flags = make_setting(std::move(scratch.cxxflags), g.pos);
            } else {
                d.error(g.key_pos, unknown_key_message(g.name, where, keys));
            }
        }
        if (d.errors() != errors_before) continue;
        if (!has_globs) {
            d.error(group.pos, "a file group needs 'globs': the patterns of the files it applies to");
        } else if (!group.optimize.has() && !group.lto.has() && group.flags.empty() && !group.override_flags.has()) {
            d.error(group.pos, "a file group must set at least one of 'optimize', 'lto', 'flags' and 'override-flags'");
        } else {
            variant.file_groups.push_back(std::move(group));
        }
    }
}

bool read_variant_only_key(Diag& d, const Field& f, VariantDecl& variant) {
    if (f.name == "file-groups") {
        read_file_groups(d, f, variant);
    } else if (f.name == "inherits") {
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (!is_variant_name(value)) {
            d.error(f.pos, "'inherits' must name a variant, found " + squote(value));
            return true;
        }
        variant.inherits = make_setting(std::move(value), f.pos);
    } else if (f.name == "recipe") {
        // An empty string is how a variant drops the recipe its `inherits` chain names.
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (value.empty()) {
            variant.recipe = make_setting(std::move(value), f.pos);
        } else if (std::string recipe; read_reference(d, f, recipe)) {
            variant.recipe = make_setting(std::move(recipe), f.pos);
        }
    } else if (f.name == "ci-label") {
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (value.empty()) {
            d.error(f.pos, "'ci-label' must not be empty");
            return true;
        }
        variant.ci_label = make_setting(std::move(value), f.pos);
    } else if (f.name == "publish") {
        bool value = true;
        if (expect_bool(d, f, value)) variant.publish = make_setting(value, f.pos);
    } else if (f.name == "wheel-group") {
        std::string value;
        if (!expect_string(d, f, value)) return true;
        if (!value.empty() && !package::is_valid_project_name(value)) {
            d.error(f.pos, "'wheel-group' must be a part of a distribution name (letters, digits, '-', '_' and '.') or "
                           "empty, found " + squote(value));
            return true;
        }
        variant.wheel_group = make_setting(std::move(value), f.pos);
    } else if (f.name == "docs" || f.name == "assets") {
        read_asset_entries(d, f, f.name == "docs" ? variant.docs : variant.assets);
    } else {
        return false;
    }
    return true;
}

// Reads `[tool.natpy]` (`variant == nullptr`) or one variant table, key by key in file order.
void read_recipe_table(Diag& d, const toml::table& table, ProjectFile& project, VariantDecl* variant) {
    BuildSettings& settings = variant != nullptr ? variant->settings : project.base;
    const std::string where = variant != nullptr ? "[tool.natpy.variants." + variant->name + "]" : "[tool.natpy]";
    for (const Field& f : fields_of(table)) {
        if (const BuildKey* key = find_build_key(f.name)) {
            key->read(d, settings, f);
            continue;
        }
        if (variant != nullptr) {
            if (read_variant_only_key(d, f, *variant)) continue;
            if (is_named(base_only_names(), f.name)) {
                d.error(f.key_pos, squote(f.name) + " is only valid in [tool.natpy], not in a variant");
                continue;
            }
        } else {
            if (read_base_only_key(d, f, project)) continue;
            if (is_named(variant_only_names(), f.name)) {
                d.error(f.key_pos, squote(f.name) + " is only valid in a [tool.natpy.variants.<name>] table");
                continue;
            }
        }
        std::vector<std::string> candidates;
        for (const BuildKey& key : build_keys()) candidates.emplace_back(key.name);
        const std::vector<std::string>& scoped = variant != nullptr ? variant_only_names() : base_only_names();
        candidates.insert(candidates.end(), scoped.begin(), scoped.end());
        d.error(f.key_pos, unknown_key_message(f.name, where, candidates));
    }
}

// ---------------------------------------------------------------------------------------------------------------
// Cross-checks after reading
// ---------------------------------------------------------------------------------------------------------------

/// What a recipe says about emit, publishing and target without reading any value that can be interpolated -- the
/// three are never interpolated, so loading can reason about the variants before any environment exists.
struct StaticView {
    std::string emit;
    bool publish = true;
    std::string target;
    Pos target_pos;
};

StaticView static_view(const ProjectFile& project, const VariantDecl* decl) {
    StaticView view;
    bool has_main = project.base.main_module.has();
    const Setting<std::string>* emit = &project.base.emit;
    const Setting<std::string>* target = &project.base.target;
    for (const RecipeDecl* recipe : recipe_chain(project, decl, nullptr, nullptr)) {
        if (recipe->settings.target.has()) target = &recipe->settings.target;
    }
    for (const VariantDecl* link : inheritance_chain(project, decl)) {
        has_main = has_main || link->settings.main_module.has();
        if (link->settings.emit.has()) emit = &link->settings.emit;
        if (link->settings.target.has()) target = &link->settings.target;
        if (link->publish.has()) view.publish = *link->publish.value;
    }
    view.emit = emit->has() ? *emit->value : (has_main ? "binary" : "library");
    if (target->has()) {
        view.target = *target->value;
        view.target_pos = target->pos;
    }
    return view;
}

// The variants as recipes: every variant, or the base recipe when there are none.
std::vector<const VariantDecl*> recipes_of(const ProjectFile& project) {
    std::vector<const VariantDecl*> recipes;
    if (project.variants.empty()) {
        recipes.push_back(nullptr);
    } else {
        for (const VariantDecl& variant : project.variants) recipes.push_back(&variant);
    }
    return recipes;
}

void check_inheritance(Diag& d, const ProjectFile& project) {
    for (const VariantDecl& variant : project.variants) {
        if (variant.inherits.has() && find_variant(project, *variant.inherits.value) == nullptr) {
            d.error(variant.inherits.pos, "variant " + squote(variant.name) + " inherits unknown variant " +
                                              squote(*variant.inherits.value) + " " + defined_variants(project));
        }
    }
    // Every variant inherits at most one other, so the graph is a set of chains; walk each once.
    std::map<std::string, int> state;  // 1 = on the walk in progress, 2 = finished
    for (const VariantDecl& start : project.variants) {
        std::vector<const VariantDecl*> walk;
        const VariantDecl* link = &start;
        while (link != nullptr && state[link->name] == 0) {
            state[link->name] = 1;
            walk.push_back(link);
            link = link->inherits.has() ? find_variant(project, *link->inherits.value) : nullptr;
        }
        if (link != nullptr && state[link->name] == 1) {
            // The cycle is the part of the walk from `link` on; report it from its first-declared member.
            std::vector<const VariantDecl*> cycle(std::find(walk.begin(), walk.end(), link), walk.end());
            const VariantDecl* first = *std::min_element(cycle.begin(), cycle.end(), [&](const auto* a, const auto* b) {
                return a < b;  // variants are stored in declaration order, so addresses order them
            });
            std::string text;
            const VariantDecl* at = first;
            do {
                text += at->name + " -> ";
                at = find_variant(project, *at->inherits.value);
            } while (at != first);
            text += first->name;
            d.error(first->inherits.pos, cycle.size() == 1 ? "variant " + squote(first->name) + " inherits itself"
                                                           : "variants inherit each other in a cycle: " + text);
        }
        for (const VariantDecl* done : walk) state[done->name] = 2;
    }
}

std::string defined_recipes(const ProjectFile& project) {
    if (project.recipes.empty()) return "(the project defines no recipes)";
    std::vector<std::string> names;
    for (const RecipeDecl& recipe : project.recipes) names.push_back(recipe.name);
    return "(defined: " + join(names, ", ") + ")";
}

bool publishes(const RecipeDecl& recipe) { return !recipe.publish.has() || *recipe.publish.value; }

// Whether `--emit umbrella-wheel` can write an umbrella for the project: some variant (the base recipe when there are
// none) emits a library, published or not. Without one nothing carries the recipes, so every recipe is local.
bool has_umbrella(const ProjectFile& project) {
    const std::vector<const VariantDecl*> recipes = recipes_of(project);
    return std::any_of(recipes.begin(), recipes.end(),
                       [&](const VariantDecl* decl) { return static_view(project, decl).emit == "library"; });
}

// The distributions a project may take recipes from: the stdlib, which every NatPy build can reach, and each one
// the project requires through [project] dependencies, an extra or a dependency group.
std::set<std::string> declared_distributions(const ProjectFile& project) {
    std::set<std::string> names = {"natpy-stdlib"};
    const auto add = [&](const Text& requirement) {
        if (const std::optional<package::Requirement> parsed = package::parse_requirement(requirement.value)) {
            names.insert(package::normalize_name(parsed->name));
        }
    };
    for (const Text& requirement : project.project.dependencies) add(requirement);
    for (const OptionalDependencyGroup& group : project.project.optional_dependencies) {
        for (const Text& requirement : group.requirements) add(requirement);
    }
    for (const Text& requirement : project.group_requirements) add(requirement);
    return names;
}

// The checks on a reference that names another distribution's recipe; a local one is checked by the caller.
void check_external_reference(Diag& d, const ProjectFile& project, const std::set<std::string>& declared,
                              const RecipeRef& ref, Pos pos) {
    if (ref.dist == project.derived.dist) {
        d.error(pos, "'" + reference_text(ref) + "' names this project's own distribution; write the local recipe "
                         "name " + squote(ref.name));
    } else if (declared.count(ref.dist) == 0) {
        d.error(pos, "the recipe " + squote(reference_text(ref)) + " comes from " + squote(ref.dist) +
                         ", which the project does not declare: add it to [project] dependencies (or an extra or a "
                         "dependency group)");
    }
}

// The local recipes `recipe` builds on, leaf first and ending at the first external parent. Stops at a repeated link.
std::vector<const RecipeDecl*> local_recipe_chain(const ProjectFile& project, const RecipeDecl* recipe) {
    std::vector<const RecipeDecl*> chain;
    std::set<const RecipeDecl*> seen;
    while (recipe != nullptr && seen.insert(recipe).second) {
        chain.push_back(recipe);
        const auto parent = recipe_parent(*recipe);
        recipe = parent.has_value() && parent->first.empty() ? find_recipe(project, "", parent->second) : nullptr;
    }
    return chain;
}

// Calls `visit` with every string of the keys a published recipe carries.
template <typename Visit>
void visit_published_texts(const BuildSettings& s, Visit&& visit) {
    for (const Setting<std::string>* setting : {&s.cxx, &s.cc, &s.ar, &s.vcvars}) {
        if (setting->has()) visit(Text{*setting->value, setting->pos});
    }
    if (s.env_script.has()) {
        for (const Text& text : *s.env_script.value) visit(text);
    }
    for (const std::vector<Text>* list :
         {&s.include_dirs, &s.cflags, &s.cxxflags, &s.ccflags, &s.objcflags, &s.ldflags, &s.binary_ldflags}) {
        for (const Text& text : *list) visit(text);
    }
    for (const DefineEntry& define : s.defines) {
        if (define.kind == DefineEntry::Kind::Value) visit(define.value);
    }
    for (const NamedText& named : s.env) visit(named.value);
}

using PublishedFail = std::function<void(Pos, const std::string&)>;

// Whether `text` expands ${PROJECT_ROOT}, with or without a default. `$$` is a literal dollar sign and starts no
// reference, as in interpolation.
bool uses_project_root(std::string_view text) {
    constexpr std::string_view reference = "${PROJECT_ROOT";
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] != '$') continue;
        if (i + 1 < text.size() && text[i + 1] == '$') {
            ++i;
        } else if (text.substr(i).starts_with(reference)) {
            const std::string_view rest = text.substr(i + reference.size());
            if (starts_with(rest, "}") || starts_with(rest, ":-")) return true;
        }
    }
    return false;
}

// A published recipe ships no files, so it cannot name the producer's tree: directories and programs come from a
// variable the consumer defines, or from PATH. The same rules guard a recipe file when it is read back.
void check_published_settings(const BuildSettings& s, const PublishedFail& fail) {
    if (s.target.has() && *s.target.value == "host") {
        fail(s.target.pos, "'target' cannot be \"host\": the consumer's host is not the producer's");
    }
    for (const Text& dir : s.include_dirs) {
        if (!starts_with(dir.value, "${")) {
            fail(dir.pos, "the 'include-dirs' entry " + squote(dir.value) + " must start with '${': a recipe ships no "
                              "files, so it names a directory through a variable the consumer defines");
        }
    }
    const auto check_program = [&](const std::string& value, Pos pos, std::string_view key) {
        if (has_separator(value) && !starts_with(value, "${")) {
            fail(pos, squote(key) + " " + squote(value) + " must be a program name looked up on PATH, or start with "
                          "'${'");
        }
    };
    const std::pair<const Setting<std::string>*, const char*> programs[] = {{&s.cxx, "cxx"}, {&s.cc, "cc"}, {&s.ar, "ar"}};
    for (const auto& [setting, key] : programs) {
        if (setting->has()) check_program(*setting->value, setting->pos, key);
    }
    if (s.env_script.has() && !s.env_script.value->empty()) {
        check_program(s.env_script.value->front().value, s.env_script.value->front().pos, "env-script");
    }
    visit_published_texts(s, [&](const Text& text) {
        if (uses_project_root(text.value)) {
            fail(text.pos, "${PROJECT_ROOT} names the producer's tree, which a recipe does not ship");
        }
    });
}

void check_published_recipes(Diag& d, const ProjectFile& project) {
    if (!has_umbrella(project)) return;
    std::set<std::pair<int, int>> reported;
    for (const RecipeDecl& published : project.recipes) {
        if (!publishes(published)) continue;
        const std::string where = "recipe " + squote(published.name) + " is published";
        const PublishedFail fail = [&](Pos pos, const std::string& message) {
            if (reported.insert({pos.line, pos.column}).second) d.error(pos, where + ": " + message);
        };
        for (const RecipeDecl* member : local_recipe_chain(project, &published)) {
            check_published_settings(member->settings, fail);
        }
    }
}

void check_recipes(Diag& d, const ProjectFile& project) {
    const std::set<std::string> declared = declared_distributions(project);
    for (const RecipeDecl& recipe : project.recipes) {
        if (!recipe.inherits.has()) continue;
        const RecipeRef ref = reference_of(*recipe.inherits.value);
        if (!ref.dist.empty()) {
            check_external_reference(d, project, declared, ref, recipe.inherits.pos);
        } else if (find_recipe(project, "", ref.name) == nullptr) {
            d.error(recipe.inherits.pos, "recipe " + squote(recipe.name) + " inherits unknown recipe " +
                                             squote(ref.name) + " " + defined_recipes(project) +
                                             (find_variant(project, ref.name) != nullptr
                                                  ? "; a recipe cannot inherit a variant"
                                                  : std::string()));
        }
    }
    for (const VariantDecl& variant : project.variants) {
        if (!variant.recipe.has() || variant.recipe.value->empty()) continue;
        const RecipeRef ref = reference_of(*variant.recipe.value);
        if (!ref.dist.empty()) {
            check_external_reference(d, project, declared, ref, variant.recipe.pos);
        } else if (find_recipe(project, "", ref.name) == nullptr) {
            d.error(variant.recipe.pos, "variant " + squote(variant.name) + " names unknown recipe " +
                                            squote(ref.name) + " " + defined_recipes(project));
        }
    }

    // A recipe has at most one parent, so the local recipes form chains; walk each once.
    std::map<const RecipeDecl*, int> state;  // 1 = on the walk in progress, 2 = finished
    for (const RecipeDecl& start : project.recipes) {
        std::vector<const RecipeDecl*> walk;
        const RecipeDecl* link = &start;
        while (link != nullptr && state[link] == 0) {
            state[link] = 1;
            walk.push_back(link);
            const auto parent = recipe_parent(*link);
            link = parent.has_value() && parent->first.empty() ? find_recipe(project, "", parent->second) : nullptr;
        }
        if (link != nullptr && state[link] == 1) {
            std::vector<const RecipeDecl*> cycle(std::find(walk.begin(), walk.end(), link), walk.end());
            const RecipeDecl* first = *std::min_element(cycle.begin(), cycle.end());   // declaration order = address order
            std::string text;
            const RecipeDecl* at = first;
            do {
                text += at->name + " -> ";
                at = find_recipe(project, "", recipe_parent(*at)->second);
            } while (at != first);
            text += first->name;
            d.error(first->inherits.pos, cycle.size() == 1 ? "recipe " + squote(first->name) + " inherits itself"
                                                           : "recipes inherit each other in a cycle: " + text);
        }
        for (const RecipeDecl* done : walk) state[done] = 2;
    }
    if (d.errors() == 0) check_published_recipes(d, project);
}

// Warns about a library dependency that names one of the library's own target extras.
void warn_own_target_extras(Diag& d, const ProjectFile& project) {
    std::set<std::string> own;
    for (const VariantDecl* recipe : recipes_of(project)) {
        const StaticView view = static_view(project, recipe);
        if (view.emit == "library" && view.publish && !view.target.empty() && view.target != "host") {
            own.insert(package::normalize_extra(view.target));
        }
    }
    if (own.empty()) return;
    for (const Text& dependency : project.project.dependencies) {
        const std::optional<package::Requirement> requirement = package::parse_requirement(dependency.value);
        if (!requirement.has_value()) continue;
        for (const std::string& extra : requirement->extras) {
            if (own.count(package::normalize_extra(extra)) != 0) {
                d.warning(dependency.pos, "dependency " + squote(dependency.value) + " names " + squote(extra) +
                                              ", one of this library's own target extras; target extras are added to "
                                              "dependencies automatically, so listing it here would pull that "
                                              "payload into every consumer");
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------------------------
// `docs` / `assets`: the files they select (project-config.md §4.10)
// ---------------------------------------------------------------------------------------------------------------

std::vector<std::string> path_segments(std::string_view text) {
    std::vector<std::string> segments;
    std::size_t start = 0;
    while (start <= text.size()) {
        std::size_t end = text.find_first_of("/\\", start);
        if (end == std::string_view::npos) end = text.size();
        const std::string_view segment = text.substr(start, end - start);
        if (!segment.empty() && segment != ".") segments.emplace_back(segment);
        start = end + 1;
    }
    return segments;
}

// Whether the `/`-separated `path` matches `pattern` segment by segment, `**` standing for any number of segments.
bool glob_path_match(const std::vector<std::string>& pattern, std::size_t p, const std::vector<std::string>& path,
                     std::size_t n) {
    if (p == pattern.size()) return n == path.size();
    if (pattern[p] == "**") {
        for (std::size_t skip = n; skip <= path.size(); ++skip) {
            if (glob_path_match(pattern, p + 1, path, skip)) return true;
        }
        return false;
    }
    return n < path.size() && driver::wildcard_match(pattern[p], path[n]) && glob_path_match(pattern, p + 1, path, n + 1);
}

std::string join_segments(const std::vector<std::string>& segments, std::size_t from, std::size_t to) {
    std::string out;
    for (std::size_t i = from; i < to; ++i) out += (out.empty() ? "" : "/") + segments[i];
    return out;
}

struct LocatedAsset {
    AssetFile file;
    Pos pos;
};

// The directories a `**` must not sweep into a wheel: the build tree, the wheel directory and the environment, when
// they are written without variables (a variable's value is only known when a variant is resolved).
std::vector<fs::path> generated_dirs(const ProjectFile& project) {
    const fs::path root(project.root);
    std::vector<fs::path> dirs;
    const auto add = [&](const Setting<std::string>& setting, const char* fallback) {
        const std::string value = setting.has() ? *setting.value : fallback;
        if (contains_variable(value)) return;
        const fs::path path(value);
        dirs.push_back(normalized(path.is_absolute() ? path : root / path));
    };
    add(project.out_dir, "build/natpy");
    add(project.wheel_dir, "dist");
    add(project.venv, ".venv");
    return dirs;
}

void expand_asset_entries(Diag& d, const ProjectFile& project, const std::vector<AssetEntry>& entries,
                          const std::string& key, std::vector<LocatedAsset>& out) {
    const fs::path root(project.root);
    const std::vector<fs::path> generated = generated_dirs(project);
    for (const AssetEntry& entry : entries) {
        const fs::path base = normalized(entry.from.value.empty() ? root : root / entry.from.value);
        if (!entry.from.value.empty() && !is_directory_path(base)) {
            d.error(entry.from.pos, squote(key) + " 'from' " + squote(entry.from.value) + " is not a directory");
            continue;
        }
        std::vector<std::vector<std::string>> excludes;
        for (const Text& pattern : entry.exclude) excludes.push_back(path_segments(pattern.value));
        const std::vector<std::string> to = path_segments(entry.to.value);
        for (const Text& pattern : entry.include) {
            const std::vector<std::string> segments = path_segments(pattern.value);
            if (segments.empty()) {
                d.error(pattern.pos, squote(key) + " pattern " + squote(pattern.value) + " names no file");
                continue;
            }
            // A string strips its literal leading directories; a table's patterns are relative to its `from`.
            std::size_t literal = 0;
            if (!entry.table_form) {
                while (literal + 1 < segments.size() && !glob_has_wildcard(segments[literal]) &&
                       segments[literal] != "**") {
                    ++literal;
                }
            }
            const std::string joined = join_segments(segments, 0, segments.size());
            if (!glob_has_wildcard(joined) && is_directory_path(base / joined)) {
                d.error(pattern.pos, squote(key) + " entry " + squote(pattern.value) + " is a directory; write " +
                                         squote(joined + "/**") + " for every file below it");
                continue;
            }
            const fs::path literal_base = normalized(base / join_segments(segments, 0, literal));
            std::size_t matched = 0;
            for (const fs::path& match : expand_glob(base, joined)) {
                const std::vector<std::string> below = path_segments(match.lexically_relative(base).generic_string());
                const bool excluded = std::any_of(excludes.begin(), excludes.end(), [&](const auto& exclude) {
                    return glob_path_match(exclude, 0, below, 0);
                });
                if (excluded) continue;
                ++matched;
                const auto inside = [&](const fs::path& dir) {
                    const fs::path relative = match.lexically_relative(dir);
                    return !relative.empty() && *relative.begin() != "..";
                };
                if (std::any_of(generated.begin(), generated.end(), inside)) {
                    d.error(pattern.pos, squote(key) + " pattern " + squote(pattern.value) + " selects " +
                                             squote(match.lexically_relative(root).generic_string()) +
                                             ", which is build output (the out-dir, the wheel-dir or the virtual "
                                             "environment); narrow the pattern");
                    break;
                }
                std::vector<std::string> dest = to;
                const std::vector<std::string> rest =
                    path_segments(match.lexically_relative(literal_base).generic_string());
                dest.insert(dest.end(), rest.begin(), rest.end());
                out.push_back({AssetFile{match.string(), join_segments(dest, 0, dest.size())}, pattern.pos});
            }
            if (matched == 0) {
                d.error(pattern.pos, squote(key) + " pattern " + squote(pattern.value) + " matches no file" +
                                         (entry.from.value.empty() ? "" : " below " + squote(entry.from.value)));
            }
        }
    }
}

// Drops repeats of one file at one place, reports a later entry that puts another file at a place already taken --
// also one that differs only in case, the same file on a case-insensitive file system -- and sorts by destination.
std::vector<AssetFile> settle_assets(Diag& d, const std::string& key, const std::vector<LocatedAsset>& located) {
    std::vector<AssetFile> files;
    std::map<std::string, const LocatedAsset*> by_dest;
    std::map<std::string, const LocatedAsset*> by_folded;
    for (const LocatedAsset& asset : located) {
        if (const std::string problem = package::archive_path_problem(asset.file.dest); !problem.empty()) {
            d.error(asset.pos, squote(key) + " destination " + squote(asset.file.dest) + " cannot be stored in a wheel: " +
                                   problem);
            continue;
        }
        const LocatedAsset* taken = nullptr;
        if (const auto exact = by_dest.find(asset.file.dest); exact != by_dest.end()) {
            if (exact->second->file == asset.file) continue;
            taken = exact->second;
        } else if (const auto folded = by_folded.find(lowercase(asset.file.dest)); folded != by_folded.end()) {
            taken = folded->second;
        }
        if (taken != nullptr) {
            d.error(asset.pos, squote(key) + " puts " + squote(asset.file.source) + " at " + squote(asset.file.dest) +
                                   ", where " + squote(taken->file.source) + " already lands as " +
                                   squote(taken->file.dest) +
                                   (taken->file.dest == asset.file.dest ? "" : " (they differ only in case)"));
            continue;
        }
        by_dest.emplace(asset.file.dest, &asset);
        by_folded.emplace(lowercase(asset.file.dest), &asset);
        files.push_back(asset.file);
    }
    std::sort(files.begin(), files.end(), [](const AssetFile& a, const AssetFile& b) { return a.dest < b.dest; });
    return files;
}

// Expands the umbrella's lists (the readme among the docs) and every variant's along its `inherits` chain.
void check_assets(Diag& d, ProjectFile& project) {
    const bool umbrella = has_umbrella(project);
    if (!umbrella && (!project.docs.empty() || !project.assets.empty())) {
        d.warning((project.docs.empty() ? project.assets : project.docs).front().pos,
                  "'docs' and 'assets' of [tool.natpy] ship in the umbrella wheel, which only a library has; they are "
                  "ignored");
    }
    for (const char* key : {"docs", "assets"}) {
        const bool docs = std::string_view(key) == "docs";
        std::vector<LocatedAsset> located;
        if (docs && !project.project.readme_file.empty()) {
            const fs::path readme = normalized(fs::path(project.root) / project.project.readme_file);
            located.push_back({AssetFile{readme.string(), readme.filename().generic_string()}, project.project.pos});
        }
        expand_asset_entries(d, project, docs ? project.docs : project.assets, key, located);
        (docs ? project.files.docs : project.files.assets) = settle_assets(d, key, located);
    }
    for (VariantDecl& variant : project.variants) {
        const std::vector<const VariantDecl*> chain = inheritance_chain(project, &variant);
        const bool any = std::any_of(chain.begin(), chain.end(), [](const VariantDecl* link) {
            return !link->docs.empty() || !link->assets.empty();
        });
        if (!any) continue;
        if (static_view(project, &variant).emit != "library") {
            if (!variant.docs.empty() || !variant.assets.empty()) {
                d.warning((variant.docs.empty() ? variant.assets : variant.docs).front().pos,
                          "variant " + squote(variant.name) + " builds no library, so it has no payload wheel for its "
                          "'docs' and 'assets'; they are ignored");
            }
            continue;
        }
        // The files install under the payload's name, which the variants of a group share.
        bool publish = true, grouped = false;
        for (const VariantDecl* link : chain) {
            if (link->publish.has()) publish = *link->publish.value;
            grouped = grouped || link->wheel_group.has();
        }
        if (publish && grouped) {
            d.error(variant.pos, "variant " + squote(variant.name) + " shares its payload wheel ('wheel-group'), so it "
                                 "cannot have 'docs' or 'assets' of its own: list them in [tool.natpy], or build it "
                                 "on a variant without 'wheel-group'");
            continue;
        }
        for (const char* key : {"docs", "assets"}) {
            const bool docs = std::string_view(key) == "docs";
            std::vector<LocatedAsset> located;
            for (const VariantDecl* link : chain) expand_asset_entries(d, project, docs ? link->docs : link->assets, key, located);
            (docs ? variant.files.docs : variant.files.assets) = settle_assets(d, key, located);
        }
    }
}

void check_project(Diag& d, ProjectFile& project) {
    check_inheritance(d, project);
    project.derived.dist = package::normalize_name(project.project.name.value);
    check_recipes(d, project);

    // A variant's build tree is a directory named after it; two names that differ only in case would share one on a
    // case-insensitive file system.
    std::map<std::string, const VariantDecl*> by_folded_name;
    for (const VariantDecl& variant : project.variants) {
        const auto [it, inserted] = by_folded_name.emplace(lowercase(variant.name), &variant);
        if (!inserted) {
            d.error(variant.pos, "variants " + squote(it->second->name) + " and " + squote(variant.name) +
                                     " differ only in case: their build directories would be the same on a "
                                     "case-insensitive file system");
        }
    }

    if (project.default_variant.has() && find_variant(project, *project.default_variant.value) == nullptr) {
        d.error(project.default_variant.pos, "'default-variant' names unknown variant " +
                                                 squote(*project.default_variant.value) + " " +
                                                 defined_variants(project));
    }

    if (project.version_source.has() && !project.project.dynamic_version) {
        const std::string& source = *project.version_source.value;
        if (source == "compiler") {
            d.error(project.version_source.pos,
                    "version-source = \"compiler\" needs dynamic = [\"version\"] in [project]: the version comes from "
                    "natpy");
        } else if (source == "git") {
            d.error(project.version_source.pos,
                    "version-source = \"git\" needs dynamic = [\"version\"] in [project]: the version comes from "
                    "git describe");
        }
    }

    // A static version is published as written, and a package index rejects a local version segment.
    if (project.project.version.has()) {
        const std::optional<package::Version> version = package::parse_version(*project.project.version.value);
        if (version.has_value() && !version->is_public()) {
            for (const VariantDecl* recipe : recipes_of(project)) {
                const StaticView view = static_view(project, recipe);
                if (view.emit == "library" && view.publish) {
                    d.error(project.project.version.pos,
                            "the version " + squote(*project.project.version.value) +
                                " has a local segment ('+...'), which a package index rejects; publish a public "
                                "version, or set publish = false on the library variants");
                    break;
                }
            }
        }
    }

    project.derived.lib_name =
        project.lib_name.has() ? *project.lib_name.value : package::wheel_escape(project.project.name.value);
    if (project.default_variant.has()) {
        project.derived.default_variant = *project.default_variant.value;
    } else if (project.variants.size() == 1) {
        project.derived.default_variant = project.variants.front().name;
    }

    if (d.errors() == 0) check_assets(d, project);

    // A target that comes from another distribution's recipe is only known once the recipes are attached, which warns then.
    if (d.errors() == 0 && external_recipe_references(project).empty()) warn_own_target_extras(d, project);
}

// ---------------------------------------------------------------------------------------------------------------
// Layer merge: scalars replace, lists append, tables merge per key
// ---------------------------------------------------------------------------------------------------------------

template <typename T>
void take(Setting<T>& destination, const Setting<T>& source) {
    if (source.has()) destination = source;
}

void append(std::vector<Text>& destination, const std::vector<Text>& source) {
    destination.insert(destination.end(), source.begin(), source.end());
}

// A later entry for a name replaces the earlier one where it stands (the first position is kept); `false` removes the
// earlier entry and leaves nothing behind, so the merged list only holds definitions.
void merge_defines(std::vector<DefineEntry>& destination, const std::vector<DefineEntry>& source) {
    for (const DefineEntry& entry : source) {
        const auto same = [&](const DefineEntry& existing) { return existing.name == entry.name; };
        const auto it = std::find_if(destination.begin(), destination.end(), same);
        if (entry.kind == DefineEntry::Kind::Removed) {
            if (it != destination.end()) destination.erase(it);
        } else if (it != destination.end()) {
            *it = entry;
        } else {
            destination.push_back(entry);
        }
    }
}

void merge_named(std::vector<NamedText>& destination, const std::vector<NamedText>& source) {
    for (const NamedText& entry : source) {
        const auto it = std::find_if(destination.begin(), destination.end(),
                                     [&](const NamedText& existing) { return existing.name == entry.name; });
        if (it != destination.end()) {
            *it = entry;
        } else {
            destination.push_back(entry);
        }
    }
}

void merge_settings(BuildSettings& to, const BuildSettings& from) {
    take(to.emit, from.emit);
    take(to.main_module, from.main_module);
    take(to.entry_name, from.entry_name);
    take(to.output, from.output);
    take(to.target, from.target);
    take(to.windows_toolchain, from.windows_toolchain);
    take(to.linkage, from.linkage);
    take(to.deploy, from.deploy);
    take(to.bundle_id, from.bundle_id);
    take(to.cxx, from.cxx);
    take(to.cc, from.cc);
    take(to.ar, from.ar);
    take(to.optimize, from.optimize);
    take(to.lto, from.lto);
    take(to.debug, from.debug);
    take(to.embed_source, from.embed_source);
    take(to.no_stdlib, from.no_stdlib);
    take(to.refcount_opt, from.refcount_opt);
    take(to.store_effect_pins, from.store_effect_pins);
    take(to.native_numbers, from.native_numbers);
    take(to.noexcept_inference, from.noexcept_inference);
    take(to.forward_decl_imports, from.forward_decl_imports);
    take(to.rtti, from.rtti);
    take(to.line_directives, from.line_directives);
    take(to.pch, from.pch);
    take(to.section_gc, from.section_gc);
    take(to.strict_exports, from.strict_exports);
    take(to.sanitize, from.sanitize);
    take(to.backends, from.backends);
    take(to.stdlib_flavor, from.stdlib_flavor);
    take(to.lto_cache, from.lto_cache);
    take(to.jobs, from.jobs);
    take(to.env_script, from.env_script);
    take(to.vcvars, from.vcvars);
    for (Setting<std::string> BuildSettings::*vs :
         {&BuildSettings::vs_version, &BuildSettings::vs_platform, &BuildSettings::vs_working_dir,
          &BuildSettings::vs_args, &BuildSettings::vs_game_config, &BuildSettings::vs_gdk_edition}) {
        take(to.*vs, from.*vs);
    }
    merge_named(to.vs_env, from.vs_env);
    for (std::vector<Text> BuildSettings::*list :
         {&BuildSettings::source_paths, &BuildSettings::inputs, &BuildSettings::libs, &BuildSettings::include_dirs,
          &BuildSettings::link_inputs, &BuildSettings::lib_search, &BuildSettings::sources, &BuildSettings::cflags,
          &BuildSettings::cxxflags, &BuildSettings::ccflags, &BuildSettings::objcflags, &BuildSettings::ldflags,
          &BuildSettings::extra_args, &BuildSettings::export_ldflags, &BuildSettings::export_ccflags,
          &BuildSettings::export_include_dirs, &BuildSettings::runtime_files, &BuildSettings::binary_ldflags}) {
        append(to.*list, from.*list);
    }
    merge_defines(to.defines, from.defines);
    merge_defines(to.export_defines, from.export_defines);
    merge_named(to.env, from.env);
    take(to.lib_flavor, from.lib_flavor);
    merge_named(to.lib_flavors, from.lib_flavors);
}

// ---------------------------------------------------------------------------------------------------------------
// Interpolation: ${NAME}, ${NAME:-default} and $$
// ---------------------------------------------------------------------------------------------------------------

std::optional<std::string> process_env(const std::string& name) {
#if defined(_MSC_VER)
    char* value = nullptr;
    std::size_t length = 0;
    if (_dupenv_s(&value, &length, name.c_str()) != 0 || value == nullptr) return std::nullopt;
    std::string result(value);
    std::free(value);
    return result;
#else
    const char* value = std::getenv(name.c_str());
    if (value == nullptr) return std::nullopt;
    return std::string(value);
#endif
}

/// Expands the variables of strings. A name is looked up in the merged `env` table (itself expanded on demand, in any
/// order), then the process environment, then the builtins PROJECT_ROOT, VARIANT and TARGET. A reference to an `env`
/// entry from inside its own value means the outside value of that name, so `PATH = "${SDK}/bin;${PATH}"` extends
/// the inherited PATH. VARIANT and TARGET are undefined where there is no variant yet (the `venv` key).
class Interpolator {
public:
    Interpolator(Diag& diag, const std::vector<NamedText>& env, std::string project_root,
                 std::optional<std::string> variant, std::optional<std::string> target)
        : diag_(diag),
          env_(env),
          project_root_(std::move(project_root)),
          variant_(std::move(variant)),
          target_(std::move(target)) {}

    /// `text` with its variables replaced, or nullopt after reporting, at `pos`, the first one that has no value and
    /// no default.
    std::optional<std::string> expand(std::string_view text, Pos pos) {
        // A default holding a default holding a default..., or a chain of env entries, recurses once per level.
        struct Level {
            explicit Level(int& depth) : depth_(depth) { ++depth_; }
            ~Level() { --depth_; }
            int& depth_;
        } level(depth_);
        if (depth_ > kMaxDepth) {
            diag_.error(pos, "variables are nested more than " + std::to_string(kMaxDepth) + " levels deep in " +
                                 squote(text));
            return std::nullopt;
        }
        std::string out;
        std::size_t i = 0;
        while (i < text.size()) {
            if (text[i] != '$') {
                out += text[i++];
            } else if (i + 1 < text.size() && text[i + 1] == '$') {
                out += '$';
                i += 2;
            } else if (i + 1 < text.size() && text[i + 1] == '{') {
                const std::size_t close = matching_brace(text, i + 2);
                if (close == std::string_view::npos) {
                    diag_.error(pos, "unterminated '${' in " + squote(text));
                    return std::nullopt;
                }
                if (!expand_reference(text.substr(i + 2, close - (i + 2)), text, pos, out)) return std::nullopt;
                i = close + 1;
            } else {
                out += text[i++];  // a lone '$' is an ordinary character
            }
        }
        return out;
    }

    /// Replaces the advice of the "undefined variable" error for a key that does not see the `env` table: `note` says
    /// which variables the key does see and why.
    void set_scope_note(std::string note) { scope_note_ = std::move(note); }

    /// expand() for the value of `key`, which the file could not have written as the empty string: an expansion that
    /// leaves nothing is an error too, since an empty path would silently mean the project directory and an empty
    /// program or flag nothing usable.
    std::optional<std::string> expand_nonempty(std::string_view text, Pos pos, std::string_view key) {
        std::optional<std::string> value = expand(text, pos);
        if (value.has_value() && value->empty()) {
            diag_.error(pos, squote(key) + ": " + squote(text) + " expands to an empty string");
            return std::nullopt;
        }
        return value;
    }

    /// The value of env entry `index` with its variables expanded; the result is remembered.
    std::optional<std::string> expanded_env(std::size_t index) {
        const NamedText& entry = env_[index];
        const auto known = evaluated_.find(entry.name);
        if (known != evaluated_.end()) return known->second;
        active_.insert(entry.name);
        std::optional<std::string> value = expand(entry.value.value, entry.value.pos);
        active_.erase(entry.name);
        evaluated_[entry.name] = value;
        return value;
    }

private:
    enum class State { Found, Missing, Failed };
    struct Lookup {
        State state = State::Missing;
        std::string value;
    };

    // The index of the '}' that closes a '${' whose body starts at `from`; nested references are skipped.
    static std::size_t matching_brace(std::string_view text, std::size_t from) {
        int depth = 1;
        for (std::size_t j = from; j < text.size(); ++j) {
            if (text[j] == '$' && j + 1 < text.size() && text[j + 1] == '$') {
                ++j;
            } else if (text[j] == '$' && j + 1 < text.size() && text[j + 1] == '{') {
                ++depth;
                ++j;
            } else if (text[j] == '}' && --depth == 0) {
                return j;
            }
        }
        return std::string_view::npos;
    }

    bool expand_reference(std::string_view body, std::string_view whole, Pos pos, std::string& out) {
        const std::size_t separator = body.find(":-");
        const std::string name(body.substr(0, separator));
        if (name.empty() || name.find_first_of(" \t${}") != std::string::npos) {
            diag_.error(pos, "invalid variable name " + squote(name) + " in " + squote(whole));
            return false;
        }
        const Lookup found = lookup(name);
        if (found.state == State::Failed) return false;
        if (found.state == State::Found && !found.value.empty()) {
            out += found.value;
            return true;
        }
        if (separator != std::string_view::npos) {  // unset or empty, and a default is given
            const std::optional<std::string> fallback = expand(body.substr(separator + 2), pos);
            if (!fallback.has_value()) return false;
            out += *fallback;
            return true;
        }
        if (found.state == State::Found) return true;  // set to the empty string
        diag_.error(pos, "undefined variable " + squote(name) + " in " + squote(whole) + " (" +
                             (scope_note_.empty() ? "define it in the environment or the env table"
                                                  : scope_note_ + "; define it in the environment") +
                             ", or write ${" + name + ":-default})");
        return false;
    }

    Lookup lookup(const std::string& name) {
        for (std::size_t i = 0; i < env_.size(); ++i) {
            if (env_[i].name != name || active_.count(name) != 0) continue;
            const std::optional<std::string> value = expanded_env(i);
            if (!value.has_value()) return {State::Failed, {}};
            return {State::Found, *value};
        }
        if (const std::optional<std::string> value = process_env(name)) return {State::Found, *value};
        if (name == "PROJECT_ROOT") return {State::Found, project_root_};
        if (name == "VARIANT" && variant_.has_value()) return {State::Found, *variant_};
        if (name == "TARGET" && target_.has_value()) return {State::Found, *target_};
        return {};
    }

    static constexpr int kMaxDepth = 64;

    Diag& diag_;
    const std::vector<NamedText>& env_;
    std::string project_root_;
    std::optional<std::string> variant_;
    std::optional<std::string> target_;
    std::string scope_note_;
    std::map<std::string, std::optional<std::string>> evaluated_;
    std::set<std::string> active_;
    int depth_ = 0;
};

// Replaces the value of an entry with its expansion. `key` is the name the errors give; the value is one the file
// could not have written as the empty string, so an expansion that leaves nothing is an error (see
// Interpolator::expand_nonempty).
bool expand_text(Interpolator& in, Text& text, std::string_view key) {
    const std::optional<std::string> value = in.expand_nonempty(text.value, text.pos, key);
    if (!value.has_value()) return false;
    text.value = *value;
    return true;
}

bool expand_texts(Interpolator& in, std::vector<Text>& texts, std::string_view key) {
    bool ok = true;
    for (Text& text : texts) ok = expand_text(in, text, key) && ok;
    return ok;
}

bool expand_setting(Interpolator& in, Setting<std::string>& setting, std::string_view key) {
    if (!setting.has()) return true;
    const std::optional<std::string> value = in.expand_nonempty(*setting.value, setting.pos, key);
    if (!value.has_value()) return false;
    *setting.value = *value;
    return true;
}

// Every string of the merged recipe except the ones that decide the shape of the build before any variable can be
// read (emit, target, windows-toolchain, optimize, sanitize, backends), `entry-name`, a C identifier checked where it
// is written, and the exported settings (`export-ldflags`, `export-ccflags`, `export-defines`,
// `export-include-dirs`), which the consumer expands in its own environment. A define's value and an `env` value are the two places an empty result is meant.
bool expand_build_settings(Interpolator& in, BuildSettings& s) {
    bool ok = true;
    const std::pair<Setting<std::string>*, std::string_view> strings[] = {
        {&s.main_module, "main"}, {&s.output, "output"},          {&s.cxx, "cxx"},
        {&s.cc, "cc"},            {&s.ar, "ar"},                  {&s.stdlib_flavor, "stdlib-flavor"},
        {&s.vcvars, "vcvars"},    {&s.lib_flavor, "lib-flavor"},    {&s.bundle_id, "bundle-id"},
        {&s.vs_platform, "visual-studio.platform"},       {&s.vs_working_dir, "visual-studio.working-dir"},
        {&s.vs_game_config, "visual-studio.game-config"}, {&s.vs_gdk_edition, "visual-studio.gdk-edition"},
    };
    for (const auto& [setting, key] : strings) ok = expand_setting(in, *setting, key) && ok;

    const std::pair<std::vector<Text>*, std::string_view> lists[] = {
        {&s.source_paths, "source-paths"}, {&s.inputs, "inputs"},         {&s.libs, "libs"},
        {&s.include_dirs, "include-dirs"}, {&s.link_inputs, "link-inputs"}, {&s.lib_search, "lib-search"},
        {&s.sources, "sources"},           {&s.cflags, "cflags"},         {&s.cxxflags, "cxxflags"},
        {&s.ccflags, "ccflags"},           {&s.objcflags, "objcflags"},   {&s.ldflags, "ldflags"},
        {&s.extra_args, "extra-args"},     {&s.runtime_files, "runtime-files"}, {&s.binary_ldflags, "binary-ldflags"},
    };
    for (const auto& [list, key] : lists) ok = expand_texts(in, *list, key) && ok;

    if (s.env_script.has()) {  // the first entry is the program, the rest are its arguments
        std::vector<Text>& script = *s.env_script.value;
        for (std::size_t i = 0; i < script.size(); ++i) {
            if (i == 0) {
                ok = expand_text(in, script[i], "env-script") && ok;
                continue;
            }
            const std::optional<std::string> value = in.expand(script[i].value, script[i].pos);
            if (value.has_value()) {
                script[i].value = *value;
            } else {
                ok = false;
            }
        }
    }
    if (s.lto_cache.has() && !s.lto_cache.value->off) {
        const std::optional<std::string> value =
            in.expand_nonempty(s.lto_cache.value->path, s.lto_cache.pos, "lto-cache");
        if (value.has_value()) {
            s.lto_cache.value->path = *value;
        } else {
            ok = false;
        }
    }
    for (DefineEntry& define : s.defines) {
        if (define.kind != DefineEntry::Kind::Value) continue;
        const std::optional<std::string> value = in.expand(define.value.value, define.value.pos);
        if (value.has_value()) {
            define.value.value = *value;
        } else {
            ok = false;
        }
    }
    for (NamedText& named : s.lib_flavors) ok = expand_text(in, named.value, "lib-flavor") && ok;
    // The debugger's command line and environment may well be empty.
    std::vector<Text*> free_texts;
    Text args_text;
    if (s.vs_args.has()) {
        args_text = Text{*s.vs_args.value, s.vs_args.pos};
        free_texts.push_back(&args_text);
    }
    for (NamedText& named : s.vs_env) free_texts.push_back(&named.value);
    for (Text* text : free_texts) {
        const std::optional<std::string> value = in.expand(text->value, text->pos);
        if (value.has_value()) {
            text->value = *value;
        } else {
            ok = false;
        }
    }
    if (s.vs_args.has()) *s.vs_args.value = args_text.value;
    return ok;
}

// ---------------------------------------------------------------------------------------------------------------
// Resolving a variant
// ---------------------------------------------------------------------------------------------------------------

// The virtual environment the project names -- `--venv`, else the `venv` key -- as an absolute path; empty when it names
// none, nullopt after reporting. The key is expanded here, from the process environment and PROJECT_ROOT alone: the
// recipes of other distributions are read from this environment before any variant exists, so before any `env` table,
// VARIANT or TARGET does. Without interpolation a value that holds a variable stays as written.
std::optional<std::string> named_venv(const ProjectFile& project, const cli::ParsedArgs& cli, bool interpolate, Diag& diag) {
    const auto absolute = [](const fs::path& base, const std::string& text) {
        fs::path path(text);
        if (path.is_relative()) path = base / path;
        return normalized(path).string();
    };
    if (cli.given.count("venv") != 0 && !cli.venv.empty()) {
        std::error_code ec;
        const fs::path from_cwd = fs::absolute(fs::path(cli.venv), ec);
        return normalized(ec ? fs::path(cli.venv) : from_cwd).string();
    }
    if (!project.venv.has()) return std::string();
    std::string text = *project.venv.value;
    if (interpolate) {
        const std::vector<NamedText> no_env;
        Interpolator interpolator(diag, no_env, project.root, std::nullopt, std::nullopt);
        interpolator.set_scope_note("the 'venv' key is expanded before any variant is resolved, so it sees only the "
                                    "process environment and ${PROJECT_ROOT}, not the env table, ${VARIANT} or "
                                    "${TARGET}");
        const std::optional<std::string> expanded = interpolator.expand_nonempty(text, project.venv.pos, "venv");
        if (!expanded.has_value()) return std::nullopt;
        text = *expanded;
    } else if (contains_variable(text)) {
        return text;
    }
    return absolute(normalized(fs::path(project.root)), text);
}

bool ends_with_py(std::string_view text) { return text.size() >= 3 && iequals(text.substr(text.size() - 3), ".py"); }

// An `inputs` entry that is certainly a path (not a dotted module name).
bool looks_like_path(std::string_view text) {
    return has_separator(text) || text == "." || text == ".." || ends_with_py(text);
}

/// The merge of defaults, `[tool.natpy]`, the `inherits` chain, one variant and the command line into a
/// ResolvedVariant. The command line is applied last, on the recipe already lowered into a `cli::ParsedArgs`, and
/// before anything derived from the options (flavor, extra, names, paths) is computed.
class Resolver {
public:
    Resolver(const ProjectFile& project, const cli::ParsedArgs& cli, const ResolveOptions& options, Diag& diag,
             bool reject_host)
        : project_(project),
          cli_(cli),
          options_(options),
          diag_(diag),
          reject_host_(reject_host),
          root_(normalized(fs::path(project.root))) {}

    /// Resolves `decl` (nullptr = the base recipe). nullopt after at least one error was reported.
    std::optional<ResolvedVariant> resolve(const VariantDecl* decl) {
        State st;
        st.decl = decl;
        st.where = decl != nullptr ? decl->pos : Pos{};  // the base recipe is not a table of its own to point at
        st.label = decl != nullptr ? "variant " + squote(decl->name) : std::string("the project");
        diag_.clear_context();
        if (const Setting<std::string>* recipe = effective_recipe(project_, decl)) {
            diag_.set_context(recipe->pos, "the recipe " + squote(*recipe->value) + " is inherited by " + st.label);
        }
        if (!settle(st) || !lower(st) || !apply_cli(st) || !finish(st)) return std::nullopt;
        st.out.child = std::move(st.child);
        return std::move(st.out);
    }

private:
    struct State {
        const VariantDecl* decl = nullptr;
        Pos where;           // what to blame for something the file does not say
        std::string label;   // "variant 'x'" or "the project"
        BuildSettings s;     // the merged recipe, interpolated when options_.interpolate
        std::vector<FileGroupDecl> groups;  // the file groups of the `inherits` chain, root first, interpolated like `s`
        Setting<std::string> out_dir, wheel_dir;        // the base-only path settings, interpolated like `s`
        std::string toolchain;                          // mingw | msvc
        std::string target;                             // the label, "host" already replaced
        Pos target_pos;
        bool target_is_host = false;
        std::string emit;    // binary | library | static | shared
        bool wheel_emit = false;
        ResolvedVariant out;
        cli::ParsedArgs child;
    };

    bool given(const char* name) const { return cli_.given.count(name) != 0; }
    bool interpolating() const { return options_.interpolate; }

    std::string from_root(const std::string& text) const {
        fs::path path(text);
        if (path.is_relative()) path = root_ / path;
        return normalized(path).string();
    }

    // A command-line path is relative to where natpy was started, while the child runs in the project root.
    static std::string from_cwd(const std::string& text) {
        std::error_code ec;
        const fs::path absolute = fs::absolute(fs::path(text), ec);
        return normalized(ec ? fs::path(text) : absolute).string();
    }

    // `cxx`, `cc` and `ar` name a program on PATH unless they spell a path.
    std::string tool_from_root(const std::string& text) const { return has_separator(text) ? from_root(text) : text; }
    static std::string tool_from_cwd(const std::string& text) { return has_separator(text) ? from_cwd(text) : text; }

    // Without interpolation a path that still holds a variable is not a path yet: it stays as written.
    std::string recipe_path(const std::string& text) const {
        return !interpolating() && contains_variable(text) ? text : from_root(text);
    }
    std::string recipe_tool(const std::string& text) const {
        return !interpolating() && contains_variable(text) ? text : tool_from_root(text);
    }

    bool settle(State& st);
    bool lower(State& st);
    bool lower_paths(State& st);
    bool lower_sources(State& st);
    bool lower_file_groups(State& st);
    bool check_file_group_lto(const State& st);
    bool apply_cli(State& st);
    bool finish(State& st);
    bool check_venv_outside_inputs(const State& st);
    std::optional<std::string> library_version(bool required);

    template <typename T>
    void pass(State& st, const char* name, T cli::ParsedArgs::*member) const {
        if (!given(name)) return;
        st.child.*member = cli_.*member;
        st.child.given.insert(name);
    }
    void append_values(State& st, const char* name, std::vector<std::string> cli::ParsedArgs::*member,
                       bool paths) const {
        if (!given(name)) return;
        for (const std::string& value : cli_.*member) (st.child.*member).push_back(paths ? from_cwd(value) : value);
        st.child.given.insert(name);
    }

    const ProjectFile& project_;
    const cli::ParsedArgs& cli_;
    const ResolveOptions& options_;
    Diag& diag_;
    bool reject_host_;
    fs::path root_;

    // The environment the project names is the same for every variant: expanded once, reported once.
    bool venv_computed_ = false;
    std::optional<std::string> venv_;

    // The library version is the same for every variant: computed once, reported once.
    bool version_computed_ = false;
    std::optional<std::string> version_;
    std::string version_error_;
    Pos version_error_pos_;
    bool version_reported_ = false;
};

// Layers, the settings that shape the build before any variable is read, interpolation and the `env` table.
bool Resolver::settle(State& st) {
    ResolvedVariant& out = st.out;
    out.name = st.decl != nullptr ? st.decl->name : "default";
    out.dist = project_.derived.dist;
    out.work_dir = project_.root;
    out.publish = true;
    out.ci_label = project_.ci.default_label.value.value_or("");

    st.s = project_.base;
    std::string missing_recipe;
    Pos missing_pos;
    for (const RecipeDecl* recipe : recipe_chain(project_, st.decl, &missing_recipe, &missing_pos)) {
        merge_settings(st.s, recipe->settings);
        out.recipes.push_back(RecipeUse{recipe->dist, recipe->name, recipe->version, project_.file_of(recipe->pos)});
    }
    if (!missing_recipe.empty()) {
        diag_.error(missing_pos, "the recipe " + squote(missing_recipe) + " of " + st.label +
                                     " is not loaded: the recipes of other distributions are read from the virtual "
                                     "environment before a variant is resolved");
        return false;
    }
    if (const Setting<std::string>* recipe = effective_recipe(project_, st.decl)) {
        out.recipe = reference_text(reference_of(*recipe->value));
    }
    for (const VariantDecl* link : inheritance_chain(project_, st.decl)) {
        merge_settings(st.s, link->settings);
        // These describe the variant's role rather than a build option, and travel down the chain
        // as well (the nearest one wins): a variant derived from an unpublished or console-bound one stays so.
        if (link->publish.has()) out.publish = *link->publish.value;
        if (link->ci_label.has()) out.ci_label = *link->ci_label.value;
        if (link->wheel_group.has()) out.wheel_group = *link->wheel_group.value;
        st.groups.insert(st.groups.end(), link->file_groups.begin(), link->file_groups.end());
    }
    // An unpublished variant must not write a file of the name of a published wheel.
    if (!out.publish) out.wheel_group.reset();
    out.is_default = st.decl != nullptr ? st.decl->name == project_.derived.default_variant
                                        : project_.variants.empty();

    st.toolchain = st.s.windows_toolchain.value.value_or("mingw");
    if (given("windows_toolchain") && !cli_.windows_toolchain.empty()) st.toolchain = cli_.windows_toolchain;

    std::string target_text;
    st.target_pos = st.where;
    if (given("target") && !cli_.target.empty()) {
        target_text = cli_.target;
    } else if (st.s.target.has()) {
        target_text = *st.s.target.value;
        st.target_pos = st.s.target.pos;
    } else {
        diag_.error(st.where, "no target for " + st.label +
                                  ": set 'target' in [tool.natpy], in the variant or in its recipe, or pass --target");
        return false;
    }
    if (target_text != "host" && !is_target_label(target_text)) {
        diag_.error(st.target_pos, "target " + squote(target_text) +
                                       " must be \"host\" or a label of letters, digits, '.', '_' and '-'");
        return false;
    }
    st.target_is_host = target_text == "host";
    st.target = st.target_is_host ? driver::host_triple(backend::windows_toolchain_from_name(st.toolchain))
                                  : target_text;

    const bool has_main = st.s.main_module.has() || (given("main_module") && !cli_.main_module.empty());
    st.emit = st.s.emit.has() ? *st.s.emit.value : (has_main ? "binary" : "library");
    if (given("emit") && one_of(cli_.emit, {"binary", "library", "static", "shared"})) st.emit = cli_.emit;
    st.wheel_emit = given("emit") && (cli_.emit == "wheel" || cli_.emit == "umbrella-wheel");
    out.emit = st.emit;
    out.target = st.target;
    out.extra = package::normalize_extra(st.target);

    // "host" is whatever machine runs natpy: a payload built on one machine and an umbrella assembled on another
    // could disagree on it, so a published library names its targets.
    if (st.target_is_host && reject_host_ && st.emit == "library" && out.publish) {
        diag_.error(st.target_pos, "target \"host\" cannot be published: " + st.label +
                                       " is a library that is built into wheels, and its payload and the umbrella "
                                       "wheel may be built on different machines; name the target, or set "
                                       "publish = false");
        return false;
    }

    st.out_dir = project_.out_dir;
    st.wheel_dir = project_.wheel_dir;
    bool ok = true;
    Interpolator interpolator(diag_, st.s.env, project_.root, out.name, st.target);
    if (interpolating()) {
        ok = expand_build_settings(interpolator, st.s) && ok;
        ok = expand_setting(interpolator, st.out_dir, "out-dir") && ok;
        ok = expand_setting(interpolator, st.wheel_dir, "wheel-dir") && ok;
        for (FileGroupDecl& group : st.groups) {
            ok = expand_texts(interpolator, group.globs, "globs") && ok;
            ok = expand_texts(interpolator, group.flags, "flags") && ok;
            if (group.override_flags.has()) {
                ok = expand_texts(interpolator, *group.override_flags.value, "override-flags") && ok;
            }
        }
        if (ok) {  // the flags are only meaningful once every variable in them is expanded
            const bool cxx_ok = refuse_sanitizer_flags(diag_, "cxxflags", st.s.cxxflags);
            ok = refuse_sanitizer_flags(diag_, "ccflags", st.s.ccflags) && cxx_ok;
            for (const FileGroupDecl& group : st.groups) {
                const bool flags_ok = refuse_sanitizer_flags(diag_, "flags", group.flags);
                const bool override_ok = !group.override_flags.has() ||
                                         refuse_sanitizer_flags(diag_, "override-flags", *group.override_flags.value);
                ok = flags_ok && override_ok && ok;
            }
        }
    }
    for (std::size_t i = 0; i < st.s.env.size(); ++i) {
        const std::optional<std::string> value =
            interpolating() ? interpolator.expanded_env(i) : std::optional<std::string>(st.s.env[i].value.value);
        if (value.has_value()) {
            out.env.emplace_back(st.s.env[i].name, *value);
        } else {
            ok = false;
        }
    }
    return ok;
}

// The recipe as a `cli::ParsedArgs`: every option the recipe sets is also named in `given`.
bool Resolver::lower(State& st) {
    const BuildSettings& s = st.s;
    cli::ParsedArgs& child = st.child;
    const auto note = [&](const char* field) { child.given.insert(field); };
    bool ok = true;

    child.emit = st.emit;
    note("emit");
    note("compile_only");  // `--emit X` fixes the compile-only state as well, so the command line records both
    child.target = st.target;
    note("target");
    if (s.windows_toolchain.has() || given("windows_toolchain")) {
        child.windows_toolchain = st.toolchain;
        note("windows_toolchain");
    }
    if (s.main_module.has() && (interpolating() || !contains_variable(*s.main_module.value)) &&
        !is_dotted_name(*s.main_module.value)) {
        diag_.error(s.main_module.pos, "'main' must be a dotted module name such as \"app.main\", found " +
                                           squote(*s.main_module.value));
        ok = false;
    }
    if (st.emit != "library" && s.main_module.has()) {
        child.main_module = *s.main_module.value;
        note("main_module");
    }
    // A binary has an entry function, and so does a shared library given a `main` (modules.md §6.6).
    // A library variant (a bundle) never gets `main`, so only emit = "shared" builds a library with an entry function.
    const bool entry_function =
        st.emit == "binary" ||
        (st.emit == "shared" && (s.main_module.has() || (given("main_module") && !cli_.main_module.empty())));
    if (entry_function && s.entry_name.has() && !s.entry_name.value->empty()) {
        child.entry_name = *s.entry_name.value;
        note("entry_name");
    } else if (!entry_function && s.entry_name.has() && !s.entry_name.value->empty() && interpolating()) {
        diag_.warning(s.entry_name.pos, "'entry-name' is ignored by " + st.label +
                                            ": only a binary, or a shared library with a 'main', has an entry "
                                            "function");
    }
    if (s.optimize.has()) {
        child.optimize = *s.optimize.value;
        note("optimize");
    }
    if (s.lto.has()) {
        child.flto = *s.lto.value;
        note("flto");
    }
    if (s.debug.has()) {
        child.debug = *s.debug.value;
        note("debug");
    }
    // A switch the command line only spells one way (--embed-source, --no-stdlib, --no-line-directives, --no-pch) has
    // no "off" form to render, so it is recorded only when the recipe turns it on; off is what the child holds anyway.
    if (s.embed_source.has() && *s.embed_source.value) {
        child.embed_source = true;
        note("embed_source");
    }
    if (s.no_stdlib.has() && *s.no_stdlib.value) {
        child.no_stdlib = true;
        note("no_stdlib");
    }
    if (s.refcount_opt.has()) {
        child.refcount_opt = *s.refcount_opt.value;
        note("refcount_opt");
    }
    if (s.store_effect_pins.has()) {
        child.store_effect_pins = *s.store_effect_pins.value;
        note("store_effect_pins");
    }
    if (s.native_numbers.has()) {
        child.native_numbers = *s.native_numbers.value;
        note("native_numbers");
    }
    if (s.noexcept_inference.has()) {
        child.noexcept_inference = *s.noexcept_inference.value;
        note("noexcept_inference");
    }
    if (s.forward_decl_imports.has()) {
        child.forward_decl_imports = *s.forward_decl_imports.value;
        note("forward_decl_imports");
    }
    if (s.rtti.has()) {
        child.rtti = *s.rtti.value;
        note("rtti");
    }
    if (s.line_directives.has() && !*s.line_directives.value) {
        child.no_line_directives = true;
        note("no_line_directives");
    }
    if (s.pch.has() && !*s.pch.value) {
        child.no_pch = true;
        note("no_pch");
    }
    // emit = "shared" is a shared library whatever `linkage` says, which a base recipe may set for its programs.
    if (s.linkage.has() && st.emit != "shared") {
        child.linkage = *s.linkage.value;
        note("linkage");
    }
    if (s.deploy.has() && !*s.deploy.value) {
        child.no_deploy = true;
        note("no_deploy");
    }
    if (s.bundle_id.has()) {
        if (!cli::is_bundle_id(*s.bundle_id.value)) {
            diag_.error(s.bundle_id.pos, "'bundle-id' must be a bundle identifier (letters, digits, '-' and '.', as in "
                                         "org.example.lib), found " + squote(*s.bundle_id.value));
            ok = false;
        }
        child.lib_bundle_id = *s.bundle_id.value;
        note("lib_bundle_id");
    }
    if (s.section_gc.has() && !*s.section_gc.value) {
        child.no_section_gc = true;
        note("no_section_gc");
    }
    if (s.sanitize.has()) {
        std::set<std::string> kinds;
        for (const Text& text : *s.sanitize.value) kinds.insert(text.value);
        child.sanitizers.assign(kinds.begin(), kinds.end());
        if (!child.sanitizers.empty()) note("sanitizers");  // `sanitize = []` only clears an earlier layer's list
    }
    if (s.stdlib_flavor.has()) {
        child.stdlib_flavor = *s.stdlib_flavor.value;
        note("stdlib_flavor");
    }
    if (s.jobs.has()) {
        child.jobs = static_cast<int>(*s.jobs.value);
        note("jobs");
    }
    if (s.lto_cache.has()) {
        if (s.lto_cache.value->off) {
            child.no_lto_cache = true;
            note("no_lto_cache");
        } else {
            child.lto_cache = recipe_path(s.lto_cache.value->path);
            note("lto_cache");
        }
    }
    if (s.cxx.has()) {
        child.cxx = recipe_tool(*s.cxx.value);
        note("cxx");
    }
    if (s.cc.has()) {
        child.cc = recipe_tool(*s.cc.value);
        note("cc");
    }
    if (s.ar.has()) {
        child.ar = recipe_tool(*s.ar.value);
        note("ar");
    }

    // What a recipe file names is the consumer's to resolve: once expanded, a path or a program with a directory must
    // be absolute, because a recipe ships no files and cannot name the consumer's tree.
    const auto require_absolute = [&](const std::string& value, Pos pos, std::string_view key) {
        if (pos.source == 0 || !interpolating()) return true;
        const fs::path path(value);
        if (path.is_absolute() || path.has_root_directory()) return true;
        diag_.error(pos, squote(key) + " " + squote(value) + " of a recipe is still relative after expansion: a recipe "
                             "ships no files, so it names a location through a variable the consumer defines");
        return false;
    };
    for (const Text& text : s.include_dirs) ok = require_absolute(text.value, text.pos, "include-dirs") && ok;
    const std::pair<const Setting<std::string>*, const char*> programs[] = {{&s.cxx, "cxx"}, {&s.cc, "cc"}, {&s.ar, "ar"}};
    for (const auto& [setting, key] : programs) {
        if (setting->has() && has_separator(*setting->value)) ok = require_absolute(*setting->value, setting->pos, key) && ok;
    }
    if (s.env_script.has() && !s.env_script.value->empty() && has_separator(s.env_script.value->front().value)) {
        ok = require_absolute(s.env_script.value->front().value, s.env_script.value->front().pos, "env-script") && ok;
    }

    const auto add_paths = [&](const std::vector<Text>& from, std::vector<std::string>& to, const char* field) {
        for (const Text& text : from) to.push_back(recipe_path(text.value));
        if (!from.empty()) note(field);
    };
    const auto add_values = [&](const std::vector<Text>& from, std::vector<std::string>& to, const char* field) {
        for (const Text& text : from) to.push_back(text.value);
        if (!from.empty()) note(field);
    };
    add_paths(s.libs, child.lib_paths, "lib_paths");
    add_paths(s.include_dirs, child.include_dirs, "include_dirs");
    add_paths(s.link_inputs, child.link_inputs, "link_inputs");
    add_paths(s.runtime_files, child.runtime_files, "runtime_files");
    add_paths(s.lib_search, child.lib_search, "lib_search");
    add_values(s.cflags, child.cflags, "cflags");
    add_values(s.cxxflags, child.cxxflags, "cxxflags");
    add_values(s.ccflags, child.ccflags, "ccflags");
    add_values(s.objcflags, child.objcflags, "objcflags");
    add_values(s.ldflags, child.ldflags, "ldflags");
    // A program's own link options (an entry point, a subsystem) that a shared library's link must not get.
    if (st.emit == "binary") add_values(s.binary_ldflags, child.ldflags, "ldflags");
    add_values(s.export_ldflags, child.export_ldflags, "export_ldflags");
    add_values(s.export_ccflags, child.export_ccflags, "export_ccflags");
    add_values(s.export_include_dirs, child.export_include_dirs, "export_include_dirs");   // not add_paths: the
                                                                                          // consumer's path
    for (const Text& text : s.extra_args) st.out.extra_args.push_back(text.value);

    for (const DefineEntry& define : s.defines) {
        if (define.kind == DefineEntry::Kind::Removed) continue;
        child.defines.push_back(define.kind == DefineEntry::Kind::Value ? define.name + "=" + define.value.value
                                                                        : define.name);
    }
    if (!child.defines.empty()) note("defines");
    for (const DefineEntry& define : s.export_defines) {
        if (define.kind == DefineEntry::Kind::Removed) continue;
        child.export_defines.push_back(define.kind == DefineEntry::Kind::Value ? define.name + "=" + define.value.value
                                                                               : define.name);
    }
    if (!child.export_defines.empty()) note("export_defines");
    if (s.strict_exports.has() && *s.strict_exports.value) {   // --strict-exports has no "off" spelling
        child.strict_exports = true;
        note("strict_exports");
    }

    if (s.lib_flavor.has()) child.lib_flavors.push_back(cli::LibFlavor{"", *s.lib_flavor.value});
    for (const NamedText& named : s.lib_flavors) {
        child.lib_flavors.push_back(cli::LibFlavor{named.name, named.value.value});
    }
    if (!child.lib_flavors.empty()) note("lib_flavors");

    if (s.env_script.has()) {
        std::vector<std::string>& script = st.out.env_script;
        for (const Text& text : *s.env_script.value) script.push_back(text.value);
        // A bare script name is looked up beside the project first, then on PATH.
        const bool verbatim = !interpolating() && contains_variable(script.front());
        if (!verbatim && (has_separator(script.front()) || (interpolating() && path_exists(root_ / script.front())))) {
            script.front() = from_root(script.front());
        }
    }
    if (s.vcvars.has()) st.out.vcvars = *s.vcvars.value;
    ResolvedVariant::VisualStudio& vs = st.out.visual_studio;
    if (s.vs_version.has()) vs.version = *s.vs_version.value;
    if (s.vs_platform.has()) vs.platform = *s.vs_platform.value;
    if (s.vs_working_dir.has()) vs.working_dir = recipe_path(*s.vs_working_dir.value);
    if (s.vs_args.has()) vs.args = *s.vs_args.value;
    if (s.vs_game_config.has()) vs.game_config = recipe_path(*s.vs_game_config.value);
    if (s.vs_gdk_edition.has()) vs.gdk_edition = *s.vs_gdk_edition.value;
    for (const NamedText& named : s.vs_env) vs.env.emplace_back(named.name, named.value.value);

    ok = lower_paths(st) && ok;
    ok = lower_sources(st) && ok;
    ok = lower_file_groups(st) && ok;
    return ok;
}

// `source-paths` and `inputs`.
bool Resolver::lower_paths(State& st) {
    const BuildSettings& s = st.s;
    cli::ParsedArgs& child = st.child;
    bool ok = true;

    std::vector<Text> source_paths = s.source_paths;
    if (source_paths.empty()) source_paths.push_back(Text{"src", st.where});
    for (const Text& text : source_paths) {
        const std::string path = recipe_path(text.value);
        if (interpolating() && !is_directory_path(path)) {
            diag_.error(text.pos, "source path " + squote(text.value) + " is not a directory (" + path +
                                      "); set 'source-paths' to the directories holding your modules");
            ok = false;
        }
        child.source_paths.push_back(path);
    }
    child.given.insert("source_paths");

    if (s.inputs.empty()) {
        child.inputs = child.source_paths;
        return ok;
    }
    for (const Text& input : s.inputs) {
        if (!interpolating() && contains_variable(input.value)) {
            child.inputs.push_back(input.value);
        } else if (!interpolating()) {
            child.inputs.push_back(looks_like_path(input.value) ? from_root(input.value) : input.value);
        } else if (looks_like_path(input.value) || path_exists(from_root(input.value))) {
            const std::string path = from_root(input.value);
            if (!path_exists(path)) {
                diag_.error(input.pos, "input " + squote(input.value) + " does not exist (" + path + ")");
                ok = false;
            }
            child.inputs.push_back(path);
        } else if (is_dotted_name(input.value)) {
            child.inputs.push_back(input.value);
        } else {
            diag_.error(input.pos, "input " + squote(input.value) + " is neither an existing path nor a dotted module "
                                   "name");
            ok = false;
        }
    }
    return ok;
}

// `sources`: patterns become the sorted files they match.
bool Resolver::lower_sources(State& st) {
    bool ok = true;
    std::set<std::string> seen;
    for (const Text& pattern : st.s.sources) {
        if (!interpolating()) {
            st.child.extra_sources.push_back(recipe_path(pattern.value));
            continue;
        }
        const std::vector<fs::path> matches = expand_glob(root_, pattern.value);
        if (matches.empty()) {
            diag_.error(pattern.pos, glob_has_wildcard(pattern.value) ? "'sources' pattern " + squote(pattern.value) +
                                                                       " matches no file"
                                                                 : "source file " + squote(pattern.value) +
                                                                       " does not exist");
            ok = false;
            continue;
        }
        for (const fs::path& match : matches) {
            if (!backend::source_language_for_path(match.string()).has_value()) {
                diag_.error(pattern.pos, squote(match.string()) + ", matched by 'sources' pattern " +
                                             squote(pattern.value) +
                                             ", is not a .c, .cpp, .cc, .cxx, .c++, .m or .mm file");
                ok = false;
            } else if (seen.insert(match.string()).second) {
                st.child.extra_sources.push_back(match.string());
            }
        }
    }
    if (!st.s.sources.empty()) st.child.given.insert("extra_sources");
    return ok;
}

// `file-groups`: the globs become project-root-absolute patterns; every pattern must select at least one source file.
bool Resolver::lower_file_groups(State& st) {
    bool ok = true;
    for (const FileGroupDecl& decl : st.groups) {
        cli::FileGroup group;
        for (const Text& glob : decl.globs) {
            if (interpolating()) {
                const std::vector<fs::path> matches = expand_glob(root_, glob.value);
                const bool selects_source = std::any_of(matches.begin(), matches.end(), [](const fs::path& match) {
                    return ends_with_py(match.string()) || backend::source_language_for_path(match.string()).has_value();
                });
                if (!selects_source) {
                    diag_.error(glob.pos, "file group pattern " + squote(glob.value) +
                                              " matches no .py, .c, .cpp, .cc, .cxx, .c++, .m or .mm file");
                    ok = false;
                    continue;
                }
            }
            group.globs.push_back(recipe_path(glob.value));
        }
        if (decl.optimize.has()) group.optimize = *decl.optimize.value;
        if (decl.lto.has()) group.lto = *decl.lto.value;
        if (decl.override_flags.has()) {
            group.replace_flags = true;
            for (const Text& flag : *decl.override_flags.value) group.flags.push_back(flag.value);
        }
        for (const Text& flag : decl.flags) group.flags.push_back(flag.value);
        st.child.file_groups.push_back(std::move(group));
    }
    if (!st.groups.empty()) st.child.given.insert("file_groups");
    return ok;
}

// A file group cannot turn LTO on in a build that is not LTO: its bitcode object would land in a library archive the
// bundle records as non-LTO. Checked on the final options, so a `-flto` on the command line counts.
bool Resolver::check_file_group_lto(const State& st) {
    bool ok = true;
    for (const FileGroupDecl& decl : st.groups) {
        if (decl.lto.has() && *decl.lto.value && !st.child.flto) {
            diag_.error(decl.lto.pos, "a file group cannot set lto = true in " + st.label +
                                          ", which is not built with lto = true: the group's objects would be bitcode "
                                          "in an archive that is recorded as non-LTO");
            ok = false;
        }
    }
    return ok;
}

// The command line overrides the recipe: scalars replace, lists append, `-D` and `--lib-flavor` merge per key. The
// project-only options and the ones project mode sets itself per backend never reach the child.
bool Resolver::apply_cli(State& st) {
    cli::ParsedArgs& child = st.child;
    const auto note = [&](const char* field) { child.given.insert(field); };

    pass(st, "check", &cli::ParsedArgs::check);
    pass(st, "compile_only", &cli::ParsedArgs::compile_only);
    pass(st, "error_format", &cli::ParsedArgs::error_format);
    pass(st, "clean", &cli::ParsedArgs::clean);
    pass(st, "verbose", &cli::ParsedArgs::verbose);
    pass(st, "rebuild_pch", &cli::ParsedArgs::rebuild_pch);
    pass(st, "ast_bridge", &cli::ParsedArgs::ast_bridge);
    pass(st, "jobs", &cli::ParsedArgs::jobs);
    pass(st, "embed_source", &cli::ParsedArgs::embed_source);
    pass(st, "no_stdlib", &cli::ParsedArgs::no_stdlib);
    pass(st, "no_pch", &cli::ParsedArgs::no_pch);
    pass(st, "no_deploy", &cli::ParsedArgs::no_deploy);
    pass(st, "lib_bundle_id", &cli::ParsedArgs::lib_bundle_id);
    pass(st, "linkage", &cli::ParsedArgs::linkage);
    pass(st, "no_line_directives", &cli::ParsedArgs::no_line_directives);
    pass(st, "no_section_gc", &cli::ParsedArgs::no_section_gc);
    pass(st, "refcount_opt", &cli::ParsedArgs::refcount_opt);
    pass(st, "store_effect_pins", &cli::ParsedArgs::store_effect_pins);
    pass(st, "native_numbers", &cli::ParsedArgs::native_numbers);
    pass(st, "noexcept_inference", &cli::ParsedArgs::noexcept_inference);
    pass(st, "forward_decl_imports", &cli::ParsedArgs::forward_decl_imports);
    pass(st, "rtti", &cli::ParsedArgs::rtti);
    pass(st, "debug", &cli::ParsedArgs::debug);
    pass(st, "flto", &cli::ParsedArgs::flto);
    pass(st, "optimize", &cli::ParsedArgs::optimize);
    pass(st, "stdlib_flavor", &cli::ParsedArgs::stdlib_flavor);
    pass(st, "sanitizers", &cli::ParsedArgs::sanitizers);  // replaces: the set decides the flavor

    if (given("emit")) {
        // `--emit wheel|umbrella-wheel` selects what project mode produces; the child still builds the recipe's emit.
        if (cli_.emit == "cpp" || one_of(cli_.emit, {"binary", "library", "static", "shared"})) {
            child.emit = cli_.emit;
            note("emit");
            note("compile_only");
        }
    }
    if (given("main_module") && !cli_.main_module.empty()) {
        child.main_module = cli_.main_module;
        note("main_module");
    }
    if (given("entry_name") && !cli_.entry_name.empty()) {
        if (st.emit == "binary" || (st.emit == "shared" && !child.main_module.empty())) {
            child.entry_name = cli_.entry_name;
            note("entry_name");
        } else if (interpolating()) {
            diag_.warning(st.where, "--entry-name is ignored by " + st.label +
                                        ": only a binary, or a shared library with a 'main', has an entry function");
        }
    }
    // The two spellings of the LTO cache replace each other: the command line's choice wins over the recipe's, and
    // the other option no longer counts as set.
    if (given("no_lto_cache") && cli_.no_lto_cache) {
        child.no_lto_cache = true;
        child.lto_cache.clear();
        child.given.erase("lto_cache");
        note("no_lto_cache");
    } else if (given("lto_cache")) {
        child.lto_cache = cli_.lto_cache.empty() ? cli_.lto_cache : from_cwd(cli_.lto_cache);
        child.no_lto_cache = false;
        child.given.erase("no_lto_cache");
        note("lto_cache");
    }
    if (given("cxx") && !cli_.cxx.empty()) {
        child.cxx = tool_from_cwd(cli_.cxx);
        note("cxx");
    }
    if (given("cc") && !cli_.cc.empty()) {
        child.cc = tool_from_cwd(cli_.cc);
        note("cc");
    }
    if (given("ar") && !cli_.ar.empty()) {
        child.ar = tool_from_cwd(cli_.ar);
        note("ar");
    }

    append_values(st, "source_paths", &cli::ParsedArgs::source_paths, true);
    append_values(st, "lib_paths", &cli::ParsedArgs::lib_paths, true);
    append_values(st, "native_archives", &cli::ParsedArgs::native_archives, true);
    append_values(st, "include_dirs", &cli::ParsedArgs::include_dirs, true);
    append_values(st, "extra_sources", &cli::ParsedArgs::extra_sources, true);
    append_values(st, "link_inputs", &cli::ParsedArgs::link_inputs, true);
    append_values(st, "runtime_files", &cli::ParsedArgs::runtime_files, true);
    append_values(st, "lib_search", &cli::ParsedArgs::lib_search, true);
    append_values(st, "cxxflags", &cli::ParsedArgs::cxxflags, false);
    append_values(st, "ldflags", &cli::ParsedArgs::ldflags, false);
    append_values(st, "ccflags", &cli::ParsedArgs::ccflags, false);
    append_values(st, "cflags", &cli::ParsedArgs::cflags, false);
    append_values(st, "objcflags", &cli::ParsedArgs::objcflags, false);
    append_values(st, "export_ldflags", &cli::ParsedArgs::export_ldflags, false);
    append_values(st, "export_ccflags", &cli::ParsedArgs::export_ccflags, false);
    append_values(st, "export_include_dirs", &cli::ParsedArgs::export_include_dirs, false);
    pass(st, "strict_exports", &cli::ParsedArgs::strict_exports);
    if (given("export_defines")) {
        for (const std::string& define : cli_.export_defines) cli::add_define(child.export_defines, define);
        note("export_defines");
    }

    if (given("defines")) {
        const auto name_of = [](const std::string& define) { return define.substr(0, define.find('=')); };
        for (const std::string& define : cli_.defines) {
            const auto it = std::find_if(child.defines.begin(), child.defines.end(), [&](const std::string& existing) {
                return name_of(existing) == name_of(define);
            });
            if (it != child.defines.end()) {
                *it = define;
            } else {
                child.defines.push_back(define);
            }
        }
        note("defines");
    }
    if (given("file_groups")) {  // after the recipe's groups, so a command-line group wins per setting
        for (cli::FileGroup group : cli_.file_groups) {
            for (std::string& glob : group.globs) glob = from_cwd(glob);
            child.file_groups.push_back(std::move(group));
        }
        note("file_groups");
    }
    if (given("lib_flavors")) {
        for (const cli::LibFlavor& flavor : cli_.lib_flavors) {
            const auto it = std::find_if(child.lib_flavors.begin(), child.lib_flavors.end(),
                                         [&](const cli::LibFlavor& existing) { return existing.lib == flavor.lib; });
            if (it != child.lib_flavors.end()) {
                *it = flavor;
            } else {
                child.lib_flavors.push_back(flavor);
            }
        }
        note("lib_flavors");
    }

    if (st.emit == "binary" && child.main_module.empty() && child.emit != "cpp") {
        diag_.error(st.where, st.label + " is a binary but has no 'main': name its entry module");
        return false;
    }
    return check_file_group_lto(st);
}

// The library's canonical version: `--lib-version` (the literal `git` asks for the work tree's git version), else
// natpy's own for `version-source = "compiler"`, else the git version for `version-source = "git"`, else the static
// `[project].version`; then `--require-tag`'s gate on the result. nullopt when there is none, after reporting why once
// when `required`.
std::optional<std::string> Resolver::library_version(bool required) {
    if (!version_computed_) {
        version_computed_ = true;
        std::string text;
        std::string source;
        Pos pos = project_.project.pos;
        bool from_git = false;
        const std::string_view configured =
            project_.version_source.has() ? std::string_view(*project_.version_source.value) : std::string_view();
        if (given("lib_version") && !cli_.lib_version.empty()) {
            from_git = cli_.lib_version == "git";
            text = cli_.lib_version;
            source = "--lib-version";
            pos = {};
        } else if (configured == "compiler") {
            text = options_.compiler_version;
            source = "natpy's own version";
            pos = project_.version_source.pos;
        } else if (configured == "git") {
            from_git = true;
            source = "version-source = \"git\"";
            pos = project_.version_source.pos;
        } else if (project_.project.version.has()) {
            text = *project_.project.version.value;
            source = "[project] version";
            pos = project_.project.version.pos;
        }
        if (from_git) {
            text.clear();
            if (!options_.git_describe) {
                version_error_pos_ = pos;
                version_error_ = "the version cannot be taken from git here: no git hook is available";
            } else {
                std::string error;
                std::string warning;
                const std::optional<std::string> described = options_.git_describe(project_.root, error, warning);
                if (!warning.empty()) diag_.warning(pos, warning);
                if (described.has_value()) {
                    text = *described;
                } else {
                    version_error_pos_ = pos;
                    version_error_ = error;
                }
            }
        }
        if (text.empty()) {
            if (version_error_.empty()) {
                version_error_pos_ = pos;
                if (configured == "compiler") {
                    version_error_ = "version-source = \"compiler\" needs natpy's own version, which is unknown";
                } else if (project_.project.dynamic_version) {
                    version_error_ = "the version of the library is dynamic: pass --lib-version (a version, or git), "
                                     "or set version-source = \"compiler\" or \"git\"";
                } else {
                    version_error_ = "a library needs a version: set 'version' in [project], or pass --lib-version";
                }
            }
        } else {
            std::string error;
            if (const std::optional<package::Version> parsed = package::parse_version(text, &error)) {
                version_ = package::to_string(*parsed);
            } else {
                version_error_pos_ = pos;
                version_error_ = source + " " + squote(text) + " is not a PEP 440 version: " + error;
            }
        }
        if (version_.has_value() && !options_.require_tag.empty()) {
            if (const std::optional<std::string> mismatch =
                    package::release_tag_mismatch(*version_, options_.require_tag)) {
                version_error_pos_ = {};
                version_error_ = "--require-tag: " + *mismatch;
                version_.reset();
            }
        }
    }
    if (!version_.has_value() && required && !version_reported_) {
        version_reported_ = true;
        diag_.error(version_error_pos_, version_error_);
    }
    return version_;
}

// Everything derived from the final options: backends, flavor, names, version, uv arguments and paths.
bool Resolver::finish(State& st) {
    ResolvedVariant& out = st.out;
    cli::ParsedArgs& child = st.child;
    const BuildSettings& s = st.s;
    bool ok = true;
    const bool library = st.emit == "library";

    // --- backends
    if (given("no_gc") && cli_.no_gc) {
        out.backends = {"no_gc"};
    } else if (s.backends.has()) {
        for (const Text& text : *s.backends.value) out.backends.push_back(text.value);
    } else {
        out.backends = library ? std::vector<std::string>{"gc", "no_gc"} : std::vector<std::string>{"gc"};
    }
    if (!library && out.backends.size() > 1) {
        diag_.error(s.backends.pos, st.label + " builds one " + st.emit +
                                        ", so 'backends' must name a single memory-model backend");
        ok = false;
    }

    // --- flavor: the id of the merged flags, as the child natpy will derive it
    out.flavor = driver::flavor_id(cli::build_config(child));

    // --- names and version (a type check or a C++-only run produces no bundle, so it needs no version)
    out.lib_name = given("lib_name") && !cli_.lib_name.empty() ? cli_.lib_name : project_.derived.lib_name;
    const bool produces_bundle = !(given("check") && cli_.check) && !(given("compile_only") && cli_.compile_only);
    const std::optional<std::string> version = library_version(library && produces_bundle);
    if (library && produces_bundle && !version.has_value()) ok = false;
    out.version = version.value_or("");
    // A shared object names its export macro and C entry points after the library (shared-libraries.md).
    if (st.emit == "shared") {
        if (!is_identifier(out.lib_name)) {
            diag_.error(project_.lib_name.has() ? project_.lib_name.pos : project_.project.name.pos,
                        "the library name " + squote(out.lib_name) +
                            " is not an identifier; set 'lib-name' in [tool.natpy]");
            ok = false;
        }
        child.lib_name = out.lib_name;
        child.given.insert("lib_name");
    }
    if (library) {
        if (!is_identifier(out.lib_name)) {
            diag_.error(project_.lib_name.has() ? project_.lib_name.pos : project_.project.name.pos,
                        "the library name " + squote(out.lib_name) +
                            " is not an identifier; set 'lib-name' in [tool.natpy]");
            ok = false;
        }
        child.lib_name = out.lib_name;
        child.given.insert("lib_name");
        if (version.has_value()) {
            child.lib_version = *version;
            child.given.insert("lib_version");
        }
        child.lib_distribution = given("lib_distribution") && !cli_.lib_distribution.empty() ? cli_.lib_distribution
                                                                                              : out.dist;
        child.given.insert("lib_distribution");
        std::string payload = out.dist + "-" + out.extra;
        if (!out.wheel_group.has_value()) {
            payload += "-" + out.flavor;
        } else {
            if (!out.wheel_group->empty()) payload += "-" + *out.wheel_group;
            if (out.flavor.ends_with("-shared")) payload += "-shared";
        }
        out.payload_dist = package::normalize_name(payload);
        if (st.decl != nullptr) out.files = st.decl->files;
        out.flavor_extra = package::normalize_name(out.extra + "-" + out.flavor);
        if (version.has_value()) {
            out.payload_wheel = package::wheel_escape(out.payload_dist) + "-" + *version + "-py3-none-any.whl";
        }
    }

    // --- uv: the extra that selects this flavor of the target when the project declares one, else the target's
    const std::string flavor_key = package::normalize_name(out.extra + "-" + out.flavor);
    const std::string* const sync_keys[] = {&flavor_key, &out.extra};
    for (const std::string* key : sync_keys) {
        const bool declared = std::any_of(project_.project.optional_dependencies.begin(),
                                          project_.project.optional_dependencies.end(),
                                          [&](const OptionalDependencyGroup& group) {
                                              return package::normalize_extra(group.extra) == *key;
                                          });
        if (declared) {
            out.uv_sync_args = {"--extra", *key};
            break;
        }
    }

    // --- paths (project mode owns the child's -o, --out-dir and --cache-dir: `--out-dir` here names the root of the
    // build tree, each backend's emitted C++ and cache live below it)
    if (given("out_dir") && !cli_.out_dir.empty()) {
        out.out_dir = from_cwd(cli_.out_dir);
    } else if (st.out_dir.has()) {
        out.out_dir = recipe_path(*st.out_dir.value);
    } else {
        out.out_dir = normalized(root_ / "build" / "natpy").string();
    }
    out.build_dir = (fs::path(out.out_dir) / out.name).string();

    if (!st.wheel_emit && given("output") && !cli_.output.empty()) {
        out.output = from_cwd(cli_.output);
    } else if (s.output.has()) {
        out.output = recipe_path(*s.output.value);
    } else if (library) {
        out.output = out.build_dir;
    } else if (st.emit == "shared") {
        // The library's own file name (shared-libraries.md §3b); the no_gc backend's carries `_no_gc` (project_mode).
        // The toolchain setting names a Windows compiler; the target decides whether the build is one. cl.exe and
        // clang-cl both name the library the MSVC way.
        const driver::ObjectFormat format = driver::object_format_for(st.target);
        const bool msvc =
            (st.toolchain == "msvc" || st.toolchain == "clang-cl") && format == driver::ObjectFormat::Coff;
        out.output = (fs::path(out.build_dir) /
                      driver::shared_library_names(format, msvc, out.lib_name, driver::apple_embedded_target(st.target))
                          .dso)
                         .string();
    } else {
        // A binary is named after the project's bundle name (project-config.md section 4.1); a Windows or Xbox target
        // (COFF) runs only from a file named *.exe, so the default carries the suffix.
        const std::string suffix =
            st.emit == "binary" && driver::object_format_for(st.target) == driver::ObjectFormat::Coff ? ".exe" : "";
        out.output = (fs::path(out.build_dir) / (project_.derived.lib_name + suffix)).string();
    }
    const fs::path relative = fs::path(out.output).lexically_relative(root_);
    out.output_rel = (relative.empty() ? fs::path(out.output) : relative).generic_string();

    if (st.wheel_emit && given("output") && !cli_.output.empty()) {
        out.wheel_dir = from_cwd(cli_.output);
    } else if (st.wheel_dir.has()) {
        out.wheel_dir = recipe_path(*st.wheel_dir.value);
    } else {
        out.wheel_dir = normalized(root_ / "dist").string();
    }

    if (!venv_computed_) {
        venv_computed_ = true;
        venv_ = named_venv(project_, cli_, interpolating(), diag_);
    }
    if (venv_.has_value()) {
        out.venv = *venv_;
    } else {
        ok = false;
    }
    return check_venv_outside_inputs(st) && ok;
}

// natpy compiles every .py file below an input directory, so a virtual environment inside one would have all its
// installed packages compiled as project modules. Which environment project mode ends up using is the caller's
// discovery (project-config.md: --venv, `venv`, UV_PROJECT_ENVIRONMENT, <root>/.venv, VIRTUAL_ENV, natpy's own);
// every candidate that exists is checked here, the explicitly configured one even when it does not exist yet.
bool Resolver::check_venv_outside_inputs(const State& st) {
    if (!interpolating()) return true;
    std::vector<fs::path> input_dirs;
    for (const std::string& input : st.child.inputs) {
        // Dotted module names are not paths; every path input was made absolute.
        const fs::path path(input);
        if (path.is_absolute() && is_directory_path(path)) input_dirs.push_back(normalized(path));
    }
    if (input_dirs.empty()) return true;

    struct Candidate {
        fs::path path;
        Pos pos;
        bool configured;
    };
    std::vector<Candidate> candidates;
    if (!st.out.venv.empty()) {
        const bool from_file = !(given("venv") && !cli_.venv.empty()) && project_.venv.has();
        candidates.push_back({normalized(fs::path(st.out.venv)), from_file ? project_.venv.pos : Pos{}, true});
    }
    if (const std::optional<std::string> uv = process_env("UV_PROJECT_ENVIRONMENT"); uv.has_value() && !uv->empty()) {
        candidates.push_back({fs::path(from_root(*uv)), st.where, false});
    }
    candidates.push_back({root_ / ".venv", st.where, false});
    if (const std::optional<std::string> active = process_env("VIRTUAL_ENV"); active.has_value() && !active->empty()) {
        candidates.push_back({normalized(fs::path(*active)), st.where, false});
    }

    bool ok = true;
    std::set<std::string> reported;
    for (const Candidate& candidate : candidates) {
        if (!candidate.configured && !is_directory_path(candidate.path)) continue;
        if (!reported.insert(candidate.path.string()).second) continue;
        for (const fs::path& input : input_dirs) {
            const fs::path relative = candidate.path.lexically_relative(input);
            if (relative.empty() || *relative.begin() == "..") continue;
            diag_.error(candidate.pos, "the virtual environment " + squote(candidate.path.string()) +
                                           " is inside the input directory " + squote(input.string()) +
                                           ": natpy would compile every package installed in it; keep the "
                                           "environment outside the inputs, or narrow 'inputs'");
            ok = false;
            break;
        }
    }
    return ok;
}

}  // namespace

// ---------------------------------------------------------------------------------------------------------------
// Public interface
// ---------------------------------------------------------------------------------------------------------------

diagnostics::Diagnostic config_diagnostic(diagnostics::Severity severity, const std::string& file, Pos pos,
                                          std::string message) {
    diagnostics::SourceSpan span(file);
    if (pos.line > 0) {
        span.line = pos.line;
        if (pos.column > 0) span.column = pos.column;
    }
    return diagnostics::Diagnostic(severity, diagnostics::Stage::Config, std::move(message), std::move(span));
}

// Neither of the two discovery functions below has a diagnostic sink, so a failure they cannot express (a path the
// Windows ANSI code page cannot hold makes fs::path::string() throw) reads as "nothing found".
std::string find_project_file(const std::string& start_dir) {
    try {
        std::error_code ec;
        fs::path dir = fs::absolute(fs::path(start_dir.empty() ? "." : start_dir), ec).lexically_normal();
        if (ec) return {};
        // A trailing separator ("C:\\work\\") makes the last component empty: drop it so each directory is visited
        // once.
        if (!dir.has_filename() && dir != dir.root_path()) dir = dir.parent_path();
        while (!dir.empty()) {
            const fs::path candidate = dir / "pyproject.toml";
            if (fs::is_regular_file(natpy::driver::extended_path(candidate), ec)) return candidate.string();
            const fs::path parent = dir.parent_path();
            if (parent == dir) break;
            dir = parent;
        }
    } catch (const std::exception&) {
    }
    return {};
}

bool declares_tool_natpy(const std::string& file, std::string* syntax_error) {
    try {
        const std::optional<std::string> text = read_file(file);
        if (!text.has_value()) {
            if (syntax_error != nullptr) *syntax_error = "cannot read '" + file + "'";
            return false;
        }
        const toml::table document = toml::parse(*text, file);
        return document["tool"]["natpy"].is_table();
    } catch (const toml::parse_error& error) {
        if (syntax_error != nullptr) {
            const toml::source_position at = error.source().begin;
            *syntax_error = std::string(error.description()) + " (line " + std::to_string(at.line) + ", column " +
                            std::to_string(at.column) + ")";
        }
        return false;
    } catch (const std::exception& error) {
        if (syntax_error != nullptr) *syntax_error = std::string("cannot read '") + file + "': " + error.what();
        return false;
    }
}

namespace {

// A path with characters the Windows ANSI code page lacks makes fs::path::string() throw; the model reports it as a
// configuration error instead of letting the exception end natpy.
template <typename Result, typename Body>
std::optional<Result> guarded(const std::string& file, diagnostics::DiagnosticSink& diagnostics, Body&& body) {
    try {
        return body();
    } catch (const std::exception& error) {
        diagnostics.push_back(config_diagnostic(diagnostics::Severity::Error, file, {},
                                                std::string("unexpected failure: ") + error.what()));
        return std::nullopt;
    }
}

std::optional<ProjectFile> read_project(const std::string& file, diagnostics::DiagnosticSink& diagnostics);

}  // namespace

std::optional<ProjectFile> load_project(const std::string& file, diagnostics::DiagnosticSink& diagnostics) {
    return guarded<ProjectFile>(file, diagnostics, [&] { return read_project(file, diagnostics); });
}

namespace {

std::optional<ProjectFile> read_project(const std::string& file, diagnostics::DiagnosticSink& diagnostics) {
    ProjectFile project;
    std::error_code ec;
    const fs::path absolute = fs::absolute(fs::path(file), ec);
    project.file = ec ? file : absolute.string();
    project.root = normalized(fs::path(project.file).parent_path()).string();
    project.sources = {project.file};
    Diag d(project.file, project.sources, diagnostics);

    const std::optional<std::string> text = read_file(project.file);
    if (!text.has_value()) {
        d.error({}, "cannot read " + squote(project.file));
        return std::nullopt;
    }
    toml::table document;
    try {
        document = toml::parse(*text, project.file);
    } catch (const toml::parse_error& error) {
        d.error(pos_of(error.source()), "invalid TOML: " + std::string(error.description()));
        return std::nullopt;
    }

    const toml::node* tool_node = document.get("tool");
    const toml::table* tool = tool_node != nullptr ? tool_node->as_table() : nullptr;
    const toml::node* natpy_node = tool != nullptr ? tool->get("natpy") : nullptr;
    if (natpy_node == nullptr) {
        d.error({}, "there is no [tool.natpy] table: this file does not configure a NatPy project");
        return std::nullopt;
    }
    const toml::table* natpy = natpy_node->as_table();
    if (natpy == nullptr) {
        d.error(pos_of(natpy_node->source()),
                "'natpy' must be a table ([tool.natpy]), found " + std::string(kind_of(*natpy_node)));
        return std::nullopt;
    }

    if (const toml::node* build_system = document.get("build-system")) {
        d.warning(pos_of(build_system->source()),
                  "[build-system] is not used by NatPy projects; remove it and set `package = false` under [tool.uv] "
                  "so uv does not try to build the project as a Python package");
    }

    const toml::node* project_node = document.get("project");
    if (project_node != nullptr) {
        if (const toml::table* project_table = project_node->as_table()) {
            read_project_table(d, fs::path(project.root), *project_table, pos_of(project_node->source()),
                               project.project);
        } else {
            d.error(pos_of(project_node->source()),
                    "'project' must be a table ([project]), found " + std::string(kind_of(*project_node)));
        }
    }

    // [dependency-groups] belongs to uv; only the requirement strings matter here (the distributions a recipe may come
    // from), and an entry or a table that is not what uv expects is uv's to report.
    if (const toml::node* groups_node = document.get("dependency-groups")) {
        if (const toml::table* groups = groups_node->as_table()) {
            for (const Field& group : fields_of(*groups)) {
                const toml::array* entries = group.node->as_array();
                if (entries == nullptr) continue;
                for (const toml::node& element : *entries) {
                    if (const toml::value<std::string>* text = element.as_string()) {
                        project.group_requirements.push_back(Text{text->get(), pos_of(element.source())});
                    }
                }
            }
        }
    }

    read_recipe_table(d, *natpy, project, nullptr);
    // Reported after the located errors: a file with a typo in [tool.natpy] should lead with the typo.
    if (project_node == nullptr) {
        d.error({}, "there is no [project] table: the project name is needed for wheel and library names");
    }
    if (d.errors() > 0) return std::nullopt;

    check_project(d, project);
    if (d.errors() > 0) return std::nullopt;
    return project;
}

std::optional<ResolvedVariant> resolve_one(const ProjectFile& project, const std::string& variant,
                                           const cli::ParsedArgs& cli, const ResolveOptions& options,
                                           diagnostics::DiagnosticSink& diagnostics) {
    Diag diag(project.file, project.sources, diagnostics);
    const VariantDecl* decl = nullptr;
    if (!variant.empty()) {
        decl = find_variant(project, variant);
        if (decl == nullptr) {
            diag.error({}, "unknown variant " + squote(variant) + " " + defined_variants(project));
            return std::nullopt;
        }
    }
    const bool wheel_emit = cli.given.count("emit") != 0 && (cli.emit == "wheel" || cli.emit == "umbrella-wheel");
    Resolver resolver(project, cli, options, diag, wheel_emit);
    return resolver.resolve(decl);
}

std::optional<std::vector<ResolvedVariant>> resolve_every(const ProjectFile& project, const cli::ParsedArgs& cli,
                                                          const ResolveOptions& options,
                                                          diagnostics::DiagnosticSink& diagnostics);

}  // namespace

std::optional<ResolvedVariant> resolve_variant(const ProjectFile& project, const std::string& variant,
                                               const cli::ParsedArgs& cli, const ResolveOptions& options,
                                               diagnostics::DiagnosticSink& diagnostics) {
    return guarded<ResolvedVariant>(project.file, diagnostics,
                                    [&] { return resolve_one(project, variant, cli, options, diagnostics); });
}

namespace {

// ---------------------------------------------------------------------------------------------------------------
// Recipe files of other distributions
// ---------------------------------------------------------------------------------------------------------------

template <typename T>
void stamp(Setting<T>& setting, int source) {
    setting.pos.source = source;
}
void stamp(Setting<std::vector<Text>>& setting, int source) {
    setting.pos.source = source;
    if (setting.has()) {
        for (Text& text : *setting.value) text.pos.source = source;
    }
}
void stamp(std::vector<Text>& texts, int source) {
    for (Text& text : texts) text.pos.source = source;
}
void stamp(std::vector<DefineEntry>& defines, int source) {
    for (DefineEntry& define : defines) {
        define.pos.source = source;
        define.value.pos.source = source;
    }
}
void stamp(std::vector<NamedText>& named, int source) {
    for (NamedText& entry : named) {
        entry.pos.source = source;
        entry.value.pos.source = source;
    }
}

// Marks every position of a recipe read from file number `source` of ProjectFile::sources. It lists every member of
// BuildSettings, like merge_settings.
void stamp_recipe(RecipeDecl& recipe, int source) {
    recipe.pos.source = source;
    stamp(recipe.inherits, source);
    stamp(recipe.publish, source);
    BuildSettings& s = recipe.settings;
    stamp(s.emit, source);
    stamp(s.main_module, source);
    stamp(s.entry_name, source);
    stamp(s.output, source);
    stamp(s.target, source);
    stamp(s.windows_toolchain, source);
    stamp(s.linkage, source);
    stamp(s.deploy, source);
    stamp(s.bundle_id, source);
    stamp(s.cxx, source);
    stamp(s.cc, source);
    stamp(s.ar, source);
    stamp(s.optimize, source);
    stamp(s.lto, source);
    stamp(s.debug, source);
    stamp(s.embed_source, source);
    stamp(s.no_stdlib, source);
    stamp(s.refcount_opt, source);
    stamp(s.store_effect_pins, source);
    stamp(s.native_numbers, source);
    stamp(s.noexcept_inference, source);
    stamp(s.forward_decl_imports, source);
    stamp(s.rtti, source);
    stamp(s.line_directives, source);
    stamp(s.pch, source);
    stamp(s.section_gc, source);
    stamp(s.strict_exports, source);
    stamp(s.sanitize, source);
    stamp(s.backends, source);
    stamp(s.stdlib_flavor, source);
    stamp(s.lto_cache, source);
    stamp(s.jobs, source);
    stamp(s.env_script, source);
    stamp(s.vcvars, source);
    stamp(s.lib_flavor, source);
    for (std::vector<Text>* list :
         {&s.source_paths, &s.inputs, &s.libs, &s.include_dirs, &s.link_inputs, &s.lib_search, &s.sources, &s.cflags,
          &s.cxxflags, &s.ccflags, &s.objcflags, &s.ldflags, &s.extra_args, &s.export_ldflags, &s.export_ccflags,
          &s.export_include_dirs, &s.runtime_files, &s.binary_ldflags}) {
        stamp(*list, source);
    }
    stamp(s.defines, source);
    stamp(s.export_defines, source);
    stamp(s.env, source);
    stamp(s.lib_flavors, source);
}

struct RecipeFileContent {
    std::string version;
    std::string natpy_version;
    std::vector<RecipeDecl> recipes;
};

// Reads the text of a recipe file in the strict scope of a recipe file: the header table, then one table per recipe
// holding the keys of the recipe allowlist. Everything wrong is reported to `d`, at positions of the file; false when
// anything was.
bool read_recipe_file(Diag& d, const std::string& path, const std::string& text, const std::string& dist,
                      RecipeFileContent& out) {
    toml::table document;
    try {
        document = toml::parse(text, path);
    } catch (const toml::parse_error& error) {
        d.error(pos_of(error.source()), "invalid TOML: " + std::string(error.description()));
        return false;
    }
    const int errors_before = d.errors();
    bool has_header = false;
    for (const Field& f : fields_of(document)) {
        if (f.name == "natpy-recipes") {
            has_header = true;
            const toml::table* header = expect_table(d, f, "a table");
            if (header == nullptr) continue;
            bool has_schema = false;
            bool has_version = false;
            for (const Field& entry : fields_of(*header)) {
                if (entry.name == "schema-version") {
                    has_schema = true;
                    const toml::value<std::int64_t>* number = entry.node->as_integer();
                    if (number == nullptr) {
                        d.error(entry.pos, "'schema-version' must be an integer, found " + std::string(kind_of(*entry.node)));
                    } else if (number->get() != kRecipeFileSchema) {
                        d.error(entry.pos, "recipe file schema " + std::to_string(number->get()) +
                                               " is not the one this natpy reads (" + std::to_string(kRecipeFileSchema) +
                                               ")");
                    }
                } else if (entry.name == "dist" || entry.name == "version" || entry.name == "natpy-version") {
                    std::string value;
                    if (!expect_string(d, entry, value)) continue;
                    if (entry.name == "dist" && package::normalize_name(value) != dist) {
                        d.error(entry.pos, "the file is the recipe file of " + squote(value) + ", not of " + squote(dist));
                    } else if (entry.name == "version") {
                        has_version = true;
                        out.version = value;
                    } else if (entry.name == "natpy-version") {
                        out.natpy_version = value;
                    }
                } else {
                    d.error(entry.key_pos, unknown_key_message(entry.name, "[natpy-recipes]",
                                                               {"schema-version", "dist", "version", "natpy-version"}));
                }
            }
            if (!has_schema) d.error(f.pos, "[natpy-recipes] has no 'schema-version'");
            if (!has_version) d.error(f.pos, "[natpy-recipes] has no 'version'");
        } else if (f.name == "recipes") {
            const toml::table* table = expect_table(d, f, "a table of recipes");
            if (table == nullptr) continue;
            for (const Field& entry : fields_of(*table)) {
                if (!is_variant_name(entry.name)) {
                    d.error(entry.key_pos, "recipe name " + squote(entry.name) + " must consist of letters, digits, '_' and '-'");
                    continue;
                }
                const toml::table* body = entry.node->as_table();
                if (body == nullptr) {
                    d.error(entry.pos, "recipe " + squote(entry.name) + " must be a table, found " + kind_of(*entry.node));
                    continue;
                }
                RecipeDecl recipe;
                recipe.name = entry.name;
                recipe.pos = entry.pos;
                read_recipe_decl_table(d, *body, recipe, true);
                check_published_settings(recipe.settings, [&](Pos pos, const std::string& message) {
                    d.error(pos, "recipe " + squote(recipe.name) + ": " + message);
                });
                out.recipes.push_back(std::move(recipe));
            }
        } else {
            d.error(f.key_pos, unknown_key_message(f.name, "a recipe file", {"natpy-recipes", "recipes"}));
        }
    }
    if (!has_header) d.error({}, "the file has no [natpy-recipes] table");
    return d.errors() == errors_before;
}

std::string reference_to(const std::string& dist, const std::string& name) { return dist.empty() ? name : dist + ":" + name; }

// What `uv` command installs (or reinstalls) a distribution: the stdlib comes with the compiler's dependency group.
std::string sync_command(const std::string& dist) { return dist == "natpy-stdlib" ? "uv sync --group natpy" : "uv sync"; }
std::string reinstall_command(const std::string& dist) { return "uv sync --reinstall-package " + dist; }

int attach_all(ProjectFile& project, const RecipeLocator& locate, const std::string& compiler_version,
               const std::vector<ExternalRecipeRef>& refs, DiagnosticSink& sink) {
    project.external_recipes.clear();
    if (refs.empty()) return 0;

    Diag d(project.file, project.sources, sink);
    bool resolve_failed = false;
    const auto resolve_error = [&](Pos pos, std::string message) {
        diagnostics::Diagnostic diagnostic = config_diagnostic(Severity::Error, project.file_of(pos), pos, std::move(message));
        diagnostic.stage = diagnostics::Stage::Resolve;
        sink.push_back(std::move(diagnostic));
        resolve_failed = true;
    };

    // The distributions to read: the ones the references name, then the ones the recipes they use build on. A recipe
    // that nothing uses is read with its file but does not bring its parent's distribution in.
    struct Pending {
        std::string dist;
        Pos pos;   // the reference in the project that led here
    };
    struct Use {
        std::string name;
        Pos pos;
    };
    std::vector<Pending> queue;
    std::set<std::string> queued;
    std::set<std::string> loaded;
    std::map<std::string, std::vector<Use>> waiting;   // uses of a distribution that is queued but not read yet
    std::set<std::pair<std::string, std::string>> used;
    std::function<void(const std::string&, const std::string&, Pos)> use_recipe;
    const auto follow_parents = [&](const std::string& dist, const std::string& name, Pos pos) {
        std::set<const RecipeDecl*> walked;
        for (const RecipeDecl* recipe = find_recipe(project, dist, name); recipe != nullptr && walked.insert(recipe).second;) {
            const auto parent = recipe_parent(*recipe);
            if (!parent.has_value()) break;
            if (parent->first != recipe->dist) {
                use_recipe(parent->first, parent->second, pos);
                break;
            }
            recipe = find_recipe(project, parent->first, parent->second);
        }
    };
    use_recipe = [&](const std::string& dist, const std::string& name, Pos pos) {
        if (!used.insert({dist, name}).second) return;
        if (queued.insert(dist).second) queue.push_back({dist, pos});
        if (loaded.count(dist) != 0) {
            follow_parents(dist, name, pos);
        } else {
            waiting[dist].push_back({name, pos});
        }
    };
    for (const ExternalRecipeRef& ref : refs) use_recipe(ref.dist, ref.name, ref.pos);
    std::map<std::string, std::string> versions;
    for (std::size_t i = 0; i < queue.size(); ++i) {
        const Pending item = queue[i];
        const std::string& dist = item.dist;
        const RecipeLocation location = locate(dist);
        switch (location.status) {
            case RecipeLocation::Status::NoEnvironment:
                resolve_error(item.pos, "the recipes of " + squote(dist) + " are read from the project's virtual "
                                            "environment, but none was found (--venv, the 'venv' key, "
                                            "UV_PROJECT_ENVIRONMENT, <project>/.venv, VIRTUAL_ENV); run `" +
                                            sync_command(dist) + "`");
                continue;
            case RecipeLocation::Status::NotInstalled:
                resolve_error(item.pos, dist + " is not installed: run `" + sync_command(dist) + "`");
                continue;
            case RecipeLocation::Status::NoRecipes:
                resolve_error(item.pos, dist + (location.version.empty() ? "" : " " + location.version) +
                                            " publishes no recipes (it may predate NatPy 1.12 or define none): upgrade it, "
                                            "or choose a library that publishes them");
                continue;
            case RecipeLocation::Status::Unreadable:
                resolve_error(item.pos, "the recipes of " + squote(dist) + " cannot be read (" + location.error +
                                            "): reinstall it with `" + reinstall_command(dist) + "`");
                continue;
            case RecipeLocation::Status::Found:
                break;
        }
        const std::optional<std::string> text = read_file(location.file);
        if (!text.has_value()) {
            resolve_error(item.pos, "cannot read the recipe file " + squote(location.file) + " of " + squote(dist) +
                                        ": reinstall it with `" + reinstall_command(dist) + "`");
            continue;
        }
        project.sources.push_back(location.file);
        const int source = static_cast<int>(project.sources.size()) - 1;
        DiagnosticSink read_sink;
        Diag reader(project.file, project.sources, read_sink);
        reader.set_reading(source);
        RecipeFileContent content;
        const bool readable = read_recipe_file(reader, location.file, *text, dist, content);
        for (diagnostics::Diagnostic& diagnostic : read_sink) sink.push_back(std::move(diagnostic));
        if (!readable) {
            resolve_error(item.pos, "the recipe file " + squote(location.file) + " of " + squote(dist) +
                                        " is damaged or was written by a natpy this one does not read: reinstall it "
                                        "with `" + reinstall_command(dist) + "`");
            continue;
        }
        if (!location.version.empty() && content.version != location.version) {
            resolve_error(item.pos, "the recipe file of " + squote(dist) + " is version " + content.version +
                                        " but " + location.version + " is installed: reinstall it with `" +
                                        reinstall_command(dist) + "`");
            continue;
        }
        if (content.natpy_version != compiler_version) {
            const std::string message = "the recipes of " + squote(dist) + " were written by natpy " +
                                        content.natpy_version + ", but this is natpy " + compiler_version;
            if (dist == "natpy-stdlib") {
                resolve_error(item.pos, message + ": align the natpy-compiler and natpy-stdlib pins (`uv lock "
                                                  "--upgrade-package natpy-compiler`, then `uv sync`)");
                continue;
            }
            d.warning(item.pos, message + "; its recipes may use settings this natpy does not know");
        }
        loaded.insert(dist);
        versions[dist] = content.version;
        for (RecipeDecl& recipe : content.recipes) {
            recipe.dist = dist;
            recipe.version = content.version;
            stamp_recipe(recipe, source);
            project.external_recipes.push_back(std::move(recipe));
        }
        const std::vector<Use> uses = std::move(waiting[dist]);
        waiting.erase(dist);
        for (const Use& wanted : uses) follow_parents(dist, wanted.name, wanted.pos);
    }

    // The names the project asked for.
    bool config_failed = false;
    for (const ExternalRecipeRef& ref : refs) {
        if (loaded.count(ref.dist) == 0 || find_recipe(project, ref.dist, ref.name) != nullptr) continue;
        std::vector<std::string> available;
        for (const RecipeDecl& recipe : project.external_recipes) {
            if (recipe.dist == ref.dist) available.push_back(recipe.name);
        }
        const std::string guess = closest(ref.name, available);
        d.error(ref.pos, squote(ref.dist) + " " + versions[ref.dist] + " publishes no recipe " + squote(ref.name) +
                             (guess.empty() ? std::string() : " (did you mean " + squote(guess) + "?)") +
                             "; available: " + (available.empty() ? std::string("none") : join(available, ", ")));
        config_failed = true;
    }

    // The parents the recipes of the files build on.
    for (const RecipeDecl& recipe : project.external_recipes) {
        const auto parent = recipe_parent(recipe);
        if (!parent.has_value() || loaded.count(parent->first) == 0 || find_recipe(project, parent->first, parent->second)) {
            continue;
        }
        resolve_error(recipe.inherits.pos, "recipe " + squote(recipe.name) + " of " + squote(recipe.dist) +
                                               " inherits " + squote(reference_to(parent->first, parent->second)) +
                                               ", which " + squote(parent->first) + " does not publish: reinstall it "
                                               "with `" + reinstall_command(recipe.dist) + "`");
    }

    // Recipes of different distributions can only form a cycle together; one chain is reported once.
    std::vector<const RecipeDecl*> everything;
    for (const RecipeDecl& recipe : project.recipes) everything.push_back(&recipe);
    for (const RecipeDecl& recipe : project.external_recipes) everything.push_back(&recipe);
    std::set<std::string> reported_cycles;
    for (const RecipeDecl* start : everything) {
        std::set<const RecipeDecl*> walked;
        const RecipeDecl* at = start;
        while (at != nullptr && walked.insert(at).second) {
            const auto parent = recipe_parent(*at);
            at = parent.has_value() ? find_recipe(project, parent->first, parent->second) : nullptr;
        }
        if (at != start) continue;
        std::set<std::string> members;   // sorted, so the message does not depend on addresses
        for (const RecipeDecl* member : walked) members.insert(reference_to(member->dist, member->name));
        if (reported_cycles.insert(*members.begin()).second) {
            resolve_error(start->inherits.pos, "recipes inherit each other in a cycle: " +
                                                   join(std::vector<std::string>(members.begin(), members.end()), ", "));
        }
    }

    if (config_failed) return 2;
    if (resolve_failed) return 1;
    // The warning needs the targets of every recipe the project names, so a partial attach leaves it out.
    const std::vector<ExternalRecipeRef> every = external_recipe_references(project);
    const bool complete = std::all_of(every.begin(), every.end(), [&](const ExternalRecipeRef& ref) {
        return std::any_of(refs.begin(), refs.end(), [&](const ExternalRecipeRef& read) { return read.pos == ref.pos; });
    });
    if (complete && d.errors() == 0) warn_own_target_extras(d, project);
    return 0;
}

// Adds to `refs` the external recipe at which the chain of local recipes from `start` up through `inherits` ends, if it does.
void add_recipe_chain_references(const ProjectFile& project, const std::string& start, std::vector<ExternalRecipeRef>& refs) {
    std::set<const RecipeDecl*> walked;
    const RecipeDecl* recipe = find_recipe(project, "", start);
    while (recipe != nullptr && walked.insert(recipe).second) {
        const auto parent = recipe_parent(*recipe);
        if (!parent.has_value()) return;
        if (!parent->first.empty()) {
            refs.push_back({parent->first, parent->second, recipe->inherits.pos});
            return;
        }
        recipe = find_recipe(project, "", parent->second);
    }
}

}  // namespace

std::vector<ExternalRecipeRef> external_recipe_references(const ProjectFile& project) {
    std::vector<ExternalRecipeRef> refs;
    const auto add = [&](const Setting<std::string>& setting) {
        if (!setting.has() || setting.value->empty()) return;
        const RecipeRef ref = reference_of(*setting.value);
        if (!ref.dist.empty()) refs.push_back({ref.dist, ref.name, setting.pos});
    };
    for (const VariantDecl& variant : project.variants) add(variant.recipe);
    for (const RecipeDecl& recipe : project.recipes) add(recipe.inherits);
    return refs;
}

std::vector<ExternalRecipeRef> external_recipe_references(const ProjectFile& project,
                                                          const std::vector<std::string>& variants) {
    std::vector<ExternalRecipeRef> refs;
    const auto add = [&](const ExternalRecipeRef& ref) {
        const bool known = std::any_of(refs.begin(), refs.end(), [&](const ExternalRecipeRef& have) { return have.pos == ref.pos; });
        if (!known) refs.push_back(ref);
    };
    for (const std::string& name : variants) {
        const VariantDecl* decl = name.empty() ? nullptr : find_variant(project, name);
        if (decl == nullptr && !name.empty()) continue;   // an unknown variant is reported when it is resolved
        const Setting<std::string>* recipe = effective_recipe(project, decl);
        if (recipe == nullptr) continue;
        const RecipeRef ref = reference_of(*recipe->value);
        std::vector<ExternalRecipeRef> found;
        if (!ref.dist.empty()) {
            found.push_back({ref.dist, ref.name, recipe->pos});
        } else {
            add_recipe_chain_references(project, ref.name, found);
        }
        for (const ExternalRecipeRef& each : found) add(each);
    }
    return refs;
}

int attach_recipes(ProjectFile& project, const RecipeLocator& locator, const std::string& compiler_version,
                   diagnostics::DiagnosticSink& diagnostics, const std::vector<std::string>* variants) {
    return guarded<int>(project.file, diagnostics,
                        [&] {
                            const std::vector<ExternalRecipeRef> refs = variants != nullptr
                                                                            ? external_recipe_references(project, *variants)
                                                                            : external_recipe_references(project);
                            return attach_all(project, locator, compiler_version, refs, diagnostics);
                        })
        .value_or(2);
}

const std::vector<std::string_view>& recipe_file_keys() { return published_recipe_keys(); }

std::vector<PublishedRecipe> published_recipes(const ProjectFile& project) {
    if (!has_umbrella(project)) return {};
    std::vector<const RecipeDecl*> declared;
    for (const RecipeDecl& recipe : project.recipes) {
        if (publishes(recipe)) declared.push_back(&recipe);
    }
    std::sort(declared.begin(), declared.end(),
              [](const RecipeDecl* a, const RecipeDecl* b) { return a->name < b->name; });

    std::vector<PublishedRecipe> published;
    for (const RecipeDecl* recipe : declared) {
        PublishedRecipe out;
        out.name = recipe->name;
        const std::vector<const RecipeDecl*> chain = local_recipe_chain(project, recipe);   // itself first
        for (const RecipeDecl* link : chain) out.chain.push_back(link->name);
        if (const auto parent = recipe_parent(*chain.back()); parent.has_value() && !parent->first.empty()) {
            out.inherits = parent->first + ":" + parent->second;
        }
        // A `false` define that removes nothing of the local parents may remove one of the external parent's, so it is
        // kept (replacing the entry it overrides, in place) when there is an external parent.
        std::vector<DefineEntry> defines;
        for (auto link = chain.rbegin(); link != chain.rend(); ++link) {
            merge_settings(out.settings, (*link)->settings);
            if (out.inherits.empty()) {
                merge_defines(defines, (*link)->settings.defines);
                continue;
            }
            for (const DefineEntry& entry : (*link)->settings.defines) {
                const auto same = std::find_if(defines.begin(), defines.end(),
                                               [&](const DefineEntry& existing) { return existing.name == entry.name; });
                if (same != defines.end()) {
                    *same = entry;
                } else {
                    defines.push_back(entry);
                }
            }
        }
        out.settings.defines = std::move(defines);
        // The export-* keys are producer-local: they reach consumers through the bundle manifest.
        out.settings.export_ldflags.clear();
        out.settings.export_ccflags.clear();
        out.settings.export_include_dirs.clear();
        out.settings.export_defines.clear();
        published.push_back(std::move(out));
    }
    return published;
}

std::optional<std::string> resolve_venv_setting(const ProjectFile& project, const cli::ParsedArgs& cli,
                                                diagnostics::DiagnosticSink& diagnostics) {
    return guarded<std::string>(project.file, diagnostics, [&] {
        Diag diag(project.file, project.sources, diagnostics);
        return named_venv(project, cli, true, diag);
    });
}

std::vector<const RecipeDecl*> variant_recipes(const ProjectFile& project, const std::string& variant) {
    return recipe_chain(project, variant.empty() ? nullptr : find_variant(project, variant), nullptr, nullptr);
}

std::optional<std::vector<ResolvedVariant>> resolve_all_variants(const ProjectFile& project,
                                                                 const cli::ParsedArgs& cli,
                                                                 const ResolveOptions& options,
                                                                 diagnostics::DiagnosticSink& diagnostics) {
    return guarded<std::vector<ResolvedVariant>>(project.file, diagnostics,
                                                 [&] { return resolve_every(project, cli, options, diagnostics); });
}

namespace {

std::optional<std::vector<ResolvedVariant>> resolve_every(const ProjectFile& project, const cli::ParsedArgs& cli,
                                                          const ResolveOptions& options,
                                                          diagnostics::DiagnosticSink& diagnostics) {
    Diag diag(project.file, project.sources, diagnostics);
    std::vector<const VariantDecl*> decls = recipes_of(project);
    std::sort(decls.begin(), decls.end(), [](const VariantDecl* a, const VariantDecl* b) {
        return a != nullptr && b != nullptr && a->name < b->name;
    });

    Resolver resolver(project, cli, options, diag, /*reject_host=*/true);
    std::vector<ResolvedVariant> all;
    std::vector<const VariantDecl*> resolved_decls;
    for (const VariantDecl* decl : decls) {
        if (std::optional<ResolvedVariant> variant = resolver.resolve(decl)) {
            all.push_back(std::move(*variant));
            resolved_decls.push_back(decl);
        }
    }
    if (diag.errors() > 0) return std::nullopt;

    // The umbrella wheel's extras share one namespace: the target extra of every published library variant, its flavor
    // extra `<extra>-<flavor>` (selecting one payload) and the keys of the project's own optional-dependencies. A
    // project key that has a target extra's name is merged into it (the project lists what it adds to the target);
    // any other two sources that normalize alike would silently be one extra, so they are errors that name both. A
    // flavor id always starts with its optimization level, so `<extra>-<flavor>` splits one way only and payloads named
    // after their flavor never share a distribution; one named after its `wheel-group` can meet any other.
    std::map<std::pair<std::string, std::string>, std::string> by_target_flavor;
    std::map<std::string, std::pair<std::string, std::string>> by_extra;  // target extra -> (target, variant)
    std::map<std::string, const ResolvedVariant*> by_payload;
    for (std::size_t i = 0; i < all.size(); ++i) {
        const ResolvedVariant& variant = all[i];
        if (variant.emit != "library" || !variant.publish) continue;
        const Pos at = resolved_decls[i] != nullptr ? resolved_decls[i]->pos : Pos{};
        const auto same_target_flavor =
            by_target_flavor.emplace(std::make_pair(variant.target, variant.flavor), variant.name);
        const auto same_extra = by_extra.emplace(variant.extra, std::make_pair(variant.target, variant.name));
        if (!same_target_flavor.second) {
            diag.error(at, "variants " + squote(same_target_flavor.first->second) + " and " + squote(variant.name) +
                               " both publish target " + squote(variant.target) + " at flavor " +
                               squote(variant.flavor) + ": their payload wheels would have the same name");
        } else if (!same_extra.second && same_extra.first->second.first != variant.target) {
            diag.error(at, "targets " + squote(same_extra.first->second.first) + " (variant " +
                               squote(same_extra.first->second.second) + ") and " + squote(variant.target) +
                               " are the same extra once normalized (" + squote(variant.extra) + ")");
        } else if (const auto payload = by_payload.emplace(variant.payload_dist, &variant); !payload.second) {
            const ResolvedVariant& other = *payload.first->second;
            const bool shared = variant.flavor.ends_with("-shared"), other_shared = other.flavor.ends_with("-shared");
            if (other.target != variant.target || !variant.wheel_group.has_value() ||
                other.wheel_group != variant.wheel_group || other_shared != shared) {
                diag.error(at, "variants " + squote(other.name) + " and " + squote(variant.name) +
                                   " would both be packed as " + squote(variant.payload_dist) +
                                   " without being of one group: change a 'wheel-group'");
            }
        }
    }
    if (diag.errors() > 0) return std::nullopt;

    // Flavor extras against everything else in the namespace.
    struct FlavorSource {
        std::string variant, target, flavor;
        std::string describe() const {
            return "the flavor extra of variant " + squote(variant) + " (target " + squote(target) + ", flavor " +
                   squote(flavor) + ")";
        }
    };
    std::map<std::string, FlavorSource> by_flavor_extra;
    for (std::size_t i = 0; i < all.size(); ++i) {
        const ResolvedVariant& variant = all[i];
        if (variant.emit != "library" || !variant.publish) continue;
        const Pos at = resolved_decls[i] != nullptr ? resolved_decls[i]->pos : Pos{};
        const FlavorSource source{variant.name, variant.target, variant.flavor};
        if (const auto target = by_extra.find(variant.flavor_extra); target != by_extra.end()) {
            diag.error(at, "extra " + squote(variant.flavor_extra) + " would be generated twice: as " + source.describe() +
                               " and as the target extra of variant " + squote(target->second.second) + " (target " +
                               squote(target->second.first) + ")");
        } else if (const auto other = by_flavor_extra.emplace(variant.flavor_extra, source); !other.second) {
            diag.error(at, "extra " + squote(variant.flavor_extra) + " would be generated twice: as " + source.describe() +
                               " and as " + other.first->second.describe());
        }
    }
    for (const OptionalDependencyGroup& group : project.project.optional_dependencies) {
        const auto clash = by_flavor_extra.find(package::normalize_extra(group.extra));
        if (clash == by_flavor_extra.end()) continue;
        diag.error(group.pos, "[project.optional-dependencies] " + squote(group.extra) + " has the name of " +
                                  clash->second.describe() + ", which the umbrella wheel generates; rename the group");
    }
    if (diag.errors() > 0) return std::nullopt;
    return all;
}

}  // namespace

}  // namespace natpy::project
