// process.cpp -- see process.h. All platform-specific process code of natpy belongs here.
//
// run_process never involves a shell. POSIX resolves the program in the parent (honoring a PATH override of the
// child's environment) and execve()s it with an explicit environment, so the forked child only calls
// async-signal-safe functions on data prepared before the fork. Windows builds the command line (MSDN quoting rules)
// and the sorted UTF-16 environment block itself. run_process is called from the -j worker threads, so it keeps no
// state shared between calls other than the lock that makes pipe creation and fork one step on POSIX.

#include "process.h"
#include "../cli/terminal.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <mutex>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <crt_externs.h>
#include <mach-o/dyld.h>
#else
extern char** environ;
#endif
#endif

namespace natpy::backend {

namespace fs = std::filesystem;

namespace {

// ------------------------------------------------------------------------------------------------------------
// Shared helpers
// ------------------------------------------------------------------------------------------------------------

// A token made only of safe characters is echoed verbatim; anything else is wrapped in single quotes with embedded
// quotes escaped, so the printed line can be pasted into a POSIX shell.
std::string shell_quote_token(const std::string& token) {
    bool safe = !token.empty();
    for (char c : token) {
        const bool alnum = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
        if (!alnum && c != '_' && c != '-' && c != '.' && c != '/' && c != ':' && c != '+' && c != '=' &&
            c != ',' && c != '@' && c != '%' && c != '^') {
            safe = false;
            break;
        }
    }
    if (safe) return token;
    std::string quoted = "'";
    for (char c : token) {
        if (c == '\'') {
            quoted += "'\\''";
        } else {
            quoted += c;
        }
    }
    quoted += "'";
    return quoted;
}

// One insertion, so lines logged by concurrent compiles never interleave inside a line.
void log_command(bool verbose, const std::vector<std::string>& argv) {
    if (!verbose) return;
    std::cerr << (cli::decorate_log_line("running: " + format_command_line(argv), cli::terminal_style()) + "\n");
}

// A child that inherits natpy's stdout/stderr must not overtake output natpy has buffered but not yet written.
void flush_standard_streams() {
    std::cout.flush();
    std::cerr.flush();
    std::fflush(nullptr);
}

ProcessResult failed(std::string message) {
    ProcessResult result;
    result.exit_code = 127;
    result.spawn_error = std::move(message);
    return result;
}

bool contains_nul(const std::string& text) { return text.find('\0') != std::string::npos; }

// Names compare case-insensitively on Windows and exactly elsewhere (process.h).
bool environment_names_equal(const std::string& a, const std::string& b) {
#if defined(_WIN32)
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        const unsigned char x = static_cast<unsigned char>(a[i]);
        const unsigned char y = static_cast<unsigned char>(b[i]);
        const unsigned char lx = (x >= 'A' && x <= 'Z') ? static_cast<unsigned char>(x - 'A' + 'a') : x;
        const unsigned char ly = (y >= 'A' && y <= 'Z') ? static_cast<unsigned char>(y - 'A' + 'a') : y;
        if (lx != ly) return false;
    }
    return true;
#else
    return a == b;
#endif
}

// A reason when `options` cannot be turned into an environment, empty otherwise.
std::string environment_error(const ProcessOptions& options) {
    auto invalid_name = [](const std::string& name) {
        return name.empty() || name.find('=') != std::string::npos || contains_nul(name);
    };
    for (const auto& [name, value] : options.env) {
        if (invalid_name(name)) return "invalid environment variable name '" + name + "'";
        if (contains_nul(value)) return "the value of environment variable '" + name + "' contains a NUL byte";
    }
    for (const std::string& name : options.unset_env) {
        if (invalid_name(name)) return "invalid environment variable name '" + name + "'";
    }
    return {};
}

// The PATH the caller sets for the child (the last override wins); nullptr when the child inherits natpy's own.
const std::string* path_override(const ProcessOptions& options) {
    const std::string* found = nullptr;
    for (const auto& [name, value] : options.env) {
        if (environment_names_equal(name, "PATH")) found = &value;
    }
    return found;
}

bool has_directory_part(const std::string& program) {
#if defined(_WIN32)
    return program.find_first_of("/\\:") != std::string::npos;
#else
    return program.find('/') != std::string::npos;
#endif
}

#if defined(_WIN32)
constexpr char kPathListSeparator = ';';
#else
constexpr char kPathListSeparator = ':';
#endif

// The directories of a PATH-style list; empty entries are skipped.
std::vector<std::string> split_path_list(const std::string& list) {
    std::vector<std::string> directories;
    std::size_t start = 0;
    while (start <= list.size()) {
        std::size_t end = list.find(kPathListSeparator, start);
        if (end == std::string::npos) end = list.size();
        if (end > start) {
            std::string directory = list.substr(start, end - start);
            if (directory.size() >= 2 && directory.front() == '"' && directory.back() == '"') {
                directory = directory.substr(1, directory.size() - 2);
            }
            if (!directory.empty()) directories.push_back(std::move(directory));
        }
        start = end + 1;
    }
    return directories;
}

// ------------------------------------------------------------------------------------------------------------
// POSIX
// ------------------------------------------------------------------------------------------------------------
#if !defined(_WIN32)

char** current_environ() {
#if defined(__APPLE__)
    return *_NSGetEnviron();
#else
    return environ;
#endif
}

// Pipe creation and fork happen under one lock, so no fork+exec running on another worker thread can inherit the
// descriptors in the window between pipe() and FD_CLOEXEC.
std::mutex& spawn_mutex() {
    static std::mutex mutex;
    return mutex;
}

bool is_executable_file(const std::string& path) {
    struct stat info;
    return stat(path.c_str(), &info) == 0 && S_ISREG(info.st_mode) && access(path.c_str(), X_OK) == 0;
}

// `path` made absolute against natpy's working directory (not lexically normalized).
std::string absolute_path_string(const std::string& path) {
    std::error_code ec;
    const fs::path absolute = fs::absolute(fs::path(path), ec);
    return ec ? path : absolute.string();
}

// What execvp falls back to when PATH is unset.
std::string default_path_list() {
    const std::size_t size = confstr(_CS_PATH, nullptr, 0);
    if (size > 1) {
        std::string value(size, '\0');
        confstr(_CS_PATH, value.data(), size);
        value.resize(size - 1);
        return value;
    }
    return "/usr/bin:/bin";
}

// The PATH of the child: the caller's override, else natpy's own unless it is being removed.
std::string child_path_list(const ProcessOptions& options) {
    if (const std::string* overridden = path_override(options)) return *overridden;
    for (const std::string& name : options.unset_env) {
        if (name == "PATH") return default_path_list();
    }
    const char* inherited = std::getenv("PATH");
    return inherited != nullptr ? std::string(inherited) : default_path_list();
}

// The first executable regular file called `name` in `path_list`, as an absolute path; empty when there is none.
std::string find_executable(const std::string& name, const std::string& path_list) {
    for (const std::string& directory : split_path_list(path_list)) {
        const std::string candidate = directory + "/" + name;
        if (is_executable_file(candidate)) return absolute_path_string(candidate);
    }
    return {};
}

// The environment of the child as NAME=VALUE entries: natpy's own, minus `unset_env`, with `env` applied on top.
std::vector<std::string> child_environment(const ProcessOptions& options) {
    std::vector<std::string> entries;
    for (char** entry = current_environ(); entry != nullptr && *entry != nullptr; ++entry) {
        entries.emplace_back(*entry);
    }
    auto drop = [&entries](const std::string& name) {
        entries.erase(std::remove_if(entries.begin(), entries.end(),
                                     [&name](const std::string& entry) {
                                         return entry.size() > name.size() && entry[name.size()] == '=' &&
                                                entry.compare(0, name.size(), name) == 0;
                                     }),
                      entries.end());
    };
    for (const std::string& name : options.unset_env) drop(name);
    for (const auto& [name, value] : options.env) {
        drop(name);
        entries.push_back(name + "=" + value);
    }
    return entries;
}

void close_if_open(int& fd) {
    if (fd >= 0) {
        close(fd);
        fd = -1;
    }
}

// Both ends close-on-exec and above the standard descriptors, so redirecting the child's stdout/stderr onto the pipe
// can never clobber the pipe itself when natpy was started with a standard stream closed. `fds` is left at {-1, -1}
// on failure. Call with spawn_mutex held.
bool make_pipe(int fds[2], int& error) {
    int raw[2];
    if (pipe(raw) < 0) {
        error = errno;
        return false;
    }
    int moved[2] = {-1, -1};
    for (int i = 0; i < 2; ++i) {
        moved[i] = fcntl(raw[i], F_DUPFD_CLOEXEC, 3);
        if (moved[i] < 0) {
            error = errno;
            close_if_open(moved[0]);
            close(raw[0]);
            close(raw[1]);
            return false;
        }
    }
    close(raw[0]);
    close(raw[1]);
    fds[0] = moved[0];
    fds[1] = moved[1];
    return true;
}

enum class SpawnStage : unsigned char { Chdir = 1, Redirect = 2, Exec = 3 };

// Everything the forked child needs, prepared before the fork.
struct ChildPlan {
    const char* program = nullptr;
    char* const* argv = nullptr;
    char* const* envp = nullptr;
    const char* cwd = nullptr;  // nullptr = keep natpy's working directory
    int output_fd = -1;         // stdout and stderr go here; -1 = inherit natpy's
    int status_fd = -1;         // close-on-exec pipe: stays silent when the exec succeeds
};

constexpr std::size_t kStatusReportSize = 1 + sizeof(int);

// Child side of a failure: report the stage and errno to the parent and leave. Async-signal-safe.
[[noreturn]] void report_failure_and_exit(int status_fd, SpawnStage stage) {
    unsigned char report[kStatusReportSize];
    const unsigned int code = static_cast<unsigned int>(errno);
    report[0] = static_cast<unsigned char>(stage);
    for (std::size_t i = 0; i < sizeof(int); ++i) {
        report[1 + i] = static_cast<unsigned char>(code >> (8 * i));
    }
    const ssize_t ignored = write(status_fd, report, sizeof report);
    (void)ignored;
    _exit(127);
}

// Runs in the forked child; only async-signal-safe functions are called here.
[[noreturn]] void run_child(const ChildPlan& plan) {
    if (plan.cwd != nullptr && chdir(plan.cwd) != 0) report_failure_and_exit(plan.status_fd, SpawnStage::Chdir);
    if (plan.output_fd >= 0) {
        while (dup2(plan.output_fd, STDOUT_FILENO) < 0) {
            if (errno != EINTR) report_failure_and_exit(plan.status_fd, SpawnStage::Redirect);
        }
        while (dup2(plan.output_fd, STDERR_FILENO) < 0) {
            if (errno != EINTR) report_failure_and_exit(plan.status_fd, SpawnStage::Redirect);
        }
    }
    execve(plan.program, plan.argv, plan.envp);
    report_failure_and_exit(plan.status_fd, SpawnStage::Exec);
}

std::string describe_failure(const unsigned char report[kStatusReportSize], const std::vector<std::string>& argv,
                             const ProcessOptions& options) {
    unsigned int code = 0;
    for (std::size_t i = 0; i < sizeof(int); ++i) code |= static_cast<unsigned int>(report[1 + i]) << (8 * i);
    const std::string reason = std::generic_category().message(static_cast<int>(code));
    switch (static_cast<SpawnStage>(report[0])) {
        case SpawnStage::Chdir:
            return "cannot change to the working directory '" + options.cwd + "': " + reason;
        case SpawnStage::Redirect:
            return "cannot redirect the output of '" + argv[0] + "': " + reason;
        case SpawnStage::Exec:
            break;
    }
    return "cannot execute '" + argv[0] + "': " + reason;
}

// Reads `fd` to end of file (or an unrecoverable error) into `out`.
void read_to_end(int fd, std::string& out) {
    std::vector<char> buffer(65536);
    for (;;) {
        const ssize_t n = read(fd, buffer.data(), buffer.size());
        if (n < 0) {
            if (errno == EINTR) continue;
            return;
        }
        if (n == 0) return;
        out.append(buffer.data(), static_cast<std::size_t>(n));
    }
}

#endif  // !_WIN32

// Quotes one argument for a Windows command line per the MSDN rules for CommandLineToArgvW and the C runtime:
// backslashes are literal except in front of a double quote (each is doubled and the quote itself escaped) and in
// front of the closing quote (doubled). A token with nothing to protect is left bare, which is what lets `cmd /c`
// recognize its switches and its `>nul` / `&&` operators; `always` quotes it anyway (response files). The wildcard
// characters count as something to protect: a C runtime that expands wildcards leaves a quoted argument alone.
template <typename String>
String quote_argv_token(const String& token, bool always = false) {
    using Char = typename String::value_type;
    const bool needs_quotes = always || token.empty() ||
                              std::any_of(token.begin(), token.end(), [](Char c) {
                                  return c == static_cast<Char>(' ') || c == static_cast<Char>('\t') ||
                                         c == static_cast<Char>('\n') || c == static_cast<Char>('\v') ||
                                         c == static_cast<Char>('"') || c == static_cast<Char>('*') ||
                                         c == static_cast<Char>('?');
                              });
    if (!needs_quotes) return token;
    String out;
    out.push_back(static_cast<Char>('"'));
    std::size_t backslashes = 0;
    for (const Char c : token) {
        if (c == static_cast<Char>('\\')) {
            ++backslashes;
            continue;
        }
        if (c == static_cast<Char>('"')) {
            out.append(backslashes * 2 + 1, static_cast<Char>('\\'));
        } else {
            out.append(backslashes, static_cast<Char>('\\'));
        }
        out.push_back(c);
        backslashes = 0;
    }
    out.append(backslashes * 2, static_cast<Char>('\\'));
    out.push_back(static_cast<Char>('"'));
    return out;
}

// ASCII case-insensitive comparison with a lowercase literal.
bool equals_lowercase(const std::string& text, const char* lowercase) {
    const std::size_t length = std::strlen(lowercase);
    if (text.size() != length) return false;
    for (std::size_t i = 0; i < length; ++i) {
        if (std::tolower(static_cast<unsigned char>(text[i])) != lowercase[i]) return false;
    }
    return true;
}

// Response-file quoting for GNU-style tokenizers (clang++, gcc, ld, llvm-ar, ...): the token is wrapped in double
// quotes with embedded backslashes and quotes escaped.
std::string quote_argv_token_gnu(const std::string& token) {
    std::string out;
    out.push_back('"');
    for (char c : token) {
        if (c == '"' || c == '\\') out.push_back('\\');
        out.push_back(c);
    }
    out.push_back('"');
    return out;
}

// The MSVC-personality tools (cl, link, lib, and LLVM's lld-link, clang-cl, llvm-lib) read a response file with the
// command-line rules of quote_argv_token; every other tool natpy runs here is GNU-style. They are told apart by file
// name, with or without a directory and ".exe" (`--cxx cl` and `--ar lib` name them bare).
bool is_msvc_style_response_consumer(const std::string& argv0) {
    const std::size_t separator = argv0.find_last_of("/\\");
    std::string name = separator == std::string::npos ? argv0 : argv0.substr(separator + 1);
    if (name.size() > 4 && equals_lowercase(name.substr(name.size() - 4), ".exe")) name.resize(name.size() - 4);
    for (const char* tool : {"cl", "link", "lib", "lld-link", "clang-cl", "llvm-lib"}) {
        if (equals_lowercase(name, tool)) return true;
    }
    return false;
}

// llvm-mingw's clang++ reads backslashes in a quoted response-file token as neither literal nor standard GNU
// escapes (a lone one is dropped), and every Windows tool natpy runs accepts '/' as a path separator, so GNU-style
// tokens are written with forward slashes.
std::string to_forward_slashes(const std::string& token) {
    std::string out = token;
    std::replace(out.begin(), out.end(), '\\', '/');
    return out;
}

}  // namespace

