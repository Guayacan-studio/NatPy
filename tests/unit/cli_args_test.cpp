// cli_args_test.cpp -- unit tests of src/cli/args.{h,cpp} and src/cli/config.{h,cpp}: option parsing, the
// `given` set, the `to_argv` / `format_response_file` round trip, and the ParsedArgs -> Config copy.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.

#include <algorithm>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <random>
#include <set>
#include <string>
#include <system_error>
#include <vector>

#include "../../src/cli/args.h"
#include "../../src/cli/config.h"
#include "test_check.h"

namespace {

using natpy::cli::ArgsResult;
using natpy::cli::ParsedArgs;
using Names = std::set<std::string>;
using Tokens = std::vector<std::string>;

ArgsResult parse(const Tokens& tokens) {
    std::vector<std::string> storage = {"natpy"};
    storage.insert(storage.end(), tokens.begin(), tokens.end());
    std::vector<char*> argv;
    for (std::string& token : storage) argv.push_back(token.data());
    return natpy::cli::parse_args(static_cast<int>(argv.size()), argv.data());
}

std::string show(const Tokens& tokens) {
    std::string text;
    for (const std::string& token : tokens) text += "[" + token + "]";
    return text;
}

std::string show(const Names& names) {
    std::string text;
    for (const std::string& name : names) text += "{" + name + "}";
    return text;
}

void check_tokens(const char* file, int line, const char* what, const Tokens& got, const Tokens& want) {
    if (got != want) {
        natpy::test::report_failure(file, line, std::string(what) + ": got " + show(got) + ", want " + show(want));
    }
}

void check_names(const char* file, int line, const char* what, const Names& got, const Names& want) {
    if (got != want) {
        natpy::test::report_failure(file, line, std::string(what) + ": got " + show(got) + ", want " + show(want));
    }
}

// Equal arguments, reported through their canonical rendering (which covers every field) and their `given` sets.
void check_same_args(const char* file, int line, const char* what, const ParsedArgs& got, const ParsedArgs& want) {
    if (!(got == want)) {
        natpy::test::report_failure(
            file, line,
            std::string(what) + ": got " + show(natpy::cli::to_argv(got)) + " given=" + show(got.given) + ", want " +
                show(natpy::cli::to_argv(want)) + " given=" + show(want.given));
    }
}

#define CHECK_TOKENS(got, want) check_tokens(__FILE__, __LINE__, #got, (got), (want))
#define CHECK_NAMES(got, want) check_names(__FILE__, __LINE__, #got, (got), (want))
#define CHECK_SAME_ARGS(got, want) check_same_args(__FILE__, __LINE__, #got, (got), (want))

// A file in the system temp directory, removed when the object dies.
class TempFile {
public:
    explicit TempFile(const std::string& contents) {
        static std::mt19937_64 generator{std::random_device{}()};
        path_ = std::filesystem::temp_directory_path() /
                ("natpy_cli_args_test_" + std::to_string(generator()) + ".rsp");
        std::ofstream out(path_, std::ios::binary);
        out << contents;
    }
    ~TempFile() {
        std::error_code ignored;
        std::filesystem::remove(path_, ignored);
    }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;

