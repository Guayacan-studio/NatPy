// backend_process_test.cpp -- unit tests of src/backend/process.{h,cpp} and of the argv natpy builds for each source
// language in src/backend/cxx_invoke.{h,cpp}.
//
// run_process is exercised against this very executable: when the first argument is kChildFlag the binary is a child
// that reports on its environment, working directory or arguments (child_main), so no other program has to exist.
// The inherited-output mode is checked one level deeper: the test spawns itself as a "mid" process, which runs the
// reporting child with inherited streams, so the child's output reaches the test through the mid process's pipe.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <random>
#include <sstream>
#include <string>
#include <vector>

#if defined(_WIN32)
#include <fcntl.h>
#include <io.h>
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include <csignal>
#include <dirent.h>
#include <signal.h>
#include <sys/resource.h>
#include <unistd.h>
#endif

#include "../../src/backend/cxx_invoke.h"
#include "../../src/backend/process.h"
#include "../../src/driver/long_path.h"
#include "test_check.h"

namespace fs = std::filesystem;
using natpy::backend::build_cxx_argv;
using natpy::backend::CompilerType;
using natpy::backend::CxxInvokeRequest;
using natpy::backend::EmitKind;
using natpy::backend::ProcessOptions;
using natpy::backend::ProcessResult;
using natpy::backend::ResolvedToolchain;
using natpy::backend::run_process;
using natpy::backend::SourceLanguage;

