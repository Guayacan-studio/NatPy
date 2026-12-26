// pep.h -- the Python packaging standards natpy implements itself so wheels need no Python at build time:
// project and extra names (PEP 503 / PEP 685), versions (PEP 440), the dependency-specifier subset of PEP 508,
// and the mapping from `git describe` output to a PEP 440 version.
// Pure functions over strings; no I/O. See docs/04-compiler-internals/wheel-distribution.md.
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace natpy::package {

// ---------------------------------------------------------------------------------------------------------------
// Names
// ---------------------------------------------------------------------------------------------------------------

/// PEP 503 normalized name: lowercase, every run of `-`, `_` and `.` replaced by one `-`.
/// `normalize_name("My_Lib.Core") == "my-lib-core"`. The input is not validated.
std::string normalize_name(std::string_view name);

/// PEP 685 normalized extra name: identical to `normalize_name` (`windows-x86_64-msvc` -> `windows-x86-64-msvc`).
inline std::string normalize_extra(std::string_view extra) { return normalize_name(extra); }

/// PEP 508 name syntax: ASCII letters, digits, `-`, `_` and `.`, starting and ending with a letter or digit.
bool is_valid_project_name(std::string_view name);

/// The spelling of a distribution name inside wheel file names, `.dist-info` and `.data` directories:
/// `normalize_name(name)` with `-` replaced by `_`. `wheel_escape("my-lib.core") == "my_lib_core"`.
std::string wheel_escape(std::string_view name);

// ---------------------------------------------------------------------------------------------------------------
// Versions (PEP 440)
// ---------------------------------------------------------------------------------------------------------------

enum class PreReleaseKind { Alpha, Beta, ReleaseCandidate };

struct PreRelease {
    PreReleaseKind kind = PreReleaseKind::Alpha;
    std::uint64_t number = 0;
    bool operator==(const PreRelease&) const = default;
};

/// A parsed PEP 440 version `[N!]N(.N)*[{a|b|rc}N][.postN][.devN][+local]`.
struct Version {
    std::uint64_t epoch = 0;
    std::vector<std::uint64_t> release = {0};  // 1.2.3 -> {1, 2, 3}; never empty
    std::optional<PreRelease> pre;             // a1, b2, rc3
    std::optional<std::uint64_t> post;         // .post4
    std::optional<std::uint64_t> dev;          // .dev5
    std::vector<std::string> local;            // +ubuntu.1 -> {"ubuntu", "1"}; lowercase, separators normalized to '.'

    /// A version without a local segment: the only kind a package index accepts.
    bool is_public() const { return local.empty(); }

    bool operator==(const Version&) const = default;
};

/// Parses `text` as a PEP 440 version, accepting every spelling PEP 440 normalizes (`V1.0RC1`, `1.0-alpha.2`,
/// `1.0.post`, `1.0-1`, ...). Returns nullopt, and describes why in `*error` when given, for anything else.
std::optional<Version> parse_version(std::string_view text, std::string* error = nullptr);

/// The canonical spelling: `to_string(*parse_version("V1.0.0-RC1")) == "1.0.0rc1"`.
std::string to_string(const Version& version);

/// PEP 440 ordering: negative, zero or positive as `a` sorts before, equal to or after `b` (trailing zero release
/// components are insignificant; dev < pre < final < post; a local segment sorts after the public version).
int compare_versions(const Version& a, const Version& b);

inline bool operator<(const Version& a, const Version& b) { return compare_versions(a, b) < 0; }

/// Maps the output of `git describe --tags [--dirty]` (or the `NATPY_VERSION` natpy is stamped with) to a PEP 440
/// version string. Rules, in order:
///   - a trailing `-dirty` is stripped and adds the local segment `dirty`;
///   - `<tag>-<N>-g<hash>` splits into tag, commit count N and abbreviated hash; the tag loses a leading `v`/`V`
///     and must be a PEP 440 version (otherwise nullopt) which is canonicalized;
///   - N == 0 (or no count) leaves the tag; N > 0 on a tag without a post/dev segment gives `<tag>.post<N>+g<hash>`,
///     and on a tag that has one gives `<tag>+d<N>.g<hash>`;
///   - `unknown` (no git metadata at build time) gives `0+unknown`; a bare abbreviated hash (7 to 40 lowercase
///     hexadecimal digits, tested before the tag rules so an all-digit hash is never read as a version number)
///     gives `0+g<hash>`.
/// Examples: `v1.1` -> `1.1`; `v1.1-dirty` -> `1.1+dirty`; `v1.1-88-geb61997` -> `1.1.post88+geb61997`;
/// `v1.1-88-geb61997-dirty` -> `1.1.post88+geb61997.dirty`; `v1.2.0rc1-3-gabc1234` -> `1.2.0rc1.post3+gabc1234`;
/// `v1.2.0.post1-2-gabc1234` -> `1.2.0.post1+d2.gabc1234`; `V1.0.0-RC1` -> `1.0.0rc1`.
/// builder/wheel_support.py implements the same mapping; both are tested against
/// tests/unit/data/pep440_git_describe_vectors.txt.
std::optional<std::string> version_from_git_describe(std::string_view describe, std::string* error = nullptr);

/// The release gate (`--require-tag`): whether `version` -- a library's resolved version, whatever its source -- is
/// exactly the release that `tag` names. nullopt when it is; otherwise the message, which names both strings:
/// `version '1.1.post88+geb61997' is not the release 'v1.1': 88 commits past the tag, dirty working tree`.
/// The tag is mapped through `version_from_git_describe` and must itself be a release (a public version without
/// a `.post` segment, so a tag whose mapping carries a describe suffix, a local segment or `dirty` is refused);
/// `version` must be public and PEP 440-equal to it (`1.1.0` equals `v1.1`). A `version` that is not PEP 440 at all
/// is a mismatch as well. The tag is whatever the caller was given: an empty one never reaches this function (the
/// option refuses it), and an unparsable one is a mismatch too.
std::optional<std::string> release_tag_mismatch(std::string_view version, std::string_view tag);

// ---------------------------------------------------------------------------------------------------------------
// Requirements (PEP 508 subset)
// ---------------------------------------------------------------------------------------------------------------

/// A dependency specifier `name[extra1,extra2]<specifier>; <marker>`. URL requirements (`name @ url`) are not
/// supported. The specifier and the marker are kept as text, whitespace-trimmed; the marker is not evaluated.
struct Requirement {
    std::string name;                 // as written; compare through normalize_name
    std::vector<std::string> extras;  // as written, in order
    std::string specifier;            // `>=2,<3`, `==1.2.0`, ... without parentheses; empty = any version
    std::string marker;               // `sys_platform == "win32"`; empty = unconditional
    bool operator==(const Requirement&) const = default;
};

/// `>=2,<3` (whitespace removed) from `>= 2, < 3`; nullopt when a comma-separated clause is not `<operator><version>`.
std::optional<std::string> normalize_specifier(std::string_view text);

/// Parses one requirement line. Returns nullopt, and describes why in `*error` when given, for a malformed line
/// or a URL requirement.
std::optional<Requirement> parse_requirement(std::string_view text, std::string* error = nullptr);

/// The canonical text: `name[e1,e2]<specifier>` then, when there is a marker, `; <marker>`. No space before the
/// specifier: `otherlib[ps5]>=2; extra == "ps5"`.
std::string format_requirement(const Requirement& requirement);

/// `requirement` with `extra` added to its extras (nothing is added when it already lists it, compared through
/// normalize_extra).
Requirement add_extra(Requirement requirement, std::string_view extra);

/// `requirement` with its marker ANDed with `extra == "<extra>"`: `(<marker>) and extra == "<extra>"`, or just
/// `extra == "<extra>"` when the requirement had no marker.
Requirement marker_and_extra(Requirement requirement, std::string_view extra);

}  // namespace natpy::package