    // The command-line argument that names this file as a response file.
    std::string reference() const { return "@" + path_.string(); }

private:
    std::filesystem::path path_;
};

ArgsResult parse_response_file(const std::string& contents) {
    TempFile file(contents);
    return parse({file.reference()});
}

bool contains(const Tokens& tokens, const std::string& token) {
    return std::find(tokens.begin(), tokens.end(), token) != tokens.end();
}

// An argv token that starts with '@' is a response-file reference to parse_args; only a response file can
// hand such a value over (format_response_file quotes it).
bool has_at_token(const Tokens& tokens) {
    return std::any_of(tokens.begin(), tokens.end(),
                       [](const std::string& token) { return !token.empty() && token[0] == '@'; });
}

// Parses `tokens`, renders the result with to_argv and checks that parsing the rendering gives the very same
// arguments: directly as an argv and through a response file written by format_response_file. A rendering that
// holds an '@' token is only checked through the response file.
void check_round_trip(const Tokens& tokens) {
    const ArgsResult first =
        has_at_token(tokens) ? parse_response_file(natpy::cli::format_response_file(tokens)) : parse(tokens);
    if (!first.ok) {
        natpy::test::report_failure(__FILE__, __LINE__,
                                    "round trip: " + show(tokens) + " does not parse: " + first.error_message);
        return;
    }
    const Tokens rendered = natpy::cli::to_argv(first.args);

    if (!has_at_token(rendered)) {
        const ArgsResult direct = parse(rendered);
        NATPY_CHECK(direct.ok);
        CHECK_SAME_ARGS(direct.args, first.args);
        // Rendering is canonical: rendering the re-parsed arguments gives the same argv.
        CHECK_TOKENS(natpy::cli::to_argv(direct.args), rendered);
    }

    const ArgsResult through_file = parse_response_file(natpy::cli::format_response_file(rendered));
    NATPY_CHECK(through_file.ok);
    CHECK_SAME_ARGS(through_file.args, first.args);
    CHECK_TOKENS(natpy::cli::to_argv(through_file.args), rendered);
}

// --- the classic options -------------------------------------------------------------------------------------

void test_classic_options() {
    {
        const ArgsResult result = parse({"-O", "2", "-g", "--no-gc", "-I", "src", "a.py"});
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK_EQ(result.args.optimize, "2");
        NATPY_CHECK(result.args.debug);
        NATPY_CHECK(result.args.no_gc);
        NATPY_CHECK_EQ(result.args.source_paths.size(), 1u);
        NATPY_CHECK_EQ(result.args.inputs.size(), 1u);
        CHECK_NAMES(result.args.given, Names({"optimize", "debug", "no_gc", "source_paths"}));
    }

    // An unknown option is a usage error, and so is a glued option whose value is invalid.
    for (const Tokens& tokens : std::vector<Tokens>{{"--definitely-not-an-option"}, {"-Obad"}, {"-j4"}, {"-"}}) {
        const ArgsResult result = parse(tokens);
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
    }

    // Positional arguments are not options: nothing is recorded for them.
    {
        const ArgsResult result = parse({"a.py", "pkg"});
        NATPY_CHECK(result.ok);
        CHECK_TOKENS(result.args.inputs, Tokens({"a.py", "pkg"}));
        NATPY_CHECK(result.args.given.empty());
    }

    NATPY_CHECK(parse({"-h"}).args.show_help);
    NATPY_CHECK(parse({"--version"}).args.show_version);
    check_round_trip({"--version", "-h"});

    // Errors keep their wording.
    NATPY_CHECK_EQ(parse({"-O", "9"}).error_message, "natpy: -O must be one of 0|1|2|3|s|z, got '9'");
    NATPY_CHECK_EQ(parse({"--error-format", "xml"}).error_message,
                   "natpy: --error-format must be one of human|json|msvc, got 'xml'");
    NATPY_CHECK_EQ(parse({"--color", "yes"}).error_message, "natpy: --color must be one of auto|off|on, got 'yes'");
    // main styles a usage error by the --color given before it, so a failed parse keeps it.
    NATPY_CHECK_EQ(parse({"--color", "off", "-O", "9"}).args.color, std::string("off"));
    NATPY_CHECK_EQ(parse({"--vs-version", "2019"}).error_message, "natpy: --vs-version must be one of 2022|2026|auto, got '2019'");
    NATPY_CHECK_EQ(parse({"--vs-backend", "rc"}).error_message, "natpy: --vs-backend must be one of gc|no_gc, got 'rc'");
    NATPY_CHECK_EQ(parse({"--emit-vcxproj", ""}).error_message, "natpy: --emit-vcxproj must not be empty");
    NATPY_CHECK_EQ(parse({"--emit-ninja", "build.ninja"}).error_message, "natpy: unknown option '--emit-ninja'");
    NATPY_CHECK_EQ(parse({"--windows-toolchain", "gcc"}).error_message,
                   "natpy: --windows-toolchain must be one of mingw|msvc|clang-cl, got 'gcc'");
    NATPY_CHECK_EQ(parse({"--bogus"}).error_message, "natpy: unknown option '--bogus'");
    NATPY_CHECK_EQ(parse({"-I"}).error_message, "natpy: option '-I' requires an argument");
    NATPY_CHECK_EQ(parse({"--source-path"}).error_message, "natpy: option '--source-path' requires an argument");
    NATPY_CHECK_EQ(parse({"-fsanitize=bogus"}).error_message,
                   "natpy: -fsanitize supports address|undefined|thread, got 'bogus'");
    NATPY_CHECK_EQ(parse({"-j", "-2"}).exit_code, 2);

    // -fsanitize= unions across occurrences, sorted; an empty list is still a (replacing) occurrence.
    {
        const ArgsResult result = parse({"-fsanitize=undefined", "-fsanitize=address,undefined"});
        CHECK_TOKENS(result.args.sanitizers, Tokens({"address", "undefined"}));
        CHECK_NAMES(result.args.given, Names({"sanitizers"}));
        const ArgsResult empty = parse({"-fsanitize="});
        NATPY_CHECK(empty.ok);
        NATPY_CHECK(empty.args.sanitizers.empty());
        CHECK_NAMES(empty.args.given, Names({"sanitizers"}));
    }

    // --native-archive stays its own list: the stdlib build relies on it.
    {
        const ArgsResult result = parse({"--native-archive", "libminiz.a"});
        CHECK_TOKENS(result.args.native_archives, Tokens({"libminiz.a"}));
        NATPY_CHECK(result.args.link_inputs.empty());
    }
}

// --- every flag records the field it sets ------------------------------------------------------------------------

struct GivenCase {
    Tokens tokens;
    Names given;
};

void test_given_per_flag() {
    const std::vector<GivenCase> cases = {
        // Existing options.
        {{"-v"}, {"verbose"}},
        {{"--verbose"}, {"verbose"}},
        {{"--check"}, {"check"}},
        {{"-g"}, {"debug"}},
        {{"-flto"}, {"flto"}},
        {{"-frefcount-opt"}, {"refcount_opt"}},
        {{"-fno-refcount-opt"}, {"refcount_opt"}},
        {{"-fstore-effect-pins"}, {"store_effect_pins"}},
        {{"-fno-store-effect-pins"}, {"store_effect_pins"}},
        {{"-fnoexcept-inference"}, {"noexcept_inference"}},
        {{"-fno-noexcept-inference"}, {"noexcept_inference"}},
        {{"--no-gc"}, {"no_gc"}},
        {{"--no-stdlib"}, {"no_stdlib"}},
        {{"--rebuild-pch"}, {"rebuild_pch"}},
        {{"--no-pch"}, {"no_pch"}},
        {{"--no-line-directives"}, {"no_line_directives"}},
        {{"--clean"}, {"clean"}},
        {{"--no-incremental"}, {"no_incremental"}},
        {{"--embed-source"}, {"embed_source"}},
        {{"--bundle-merge"}, {"bundle_merge"}},
        {{"-c"}, {"compile_only", "emit"}},
        {{"--compile-only"}, {"compile_only", "emit"}},
        {{"-I", "d"}, {"source_paths"}},
        {{"--source-path", "d"}, {"source_paths"}},
        {{"--lib", "d"}, {"lib_paths"}},
        {{"--lib-name", "n"}, {"lib_name"}},
        {{"--lib-version", "1.0"}, {"lib_version"}},
        {{"--stdlib-flavor", "o0"}, {"stdlib_flavor"}},
        {{"--native-archive", "a.a"}, {"native_archives"}},
        {{"-fsanitize=address"}, {"sanitizers"}},
        {{"--target", "t"}, {"target"}},
        {{"--windows-toolchain", "msvc"}, {"windows_toolchain"}},
        {{"-o", "x"}, {"output"}},
        {{"--output", "x"}, {"output"}},
        {{"--out-dir", "d"}, {"out_dir"}},
        {{"--main", "m"}, {"main_module"}},
        {{"--error-format", "json"}, {"error_format"}},
        {{"--error-format", "msvc"}, {"error_format"}},
        {{"--color", "on"}, {"color"}},
        {{"--color", "off"}, {"color"}},
        {{"--emit-vcxproj", "vs"}, {"emit_vcxproj"}},
        {{"--vs-debug-env", "A=1"}, {"vs_debug_env"}},
        {{"--emit", "library"}, {"emit", "compile_only"}},
        {{"--emit", "binary"}, {"emit", "compile_only"}},
        {{"--emit", "cpp"}, {"emit", "compile_only"}},
        {{"-j", "2"}, {"jobs"}},
        {{"--jobs", "2"}, {"jobs"}},
        {{"--cache-dir", "d"}, {"cache_dir"}},
        {{"--cxx", "c"}, {"cxx"}},
        {{"--ar", "a"}, {"ar"}},
        {{"--lto-cache", "d"}, {"lto_cache"}},
        {{"--lto-cache=d"}, {"lto_cache"}},
        {{"--ast-bridge", "python"}, {"ast_bridge"}},
        {{"--ast-bridge=python"}, {"ast_bridge"}},
        {{"--cxxflags", "-a"}, {"cxxflags"}},
        {{"--ldflags", "-a"}, {"ldflags"}},
        {{"-O", "2"}, {"optimize"}},
        {{"-O2"}, {"optimize"}},
        // The options of project mode and native sources.
        {{"-D", "A"}, {"defines"}},
        {{"-DA=1"}, {"defines"}},
        {{"--define", "A=1"}, {"defines"}},
        {{"--include-dir", "d"}, {"include_dirs"}},
        {{"--cc", "clang"}, {"cc"}},
        {{"--ccflags", "-a"}, {"ccflags"}},
        {{"--ccflag", "-a"}, {"ccflags"}},
        {{"--cflags", "-a"}, {"cflags"}},
        {{"--cflag", "-a"}, {"cflags"}},
        {{"--objcflags", "-a"}, {"objcflags"}},
        {{"--objcflag", "-a"}, {"objcflags"}},
        {{"--cxxflag", "-a"}, {"cxxflags"}},
        {{"--ldflag", "-a"}, {"ldflags"}},
        {{"--extra-source", "a.c"}, {"extra_sources"}},
        {{"--link-input", "a.a"}, {"link_inputs"}},
        {{"--export-ldflags", "-a"}, {"export_ldflags"}},
        {{"--export-ldflag", "-a"}, {"export_ldflags"}},
        {{"--lib-search", "d"}, {"lib_search"}},
        {{"--venv", "d"}, {"venv"}},
        {{"--lib-flavor", "o0"}, {"lib_flavors"}},
        {{"--lib-flavor", "lib=o0"}, {"lib_flavors"}},
        {{"--lib-distribution", "dist"}, {"lib_distribution"}},
        {{"-fno-lto"}, {"flto"}},
        {{"-g0"}, {"debug"}},
        {{"--no-lto-cache"}, {"no_lto_cache"}},
        {{"--project", "p"}, {"project"}},
        {{"--variant", "v"}, {"variant"}},
        {{"--list-variants"}, {"list_variants"}},
        {{"--emit", "wheel"}, {"emit", "compile_only"}},
        {{"--emit", "umbrella-wheel"}, {"emit", "compile_only"}},
    };
    for (const GivenCase& test : cases) {
        const ArgsResult result = parse(test.tokens);
        if (!result.ok) {
            natpy::test::report_failure(__FILE__, __LINE__, show(test.tokens) + " does not parse: " + result.error_message);
            continue;
        }
        if (result.args.given != test.given) {
            natpy::test::report_failure(__FILE__, __LINE__,
                                        show(test.tokens) + ": given " + show(result.args.given) + ", want " + show(test.given));
        }
        check_round_trip(test.tokens);
    }
}

// --- the new options -----------------------------------------------------------------------------------------------

void test_new_flag_values() {
    NATPY_CHECK_EQ(parse({"--cc", "clang"}).args.cc, "clang");
    NATPY_CHECK_EQ(parse({"--venv", ".venv"}).args.venv, ".venv");
    NATPY_CHECK_EQ(parse({"--lib-distribution", "mylib"}).args.lib_distribution, "mylib");
    NATPY_CHECK_EQ(parse({"--project", "proj"}).args.project, "proj");
    NATPY_CHECK_EQ(parse({"--variant", "ps5"}).args.variant, "ps5");
    NATPY_CHECK(parse({"--list-variants"}).args.list_variants);
    CHECK_TOKENS(parse({"--include-dir", "a", "--include-dir", "b"}).args.include_dirs, Tokens({"a", "b"}));
    CHECK_TOKENS(parse({"--link-input", "a.a", "--link-input", "b.o"}).args.link_inputs, Tokens({"a.a", "b.o"}));
    CHECK_TOKENS(parse({"--lib-search", "a", "--lib-search", "b"}).args.lib_search, Tokens({"a", "b"}));

    // The project-only emit kinds are accepted here; project_mode::select_project rejects them in classic mode.
    for (const char* kind : {"wheel", "umbrella-wheel", "binary", "static", "shared", "library", "cpp"}) {
        const ArgsResult result = parse({"--emit", kind});
        NATPY_CHECK(result.ok);
        NATPY_CHECK_EQ(result.args.emit, kind);
    }
    NATPY_CHECK(!parse({"--emit", "bogus"}).ok);
    NATPY_CHECK_EQ(parse({"--emit", "bogus"}).exit_code, 2);
}

// --- --entry-name ---------------------------------------------------------------------------------------------------------

void test_entry_name() {
    for (const char* name : {"natpy_main", "_x", "SDL_main", "x1", "main"}) {
        const ArgsResult result = parse({"--entry-name", name});
        NATPY_CHECK(result.ok);
        NATPY_CHECK_EQ(result.args.entry_name, name);
        NATPY_CHECK(result.args.given.count("entry_name") == 1);
        check_round_trip({"--entry-name", name, "--main", "app.main"});
    }
    CHECK_TOKENS(natpy::cli::to_argv(parse({"--entry-name", "natpy_main"}).args),
                 Tokens({"--entry-name", "natpy_main"}));
    NATPY_CHECK(parse({}).args.entry_name.empty());

    // Rejected names: a usage error (exit 2) that names the option, the value and the reason.
    const struct {
        const char* name;
        const char* reason;
    } rejected[] = {
        {"1x", "is not a C identifier"},
        {"a-b", "is not a C identifier"},
        {"a b", "is not a C identifier"},
        {"class", "is a C++ keyword"},
        {"int", "is a C++ keyword"},
        {"co_await", "is a C++ keyword"},
        {"__x", "is reserved for the implementation"},
        {"_X", "is reserved for the implementation"},
        {"__natpy_main", "is reserved for natpy's generated code"},
        {"wmain", "another kind of Windows program"},
        {"WinMain", "another kind of Windows program"},
        {"wWinMain", "another kind of Windows program"},
        {"DllMain", "another kind of Windows program"},
        {"_tmain", "another kind of Windows program"},
    };
    for (const auto& entry : rejected) {
        const ArgsResult result = parse({"--entry-name", entry.name});
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
        NATPY_CHECK(result.error_message.find(std::string("--entry-name '") + entry.name + "' ") != std::string::npos);
        NATPY_CHECK(result.error_message.find(entry.reason) != std::string::npos);
    }
    const ArgsResult empty = parse({"--entry-name", ""});
    NATPY_CHECK(!empty.ok);
    NATPY_CHECK_EQ(empty.exit_code, 2);
    NATPY_CHECK(empty.error_message.find("--entry-name must not be empty") != std::string::npos);
    NATPY_CHECK(!parse({"--entry-name"}).ok);

    // `_x` and `_1` are fine: only `_` followed by an uppercase letter is reserved.
    NATPY_CHECK(natpy::cli::is_valid_entry_name("_1"));
    std::string why;
    NATPY_CHECK(!natpy::cli::is_valid_entry_name("", &why));
    NATPY_CHECK_EQ(why, "is empty");

    // The Config carries it.
    natpy::cli::ParsedArgs args;
    args.entry_name = "natpy_main";
    const natpy::cli::Config named = natpy::cli::build_config(args);
    NATPY_CHECK_EQ(named.entry_name, "natpy_main");
}

// --- --lib-version git, --require-tag ---------------------------------------------------------------------------------------

void test_library_version_options() {
    // `git` is an ordinary --lib-version string here; it is interpreted after parsing.
    NATPY_CHECK_EQ(parse({"--emit", "library", "--lib-version", "git"}).args.lib_version, "git");
    check_round_trip({"--emit", "library", "--lib-version", "git", "--require-tag", "v1.1"});

    const ArgsResult gated = parse({"--require-tag", "v1.1"});
    NATPY_CHECK(gated.ok);
    NATPY_CHECK_EQ(gated.args.require_tag, "v1.1");
    NATPY_CHECK(gated.args.given.count("require_tag") == 1);
    CHECK_TOKENS(natpy::cli::to_argv(gated.args), Tokens({"--require-tag", "v1.1"}));
    NATPY_CHECK(parse({}).args.require_tag.empty());

    // A gate that is empty would accept anything: refused, never silently disabled.
    const ArgsResult empty = parse({"--require-tag", ""});
    NATPY_CHECK(!empty.ok);
    NATPY_CHECK_EQ(empty.exit_code, 2);
    NATPY_CHECK(empty.error_message.find("--require-tag must not be empty") != std::string::npos);
    NATPY_CHECK(!parse({"--require-tag"}).ok);

    natpy::cli::ParsedArgs args;
    args.lib_version = "git";
    args.require_tag = "v1.1";
    const natpy::cli::Config config = natpy::cli::build_config(args);
    NATPY_CHECK_EQ(config.lib_version, "git");
    NATPY_CHECK_EQ(config.require_tag, "v1.1");
}

// --- --export-ccflags, --export-define, --export-include-dir, --strict-exports ----------------------------------------------

void test_export_compile_options() {
    const ArgsResult result = parse({"--emit", "library", "--export-ccflags", "-a  -b", "--export-ccflag", "-x y",
                                     "--export-define", "A=1", "--export-define", "B", "--export-define", "A=2",
                                     "--export-include-dir", "${SDK}/inc", "--export-include-dir", "${SDK}/inc2",
                                     "--strict-exports"});
    NATPY_REQUIRE(result.ok);
    // The plural splits on whitespace, the singular never; a later define of a name replaces the earlier in place.
    CHECK_TOKENS(result.args.export_ccflags, Tokens({"-a", "-b", "-x y"}));
    CHECK_TOKENS(result.args.export_defines, Tokens({"A=2", "B"}));
    CHECK_TOKENS(result.args.export_include_dirs, Tokens({"${SDK}/inc", "${SDK}/inc2"}));
    NATPY_CHECK(result.args.strict_exports);
    CHECK_NAMES(result.args.given,
                Names({"emit", "compile_only", "export_ccflags", "export_defines", "export_include_dirs", "strict_exports"}));
    const Tokens rendered = natpy::cli::to_argv(result.args);
    NATPY_CHECK(contains(rendered, "--export-ccflag") && !contains(rendered, "--export-ccflags"));
    NATPY_CHECK(contains(rendered, "--export-define") && contains(rendered, "--strict-exports"));
    check_round_trip({"--emit", "library", "--export-ccflags", "-a  -b", "--export-ccflag", "-x y", "--export-define",
                      "A=1", "--export-define", "B", "--export-include-dir", "${SDK}/inc with space",
                      "--strict-exports"});
    // They are independent of the build's own settings.
    NATPY_CHECK(result.args.ccflags.empty() && result.args.defines.empty() && result.args.include_dirs.empty());

    // A macro name is an identifier, and a sanitizer goes through -fsanitize=.
    for (const char* bad : {"1x", "a-b", "=1", "", "A B=1"}) {
        const ArgsResult refused = parse({"--export-define", bad});
        NATPY_CHECK(!refused.ok);
        NATPY_CHECK_EQ(refused.exit_code, 2);
        NATPY_CHECK(refused.error_message.find("invalid macro definition") != std::string::npos);
    }
    NATPY_CHECK(!parse({"--export-define"}).ok);
    NATPY_CHECK(!parse({"--export-ccflag", "-fsanitize=address"}).ok);
    NATPY_CHECK(!parse({"--export-include-dir"}).ok);

    natpy::cli::ParsedArgs args;
    args.export_ccflags = {"-I${SDK}"};
    args.export_defines = {"X=1"};
    args.export_include_dirs = {"${SDK}/i"};
    args.strict_exports = true;
    const natpy::cli::Config config = natpy::cli::build_config(args);
    NATPY_CHECK(config.export_ccflags == args.export_ccflags);
    NATPY_CHECK(config.export_defines == args.export_defines);
    NATPY_CHECK(config.export_include_dirs == args.export_include_dirs);
    NATPY_CHECK(config.strict_exports);
}

// --- --check-lock, --lock -----------------------------------------------------------------------------------------------------

void test_check_lock_options() {
    const ArgsResult plain = parse({"--check-lock"});
    NATPY_CHECK(plain.ok);
    NATPY_CHECK(plain.args.check_lock);
    NATPY_CHECK(plain.args.lock.empty());
    NATPY_CHECK(plain.args.given.count("check_lock") == 1);

    const ArgsResult named = parse({"--check-lock", "--lock", "proj/uv.lock", "--error-format", "json"});
    NATPY_CHECK(named.ok);
    NATPY_CHECK_EQ(named.args.lock, "proj/uv.lock");
    NATPY_CHECK(named.args.given.count("lock") == 1);
    check_round_trip({"--check-lock", "--lock", "proj/uv.lock"});

    NATPY_CHECK(!parse({"--lock"}).ok);
    const ArgsResult empty = parse({"--check-lock", "--lock", ""});
    NATPY_CHECK(!empty.ok);
    NATPY_CHECK_EQ(empty.exit_code, 2);
    NATPY_CHECK(!parse({}).args.check_lock);
    NATPY_CHECK_EQ(parse({"--lock", "uv.lock"}).error_message, "natpy: --lock needs --check-lock");
}

// The modes that are no build refuse everything a build takes, and each other.
void test_distinct_modes() {
    const auto clash = [](const Tokens& tokens) { return parse(tokens).error_message; };
    for (const char* mode : {"--check-lock", "--list-docs", "--list-docs-json", "--host-flags", "--host-flags-json"}) {
        NATPY_CHECK(parse({mode}).ok);
        const std::string refused = std::string("natpy: ") + mode + " cannot be combined with ";
        NATPY_CHECK_EQ(clash({mode, "app.py"}), refused + "an input (app.py)");
        NATPY_CHECK_EQ(clash({mode, "-c"}), refused + "--emit or -c");
        NATPY_CHECK_EQ(clash({mode, "--variant", "v"}), refused + "--variant");
        for (const char* other : {"--check", "--clean", "--bundle-merge", "--list-variants"}) {
            NATPY_CHECK_EQ(clash({mode, other}), refused + other);
        }
        // --list-docs reads the environment of the project that is named.
        const bool docs = std::string(mode).starts_with("--list-docs");
        NATPY_CHECK_EQ(clash({mode, "--project", "p"}), docs ? "" : refused + "--project");
    }
    NATPY_CHECK_EQ(clash({"--list-docs", "--list-docs-json"}), "natpy: --list-docs cannot be combined with --list-docs-json");
}

// The values the topic tests leave.
void test_rarer_values() {
    for (const char* value : {"static", "shared"}) NATPY_CHECK_EQ(parse({"--linkage", value}).args.linkage, value);
    NATPY_CHECK_EQ(parse({"--linkage", "dynamic"}).error_message, "natpy: --linkage must be one of static|shared, got 'dynamic'");
    NATPY_CHECK_EQ(parse({"--emit", "shared", "--linkage", "static"}).error_message,
                   "natpy: --emit shared builds a shared library; it cannot be combined with --linkage static");
    NATPY_CHECK(parse({"--emit", "shared", "--linkage", "shared"}).ok);
    NATPY_CHECK(parse({"--linkage", "static"}).ok);
    NATPY_CHECK_EQ(natpy::cli::build_config(parse({"--emit", "shared"}).args).linkage, "shared");
    // An Android library holds the libraries it uses, so its NatPy bundles are the static ones.
    const std::vector<std::string> android = {"--emit", "shared", "--target", "android-x86_64"};
    NATPY_CHECK_EQ(natpy::cli::build_config(parse(android).args).linkage, "static");
    NATPY_CHECK(parse({"--emit", "shared", "--target", "android-x86_64", "--linkage", "static"}).ok);
    for (const char* id : {"org.example.lib", "a-1"}) NATPY_CHECK_EQ(parse({"--lib-bundle-id", id}).args.lib_bundle_id, id);
    for (const char* id : {"", ".a", "a.", "a..b", "a b"}) NATPY_CHECK(!parse({"--lib-bundle-id", id}).ok);
    for (const char* number : {"", "x", "3x", "-", "99999999999"}) NATPY_CHECK(!parse({"-j", number}).ok);
    NATPY_CHECK_EQ(parse({"--unity-build", "8"}).args.unity_build, 8);
    check_round_trip({"--unity-build", "8"});
    for (const char* number : {"-1", "x"}) NATPY_CHECK(!parse({"--unity-build", number}).ok);
    NATPY_CHECK(!parse({"--unity-build"}).ok);
    for (const char* option : {"-O7", "-Ofast", "--lto-cachex", "-"}) NATPY_CHECK(!parse({option}).ok);
    NATPY_CHECK_EQ(parse({"-O1"}).args.optimize, "1");
    NATPY_CHECK_EQ(parse({"--lto-cache=d"}).args.lto_cache, "d");
    // An unterminated quote runs to the end of a response file, and blank lines make no token.
    const TempFile response("\n\n  a.py \"b c.py");
    NATPY_CHECK((parse({response.reference()}).args.inputs == Tokens{"a.py", "b c.py"}));
    NATPY_CHECK(parse({"-Da{=1"}).ok == false);
    std::string why;
    for (const char* name : {"a{", "a:", "1a"}) NATPY_CHECK(!natpy::cli::is_valid_entry_name(name, &why));
    NATPY_CHECK(natpy::cli::is_valid_entry_name("_"));
    NATPY_CHECK(!natpy::cli::is_valid_entry_name("int"));   // no reason requested
    // A group that selects nothing has no spelling.
    natpy::cli::ParsedArgs groups;
    groups.file_groups = {natpy::cli::FileGroup{}};
    NATPY_CHECK(natpy::cli::to_argv(groups).empty());

    // cl.exe knows one sanitizer and spells it its own way; on another host the toolchain setting is not read.
    const natpy::cli::ParsedArgs msvc = parse({"-fsanitize=address", "--windows-toolchain", "msvc"}).args;
    const natpy::cli::Config windows = natpy::cli::build_config(msvc, natpy::backend::HostPlatform::Windows);
    NATPY_CHECK((windows.cxxflags == Tokens{"/fsanitize=address"}));
    NATPY_CHECK(windows.ldflags.empty());
    const natpy::cli::ParsedArgs both = parse({"-fsanitize=undefined,address"}).args;
    for (const auto host : {natpy::backend::HostPlatform::Windows, natpy::backend::HostPlatform::Linux}) {
        const natpy::cli::Config config = natpy::cli::build_config(both, host);
        NATPY_CHECK((config.cxxflags == Tokens{"-fsanitize=address,undefined"} && config.ldflags == config.cxxflags));
    }
    NATPY_CHECK((natpy::cli::build_config(msvc, natpy::backend::HostPlatform::MacOS).cxxflags == Tokens{"-fsanitize=address"}));
    NATPY_CHECK_EQ(natpy::cli::build_config(parse({"-frtti"}).args).rtti.value_or(false), true);
    NATPY_CHECK(natpy::cli::build_config(parse({"--host-flags"}).args).host_flags);
    NATPY_CHECK(natpy::cli::build_config(parse({"--host-flags-json"}).args).host_flags);

    // $NATPY_COMPILE_CACHE is the default of --compile-cache.
#if defined(_WIN32)
    _putenv_s("NATPY_COMPILE_CACHE", "from-env");
#else
    setenv("NATPY_COMPILE_CACHE", "from-env", 1);
#endif
    NATPY_CHECK_EQ(natpy::cli::build_config({}).compile_cache, "from-env");
    NATPY_CHECK_EQ(natpy::cli::build_config(parse({"--compile-cache", "c"}).args).compile_cache, "c");
#if defined(_WIN32)
    _putenv_s("NATPY_COMPILE_CACHE", "");
#else
    unsetenv("NATPY_COMPILE_CACHE");
#endif
    NATPY_CHECK_EQ(natpy::cli::build_config({}).compile_cache, "");
}

// --- -D --------------------------------------------------------------------------------------------------------------

void test_defines() {
    // Spaced, glued and --define spellings.
    CHECK_TOKENS(parse({"-D", "A=1", "-DB", "--define", "C=x y", "-DD="}).args.defines,
                 Tokens({"A=1", "B", "C=x y", "D="}));

    // A later definition of a name replaces the value and keeps the first position.
    CHECK_TOKENS(parse({"-DA=1", "-DB=2", "-DA=3"}).args.defines, Tokens({"A=3", "B=2"}));
    CHECK_TOKENS(parse({"-D", "A=1", "--define", "A"}).args.defines, Tokens({"A"}));
    CHECK_TOKENS(parse({"-DA", "-DA=x=y"}).args.defines, Tokens({"A=x=y"}));
    CHECK_TOKENS(parse({"-DAB=1", "-DA=2", "-DAB=3"}).args.defines, Tokens({"AB=3", "A=2"}));
    CHECK_TOKENS(parse({"-D_x9=quote\"s'"}).args.defines, Tokens({"_x9=quote\"s'"}));
    CHECK_NAMES(parse({"-DA=1", "-DA=2"}).args.given, Names({"defines"}));

    // The name must be [A-Za-z_][A-Za-z0-9_]*.
    for (const char* definition : {"1A", "=x", "A-B", "", "A B", "A(x)=1", "-DA", "caf\xc3\xa9=1", ".A"}) {
        for (const char* spelling : {"-D", "--define"}) {
            const ArgsResult result = parse({spelling, definition});
            if (result.ok || result.exit_code != 2) {
                natpy::test::report_failure(__FILE__, __LINE__,
                                            std::string(spelling) + " " + definition + " must be a usage error");
            }
        }
    }
    for (const char* glued : {"-D1A", "-D=x", "-DA-B", "-DA(x)=1"}) {
        const ArgsResult result = parse({glued});
        if (result.ok || result.exit_code != 2) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string(glued) + " must be a usage error");
        }
    }
    NATPY_CHECK(parse({"-D", "1A"}).error_message.find("1A") != std::string::npos);

    check_round_trip({"-DA=1", "-DB", "-DA=2", "--define", "C=a b", "-D", "D=x\"y'z"});
}