// One quoted argument per line, except that an MSVC-style tool gets `/link` and every argument after it on a single
// line: cl applies `/link` only to the options on its own response-file line and warns D9002 for the rest.
std::string response_file_text(const std::vector<std::string>& argv) {
    const bool msvc_style = is_msvc_style_response_consumer(argv.empty() ? std::string() : argv[0]);
    std::string text;
    bool in_link_tail = false;
    for (std::size_t i = 1; i < argv.size(); ++i) {
        if (!msvc_style) {
            text += quote_argv_token_gnu(to_forward_slashes(argv[i])) + "\n";
            continue;
        }
        if (!in_link_tail && (equals_lowercase(argv[i], "/link") || equals_lowercase(argv[i], "-link"))) {
            in_link_tail = true;
            text += argv[i];
            continue;
        }
        if (in_link_tail) {
            text += " " + quote_argv_token(argv[i], true);
        } else {
            text += quote_argv_token(argv[i], true) + "\n";
        }
    }
    if (in_link_tail) text += "\n";
    return text;
}

namespace {

// Starts the report a failed captured command gets after the tool's own output (Windows run_process).
constexpr std::string_view kFailedCommandReport = "\n[natpy backend] command failed (exit ";

// `text` with its middle replaced by a "... N bytes omitted ..." line when it is longer than head + tail bytes.
std::string elide_middle(const std::string& text, std::size_t head, std::size_t tail) {
    if (text.size() <= head + tail) return text;
    const std::size_t omitted = text.size() - head - tail;
    return text.substr(0, head) + "\n... " + std::to_string(omitted) + " bytes omitted ...\n" +
           text.substr(text.size() - tail);
}

// ------------------------------------------------------------------------------------------------------------
// Windows
// ------------------------------------------------------------------------------------------------------------
#if defined(_WIN32)

// Narrow strings are UTF-8, natpy's convention. The manifest natpy's executables embed (src/natpy.rc) makes UTF-8 the
// active code page, so `main`'s argv and the narrow paths std::filesystem renders are UTF-8 too; a Windows that
// ignores it (before Windows 10 version 1903) leaves them in its ANSI code page, so text that is not valid UTF-8 is
// taken to be in the active code page.
std::wstring widen(const std::string& text) {
    if (text.empty()) return {};
    const int length = static_cast<int>(text.size());
    UINT code_page = CP_UTF8;
    DWORD flags = MB_ERR_INVALID_CHARS;
    int count = MultiByteToWideChar(code_page, flags, text.data(), length, nullptr, 0);
    if (count == 0) {
        code_page = CP_ACP;
        flags = 0;
        count = MultiByteToWideChar(code_page, flags, text.data(), length, nullptr, 0);
        if (count == 0) return {};
    }
    std::wstring wide(static_cast<std::size_t>(count), L'\0');
    MultiByteToWideChar(code_page, flags, text.data(), length, wide.data(), count);
    return wide;
}

std::string narrow_utf8(const std::wstring& text) {
    if (text.empty()) return {};
    const int length = static_cast<int>(text.size());
    const int count = WideCharToMultiByte(CP_UTF8, 0, text.data(), length, nullptr, 0, nullptr, nullptr);
    if (count == 0) return {};
    std::string narrow(static_cast<std::size_t>(count), '\0');
    WideCharToMultiByte(CP_UTF8, 0, text.data(), length, narrow.data(), count, nullptr, nullptr);
    return narrow;
}

// "<system message> (error N)" for a Win32 error code, the form spawn_error uses.
std::string system_error_text(DWORD code) {
    wchar_t* message = nullptr;
    const DWORD length = FormatMessageW(
        FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, code,
        0, reinterpret_cast<LPWSTR>(&message), 0, nullptr);
    std::string text;
    if (length > 0 && message != nullptr) text = narrow_utf8(std::wstring(message, length));
    if (message != nullptr) LocalFree(message);
    while (!text.empty() && (text.back() == '\r' || text.back() == '\n' || text.back() == ' ' || text.back() == '.')) {
        text.pop_back();
    }
    if (!text.empty()) text += " ";
    return text + "(error " + std::to_string(code) + ")";
}

// cmd.exe parses what follows `/s /c` (or `/k`) itself: the payload is the last argument, wrapped in one pair of
// quotes that cmd strips, with the payload's own quotes left as written because cmd does not unescape \". Returns the
// payload's index, or npos when `argv` is not such an invocation.
std::size_t cmd_payload_index(const std::vector<std::string>& argv) {
    if (argv.size() < 4) return std::string::npos;
    const std::size_t separator = argv[0].find_last_of("/\\");
    const std::string program = separator == std::string::npos ? argv[0] : argv[0].substr(separator + 1);
    if (!equals_lowercase(program, "cmd") && !equals_lowercase(program, "cmd.exe")) return std::string::npos;
    const std::size_t last = argv.size() - 1;
    const bool run_switch = equals_lowercase(argv[last - 1], "/c") || equals_lowercase(argv[last - 1], "/k");
    return run_switch && equals_lowercase(argv[last - 2], "/s") ? last : std::string::npos;
}

std::wstring build_command_line(const std::vector<std::string>& argv) {
    const std::size_t payload = cmd_payload_index(argv);
    std::wstring line;
    for (std::size_t i = 0; i < argv.size(); ++i) {
        if (i > 0) line.push_back(L' ');
        line += i == payload ? L'"' + widen(argv[i]) + L'"' : quote_argv_token(widen(argv[i]));
    }
    return line;
}

// CreateProcess caps lpCommandLine at 32767 UTF-16 code units; a link step with hundreds of object paths exceeds it.
// Beyond this many units the arguments after argv[0] go into a response file passed as `@file`, which every tool
// natpy runs on Windows accepts. The threshold leaves room under the hard limit.
constexpr std::size_t kMaxInlineCommandLine = 28000;

std::atomic<std::uint64_t> g_response_file_counter{0};

// Writes everything after argv[0] to a temporary response file laid out by response_file_text; returns its path, or
// an empty string on failure. GNU-style tools read the file as UTF-8. An MSVC-style tool reads a file without a byte
// order mark in its own ANSI code page, which cannot spell every argument, so it gets UTF-16LE after a byte order mark.
std::string write_response_file(const std::vector<std::string>& argv) {
    std::error_code ec;
    fs::path directory = fs::temp_directory_path(ec);
    if (ec) directory = fs::path(".");

    const std::uint64_t id = g_response_file_counter.fetch_add(1);
    const fs::path path =
        directory / ("natpy_rsp_" + std::to_string(::GetCurrentProcessId()) + "_" + std::to_string(id) + ".rsp");

    const bool msvc_style = is_msvc_style_response_consumer(argv[0]);
    const std::string text = response_file_text(argv);
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) return {};
    if (msvc_style) {
        const std::wstring wide = widen(text);
        out.write("\xFF\xFE", 2);
        out.write(reinterpret_cast<const char*>(wide.data()),
                  static_cast<std::streamsize>(wide.size() * sizeof(wchar_t)));
    } else {
        out << text;
    }
    if (!out.good()) return {};
    return path.string();
}