namespace {

constexpr const char* kChildFlag = "--natpy-process-child";

#if defined(_WIN32)
constexpr char kPathSeparator = ';';
constexpr const char* kExeSuffix = ".exe";
#else
constexpr char kPathSeparator = ':';
constexpr const char* kExeSuffix = "";
#endif

// ------------------------------------------------------------------------------------------------------------
// Small helpers shared by the parent and the child
// ------------------------------------------------------------------------------------------------------------

void set_test_env(const char* name, const char* value) {
#if defined(_WIN32)
    _putenv_s(name, value);
#else
    setenv(name, value, 1);
#endif
}

void remove_test_env(const char* name) {
#if defined(_WIN32)
    _putenv_s(name, "");  // an empty value removes the variable
#else
    unsetenv(name);
#endif
}

std::string env_or_marker(const char* name) {
    const char* value = std::getenv(name);
    return value != nullptr ? std::string(value) : std::string("<unset>");
}

std::string utf8_string(const fs::path& path) {
    const std::u8string text = path.u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

fs::path path_from_utf8(const std::string& text) {
    return fs::path(std::u8string(reinterpret_cast<const char8_t*>(text.data()), text.size()));
}

std::string from_u8(std::u8string_view text) {
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

// Text no single-byte ANSI code page can spell, as UTF-8: an accented Latin word and a CJK one.
const std::string kAccentedText = from_u8(u8"\U000000F1and\U000000FA \U00004E2D\U00006587");

std::string join(const std::vector<std::string>& tokens) {
    std::string out;
    for (std::size_t i = 0; i < tokens.size(); ++i) {
        if (i > 0) out += " | ";
        out += tokens[i];
    }
    return out;
}

bool contains(const std::vector<std::string>& argv, const std::string& token) {
    return std::find(argv.begin(), argv.end(), token) != argv.end();
}

bool contains_text(const std::string& haystack, const std::string& needle) {
    return haystack.find(needle) != std::string::npos;
}

// Descriptors (POSIX) or handles (Windows) this process has open; -1 when the platform cannot say.
long open_resource_count() {
#if defined(_WIN32)
    DWORD count = 0;
    return GetProcessHandleCount(GetCurrentProcess(), &count) ? static_cast<long>(count) : -1;
#else
    for (const char* directory : {"/proc/self/fd", "/dev/fd"}) {
        DIR* handle = opendir(directory);
        if (handle == nullptr) continue;
        long count = 0;
        while (readdir(handle) != nullptr) ++count;
        closedir(handle);
        return count;  // the entry for the directory stream itself cancels against "." and ".."
    }
    return -1;
#endif
}

// ------------------------------------------------------------------------------------------------------------
// Child side
// ------------------------------------------------------------------------------------------------------------

void write_stdout(const std::string& text) {
    std::fwrite(text.data(), 1, text.size(), stdout);
    std::fflush(stdout);
}

void write_stderr(const std::string& text) {
    std::fwrite(text.data(), 1, text.size(), stderr);
    std::fflush(stderr);
}

#if defined(_WIN32)
// The environment block must be sorted by name, case-insensitively (CreateProcess documentation). Returns an empty
// string when it is, otherwise the first adjacent pair out of order.
std::string environment_block_disorder() {
    wchar_t* block = GetEnvironmentStringsW();
    if (block == nullptr) return "no environment block";
    auto ascii = [](const std::wstring& text) {
        std::string out;
        for (wchar_t c : text) out.push_back(c < 128 ? static_cast<char>(c) : '?');
        return out;
    };
    std::wstring previous;
    bool first = true;
    std::string disorder;
    for (const wchar_t* entry = block; *entry != L'\0' && disorder.empty(); entry += std::wcslen(entry) + 1) {
        const std::wstring text(entry);
        const std::size_t equals = text.find(L'=', text.front() == L'=' ? 1 : 0);
        const std::wstring name = text.substr(0, equals);
        if (!first && CompareStringOrdinal(previous.c_str(), -1, name.c_str(), -1, TRUE) == CSTR_GREATER_THAN) {
            disorder = ascii(previous) + " > " + ascii(name);
        }
        previous = name;
        first = false;
    }
    FreeEnvironmentStringsW(block);
    return disorder;
}
#endif

int probe_child() {
    write_stdout("SET=" + env_or_marker("NATPY_TEST_SET") + "\n");
    write_stdout("UNSET=" + env_or_marker("NATPY_TEST_UNSET") + "\n");
    write_stdout("CASE_UPPER=" + env_or_marker("NATPY_TEST_CASE") + "\n");
    write_stdout("CASE_LOWER=" + env_or_marker("natpy_test_case") + "\n");
    write_stdout("EMPTY=" + env_or_marker("NATPY_TEST_EMPTY") + "\n");
    write_stdout("LONG_LENGTH=" + std::to_string(env_or_marker("NATPY_TEST_LONG").size()) + "\n");
    write_stdout("CWD=" + utf8_string(fs::current_path()) + "\n");
#if defined(_WIN32)
    write_stdout("ENV_DISORDER=" + environment_block_disorder() + "\n");
#endif
    write_stderr("STDERR-MARKER\n");
    return 7;
}

// One frame per argument: "ARG <byte length> <bytes>\n", so any byte (newlines included) survives the pipe.
int args_child(int argc, char** argv) {
    for (int i = 3; i < argc; ++i) {
        const std::string argument(argv[i]);
        write_stdout("ARG " + std::to_string(argument.size()) + " " + argument + "\n");
    }
    return 0;
}

// Runs the reporting child with inherited streams and prints what run_process returned.
int mid_child(int argc, char** argv) {
    std::vector<std::string> command = {natpy::backend::current_executable_path(argv[0]), kChildFlag};
    for (int i = 3; i < argc; ++i) command.emplace_back(argv[i]);

    ProcessOptions options;
    options.capture_output = false;
    options.env = {{"NATPY_TEST_SET", "from-mid"}};
    options.unset_env = {"NATPY_TEST_UNSET"};
    const ProcessResult result = run_process(command, options);
    write_stdout("MID exit=" + std::to_string(result.exit_code) + " output_empty=" +
                 (result.output.empty() ? "1" : "0") + " spawn_error=[" + result.spawn_error + "]\n");
    return 0;
}

// Runs a trivial child with the verbose log on; the log goes to this process's stderr.
#if defined(_WIN32)
// Without a console and without standard streams: each child still runs, and one with a pipe is still read.
int detached_child(char** argv) {
    const std::string self = natpy::backend::current_executable_path(argv[0]);
    const HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
    FreeConsole();
    int wrong = 0;
    for (const HANDLE none : {HANDLE{nullptr}, INVALID_HANDLE_VALUE}) {
        for (const DWORD stream : {STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE}) SetStdHandle(stream, none);
        ProcessOptions inherit;
        inherit.capture_output = false;
        wrong += run_process({self, kChildFlag, "exit", "5"}, inherit).exit_code != 5;
        wrong += run_process({self, kChildFlag, "hello"}).output != "HELLO\n";
    }
    SetStdHandle(STD_OUTPUT_HANDLE, out);
    write_stdout("DETACHED wrong=" + std::to_string(wrong) + "\n");
    return 0;
}
#endif

int verbose_child(char** argv) {
    ProcessOptions options;
    options.verbose = true;
    const ProcessResult result =
        run_process({natpy::backend::current_executable_path(argv[0]), kChildFlag, "exit", "0"}, options);
    write_stdout("VERBOSE-DONE exit=" + std::to_string(result.exit_code) + "\n");
    return 0;
}

// Alternating stdout/stderr chunks, so a reader that drains only one stream would stall on a full pipe.
int flood_child(int argc, char** argv) {
    const std::size_t total = argc > 3 ? static_cast<std::size_t>(std::strtoull(argv[3], nullptr, 10)) : 0;
    const std::size_t chunk = 4096;
    std::size_t written = 0;
    bool to_stdout = true;
    while (written < total) {
        const std::size_t size = std::min(chunk, total - written);
        if (to_stdout) {
            write_stdout(std::string(size, 'o'));
        } else {
            write_stderr(std::string(size, 'e'));
        }
        written += size;
        to_stdout = !to_stdout;
    }
    return 0;
}

int child_main(int argc, char** argv) {
#if defined(_WIN32)
    // Binary streams: the parent compares bytes, and text mode would turn every '\n' into "\r\n".
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
#endif
    const std::string mode = argv[2];
    if (mode == "probe") return probe_child();
    if (mode == "args") return args_child(argc, argv);
    if (mode == "mid") return mid_child(argc, argv);
    if (mode == "verbose") return verbose_child(argv);
#if defined(_WIN32)
    if (mode == "detached") return detached_child(argv);
#endif
    if (mode == "flood") return flood_child(argc, argv);
    if (mode == "exit") return argc > 3 ? std::atoi(argv[3]) : 0;
    if (mode == "hello") {
        write_stdout("HELLO\n");
        return 0;
    }
    if (mode == "empty-write") {
        // On Windows a write of no bytes reaches the reader of the pipe as an empty read.
#if defined(_WIN32)
        DWORD written = 0;
        WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), "", 0, &written, nullptr);
#endif
        write_stdout("AFTER\n");
        return 0;
    }
    if (mode == "exe") {
        write_stdout("EXE=" + natpy::backend::current_executable_path("not-the-real-argv0") + "\n");
        return 0;
    }
#if defined(__linux__)
    if (mode == "exe-deleted") {
        fs::remove(fs::path(argv[0]));
        write_stdout("EXE=" + natpy::backend::current_executable_path("not-the-real-argv0") + "\n");
        return 0;
    }
#endif
#if defined(_WIN32)
    if (mode == "signal-handle") {
        // Signals the event whose handle value the parent passed: only possible if the handle was inherited.
        const HANDLE handle =
            reinterpret_cast<HANDLE>(static_cast<std::uintptr_t>(std::strtoull(argc > 3 ? argv[3] : "0", nullptr, 16)));
        const bool signaled = SetEvent(handle) != FALSE;
        if (argc > 4) write_stdout(signaled ? "SIGNALED=1\n" : "SIGNALED=0\n");  // a captured parent reads it
        return 0;
    }
#endif
#if !defined(_WIN32)
    if (mode == "kill") {
        kill(getpid(), SIGKILL);
        return 1;
    }
#endif
    write_stderr("unknown child mode: " + mode + "\n");
    return 99;
}

#if defined(_WIN32)
// The Windows child of the response-file test: run_process hands it a single "@<file>" argument, and the file holds
// the real arguments one quoted token per line -- UTF-8 when this executable runs under its own name (a GNU-style
// tool), UTF-16LE after a byte order mark when it runs as a copy named cl.exe (an MSVC-style one). The test's tokens
// hold no quote and no backslash, so dropping the surrounding quotes reads either quoting style.
int response_file_child(const std::string& response_file) {
    _setmode(_fileno(stdout), _O_BINARY);
    std::ifstream in(response_file, std::ios::binary);
    if (!in) {
        write_stdout("RSP-UNREADABLE\n");
        return 98;
    }
    std::string contents((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    const bool utf16 = contents.size() >= 2 && contents[0] == '\xFF' && contents[1] == '\xFE';
    if (utf16) {
        std::wstring wide((contents.size() - 2) / sizeof(wchar_t), L'\0');
        std::memcpy(wide.data(), contents.data() + 2, wide.size() * sizeof(wchar_t));
        const int length = static_cast<int>(wide.size());
        const int count = WideCharToMultiByte(CP_UTF8, 0, wide.data(), length, nullptr, 0, nullptr, nullptr);
        contents.assign(static_cast<std::size_t>(count > 0 ? count : 0), '\0');
        if (count > 0) WideCharToMultiByte(CP_UTF8, 0, wide.data(), length, contents.data(), count, nullptr, nullptr);
    }
    std::istringstream lines(contents);
    std::vector<std::string> tokens;
    std::string line;
    while (std::getline(lines, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        std::string token;
        for (std::size_t i = 1; i + 1 < line.size(); ++i) {  // strip the surrounding quotes, resolve escapes
            if (line[i] == '\\' && i + 2 < line.size()) ++i;
            token.push_back(line[i]);
        }
        tokens.push_back(token);
    }
    write_stdout("RSP-FILE=" + response_file + "\n");
    write_stdout(std::string("RSP-FORMAT=") + (utf16 ? "utf16" : "utf8") + "\n");
    write_stdout("RSP-TOKENS=" + std::to_string(tokens.size()) + "\n");
    write_stdout("RSP-FIRST=" + (tokens.empty() ? std::string() : tokens.front()) + "\n");
    write_stdout("RSP-FOURTH=" + (tokens.size() > 3 ? tokens[3] : std::string()) + "\n");
    write_stdout("RSP-LAST=" + (tokens.empty() ? std::string() : tokens.back()) + "\n");
    return tokens.size() > 2 ? std::atoi(tokens[2].c_str()) : 97;
}
#endif

// ------------------------------------------------------------------------------------------------------------
// Parent side
// ------------------------------------------------------------------------------------------------------------

std::string g_self;  // the running executable, as current_executable_path reports it

std::vector<std::string> child_command(const std::string& mode, const std::vector<std::string>& more = {}) {
    std::vector<std::string> command = {g_self, kChildFlag, mode};
    command.insert(command.end(), more.begin(), more.end());
    return command;
}

// "KEY=value" lines of a child report; a repeated key keeps its last value.
std::map<std::string, std::string> parse_report(const std::string& output) {
    std::map<std::string, std::string> report;
    std::size_t start = 0;
    while (start < output.size()) {
        std::size_t end = output.find('\n', start);
        if (end == std::string::npos) end = output.size();
        std::string line = output.substr(start, end - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        const std::size_t equals = line.find('=');
        if (equals != std::string::npos) report[line.substr(0, equals)] = line.substr(equals + 1);
        start = end + 1;
    }
    return report;
}

// Decodes the "ARG <length> <bytes>\n" frames of args_child.
std::vector<std::string> parse_argument_frames(const std::string& output) {
    std::vector<std::string> arguments;
    std::size_t position = 0;
    while (position < output.size()) {
        if (output.compare(position, 4, "ARG ") != 0) break;
        position += 4;
        const std::size_t space = output.find(' ', position);
        if (space == std::string::npos) break;
        const std::size_t length = static_cast<std::size_t>(std::strtoull(output.c_str() + position, nullptr, 10));
        position = space + 1;
        if (position + length + 1 > output.size()) break;
        arguments.push_back(output.substr(position, length));
        position += length + 1;  // the frame's newline
    }
    return arguments;
}

std::size_t count_char(const std::string& text, char c) { return static_cast<std::size_t>(std::count(text.begin(), text.end(), c)); }

ResolvedToolchain make_toolchain(CompilerType type, const std::string& path) {
    ResolvedToolchain toolchain;
    toolchain.cxx_path = path;
    toolchain.found = true;
    toolchain.compiler_type = type;
    toolchain.how = "test";
    return toolchain;
}

CxxInvokeRequest object_request(SourceLanguage language, const std::string& source, const std::string& output) {
    CxxInvokeRequest req;
    req.emit_kind = EmitKind::Object;
    req.language = language;
    req.optimize = "2";
    req.debug = true;
    req.include_dirs = {"/inc"};
    req.cxxflags = {"-DNAME=1", "-fPIC"};
    req.source_files = {source};
    req.output = output;
    return req;
}

// ---- format_command_line, source_language_for_path, current_executable_path --------------------------------------

void test_command_line_and_paths(const char* argv0) {
    using natpy::backend::format_command_line;

    // Safe tokens are echoed verbatim, everything else is single-quoted for a POSIX shell.
    NATPY_CHECK_EQ(format_command_line({"clang++", "-c", "a.cpp"}), "clang++ -c a.cpp");
    NATPY_CHECK_EQ(format_command_line({"echo", "a b"}), "echo 'a b'");
    NATPY_CHECK_EQ(format_command_line({"echo", "it's"}), "echo 'it'\\''s'");
    NATPY_CHECK_EQ(format_command_line({"echo", ""}), "echo ''");

    // The extension table of the extra sources.
    using natpy::backend::source_language_for_path;
    NATPY_CHECK(source_language_for_path("a.cpp") == SourceLanguage::Cxx);
    NATPY_CHECK(source_language_for_path("dir.d/a.CC") == SourceLanguage::Cxx);
    NATPY_CHECK(source_language_for_path("a.cxx") == SourceLanguage::Cxx);
    NATPY_CHECK(source_language_for_path("a.c++") == SourceLanguage::Cxx);
    NATPY_CHECK(source_language_for_path("native\\glue.c") == SourceLanguage::C);
    NATPY_CHECK(source_language_for_path("glue.m") == SourceLanguage::ObjC);
    NATPY_CHECK(source_language_for_path("glue.MM") == SourceLanguage::ObjCxx);
    NATPY_CHECK(!source_language_for_path("a.h").has_value());
    NATPY_CHECK(!source_language_for_path("a.py").has_value());
    NATPY_CHECK(!source_language_for_path("noextension").has_value());
    NATPY_CHECK(!source_language_for_path("dir.cpp/file").has_value());

    // The extended-length prefix is dropped where the plain form works, so `..` can be appended to the path.
    using natpy::backend::without_extended_prefix;
    NATPY_CHECK_EQ(without_extended_prefix("\\\\?\\UNC\\server\\share\\.venv\\Scripts\\natpy.exe"),
                   "\\\\server\\share\\.venv\\Scripts\\natpy.exe");
    NATPY_CHECK_EQ(without_extended_prefix("\\\\?\\C:\\repo\\.venv\\Scripts\\natpy.exe"),
                   "C:\\repo\\.venv\\Scripts\\natpy.exe");
    NATPY_CHECK_EQ(without_extended_prefix("C:\\repo\\natpy.exe"), "C:\\repo\\natpy.exe");
    NATPY_CHECK_EQ(without_extended_prefix("\\\\server\\share\\natpy.exe"), "\\\\server\\share\\natpy.exe");
    NATPY_CHECK_EQ(without_extended_prefix("/usr/bin/natpy"), "/usr/bin/natpy");
    NATPY_CHECK_EQ(without_extended_prefix(""), "");
    // A namespace other than a drive or UNC has no plain form, and a path too long for MAX_PATH keeps its prefix.
    NATPY_CHECK_EQ(without_extended_prefix("\\\\?\\Volume{0000}\\natpy.exe"), "\\\\?\\Volume{0000}\\natpy.exe");
    const std::string too_long = "\\\\?\\UNC\\server\\share\\" + std::string(260, 'a');
    NATPY_CHECK_EQ(without_extended_prefix(too_long), too_long);

    // The running executable: absolute, existing, and found through the operating system, not through argv0.
    NATPY_REQUIRE(!g_self.empty());
    NATPY_CHECK(fs::path(g_self).is_absolute());
    NATPY_CHECK(fs::exists(fs::path(g_self)));
    std::error_code ec;
    NATPY_CHECK(fs::equivalent(fs::path(g_self), fs::path(natpy::backend::current_executable_path("no-such-argv0")), ec));
    if (std::string(argv0).find_first_of("/\\") != std::string::npos && fs::exists(fs::path(argv0), ec)) {
        NATPY_CHECK(fs::equivalent(fs::path(g_self), fs::path(argv0), ec));
    }
    // Even an empty argv0 resolves while the operating system can answer.
    NATPY_CHECK(!natpy::backend::current_executable_path("").empty());
}

// ---- the compiler argv per source language -----------------------------------------------------------------------

void test_clang_and_gcc_argv_per_language() {
    const ResolvedToolchain clang = make_toolchain(CompilerType::Clang, "clang");
    const ResolvedToolchain clangxx = make_toolchain(CompilerType::Clang, "clang++");

    // C++ is byte-identical to what every build produces: the C++ standard flag, no -x.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o"), clangxx)),
                   "clang++ | -std=c++20 | -fno-rtti | -ffp-contract=fast | -O2 | -g | -I/inc | -DNAME=1 | -fPIC | mod.cpp | -c | -o | mod.o");
    NATPY_CHECK(CxxInvokeRequest{}.language == SourceLanguage::Cxx);

    // C: -x c before the source, no C++ standard.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::C, "glue.c", "glue.o"), clang)),
                   "clang | -O2 | -g | -I/inc | -DNAME=1 | -fPIC | -x | c | glue.c | -c | -o | glue.o");

    // Objective-C: -x objective-c, no C++ standard.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::ObjC, "glue.m", "glue.o"), clang)),
                   "clang | -O2 | -g | -I/inc | -DNAME=1 | -fPIC | -x | objective-c | glue.m | -c | -o | glue.o");

    // Objective-C++: -x objective-c++ and the C++ standard.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::ObjCxx, "glue.mm", "glue.o"), clangxx)),
                   "clang++ | -std=c++20 | -fno-rtti | -ffp-contract=fast | -O2 | -g | -I/inc | -DNAME=1 | -fPIC | -x | objective-c++ | glue.mm | -c | "
                   "-o | glue.o");

    // GCC takes the same language flags; its LTO spelling is unaffected.
    {
        const ResolvedToolchain gcc = make_toolchain(CompilerType::GCC, "gcc");
        CxxInvokeRequest req = object_request(SourceLanguage::C, "glue.c", "glue.o");
        req.flto = true;
        const std::vector<std::string> argv = build_cxx_argv(req, gcc);
        NATPY_CHECK_EQ(join(argv),
                       "gcc | -O2 | -g | -flto | -I/inc | -DNAME=1 | -fPIC | -x | c | glue.c | -c | -o | glue.o");
        const ResolvedToolchain gxx = make_toolchain(CompilerType::GCC, "g++");
        NATPY_CHECK(contains(build_cxx_argv(object_request(SourceLanguage::ObjCxx, "a.mm", "a.o"), gxx), "-std=c++20"));
        NATPY_CHECK(contains(build_cxx_argv(object_request(SourceLanguage::ObjC, "a.m", "a.o"), gxx), "objective-c"));
    }

    // A cache wrapper in front of the compiler keeps the per-language flags, and runs with the configuration that keeps
    // it deciding by content alone (never by file times).
    {
        ResolvedToolchain cached = make_toolchain(CompilerType::Clang, "clang");
        cached.cache = {"ccache", 4, 9};
        const std::vector<std::string> argv =
            build_cxx_argv(object_request(SourceLanguage::C, "glue.c", "glue.o"), cached);
        NATPY_REQUIRE(argv.size() > 5);
        NATPY_CHECK_EQ(argv[0], "ccache");
        NATPY_CHECK_EQ(argv[1], "compiler_check=content");
        NATPY_CHECK_EQ(argv[2], "inode_cache=false");
        NATPY_CHECK_EQ(argv[3], "sloppiness=pch_defines,time_macros,include_file_mtime,include_file_ctime");
        NATPY_CHECK_EQ(argv[4], "clang");
        NATPY_CHECK(contains(argv, "-x"));
        NATPY_CHECK(!contains(argv, "-std=c++20"));

        // A compile the driver's own compile cache serves is never wrapped.
        CxxInvokeRequest unwrapped = object_request(SourceLanguage::C, "glue.c", "glue.o");
        unwrapped.no_cache_wrapper = true;
        NATPY_CHECK_EQ(build_cxx_argv(unwrapped, cached).front(), "clang");
    }

    // The language describes the sources of one Object compile only: a link or PCH request stays C++ whatever the
    // language field says, so a stray "-x" can never reach object-file inputs.
    {
        CxxInvokeRequest link;
        link.emit_kind = EmitKind::Binary;
        link.language = SourceLanguage::C;
        link.source_files = {"a.o", "b.o"};
        link.output = "app";
        const std::vector<std::string> argv = build_cxx_argv(link, clangxx);
        NATPY_CHECK_EQ(join(argv), "clang++ | -std=c++20 | -O0 | a.o | b.o | -o | app");

        CxxInvokeRequest pch;
        pch.emit_kind = EmitKind::Pch;
        pch.language = SourceLanguage::ObjC;
        pch.source_files = {"natpy_pch.h"};
        pch.output = "natpy_pch.h.pch";
        const std::vector<std::string> pch_argv = build_cxx_argv(pch, clangxx);
        NATPY_CHECK(contains(pch_argv, "c++-header"));
        NATPY_CHECK(!contains(pch_argv, "objective-c"));
    }
}

// ---- section GC and identical-code folding (section_gc.h) ---------------------------------------------------------

void test_section_gc() {
    // The pure helper: the compile flags per level, the link flags per linker and sanitizer.
    using natpy::backend::LinkerStyle;
    using natpy::backend::names_sanitizer;
    using natpy::backend::section_gc_compile_flags;
    using natpy::backend::section_gc_for;
    using natpy::backend::section_gc_link_flags;
    NATPY_CHECK(!section_gc_for("0"));
    NATPY_CHECK(!section_gc_for(""));
    for (const char* level : {"1", "2", "3", "s", "z"}) NATPY_CHECK(section_gc_for(level));
    NATPY_CHECK(section_gc_compile_flags(LinkerStyle::None, "3").empty());
    NATPY_CHECK(section_gc_compile_flags(LinkerStyle::LldGnu, "0").empty());
    NATPY_CHECK_EQ(join(section_gc_compile_flags(LinkerStyle::AppleLd, "s")), "-ffunction-sections | -fdata-sections");
    NATPY_CHECK(section_gc_link_flags(LinkerStyle::None, "3", true).empty());
    NATPY_CHECK(section_gc_link_flags(LinkerStyle::LldGnu, "0", true).empty());
    NATPY_CHECK_EQ(join(section_gc_link_flags(LinkerStyle::LldGnu, "s", true)), "-Wl,--gc-sections | -Wl,--icf=all");
    NATPY_CHECK_EQ(join(section_gc_link_flags(LinkerStyle::LldGnu, "2", false)), "-Wl,--gc-sections");
    // Apple's linker has no -icf (it folds by default); folding is only withheld, with -no_deduplicate.
    NATPY_CHECK_EQ(join(section_gc_link_flags(LinkerStyle::AppleLd, "z", true)), "-Wl,-dead_strip");
    NATPY_CHECK_EQ(join(section_gc_link_flags(LinkerStyle::AppleLd, "1", false)), "-Wl,-dead_strip | -Wl,-no_deduplicate");
    // cl.exe's spelling: /Gy /Gw from -O1 up, /OPT:REF always with it, /OPT:ICF only when asked for; without section
    // GC the link withholds both passes explicitly, since link.exe runs them by default.
    using natpy::backend::section_gc_msvc_compile_flags;
    using natpy::backend::section_gc_msvc_link_flags;
    NATPY_CHECK(section_gc_msvc_compile_flags("0").empty());
    NATPY_CHECK_EQ(join(section_gc_msvc_link_flags(true, "0", true)), "/OPT:NOREF | /OPT:NOICF");
    NATPY_CHECK_EQ(join(section_gc_msvc_link_flags(false, "3", true)), "/OPT:NOREF | /OPT:NOICF");
    NATPY_CHECK_EQ(join(section_gc_msvc_compile_flags("s")), "/Gy | /Gw");
    NATPY_CHECK_EQ(join(section_gc_msvc_link_flags(true, "3", true)), "/OPT:REF | /OPT:ICF");
    NATPY_CHECK_EQ(join(section_gc_msvc_link_flags(true, "3", false)), "/OPT:REF");
    NATPY_CHECK(names_sanitizer({"-O1", "-fsanitize=address"}));
    NATPY_CHECK(names_sanitizer({"/fsanitize=address"}));
    NATPY_CHECK(!names_sanitizer({"-O1", "-DNAME=1"}));

    ResolvedToolchain lld = make_toolchain(CompilerType::Clang, "clang++");
    lld.linker_style = LinkerStyle::LldGnu;
    ResolvedToolchain apple = make_toolchain(CompilerType::Clang, "clang++");
    apple.linker_style = LinkerStyle::AppleLd;

    // An object compile at -O2 gets the section flags right after -O; the same compile at -O0, or through a
    // toolchain with no linker style (every hand-built one), is untouched.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o"), lld)),
                   "clang++ | -std=c++20 | -fno-rtti | -ffp-contract=fast | -O2 | -ffunction-sections | -fdata-sections | -g | -I/inc | -DNAME=1 | "
                   "-fPIC | mod.cpp | -c | -o | mod.o");
    NATPY_CHECK(contains(build_cxx_argv(object_request(SourceLanguage::C, "glue.c", "glue.o"), apple),
                         "-ffunction-sections"));
    // The header precompile keeps the -O of the objects that load it (Clang and GCC check it), and no section flags.
    {
        CxxInvokeRequest pch = object_request(SourceLanguage::Cxx, "natpy_pch.h", "natpy_pch.h.pch");
        pch.emit_kind = EmitKind::Pch;
        const std::vector<std::string> argv = build_cxx_argv(pch, lld);
        NATPY_CHECK(contains(argv, "-O2") && !contains(argv, "-ffunction-sections"));
    }
    // RTTI (runtime-type-info.md §8): a NatPy TU never keeps it, whatever -f[no-]rtti says; an extra native source
    // keeps it only through -frtti, on every C++ runtime.
    {
        CxxInvokeRequest req = object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o");
        NATPY_CHECK(contains(build_cxx_argv(req, apple), "-fno-rtti"));
        NATPY_CHECK(contains(build_cxx_argv(req, lld), "-fno-rtti"));
        req.rtti = true;
        NATPY_CHECK(contains(build_cxx_argv(req, apple), "-fno-rtti"));
        req.native_source = true;
        NATPY_CHECK(!contains(build_cxx_argv(req, apple), "-fno-rtti"));
        NATPY_CHECK(!contains(build_cxx_argv(req, lld), "-fno-rtti"));
        req.rtti.reset();
        NATPY_CHECK(contains(build_cxx_argv(req, apple), "-fno-rtti"));
        req.cxxflags.push_back("--target=aarch64-linux-android30");
        NATPY_CHECK(contains(build_cxx_argv(req, lld), "-fno-rtti"));
        req.rtti = false;
        NATPY_CHECK(contains(build_cxx_argv(req, lld), "-fno-rtti"));
    }
    // A NatPy TU fuses `a * b + c` unless it is `random`'s or the user's own flag, which comes later, says otherwise; a
    // native source keeps its compiler's default.
    {
        CxxInvokeRequest req = object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o");
        req.cxxflags.push_back("-ffp-contract=off");
        for (const auto& rt : {apple, lld}) {
            const std::vector<std::string> argv = build_cxx_argv(req, rt);
            const auto fused = std::find(argv.begin(), argv.end(), "-ffp-contract=fast");
            NATPY_CHECK(fused != argv.end() && std::find(fused, argv.end(), "-ffp-contract=off") != argv.end());
        }
        req.cxxflags.clear();
        req.round_each_op = true;
        NATPY_CHECK(contains(build_cxx_argv(req, apple), "-ffp-contract=off"));
        req.native_source = true;
        NATPY_CHECK(!contains(build_cxx_argv(req, apple), "-ffp-contract=off"));
    }
    for (const char* level : {"s", "z", "1"}) {
        CxxInvokeRequest req = object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o");
        req.optimize = level;
        NATPY_CHECK(contains(build_cxx_argv(req, lld), "-fdata-sections"));
    }
    {
        CxxInvokeRequest req = object_request(SourceLanguage::Cxx, "mod.cpp", "mod.o");
        req.optimize = "0";
        NATPY_CHECK(!contains(build_cxx_argv(req, lld), "-ffunction-sections"));
        req.optimize = "2";
        req.section_gc = false;  // --no-section-gc
        NATPY_CHECK(!contains(build_cxx_argv(req, lld), "-ffunction-sections"));
        NATPY_CHECK(!contains(build_cxx_argv(object_request(SourceLanguage::Cxx, "m.cpp", "m.o"),
                                             make_toolchain(CompilerType::Clang, "clang++")),
                              "-ffunction-sections"));
    }
    // A header precompile has no code: no section flags.
    {
        CxxInvokeRequest pch;
        pch.emit_kind = EmitKind::Pch;
        pch.optimize = "3";
        pch.source_files = {"natpy_pch.h"};
        pch.output = "natpy_pch.h.pch";
        NATPY_CHECK(!contains(build_cxx_argv(pch, lld), "-ffunction-sections"));
    }