// --- --extra-source --------------------------------------------------------------------------------------------------

void test_extra_source() {
    for (const char* file : {"a.c", "a.cpp", "a.cc", "a.cxx", "a.c++", "a.m", "a.mm", "dir.x/A.CPP", "dir with space/a.MM",
                             "C:\\native\\glue.m"}) {
        const ArgsResult result = parse({"--extra-source", file});
        if (!result.ok) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string(file) + " must be accepted: " + result.error_message);
        } else {
            CHECK_TOKENS(result.args.extra_sources, Tokens({file}));
        }
    }
    for (const char* file : {"a.h", "a.hpp", "a.txt", "a.o", "a.py", "a", "", "dir.cpp/a", "a.cpp/", "a.s"}) {
        const ArgsResult result = parse({"--extra-source", file});
        if (result.ok || result.exit_code != 2 || result.error_message.find("--extra-source") == std::string::npos) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("'") + file + "' must be a usage error");
        }
    }
}

// --- --emit, -c and the compile-only state -----------------------------------------------------------------------------

void test_emit_and_compile_only() {
    {
        const ArgsResult result = parse({"-c"});
        NATPY_CHECK(result.args.compile_only);
        NATPY_CHECK_EQ(result.args.emit, "cpp");
    }
    // A later --emit undoes an earlier -c.
    {
        const ArgsResult result = parse({"-c", "--emit", "binary"});
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK(!result.args.compile_only);
        NATPY_CHECK_EQ(result.args.emit, "binary");
        CHECK_NAMES(result.args.given, Names({"compile_only", "emit"}));
        check_round_trip({"-c", "--emit", "binary"});
    }
    {
        const ArgsResult result = parse({"--compile-only", "--emit", "library"});
        NATPY_CHECK(!result.args.compile_only);
        NATPY_CHECK_EQ(result.args.emit, "library");
    }
    // A later -c wins over an earlier --emit.
    {
        const ArgsResult result = parse({"--emit", "binary", "-c"});
        NATPY_CHECK(result.args.compile_only);
        NATPY_CHECK_EQ(result.args.emit, "cpp");
    }
    {
        NATPY_CHECK(parse({"--emit", "cpp"}).args.compile_only);
        NATPY_CHECK(!parse({"--emit", "cpp", "--emit", "library"}).args.compile_only);
        NATPY_CHECK(!parse({"--emit", "wheel"}).args.compile_only);
    }
    // A rendering never spells an emit kind twice, so the state survives whichever options were given.
    {
        ParsedArgs args;
        args.compile_only = true;
        args.emit = "cpp";
        CHECK_TOKENS(natpy::cli::to_argv(args), Tokens({"--emit", "cpp"}));
        const ArgsResult back = parse(natpy::cli::to_argv(args));
        NATPY_CHECK(back.args.compile_only);
        NATPY_CHECK_EQ(back.args.emit, "cpp");
    }
    check_round_trip({"-c"});
    check_round_trip({"--emit", "cpp"});
    check_round_trip({"--emit", "wheel"});
    check_round_trip({"--emit", "umbrella-wheel", "--variant", "v"});
}