// Deletes a response file when the process is done with it, unless the failure report decided to keep it.
struct ResponseFileGuard {
    std::string path;
    ~ResponseFileGuard() {
        if (path.empty()) return;
        std::error_code ec;
        fs::remove(path, ec);
    }
};

// Owns a Win32 handle.
class OwnedHandle {
public:
    OwnedHandle() = default;
    explicit OwnedHandle(HANDLE handle) : handle_(handle) {}
    OwnedHandle(const OwnedHandle&) = delete;
    OwnedHandle& operator=(const OwnedHandle&) = delete;
    OwnedHandle(OwnedHandle&& other) noexcept : handle_(other.release()) {}
    OwnedHandle& operator=(OwnedHandle&& other) noexcept {
        if (this != &other) reset(other.release());
        return *this;
    }
    ~OwnedHandle() { reset(); }

    HANDLE release() {
        HANDLE handle = handle_;
        handle_ = nullptr;
        return handle;
    }

    HANDLE get() const { return handle_; }
    bool valid() const { return handle_ != nullptr && handle_ != INVALID_HANDLE_VALUE; }
    void reset(HANDLE handle = nullptr) {
        if (valid()) CloseHandle(handle_);
        handle_ = handle;
    }

private:
    HANDLE handle_ = nullptr;
};

