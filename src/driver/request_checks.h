// request_checks.h -- the refusals natpy can give from the command line alone, before any pipeline stage runs, so that a
// mistake costs no compile (docs/04-compiler-internals/cli.md §4: exit code 2), and the entry function a build needs.
#pragma once

#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../cli/config.h"
#include "../diagnostics/diagnostic.h"
#include "../sema/interface.h"

namespace natpy::driver {

// Every usage error of `config`, and the warnings about what a library exports. A run that stops before the backend
// (--check, -c) reads no native input and needs no toolchain, so only what the command line states is checked then.
diagnostics::DiagnosticSink check_request(const cli::Config& config);

// Why the Windows toolchain `toolchain` ("mingw", "msvc" or "clang-cl") cannot build with one of `sanitizers`, or empty.
std::string sanitizer_refusal(const std::string& toolchain, const std::vector<std::string>& sanitizers);

// Why clang-cl.exe cannot be the --cxx of `--windows-toolchain clang-cl`, or empty.
std::string clang_cl_driver_refusal(const std::string& cxx);

// The entry function of a build (modules.md §6): a program's, or a shared library's when it is given --main.
struct EntryPoint {
    std::string module;   // empty: the build has no entry function
    std::string refusal;  // a usage error, or empty
    std::string warning;
};
EntryPoint find_entry_point(const cli::Config& config, const std::set<std::string>& input_modules,
                            const std::map<std::string, sema::ResolvedInterface>& interfaces);

}  // namespace natpy::driver