    // The link: each linker's own spelling, before --ldflags (a user flag can still follow), nothing at -O0 or
    // with the opt-out, and no folding when a sanitizer is on the command line.
    auto link_request = [] {
        CxxInvokeRequest link;
        link.emit_kind = EmitKind::Binary;
        link.optimize = "s";
        link.source_files = {"a.o", "b.o"};
        link.output = "app";
        link.ldflags = {"-Wl,--user"};
        return link;
    };
    NATPY_CHECK_EQ(join(build_cxx_argv(link_request(), lld)),
                   "clang++ | -std=c++20 | -Os | a.o | b.o | -o | app | -Wl,--gc-sections | -Wl,--icf=all | -Wl,--stack,8388608 | -Wl,--user");
    NATPY_CHECK_EQ(join(build_cxx_argv(link_request(), apple)),
                   "clang++ | -std=c++20 | -Os | a.o | b.o | -o | app | -Wl,-dead_strip | -Wl,--user");
    {
        CxxInvokeRequest link = link_request();
        link.optimize = "0";
        NATPY_CHECK(!contains(build_cxx_argv(link, lld), "-Wl,--gc-sections"));
        link = link_request();
        link.section_gc = false;
        NATPY_CHECK(!contains(build_cxx_argv(link, lld), "-Wl,--gc-sections"));
        link = link_request();
        link.cxxflags = {"-fsanitize=address"};
        const std::vector<std::string> argv = build_cxx_argv(link, lld);
        NATPY_CHECK(contains(argv, "-Wl,--gc-sections"));
        NATPY_CHECK(!contains(argv, "-Wl,--icf=all"));
        const std::vector<std::string> apple_argv = build_cxx_argv(link, apple);
        NATPY_CHECK(contains(apple_argv, "-Wl,-dead_strip"));
        NATPY_CHECK(contains(apple_argv, "-Wl,-no_deduplicate"));
        NATPY_CHECK(!contains(apple_argv, "-Wl,-icf,safe"));
        link = link_request();
        link.emit_kind = EmitKind::Static;  // not an archiving step: no dead-stripping
        NATPY_CHECK(!contains(build_cxx_argv(link, lld), "-Wl,--gc-sections"));
    }
}