// An inheritable duplicate of one of natpy's standard handles; invalid when natpy has none. The original handle is
// never touched, so no other thread observes a changed inheritance flag.
OwnedHandle inheritable_copy_of(HANDLE original) {
    if (original == nullptr || original == INVALID_HANDLE_VALUE) return OwnedHandle();
    HANDLE copy = nullptr;
    if (!DuplicateHandle(GetCurrentProcess(), original, GetCurrentProcess(), &copy, 0, TRUE, DUPLICATE_SAME_ACCESS)) {
        return OwnedHandle();
    }
    return OwnedHandle(copy);
}

// Restricts what the child inherits to an explicit list of handles (a plain bInheritHandles would also pass every
// inheritable handle natpy happens to hold, such as a file another worker thread has open).
class HandleListAttribute {
public:
    HandleListAttribute() = default;
    HandleListAttribute(const HandleListAttribute&) = delete;
    HandleListAttribute& operator=(const HandleListAttribute&) = delete;
    ~HandleListAttribute() {
        if (initialized_) DeleteProcThreadAttributeList(list());
    }

    // `handles` must be inheritable and distinct.
    bool init(std::vector<HANDLE> handles) {
        handles_ = std::move(handles);
        SIZE_T size = 0;
        InitializeProcThreadAttributeList(nullptr, 1, 0, &size);
        if (size == 0) return false;
        storage_.assign(size, 0);
        if (!InitializeProcThreadAttributeList(list(), 1, 0, &size)) return false;
        initialized_ = true;
        return UpdateProcThreadAttribute(list(), 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handles_.data(),
                                         handles_.size() * sizeof(HANDLE), nullptr, nullptr) != FALSE;
    }

