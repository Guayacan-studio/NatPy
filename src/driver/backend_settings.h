// backend_settings.h -- what every compile and link of a build carries, whichever file it builds: the toolchain and its
// object format, the compile flags of each language, and the include directories. A build (driver.cpp) and `--host-flags`
// (host_flags.cpp), which prints them for a C++ host's own build, derive them here.
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../cli/config.h"
#include "driver.h"
#include "install_layout.h"
#include "library_bundle.h"
#include "native_build.h"

namespace natpy::driver {

struct BackendSettings {
    backend::ResolvedToolchain toolchain;
    bool msvc_abi = false;
    ObjectFormat format = ObjectFormat::Elf;
    bool apple_embedded = false;  // shared libraries are frameworks (shared-libraries.md §3e)
    std::vector<std::string> memory_model_cxxflags;
    std::vector<std::string> memory_model_ldflags;
    ExportedCompileSettings exported;  // what the bundles, and a shared build's own linkage, add to every compile
    CompileFlags compile_flags;
    std::vector<std::string> include_dirs;
};

// `out_dir` is the directory of the build's emitted modules, empty for a host's own build, which emits none.
// `owns_runtime`: the build compiles `builtins`, the runtime's owner. nullopt, with the usage error in `result`, when a
// bundle's export names an environment variable that is not set.
std::optional<BackendSettings> backend_settings(const cli::Config& config,
                                                const std::vector<LoadedLibraryBundle>& bundles,
                                                const RuntimeIncludeDirs& runtime, const std::string& out_dir,
                                                bool owns_runtime, RunResult& result);

}  // namespace natpy::driver