// ---- clang-cl: Clang's GNU-style driver for the MSVC target (cli.md --windows-toolchain) --------------------------

void test_clang_cl_argv() {
    using natpy::backend::LinkerStyle;
    using natpy::backend::section_gc_lld_link_flags;
    using natpy::backend::uses_cl_syntax;
    using natpy::backend::uses_msvc_abi;
    using natpy::backend::windows_toolchain_from_name;
    using natpy::backend::WindowsToolchain;

    NATPY_CHECK(windows_toolchain_from_name("clang-cl") == WindowsToolchain::ClangCl);
    NATPY_CHECK(windows_toolchain_from_name("msvc") == WindowsToolchain::Msvc);
    NATPY_CHECK(windows_toolchain_from_name("mingw") == WindowsToolchain::Mingw);

    // lld-link has link.exe's defaults, so both passes are always spelled; a debug or sanitized link never folds.
    NATPY_CHECK_EQ(join(section_gc_lld_link_flags(true, "s", true)), "-Wl,/OPT:REF | -Wl,/OPT:ICF");
    NATPY_CHECK_EQ(join(section_gc_lld_link_flags(true, "2", false)), "-Wl,/OPT:REF");
    NATPY_CHECK_EQ(join(section_gc_lld_link_flags(true, "0", true)), "-Wl,/OPT:NOREF | -Wl,/OPT:NOICF");
    NATPY_CHECK_EQ(join(section_gc_lld_link_flags(false, "3", true)), "-Wl,/OPT:NOREF | -Wl,/OPT:NOICF");

    ResolvedToolchain clang_cl = make_toolchain(CompilerType::Clang, "clang++.exe");
    clang_cl.msvc_target = true;
    clang_cl.linker_style = LinkerStyle::LldLink;
    // cl.exe's argv shape is MSVC's alone; clang-cl shares only its ABI (file names, CRT).
    NATPY_CHECK(!uses_cl_syntax(clang_cl) && uses_msvc_abi(clang_cl));
    NATPY_CHECK(uses_cl_syntax(make_toolchain(CompilerType::MSVC, "cl")));
    NATPY_CHECK(!uses_msvc_abi(make_toolchain(CompilerType::Clang, "clang++")));

    // An object: the MSVC target and its DLL CRT right after the compiler, then the ordinary Clang flags.
    NATPY_CHECK_EQ(join(build_cxx_argv(object_request(SourceLanguage::Cxx, "mod.cpp", "mod.obj"), clang_cl)),
                   "clang++.exe | --target=x86_64-pc-windows-msvc | -fms-runtime-lib=dll | -std=c++20 | -fno-rtti | -ffp-contract=fast | "
                   "-O2 | -ffunction-sections | -fdata-sections | -g | -I/inc | -DNAME=1 | -fPIC | mod.cpp | -c | -o | "
                   "mod.obj");
    // The header precompile is Clang's (-include-pch on its users), with the same target.
    {
        CxxInvokeRequest pch = object_request(SourceLanguage::Cxx, "natpy_pch.h", "natpy_pch.h.pch");
        pch.emit_kind = EmitKind::Pch;
        const std::vector<std::string> argv = build_cxx_argv(pch, clang_cl);
        NATPY_CHECK(contains(argv, "--target=x86_64-pc-windows-msvc") && contains(argv, "c++-header"));
        NATPY_CHECK(!contains(argv, "-fuse-ld=lld"));
    }
    // A link runs lld-link, its passes spelled with -Wl, before --ldflags.
    CxxInvokeRequest link;
    link.emit_kind = EmitKind::Binary;
    link.optimize = "s";
    link.source_files = {"a.obj", "b.obj"};
    link.output = "app.exe";
    link.ldflags = {"-Wl,/user"};
    NATPY_CHECK_EQ(join(build_cxx_argv(link, clang_cl)),
                   "clang++.exe | --target=x86_64-pc-windows-msvc | -fms-runtime-lib=dll | -fuse-ld=lld | -std=c++20 | "
                   "-Os | a.obj | b.obj | -o | app.exe | -Wl,/OPT:REF | -Wl,/OPT:ICF | -Wl,/STACK:8388608 | -Wl,/user");
    {
        CxxInvokeRequest debug_link = link;
        debug_link.debug = true;
        const std::vector<std::string> argv = build_cxx_argv(debug_link, clang_cl);
        NATPY_CHECK(contains(argv, "-Wl,/OPT:REF") && !contains(argv, "-Wl,/OPT:ICF"));
        CxxInvokeRequest sanitized = link;
        sanitized.cxxflags = {"-fsanitize=address"};
        NATPY_CHECK(!contains(build_cxx_argv(sanitized, clang_cl), "-Wl,/OPT:ICF"));
        // ASan links its dynamic-CRT thunk, which Clang's driver picks only for `-D_DLL`; UBSan alone needs nothing.
        NATPY_CHECK(contains(build_cxx_argv(sanitized, clang_cl), "-D_DLL"));
        NATPY_CHECK(!contains(argv, "-D_DLL"));
        CxxInvokeRequest ubsan = link;
        ubsan.cxxflags = {"-fsanitize=undefined"};
        NATPY_CHECK(!contains(build_cxx_argv(ubsan, clang_cl), "-D_DLL"));
        CxxInvokeRequest shared = link;
        shared.emit_kind = EmitKind::Shared;
        NATPY_CHECK(contains(build_cxx_argv(shared, clang_cl), "-fuse-ld=lld"));
        // lld-link names a program exactly as `-o` does, so a bare name gets the `.exe` the mingw driver would add.
        CxxInvokeRequest bare = link;
        bare.output = "out/app";
        NATPY_CHECK(contains(build_cxx_argv(bare, clang_cl), "out/app.exe"));
        shared.output = "out/lib";
        NATPY_CHECK(contains(build_cxx_argv(shared, clang_cl), "out/lib"));
    }
}

// ---- run_process: exit codes, spawn failures, lookup ---------------------------------------------------------------