    LPPROC_THREAD_ATTRIBUTE_LIST list() { return reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage_.data()); }

private:
    std::vector<unsigned char> storage_;
    std::vector<HANDLE> handles_;
    bool initialized_ = false;
};

// Sorted-environment support. The environment block must be sorted by name, case-insensitively in Unicode ordinal
// order (CreateProcess documentation).
struct EnvironmentEntry {
    std::wstring name;
    std::wstring text;  // NAME=VALUE
};

int compare_names(const std::wstring& a, const std::wstring& b) {
    const int order = CompareStringOrdinal(a.c_str(), static_cast<int>(a.size()), b.c_str(),
                                           static_cast<int>(b.size()), TRUE);
    if (order == CSTR_LESS_THAN) return -1;
    if (order == CSTR_GREATER_THAN) return 1;
    return 0;
}

// natpy's own environment, minus `unset_env`, with `env` applied on top, as a double-NUL-terminated UTF-16 block.
bool build_environment_block(const ProcessOptions& options, std::wstring& block, std::string& error) {
    std::vector<EnvironmentEntry> entries;
    wchar_t* raw = GetEnvironmentStringsW();
    if (raw == nullptr) {
        error = "cannot read the environment: " + system_error_text(GetLastError());
        return false;
    }
    for (const wchar_t* entry = raw; *entry != L'\0'; entry += std::wcslen(entry) + 1) {
        const std::wstring text(entry);
        // A name may itself begin with '=' (the per-drive working-directory entries such as "=C:=C:\dir").
        const std::size_t equals = text.find(L'=', text.front() == L'=' ? 1 : 0);
        if (equals == std::wstring::npos) continue;
        entries.push_back({text.substr(0, equals), text});
    }
    FreeEnvironmentStringsW(raw);

    auto drop = [&entries](const std::wstring& name) {
        entries.erase(std::remove_if(entries.begin(), entries.end(),
                                     [&name](const EnvironmentEntry& e) { return compare_names(e.name, name) == 0; }),
                      entries.end());
    };
    for (const std::string& name : options.unset_env) drop(widen(name));
    for (const auto& [name, value] : options.env) {
        const std::wstring wide_name = widen(name);
        drop(wide_name);
        entries.push_back({wide_name, wide_name + L"=" + widen(value)});
    }

    std::stable_sort(entries.begin(), entries.end(), [](const EnvironmentEntry& a, const EnvironmentEntry& b) {
        return compare_names(a.name, b.name) < 0;
    });
    block.clear();
    for (const EnvironmentEntry& entry : entries) {
        block += entry.text;
        block.push_back(L'\0');
    }
    block.push_back(L'\0');
    if (entries.empty()) block.push_back(L'\0');
    return true;
}

// The program named `name` (".exe" appended when it has no extension) in the semicolon-separated `path_list`.
std::wstring search_program(const std::wstring& name, const std::wstring& path_list) {
    std::wstring buffer(MAX_PATH, L'\0');
    for (;;) {
        wchar_t* file_part = nullptr;
        const DWORD length = SearchPathW(path_list.c_str(), name.c_str(), L".exe", static_cast<DWORD>(buffer.size()),
                                         buffer.data(), &file_part);
        if (length == 0) return {};
        if (length < buffer.size()) {
            buffer.resize(length);
            return buffer;
        }
        buffer.resize(static_cast<std::size_t>(length) + 1);
    }
}

