// lock_check.h -- `natpy --check-lock`: whether the NatPy distributions locked in a `uv.lock` agree with each other
// and with the compiler (docs/04-compiler-internals/wheel-distribution.md section 7). The compiler, the stdlib and
// every NatPy library share one set of exact version pins (`natpy-stdlib==NV`); a lock that mixes versions is
// resolved without complaint by uv and fails later, at link time, with an error far from its cause.
//
// Pure over the file's text: no I/O, no process. The caller reads the file and renders the issues.
#pragma once

#include <string>
#include <string_view>
#include <vector>

namespace natpy::project {

/// One inconsistency in the lock.
struct LockIssue {
    int line = 0;          // 1-based line of the offending `version = "..."`, 0 when unknown
    std::string message;   // `natpy-stdlib-ios-arm64-os is 1.8.0 but the compiler is 1.10.0`
    bool operator==(const LockIssue&) const = default;
};

struct LockReport {
    /// Why the text is not a lock at all (invalid TOML, with the line and column of the parser's complaint); when set
    /// nothing else in the report means anything.
    std::string parse_error;
    int parse_error_line = 0;

    std::vector<LockIssue> issues;     // in file order
    std::vector<std::string> notes;    // what was not checked and why (a development compiler)
    int natpy_entries = 0;             // locked entries of natpy-compiler, natpy-stdlib and natpy-stdlib-* that were compared

    bool consistent() const { return parse_error.empty() && issues.empty(); }
};

/// Checks the `[[package]]` entries of `toml_text` (the lock named `file_label` in messages).
///
///   * Tier 1: `natpy-compiler`, `natpy-stdlib` and every `natpy-stdlib-*` entry must be at `reference_version`, the
///     compiler's own PEP 440 version (compared as PEP 440 versions, so 1.10 equals 1.10.0). Every entry is checked:
///     a package locked once per resolution fork appears several times. When the compiler is a development build
///     (version `0+...` or with a local segment, or no version at all) it is no reference: the entries are compared
///     with the locked `natpy-compiler` entry instead (the first one; else the first `natpy-stdlib*` entry) and a note says so.
///   * Tier 2: an umbrella `U` with `[package.optional-dependencies]` lists, in its extra `K`, the payload
///     distributions `U-K-<flavor>` or, for a `wheel-group`, `U-K[-<group>]`; each locked payload must be at the version of `U` (an entry with an explicit
///     `version` is compared by it). Pins of the umbrella itself are not in the lock, so nothing more is checked.
///
/// Everything else in the file is ignored: other packages, `version`/`revision`/`requires-python`, markers.
LockReport check_lock(std::string_view toml_text, std::string_view file_label, std::string_view reference_version);

}  // namespace natpy::project
