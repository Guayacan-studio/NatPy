// deployment.h -- the files a build places beside its output so the program finds them at run time
// (docs/04-compiler-internals/shared-libraries.md, "Deployment"), and the framework an iOS-family shared library is.
#pragma once

#include <optional>
#include <set>
#include <string>
#include <vector>

#include "library_bundle.h"

namespace natpy::driver {

// A framework's CFBundleIdentifier: --lib-bundle-id, else org.natpy.<lib>.
std::string framework_bundle_id(const cli::Config& config);

// A framework's CFBundleVersion: `version` when it is what Apple accepts -- one to three dot-separated numbers -- else
// 1.0.
std::string framework_version(const std::string& version);

// Whether two file names name one file in a directory: compared without case, as Windows and macOS's default file
// systems do (the strictest of the targets a bundle or a deployment may land on).
bool same_file_name(const std::string& a, const std::string& b);

// The --runtime-file files and the run-time and debug files of every shared library the build links, each to be placed
// beside its output. nullopt, with the reason in `error`, when two of them share a name.
std::optional<std::vector<DeployedFile>> runtime_deployment(const std::vector<LoadedLibraryBundle>& bundles,
                                                            const std::optional<std::set<std::string>>& linked,
                                                            const std::vector<std::string>& runtime_files,
                                                            std::string& error);

// Places the files of `plan` next to the linked `output`, so it loads them from its own directory; Windows has no other
// way to find them. An iOS-family program finds its frameworks in Frameworks/ beside it instead (`into_frameworks`,
// §3e). A file already there with the same content is left untouched. A file this build copied, or an earlier build of it
// (`previously_written`, its recorded files) placed, joins `written`, so --clean removes it; one another build placed
// stays that build's. Returns why it failed, or empty.
std::string deploy_files(const std::vector<DeployedFile>& plan, const std::string& output, bool into_frameworks,
                         const std::vector<std::string>& previously_written, std::vector<std::string>& written);

// The files a shared library's link writes beside the library itself in `dir` -- its import library, MSVC's program
// database and export file -- that exist, for --clean.
std::vector<std::string> shared_library_side_files(const std::string& dir, const SharedLibraryNames& names);

}  // namespace natpy::driver