#endif  // _WIN32

// ------------------------------------------------------------------------------------------------------------
// current_executable_path helpers
// ------------------------------------------------------------------------------------------------------------

// `path` as an absolute, symlink-free path where the platform can resolve it; the absolute form otherwise.
std::string resolved_path(const std::string& path) {
    std::error_code ec;
    const fs::path absolute = fs::absolute(fs::path(path), ec);
    if (ec) return path;
#if defined(_WIN32)
    // weakly_canonical would turn a mapped network drive into its UNC form, which cmd.exe cannot use as a working
    // directory; the lexically normalized absolute path is what the caller can pass on.
    return without_extended_prefix(absolute.lexically_normal().string());
#else
    const fs::path real = fs::weakly_canonical(absolute, ec);
    return (ec ? absolute : real).string();
#endif
}

// argv0 as the shell would have resolved it: a path with a directory part is made absolute, a bare name is searched
// on PATH, and a name found nowhere is taken relative to the working directory.
std::string executable_path_from_argv0(const std::string& argv0) {
    if (argv0.empty()) return {};
    if (has_directory_part(argv0)) return resolved_path(argv0);

    const char* path_env = std::getenv("PATH");
    if (path_env != nullptr) {
        for (const std::string& directory : split_path_list(path_env)) {
            const std::string candidate = directory + "/" + argv0;
            std::error_code ec;
#if defined(_WIN32)
            for (const std::string& with_extension : {candidate, candidate + ".exe"}) {
                if (fs::is_regular_file(fs::path(with_extension), ec)) return resolved_path(with_extension);
            }
#else
            if (is_executable_file(candidate)) return resolved_path(candidate);
#endif
        }
    }
    return resolved_path(argv0);
}

#if defined(_WIN32)

std::string executable_path_from_os() {
    std::wstring buffer(MAX_PATH, L'\0');
    for (;;) {
        const DWORD length = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
        if (length == 0) return {};
        if (length < buffer.size()) {
            buffer.resize(length);
            break;
        }
        // Truncated: grow until the path fits (the longest extended-length path is 32767 units).
        if (buffer.size() >= 65536) return {};
        buffer.resize(buffer.size() * 2);
    }
    try {
        // The narrow form std::filesystem itself would produce, so the result round-trips through fs::path.
        return without_extended_prefix(fs::path(buffer).string());
    } catch (const std::exception&) {
        return without_extended_prefix(narrow_utf8(buffer));
    }
}

#elif defined(__APPLE__)

std::string executable_path_from_os() {
    std::uint32_t size = 0;
    _NSGetExecutablePath(nullptr, &size);
    std::vector<char> buffer(size > 0 ? size : 1024);
    if (_NSGetExecutablePath(buffer.data(), &size) != 0) return {};
    char* real = realpath(buffer.data(), nullptr);
    std::string path = real != nullptr ? std::string(real) : std::string(buffer.data());
    std::free(real);
    return path;
}

#elif defined(__linux__)

std::string executable_path_from_os() {
    std::vector<char> buffer(4096);
    for (;;) {
        const ssize_t length = readlink("/proc/self/exe", buffer.data(), buffer.size());
        if (length < 0) return {};
        if (static_cast<std::size_t>(length) < buffer.size()) {
            std::string path(buffer.data(), static_cast<std::size_t>(length));
            // A deleted executable reads back as "<path> (deleted)", which names nothing.
            return access(path.c_str(), F_OK) == 0 ? path : std::string();
        }
        buffer.resize(buffer.size() * 2);
    }
}

#else

std::string executable_path_from_os() { return {}; }

#endif

}  // namespace

// ------------------------------------------------------------------------------------------------------------
// Public API
// ------------------------------------------------------------------------------------------------------------

std::string format_command_line(const std::vector<std::string>& argv) {
    std::string line;
    for (std::size_t i = 0; i < argv.size(); ++i) {
        if (i > 0) line += ' ';
        line += shell_quote_token(argv[i]);
    }
    return line;
}

std::string abbreviate_failure_output(const std::string& output, std::size_t max_bytes) {
    const std::size_t report = output.find(kFailedCommandReport);
    const std::string tool = report == std::string::npos ? output : output.substr(0, report);
    const std::string tail = report == std::string::npos ? std::string() : output.substr(report);
    // A compiler's first error leads its output and a linker's verdict ends it, so the tool keeps both ends; the
    // command line natpy appended keeps its program and its last arguments.
    const std::size_t report_budget = std::min(tail.size(), max_bytes / 4);
    const std::size_t tool_budget = max_bytes - report_budget;
    return elide_middle(tool, tool_budget / 2, tool_budget - tool_budget / 2) +
           elide_middle(tail, report_budget / 2, report_budget - report_budget / 2);
}

std::string without_extended_prefix(const std::string& path) {
    constexpr std::size_t kMaxPath = 260;
    constexpr std::string_view kExtendedUnc = "\\\\?\\UNC\\";
    constexpr std::string_view kExtended = "\\\\?\\";
    if (path.size() >= kMaxPath) return path;
    if (path.compare(0, kExtendedUnc.size(), kExtendedUnc) == 0) {
        return "\\\\" + path.substr(kExtendedUnc.size());
    }
    // Only `\\?\X:...`: another `\\?\` namespace (a volume GUID, a device) has no plain form.
    if (path.size() > kExtended.size() + 1 && path.compare(0, kExtended.size(), kExtended) == 0 &&
        path[kExtended.size() + 1] == ':') {
        return path.substr(kExtended.size());
    }
    return path;
}

std::string current_executable_path(const std::string& argv0) {
    std::string path = executable_path_from_os();
    if (!path.empty()) return path;
    return executable_path_from_argv0(argv0);
}

#if !defined(_WIN32)

