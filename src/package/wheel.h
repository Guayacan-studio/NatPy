// wheel.h -- writes the wheels natpy itself produces: a library's per-(target, flavor) payload wheels and its
// metadata-only umbrella wheel (docs/04-compiler-internals/wheel-distribution.md). Both are `py3-none-any`
// wheels; the compiler's own platform wheel is assembled by builder/wheel_support.py.
//
// A wheel is a deterministic ZIP (zip_writer.h): payload entries sorted by path, then the `.dist-info` files
// (METADATA, WHEEL, extra files, RECORD last), so identical inputs always give identical bytes.
#pragma once

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "pep.h"

namespace natpy::package {

/// An `Author`/`Maintainer` entry of `[project]`: either part may be empty.
struct Person {
    std::string name;
    std::string email;
};

/// The Core Metadata 2.4 fields natpy writes, in the order `render_metadata` emits them.
struct CoreMetadata {
    std::string name;      // `Name:`, as the distribution is named (wheel directories use wheel_escape(name))
    std::string version;   // `Version:`, canonical PEP 440
    std::string summary;   // `Summary:`, one line
    std::vector<std::string> keywords;       // `Keywords:`, joined with commas
    std::vector<Person> authors;             // `Author:` (names) / `Author-email:` (`Name <email>`, joined with commas)
    std::vector<Person> maintainers;         // `Maintainer:` / `Maintainer-email:`
    std::string license_expression;          // `License-Expression:` (an SPDX expression)
    std::string license;                     // `License:` free text; written only when license_expression is empty
    std::vector<std::string> license_files;  // `License-File:`; the files live under `<dist-info>/licenses/`
    std::vector<std::string> classifiers;    // `Classifier:`
    std::vector<std::pair<std::string, std::string>> project_urls;  // `Project-URL: <label>, <url>`

    /// Dependencies that apply unconditionally (`Requires-Dist:`), in the order given.
    std::vector<Requirement> requires_dist;

    /// One optional-dependency group. `extra` is the PEP 685 normalized name (`Provides-Extra:`); `render_metadata`
    /// ANDs `extra == "<extra>"` into the marker of every requirement of the group, so `requires_dist` holds them
    /// without that marker.
    struct ExtraGroup {
        std::string extra;
        std::vector<Requirement> requires_dist;
    };
    std::vector<ExtraGroup> extras;  // rendered sorted by `extra`

    std::string description_content_type;  // `Description-Content-Type:` (text/markdown, ...); empty = omitted
    std::string description;               // the README body written after the blank line; empty = no body
};

/// One file of a wheel besides the generated `.dist-info` files.
struct WheelFile {
    std::string archive_path;               // `/`-separated, relative: `mylib_ps5-1.2.0.data/data/lib/natpy/...`
    std::filesystem::path source;           // streamed from disk unless `contents` is set
    std::optional<std::string> contents;    // in-memory bytes (the umbrella marker, license text, ...)
};

struct WheelSpec {
    CoreMetadata metadata;
    std::string generator;                  // WHEEL `Generator:` -- `natpy <pep440 version>`
    bool root_is_purelib = true;            // WHEEL `Root-Is-Purelib:`
    std::string tag = "py3-none-any";       // WHEEL `Tag:` and the last three components of the file name

    /// Payload and extra `.dist-info` entries (license files under `<dist-info>/licenses/`, ...). Their order is
    /// irrelevant: `write_wheel` sorts them by `archive_path`. `METADATA`, `WHEEL` and `RECORD` are generated and
    /// must not appear here.
    std::vector<WheelFile> files;
};

/// `<wheel_escape(name)>-<version>-<tag>.whl`.
std::string wheel_filename(const WheelSpec& spec);

/// Why `path` cannot be an archive entry (absolute, a `.`/`..`/empty component, a backslash, `:` or a control
/// character), or empty when it can: every installer extracts it on every platform.
std::string archive_path_problem(std::string_view path);

/// `<wheel_escape(name)>-<version>.dist-info` and `.data` -- the directory names inside the wheel.
std::string dist_info_dirname(const WheelSpec& spec);
std::string data_dirname(const WheelSpec& spec);

/// The text of `METADATA` (UTF-8, LF line endings, one line per header): Metadata-Version 2.4, then `Name`,
/// `Version`, `Summary`, `Keywords`, `Author`, `Author-email`, `Maintainer`, `Maintainer-email`,
/// `License-Expression` or `License`, `License-File`*, `Classifier`*, `Project-URL`*, the unconditional
/// `Requires-Dist`*, then for each extra (sorted) `Provides-Extra` followed by its `Requires-Dist`*,
/// `Description-Content-Type`, a blank line and the description. Empty fields are omitted.
std::string render_metadata(const CoreMetadata& metadata);

/// The text of `WHEEL`: `Wheel-Version: 1.0`, `Generator`, `Root-Is-Purelib`, `Tag`.
std::string render_wheel_file(const WheelSpec& spec);

/// One RECORD line's data: the entry's path inside the wheel, its SHA-256 as URL-safe base64 without padding, and
/// its size in bytes.
struct RecordEntry {
    std::string path;
    std::string sha256_b64;
    std::uint64_t size = 0;
};

/// The text of `RECORD`: `path,sha256=<digest>,size` per entry in order, then the line `<record_path>,,` for the
/// RECORD file itself, last.
std::string render_record(const std::vector<RecordEntry>& entries, const std::string& record_path);

struct WheelResult {
    bool ok = false;
    std::filesystem::path path;  // the wheel that was written
    std::string error;           // why it was not, when !ok
};

/// Writes `spec` into `out_dir` (created when missing) as `wheel_filename(spec)`: the payload files sorted by path,
/// then `METADATA`, `WHEEL` and `RECORD` in the `.dist-info` directory, which is always last. Digests are computed
/// in a separate streaming pass from the zip writing. Overwrites an existing wheel of the same name; a failed write
/// leaves no partial file.
WheelResult write_wheel(const std::filesystem::path& out_dir, const WheelSpec& spec);

}  // namespace natpy::package