void test_exit_codes_and_spawn_failures(const fs::path& work) {
    {
        const ProcessResult ok = run_process(child_command("exit", {"0"}));
        NATPY_CHECK_EQ(ok.exit_code, 0);
        NATPY_CHECK(ok.spawn_error.empty());
        NATPY_CHECK(ok.output.empty());
    }
    {
        const ProcessResult failing = run_process(child_command("exit", {"3"}));
        NATPY_CHECK_EQ(failing.exit_code, 3);
        NATPY_CHECK(failing.spawn_error.empty());  // a child that ran and failed is not a spawn failure
    }
    {
        // A program that does not exist: 127 and a reason.
        const ProcessResult missing = run_process({"natpy-no-such-program-for-the-test"});
        NATPY_CHECK_EQ(missing.exit_code, 127);
        NATPY_CHECK(!missing.spawn_error.empty());
        NATPY_CHECK(missing.output.empty());

        const ProcessResult missing_path = run_process({(work / "no-such-dir" / "tool").string()});
        NATPY_CHECK_EQ(missing_path.exit_code, 127);
        NATPY_CHECK(!missing_path.spawn_error.empty());

        const ProcessResult nothing = run_process({});
        NATPY_CHECK_EQ(nothing.exit_code, 127);
        NATPY_CHECK(!nothing.spawn_error.empty());
    }
    {
        // A working directory that does not exist is a spawn failure, not a failing child.
        ProcessOptions options;
        options.cwd = (work / "no-such-working-directory").string();
        const ProcessResult result = run_process(child_command("exit", {"0"}), options);
        NATPY_CHECK_EQ(result.exit_code, 127);
        NATPY_CHECK(!result.spawn_error.empty());
    }
    {
        // A file that is not an executable program.
        const fs::path not_a_program = work / (std::string("not_a_program") + kExeSuffix);
        std::ofstream(not_a_program) << "this is text, not machine code\n";
        const ProcessResult result = run_process({not_a_program.string()});
        NATPY_CHECK_EQ(result.exit_code, 127);
        NATPY_CHECK(!result.spawn_error.empty());
    }
    {
        // A bare name is searched on PATH: every machine has a shell that can exit with a chosen status.
#if defined(_WIN32)
        const ProcessResult shell = run_process({"cmd", "/c", "exit 3"});
#else
        const ProcessResult shell = run_process({"sh", "-c", "exit 3"});
#endif
        NATPY_CHECK_EQ(shell.exit_code, 3);
        NATPY_CHECK(shell.spawn_error.empty());
    }
    {
        // A NUL byte cannot be passed to a C API: refused, not truncated.
        const ProcessResult nul = run_process({g_self, std::string("a\0b", 3)});
        NATPY_CHECK_EQ(nul.exit_code, 127);
        NATPY_CHECK(!nul.spawn_error.empty());
        ProcessOptions bad_directory;
        bad_directory.cwd = std::string("a\0b", 3);
        NATPY_CHECK(contains_text(run_process(child_command("exit", {"0"}), bad_directory).spawn_error, "NUL byte"));
        ProcessOptions bad_name;
        bad_name.env = {{"BAD=NAME", "x"}};
        NATPY_CHECK_EQ(run_process(child_command("exit", {"0"}), bad_name).exit_code, 127);
    }
#if !defined(_WIN32)
    {
        const ProcessResult killed = run_process(child_command("kill"));
        NATPY_CHECK_EQ(killed.exit_code, 128 + SIGKILL);
        NATPY_CHECK_EQ(killed.output, "natpy backend: child killed by signal " + std::to_string(SIGKILL));
        NATPY_CHECK(killed.spawn_error.empty());
    }
#endif
}

// ---- run_process: environment, working directory, capture --------------------------------------------------------

void test_environment_and_working_directory(const fs::path& work) {
    set_test_env("NATPY_TEST_SET", "original");
    set_test_env("NATPY_TEST_UNSET", "present");
    set_test_env("NATPY_TEST_CASE", "upper");
    remove_test_env("NATPY_TEST_EMPTY");

    const fs::path directory = work / "child cwd";
    fs::create_directories(directory);

    ProcessOptions options;
    options.env = {{"NATPY_TEST_SET", "value with spaces & \"quotes\" and \\backslashes\\"},
                   {"natpy_test_case", "override"},
                   {"NATPY_TEST_EMPTY", ""},
                   {"NATPY_TEST_LONG", std::string(5000, 'L')}};
    options.unset_env = {"NATPY_TEST_UNSET"};
    options.cwd = directory.string();
    const ProcessResult result = run_process(child_command("probe"), options);

    NATPY_CHECK_EQ(result.exit_code, 7);
    NATPY_CHECK(result.spawn_error.empty());
    const std::map<std::string, std::string> report = parse_report(result.output);
    auto field = [&report](const std::string& key) {
        const auto it = report.find(key);
        return it == report.end() ? std::string("<missing>") : it->second;
    };
    NATPY_CHECK_EQ(field("SET"), "value with spaces & \"quotes\" and \\backslashes\\");
    NATPY_CHECK_EQ(field("UNSET"), "<unset>");
    NATPY_CHECK_EQ(field("EMPTY"), "");
    NATPY_CHECK_EQ(field("LONG_LENGTH"), "5000");
    std::error_code ec;
    NATPY_CHECK(fs::equivalent(path_from_utf8(field("CWD")), directory, ec));
    // The child's stderr is merged into the captured output.
    NATPY_CHECK(contains_text(result.output, "STDERR-MARKER"));
#if defined(_WIN32)
    // Names compare case-insensitively: the override replaced the inherited variable, and the block is sorted.
    NATPY_CHECK_EQ(field("CASE_UPPER"), "override");
    NATPY_CHECK_EQ(field("CASE_LOWER"), "override");
    NATPY_CHECK_EQ(field("ENV_DISORDER"), "");
#else
    // Names are case-sensitive: both variables exist.
    NATPY_CHECK_EQ(field("CASE_UPPER"), "upper");
    NATPY_CHECK_EQ(field("CASE_LOWER"), "override");
#endif

    // natpy's own environment and working directory are never touched.
    NATPY_CHECK_EQ(env_or_marker("NATPY_TEST_SET"), "original");
    NATPY_CHECK_EQ(env_or_marker("NATPY_TEST_UNSET"), "present");
    NATPY_CHECK(!fs::equivalent(fs::current_path(), directory, ec));

    // Without overrides the child inherits everything, including variables set after startup.
    const ProcessResult inherited = run_process(child_command("probe"));
    NATPY_CHECK_EQ(inherited.exit_code, 7);
    const std::map<std::string, std::string> inherited_report = parse_report(inherited.output);
    NATPY_CHECK_EQ(inherited_report.at("SET"), "original");
    NATPY_CHECK_EQ(inherited_report.at("UNSET"), "present");
    NATPY_CHECK(fs::equivalent(path_from_utf8(inherited_report.at("CWD")), fs::current_path(), ec));

    // A non-ASCII working directory name, as UTF-8 bytes.
    {
        const fs::path accented = work / fs::path(std::u8string(u8"\u00f1and\u00fa"));
        fs::create_directories(accented);
        ProcessOptions utf8_options;
        utf8_options.cwd = utf8_string(accented);
        const ProcessResult utf8_result = run_process(child_command("probe"), utf8_options);
        NATPY_CHECK_EQ(utf8_result.exit_code, 7);
        const std::map<std::string, std::string> utf8_report = parse_report(utf8_result.output);
        NATPY_CHECK_EQ(utf8_report.count("CWD"), std::size_t{1});
        if (utf8_report.count("CWD") == 1) {
            // The child runs in this directory, however the system spells it: macOS reports /private/var/... for a
            // temporary directory under the /var symlink, so the directory itself is compared, not its path text.
            NATPY_CHECK(fs::equivalent(path_from_utf8(utf8_report.at("CWD")), accented, ec));
#if !defined(__APPLE__)
            // Everywhere else the child reports the UTF-8 bytes it was started with (APFS and SMB shares may hand
            // the name back in another Unicode normalization form).
            NATPY_CHECK(contains_text(utf8_result.output, "CWD=" + utf8_string(accented)));
#endif
        }

#if defined(_WIN32)
        // The same name as active-code-page bytes: what main's argv and std::filesystem's narrow paths hold on a
        // Windows that ignores natpy's UTF-8 code page manifest (on one that honors it, these are the UTF-8 bytes).
        const wchar_t wide[] = L"\u00f1and\u00fa";
        BOOL used_default = FALSE;
        char narrow[64] = {};
        const int written = WideCharToMultiByte(CP_ACP, 0, wide, -1, narrow, sizeof narrow, nullptr, &used_default);
        if (written > 0 && !used_default) {
            ProcessOptions acp_options;
            acp_options.cwd = utf8_string(work) + "\\" + narrow;
            const ProcessResult acp_result = run_process(child_command("probe"), acp_options);
            NATPY_CHECK_EQ(acp_result.exit_code, 7);
            NATPY_CHECK(contains_text(acp_result.output, "CWD=" + utf8_string(accented)));
        }
#endif
    }
}

// ---- run_process: captured versus inherited output ---------------------------------------------------------------

void test_empty_write() {
    NATPY_CHECK_EQ(run_process(child_command("empty-write")).output, std::string("AFTER\n"));
}

void test_capture_versus_inherit() {
    set_test_env("NATPY_TEST_SET", "original");
    set_test_env("NATPY_TEST_UNSET", "present");

    // The mid process runs the probe with inherited streams and with its own environment overrides.
    const ProcessResult result = run_process(child_command("mid", {"probe"}));
    NATPY_CHECK_EQ(result.exit_code, 0);
    NATPY_CHECK(result.spawn_error.empty());
    // run_process returned an empty `output` to the mid process: the child wrote straight to the inherited streams,
    // and the exit status still comes back.
    NATPY_CHECK(contains_text(result.output, "MID exit=7 output_empty=1 spawn_error=[]"));
    // ... and those streams were the mid process's own pipe, so the child's report reached this test through it.
    NATPY_CHECK(contains_text(result.output, "SET=from-mid"));
    NATPY_CHECK(contains_text(result.output, "UNSET=<unset>"));
    NATPY_CHECK(contains_text(result.output, "STDERR-MARKER"));

    // An inherited-output spawn failure reports the reason and no output.
    {
        ProcessOptions options;
        options.capture_output = false;
        const ProcessResult missing = run_process({"natpy-no-such-program-for-the-test"}, options);
        NATPY_CHECK_EQ(missing.exit_code, 127);
        NATPY_CHECK(!missing.spawn_error.empty());
        NATPY_CHECK(missing.output.empty());
    }

    // The exit status of an inherited-output child.
    {
        ProcessOptions options;
        options.capture_output = false;
        const ProcessResult failing = run_process(child_command("exit", {"5"}), options);
        NATPY_CHECK_EQ(failing.exit_code, 5);
        NATPY_CHECK(failing.output.empty());
    }
}

// ---- run_process: arguments are passed through exactly ------------------------------------------------------------