ProcessResult run_process(const std::vector<std::string>& argv, const ProcessOptions& options) {
    log_command(options.verbose, argv);
    if (argv.empty() || argv[0].empty()) return failed("no program to run");
    for (const std::string& token : argv) {
        if (contains_nul(token)) return failed("an argument of '" + argv[0] + "' contains a NUL byte");
    }
    if (contains_nul(options.cwd)) return failed("the working directory contains a NUL byte");
    if (std::string problem = environment_error(options); !problem.empty()) return failed(std::move(problem));

    // The program is resolved here, not by the child: execve does no PATH search, and a relative path must mean
    // natpy's working directory even when the child changes into `options.cwd`.
    std::string program;
    if (has_directory_part(argv[0])) {
        program = absolute_path_string(argv[0]);
    } else {
        program = find_executable(argv[0], child_path_list(options));
        if (program.empty()) return failed("cannot execute '" + argv[0] + "': not found on PATH");
    }

    std::vector<char*> c_argv;
    c_argv.reserve(argv.size() + 1);
    for (const std::string& token : argv) c_argv.push_back(const_cast<char*>(token.c_str()));
    c_argv.push_back(nullptr);

    static char* const kEmptyEnvironment[] = {nullptr};
    std::vector<std::string> environment_storage;
    std::vector<char*> envp_storage;
    char* const* envp = current_environ() != nullptr ? current_environ() : kEmptyEnvironment;
    if (!options.env.empty() || !options.unset_env.empty()) {
        environment_storage = child_environment(options);
        for (std::string& entry : environment_storage) envp_storage.push_back(entry.data());
        envp_storage.push_back(nullptr);
        envp = envp_storage.data();
    }

    const bool capture = options.capture_output;
    if (!capture) flush_standard_streams();

    int output_pipe[2] = {-1, -1};  // child's stdout+stderr -> natpy
    int status_pipe[2] = {-1, -1};  // child -> natpy: why exec failed; closed by a successful exec
    pid_t pid = -1;
    const char* failed_step = nullptr;
    int setup_error = 0;
    {
        std::lock_guard<std::mutex> lock(spawn_mutex());
        if ((capture && !make_pipe(output_pipe, setup_error)) || !make_pipe(status_pipe, setup_error)) {
            failed_step = "pipe()";
        } else {
            ChildPlan plan;
            plan.program = program.c_str();
            plan.argv = c_argv.data();
            plan.envp = envp;
            plan.cwd = options.cwd.empty() ? nullptr : options.cwd.c_str();
            plan.output_fd = capture ? output_pipe[1] : -1;
            plan.status_fd = status_pipe[1];
            pid = fork();
            if (pid == 0) run_child(plan);
            if (pid < 0) {
                setup_error = errno;
                failed_step = "fork()";
            }
        }
    }
    if (failed_step != nullptr) {
        close_if_open(output_pipe[0]);
        close_if_open(output_pipe[1]);
        close_if_open(status_pipe[0]);
        close_if_open(status_pipe[1]);
        return failed("cannot start '" + argv[0] + "': " + failed_step + " failed: " +
                      std::generic_category().message(setup_error));
    }

    close_if_open(status_pipe[1]);
    close_if_open(output_pipe[1]);

    // The status pipe reports an exec/chdir failure and is closed by a successful exec; the child cannot block on the
    // output pipe before that, so reading it first cannot deadlock.
    unsigned char report[kStatusReportSize];
    std::size_t reported = 0;
    for (;;) {
        const ssize_t n = read(status_pipe[0], report + reported, sizeof report - reported);
        if (n > 0) {
            reported += static_cast<std::size_t>(n);
            if (reported == sizeof report) break;
            continue;
        }
        if (n < 0 && errno == EINTR) continue;
        break;
    }
    close_if_open(status_pipe[0]);

    ProcessResult result;
    if (capture) {
        read_to_end(output_pipe[0], result.output);
        close_if_open(output_pipe[0]);
    }

    int status = 0;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno == EINTR) continue;
        result.exit_code = 127;
        result.spawn_error = "cannot wait for '" + argv[0] + "': " + std::generic_category().message(errno);
        return result;
    }

    if (reported > 0) {
        result.exit_code = 127;
        result.spawn_error = describe_failure(report, argv, options);
        return result;
    }
    if (WIFEXITED(status)) {
        result.exit_code = WEXITSTATUS(status);
    } else if (WIFSIGNALED(status)) {
        // The shell convention. With no output at all, say what happened where the text will be read.
        result.exit_code = 128 + WTERMSIG(status);
        if (capture && result.output.empty()) {
            result.output = "natpy backend: child killed by signal " + std::to_string(WTERMSIG(status));
        }
    } else {
        result.exit_code = 127;
    }
    return result;
}

#else  // _WIN32

