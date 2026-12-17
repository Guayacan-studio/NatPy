// driver.h -- orchestrates the pipeline stages over the discovered module
// set (see docs/04-compiler-internals/pipeline.md §6 "Orchestration").
// S0 (discovery) and S3 (import-graph assembly) are cheap, single-threaded
// barriers; S1/S2 (parse+outline), each S4 wave, S5 (body check), S6a/S6b
// (emission), and S7's per-translation-unit compiles each fan their
// independent per-module (or per-TU) work out across a -j-sized worker pool
// (thread_pool.h's parallel_for) and join before the next stage/wave --
// "stage-batched parallelism", not yet the fully fine-grained, cache-
// probing per-task scheduler pipeline.md §6/§7 describes long-term (that
// needs the persistent content-addressed cache, which does not exist yet --
// warm-rebuild task readiness is what makes the finer-grained design pay
// off). See driver.cpp's run() for where each stage's parallel_for call
// lives.
#pragma once

#include <string>
#include <vector>

#include "../cli/config.h"
#include "../diagnostics/diagnostic.h"

namespace natpy::driver {

/// Per-phase timing in milliseconds (wall-clock).
struct TimingInfo {
    double parse_ms = 0.0;     // S1: invoking CPython AST bridge
    double compile_ms = 0.0;   // S7: C++ compilation (.cpp -> .o)
    double link_ms = 0.0;      // S7: C++ linking (.o -> binary)
};

// Exit codes match docs/04-compiler-internals/cli.md §4:
//   0 = success, 1 = compilation error, 2 = usage error,
//   3 = backend error, 4 = internal compiler error.
struct RunResult {
    int exit_code = 0;
    std::vector<natpy::diagnostics::Diagnostic> diagnostics;
    TimingInfo timing;
};

// Runs the full S0-S7 pipeline (subject to the mode flags -- --check stops
// after S5, -c/--emit cpp after S6, see cli.md §3) for every module
// discovered under `config`.
RunResult run(const natpy::cli::Config& config,
              const std::string& executable_path = {});

// --host-flags / --host-flags-json (shared-libraries.md §3d): prints on stdout what a C++ host compiling against the
// bundles `config` selects needs -- its compile flags, its link arguments and, with shared linkage, the run-time files
// to place beside it -- without building anything.
RunResult run_host_flags(const natpy::cli::Config& config, const std::string& executable_path);

}  // namespace natpy::driver