void test_argument_round_trip() {
    const std::vector<std::string> tokens = {
        "plain",
        "with space",
        "",
        "trailing backslash\\",
        "two trailing\\\\",
        "C:\\Program Files\\dir\\",
        "quote\"inside",
        "backslash before quote\\\"x",
        "\\\\\\\"",  // three backslashes and a quote
        "\"leading and trailing\"",
        "\\\"\\\"",
        "tab\tinside",
        "line1\nline2",
        "semi;colon & amp | pipe > redirect < percent % caret ^ bang ! dollar $HOME",
        "--flag=value with \"quoted part\" and \\back\\slashes\\",
        "single'quote and `backtick`",
        "long-" + std::string(300, 'x'),
        " leading and trailing spaces ",
        // No shell sits between natpy and the child: nothing is globbed (a C runtime that expands wildcards leaves a
        // quoted argument alone), substituted or split.
        "*",
        "?",
        "a*b?c",
        "*.cpp",
        "~",
        "$(echo hi)",
        "{a,b}",
        "#not-a-comment",
        // Reaches the child's argv as the same UTF-8 (on Windows through the UTF-8 code page both processes declare).
        kAccentedText,
    };

    const ProcessResult result = run_process(child_command("args", tokens));
    NATPY_CHECK_EQ(result.exit_code, 0);
    NATPY_CHECK(result.spawn_error.empty());
    const std::vector<std::string> received = parse_argument_frames(result.output);
    NATPY_CHECK_EQ(received.size(), tokens.size());
    for (std::size_t i = 0; i < std::min(received.size(), tokens.size()); ++i) {
        if (received[i] != tokens[i]) {
            natpy::test::report_failure(__FILE__, __LINE__,
                                        "argument " + std::to_string(i) + " arrived as [" + received[i] +
                                            "] instead of [" + tokens[i] + "]");
        }
    }
}

// ---- run_process: verbose log, large output, program lookup, descriptor hygiene ----------------------------------

void test_verbose_log() {
    const ProcessResult result = run_process(child_command("verbose"));
    NATPY_CHECK_EQ(result.exit_code, 0);
    // The mid process's own run_process logged the command to its stderr (merged into this capture).
    const std::string expected =
        "[natpy] running: " + natpy::backend::format_command_line({g_self, kChildFlag, "exit", "0"}) + "\n";
    NATPY_CHECK(contains_text(result.output, expected));
    NATPY_CHECK(contains_text(result.output, "VERBOSE-DONE exit=0"));

    // Not verbose: nothing is logged.
    const ProcessResult quiet = run_process(child_command("exit", {"0"}));
    NATPY_CHECK(!contains_text(quiet.output, "[natpy] running:"));
}

void test_large_output() {
    // Both streams fill their pipe many times over; a reader that serves only one of them would deadlock.
    const std::size_t total = 2 * 1024 * 1024;
    const ProcessResult result = run_process(child_command("flood", {std::to_string(total)}));
    NATPY_CHECK_EQ(result.exit_code, 0);
    NATPY_CHECK_EQ(result.output.size(), total);
    NATPY_CHECK_EQ(count_char(result.output, 'o') + count_char(result.output, 'e'), total);
}

// cl reads `/link` and the linker options after it only from one response-file line; on separate lines each one is
// D9002 "ignoring unknown option" and the link loses its /LIBPATH:s. Every other argument stays one per line.
void test_response_file_layout() {
    using natpy::backend::response_file_text;
    NATPY_CHECK_EQ(response_file_text({"C:/vs/cl.exe", "/nologo", "a b.obj", "/link", "/LIBPATH:C:/gdk lib", "/SUBSYSTEM:CONSOLE"}),
                   "\"/nologo\"\n\"a b.obj\"\n/link \"/LIBPATH:C:/gdk lib\" \"/SUBSYSTEM:CONSOLE\"\n");
    NATPY_CHECK_EQ(response_file_text({"CL", "x.obj", "-LINK", "/ENTRY:main", "/NODEFAULTLIB:libcmt"}),
                   "\"x.obj\"\n-LINK \"/ENTRY:main\" \"/NODEFAULTLIB:libcmt\"\n");
    NATPY_CHECK_EQ(response_file_text({"cl", "/c", "/link"}), "\"/c\"\n/link\n");
    NATPY_CHECK_EQ(response_file_text({"lib.exe", "/OUT:a.lib", "b.obj"}), "\"/OUT:a.lib\"\n\"b.obj\"\n");
    // A GNU-style tool has no /link: a literal "/link" argument is one more line.
    NATPY_CHECK_EQ(response_file_text({"clang++", "a\\b.o", "/link", "c.o"}), "\"a/b.o\"\n\"/link\"\n\"c.o\"\n");
}

// A link line longer than the diagnostic budget must not push the linker's own message out of it.
void test_failure_output_abbreviation() {
    using natpy::backend::abbreviate_failure_output;
    NATPY_CHECK_EQ(abbreviate_failure_output("short error\n", 8192), "short error\n");

    const std::string tool = "LINK : fatal error LNK1181: cannot open input file 'pixevt.lib'\n";
    const std::string command = std::string(30000, 'o') + " /LIBPATH:last\n";
    const std::string report = "\n[natpy backend] command failed (exit 2); full command:\nlink.exe " + command;
    const std::string cut = abbreviate_failure_output(tool + report, 8192);
    NATPY_CHECK(contains_text(cut, tool));
    NATPY_CHECK(contains_text(cut, "[natpy backend] command failed (exit 2)"));
    NATPY_CHECK(contains_text(cut, "/LIBPATH:last"));
    NATPY_CHECK(contains_text(cut, " bytes omitted ..."));
    NATPY_CHECK(cut.size() < 8192 + 100);

    // A long tool output alone keeps its first error and its last line.
    const std::string noisy = "error: first\n" + std::string(20000, 'w') + "\nfatal: last\n";
    const std::string kept = abbreviate_failure_output(noisy, 8192);
    NATPY_CHECK(contains_text(kept, "error: first"));
    NATPY_CHECK(contains_text(kept, "fatal: last"));
    NATPY_CHECK(contains_text(kept, "... 11834 bytes omitted ..."));
}

void test_program_lookup_and_path_override(const fs::path& work) {
    const fs::path bin = work / "bin dir";
    fs::create_directories(bin);
    const fs::path probe = bin / (std::string("natpy path probe") + kExeSuffix);
    std::error_code ec;
    fs::copy_file(fs::path(g_self), probe, fs::copy_options::overwrite_existing, ec);
    NATPY_REQUIRE(!ec);
#if !defined(_WIN32)
    fs::permissions(probe, fs::perms::owner_all | fs::perms::group_exec | fs::perms::others_exec, ec);
#endif

    // Run by absolute path: a path containing spaces needs no quoting from the caller.
    const ProcessResult direct = run_process({probe.string(), kChildFlag, "hello"});
    NATPY_CHECK_EQ(direct.exit_code, 0);
    NATPY_CHECK(contains_text(direct.output, "HELLO"));

    // A bare name is searched on the child's PATH: the caller's override first, natpy's own PATH otherwise.
    const std::string bare = "natpy path probe";
    const ProcessResult unfound = run_process({bare, kChildFlag, "hello"});
    NATPY_CHECK_EQ(unfound.exit_code, 127);
    NATPY_CHECK(!unfound.spawn_error.empty());

    const char* inherited_path = std::getenv("PATH");
    ProcessOptions options;
    options.env = {{"PATH", bin.string() + kPathSeparator + (inherited_path != nullptr ? inherited_path : "")}};
    const ProcessResult found = run_process({bare, kChildFlag, "hello"}, options);
    NATPY_CHECK_EQ(found.exit_code, 0);
    NATPY_CHECK(found.spawn_error.empty());
    NATPY_CHECK(contains_text(found.output, "HELLO"));

    // The override replaces natpy's own PATH for the lookup: the system shell is on natpy's PATH, not on this one.
    fs::create_directories(work / "empty bin");
    ProcessOptions elsewhere;
    elsewhere.env = {{"PATH", (work / "empty bin").string()}};
#if defined(_WIN32)
    const std::vector<std::string> shell_exit = {"cmd", "/c", "exit 0"};
#else
    const std::vector<std::string> shell_exit = {"sh", "-c", "exit 0"};
#endif
    const ProcessResult not_in_override = run_process(shell_exit, elsewhere);
    NATPY_CHECK_EQ(not_in_override.exit_code, 127);
    NATPY_CHECK(!not_in_override.spawn_error.empty());
    NATPY_CHECK_EQ(run_process(shell_exit).exit_code, 0);

    // A relative program path means natpy's working directory even when the child gets another one.
    {
        const fs::path previous = fs::current_path();
        fs::current_path(work);
        ProcessOptions relative;
        relative.cwd = bin.string();
        const std::string relative_program =
            (fs::path("bin dir") / (std::string("natpy path probe") + kExeSuffix)).string();
        const ProcessResult relative_result = run_process({relative_program, kChildFlag, "hello"}, relative);
        fs::current_path(previous);
        NATPY_CHECK_EQ(relative_result.exit_code, 0);
        NATPY_CHECK(contains_text(relative_result.output, "HELLO"));
    }
}

// Capturing the environment an SDK's setup script defines, the way project mode's `env-script` does: a shell runs the
// script and prints its environment. Shell metacharacters pass as separate arguments, and a script path with spaces is
// quoted by run_process, so the caller never builds a quoted command string.
void test_shell_environment_capture(const fs::path& work) {
    const fs::path directory = work / "sdk dir";
    fs::create_directories(directory);
#if defined(_WIN32)
    const fs::path script = directory / "setup env.cmd";
    std::ofstream(script) << "@echo off\r\nset NATPY_FROM_SCRIPT=%1-ok\r\n";
    const ProcessResult result =
        run_process({"cmd", "/d", "/c", "call", script.string(), "x64", ">nul", "&&", "set"});
    // The `/s /c "<payload>"` form: the payload is one argument that carries its own quotes, which cmd strips as a
    // pair and otherwise leaves alone.
    const ProcessResult payload_result =
        run_process({"cmd", "/d", "/s", "/c", "call \"" + script.string() + "\" x64 >nul && set"});
    NATPY_CHECK_EQ(payload_result.exit_code, 0);
    NATPY_CHECK(contains_text(payload_result.output, "NATPY_FROM_SCRIPT=x64-ok"));
#else
    const fs::path script = directory / "setup env.sh";
    std::ofstream(script) << "export NATPY_FROM_SCRIPT=\"$1-ok\"\n";
    // The script's arguments are positional parameters of the shell: a POSIX `.` takes only the script (dash drops the
    // rest), while a sourced script sees the shell's own $1..$n in dash and in bash alike (project_mode.cpp).
    const ProcessResult result = run_process(
        {"sh", "-c", "script=$1; shift; . \"$script\" >/dev/null && env", "natpy-env", script.string(), "x64"});
#endif
    NATPY_CHECK_EQ(result.exit_code, 0);
    NATPY_CHECK(contains_text(result.output, "NATPY_FROM_SCRIPT=x64-ok"));
}

