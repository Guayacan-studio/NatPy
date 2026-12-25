// build_environment.cpp -- see build_environment.h.

#include "build_environment.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <string_view>

#include "../backend/process.h"
#include "files.h"

namespace natpy::project {

namespace fs = std::filesystem;

namespace {

bool is_space(char c) { return std::isspace(static_cast<unsigned char>(c)) != 0; }

// Environment variable names compare case-insensitively on Windows.
void set_variable(EnvList& env, const std::string& name, const std::string& value, bool windows) {
    const auto same = [&](char a, char b) {
        return a == b || (windows && std::tolower(static_cast<unsigned char>(a)) == std::tolower(static_cast<unsigned char>(b)));
    };
    const auto known = std::find_if(env.begin(), env.end(), [&](const auto& entry) {
        return std::equal(entry.first.begin(), entry.first.end(), name.begin(), name.end(), same);
    });
    if (known != env.end()) {
        known->second = value;
    } else {
        env.emplace_back(name, value);
    }
}

// Windows allows nearly anything in a name; what `set` prints starts a line with one that holds no space, quote or
// control character ("=C:" is cmd's per-drive working directory). A POSIX shell exports identifiers only.
bool plausible_variable_name(std::string_view name, bool windows) {
    if (windows) {
        return name.front() != '=' && std::none_of(name.begin(), name.end(), [](char c) {
            return is_space(c) || static_cast<unsigned char>(c) < 0x20 || c == '"';
        });
    }
    return std::isdigit(static_cast<unsigned char>(name.front())) == 0 && std::all_of(name.begin(), name.end(), [](char c) {
        return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_';
    });
}

// Runs `script_and_args` with `base` applied and returns the variables it leaves that differ from natpy's own
// environment (the script's changes, plus whatever `base` already set). Sets `error` when it cannot run, exits non-zero
// or prints no environment.
EnvList run_script(const std::vector<std::string>& script_and_args, const EnvList& base, const std::string& cwd,
                   const backend::ToolchainHost& host, bool verbose, std::string& error) {
    const std::optional<std::vector<std::string>> argv = capture_command(script_and_args, host, error);
    if (!argv.has_value()) return {};
    backend::ProcessOptions options;
    options.verbose = verbose;
    options.env = base;
    options.cwd = cwd;
    const backend::ProcessResult ran = backend::run_process(*argv, options);
    const std::string script = "'" + script_and_args.front() + "'";
    if (!ran.spawn_error.empty()) {
        error = "cannot run " + script + ": " + ran.spawn_error;
        return {};
    }
    if (ran.exit_code != 0) {
        // run_process appends a "command failed; full command" trailer to the output of a failed captured command.
        std::string output = ran.output.substr(0, ran.output.find("\n[natpy backend] command failed"));
        output.erase(std::find_if_not(output.rbegin(), output.rend(), is_space).base(), output.end());
        if (output.size() > 1500) output = "..." + output.substr(output.size() - 1500);
        error = script + " exited with code " + std::to_string(ran.exit_code) + (output.empty() ? "" : ":\n" + output);
        return {};
    }
    const EnvList captured = parse_environment(ran.output, host.platform);
    if (captured.empty()) error = script + " printed no environment (expected the NAME=VALUE lines of `set`)";
    EnvList changed;
    for (const auto& [name, value] : captured) {
        if (host.env(name.c_str()) != value) changed.emplace_back(name, value);
    }
    return changed;
}

// `vcvarsall.bat` of the newest Visual Studio with the C++ x86/x64 tools; "" with `error` set when there is none.
std::string find_vcvarsall(const backend::ToolchainHost& host, bool verbose, std::string& error) {
    const std::string installation =
        backend::ask_vswhere(host, "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "installationPath", verbose);
    if (installation.empty()) {
        error = "vswhere found no Visual Studio installation with the C++ x86/x64 tools";
        return {};
    }
    const fs::path script = fs::path(installation) / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat";
    if (!file_exists(script)) {
        error = "the Visual Studio installation '" + installation + "' has no VC\\Auxiliary\\Build\\vcvarsall.bat";
        return {};
    }
    return script.string();
}

}  // namespace

EnvList parse_environment(const std::string& text, backend::HostPlatform host) {
    EnvList vars;
    std::istringstream lines(text);
    for (std::string line; std::getline(lines, line);) {
        if (line.ends_with('\r')) line.pop_back();
        const std::size_t equals = line.find('=', 1);
        if (equals == std::string::npos) continue;
        std::string name = line.substr(0, equals);
        if (!plausible_variable_name(name, host == backend::HostPlatform::Windows)) continue;
        vars.emplace_back(std::move(name), line.substr(equals + 1));
    }
    return vars;
}

std::optional<std::vector<std::string>> capture_command(const std::vector<std::string>& script_and_args,
                                                        const backend::ToolchainHost& host, std::string& error) {
    if (host.platform != backend::HostPlatform::Windows) {
        // The arguments are the shell's positional parameters, which the sourced script sees as $1..$n in dash and in
        // bash alike: a POSIX `.` takes the script as its only operand (dash drops any other), so they cannot ride on
        // the `.` itself, and passing them as separate argv entries needs no quoting.
        std::vector<std::string> argv{"sh", "-c", "script=$1; shift; . \"$script\" >/dev/null && env", "natpy-env"};
        argv.insert(argv.end(), script_and_args.begin(), script_and_args.end());
        return argv;
    }
    // chcp first, so that the text of `set` is UTF-8 whatever the system's OEM code page is.
    std::string payload = "chcp 65001 >nul & call";
    for (const std::string& token : script_and_args) {
        if (token.find('"') != std::string::npos) {
            error = "'" + token + "' contains a double quote, which cmd.exe cannot be given here";
            return std::nullopt;
        }
        // Quoted when it holds a character cmd would act on.
        const bool plain = !token.empty() && token.find_first_of(" \t&|<>^()%!,;=") == std::string::npos;
        payload += plain ? " " + token : " \"" + token + "\"";
    }
    return std::vector<std::string>{host.env("COMSPEC").value_or("cmd"), "/d", "/s", "/c", payload + " >nul && set"};
}

BuildEnvironment build_environment(const ResolvedVariant& variant, const backend::ToolchainHost& host, bool verbose) {
    const bool windows = host.platform == backend::HostPlatform::Windows;
    BuildEnvironment result;
    if (!windows && !variant.vcvars.empty()) {
        result.warning = "'vcvars' only applies on Windows (Visual Studio's vcvarsall.bat); it is ignored here";
    }
    const auto import = [&](const std::string& key, const std::vector<std::string>& script_and_args) {
        for (const auto& [name, value] :
             run_script(script_and_args, result.variables, variant.work_dir, host, verbose, result.error)) {
            set_variable(result.variables, name, value, windows);
        }
        if (!result.error.empty()) result.failed_key = key;
        return result.error.empty();
    };
    if (windows && !variant.vcvars.empty()) {
        const std::string script = find_vcvarsall(host, verbose, result.error);
        if (script.empty() || !import("vcvars", {script, variant.vcvars})) {
            result.failed_key = "vcvars";
            return result;
        }
    }
    if (!variant.env_script.empty() && !import("env-script", variant.env_script)) return result;
    for (const auto& [name, value] : variant.env) set_variable(result.variables, name, value, windows);
    return result;
}

}  // namespace natpy::project
