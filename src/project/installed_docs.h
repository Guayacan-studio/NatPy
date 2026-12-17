// installed_docs.h -- the docs and assets NatPy wheels install (wheel-distribution.md §7.1): finding the virtual
// environment natpy works with, reading `<venv>/lib/natpy/{docs,assets}/<dist>/`, and `natpy --list-docs`.
#pragma once

#include <functional>
#include <optional>
#include <string>
#include <vector>

#include "../cli/args.h"

namespace natpy::project {

/// What decides the virtual environment of a run (project-config.md §9).
struct EnvironmentQuery {
    std::string named;          // --venv or the project's `venv` key, absolute; "" = none
    std::string named_source;   // how `named` was given ("--venv", "the 'venv' key"), for the warning when it is missing
    std::string root;           // the project root (or the working directory): base of UV_PROJECT_ENVIRONMENT and .venv
    std::string self_exe;       // natpy's own executable: an environment it is installed in is the last candidate
};

/// `named`, UV_PROJECT_ENVIRONMENT, <root>/.venv, VIRTUAL_ENV, then the environment natpy is installed in: the first
/// that is a directory; "" when none is. A missing `named` is passed to `warn` before the others are tried.
std::string find_environment(const EnvironmentQuery& query, const std::function<void(const std::string&)>& warn);

/// One installed directory and its regular files, relative and `/`-separated, sorted. `dir` is "" when absent.
struct InstalledFiles {
    std::string dir;
    std::vector<std::string> files;
};

/// The `docs`/`assets` a payload wheel installed (`lib/natpy/{docs,assets}/<payload dist>/`).
struct InstalledPayload {
    std::string dist, target, flavor;   // target and flavor from the umbrella's marker
    InstalledFiles docs, assets;
};

/// One distribution's docs and assets: an umbrella with its payloads, natpy itself, or a directory no marker names.
struct InstalledDist {
    std::string dist;
    std::optional<std::string> version;   // from the marker (natpy: the running compiler's); nullopt without one
    InstalledFiles docs, assets;
    std::vector<InstalledPayload> payloads;
};

struct DocsListing {
    std::string venv;                     // "" when only natpy's own install prefix was read
    std::vector<InstalledDist> dists;     // natpy first, then by name; only those with at least one file
};

/// Reads the docs and assets of `venv` ("" = none) and natpy's own (`<venv>/lib/natpy/docs/natpy`, else
/// `<self_prefix>/lib/natpy/docs/natpy`).
DocsListing list_installed_docs(const std::string& venv, const std::string& self_prefix,
                                const std::string& compiler_version);

/// `--list-docs-json`: `{"schema_version":1,"venv":...,"distributions":[...]}` (cli.md §2).
std::string render_docs_json(const DocsListing& listing);

/// `--list-docs`: one line per distribution and payload with its directory, then one indented line per file.
std::string render_docs_text(const DocsListing& listing);

/// `natpy --list-docs` / `--list-docs-json`: exit 0 after listing, 2 for a usage error or when neither an
/// environment nor natpy's own docs exist.
int run_list_docs(const cli::ParsedArgs& args, const std::string& exe, const std::string& compiler_version);

}  // namespace natpy::project