void test_executable_path_in_child(const fs::path& work) {
    const ProcessResult result = run_process(child_command("exe"));
    NATPY_CHECK_EQ(result.exit_code, 0);
    const std::map<std::string, std::string> report = parse_report(result.output);
    NATPY_REQUIRE(report.count("EXE") == 1);
    std::error_code ec;
    NATPY_CHECK(fs::equivalent(path_from_utf8(report.at("EXE")), fs::path(g_self), ec));

#if !defined(_WIN32)
    // Started through a symlink, the program still reports where it really lives.
    const fs::path link = work / "natpy-symlink";
    fs::create_symlink(fs::path(g_self), link, ec);
    if (!ec) {
        const ProcessResult through_link = run_process({link.string(), kChildFlag, "exe"});
        NATPY_CHECK_EQ(through_link.exit_code, 0);
        const std::map<std::string, std::string> link_report = parse_report(through_link.output);
        NATPY_REQUIRE(link_report.count("EXE") == 1);
        NATPY_CHECK(fs::equivalent(path_from_utf8(link_report.at("EXE")), fs::path(g_self), ec));
        NATPY_CHECK(!contains_text(link_report.at("EXE"), "natpy-symlink"));
    }
#else
    (void)work;
#endif
}

#if defined(__linux__)
// A program whose file is gone while it runs cannot say where it is, and falls back to argv[0].
void test_deleted_executable(const fs::path& work) {
    const fs::path copy = work / "deleted-natpy";
    fs::copy_file(fs::path(g_self), copy);
    const std::string script = "\"$0\" " + std::string(kChildFlag) + " exe-deleted";
    const ProcessResult result = run_process({"/bin/sh", "-c", script, copy.string()});
    NATPY_CHECK(contains_text(result.output, "EXE=" + (fs::current_path() / "not-the-real-argv0").string()));
}
#endif

void test_no_descriptor_leaks() {
    ProcessOptions inherit;
    inherit.capture_output = false;
    auto spawn_each_kind = [&inherit] {
        run_process(child_command("exit", {"0"}));
        run_process(child_command("exit", {"0"}), inherit);
        run_process({"natpy-no-such-program-for-the-test"});
    };
    spawn_each_kind();  // one-time lazy initialization is not a leak
    const long before = open_resource_count();
    if (before < 0) return;
    for (int i = 0; i < 12; ++i) spawn_each_kind();
    // A leak of even one descriptor per spawn would add 36 here; Windows may count a stray handle of its own.
    NATPY_CHECK(open_resource_count() <= before + 3);
}

#if defined(_WIN32)
// natpy's executables, this test among them, embed src/natpy.manifest: UTF-8 is the active code page, so a narrow
// UTF-8 path names the same file as its wide spelling, in std::filesystem and in the C runtime alike.
void test_utf8_code_page(const fs::path& work) {
    NATPY_CHECK_EQ(GetACP(), static_cast<UINT>(CP_UTF8));

    const fs::path wide_spelled = work / fs::path(std::u8string(u8"\U000000F1and\U000000FA_\U00004E2D\U00006587.txt"));
    std::ofstream(wide_spelled) << "x";
    const std::string narrow = utf8_string(wide_spelled);
    NATPY_CHECK(fs::exists(fs::path(narrow)));
    NATPY_CHECK_EQ(fs::path(narrow).string(), narrow);
    std::FILE* file = std::fopen(narrow.c_str(), "rb");
    NATPY_CHECK(file != nullptr);
    if (file != nullptr) std::fclose(file);
}

// A child receives its standard streams and nothing else: an inheritable handle natpy happens to hold (another
// worker thread's open file, say) is not passed on.
void test_handle_inheritance() {
    SECURITY_ATTRIBUTES inheritable = {sizeof(inheritable), nullptr, TRUE};
    const HANDLE event = CreateEventW(&inheritable, TRUE, FALSE, nullptr);
    NATPY_REQUIRE(event != nullptr);
    char value[32];
    std::snprintf(value, sizeof value, "%llx", static_cast<unsigned long long>(reinterpret_cast<std::uintptr_t>(event)));

    const ProcessResult captured = run_process(child_command("signal-handle", {value, "report"}));
    NATPY_CHECK_EQ(captured.exit_code, 0);
    NATPY_CHECK(contains_text(captured.output, "SIGNALED=0"));
    NATPY_CHECK_EQ(WaitForSingleObject(event, 0), static_cast<DWORD>(WAIT_TIMEOUT));

    // The same holds when the child inherits natpy's own streams.
    ProcessOptions inherit;
    inherit.capture_output = false;
    NATPY_CHECK_EQ(run_process(child_command("signal-handle", {value}), inherit).exit_code, 0);
    NATPY_CHECK_EQ(WaitForSingleObject(event, 0), static_cast<DWORD>(WAIT_TIMEOUT));
    CloseHandle(event);
}

// More arguments than a Windows command line can hold: the arguments go through a response file, the child gets one
// "@<file>" argument, the file is removed after a success and kept (and reported) after a failure.
void test_response_file_spill(const fs::path& work) {
    // The child sees tokens[2] as its exit status and reports tokens[3], the non-ASCII one. This executable is not an
    // MSVC-style tool, so the file holds GNU-style quoted tokens, one per line, in UTF-8.
    std::vector<std::string> command = {g_self, kChildFlag, "rsp", "0", kAccentedText};
    for (int i = 0; i < 700; ++i) {
        command.push_back("filler-argument-number-" + std::to_string(i) + std::string(40, 'x'));
    }
    const std::vector<std::string> expected_tokens(command.begin() + 1, command.end());

    const ProcessResult ok = run_process(command);
    NATPY_CHECK_EQ(ok.exit_code, 0);
    const std::map<std::string, std::string> report = parse_report(ok.output);
    NATPY_REQUIRE(report.count("RSP-TOKENS") == 1);
    NATPY_CHECK_EQ(report.at("RSP-FORMAT"), "utf8");
    NATPY_CHECK_EQ(report.at("RSP-TOKENS"), std::to_string(expected_tokens.size()));
    NATPY_CHECK_EQ(report.at("RSP-FIRST"), kChildFlag);
    NATPY_CHECK_EQ(report.at("RSP-FOURTH"), kAccentedText);
    NATPY_CHECK_EQ(report.at("RSP-LAST"), expected_tokens.back());
    NATPY_CHECK(!fs::exists(fs::path(report.at("RSP-FILE"))));  // removed after a success

    // An MSVC-style tool, named bare as `--cxx cl` names it and found on PATH: a copy of this executable called cl.exe.
    // It reads a response file without a byte order mark in its ANSI code page, so it gets UTF-16LE after one.
    {
        const fs::path tool_directory = work / "msvc tool";
        fs::create_directories(tool_directory);
        std::error_code ec;
        fs::copy_file(fs::path(g_self), tool_directory / "cl.exe", fs::copy_options::overwrite_existing, ec);
        NATPY_REQUIRE(!ec);
        const char* inherited_path = std::getenv("PATH");
        ProcessOptions options;
        options.env = {
            {"PATH", tool_directory.string() + kPathSeparator + (inherited_path != nullptr ? inherited_path : "")}};
        std::vector<std::string> msvc_command = command;
        msvc_command[0] = "cl";
        const ProcessResult msvc = run_process(msvc_command, options);
        NATPY_CHECK_EQ(msvc.exit_code, 0);
        const std::map<std::string, std::string> msvc_report = parse_report(msvc.output);
        NATPY_REQUIRE(msvc_report.count("RSP-TOKENS") == 1);
        NATPY_CHECK_EQ(msvc_report.at("RSP-FORMAT"), "utf16");
        NATPY_CHECK_EQ(msvc_report.at("RSP-TOKENS"), std::to_string(expected_tokens.size()));
        NATPY_CHECK_EQ(msvc_report.at("RSP-FOURTH"), kAccentedText);
        NATPY_CHECK_EQ(msvc_report.at("RSP-LAST"), expected_tokens.back());
    }

    command[3] = "3";
    const ProcessResult failing = run_process(command);
    NATPY_CHECK_EQ(failing.exit_code, 3);
    const std::map<std::string, std::string> failing_report = parse_report(failing.output);
    const fs::path kept(failing_report.at("RSP-FILE"));
    NATPY_CHECK(fs::exists(kept));
    NATPY_CHECK(contains_text(failing.output, "response file preserved at " + failing_report.at("RSP-FILE")));
    NATPY_CHECK(contains_text(failing.output, "command failed (exit 3)"));
    std::error_code ec;
    fs::remove(kept, ec);
}

