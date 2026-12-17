// project_mode.h -- project mode: `natpy` run from, or pointed at, a pyproject.toml builds that project's variants
// (docs/04-compiler-internals/project-config.md). One variant is lowered into one child `natpy` process per
// memory-model backend, run sequentially through a response file; a library's backends are then merged into one
// bundle, which `--emit wheel` packs into a payload wheel and `--emit umbrella-wheel` into the metadata-only
// umbrella wheel. `--list-variants` prints the project's build matrix as JSON for CI.
#pragma once

#include <optional>
#include <string>

#include "../cli/args.h"
#include "../cli/config.h"
#include "../driver/driver.h"

namespace natpy::project_mode {

/// Decides whether this invocation is a project-mode one. Project mode is selected by `--project <file|dir>`, by
/// any of `--list-variants`, `--variant` and `--emit wheel|umbrella-wheel`, or -- with no positional input and
/// without `--bundle-merge` -- by finding a `pyproject.toml` with a `[tool.natpy]` table at or above the current
/// directory (the first `pyproject.toml` found decides; one without `[tool.natpy]` leaves the run classic and a
/// note naming the file is written to stderr).
///
/// Returns the absolute path of the selected pyproject.toml when project mode is active and nullopt for a classic
/// run. A combination that cannot work (positional inputs, `--bundle-merge` together with project mode,
/// a wheel emit without a project, ...) sets `usage_error` to its message, without the `natpy: ` prefix, and
/// also returns nullopt: the caller reports it and exits with code 2. `usage_error` is empty otherwise.
std::optional<std::string> select_project(const cli::ParsedArgs& args, std::string& usage_error);

/// Runs project mode on `pyproject`: `--list-variants`, a variant build, or a wheel emit, as selected by `args`.
/// `config` is `cli::build_config(args)`; `self_exe` is `backend::current_executable_path`, the program the child
/// invocations run. `run` writes the `--list-variants` document to stdout itself, and reports each artifact it
/// produces itself too: as a `{"type":"artifact",...}` line on stdout with `--error-format json`, as
/// `natpy: wrote <path>` on stderr otherwise. The returned diagnostics (every configuration error has
/// `Stage::Config`) and exit code are for the caller to report the same way `driver::run`'s are.
driver::RunResult run(const std::string& pyproject, const cli::ParsedArgs& args, const cli::Config& config,
                      const std::string& self_exe);

}  // namespace natpy::project_mode
