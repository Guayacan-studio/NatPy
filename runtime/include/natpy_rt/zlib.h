#pragma once

// Thin glue over vendored miniz (third_party/miniz/, see its README.md) --
// the primitives `zlib.py` needs (docs/05-stdlib/modules.md's `zlib` row): the
// CRC-32 and Adler-32 checksums, and one-shot DEFLATE/zlib-stream compression and
// decompression. This header stays thin/generic like the rest of natpy_rt/ (no
// dependency on any generated stdlib class, per cpp-glue.md) -- `data`
// buffers and outputs are always raw pointers, never a Python-visible
// `bytes`/`bytearray` type; the loop that copies bytes into/out of a real
// NatPy `bytearray` lives in zlib.py's own __emit_cpp__ text, which alone
// knows that class's concrete generated C++ type.

#include <cstddef>
#include <cstdint>

extern "C" {
#include <miniz.h>
}

namespace NatPy {
namespace rt {
namespace zlib {

// CRC-32 over [data, data+len), chained from `initial` -- mz_crc32's own
// contract (MZ_CRC32_INIT == 0) matches CPython's `zlib.crc32(data,
// value=0)`: crc32 of zero bytes leaves the running value unchanged, so
// `crc32(nullptr, 0, v) == v` for any chained value, not just 0.
inline uint32_t crc32(const unsigned char* data, size_t len, uint32_t initial) {
    return static_cast<uint32_t>(mz_crc32(static_cast<mz_ulong>(initial), data, len));
}

// Adler-32 over [data, data+len), chained from `initial` (1 starts a fresh checksum, as in CPython's
// `zlib.adler32(data, value=1)`).
inline uint32_t adler32(const unsigned char* data, size_t len, uint32_t initial) {
    if (len == 0) return initial;
    return static_cast<uint32_t>(mz_adler32(static_cast<mz_ulong>(initial), data, len));
}

// Compresses [data, data+len) in one shot with miniz's DEFLATE encoder. `level` is zlib's: -1 is the default (6),
// 0 stores, 1..9 trade speed for size. `wbits` > 0 wraps the stream in a zlib header and Adler-32 trailer (RFC 1950),
// `wbits` < 0 emits raw DEFLATE (RFC 1951); only the sign and the range [8,15] of |wbits| matter (miniz always
// uses its 32 KiB window). On success `*out_ptr`/`*out_len` describe a buffer the caller releases with `zlib_free`;
// an out-of-range `level`/`wbits` (gzip wrappers included) or an allocation failure returns false. The bytes are a
// valid stream any inflater reads back, but they are not guaranteed to equal zlib's output for the same level
// (miniz's match finder and block splitting differ).
inline bool deflate_buffer(const unsigned char* data, size_t len, int level, int wbits,
                           unsigned char** out_ptr, size_t* out_len) {
    const int abs_wbits = wbits < 0 ? -wbits : wbits;
    if (abs_wbits < 8 || abs_wbits > 15) return false;
    const int lvl = level == -1 ? 6 : level;
    if (lvl < 0 || lvl > 9) return false;
    const unsigned char empty = 0;
    const int flags = static_cast<int>(
        tdefl_create_comp_flags_from_zip_params(lvl, wbits > 0 ? 15 : -15, MZ_DEFAULT_STRATEGY));
    size_t compressed_len = 0;
    void* p = tdefl_compress_mem_to_heap(len == 0 ? &empty : data, len, &compressed_len, flags);
    if (p == nullptr) return false;
    *out_ptr = static_cast<unsigned char*>(p);
    *out_len = compressed_len;
    return true;
}

// Decompresses [data, data+len) to completion into a heap buffer sized
// dynamically by miniz (`tinfl_decompress_mem_to_heap`) -- no need to know
// the decompressed size ahead of time, unlike the fixed-destination-buffer
// zlib-API shape (`mz_uncompress`). `wbits` matches CPython's
// `zlib.decompress(data, wbits=15)`: a positive value in [8,15] selects a
// zlib-wrapped stream (2-byte header + Adler-32 trailer, RFC 1950); a
// negative value in [-15,-8] selects raw DEFLATE (RFC 1951, no
// header/trailer -- the shape ZIP archive members use). gzip-wrapped
// streams (wbits 16-31) are not supported. On success, `*out_ptr`/
// `*out_len` are set to a miniz-heap-allocated buffer the caller must
// release via `zlib_free`; on any failure (corrupt/truncated input,
// unsupported wbits) returns false and leaves `*out_ptr`/`*out_len`
// untouched.
inline bool tinfl_decompress_buffer(const unsigned char* data, size_t len, int wbits,
                                     unsigned char** out_ptr, size_t* out_len) {
    const int abs_wbits = wbits < 0 ? -wbits : wbits;
    if (abs_wbits < 8 || abs_wbits > 15) return false;
    int flags = TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF;
    if (wbits > 0) flags |= TINFL_FLAG_PARSE_ZLIB_HEADER;
    // `tinfl_decompress_mem_to_heap` returns NULL both for a corrupt stream and for one that
    // decodes to zero bytes (it allocates only after the first pass), so the growth loop is
    // spelled out here with an output buffer that exists from the start.
    tinfl_decompressor decomp;
    tinfl_init(&decomp);
    size_t capacity = 128;
    size_t produced = 0;
    size_t consumed = 0;
    unsigned char* buf = static_cast<unsigned char*>(MZ_MALLOC(capacity));
    if (buf == nullptr) return false;
    for (;;) {
        size_t src_size = len - consumed;
        size_t dst_size = capacity - produced;
        tinfl_status status = tinfl_decompress(&decomp, data + consumed, &src_size, buf, buf + produced, &dst_size, flags);
        if (status < 0 || status == TINFL_STATUS_NEEDS_MORE_INPUT) {
            MZ_FREE(buf);
            return false;
        }
        consumed += src_size;
        produced += dst_size;
        if (status == TINFL_STATUS_DONE) break;
        size_t grown = capacity * 2;
        unsigned char* bigger = static_cast<unsigned char*>(MZ_REALLOC(buf, grown));
        if (bigger == nullptr) {
            MZ_FREE(buf);
            return false;
        }
        buf = bigger;
        capacity = grown;
    }
    *out_ptr = buf;
    *out_len = produced;
    return true;
}

// Releases a buffer returned by `tinfl_decompress_buffer` (miniz's own
// allocator, MZ_FREE -- not necessarily plain `free()` if a custom
// allocator is ever wired into miniz later).
inline void zlib_free(unsigned char* p) {
    mz_free(p);
}

}  // namespace zlib
}  // namespace rt
}  // namespace NatPy