// --- glued forms -------------------------------------------------------------------------------------------------------

void test_glued_forms() {
    NATPY_CHECK_EQ(parse({"--lto-cache=cache dir/lto"}).args.lto_cache, "cache dir/lto");
    NATPY_CHECK_EQ(parse({"--lto-cache=a=b"}).args.lto_cache, "a=b");
    NATPY_CHECK_EQ(parse({"--lto-cache", "spaced"}).args.lto_cache, "spaced");
    {
        // An empty value is the driver default but still a given option.
        const ArgsResult result = parse({"--lto-cache="});
        NATPY_CHECK(result.ok);
        NATPY_CHECK_EQ(result.args.lto_cache, "");
        CHECK_NAMES(result.args.given, Names({"lto_cache"}));
        check_round_trip({"--lto-cache="});
    }
    NATPY_CHECK_EQ(parse({"--ast-bridge=python"}).args.ast_bridge, "python");
    NATPY_CHECK_EQ(parse({"--ast-bridge=native"}).args.ast_bridge, "native");
    NATPY_CHECK_EQ(parse({"--ast-bridge", "python"}).args.ast_bridge, "python");
    {
        const ArgsResult result = parse({"--ast-bridge=perl"});
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
        NATPY_CHECK_EQ(result.error_message, "natpy: --ast-bridge must be one of native|python, got 'perl'");
    }
    NATPY_CHECK(!parse({"--ast-bridge="}).ok);
    // Only the options documented as glued accept `=`.
    NATPY_CHECK(!parse({"--cxx=clang"}).ok);
    NATPY_CHECK(!parse({"--output=a"}).ok);
    NATPY_CHECK_EQ(parse({"-O2"}).args.optimize, "2");
    NATPY_CHECK_EQ(parse({"-Oz"}).args.optimize, "z");
    NATPY_CHECK_EQ(parse({"-DX=1"}).args.defines.size(), 1u);
}