ProcessResult run_process(const std::vector<std::string>& argv, const ProcessOptions& options) {
    log_command(options.verbose, argv);
    if (argv.empty() || argv[0].empty()) return failed("no program to run");
    for (const std::string& token : argv) {
        if (contains_nul(token)) return failed("an argument of '" + argv[0] + "' contains a NUL byte");
    }
    if (contains_nul(options.cwd)) return failed("the working directory contains a NUL byte");
    if (std::string problem = environment_error(options); !problem.empty()) return failed(std::move(problem));

    const bool capture = options.capture_output;

    std::wstring environment_block;
    if (!options.env.empty() || !options.unset_env.empty()) {
        std::string error;
        if (!build_environment_block(options, environment_block, error)) return failed(std::move(error));
    }

    // CreateProcess looks a bare program name up on natpy's own PATH; when the caller overrides PATH for the child,
    // the program is looked up there instead, as on POSIX.
    std::wstring application;
    if (!has_directory_part(argv[0])) {
        if (const std::string* overridden = path_override(options)) {
            application = search_program(widen(argv[0]), widen(*overridden));
            if (application.empty()) return failed("cannot execute '" + argv[0] + "': not found on PATH");
        }
    }

    std::wstring command_line = build_command_line(argv);
    ResponseFileGuard response_file;
    const bool spillable = argv.size() > 1 && cmd_payload_index(argv) == std::string::npos;  // cmd reads no @file
    if (command_line.size() > kMaxInlineCommandLine && spillable) {
        // If the file cannot be written the long inline command line is passed anyway; CreateProcess then reports
        // the length error itself.
        std::string path = write_response_file(argv);
        if (!path.empty()) {
            response_file.path = path;
            command_line = quote_argv_token(widen(argv[0]), true) + L" @" + quote_argv_token(widen(path), true);
        }
    }

    const std::wstring working_directory = widen(options.cwd);

    OwnedHandle read_end;
    OwnedHandle child_stdin;
    OwnedHandle child_stdout;
    OwnedHandle child_stderr;
    std::vector<HANDLE> inherited;
    if (capture) {
        SECURITY_ATTRIBUTES inheritable;
        inheritable.nLength = sizeof(inheritable);
        inheritable.lpSecurityDescriptor = nullptr;
        inheritable.bInheritHandle = TRUE;
        HANDLE read_handle = nullptr;
        HANDLE write_handle = nullptr;
        if (!CreatePipe(&read_handle, &write_handle, &inheritable, 0)) {
            return failed("cannot create a pipe: " + system_error_text(GetLastError()));
        }
        read_end.reset(read_handle);
        child_stdout.reset(write_handle);
        SetHandleInformation(read_end.get(), HANDLE_FLAG_INHERIT, 0);
        child_stdin = inheritable_copy_of(GetStdHandle(STD_INPUT_HANDLE));
    } else {
        child_stdin = inheritable_copy_of(GetStdHandle(STD_INPUT_HANDLE));
        child_stdout = inheritable_copy_of(GetStdHandle(STD_OUTPUT_HANDLE));
        child_stderr = inheritable_copy_of(GetStdHandle(STD_ERROR_HANDLE));
    }
    // In capture mode stdout and stderr share one pipe end; the list must name each handle once.
    for (OwnedHandle* handle : {&child_stdin, &child_stdout, &child_stderr}) {
        if (handle->valid()) inherited.push_back(handle->get());
    }

    STARTUPINFOEXW startup;
    ZeroMemory(&startup, sizeof(startup));
    startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    startup.StartupInfo.hStdInput = child_stdin.valid() ? child_stdin.get() : nullptr;
    startup.StartupInfo.hStdOutput = child_stdout.valid() ? child_stdout.get() : nullptr;
    startup.StartupInfo.hStdError = capture ? startup.StartupInfo.hStdOutput
                                            : (child_stderr.valid() ? child_stderr.get() : nullptr);

    // Captured output must never open a console window. A child that inherits natpy's streams shares natpy's console
    // when it has one; without one it would otherwise get a window of its own.
    DWORD creation_flags = 0;
    if (!environment_block.empty()) creation_flags |= CREATE_UNICODE_ENVIRONMENT;
    if (capture || GetConsoleCP() == 0) creation_flags |= CREATE_NO_WINDOW;
    if (!capture) flush_standard_streams();

    PROCESS_INFORMATION process;
    ZeroMemory(&process, sizeof(process));
    DWORD create_error = 0;
    auto create = [&](bool restrict_inheritance) {
        HandleListAttribute handle_list;
        DWORD flags = creation_flags;
        if (restrict_inheritance && !inherited.empty() && handle_list.init(inherited)) {
            startup.StartupInfo.cb = sizeof(STARTUPINFOEXW);
            startup.lpAttributeList = handle_list.list();
            flags |= EXTENDED_STARTUPINFO_PRESENT;
        } else {
            startup.StartupInfo.cb = sizeof(STARTUPINFOW);
            startup.lpAttributeList = nullptr;
        }
        const BOOL ok = CreateProcessW(
            application.empty() ? nullptr : application.c_str(), command_line.data(), nullptr, nullptr, TRUE, flags,
            environment_block.empty() ? nullptr : static_cast<void*>(environment_block.data()),
            working_directory.empty() ? nullptr : working_directory.c_str(), &startup.StartupInfo, &process);
        create_error = ok ? 0 : GetLastError();
        return ok != FALSE;
    };
    bool started = create(true);
    if (!started && create_error == ERROR_INVALID_PARAMETER) started = create(false);
    if (!started) {
        std::string message = "cannot execute '" + argv[0] + "': " + system_error_text(create_error);
        if (create_error == ERROR_DIRECTORY && !options.cwd.empty()) {
            message += " (working directory '" + options.cwd + "')";
        }
        return failed(std::move(message));
    }
    OwnedHandle process_handle(process.hProcess);
    OwnedHandle thread_handle(process.hThread);
    // The child has its own copies of these now; closing ours is what lets the reader see end of file.
    child_stdin.reset();
    child_stdout.reset();
    child_stderr.reset();

    ProcessResult result;
    if (capture) {
        std::vector<char> buffer(65536);
        DWORD got = 0;
        while (ReadFile(read_end.get(), buffer.data(), static_cast<DWORD>(buffer.size()), &got, nullptr) && got > 0) {
            result.output.append(buffer.data(), static_cast<std::size_t>(got));
        }
        read_end.reset();
    }
    WaitForSingleObject(process_handle.get(), INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(process_handle.get(), &code);
    result.exit_code = static_cast<int>(code);

    // A failed captured command reports its complete command line along with the tool's output, because the output
    // alone rarely says which -L/-l values or response file the failure came from; a response file is kept for
    // replay in that case.
    if (capture && result.exit_code != 0) {
        result.output += std::string(kFailedCommandReport) + std::to_string(result.exit_code) +
                         "); full command:\n" + format_command_line(argv) + "\n";
        if (!response_file.path.empty()) {
            result.output += "[natpy backend] response file preserved at " + response_file.path + "\n";
            response_file.path.clear();
        }
    }
    return result;
}

#endif  // _WIN32

}  // namespace natpy::backend
