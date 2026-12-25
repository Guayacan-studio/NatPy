// process.h -- the one platform-abstracted process-spawning helper
// (docs/04-compiler-internals/project-layout.md §4's portability rule): every external command natpy runs -- the
// C++ compiler, the archiver, and project mode's child `natpy` invocations -- goes through `run_process`. All
// fork/exec/CreateProcess code lives in process.cpp; the rest of the compiler stays standard C++20.
#pragma once

#include <string>
#include <utility>
#include <vector>

namespace natpy::backend {

/// How to run one child process.
struct ProcessOptions {
    /// Log the full command line to stderr (`[natpy] running: <command line>`) before the spawn.
    bool verbose = false;

    /// true:  the child's stdout and stderr are merged into one pipe and returned in `ProcessResult::output`
    ///        (its stdin is inherited);
    /// false: the child inherits natpy's stdin, stdout and stderr, so its output interleaves with natpy's own and
    ///        `ProcessResult::output` stays empty. On Windows no console window is created in either mode.
    bool capture_output = true;

    /// Environment variables set (or replaced) in the child, on top of natpy's own environment. Names compare
    /// case-insensitively on Windows and case-sensitively elsewhere. natpy's own environment is never modified
    /// (changing the environment of a multithreaded process is unsafe).
    std::vector<std::pair<std::string, std::string>> env;

    /// Variables removed from the child's environment (applied before `env`).
    std::vector<std::string> unset_env;

    /// Working directory of the child; empty = natpy's current directory.
    std::string cwd;
};

/// Outcome of `run_process`.
struct ProcessResult {
    /// The child's exit status. A child killed by a signal reports 128 + the signal number (the shell
    /// convention); a child that could not be started reports 127.
    int exit_code = 0;

    /// Merged stdout+stderr when `ProcessOptions::capture_output` is set, empty otherwise.
    std::string output;

    /// Non-empty only when the process could not be started or waited for (executable not found, the pipe could
    /// not be created, ...); a human-readable reason. A child that ran and failed has an empty `spawn_error` and a
    /// non-zero `exit_code`.
    std::string spawn_error;
};

/// Runs `argv` (argv[0] is the program: a path, or a bare name searched on PATH) and waits for it to finish.
/// Arguments are passed through exactly as given: no shell is involved and none of them is re-split or expanded.
/// An argument list too long for the operating system is spilled into a response file transparently on Windows.
ProcessResult run_process(const std::vector<std::string>& argv, const ProcessOptions& options = {});

/// The absolute, real path of the running executable: `GetModuleFileNameW` on Windows,
/// `_NSGetExecutablePath` + `realpath` on macOS, `/proc/self/exe` on Linux, falling back to `argv0` (searched on
/// PATH when it has no directory part, otherwise made absolute) when the OS cannot say. A natpy launched through
/// PATH, a venv script directory or a symlink therefore reports where it really lives, which the install-prefix and
/// venv detection depend on. Empty only when nothing resolves.
std::string current_executable_path(const std::string& argv0);

/// `argv0` as the shell would have resolved it: a path with a directory part is made absolute, a bare name is searched on
/// PATH, and a name found nowhere is taken relative to the working directory. Empty for an empty one.
std::string executable_path_from_argv0(const std::string& argv0);

/// `path` without the Windows extended-length prefix when it only gets in the way: `\\?\C:\dir` becomes `C:\dir` and
/// `\\?\UNC\server\share\dir` becomes `\\server\share\dir`, provided the result is shorter than MAX_PATH (260), where
/// every API accepts the plain form. The Win32 API takes `..` literally in an extended-length path, so a path to
/// which `..` is appended later only works in the plain form. Any other path is returned unchanged. Pure string
/// handling, identical on every platform.
std::string without_extended_prefix(const std::string& path);

/// Renders `argv` as one shell-style line for logs and error messages (tokens made of safe characters verbatim, the
/// rest in single quotes). Display only: `run_process` never goes through a shell.
std::string format_command_line(const std::vector<std::string>& argv);

/// A failed tool's captured output cut to about `max_bytes` for a diagnostic: the middle of the tool's own output and of
/// the command report `run_process` appends after it are elided separately, so neither crowds the other out.
std::string abbreviate_failure_output(const std::string& output, std::size_t max_bytes);

/// `token` in double quotes, as CommandLineToArgvW and the C runtime read it: a backslash is literal except in front of a
/// double quote (each is doubled and the quote itself escaped) and in front of the closing quote (doubled).
std::string quote_windows_argument(const std::string& token);

/// The tokens of the Windows command line that passes `argv`, each quoted where it needs to be. Exposed for tests.
std::vector<std::string> windows_command_tokens(const std::vector<std::string>& argv);

/// The contents of the response file `run_process` writes for `argv` on Windows (before the UTF-16 conversion an
/// MSVC-style tool gets); exposed for tests.
std::string response_file_text(const std::vector<std::string>& argv);

}  // namespace natpy::backend
