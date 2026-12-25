// build_environment.h -- the environment a variant's child natpy processes run in (project-config.md §5.4): what
// `vcvars` and `env-script` leave, then the `env` table on top. natpy's own environment is never touched.
#pragma once

#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "pyproject.h"

namespace natpy::project {

/// Variables set (or replaced) in a child process.
using EnvList = std::vector<std::pair<std::string, std::string>>;

struct BuildEnvironment {
    EnvList variables;
    std::string failed_key;   // the key whose script failed ("vcvars" or "env-script"); "" = success
    std::string error;        // why it did
    std::string warning;      // a `vcvars` that does not apply on this host
};

/// The host is an input so that the `cmd.exe` side can be tested anywhere. `vcvars` only applies on Windows.
BuildEnvironment build_environment(const ResolvedVariant& variant, const backend::ToolchainHost& host, bool verbose);

/// The `NAME=VALUE` lines of the output of `set` (Windows) or `env`, in order. Any other line is text a script printed.
EnvList parse_environment(const std::string& text, backend::HostPlatform host);

/// The command that runs `script_and_args` in the platform's shell and prints the environment it leaves. nullopt, with
/// `error` set, when a token cannot be written in it.
std::optional<std::vector<std::string>> capture_command(const std::vector<std::string>& script_and_args,
                                                        const backend::ToolchainHost& host, std::string& error);

}  // namespace natpy::project
