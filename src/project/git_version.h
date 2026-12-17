// git_version.h -- the library version taken from git (`--lib-version git`, `version-source = "git"`;
// docs/04-compiler-internals/project-config.md section 3.2): `git describe --tags --always --dirty` run in the
// project directory and mapped to PEP 440 by package::version_from_git_describe, the mapping natpy's own version and
// builder/wheel_support.py use.
#pragma once

#include <optional>
#include <string>

namespace natpy::project {

/// The PEP 440 version of the work tree in `dir`: the output of `git describe --tags --always --dirty` there, mapped
/// by package::version_from_git_describe (`v1.1-3-gabc1234-dirty` gives `1.1.post3+gabc1234.dirty`). `dir` is the
/// project root; git decides, as it always does, whether it sits inside a repository (a monorepo describes the whole
/// repository, a `-dirty` counts every tracked file of it). GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE are removed
/// from git's environment so an outer hook cannot redirect it, and git runs with GIT_OPTIONAL_LOCKS=0 and LC_ALL=C.
///
/// nullopt, with `error` set to the reason (a sentence without the `natpy: ` prefix), when git is not on PATH, `dir`
/// is not inside a repository (or git refuses it, as for dubious ownership) or the tag is not a PEP 440 version.
/// `warning` is set (and the version still returned) when no tag is reachable, which yields `0+g<hash>`. `verbose`
/// echoes the git command line.
std::optional<std::string> git_describe_version(const std::string& dir, bool verbose, std::string& error,
                                                std::string& warning);

}  // namespace natpy::project