// --- singular and plural flag lists -------------------------------------------------------------------------------------

void test_singular_and_plural_flags() {
    struct Pair {
        const char* plural;
        const char* singular;
        Tokens ParsedArgs::* field;
    };
    const Pair pairs[] = {
        {"--cxxflags", "--cxxflag", &ParsedArgs::cxxflags},
        {"--ldflags", "--ldflag", &ParsedArgs::ldflags},
        {"--ccflags", "--ccflag", &ParsedArgs::ccflags},
        {"--cflags", "--cflag", &ParsedArgs::cflags},
        {"--objcflags", "--objcflag", &ParsedArgs::objcflags},
        {"--export-ldflags", "--export-ldflag", &ParsedArgs::export_ldflags},
    };
    for (const Pair& pair : pairs) {
        // The plural spelling splits on whitespace, one list per occurrence, appended in order.
        const ArgsResult plural = parse({pair.plural, "-a  -b\t-c", pair.plural, "-d"});
        NATPY_REQUIRE(plural.ok);
        CHECK_TOKENS(plural.args.*(pair.field), Tokens({"-a", "-b", "-c", "-d"}));
        // The singular spelling appends exactly one token, whatever it holds.
        const ArgsResult singular = parse({pair.singular, "-a -b", pair.singular, "", pair.singular, "-c"});
        NATPY_REQUIRE(singular.ok);
        CHECK_TOKENS(singular.args.*(pair.field), Tokens({"-a -b", "", "-c"}));
        // Whitespace only: nothing is appended and nothing is given.
        const ArgsResult blank = parse({pair.plural, "  "});
        NATPY_CHECK(blank.ok);
        NATPY_CHECK((blank.args.*(pair.field)).empty());
        NATPY_CHECK(blank.args.given.empty());
        // A missing argument is a usage error naming the spelling.
        for (const char* spelling : {pair.plural, pair.singular}) {
            const ArgsResult missing = parse({spelling});
            NATPY_CHECK(!missing.ok);
            NATPY_CHECK_EQ(missing.exit_code, 2);
            NATPY_CHECK_EQ(missing.error_message, std::string("natpy: option '") + spelling + "' requires an argument");
        }
    }

    // The same lists in one invocation stay separate.
    {
        const ArgsResult result = parse({"--ccflag", "-x", "--cflag", "-y", "--objcflag", "-z", "--cxxflag", "-w"});
        CHECK_TOKENS(result.args.ccflags, Tokens({"-x"}));
        CHECK_TOKENS(result.args.cflags, Tokens({"-y"}));
        CHECK_TOKENS(result.args.objcflags, Tokens({"-z"}));
        CHECK_TOKENS(result.args.cxxflags, Tokens({"-w"}));
    }

    // A sanitizer must come through -fsanitize=<list>, whichever spelling carries it.
    for (const char* spelling : {"--cxxflags", "--cxxflag", "--ccflags", "--ccflag"}) {
        for (const char* flag : {"-fsanitize=address", "-fsanitize"}) {
            const ArgsResult result = parse({spelling, flag});
            if (result.ok || result.exit_code != 2 || result.error_message.find(spelling) == std::string::npos ||
                result.error_message.find("-fsanitize=<list>") == std::string::npos) {
                natpy::test::report_failure(__FILE__, __LINE__,
                                            std::string(spelling) + " " + flag + " must be rejected naming the option");
            }
        }
    }
    NATPY_CHECK(!parse({"--cxxflags", "-O2 -fsanitize=undefined"}).ok);
    NATPY_CHECK(parse({"--cflag", "-fsanitize=address"}).ok);
    NATPY_CHECK(parse({"--ldflags", "-fsanitize=address"}).ok);
}

// --- missing arguments ----------------------------------------------------------------------------------------------------

void test_missing_arguments() {
    for (const char* option :
         {"-D", "--define", "--include-dir", "--cc", "--extra-source", "--link-input", "--lib-search", "--venv",
          "--lib-flavor", "--lib-distribution", "--project", "--variant", "--emit", "--target", "--lib", "--lib-name",
          "--native-archive", "-O", "-j", "--lto-cache", "--ast-bridge", "--cxx", "--ar", "-o", "--out-dir", "--main"}) {
        const ArgsResult result = parse({option});
        if (result.ok || result.exit_code != 2 ||
            result.error_message != std::string("natpy: option '") + option + "' requires an argument") {
            natpy::test::report_failure(__FILE__, __LINE__, std::string(option) + " alone must report its missing argument");
        }
    }
}

// --- --lib-flavor -----------------------------------------------------------------------------------------------------------

void test_lib_flavor() {
    {
        const ArgsResult result = parse({"--lib-flavor", "o0", "--lib-flavor", "other=o3-lto"});
        NATPY_REQUIRE(result.ok);
        NATPY_REQUIRE(result.args.lib_flavors.size() == 2u);
        NATPY_CHECK(result.args.lib_flavors[0] == natpy::cli::LibFlavor({"", "o0"}));
        NATPY_CHECK(result.args.lib_flavors[1] == natpy::cli::LibFlavor({"other", "o3-lto"}));
    }
    // A later override of the same library replaces the earlier one in place.
    {
        const ArgsResult result = parse({"--lib-flavor", "a=o0", "--lib-flavor", "o3", "--lib-flavor", "a=o2", "--lib-flavor", "o1"});
        NATPY_REQUIRE(result.args.lib_flavors.size() == 2u);
        NATPY_CHECK(result.args.lib_flavors[0] == natpy::cli::LibFlavor({"a", "o2"}));
        NATPY_CHECK(result.args.lib_flavors[1] == natpy::cli::LibFlavor({"", "o1"}));
    }
    for (const char* value : {"", "=o0", "lib=", "="}) {
        const ArgsResult result = parse({"--lib-flavor", value});
        if (result.ok || result.exit_code != 2) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("--lib-flavor '") + value + "' must be a usage error");
        }
    }
    check_round_trip({"--lib-flavor", "o0", "--lib-flavor", "other=o3-lto", "--lib-flavor", "a b=o1"});
}

// --- response files ------------------------------------------------------------------------------------------------------------

void test_response_files() {
    // A quoted token that starts with '@' is an ordinary argument.
    {
        const ArgsResult result = parse_response_file("\"@weird\" '@also weird' --cxxflag \"@x\" plain\n");
        NATPY_REQUIRE(result.ok);
        CHECK_TOKENS(result.args.inputs, Tokens({"@weird", "@also weird", "plain"}));
        CHECK_TOKENS(result.args.cxxflags, Tokens({"@x"}));
    }
    // An unquoted one is still a nested response file, and nesting is a usage error.
    {
        TempFile inner("-v\n");
        const ArgsResult result = parse_response_file("-g " + inner.reference() + "\n");
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
        NATPY_CHECK(result.error_message.find("response files may not nest") != std::string::npos);
    }
    {
        const ArgsResult result = parse_response_file("@\"a b\"\n");
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
    }
    {
        const ArgsResult result = parse_response_file("--cxxflag @x\n");
        NATPY_CHECK(!result.ok);
    }
    // Only a leading '@' names a response file: one inside a token (bare or quoted) is an ordinary character,
    // and a quote opening inside a token joins the segments.
    CHECK_TOKENS(parse_response_file("x\"@y\" me@host.example a@\n").args.inputs,
                 Tokens({"x@y", "me@host.example", "a@"}));
    // An unreadable file.
    {
        const ArgsResult result = parse({"@natpy-no-such-response-file.rsp"});
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.exit_code, 2);
        NATPY_CHECK(result.error_message.find("cannot read response file") != std::string::npos);
    }
    // Windows line endings and blank lines separate tokens like LF.
    {
        const ArgsResult result = parse_response_file("-v\r\n\r\n-g\r\n  a.py  \r\n");
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK(result.args.verbose);
        NATPY_CHECK(result.args.debug);
        CHECK_TOKENS(result.args.inputs, Tokens({"a.py"}));
    }
    // A response file argument sits among others and expands in place.
    {
        TempFile file("-g\n-I\nsrc\n");
        const ArgsResult result = parse({"-v", file.reference(), "a.py"});
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK(result.args.verbose);
        NATPY_CHECK(result.args.debug);
        CHECK_TOKENS(result.args.source_paths, Tokens({"src"}));
        CHECK_TOKENS(result.args.inputs, Tokens({"a.py"}));
    }
}

