// backend_build.h -- S7 (docs/04-compiler-internals/pipeline.md "S7 -- Backend / linking"): compiling the emitted C++
// and the extra native sources, and linking them into the program, the shared library or the library bundle.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "../cli/config.h"
#include "../discovery/module_map.h"
#include "../frontend/outline.h"
#include "../graph/import_graph.h"
#include "../sema/interface.h"
#include "driver.h"
#include "file_groups.h"
#include "incremental.h"
#include "library_bundle.h"

namespace natpy::driver {

// What the earlier stages hand to S7.
struct BackendInputs {
    const cli::Config& config;
    const std::string& executable_path;
    const std::string& install_prefix;
    const std::string& out_dir;
    std::size_t jobs;
    const BuildBundles& bundles;
    const std::map<std::string, discovery::ModuleEntry>& modules;
    const std::map<std::string, frontend::ModuleOutline>& outlines;
    const graph::ImportGraph& import_graph;
    const std::map<std::string, sema::ResolvedInterface>& interfaces;
    const std::vector<std::string>& emitted_modules;  // their .h/.cpp are in out_dir
    const FileGroupMembers& file_groups;
    bool incremental;                              // reuse what `previous` records, and record this build in `next`
    const incremental::BuildState& previous;
    incremental::BuildState& next;
    std::vector<std::string>& written_files;       // every output of the build, for the next --clean
};

// Diagnostics, exit code and timing go to `result`; true when the build succeeded and its state may be recorded.
bool build_backend(const BackendInputs& inputs, RunResult& result);

}  // namespace natpy::driver
