// host_flags.h -- `natpy --host-flags` (docs/04-compiler-internals/shared-libraries.md §3d): the compile flags, link
// flags and run-time files a C++ host's own build needs to use the libraries given.
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "../cli/config.h"
#include "backend_settings.h"
#include "driver.h"
#include "library_bundle.h"

namespace natpy::driver {

// Prints what a build with the bundles `config` selects would use, without building anything: its compile flags, its link
// arguments and, with shared linkage, the run-time files to place beside the host.
RunResult run_host_flags(const cli::Config& config, const std::string& executable_path);

struct HostFlags {
    std::vector<std::string> compile;
    std::vector<std::string> link;     // after the host's own objects
    std::vector<std::string> runtime;  // files to place beside the host
};

// The flags for `bundles` under `settings`; nullopt, with the error in `result`, when they cannot be linked or deployed
// together.
std::optional<HostFlags> host_flags(const cli::Config& config, const std::vector<LoadedLibraryBundle>& bundles,
                                    const BackendSettings& settings, RunResult& result);

// One argument of the human output, quoted for a POSIX shell, or for Windows' C runtime (backslashes are literal except
// before a quote), when it would split or expand it.
std::string posix_shell_argument(const std::string& argument);
std::string windows_shell_argument(const std::string& argument);

}  // namespace natpy::driver