void test_format_response_file() {
    NATPY_CHECK_EQ(natpy::cli::format_response_file({}), "");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"a", "--b=c"}), "a\n--b=c\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"b c"}), "\"b c\"\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"say \"hi\""}), "'say \"hi\"'\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"it's"}), "\"it's\"\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"it's \"x\""}), "'it'\"'\"'s \"x\"'\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({""}), "\"\"\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"@file"}), "\"@file\"\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"@"}), "\"@\"\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"a@b"}), "a@b\n");
    NATPY_CHECK_EQ(natpy::cli::format_response_file({"@a\"b'c"}), "'@a\"b'\"'\"'c'\n");

    // Whatever the token holds, the tokenizer reads it back: carried as the argument of --ldflag, which stores
    // exactly one token.
    const Tokens awkward = {"plain",     "with space", "tab\there",      "new\nline",  "dq\"x",         "sq'x",
                            "both\"'x",  "'\"",        "\"'",            "@at",        "@",             "@a\"b'c",
                            "",          " ",          "--dash",         "-fsanitize ok", "\"",         "'",
                            "''",        "\"\"",       "a''b",           "a\"\"b'c''d", "trailing ",    "x\ty",
                            "caf\xc3\xa9", "a=b",      "C:\\Program Files\\x", "'''\"\"\"'''", "\v\f\r",
                            "me@host", "a@"};
    Tokens rendered;
    for (const std::string& token : awkward) {
        rendered.push_back("--ldflag");
        rendered.push_back(token);
    }
    const ArgsResult result = parse_response_file(natpy::cli::format_response_file(rendered));
    NATPY_REQUIRE(result.ok);
    CHECK_TOKENS(result.args.ldflags, awkward);

    // The same tokens as positional arguments (those that cannot be mistaken for an option).
    Tokens positional;
    for (const std::string& token : awkward) {
        if (token.empty() || token[0] != '-') positional.push_back(token);
    }
    const ArgsResult inputs = parse_response_file(natpy::cli::format_response_file(positional));
    NATPY_REQUIRE(inputs.ok);
    CHECK_TOKENS(inputs.args.inputs, positional);
}

// --- to_argv ------------------------------------------------------------------------------------------------------------------------

// Every ParsedArgs field set, with values that need quoting, spelled in every accepted way.
const Tokens kKitchenSink = {
    "--check",
    "--error-format", "json",
    "--color", "off",
    "--main", "app.main",
    "-o", "out dir/app",
    "--out-dir", "build 'x'",
    "--emit", "library",
    "-j", "3",
    "--cache-dir", "cache \"c\"",
    "--clean",
    "--no-incremental",
    "-I", "src", "--source-path", "other src",
    "--lib", "libs/a.natpylib", "--lib", "libs/b'x.natpylib",
    "--target", "ps5",
    "--embed-source",
    "--lib-name", "mylib", "--lib-version", "1.2.0", "--lib-distribution", "my-lib", "--stdlib-flavor", "o3-lto",
    "--native-archive", "vendor/libminiz.a",
    "--bundle-merge",
    "-v",
    "--cxx", "C:/Program Files/LLVM/bin/clang++.exe", "--cc", "clang", "--ar", "llvm-ar",
    "--cxxflags", "-Wall  -Wextra", "--cxxflag", "-DQUOTED=\"a b\"",
    "--ldflags", "-lm", "--ldflag", "-Wl,--as-needed -x",
    "-O3", "-g", "-fsanitize=undefined,address", "-flto", "--lto-cache=lto dir", "--no-lto-cache",
    "--no-gc", "--no-stdlib", "--rebuild-pch", "--no-pch",
    "--ast-bridge=python", "--no-line-directives", "-fno-refcount-opt", "-fno-noexcept-inference", "-fno-store-effect-pins", "--windows-toolchain", "msvc",
    "-D", "A=1", "-DB", "--define", "C=a b", "-DD=x\"y'z", "-DA=2",
    "--include-dir", "inc dir", "--include-dir", "inc2",
    "--ccflags", "-arch arm64", "--ccflag", "-x",
    "--cflags", "-std=c11", "--cflag", "-Wno-x y",
    "--objcflags", "-fobjc-arc", "--objcflag", "-fblocks",
    "--extra-source", "native/glue.c", "--extra-source", "native/a b.mm",
    "--link-input", "vendor/x y.a",
    "--export-ldflags", "-framework Foundation", "--export-ldflag", "-ObjC x",
    "--lib-search", "libs", "--lib-search", "more libs",
    "--venv", ".venv",
    "--lib-flavor", "o0", "--lib-flavor", "other=o3-lto", "--lib-flavor", "other=o2",
    "--no-section-gc",
    "--file-group", "src/hot/**/*.py", "--group-glob", "native/fast *.c", "--group-optimize", "3", "--group-no-lto",
    "--group-flags", "-ffast-math -fno-math-errno", "--group-flag", "-DX=\"a b\"", "--group-replace-flags",
    "--file-group", "other.py", "--group-lto",
    "--project", "proj dir", "--variant", "ps5-release", "--list-variants",
    "--emit-vcxproj", "vs dir", "--vs-project-name", "game", "--vs-version", "2026", "--vs-platform", "Gaming.Xbox.Scarlett.x64",
    "--vs-config-name", "dev", "--vs-debug-dir", "run dir", "--vs-debug-args", "--level 1", "--vs-debug-env", "A=b c",
    "--vs-debug-env", "PATH=x;y", "--vs-game-config", "MicrosoftGame.config", "--vs-gdk-edition", "260403",
    "--vs-regen", "vs/natpy/dev.regen.rsp", "--vs-backend", "no_gc",
    "main.py", "pkg dir", "x'y.py", "q\"r.py",
};

ParsedArgs kitchen_sink_expected() {
    ParsedArgs expected;
    expected.check = true;
    expected.error_format = "json";
    expected.color = "off";
    expected.main_module = "app.main";
    expected.output = "out dir/app";
    expected.out_dir = "build 'x'";
    expected.emit = "library";
    expected.jobs = 3;
    expected.cache_dir = "cache \"c\"";
    expected.clean = true;
    expected.no_incremental = true;
    expected.source_paths = {"src", "other src"};
    expected.lib_paths = {"libs/a.natpylib", "libs/b'x.natpylib"};
    expected.target = "ps5";
    expected.embed_source = true;
    expected.lib_name = "mylib";
    expected.lib_version = "1.2.0";
    expected.lib_distribution = "my-lib";
    expected.stdlib_flavor = "o3-lto";
    expected.native_archives = {"vendor/libminiz.a"};
    expected.bundle_merge = true;
    expected.verbose = true;
    expected.cxx = "C:/Program Files/LLVM/bin/clang++.exe";
    expected.cc = "clang";
    expected.ar = "llvm-ar";
    expected.cxxflags = {"-Wall", "-Wextra", "-DQUOTED=\"a b\""};
    expected.ldflags = {"-lm", "-Wl,--as-needed -x"};
    expected.optimize = "3";
    expected.debug = true;
    expected.sanitizers = {"address", "undefined"};
    expected.flto = true;
    expected.lto_cache = "lto dir";
    expected.no_lto_cache = true;
    expected.no_gc = true;
    expected.no_stdlib = true;
    expected.rebuild_pch = true;
    expected.no_pch = true;
    expected.ast_bridge = "python";
    expected.no_line_directives = true;
    expected.refcount_opt = false;
    expected.noexcept_inference = false;
    expected.store_effect_pins = false;
    expected.windows_toolchain = "msvc";
    expected.defines = {"A=2", "B", "C=a b", "D=x\"y'z"};
    expected.include_dirs = {"inc dir", "inc2"};
    expected.ccflags = {"-arch", "arm64", "-x"};
    expected.cflags = {"-std=c11", "-Wno-x y"};
    expected.objcflags = {"-fobjc-arc", "-fblocks"};
    expected.extra_sources = {"native/glue.c", "native/a b.mm"};
    expected.link_inputs = {"vendor/x y.a"};
    expected.export_ldflags = {"-framework", "Foundation", "-ObjC x"};
    expected.lib_search = {"libs", "more libs"};
    expected.venv = ".venv";
    expected.lib_flavors = {{"", "o0"}, {"other", "o2"}};
    expected.no_section_gc = true;
    {
        natpy::cli::FileGroup hot;
        hot.globs = {"src/hot/**/*.py", "native/fast *.c"};
        hot.optimize = "3";
        hot.lto = false;
        hot.flags = {"-ffast-math", "-fno-math-errno", "-DX=\"a b\""};
        hot.replace_flags = true;
        natpy::cli::FileGroup other;
        other.globs = {"other.py"};
        other.lto = true;
        expected.file_groups = {hot, other};
    }
    expected.project = "proj dir";
    expected.variant = "ps5-release";
    expected.list_variants = true;
    expected.emit_vcxproj = "vs dir";
    expected.vs_project_name = "game";
    expected.vs_version = "2026";
    expected.vs_platform = "Gaming.Xbox.Scarlett.x64";
    expected.vs_config_name = "dev";
    expected.vs_debug_dir = "run dir";
    expected.vs_debug_args = "--level 1";
    expected.vs_debug_env = {"A=b c", "PATH=x;y"};
    expected.vs_game_config = "MicrosoftGame.config";
    expected.vs_gdk_edition = "260403";
    expected.vs_regen = "vs/natpy/dev.regen.rsp";
    expected.vs_backend = "no_gc";
    expected.inputs = {"main.py", "pkg dir", "x'y.py", "q\"r.py"};
    expected.given = {
        "check",         "error_format",     "color",        "main_module",  "output",         "out_dir",       "emit",
        "compile_only",  "jobs",         "cache_dir",      "clean",         "no_incremental",         "source_paths",
        "lib_paths",     "target",           "embed_source", "lib_name",       "lib_version",   "lib_distribution",
        "stdlib_flavor", "native_archives",  "bundle_merge", "verbose",        "cxx",           "cc",
        "ar",            "cxxflags",         "ldflags",      "optimize",       "debug",         "sanitizers",
        "flto",          "lto_cache",        "no_lto_cache", "no_gc",          "no_stdlib",     "rebuild_pch",
        "no_pch",        "ast_bridge",       "no_line_directives", "refcount_opt", "noexcept_inference", "store_effect_pins", "windows_toolchain", "defines",
        "include_dirs",  "ccflags",          "cflags",       "objcflags",      "extra_sources", "link_inputs",
        "export_ldflags", "lib_search",      "venv",         "lib_flavors",    "project",       "variant",
        "list_variants", "no_section_gc",    "file_groups",
        "emit_vcxproj",  "vs_project_name",  "vs_version",   "vs_platform",    "vs_config_name", "vs_debug_dir",
        "vs_debug_args", "vs_debug_env",     "vs_game_config", "vs_gdk_edition", "vs_regen",     "vs_backend",
    };
    return expected;
}

