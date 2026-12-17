// sha256.cpp -- see sha256.h.

#include "sha256.h"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <system_error>
#include <vector>

#include "../driver/long_path.h"

namespace natpy::package {

namespace {

constexpr std::uint32_t kInitialState[8] = {
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
};

constexpr std::uint32_t kRoundConstants[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

constexpr std::uint32_t rotate_right(std::uint32_t value, unsigned amount) {
    return (value >> amount) | (value << (32 - amount));
}

// FIPS 180-4 section 6.2.2: folds one 64-byte block into `state`.
void compress(std::uint32_t state[8], const std::uint8_t* block) {
    std::uint32_t w[64];
    for (std::size_t i = 0; i < 16; ++i) {
        w[i] = (static_cast<std::uint32_t>(block[4 * i]) << 24) | (static_cast<std::uint32_t>(block[4 * i + 1]) << 16) |
               (static_cast<std::uint32_t>(block[4 * i + 2]) << 8) | static_cast<std::uint32_t>(block[4 * i + 3]);
    }
    for (std::size_t i = 16; i < 64; ++i) {
        const std::uint32_t s0 = rotate_right(w[i - 15], 7) ^ rotate_right(w[i - 15], 18) ^ (w[i - 15] >> 3);
        const std::uint32_t s1 = rotate_right(w[i - 2], 17) ^ rotate_right(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }

    std::uint32_t a = state[0], b = state[1], c = state[2], d = state[3];
    std::uint32_t e = state[4], f = state[5], g = state[6], h = state[7];
    for (std::size_t i = 0; i < 64; ++i) {
        const std::uint32_t big_s1 = rotate_right(e, 6) ^ rotate_right(e, 11) ^ rotate_right(e, 25);
        const std::uint32_t choose = (e & f) ^ (~e & g);
        const std::uint32_t temp1 = h + big_s1 + choose + kRoundConstants[i] + w[i];
        const std::uint32_t big_s0 = rotate_right(a, 2) ^ rotate_right(a, 13) ^ rotate_right(a, 22);
        const std::uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        const std::uint32_t temp2 = big_s0 + majority;
        h = g;
        g = f;
        f = e;
        e = d + temp1;
        d = c;
        c = b;
        b = a;
        a = temp1 + temp2;
    }
    state[0] += a;
    state[1] += b;
    state[2] += c;
    state[3] += d;
    state[4] += e;
    state[5] += f;
    state[6] += g;
    state[7] += h;
}

// A path as UTF-8 for messages; never throws, unlike path::string() on Windows.
std::string display_path(const std::filesystem::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

}  // namespace

Sha256::Sha256() : state_{}, block_{} { std::copy(std::begin(kInitialState), std::end(kInitialState), state_); }

void Sha256::update(const void* data, std::size_t size) {
    if (size == 0) return;
    const auto* bytes = static_cast<const std::uint8_t*>(data);
    total_bytes_ += size;

    // Top up a partially filled block first.
    if (block_size_ > 0) {
        const std::size_t take = std::min(size, sizeof(block_) - block_size_);
        std::memcpy(block_ + block_size_, bytes, take);
        block_size_ += take;
        bytes += take;
        size -= take;
        if (block_size_ < sizeof(block_)) return;
        compress(state_, block_);
        block_size_ = 0;
    }

    // Whole blocks straight from the input, no copy.
    while (size >= sizeof(block_)) {
        compress(state_, bytes);
        bytes += sizeof(block_);
        size -= sizeof(block_);
    }

    if (size > 0) {
        std::memcpy(block_, bytes, size);
        block_size_ = size;
    }
}

Sha256Digest Sha256::finish() {
    // Padding: 0x80, zeros up to 56 mod 64, then the message length in bits as a 64-bit big-endian number.
    const std::uint64_t bit_length = total_bytes_ * 8;
    block_[block_size_++] = 0x80;
    if (block_size_ > 56) {
        std::memset(block_ + block_size_, 0, sizeof(block_) - block_size_);
        compress(state_, block_);
        block_size_ = 0;
    }
    std::memset(block_ + block_size_, 0, 56 - block_size_);
    for (std::size_t i = 0; i < 8; ++i) {
        block_[56 + i] = static_cast<std::uint8_t>(bit_length >> (56 - 8 * i));
    }
    compress(state_, block_);

    Sha256Digest digest;
    for (std::size_t i = 0; i < 8; ++i) {
        digest[4 * i] = static_cast<std::uint8_t>(state_[i] >> 24);
        digest[4 * i + 1] = static_cast<std::uint8_t>(state_[i] >> 16);
        digest[4 * i + 2] = static_cast<std::uint8_t>(state_[i] >> 8);
        digest[4 * i + 3] = static_cast<std::uint8_t>(state_[i]);
    }
    return digest;
}

Sha256Digest sha256(std::string_view data) {
    Sha256 hasher;
    hasher.update(data);
    return hasher.finish();
}

std::string hex_digest(const Sha256Digest& digest) {
    static const char hex_digits[] = "0123456789abcdef";
    std::string out;
    out.reserve(digest.size() * 2);
    for (const std::uint8_t byte : digest) {
        out += hex_digits[byte >> 4];
        out += hex_digits[byte & 0xF];
    }
    return out;
}

std::string base64url_nopad(const std::uint8_t* data, std::size_t size) {
    static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    std::string out;
    out.reserve((size + 2) / 3 * 4);
    std::size_t i = 0;
    for (; i + 3 <= size; i += 3) {
        const std::uint32_t group = (static_cast<std::uint32_t>(data[i]) << 16) |
                                    (static_cast<std::uint32_t>(data[i + 1]) << 8) | data[i + 2];
        out += alphabet[(group >> 18) & 0x3F];
        out += alphabet[(group >> 12) & 0x3F];
        out += alphabet[(group >> 6) & 0x3F];
        out += alphabet[group & 0x3F];
    }
    // A trailing group of one or two bytes encodes to two or three characters; the '=' padding is omitted.
    if (size - i == 1) {
        const std::uint32_t group = static_cast<std::uint32_t>(data[i]) << 16;
        out += alphabet[(group >> 18) & 0x3F];
        out += alphabet[(group >> 12) & 0x3F];
    } else if (size - i == 2) {
        const std::uint32_t group =
            (static_cast<std::uint32_t>(data[i]) << 16) | (static_cast<std::uint32_t>(data[i + 1]) << 8);
        out += alphabet[(group >> 18) & 0x3F];
        out += alphabet[(group >> 12) & 0x3F];
        out += alphabet[(group >> 6) & 0x3F];
    }
    return out;
}

std::optional<FileDigest> sha256_file(const std::filesystem::path& path, std::string* error) {
    const auto fail = [&](const std::string& why) -> std::optional<FileDigest> {
        if (error != nullptr) *error = why;
        return std::nullopt;
    };

    const std::filesystem::path real_path = driver::extended_path(path);
    std::error_code ec;
    if (!std::filesystem::is_regular_file(real_path, ec)) {
        return fail("cannot hash '" + display_path(path) + "': " +
                    (ec ? ec.message() : std::string("it is not a regular file")));
    }
    std::ifstream in(real_path, std::ios::binary);
    if (!in) return fail("cannot open '" + display_path(path) + "' for reading");

    // 1 MiB chunks: large enough to keep the per-read overhead negligible, small enough that hashing a bundle
    // archive of hundreds of megabytes never holds more than this buffer.
    constexpr std::size_t kChunkSize = std::size_t{1} << 20;
    std::vector<char> chunk(kChunkSize);
    Sha256 hasher;
    std::uint64_t total = 0;
    while (in) {
        in.read(chunk.data(), static_cast<std::streamsize>(chunk.size()));
        const std::streamsize got = in.gcount();
        if (got > 0) {
            hasher.update(chunk.data(), static_cast<std::size_t>(got));
            total += static_cast<std::uint64_t>(got);
        }
    }
    if (in.bad()) return fail("reading '" + display_path(path) + "' failed");

    FileDigest result;
    result.sha256 = hasher.finish();
    result.size = total;
    return result;
}

}  // namespace natpy::package
