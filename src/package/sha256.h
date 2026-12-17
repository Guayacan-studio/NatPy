// sha256.h -- SHA-256 (FIPS 180-4) and the URL-safe base64 that wheel RECORD files use for digests.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>

namespace natpy::package {

using Sha256Digest = std::array<std::uint8_t, 32>;

/// Incremental SHA-256: `update` any number of times, then `finish` once.
class Sha256 {
public:
    Sha256();

    void update(const void* data, std::size_t size);
    void update(std::string_view data) { update(data.data(), data.size()); }

    /// Pads and returns the digest. The object must not be updated or finished again.
    Sha256Digest finish();

private:
    std::uint32_t state_[8];
    std::uint8_t block_[64];
    std::size_t block_size_ = 0;
    std::uint64_t total_bytes_ = 0;
};

/// One-shot SHA-256 of `data`.
Sha256Digest sha256(std::string_view data);

/// 64 lowercase hexadecimal characters.
std::string hex_digest(const Sha256Digest& digest);

/// RFC 4648 §5 base64 ("URL and filename safe" alphabet) without `=` padding, the encoding of `sha256=<digest>` in
/// a wheel's RECORD: a 32-byte digest encodes to 43 characters.
std::string base64url_nopad(const std::uint8_t* data, std::size_t size);
inline std::string base64url_nopad(const Sha256Digest& digest) { return base64url_nopad(digest.data(), digest.size()); }

/// What RECORD lists for one file.
struct FileDigest {
    Sha256Digest sha256{};
    std::uint64_t size = 0;
};

/// Streams the file through SHA-256 in fixed-size chunks (a bundle archive can be hundreds of megabytes, so it is
/// never read whole). Returns nullopt, and the reason in `*error` when given, if the file cannot be read.
std::optional<FileDigest> sha256_file(const std::filesystem::path& path, std::string* error = nullptr);

}  // namespace natpy::package