void test_kitchen_sink() {
    const ArgsResult result = parse(kKitchenSink);
    NATPY_REQUIRE(result.ok);
    CHECK_SAME_ARGS(result.args, kitchen_sink_expected());
    check_round_trip(kKitchenSink);

    // The rendering uses the singular spellings only, never an @file reference, and ends with the inputs.
    const Tokens rendered = natpy::cli::to_argv(result.args);
    for (const char* plural : {"--cxxflags", "--ldflags", "--ccflags", "--cflags", "--objcflags", "--export-ldflags",
                               "--define", "--output", "--source-path", "--verbose", "--jobs", "--compile-only"}) {
        NATPY_CHECK(!contains(rendered, plural));
    }
    for (const std::string& token : rendered) NATPY_CHECK(token.empty() || token[0] != '@');
    NATPY_REQUIRE(rendered.size() >= result.args.inputs.size());
    CHECK_TOKENS(Tokens(rendered.end() - static_cast<std::ptrdiff_t>(result.args.inputs.size()), rendered.end()),
                 result.args.inputs);
    for (const char* singular : {"--cxxflag", "--ldflag", "--ccflag", "--cflag", "--objcflag", "--export-ldflag"}) {
        NATPY_CHECK(contains(rendered, singular));
    }

    // The rendering has a fixed order: the same options typed in another order render alike.
    const Tokens ordered = {"-v", "-g", "--no-gc", "--cc", "clang", "-O", "2"};
    const Tokens shuffled = {"-O", "2", "--cc", "clang", "--no-gc", "-g", "-v"};
    CHECK_TOKENS(natpy::cli::to_argv(parse(ordered).args), natpy::cli::to_argv(parse(shuffled).args));
}

void test_round_trips() {
    check_round_trip({});
    check_round_trip({"a.py"});
    check_round_trip({"-O", "2", "-g", "--no-gc", "-I", "src", "a.py"});
    // Explicit defaults and negations survive.
    check_round_trip({"-O", "0", "-g", "-g0", "-fno-lto", "-frefcount-opt", "-j", "-1", "--error-format", "human"});
    check_round_trip({"--ast-bridge", "native", "--windows-toolchain", "mingw", "--lib-version", "0.0.0", "--emit", "binary"});
    check_round_trip({"-flto", "-fno-lto", "--no-lto-cache"});
    check_round_trip({"-fno-refcount-opt"});
    check_round_trip({"-fsanitize="});
    check_round_trip({"-fsanitize=thread,address"});
    check_round_trip({"--main", "", "-o", "", "--target", ""});
    // Values with spaces and both quote kinds, in every kind of option.
    check_round_trip({"-o", "out dir/a b", "--cxx", "it's", "--cc", "say \"hi\"", "--ar", "both\"and'", "--venv", "'\"",
                      "--cxxflag", "-DX=\"a b\"", "--ldflag", "it's \"x\"", "--include-dir", "dir with 'quotes'",
                      "--extra-source", "a b.cpp", "--link-input", "c\"d.a", "--lib-search", "e'f",
                      "--export-ldflag", "-L\"C:/x y\"", "-D", "NAME=va'l\"ue ", "a b.py", "c'd.py", "e\"f.py"});
    // Tokens that look like options or response files.
    check_round_trip({"--ldflag", "--not-an-option", "--ldflag", "@not-a-file", "--cxxflag", "-O2"});
    check_round_trip({"--ldflag", "", "--ldflag", " ", "--cxxflag", ""});
    check_round_trip(kKitchenSink);
}

void test_programmatic_args() {
    // The defaults render to nothing, and nothing parses back to the defaults.
    {
        const ParsedArgs defaults;
        NATPY_CHECK(natpy::cli::to_argv(defaults).empty());
        CHECK_SAME_ARGS(parse({}).args, defaults);
    }

    // A field that differs from its default is rendered even when `given` does not name it, in a fixed order.
    {
        ParsedArgs args;
        args.inputs = {"m.py"};
        args.defines = {"X=1"};
        args.cxxflags = {"-a b"};
        args.optimize = "2";
        CHECK_TOKENS(natpy::cli::to_argv(args), Tokens({"-O", "2", "--cxxflag", "-a b", "-D", "X=1", "m.py"}));

        ParsedArgs back = parse(natpy::cli::to_argv(args)).args;
        CHECK_NAMES(back.given, Names({"optimize", "cxxflags", "defines"}));
        back.given.clear();
        CHECK_SAME_ARGS(back, args);
    }

    // A `given` option is rendered even when its field holds the default (and the negation for a boolean).
    {
        ParsedArgs args;
        args.given = {"debug", "flto", "refcount_opt", "optimize", "jobs", "lto_cache", "lib_version", "ast_bridge",
                      "windows_toolchain", "error_format", "color", "main_module", "emit"};
        const Tokens rendered = natpy::cli::to_argv(args);
        for (const char* token : {"-g0", "-fno-lto", "-frefcount-opt", "-O", "-j", "--lto-cache", "--lib-version",
                                  "--ast-bridge", "--windows-toolchain", "--error-format", "--color", "--main",
                                  "--emit"}) {
            if (!contains(rendered, token)) {
                natpy::test::report_failure(__FILE__, __LINE__, std::string("missing ") + token + " in " + show(rendered));
            }
        }
        const ArgsResult back = parse(rendered);
        NATPY_REQUIRE(back.ok);
        ParsedArgs without_given = back.args;
        without_given.given.clear();
        CHECK_SAME_ARGS(without_given, ParsedArgs());
        NATPY_CHECK(std::includes(back.args.given.begin(), back.args.given.end(), args.given.begin(), args.given.end()));
    }

    // A boolean that has no spelling for its current value (a negation that does not exist) renders nothing.
    {
        ParsedArgs args;
        args.given = {"verbose", "check", "no_gc"};
        NATPY_CHECK(natpy::cli::to_argv(args).empty());
    }

    // An unknown `given` name is ignored.
    {
        ParsedArgs args;
        args.given = {"not_a_field"};
        NATPY_CHECK(natpy::cli::to_argv(args).empty());
    }

    // compile_only alone renders as the emit kind it implies.
    {
        ParsedArgs args;
        args.compile_only = true;
        CHECK_TOKENS(natpy::cli::to_argv(args), Tokens({"--emit", "cpp"}));
    }

    // Project mode's emit kinds render like any other.
    {
        ParsedArgs args;
        args.emit = "umbrella-wheel";
        CHECK_TOKENS(natpy::cli::to_argv(args), Tokens({"--emit", "umbrella-wheel"}));
    }

    // Sanitizers render as one canonical list.
    {
        ParsedArgs args;
        args.sanitizers = {"address", "undefined"};
        CHECK_TOKENS(natpy::cli::to_argv(args), Tokens({"-fsanitize=address,undefined"}));
    }
}

// --- file groups and --no-section-gc -----------------------------------------------------------------------------------------------------------

