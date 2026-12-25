// zip_writer.h -- a deterministic .zip writer over the vendored miniz (third_party/miniz), used for wheels.
//
// Determinism is the contract: entries are written in the order they are added, with deflate at a fixed level, no
// directory entries, UTF-8 names, one fixed modification time, and local headers that already carry the final CRC
// and sizes (no data descriptors, which some streaming extractors cannot read), so adding the same entries in the
// same order always yields byte-identical archives, whatever the time zone or the host. The archive is plain ZIP
// unless it needs ZIP64: a caller that knows the totals up front asks for it with `ZipOptions::force_zip64`
// (`zip64_required`: 2 GiB of data or more, or more than 65535 entries); otherwise miniz switches by itself at the
// hard limits of the plain format. File contents are streamed from disk and compressed chunk by chunk, so a
// multi-hundred-megabyte bundle archive is never held in memory; the output goes through std::ofstream on an
// `extended_path`, so Unicode and over-long Windows paths work.
#pragma once

#include <cstdint>
#include <filesystem>
#include <memory>
#include <optional>
#include <string>
#include <string_view>

#include "sha256.h"

namespace natpy::package {

/// The SHA-256 and the size of an entry's data, taken from the bytes that were stored.
struct EntryDigest {
    Sha256Digest sha256{};
    std::uint64_t size = 0;
};

struct ZipOptions {
    /// Deflate level, 0 (stored) to 9. 6 is zlib's default and what wheels use.
    int compression_level = 6;

    /// Modification time stamped on every entry, in seconds since the Unix epoch (interpreted as UTC). nullopt =
    /// the `SOURCE_DATE_EPOCH` environment variable when it holds a non-negative integer, else 1980-01-01 00:00:00
    /// (the earliest time a ZIP can store). Values before 1980 clamp to it. DOS time keeps two-second units, so an
    /// odd second rounds down.
    std::optional<std::int64_t> timestamp;

    /// Write the ZIP64 structures from the first entry on. Set it to `zip64_required(total data bytes, entry
    /// count)` when both are known before the archive is opened.
    bool force_zip64 = false;
};

/// Whether an archive holding `data_bytes` of file data in `entry_count` entries should be written as ZIP64: 2 GiB
/// of data or more, or more than 65535 entries. The plain format would still hold up to 4 GiB; the earlier cut-off
/// keeps every offset and size inside what signed 32-bit readers handle.
bool zip64_required(std::uint64_t data_bytes, std::uint64_t entry_count);

class ZipWriter {
public:
    ZipWriter();
    /// An archive that was never finished is closed and its file removed.
    ~ZipWriter();
    ZipWriter(const ZipWriter&) = delete;
    ZipWriter& operator=(const ZipWriter&) = delete;

    /// Creates (or truncates) the archive at `archive_path`. The parent directory must exist.
    bool open(const std::filesystem::path& archive_path, const ZipOptions& options = {});

    /// Adds an entry whose bytes are in memory. `entry_name` uses `/` separators and is stored as given; it must be
    /// non-empty, relative, free of control characters and not end in `/` (directory entries are never written),
    /// and must not repeat an earlier entry. `digest`, when given, receives the entry's digest.
    bool add_bytes(std::string_view entry_name, std::string_view contents, EntryDigest* digest = nullptr);

    /// Adds an entry streamed from `source`, under the same rules for `entry_name`.
    bool add_file(std::string_view entry_name, const std::filesystem::path& source, EntryDigest* digest = nullptr);

    /// Writes the central directory and closes the archive. After a failed call the archive file is removed.
    bool finish();

    /// The first error that occurred, empty while everything succeeded. Every later call fails with it.
    const std::string& error() const;

    /// Entries added so far.
    std::uint64_t entry_count() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace natpy::package
