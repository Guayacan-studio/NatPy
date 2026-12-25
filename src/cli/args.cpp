#include "cli/args.h"

#include <algorithm>
#include <cctype>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string_view>

#include "backend/cxx_invoke.h"
#include "cli/terminal.h"

namespace natpy::cli {

namespace {

// One token of a response file. `nested_reference` is true when its first character is an `@` that was not inside
// quotes: that spelling alone names a (forbidden) nested response file, while a quoted "@..." is an ordinary
// argument that merely starts with '@' -- which is why format_response_file quotes every such token.
struct ResponseToken {
  std::string text;
  bool nested_reference = false;
};

// Tokenize the contents of a response file per cli.md §1: split on ASCII
// whitespace/newlines, honoring "..." / '...' quoting for tokens that
// contain spaces (one logical argument per token; adjacent quoted and bare
// segments join into one token, which is how format_response_file spells a
// token holding both quote kinds). This is intentionally a
// small documented subset of shell-quoting semantics, not a general shell
// lexer: no escape characters inside quotes, and an unterminated quote just
// runs to end-of-input (there is no shell around this to complain first).
std::vector<ResponseToken> tokenize_response_file(const std::string& contents) {
  std::vector<ResponseToken> tokens;
  ResponseToken current;
  bool in_token = false;
  size_t i = 0;
  const size_t n = contents.size();
  while (i < n) {
    char c = contents[i];
    if (c == '"' || c == '\'') {
      char quote = c;
      ++i;
      in_token = true;
      while (i < n && contents[i] != quote) {
        current.text += contents[i];
        ++i;
      }
      if (i < n) ++i;  // consume closing quote
      continue;
    }
    if (std::isspace(static_cast<unsigned char>(c))) {
      if (in_token) {
        tokens.push_back(std::move(current));
        current = ResponseToken{};
        in_token = false;
      }
      ++i;
      continue;
    }
    if (current.text.empty() && c == '@') current.nested_reference = true;
    current.text += c;
    in_token = true;
    ++i;
  }
  if (in_token) {
    tokens.push_back(std::move(current));
  }
  return tokens;
}

// Split a value on ASCII whitespace and append each non-empty token to dst,
// matching the --cxxflags / --ldflags space-separated semantics (docs §2).
void append_split_whitespace(const std::string& value,
                             std::vector<std::string>& dst) {
  if (value.empty()) return;
  std::istringstream iss(value);
  std::string tok;
  while (iss >> tok) {
    dst.push_back(tok);
  }
}

// Parse a strictly-integer string; returns false on non-numeric input.
bool parse_int(const std::string& s, int& out) {
  if (s.empty()) return false;
  size_t i = 0;
  if (s[0] == '+' || s[0] == '-') {
    if (s.size() == 1) return false;  // lone sign
    ++i;
  }
  for (; i < s.size(); ++i) {
    if (s[i] < '0' || s[i] > '9') return false;
  }
  try {
    size_t pos = 0;
    long v = std::stol(s, &pos);
    if (pos != s.size()) return false;
    out = static_cast<int>(v);
  } catch (...) {
    return false;
  }
  return true;
}

// Marks `result` as a usage error (exit 2) with `message`; "natpy: " is prepended.
ArgsResult& usage_error(ArgsResult& result, const std::string& message) {
  result.ok = false;
  result.exit_code = 2;
  result.error_message = "natpy: " + message;
  return result;
}

// --check-lock, --list-docs[-json] and --host-flags[-json] are modes of their own, never part of a build: why `args`
// cannot ask for one together with anything else, or empty.
std::string distinct_mode_clash(const ParsedArgs& args) {
  const std::pair<bool, const char*> modes[] = {{args.check_lock, "--check-lock"},
                                                {args.list_docs, "--list-docs"},
                                                {args.list_docs_json, "--list-docs-json"},
                                                {args.host_flags, "--host-flags"},
                                                {args.host_flags_json, "--host-flags-json"}};
  std::vector<std::string> asked;
  for (const auto& [on, name] : modes) {
    if (on) asked.push_back(name);
  }
  if (asked.empty()) return {};
  const bool docs = args.list_docs || args.list_docs_json;  // --project says whose environment they are in
  const std::pair<bool, std::string> others[] = {
      {!args.inputs.empty(), "an input (" + (args.inputs.empty() ? "" : args.inputs.front()) + ")"},
      {args.given.count("emit") != 0, "--emit or -c"},
      {args.check, "--check"},
      {args.clean, "--clean"},
      {args.bundle_merge, "--bundle-merge"},
      {args.given.count("project") != 0 && !docs, "--project"},
      {args.given.count("variant") != 0, "--variant"},
      {args.list_variants, "--list-variants"}};
  for (const auto& [on, name] : others) {
    if (on) asked.push_back(name);
  }
  return asked.size() > 1 ? asked[0] + " cannot be combined with " + asked[1] : std::string();
}

// Expands @response-file arguments (cli.md §1) into `out`, left to right.
// Response files may not nest: an unquoted `@...` token produced by expanding
// one response file is a usage error (exit 2). Returns false (with `result`
// populated as a usage error) on any failure -- unreadable file or nesting.
bool expand_response_files(const std::vector<std::string>& raw_args,
                           std::vector<std::string>& out, ArgsResult& result) {
  for (const std::string& arg : raw_args) {
    if (arg.empty() || arg[0] != '@') {
      out.push_back(arg);
      continue;
    }
    std::string path = arg.substr(1);
    std::ifstream file(path, std::ios::binary);
    if (!file) {
      usage_error(result, "cannot read response file '" + path + "'");
      return false;
    }
    std::ostringstream contents_stream;
    contents_stream << file.rdbuf();
    for (ResponseToken& tok : tokenize_response_file(contents_stream.str())) {
      if (tok.nested_reference) {
        usage_error(result, "response files may not nest ('" + tok.text + "' found while expanding '" + arg + "')");
        return false;
      }
      out.push_back(std::move(tok.text));
    }
  }
  return true;
}

// ---------------------------------------------------------------------------------------------------------------
// Options that map onto one ParsedArgs field. parse_args reads them and to_argv renders them from the same rows, so
// the two cannot drift apart. `name` is the entry the option adds to ParsedArgs::given (nullptr: none), `alias` a
// second accepted spelling that to_argv never renders.
// ---------------------------------------------------------------------------------------------------------------

// Validates one option argument: the usage-error text without the "natpy: " prefix, or "" when the argument is
// valid. `option` is the spelling the user wrote.
using Check = std::string (*)(const std::string& option, const std::string& value);

std::string check_error_format(const std::string&, const std::string& value) {
  if (value == "human" || value == "json" || value == "msvc") return {};
  return "--error-format must be 'human', 'json' or 'msvc', got '" + value + "'";
}

std::string check_color(const std::string&, const std::string& value) {
  if (parse_color_mode(value).has_value()) return {};
  return "--color must be 'auto', 'off' or 'on', got '" + value + "'";
}

std::string check_vs_version(const std::string&, const std::string& value) {
  if (value == "2022" || value == "2026" || value == "auto") return {};
  return "--vs-version must be 2022, 2026 or auto, got '" + value + "'";
}

std::string check_vs_backend(const std::string&, const std::string& value) {
  if (value == "gc" || value == "no_gc") return {};
  return "--vs-backend must be gc or no_gc, got '" + value + "'";
}

std::string check_not_empty(const std::string& option, const std::string& value) {
  if (!value.empty()) return {};
  return option + " must not be empty";
}

std::string check_ast_bridge(const std::string&, const std::string& value) {
  if (value == "native" || value == "python") return {};
  return "--ast-bridge must be one of native|python, got '" + value + "'";
}

std::string check_linkage(const std::string&, const std::string& value) {
  if (value == "static" || value == "shared") return {};
  return "invalid --linkage '" + value + "' (expected 'static' or 'shared')";
}

std::string check_windows_toolchain(const std::string&, const std::string& value) {
  if (value == "mingw" || value == "msvc" || value == "clang-cl") return {};
  return "invalid --windows-toolchain '" + value + "' (expected 'mingw', 'msvc' or 'clang-cl')";
}

// A sanitizer must come through -fsanitize=<list>: the stdlib flavor is derived from that list, so a flag that
// merely reaches the compiler would build against the wrong bundle.
std::string check_not_sanitizer(const std::string& option, const std::string& value) {
  if (value.rfind("-fsanitize", 0) != 0) return {};
  return "-fsanitize is not accepted through " + option + "; use -fsanitize=<list> so the stdlib flavor can follow it";
}

std::string check_bundle_id(const std::string& option, const std::string& value) {
  if (is_bundle_id(value)) return {};
  return option + " '" + value + "' is not a bundle identifier (letters, digits, '-' and '.', as in org.example.lib)";
}

std::string check_lock_path(const std::string& option, const std::string& value) {
  if (!value.empty()) return {};
  return option + " must name a uv.lock, got an empty argument";
}

std::string check_require_tag(const std::string& option, const std::string& value) {
  if (!value.empty()) return {};
  return option + " must not be empty: a release gate that accepts everything would silently disable itself";
}

std::string check_entry_name(const std::string& option, const std::string& value) {
  if (value.empty()) return option + " must not be empty";
  std::string why;
  if (is_valid_entry_name(value, &why)) return {};
  return option + " '" + value + "' " + why;
}

bool is_optimize_level(std::string_view value) {
  return value == "0" || value == "1" || value == "2" || value == "3" || value == "s" || value == "z";
}

std::string check_extra_source(const std::string&, const std::string& value) {
  if (backend::source_language_for_path(value).has_value()) return {};
  return "--extra-source '" + value + "' has an unsupported extension (expected .c, .cpp, .cc, .cxx, .c++, .m or .mm)";
}

// A flag without an argument; storing `value` makes the negations (-g0, -fno-lto, ...) separate rows of the field.
struct BoolOption {
  const char* spelling;
  const char* alias;
  bool ParsedArgs::* field;
  const char* name;
  bool value;
};

constexpr BoolOption kBoolOptions[] = {
    {"-h", "--help", &ParsedArgs::show_help, nullptr, true},
    {"--version", nullptr, &ParsedArgs::show_version, nullptr, true},
    {"-v", "--verbose", &ParsedArgs::verbose, "verbose", true},
    {"--check", nullptr, &ParsedArgs::check, "check", true},
    {"--clean", nullptr, &ParsedArgs::clean, "clean", true},
    {"--no-incremental", nullptr, &ParsedArgs::no_incremental, "no_incremental", true},
    {"--embed-source", nullptr, &ParsedArgs::embed_source, "embed_source", true},
    {"--no-deploy", nullptr, &ParsedArgs::no_deploy, "no_deploy", true},
    {"--bundle-merge", nullptr, &ParsedArgs::bundle_merge, "bundle_merge", true},
    {"--check-lock", nullptr, &ParsedArgs::check_lock, "check_lock", true},
    {"-g", nullptr, &ParsedArgs::debug, "debug", true},
    {"-g0", nullptr, &ParsedArgs::debug, "debug", false},
    {"-flto", nullptr, &ParsedArgs::flto, "flto", true},
    {"-fno-lto", nullptr, &ParsedArgs::flto, "flto", false},
    {"--no-lto-cache", nullptr, &ParsedArgs::no_lto_cache, "no_lto_cache", true},
    {"-frefcount-opt", nullptr, &ParsedArgs::refcount_opt, "refcount_opt", true},
    {"-fno-refcount-opt", nullptr, &ParsedArgs::refcount_opt, "refcount_opt", false},
    {"-fnoexcept-inference", nullptr, &ParsedArgs::noexcept_inference, "noexcept_inference", true},
    {"-fno-noexcept-inference", nullptr, &ParsedArgs::noexcept_inference, "noexcept_inference", false},
    {"-fforward-decl-imports", nullptr, &ParsedArgs::forward_decl_imports, "forward_decl_imports", true},
    {"-fno-forward-decl-imports", nullptr, &ParsedArgs::forward_decl_imports, "forward_decl_imports", false},
    {"-frtti", nullptr, &ParsedArgs::rtti, "rtti", true},
    {"-fno-rtti", nullptr, &ParsedArgs::rtti, "rtti", false},
    {"-fstore-effect-pins", nullptr, &ParsedArgs::store_effect_pins, "store_effect_pins", true},
    {"-fno-store-effect-pins", nullptr, &ParsedArgs::store_effect_pins, "store_effect_pins", false},
    {"-fnative-numbers", nullptr, &ParsedArgs::native_numbers, "native_numbers", true},
    {"-fno-native-numbers", nullptr, &ParsedArgs::native_numbers, "native_numbers", false},
    {"--no-gc", nullptr, &ParsedArgs::no_gc, "no_gc", true},
    {"--no-stdlib", nullptr, &ParsedArgs::no_stdlib, "no_stdlib", true},
    {"--rebuild-pch", nullptr, &ParsedArgs::rebuild_pch, "rebuild_pch", true},
    {"--no-pch", nullptr, &ParsedArgs::no_pch, "no_pch", true},
    {"--no-line-directives", nullptr, &ParsedArgs::no_line_directives, "no_line_directives", true},
    {"--no-section-gc", nullptr, &ParsedArgs::no_section_gc, "no_section_gc", true},
    {"--strict-exports", nullptr, &ParsedArgs::strict_exports, "strict_exports", true},
    {"--list-variants", nullptr, &ParsedArgs::list_variants, "list_variants", true},
    {"--list-docs", nullptr, &ParsedArgs::list_docs, "list_docs", true},
    {"--list-docs-json", nullptr, &ParsedArgs::list_docs_json, "list_docs_json", true},
    {"--host-flags", nullptr, &ParsedArgs::host_flags, "host_flags", true},
    {"--host-flags-json", nullptr, &ParsedArgs::host_flags_json, "host_flags_json", true},
};

// An option with one string argument, stored as written. `glued` also accepts `--option=value`.
struct StringOption {
  const char* spelling;
  const char* alias;
  std::string ParsedArgs::* field;
  const char* name;
  bool glued;
  Check check;
};

constexpr StringOption kStringOptions[] = {
    {"--error-format", nullptr, &ParsedArgs::error_format, "error_format", false, check_error_format},
    {"--color", nullptr, &ParsedArgs::color, "color", false, check_color},
    {"--main", nullptr, &ParsedArgs::main_module, "main_module", false, nullptr},
    {"--entry-name", nullptr, &ParsedArgs::entry_name, "entry_name", false, check_entry_name},
    {"-o", "--output", &ParsedArgs::output, "output", false, nullptr},
    {"--out-dir", nullptr, &ParsedArgs::out_dir, "out_dir", false, nullptr},
    {"--emit-vcxproj", nullptr, &ParsedArgs::emit_vcxproj, "emit_vcxproj", false, check_not_empty},
    {"--vs-project-name", nullptr, &ParsedArgs::vs_project_name, "vs_project_name", false, check_not_empty},
    {"--vs-version", nullptr, &ParsedArgs::vs_version, "vs_version", false, check_vs_version},
    {"--vs-platform", nullptr, &ParsedArgs::vs_platform, "vs_platform", false, check_not_empty},
    {"--vs-config-name", nullptr, &ParsedArgs::vs_config_name, "vs_config_name", false, check_not_empty},
    {"--vs-debug-dir", nullptr, &ParsedArgs::vs_debug_dir, "vs_debug_dir", false, nullptr},
    {"--vs-debug-args", nullptr, &ParsedArgs::vs_debug_args, "vs_debug_args", false, nullptr},
    {"--vs-game-config", nullptr, &ParsedArgs::vs_game_config, "vs_game_config", false, nullptr},
    {"--vs-gdk-edition", nullptr, &ParsedArgs::vs_gdk_edition, "vs_gdk_edition", false, nullptr},
    {"--vs-regen", nullptr, &ParsedArgs::vs_regen, "vs_regen", false, nullptr},
    {"--vs-backend", nullptr, &ParsedArgs::vs_backend, "vs_backend", false, check_vs_backend},
    {"--cache-dir", nullptr, &ParsedArgs::cache_dir, "cache_dir", false, nullptr},
    {"--compile-cache", nullptr, &ParsedArgs::compile_cache, "compile_cache", false, check_not_empty},
    {"--target", nullptr, &ParsedArgs::target, "target", false, nullptr},
    {"--linkage", nullptr, &ParsedArgs::linkage, "linkage", false, check_linkage},
    {"--lib-name", nullptr, &ParsedArgs::lib_name, "lib_name", false, nullptr},
    {"--lib-version", nullptr, &ParsedArgs::lib_version, "lib_version", false, nullptr},
    {"--require-tag", nullptr, &ParsedArgs::require_tag, "require_tag", false, check_require_tag},
    {"--lib-distribution", nullptr, &ParsedArgs::lib_distribution, "lib_distribution", false, nullptr},
    {"--lib-bundle-id", nullptr, &ParsedArgs::lib_bundle_id, "lib_bundle_id", false, check_bundle_id},
    {"--stdlib-flavor", nullptr, &ParsedArgs::stdlib_flavor, "stdlib_flavor", false, nullptr},
    {"--cxx", nullptr, &ParsedArgs::cxx, "cxx", false, nullptr},
    {"--cc", nullptr, &ParsedArgs::cc, "cc", false, nullptr},
    {"--ar", nullptr, &ParsedArgs::ar, "ar", false, nullptr},
    {"--windows-toolchain", nullptr, &ParsedArgs::windows_toolchain, "windows_toolchain", false,
     check_windows_toolchain},
    {"--lto-cache", nullptr, &ParsedArgs::lto_cache, "lto_cache", true, nullptr},
    {"--ast-bridge", nullptr, &ParsedArgs::ast_bridge, "ast_bridge", true, check_ast_bridge},
    {"--venv", nullptr, &ParsedArgs::venv, "venv", false, nullptr},
    {"--project", nullptr, &ParsedArgs::project, "project", false, nullptr},
    {"--variant", nullptr, &ParsedArgs::variant, "variant", false, nullptr},
    {"--lock", nullptr, &ParsedArgs::lock, "lock", false, check_lock_path},
};

// A repeatable option: every occurrence appends one argument to the list. `plural` is the spelling whose single
// argument is split on whitespace into several elements; to_argv renders only `spelling`, so no value is ever
// re-split.
struct ListOption {
  const char* spelling;
  const char* alias;
  const char* plural;
  std::vector<std::string> ParsedArgs::* field;
  const char* name;
  Check check;
};

constexpr ListOption kListOptions[] = {
    {"-I", "--source-path", nullptr, &ParsedArgs::source_paths, "source_paths", nullptr},
    {"--lib", nullptr, nullptr, &ParsedArgs::lib_paths, "lib_paths", nullptr},
    {"--lib-search", nullptr, nullptr, &ParsedArgs::lib_search, "lib_search", nullptr},
    {"--native-archive", nullptr, nullptr, &ParsedArgs::native_archives, "native_archives", nullptr},
    {"--include-dir", nullptr, nullptr, &ParsedArgs::include_dirs, "include_dirs", nullptr},
    {"--extra-source", nullptr, nullptr, &ParsedArgs::extra_sources, "extra_sources", check_extra_source},
    {"--link-input", nullptr, nullptr, &ParsedArgs::link_inputs, "link_inputs", nullptr},
    {"--runtime-file", nullptr, nullptr, &ParsedArgs::runtime_files, "runtime_files", nullptr},
    {"--cxxflag", nullptr, "--cxxflags", &ParsedArgs::cxxflags, "cxxflags", check_not_sanitizer},
    {"--ccflag", nullptr, "--ccflags", &ParsedArgs::ccflags, "ccflags", check_not_sanitizer},
    {"--cflag", nullptr, "--cflags", &ParsedArgs::cflags, "cflags", nullptr},
    {"--objcflag", nullptr, "--objcflags", &ParsedArgs::objcflags, "objcflags", nullptr},
    {"--ldflag", nullptr, "--ldflags", &ParsedArgs::ldflags, "ldflags", nullptr},
    {"--export-ldflag", nullptr, "--export-ldflags", &ParsedArgs::export_ldflags, "export_ldflags", nullptr},
    {"--export-ccflag", nullptr, "--export-ccflags", &ParsedArgs::export_ccflags, "export_ccflags", check_not_sanitizer},
    {"--export-include-dir", nullptr, nullptr, &ParsedArgs::export_include_dirs, "export_include_dirs", nullptr},
    {"--vs-debug-env", nullptr, nullptr, &ParsedArgs::vs_debug_env, "vs_debug_env", nullptr},
};

bool is_spelling(const std::string& arg, const char* spelling, const char* alias) {
  return arg == spelling || (alias != nullptr && arg == alias);
}

const BoolOption* find_bool_option(const std::string& arg) {
  for (const BoolOption& option : kBoolOptions) {
    if (is_spelling(arg, option.spelling, option.alias)) return &option;
  }
  return nullptr;
}

bool is_emit_kind(const std::string& value) {
  return value == "binary" || value == "static" || value == "shared" || value == "library" || value == "cpp" ||
         value == "wheel" || value == "umbrella-wheel";
}

// Response-file spelling of one token (see format_response_file).
std::string quote_response_token(const std::string& token) {
  const bool has_double = token.find('"') != std::string::npos;
  const bool has_single = token.find('\'') != std::string::npos;
  const bool has_space = std::any_of(token.begin(), token.end(),
                                     [](char c) { return std::isspace(static_cast<unsigned char>(c)) != 0; });
  if (!token.empty() && !has_double && !has_single && !has_space && token[0] != '@') return token;
  if (!has_double) return "\"" + token + "\"";
  if (!has_single) return "'" + token + "'";
  // Both quote kinds: adjacent segments join into one token, so spell each run of non-' characters in '...' (they
  // may hold ") and each run of ' characters in "...".
  std::string quoted;
  for (size_t i = 0; i < token.size();) {
    const bool single = token[i] == '\'';
    size_t end = i;
    while (end < token.size() && (token[end] == '\'') == single) ++end;
    const char quote = single ? '"' : '\'';
    quoted += quote;
    quoted.append(token, i, end - i);
    quoted += quote;
    i = end;
  }
  return quoted;
}

}  // namespace

bool is_bundle_id(std::string_view value) {
  bool ok = !value.empty() && value.front() != '.' && value.back() != '.' && value.find("..") == std::string_view::npos;
  for (char c : value) {
    ok = ok && (std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '-' || c == '.');
  }
  return ok;
}

bool is_valid_entry_name(std::string_view name, std::string* why) {
  const auto reject = [&](const char* reason) {
    if (why != nullptr) *why = reason;
    return false;
  };
  if (name.empty()) return reject("is empty");
  const auto letter = [](char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_'; };
  for (size_t i = 0; i < name.size(); ++i) {
    const char c = name[i];
    if (!letter(c) && !(c >= '0' && c <= '9' && i > 0)) return reject("is not a C identifier ([A-Za-z_][A-Za-z0-9_]*)");
  }
  static constexpr std::string_view kKeywords[] = {
      "alignas",   "alignof",   "and",         "and_eq",    "asm",           "auto",          "bitand",
      "bitor",     "bool",      "break",       "case",      "catch",         "char",          "char8_t",
      "char16_t",  "char32_t",  "class",       "compl",     "concept",       "const",         "const_cast",
      "consteval", "constexpr", "constinit",   "continue",  "co_await",      "co_return",     "co_yield",
      "decltype",  "default",   "delete",      "do",        "double",        "dynamic_cast",  "else",
      "enum",      "explicit",  "export",      "extern",    "false",         "float",         "for",
      "friend",    "goto",      "if",          "inline",    "int",           "long",          "mutable",
      "namespace", "new",       "noexcept",    "not",       "not_eq",        "nullptr",       "operator",
      "or",        "or_eq",     "private",     "protected", "public",        "register",      "reinterpret_cast",
      "requires",  "return",    "short",       "signed",    "sizeof",        "static",        "static_assert",
      "static_cast", "struct",  "switch",      "template",  "this",          "thread_local",  "throw",
      "true",      "try",       "typedef",     "typeid",    "typename",      "union",         "unsigned",
      "using",     "virtual",   "void",        "volatile",  "wchar_t",       "while",         "xor",
      "xor_eq"};
  for (std::string_view keyword : kKeywords) {
    if (name == keyword) return reject("is a C++ keyword");
  }
  if (name.starts_with("__natpy")) return reject("is reserved for natpy's generated code");
  if (name.starts_with("__") || (name.size() > 1 && name[0] == '_' && name[1] >= 'A' && name[1] <= 'Z')) {
    return reject("is reserved for the implementation (names starting with '__' or with '_' and an uppercase letter)");
  }
  static constexpr std::string_view kPlatformEntries[] = {"wmain", "WinMain", "wWinMain", "DllMain", "_tmain"};
  for (std::string_view entry : kPlatformEntries) {
    if (name == entry) return reject("is the entry point of another kind of Windows program, which natpy does not emit");
  }
  return true;
}

ArgsResult parse_args(int argc, char** argv) {
  ArgsResult result;
  result.ok = true;
  result.exit_code = 0;

  // Skip the program name (argv[0]); expand any @response-file arguments
  // (cli.md §1) into a flat token list before the rest of parsing runs.
  std::vector<std::string> raw_args;
  for (int i = 1; i < argc; ++i) {
    raw_args.emplace_back(argv[i]);
  }
  std::vector<std::string> args;
  if (!expand_response_files(raw_args, args, result)) {
    return result;
  }

  ParsedArgs& parsed = result.args;
  auto record = [&parsed](const char* name) {
    if (name != nullptr) parsed.given.insert(name);
  };

  size_t i = 0;
  // The argument of the option at args[i] is the next token; a missing one is a usage error.
  auto take_value = [&](const std::string& option, std::string& value) {
    if (i + 1 >= args.size()) {
      usage_error(result, "option '" + option + "' requires an argument");
      return false;
    }
    value = args[++i];
    return true;
  };

  for (i = 0; i < args.size(); ++i) {
    const std::string& arg = args[i];

    // Flags that don't take an argument.
    if (const BoolOption* option = find_bool_option(arg)) {
      parsed.*(option->field) = option->value;
      record(option->name);
      continue;
    }

    // -c / --compile-only: also set emit = "cpp" for consistency.
    if (arg == "-c" || arg == "--compile-only") {
      parsed.compile_only = true;
      parsed.emit = "cpp";
      record("compile_only");
      record("emit");
      continue;
    }

    // Flags that take one string argument.
    bool matched = false;
    for (const StringOption& option : kStringOptions) {
      std::string value;
      if (is_spelling(arg, option.spelling, option.alias)) {
        if (!take_value(arg, value)) return result;
      } else if (option.glued && arg.size() > std::strlen(option.spelling) && arg.starts_with(option.spelling) &&
                 arg[std::strlen(option.spelling)] == '=') {
        value = arg.substr(std::strlen(option.spelling) + 1);
      } else {
        continue;
      }
      if (option.check != nullptr) {
        const std::string message = option.check(arg, value);
        if (!message.empty()) return usage_error(result, message);
      }
      parsed.*(option.field) = value;
      record(option.name);
      matched = true;
      break;
    }
    if (matched) continue;

    // Repeatable flags that append to a list (the plural spelling splits its argument on whitespace).
    for (const ListOption& option : kListOptions) {
      const bool plural = option.plural != nullptr && arg == option.plural;
      if (!plural && !is_spelling(arg, option.spelling, option.alias)) continue;
      std::string value;
      if (!take_value(arg, value)) return result;
      std::vector<std::string> elements;
      if (plural) {
        append_split_whitespace(value, elements);
      } else {
        elements.push_back(value);
      }
      for (const std::string& element : elements) {
        if (option.check == nullptr) continue;
        const std::string message = option.check(arg, element);
        if (!message.empty()) return usage_error(result, message);
      }
      std::vector<std::string>& list = parsed.*(option.field);
      list.insert(list.end(), elements.begin(), elements.end());
      if (!elements.empty()) record(option.name);
      matched = true;
      break;
    }
    if (matched) continue;

    // -D NAME[=V] (spaced), -DNAME[=V] (glued) and --define NAME[=V]: a macro for the emitted code, the extra
    // sources and the PCH.
    if (arg == "-D" || arg == "--define" || (arg.size() > 2 && arg.starts_with("-D"))) {
      std::string definition;
      if (arg == "-D" || arg == "--define") {
        if (!take_value(arg, definition)) return result;
      } else {
        definition = arg.substr(2);
      }
      if (!add_define(parsed.defines, definition)) {
        return usage_error(result, "invalid macro definition '" + definition +
                                       "' (expected NAME or NAME=VALUE with NAME matching [A-Za-z_][A-Za-z0-9_]*)");
      }
      record("defines");
      continue;
    }

    // --export-define NAME[=V]: a macro every consumer of this library defines for its compiles (--emit library only);
    // handled like -D, and stored unexpanded.
    if (arg == "--export-define") {
      std::string definition;
      if (!take_value(arg, definition)) return result;
      if (!add_define(parsed.export_defines, definition)) {
        return usage_error(result, "invalid macro definition '" + definition +
                                       "' (expected NAME or NAME=VALUE with NAME matching [A-Za-z_][A-Za-z0-9_]*)");
      }
      record("export_defines");
      continue;
    }

    // --lib-flavor [<lib>=]<id>: the flavor of the searched bundle <lib>, or of every searched bundle without an
    // override of its own. A later override of the same <lib> replaces the earlier one in place.
    if (arg == "--lib-flavor") {
      std::string value;
      if (!take_value(arg, value)) return result;
      const size_t equals = value.find('=');
      LibFlavor flavor;
      if (equals == std::string::npos) {
        flavor.flavor = value;
      } else {
        flavor.lib = value.substr(0, equals);
        flavor.flavor = value.substr(equals + 1);
      }
      if (flavor.flavor.empty() || (equals != std::string::npos && flavor.lib.empty())) {
        return usage_error(result, "--lib-flavor expects <id> or <lib>=<id>, got '" + value + "'");
      }
      auto existing = std::find_if(parsed.lib_flavors.begin(), parsed.lib_flavors.end(),
                                   [&flavor](const LibFlavor& other) { return other.lib == flavor.lib; });
      if (existing != parsed.lib_flavors.end()) {
        *existing = flavor;
      } else {
        parsed.lib_flavors.push_back(flavor);
      }
      record("lib_flavors");
      continue;
    }

    // --file-group <glob> opens a file group; the --group-* options that follow apply to the group opened last.
    if (arg == "--file-group") {
      std::string value;
      if (!take_value(arg, value)) return result;
      if (value.empty()) return usage_error(result, "--file-group expects a glob, got an empty argument");
      FileGroup group;
      group.globs.push_back(value);
      parsed.file_groups.push_back(std::move(group));
      record("file_groups");
      continue;
    }
    if (arg == "--group-glob" || arg == "--group-optimize" || arg == "--group-lto" || arg == "--group-no-lto" ||
        arg == "--group-flag" || arg == "--group-flags" || arg == "--group-replace-flags") {
      if (parsed.file_groups.empty()) {
        return usage_error(result, "'" + arg + "' applies to the group opened by the --file-group before it");
      }
      FileGroup& group = parsed.file_groups.back();
      if (arg == "--group-lto" || arg == "--group-no-lto") {
        group.lto = arg == "--group-lto";
      } else if (arg == "--group-replace-flags") {
        group.replace_flags = true;
      } else {
        std::string value;
        if (!take_value(arg, value)) return result;
        if (arg == "--group-glob") {
          if (value.empty()) return usage_error(result, "--group-glob expects a glob, got an empty argument");
          group.globs.push_back(value);
        } else if (arg == "--group-optimize") {
          if (!is_optimize_level(value)) {
            return usage_error(result, "--group-optimize must be one of 0|1|2|3|s|z, got '" + value + "'");
          }
          group.optimize = value;
        } else {
          std::vector<std::string> elements;
          if (arg == "--group-flags") {
            append_split_whitespace(value, elements);
          } else {
            elements.push_back(value);
          }
          for (const std::string& element : elements) {
            const std::string message = check_not_sanitizer(arg, element);
            if (!message.empty()) return usage_error(result, message);
          }
          group.flags.insert(group.flags.end(), elements.begin(), elements.end());
        }
      }
      record("file_groups");
      continue;
    }

    if (arg.rfind("-fsanitize=", 0) == 0) {
      std::stringstream list(arg.substr(std::string("-fsanitize=").size()));
      std::string item;
      while (std::getline(list, item, ',')) {
        if (item != "address" && item != "undefined" && item != "thread") {
          return usage_error(result, "-fsanitize supports address|undefined|thread, got '" + item + "'");
        }
        if (std::find(parsed.sanitizers.begin(), parsed.sanitizers.end(), item) == parsed.sanitizers.end()) {
          parsed.sanitizers.push_back(item);
        }
      }
      std::sort(parsed.sanitizers.begin(), parsed.sanitizers.end());
      record("sanitizers");
      continue;
    }

    // --emit X: the compile-only state follows the kind, so a later --emit binary undoes an earlier -c.
    if (arg == "--emit") {
      std::string value;
      if (!take_value(arg, value)) return result;
      if (!is_emit_kind(value)) {
        return usage_error(result, "--emit must be one of binary|static|shared|library|cpp|wheel|umbrella-wheel, got '" +
                                       value + "'");
      }
      parsed.emit = value;
      parsed.compile_only = (value == "cpp");
      record("emit");
      record("compile_only");
      continue;
    }

    if (arg == "-j" || arg == "--jobs") {
      std::string value;
      if (!take_value(arg, value)) return result;
      int n = 0;
      if (!parse_int(value, n) || n < -1) {
        return usage_error(result, "-j/--jobs must be a non-negative integer or -1, got '" + value + "'");
      }
      parsed.jobs = n;
      record("jobs");
      continue;
    }

    if (arg == "--unity-build") {
      std::string value;
      if (!take_value(arg, value)) return result;
      int n = 0;
      if (!parse_int(value, n) || n < 0) {
        return usage_error(result, "--unity-build must be a non-negative integer, got '" + value + "'");
      }
      parsed.unity_build = n;
      record("unity_build");
      continue;
    }

    // -O <value> (spaced form — the must-have per spec). Validates the level.
    if (arg == "-O") {
      std::string value;
      if (!take_value(arg, value)) return result;
      if (!is_optimize_level(value)) {
        return usage_error(result, "-O must be one of 0|1|2|3|s|z, got '" + value + "'");
      }
      parsed.optimize = value;
      record("optimize");
      continue;
    }

    // Glued short form like -O2 / -Os / -Oz (trivial extra support per spec).
    if (arg.size() >= 3 && arg[0] == '-' && arg[1] == 'O' &&
        arg[2] != '-' && arg.find('=') == std::string::npos) {
      std::string value = arg.substr(2);
      if (is_optimize_level(value)) {
        parsed.optimize = value;
        record("optimize");
        continue;
      }
      // Falls through to the unknown-flag handling below.
    }

    // Unknown flag.
    if (arg[0] == '-') {
      return usage_error(result, "unknown option '" + arg + "'");
    }

    // Positional argument.
    parsed.inputs.push_back(arg);
  }

  // A shared object is the output of shared linkage by definition.
  if (parsed.emit == "shared" && parsed.linkage == "static" && parsed.given.count("linkage") != 0) {
    return usage_error(result, "--emit shared builds a shared library; it cannot be combined with --linkage static");
  }
  if (const std::string clash = distinct_mode_clash(parsed); !clash.empty()) return usage_error(result, clash);
  if (parsed.given.count("lock") != 0 && !parsed.check_lock) return usage_error(result, "--lock needs --check-lock");
  return result;
}

std::string usage_text() {
  std::ostringstream oss;
  oss << "Usage: natpy [options] <inputs...>\n"
      << "       natpy [options] @response-file\n"
      << "       natpy --project <pyproject.toml|dir> [--variant <name>] [options]\n"
      << "\n"
      << "Output and mode:\n"
      << "  -c, --compile-only              Emit C++ only (do not invoke C++ compiler)\n"
      << "  --check                         Type-check only (run S0-S5, emit no files)\n"
      << "  --emit <binary|static|shared|library|cpp>\n"
      << "                                  What to produce (default: binary). cpp = -c; a later --emit\n"
      << "                                  replaces an earlier -c. Project mode also takes wheel (the payload\n"
      << "                                  wheel of a library variant) and umbrella-wheel\n"
      << "  --target <label>                Platform label of the library slot to build or to link (default:\n"
      << "                                  the host triple)\n"
      << "  --linkage <static|shared>       How the build links NatPy libraries and the stdlib (default:\n"
      << "                                  static); --emit shared implies shared\n"
      << "  --no-deploy                     With shared linkage: do not copy the libraries' run-time files\n"
      << "                                  next to the output\n"
      << "  -o, --output <path>             Final artifact path\n"
      << "  --out-dir <dir>                 Emitted C++ output directory (default: ./natpy-out)\n"
      << "  --main <module>                 Entry module (top-level statements = program body)\n"
      << "  --entry-name <name>             C symbol of the generated entry function instead of main (binary\n"
      << "                                  emits; defined as extern \"C\" int <name>(int, char**))\n"
      << "  --error-format <human|json|msvc>\n"
      << "                                  Diagnostic format (default: human); msvc is file(line,col): error\n"
      << "  --color <auto|off|on>           Color and emoji in human output (default: auto: when stderr is a\n"
      << "                                  terminal; honors NO_COLOR, CLICOLOR_FORCE, FORCE_COLOR, TERM=dumb)\n"
      << "\n"
      << "Visual Studio project (instead of building; MSVC only):\n"
      << "  --emit-vcxproj <dir>            Write a .vcxproj, .vcxproj.filters and .sln for this build to <dir>\n"
      << "  --vs-project-name <name>        Project and solution name (default: --lib-name, the --main module or\n"
      << "                                  natpy)\n"
      << "  --vs-version <2022|2026|auto>   Toolset v143 (2022) or v145 (2026); auto asks vswhere (default)\n"
      << "  --vs-platform <name>            MSBuild platform (default: x64, Gaming.* for the GDK targets)\n"
      << "  --vs-config-name <name>         Configuration name (default: natpy); other configurations\n"
      << "                                  generated into the same <dir> are kept\n"
      << "  --vs-debug-dir <dir>            Debugger working directory (default: the current directory)\n"
      << "  --vs-debug-args <args>          Debugger command arguments\n"
      << "  --vs-debug-env <NAME=VALUE>     Debugger environment variable (repeatable)\n"
      << "  --vs-game-config <file>         MicrosoftGame.config of a GDK configuration\n"
      << "  --vs-gdk-edition <edition>      GDK edition of a Gaming.* configuration (default: the latest)\n"
      << "\n"
      << "Module resolution:\n"
      << "  -I, --source-path <dir>         Add a root to module search path (repeatable)\n"
      << "  --lib <bundle.natpylib>         Register a precompiled library bundle (repeatable)\n"
      << "  --lib-search <dir>              Search this directory of *.natpylib bundles for the libraries the\n"
      << "                                  modules import (repeatable)\n"
      << "  --venv <dir>                    Search <dir>/lib/natpy/bundles/<target>, where uv installs bundles\n"
      << "  --lib-flavor [<lib>=]<id>       Flavor of the searched bundle <lib>, or of every searched bundle\n"
      << "                                  without one of its own (default: the build's flavor); repeatable\n"
      << "  --no-stdlib                     Do not register the implicit stdlib bundle (needed to build the\n"
      << "                                  stdlib itself or to supply a custom one with --lib)\n"
      << "  --stdlib-flavor <id>            Link the stdlib bundle of this flavor instead of the one\n"
      << "                                  derived from -O/-flto/-fsanitize (e.g. o0, o3, o3-lto)\n"
      << "\n"
      << "Library bundles (docs/04-compiler-internals/library-bundles.md):\n"
      << "  --embed-source                  With --emit library: also embed .cpp for targets\n"
      << "                                  with no precompiled slot (source-fallback consumer)\n"
      << "  --lib-name <name>               With --emit library: the bundle name (required)\n"
      << "  --lib-version <v>               With --emit library: the bundle version (default 0.0.0); \"git\" takes\n"
      << "                                  it from `git describe --tags --always --dirty` in the working directory\n"
      << "  --require-tag <tag>             With --emit library: fail unless the version (whatever its source) is\n"
      << "                                  the public release this tag names, e.g. v1.1 for 1.1\n"
      << "  --lib-distribution <dist>       With --emit library: the distribution (umbrella package) name\n"
      << "                                  recorded in the manifest\n"
      << "  --lib-bundle-id <id>            An iOS/tvOS/watchOS/visionOS shared library's framework bundle\n"
      << "                                  identifier (default: org.natpy.<lib-name>)\n"
      << "  --export-ldflags <flags>        With --emit library: linker flags every consumer applies after\n"
      << "  --export-ldflag <flag>          this library's archives, stored unexpanded (${NAME} is read from\n"
      << "                                  the consumer's environment; --export-ldflag never splits)\n"
      << "  --export-ccflags <flags>        With --emit library: compiler flags every consumer applies to its C, C++,\n"
      << "  --export-ccflag <flag>          Objective-C and Objective-C++ compiles and its precompiled header, stored\n"
      << "                                  unexpanded (${NAME} is read from the consumer's environment)\n"
      << "  --export-define NAME[=VALUE]    With --emit library: a macro every consumer defines for those compiles\n"
      << "                                  (repeatable; a later definition of NAME replaces the earlier one)\n"
      << "  --export-include-dir <dir>      With --emit library: an include directory every consumer adds, stored\n"
      << "                                  unexpanded (write ${NAME}/include, never a relative path)\n"
      << "  --strict-exports                With --emit library: an absolute path in an exported setting is an error\n"
      << "                                  instead of a warning\n"
      << "  --bundle-merge                  Merge input bundles (same name/version/flavor, other\n"
      << "                                  platforms/backends) into one bundle in the -o directory\n"
      << "\n"
      << "Native sources and flags (docs/04-compiler-internals/project-config.md):\n"
      << "  -D NAME[=VALUE]                 Define a macro for the emitted code, the extra sources and the\n"
      << "                                  precompiled header (also -DNAME[=VALUE] and --define; repeatable,\n"
      << "                                  a later definition of NAME replaces the earlier one)\n"
      << "  --include-dir <dir>             C/C++ include directory searched after natpy's own (repeatable;\n"
      << "                                  -I is the NatPy source root)\n"
      << "  --extra-source <file>           Also compile this .c, .cpp/.cc/.cxx/.c++, .m or .mm file and link\n"
      << "                                  (or, for a library, archive) it with the modules (repeatable)\n"
      << "  --link-input <file>             Pass this archive/object/library to the link; with --emit library\n"
      << "                                  an .a/.lib ships in the slot and an .o/.obj in the bundle archive\n"
      << "  --native-archive <file>         The original spelling of --link-input\n"
      << "  --runtime-file <file>           A file the output loads at run time (a third-party DLL, .so or .dylib):\n"
      << "                                  placed beside a program or shared library like the NatPy libraries'\n"
      << "                                  own; a shared library bundle ships it in its slot\n"
      << "  --cc <path>                     C compiler for .c and .m extra sources (default: the --cxx driver)\n"
      << "  --ccflags <flags>               Flags for every C, C++, Objective-C and Objective-C++ compile, the\n"
      << "                                  precompiled header and the link (repeatable, space-separated)\n"
      << "  --cflags <flags>                Flags for C and Objective-C (.m) compiles\n"
      << "  --objcflags <flags>             Flags for Objective-C and Objective-C++ (.m, .mm) compiles\n"
      << "  --cxxflags <flags>              Extra C++ compiler flags (repeatable, space-separated)\n"
      << "  --ldflags <flags>               Extra linker flags (repeatable, space-separated)\n"
      << "  --ccflag, --cflag, --objcflag, --cxxflag, --ldflag <flag>\n"
      << "                                  The same lists, one argument per option, never split on whitespace\n"
      << "\n"
      << "Backend (external C++ compilation, stage S7):\n"
      << "  --cxx <path>                    C++ compiler to invoke (default: autodetected)\n"
      << "  --ar <path>                     Archiver to invoke for --emit library (default: autodetected via PATH)\n"
      << "  --windows-toolchain <mingw|msvc|clang-cl>\n"
      << "                                  Windows-only: pick the Windows toolchain family\n"
      << "                                  (default: mingw). msvc selects native cl.exe/link.exe/\n"
      << "                                  lib.exe; clang-cl selects Visual Studio's LLVM for the\n"
      << "                                  MSVC ABI (clang++, lld-link, llvm-ar); ignored on\n"
      << "                                  non-Windows hosts\n"
      << "  -O <0|1|2|3|s|z>                Optimization level, forwarded to backend (default: 0);\n"
      << "                                  the glued form -O3/-Os/-Oz is also accepted\n"
      << "  -g, -g0                         Emit debug info (forwarded to backend); -g0 turns it off\n"
      << "  -fsanitize=<list>               address|undefined|thread (comma-separated); selects the\n"
      << "                                  matching stdlib flavor\n"
      << "  -flto, -fno-lto                 Enable link-time optimization (clang: -flto=thin, gcc: -flto);\n"
      << "                                  the stdlib flavor follows it (-O3 -flto => o3-lto)\n"
      << "  --lto-cache <dir>               ThinLTO/incremental-LTO cache dir (default: <cache-dir>/lto);\n"
      << "                                  --lto-cache=<dir> is also accepted\n"
      << "  --no-lto-cache                  Never pass the LTO cache link flag (a cross target's linker may\n"
      << "                                  not understand the host's spelling of it)\n"
      << "  -f[no-]refcount-opt             Ownership/borrow analysis: std::move at last use, non-owning\n"
      << "                                  T&/T* parameters, borrowed local aliases (on by default;\n"
      << "                                  -fno-refcount-opt emits literal handle traffic for debugging)\n"
      << "  -f[no-]noexcept-inference       Emit C++ noexcept on functions proven unable to raise (on by\n"
      << "                                  default; the noexcept-by-default getter contract stays on)\n"
      << "  -f[no-]forward-decl-imports     A generated header forward-declares an imported class it only holds\n"
      << "                                  references to instead of including its header, so a private edit\n"
      << "                                  recompiles fewer modules (on by default; -fno- includes every import)\n"
      << "  -f[no-]rtti                     C++ RTTI (natpy never uses it); default: off, but on where libc++\n"
      << "                                  compares exception typeinfo by address (Apple, Android)\n"
      << "  -f[no-]store-effect-pins        Hold a field / module-variable read (or a stored callable) a later call in\n"
      << "                                  the same expression may release, as an owning copy (on by default).\n"
      << "                                  -fno-store-effect-pins drops those copies for speed: UNSAFE, a program\n"
      << "                                  that relies on them can use freed memory (store-effects.md section 1)\n"
      << "  -f[no-]native-numbers           `/`, `//`, `%`, `**` and math functions on the modules' `float`/`int`\n"
      << "                                  compute as on cython.double/cython.longlong: IEEE division and domain\n"
      << "                                  results, no ZeroDivisionError on floats (off by default; primitives.md 5)\n"
      << "  --no-gc                         Deterministic intrusive refcounting instead of the\n"
      << "                                  default SGCL-backed garbage collector\n"
      << "  --no-line-directives            Disable #line directives in emitted .cpp (emitted by\n"
      << "                                  default so debuggers/backtraces map to the .py source)\n"
      << "  --no-section-gc                 Do not compile with per-function sections or link with dead-section\n"
      << "                                  removal (-O1 and above, LLVM-mingw and Apple Clang), for a linker\n"
      << "                                  the host's does not match\n"
      << "  --rebuild-pch                   Force regeneration of the precompiled header\n"
      << "  --no-pch                        Skip the precompiled header entirely (every TU\n"
      << "                                  compiles standalone)\n"
      << "  --ast-bridge <native|python>    S1 parser backend: link CPython C files (native,\n"
      << "                                  default) or shell out to python3's ast module (python);\n"
      << "                                  --ast-bridge=<v> is also accepted\n"
      << "\n"
      << "File groups (docs/04-compiler-internals/project-config.md): settings for the files a glob selects\n"
      << "  --file-group <glob>             Open a group of the source files <glob> selects (an emitted module's .py\n"
      << "                                  or an extra native source; relative to the working directory); the\n"
      << "                                  --group-* options apply to the group opened last (repeatable)\n"
      << "  --group-glob <glob>             Another glob of the group\n"
      << "  --group-optimize <0|1|2|3|s|z>  Optimization level of the group's files\n"
      << "  --group-lto, --group-no-lto     Link-time optimization of the group's files (--group-lto needs -flto)\n"
      << "  --group-flag(s) <flag(s)>       Flags added to the group's compiles after the build's own\n"
      << "  --group-replace-flags           The build's --ccflags/--cxxflags/--cflags/--objcflags do not apply to\n"
      << "                                  the group's files\n"
      << "\n"
      << "Project mode (docs/04-compiler-internals/project-config.md):\n"
      << "  --project <file|dir>            Build the pyproject.toml [tool.natpy] project (or the one\n"
      << "                                  found above the working directory when no input is given)\n"
      << "  --variant <name>                The [tool.natpy.variants.<name>] recipe to build\n"
      << "  --list-variants                 Print the project's variants as JSON and exit\n"
      << "\n"
      << "Lock consistency (docs/04-compiler-internals/wheel-distribution.md section 7):\n"
      << "  --check-lock                    Check that the NatPy distributions locked in uv.lock (natpy, natpy-stdlib\n"
      << "                                  and its payloads) are at this compiler's version; exit 0 consistent,\n"
      << "                                  1 inconsistent, 2 no usable lock. Takes no inputs\n"
      << "  --lock <uv.lock>                The lock to check (default: ./uv.lock, else the one next to the\n"
      << "                                  pyproject.toml found above the working directory)\n"
      << "\n"
      << "Installed docs (docs/04-compiler-internals/wheel-distribution.md section 7.1):\n"
      << "  --list-docs                     List the docs and assets of NatPy and of every installed NatPy library\n"
      << "                                  (<venv>/lib/natpy/{docs,assets}/<dist>/); exit 2 when none is found\n"
      << "  --list-docs-json                The same as a JSON document\n"
      << "  --host-flags                    Print what a C++ host of the selected bundles (--lib, --lib-search,\n"
      << "                                  --venv, the stdlib) needs to compile and link against them, and the\n"
      << "                                  run-time files to place beside it with --linkage shared; builds nothing\n"
      << "  --host-flags-json               The same as a JSON document\n"
      << "\n"
      << "Build execution and cache:\n"
      << "  -j, --jobs <N>                  Worker-pool size (default: hardware concurrency, -1)\n"
      << "  --cache-dir <dir>               Cache directory: the ThinLTO cache (default: .natpy-cache)\n"
      << "  --compile-cache <dir>           Compile cache shared by builds: objects reused by content across\n"
      << "                                  out-dirs and library versions (default: $NATPY_COMPILE_CACHE)\n"
      << "  --unity-build <n>               Compile the emitted modules about <n> to a translation unit\n"
      << "                                  (default: 0, one translation unit per module)\n"
      << "  --clean                         Delete every output the last build wrote, then build from scratch\n"
      << "  --no-incremental                Build from scratch and record no build state\n"
      << "\n"
      << "Information:\n"
      << "  -v, --verbose                   Verbose mode: emit detailed diagnostic info\n"
      << "  -h, --help                      Print this help message and exit\n"
      << "  --version                       Print version and exit\n";
  return oss.str();
}

std::vector<std::string> to_argv(const ParsedArgs& args) {
  const ParsedArgs defaults{};
  std::vector<std::string> argv;

  // An option is rendered when its field differs from the default or when it was given, so an explicit
  // `-O 0` or `-g0` survives the trip.
  auto wanted = [&args](const char* name, bool differs) {
    return differs || (name != nullptr && args.given.count(name) != 0);
  };
  auto add = [&argv](const char* option, const std::string& value) {
    argv.push_back(option);
    argv.push_back(value);
  };

  // --emit X also fixes compile_only, and -c is only another spelling of --emit cpp.
  const std::string emit = args.compile_only ? std::string("cpp") : args.emit;
  if (wanted("emit", emit != defaults.emit) || wanted("compile_only", false)) add("--emit", emit);

  for (const BoolOption& option : kBoolOptions) {
    if (args.*(option.field) != option.value) continue;  // another row spells the field's current value
    if (wanted(option.name, option.value != defaults.*(option.field))) argv.push_back(option.spelling);
  }

  for (const StringOption& option : kStringOptions) {
    if (wanted(option.name, args.*(option.field) != defaults.*(option.field))) add(option.spelling, args.*(option.field));
  }

  if (wanted("optimize", args.optimize != defaults.optimize)) add("-O", args.optimize);
  if (wanted("jobs", args.jobs != defaults.jobs)) add("-j", std::to_string(args.jobs));
  if (wanted("unity_build", args.unity_build != defaults.unity_build)) add("--unity-build", std::to_string(args.unity_build));
  if (wanted("sanitizers", !args.sanitizers.empty())) {
    std::string joined;
    for (const std::string& sanitizer : args.sanitizers) joined += (joined.empty() ? "" : ",") + sanitizer;
    argv.push_back("-fsanitize=" + joined);
  }

  for (const ListOption& option : kListOptions) {
    for (const std::string& element : args.*(option.field)) add(option.spelling, element);
  }
  for (const std::string& define : args.defines) add("-D", define);
  for (const std::string& define : args.export_defines) add("--export-define", define);
  for (const LibFlavor& flavor : args.lib_flavors) {
    add("--lib-flavor", flavor.lib.empty() ? flavor.flavor : flavor.lib + "=" + flavor.flavor);
  }

  for (const FileGroup& group : args.file_groups) {
    if (group.globs.empty()) continue;  // a group needs a glob to be spelled
    add("--file-group", group.globs.front());
    for (size_t i = 1; i < group.globs.size(); ++i) add("--group-glob", group.globs[i]);
    if (!group.optimize.empty()) add("--group-optimize", group.optimize);
    if (group.lto.has_value()) argv.push_back(*group.lto ? "--group-lto" : "--group-no-lto");
    for (const std::string& flag : group.flags) add("--group-flag", flag);
    if (group.replace_flags) argv.push_back("--group-replace-flags");
  }

  argv.insert(argv.end(), args.inputs.begin(), args.inputs.end());
  return argv;
}

std::string format_response_file(const std::vector<std::string>& tokens) {
  std::string text;
  for (const std::string& token : tokens) {
    text += quote_response_token(token);
    text += '\n';
  }
  return text;
}

}  // namespace natpy::cli