void test_windows_edges(const fs::path& work) {
    // Without a console or standard streams of its own.
    const ProcessResult detached = run_process(child_command("detached"));
    NATPY_CHECK_EQ(detached.output, std::string("DETACHED wrong=0\n"));

    // Bytes that are no UTF-8 are taken in the active code page, which is UTF-8 itself: each becomes U+FFFD.
    const ProcessResult odd = run_process(child_command("args", {"a\xE9z"}));
    NATPY_CHECK(parse_argument_frames(odd.output) == std::vector<std::string>{"a\xEF\xBF\xBDz"});

    // Only a removal: the child's environment is still the rest of natpy's.
    set_test_env("NATPY_TEST_SET", "kept");
    set_test_env("NATPY_TEST_UNSET", "removed");
    ProcessOptions removal;
    removal.unset_env = {"natpy_TEST_unset"};
    const std::map<std::string, std::string> report = parse_report(run_process(child_command("probe"), removal).output);
    NATPY_CHECK(report.at("SET") == "kept" && report.at("UNSET") == "<unset>" && report.at("ENV_DISORDER").empty());
    remove_test_env("NATPY_TEST_SET");
    remove_test_env("NATPY_TEST_UNSET");

    // PATH under another spelling is still PATH, and the program is found on it, however long its path is.
    const fs::path deep = work / std::string(100, 'd') / std::string(100, 'e');
    fs::create_directories(natpy::driver::extended_path(deep));
    std::error_code ec;
    const fs::path tool = work / "tools" / "natpy-found.exe";
    fs::create_directories(tool.parent_path());
    fs::copy_file(fs::path(g_self), tool, fs::copy_options::overwrite_existing, ec);
    NATPY_REQUIRE(!ec);
    ProcessOptions lookup;
    // The inherited PATH stays: the copy may need the toolchain's DLLs.
    const std::string directories = deep.string() + ";" + tool.parent_path().string() + ";" + env_or_marker("PATH");
    lookup.env = {{"Path", directories}, {"PATHS", "x"}};
    NATPY_CHECK_EQ(run_process({"natpy-found", kChildFlag, "exit", "6"}, lookup).exit_code, 6);

    const std::string path = env_or_marker("PATH");
    set_test_env("PATH", (work.string() + ";" + tool.parent_path().string()).c_str());
    using natpy::backend::executable_path_from_argv0;
    NATPY_CHECK_EQ(executable_path_from_argv0("natpy-found"), tool.lexically_normal().string());
    NATPY_CHECK_EQ(executable_path_from_argv0("natpy-found.exe"), tool.lexically_normal().string());
    NATPY_CHECK_EQ(executable_path_from_argv0("natpy-nowhere"), (fs::current_path() / "natpy-nowhere").string());
    set_test_env("PATH", path.c_str());

    // What cmd makes of a long command line is its own affair, but it may start an interactive shell, which reads its
    // standard input to the end: the one of this test may never end.
    const HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
    const HANDLE no_input =
        CreateFileA("NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
    NATPY_REQUIRE(no_input != INVALID_HANDLE_VALUE);
    SetStdHandle(STD_INPUT_HANDLE, no_input);
    const ProcessResult shell = run_process({"cmd", "/d", "/c", "echo " + std::string(29000, 'x')});
    SetStdHandle(STD_INPUT_HANDLE, input);
    CloseHandle(no_input);
    NATPY_CHECK(!contains_text(shell.output, ".rsp"));

    // A response file that cannot be written: the command line goes as it is, too long for Windows.
    std::vector<fs::path> taken;
    for (int i = 0; i < 64; ++i) {
        taken.push_back(fs::temp_directory_path() /
                        ("natpy_rsp_" + std::to_string(GetCurrentProcessId()) + "_" + std::to_string(i) + ".rsp"));
        fs::remove(taken.back());  // what a failed command left, of this process or of an earlier one with its id
        fs::create_directory(taken.back());
    }
    const ProcessResult refused = run_process(child_command("args", {std::string(40000, 'x')}));
    for (const fs::path& directory : taken) fs::remove(directory);
    NATPY_CHECK_EQ(refused.exit_code, 127);
    NATPY_CHECK(contains_text(refused.spawn_error, "(error 206)"));
}
#endif

}  // namespace

#if !defined(_WIN32)
// What only happens to a process short of descriptors or with an odd environment.
void test_posix_edges() {
    using natpy::backend::executable_path_from_argv0;
    const fs::path dir = fs::temp_directory_path() / ("natpy-process-edges-" + std::to_string(getpid()));
    fs::create_directories(dir / "bin" / "sh");  // a directory is no program
    std::ofstream(dir / "data") << "x";

    for (const std::string& name : {std::string(), std::string("A=B"), std::string("A\0B", 3)}) {
        ProcessOptions options;
        options.env = {{name, "x"}};
        NATPY_CHECK(contains_text(run_process({"/bin/sh", "-c", "true"}, options).spawn_error, "invalid environment"));
        options.env.clear();
        options.unset_env = {name};
        NATPY_CHECK(contains_text(run_process({"/bin/sh", "-c", "true"}, options).spawn_error, "invalid environment"));
    }
    ProcessOptions nul;
    nul.env = {{"A", std::string("x\0y", 3)}};
    NATPY_CHECK(contains_text(run_process({"/bin/sh"}, nul).spawn_error, "contains a NUL byte"));
    nul.env.clear();
    nul.cwd = std::string("/\0", 2);
    NATPY_CHECK(contains_text(run_process({"/bin/sh"}, nul).spawn_error, "working directory contains a NUL"));
    NATPY_CHECK(!run_process({""}).spawn_error.empty());

    // The program is looked for on the child's PATH: quoted and empty entries, directories and data files in the way.
    ProcessOptions path;
    path.env = {{"OTHER", "1"}, {"PATH", ":\"\":" + (dir / "bin").string() + ":\"/bin\""}};
    NATPY_CHECK_EQ(run_process({"sh", "-c", "exit 4"}, path).exit_code, 4);
    path.env = {{"PATH", dir.string()}};
    NATPY_CHECK(!run_process({"data"}, path).spawn_error.empty());
    // Without a PATH it is the system's own.
    ProcessOptions no_path;
    no_path.unset_env = {"OTHER", "PATH"};
    NATPY_CHECK_EQ(run_process({"sh", "-c", "exit 5"}, no_path).exit_code, 5);
    const std::string saved = std::getenv("PATH");
    unsetenv("PATH");
    NATPY_CHECK_EQ(run_process({"sh", "-c", "exit 6"}).exit_code, 6);
    NATPY_CHECK(executable_path_from_argv0("sh") == fs::weakly_canonical(fs::current_path() / "sh").string());
    setenv("PATH", ("/none:" + dir.string() + ":/bin").c_str(), 1);
    NATPY_CHECK_EQ(executable_path_from_argv0("sh"), fs::weakly_canonical("/bin/sh").string());
    setenv("PATH", saved.c_str(), 1);
    NATPY_CHECK_EQ(executable_path_from_argv0(""), std::string());
    NATPY_CHECK_EQ(executable_path_from_argv0("/bin/./sh"), fs::weakly_canonical("/bin/sh").string());
    if (geteuid() != 0) {
        // A path that cannot be resolved stays as it was given.
        fs::create_directories(dir / "closed" / "x");
        fs::permissions(dir / "closed", fs::perms::none);
        const std::string hidden = (dir / "closed" / "x" / "natpy").string();
        NATPY_CHECK_EQ(executable_path_from_argv0(hidden), hidden);
        fs::permissions(dir / "closed", fs::perms::owner_all);
    }

    ProcessOptions inherit;
    inherit.capture_output = false;
    // A killed child: the shell's exit code, and a word only where nothing else was said.
    NATPY_CHECK_EQ(run_process({"/bin/sh", "-c", "kill -9 $$"}, inherit).exit_code, 137);
    NATPY_CHECK_EQ(run_process({"/bin/sh", "-c", "echo said; kill -9 $$"}).output, std::string("said\n"));
    // A process that ignores SIGCHLD has nobody to wait for.
    signal(SIGCHLD, SIG_IGN);
    NATPY_CHECK(contains_text(run_process({"/bin/sh", "-c", "true"}).spawn_error, "cannot wait for"));
    signal(SIGCHLD, SIG_DFL);

    // Out of descriptors: for the pipe, and for its copies above the standard ones.
    rlimit limit{};
    getrlimit(RLIMIT_NOFILE, &limit);
    const int next = dup(0);
    close(next);
    for (const int room : {0, 1, 2, 3}) {
        rlimit tight = limit;
        tight.rlim_cur = static_cast<rlim_t>(next + room);
        setrlimit(RLIMIT_NOFILE, &tight);
        const natpy::backend::ProcessResult refused = run_process({"/bin/sh", "-c", "true"});
        setrlimit(RLIMIT_NOFILE, &limit);
        NATPY_CHECK(contains_text(refused.spawn_error, "cannot execute '/bin/sh'"));
    }
    NATPY_CHECK_EQ(run_process({"/bin/sh", "-c", "exit 7"}).exit_code, 7);
    fs::remove_all(dir);
}
#endif

// How an argument list becomes a Windows command line or a response file, on every host.
void test_windows_quoting() {
    using natpy::backend::windows_command_tokens;
    using Tokens = std::vector<std::string>;
    NATPY_CHECK((windows_command_tokens({"C:\\a b\\cl.exe", "", "/Fo\"x\"", "a\\", "*.c"}) ==
                 Tokens{"\"C:\\a b\\cl.exe\"", "\"\"", "\"/Fo\\\"x\\\"\"", "a\\", "\"*.c\""}));
    NATPY_CHECK_EQ(natpy::backend::quote_windows_argument("a b\\\\"), std::string("\"a b\\\\\\\\\""));
    // cmd.exe's payload keeps its own quotes, wrapped in the pair cmd strips.
    for (const Tokens& cmd : {Tokens{"C:\\Windows\\cmd.exe", "/s", "/c", "\"a b\" && set"},
                              Tokens{"cmd", "/d", "/S", "/K", "\"a b\" && set"}}) {
        NATPY_CHECK_EQ(windows_command_tokens(cmd).back(), std::string("\"\"a b\" && set\""));
    }
    for (const Tokens& other : {Tokens{"cmd", "/c", "a b"}, Tokens{"sh", "/s", "/c", "a b"}, Tokens{"cmd", "/x", "/c", "a b"},
                                Tokens{"cmd", "/s", "/x", "a b"}}) {
        NATPY_CHECK_EQ(windows_command_tokens(other).back(), std::string("\"a b\""));
    }
    NATPY_CHECK_EQ(natpy::backend::response_file_text({"clang++", "-DX=\"a\"", "C:\\x"}),
                   std::string("\"-DX=\\\"a\\\"\"\n\"C:/x\"\n"));
    NATPY_CHECK_EQ(natpy::backend::format_command_line({"a:B=1,@%^+", "it's", ""}), std::string("a:B=1,@%^+ 'it'\\''s' ''"));
}

int main(int argc, char** argv) {
#if defined(_WIN32)
    if (argc == 2 && argv[1][0] == '@') return response_file_child(argv[1] + 1);
#endif
    if (argc >= 3 && std::string(argv[1]) == kChildFlag) return child_main(argc, argv);

    g_self = natpy::backend::current_executable_path(argv[0]);

    // A directory of its own per run: the mingw and MSVC test legs can run at the same time on one machine.
    const fs::path work =
        fs::temp_directory_path() / ("natpy_backend_process_test_" + std::to_string(std::random_device{}()));
    std::error_code ec;
    fs::remove_all(work, ec);
    fs::create_directories(work, ec);
    NATPY_REQUIRE(!ec);

    test_command_line_and_paths(argv[0]);
    test_clang_and_gcc_argv_per_language();
    test_section_gc();
    test_clang_cl_argv();
    test_exit_codes_and_spawn_failures(work);
    test_environment_and_working_directory(work);
    test_capture_versus_inherit();
    test_empty_write();
    test_argument_round_trip();
    test_verbose_log();
    test_large_output();
    test_response_file_layout();
    test_failure_output_abbreviation();
    test_program_lookup_and_path_override(work);
    test_shell_environment_capture(work);
    test_executable_path_in_child(work);
#if defined(__linux__)
    test_deleted_executable(work);
#endif
    test_no_descriptor_leaks();
#if defined(_WIN32)
    test_utf8_code_page(work);
    test_handle_inheritance();
    test_response_file_spill(work);
    test_windows_edges(work);
#endif

    fs::remove_all(work, ec);
    test_windows_quoting();
#if !defined(_WIN32)
    test_posix_edges();
#endif
    return natpy::test::finish("backend_process_test");
}