void test_file_groups() {
    using natpy::cli::FileGroup;
    // One group: --file-group opens it, the --group-* options that follow fill it.
    {
        const ArgsResult result = parse({"--file-group", "src/hot/*.py", "--group-optimize", "s", "--group-lto",
                                         "--group-flag", "-ffast-math", "--group-flags", "-a  -b", "--group-glob",
                                         "src/x.py"});
        NATPY_REQUIRE(result.ok);
        NATPY_REQUIRE(result.args.file_groups.size() == 1u);
        const FileGroup& group = result.args.file_groups[0];
        CHECK_TOKENS(group.globs, Tokens({"src/hot/*.py", "src/x.py"}));
        NATPY_CHECK_EQ(group.optimize, "s");
        NATPY_CHECK(group.lto.has_value() && *group.lto);
        CHECK_TOKENS(group.flags, Tokens({"-ffast-math", "-a", "-b"}));
        NATPY_CHECK(!group.replace_flags);
        CHECK_NAMES(result.args.given, Names({"file_groups"}));
    }
    // Groups are independent and keep their order; an unset option stays unset.
    {
        const ArgsResult result = parse({"--file-group", "a.py", "--group-no-lto", "--file-group", "b.py",
                                         "--group-replace-flags"});
        NATPY_REQUIRE(result.ok && result.args.file_groups.size() == 2u);
        NATPY_CHECK(result.args.file_groups[0].lto.has_value() && !*result.args.file_groups[0].lto);
        NATPY_CHECK(!result.args.file_groups[1].lto.has_value());
        NATPY_CHECK(result.args.file_groups[1].replace_flags);
        NATPY_CHECK(result.args.file_groups[1].optimize.empty());
    }
    // The errors: a group option before any group, a bad level, a sanitizer flag, an empty glob, a missing argument.
    for (const Tokens& bad : {Tokens{"--group-optimize", "3"}, Tokens{"--group-lto"}, Tokens{"--group-flag", "-O3"},
                              Tokens{"--file-group", "a.py", "--group-optimize", "4"},
                              Tokens{"--file-group", "a.py", "--group-flag", "-fsanitize=address"},
                              Tokens{"--file-group", "a.py", "--group-flags", "-O3 -fsanitize=undefined"},
                              Tokens{"--file-group", ""}, Tokens{"--file-group", "a.py", "--group-glob", ""},
                              Tokens{"--file-group"}, Tokens{"--file-group", "a.py", "--group-optimize"}}) {
        const ArgsResult result = parse(bad);
        if (bad == Tokens{"--group-flag", "-O3"} || bad == Tokens{"--group-lto"} || bad == Tokens{"--group-optimize", "3"}) {
            NATPY_CHECK(!result.ok && result.exit_code == 2);
        } else if (result.ok || result.exit_code != 2) {
            natpy::test::report_failure(__FILE__, __LINE__, "a usage error was expected for " + show(bad));
        }
    }
    {
        const ArgsResult result = parse({"--group-flag", "-O3"});
        NATPY_CHECK(!result.ok && result.error_message.find("--file-group") != std::string::npos);
    }
    // --no-section-gc is an ordinary switch.
    {
        const ArgsResult result = parse({"--no-section-gc"});
        NATPY_REQUIRE(result.ok);
        NATPY_CHECK(result.args.no_section_gc);
        CHECK_NAMES(result.args.given, Names({"no_section_gc"}));
        NATPY_CHECK(!ParsedArgs().no_section_gc);
    }
    check_round_trip({"--file-group", "a.py"});
    check_round_trip({"--file-group", "a b/*.py", "--group-glob", "it's \"x\".c", "--group-optimize", "z",
                      "--group-lto", "--group-flag", "-DN=\"a b\"", "--group-replace-flags", "--file-group", "c.py",
                      "--group-no-lto", "--no-section-gc"});
    // Rendering: groups come out in order in their singular spellings.
    {
        ParsedArgs args;
        FileGroup group;
        group.globs = {"a.py", "b.py"};
        group.optimize = "3";
        group.lto = false;
        group.flags = {"-x y"};
        group.replace_flags = true;
        args.file_groups = {group};
        CHECK_TOKENS(natpy::cli::to_argv(args),
                     Tokens({"--file-group", "a.py", "--group-glob", "b.py", "--group-optimize", "3", "--group-no-lto",
                             "--group-flag", "-x y", "--group-replace-flags"}));
    }
}

// --- usage_text ---------------------------------------------------------------------------------------------------------------------------

void test_usage_text() {
    const std::string usage = natpy::cli::usage_text();
    for (const char* flag :
         {"-c", "--compile-only", "--check", "--emit", "wheel", "umbrella-wheel", "--target", "-o", "--output", "--out-dir",
          "--emit-vcxproj", "--vs-version", "--vs-platform", "--vs-config-name", "--vs-project-name", "--vs-debug-dir",
          "--vs-debug-args", "--vs-debug-env", "--vs-game-config", "--vs-gdk-edition", "--main", "--entry-name", "--require-tag", "--check-lock", "--lock ", "--export-ccflags", "--export-ccflag",
          "--export-define", "--export-include-dir", "--strict-exports", "--error-format", "--color", "-I", "--source-path", "--lib ", "--lib-search", "--venv",
          "--lib-flavor", "--no-stdlib", "--stdlib-flavor", "--embed-source", "--lib-name", "--lib-version",
          "--lib-distribution", "--export-ldflags", "--export-ldflag", "--bundle-merge", "-D ", "-DNAME", "--define",
          "--include-dir", "--extra-source", "--link-input", "--native-archive", "--cc ", "--ccflags", "--cflags",
          "--objcflags", "--cxxflags", "--ldflags", "--ccflag", "--cflag", "--objcflag", "--cxxflag", "--ldflag",
          "--cxx ", "--ar ", "--windows-toolchain", "-O ", "-g0", "-fsanitize=", "-flto", "-fno-lto", "--lto-cache",
          "--no-lto-cache", "-f[no-]refcount-opt", "-f[no-]noexcept-inference", "-f[no-]store-effect-pins", "--no-section-gc", "--file-group", "--group-glob", "--group-optimize",
          "--group-lto", "--group-no-lto", "--group-flag", "--group-replace-flags", "--no-gc", "--no-line-directives", "--rebuild-pch", "--no-pch",
          "--ast-bridge", "--project", "--variant", "--list-variants", "-j", "--jobs", "--cache-dir", "--clean", "--no-incremental", "-v",
          "--verbose", "-h", "--help", "--version"}) {
        if (usage.find(flag) == std::string::npos) {
            natpy::test::report_failure(__FILE__, __LINE__, std::string("usage_text() does not mention '") + flag + "'");
        }
    }
    // Each section heading appears once.
    for (const char* heading : {"Module resolution:", "Backend (", "Output and mode:", "Information:"}) {
        const std::size_t first = usage.find(heading);
        NATPY_CHECK(first != std::string::npos);
        NATPY_CHECK(first == std::string::npos || usage.find(heading, first + 1) == std::string::npos);
    }
}

// --- ParsedArgs -> Config -------------------------------------------------------------------------------------------------------------------

void test_config_copy() {
    // The new fields default to "unset" and are copied into the Config.
    natpy::cli::ParsedArgs args;
    NATPY_CHECK(args.defines.empty());
    NATPY_CHECK(args.given.empty());
    NATPY_CHECK(args.project.empty());
    NATPY_CHECK(!args.list_variants);

    args.defines = {"MODE=fast", "FLAG"};
    args.include_dirs = {"inc"};
    args.cc = "clang";
    args.ccflags = {"-arch", "arm64"};
    args.cflags = {"-std=c11"};
    args.objcflags = {"-fobjc-arc"};
    args.extra_sources = {"glue.c"};
    args.link_inputs = {"libvendor.a"};
    args.export_ldflags = {"-lz"};
    args.lib_search = {"libs"};
    args.venv = ".venv";
    args.lib_flavors = {{"", "o0"}, {"mylib", "o3-lto"}};
    args.lib_distribution = "mylib";
    args.no_lto_cache = true;
    args.project = "pyproject.toml";
    args.variant = "ps5";
    args.list_variants = true;
    args.emit = "wheel";

    const natpy::cli::Config config = natpy::cli::build_config(args);
    NATPY_CHECK(config.defines == args.defines);
    NATPY_CHECK(config.include_dirs == args.include_dirs);
    NATPY_CHECK_EQ(config.cc, "clang");
    NATPY_CHECK(config.ccflags == args.ccflags);
    NATPY_CHECK(config.cflags == args.cflags);
    NATPY_CHECK(config.objcflags == args.objcflags);
    NATPY_CHECK(config.extra_sources == args.extra_sources);
    NATPY_CHECK(config.link_inputs == args.link_inputs);
    NATPY_CHECK(config.export_ldflags == args.export_ldflags);
    NATPY_CHECK(config.lib_search == args.lib_search);
    NATPY_CHECK_EQ(config.venv, ".venv");
    NATPY_CHECK(config.lib_flavors == args.lib_flavors);
    NATPY_CHECK_EQ(config.lib_distribution, "mylib");
    NATPY_CHECK(config.no_lto_cache);
    NATPY_CHECK_EQ(config.project, "pyproject.toml");
    NATPY_CHECK_EQ(config.variant, "ps5");
    NATPY_CHECK(config.list_variants);
    NATPY_CHECK_EQ(config.emit, "wheel");
    NATPY_CHECK_EQ(config.version, natpy::cli::compiler_version());

    // The section-GC switch and the file groups reach the Config.
    natpy::cli::ParsedArgs grouped = args;
    grouped.no_section_gc = true;
    natpy::cli::FileGroup group;
    group.globs = {"a.py"};
    group.optimize = "3";
    grouped.file_groups = {group};
    const natpy::cli::Config grouped_config = natpy::cli::build_config(grouped);
    NATPY_CHECK(grouped_config.no_section_gc);
    NATPY_CHECK(grouped_config.file_groups == grouped.file_groups);
}

}  // namespace

int main() {
    test_classic_options();
    test_given_per_flag();
    test_new_flag_values();
    test_entry_name();
    test_library_version_options();
    test_check_lock_options();
    test_distinct_modes();
    test_rarer_values();
    test_export_compile_options();
    test_defines();
    test_extra_source();
    test_emit_and_compile_only();
    test_glued_forms();
    test_singular_and_plural_flags();
    test_missing_arguments();
    test_lib_flavor();
    test_file_groups();
    test_response_files();
    test_format_response_file();
    test_kitchen_sink();
    test_round_trips();
    test_programmatic_args();
    test_usage_text();
    test_config_copy();

    return natpy::test::finish("cli_args_test");
}
