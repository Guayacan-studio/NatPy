#pragma once

// The byte-level half of `json.py`: escaping and unescaping strings, and converting
// numbers, straight between UTF-8 text and one buffer, with no `str` allocated per character or fragment. Everything
// that is Python-shaped -- options, hooks, containers, error messages -- stays in `json.py`; nothing here names a
// generated type.

#include <algorithm>
#include <array>
#include <bit>
#include <cfloat>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <string_view>

#include "numeric.h"
#include "repr.h"
#include "string.h"

namespace NatPy {
namespace rt {
namespace json_rt {

static_assert(std::endian::native == std::endian::little, "text is read and written by words, first byte lowest");

// Whether a byte is copied as is: not a control character, a quote or a backslash, nor, with `ascii`, DEL or a byte
// of a multibyte character.
constexpr bool is_plain(unsigned char c, bool ascii) noexcept {
    return c >= 0x20 && c != '"' && c != '\\' && !(ascii && c >= 0x7F);
}

// `is_plain` of every byte, in bit 0, and with `ascii` in bit 1.
constexpr std::array<uint8_t, 256> plain_table() noexcept {
    std::array<uint8_t, 256> table{};
    for (int c = 0; c < 256; ++c) {
        const auto byte = static_cast<unsigned char>(c);
        table[static_cast<size_t>(c)] = static_cast<uint8_t>(is_plain(byte, false) | is_plain(byte, true) << 1);
    }
    return table;
}
inline constexpr std::array<uint8_t, 256> kPlain = plain_table();

// Length of the run of plain bytes at the front of `p[0, n)`, eight bytes per step.
inline size_t plain_run(const char* p, size_t n, bool ascii) noexcept {
    constexpr uint64_t ones = 0x0101010101010101ULL;
    constexpr uint64_t highs = 0x8080808080808080ULL;
    // The high bit of the first zero byte of `x` (bytes after it may be flagged too).
    const auto zero = [](uint64_t x) { return (x - ones) & ~x & highs; };
    size_t i = 0;
    for (; i + 8 <= n; i += 8) {
        uint64_t w;
        std::memcpy(&w, p + i, 8);
        uint64_t stop = ((w - ones * 0x20) & ~w & highs) | zero(w ^ (ones * '"')) | zero(w ^ (ones * '\\'));
        if (ascii) stop |= (w & highs) | zero(w ^ (ones * 0x7F));
        if (stop != 0) {
            return i + static_cast<size_t>(std::countr_zero(stop)) / 8;
        }
    }
    while (i < n && is_plain(static_cast<unsigned char>(p[i]), ascii)) ++i;
    return i;
}

// Codepoints of well-formed UTF-8: every byte but the continuation ones. A form compilers vectorize.
inline size_t count_points(std::string_view utf8) noexcept {
    size_t points = 0;
    for (char c : utf8) points += static_cast<signed char>(c) >= -64;
    return points;
}

// The first `n` codepoints of `utf8`, or all of it.
inline std::string_view first_points(std::string_view utf8, int64_t n) noexcept {
    constexpr size_t kBlock = 256;
    size_t at = 0;
    while (utf8.size() - at > kBlock) {
        const int64_t points = static_cast<int64_t>(count_points(utf8.substr(at, kBlock)));
        if (points > n) break;
        n -= points;
        at += kBlock;
    }
    for (; at < utf8.size(); ++at) {
        if (static_cast<signed char>(utf8[at]) >= -64 && n-- <= 0) break;
    }
    return utf8.substr(0, at);
}

// An output buffer that grows by doubling. `room` is what keeps the escaping loops free of a bounds check per byte.
class Buffer {
public:
    void clear() noexcept { size_ = 0; }
    std::string_view view() const noexcept { return {bytes_.data(), size_}; }

    // Space for at least `n` more bytes, to be claimed with `advance`.
    char* room(size_t n) {
        if (bytes_.size() - size_ < n) bytes_.resize(std::max(bytes_.size() * 2, size_ + n + 64));
        return bytes_.data() + size_;
    }
    void advance(const char* end) noexcept { size_ = static_cast<size_t>(end - bytes_.data()); }

    void put(char c) {
        *room(1) = c;
        ++size_;
    }
    void put(std::string_view piece) { advance(natpy_put_bytes(room(piece.size()), piece)); }
    void put(int64_t v) {
        char* to = room(20);
        advance(std::to_chars(to, to + 20, v).ptr);
    }
    // A finite float, as `repr` spells it.
    void put(double v) { put(std::string_view(natpy_repr_utf8(v))); }

    // `utf8` as a JSON string literal; with `ascii`, everything outside printable ASCII is escaped.
    void put_quoted(std::string_view utf8, bool ascii) {
        const char* p = utf8.data();
        const char* const end = p + utf8.size();
        const uint8_t plain_bit = ascii ? 2 : 1;
        *room(1) = '"';
        ++size_;
        while (true) {
            const size_t run = plain_run(p, static_cast<size_t>(end - p), ascii);
            put(std::string_view(p, run));
            p += run;
            if (p == end) break;
            // Byte by byte while escapes are near, with room for the longest escape of each byte; a character that
            // starts on the round's last byte ends past it, and its surrogate pair takes one escape more.
            const char* const stop = p + std::min<size_t>(static_cast<size_t>(end - p), kEscapeRound);
            char* to = room((kEscapeRound + 1) * kLongestEscape);
            for (int plain = 0; p < stop && plain < 16;) {
                const unsigned char c = static_cast<unsigned char>(*p);
                if (kPlain[c] & plain_bit) {
                    *to++ = *p++;
                    ++plain;
                    continue;
                }
                plain = 0;
                if (c < 0x80) {
                    to = put_escape(to, c);
                    ++p;
                } else if (const size_t len = multibyte_length(p, end); len == 0) {
                    // Only text from outside (`sys.argv`) can be malformed: CPython holds such a byte as this surrogate.
                    to = put_u16(to, 0xDC00 + uint32_t{c});
                    ++p;
                } else if (len == 2) {
                    to = put_u16(to, (uint32_t{c} & 0x1F) << 6 | (static_cast<unsigned char>(p[1]) & 0x3F));
                    p += 2;
                } else {
                    const uint32_t cp = utf8_decode_codepoint({p, len});
                    p += len;
                    if (cp > 0xFFFF) {
                        to = put_u16(to, 0xD800 + ((cp - 0x10000) >> 10));
                        to = put_u16(to, 0xDC00 + ((cp - 0x10000) & 0x3FF));
                    } else {
                        to = put_u16(to, cp);
                    }
                }
            }
            advance(to);
        }
        put('"');
    }

    // The text, leaving the buffer empty: moved out, or copied when that would keep much more memory than it needs.
    std::string take() {
        std::string out;
        if (bytes_.size() - size_ > size_ / 4 + 32) {
            out.assign(bytes_.data(), size_);
        } else {
            bytes_.resize(size_);
            out = std::move(bytes_);
        }
        bytes_.clear();
        size_ = 0;
        return out;
    }

private:
    static constexpr size_t kEscapeRound = 128;
    static constexpr size_t kLongestEscape = 6;  // of a byte: a surrogate pair stands for four

    // Length of the multibyte character at `p`, or 0 when its bytes are not one.
    static size_t multibyte_length(const char* p, const char* end) noexcept {
        const auto lead = static_cast<unsigned char>(*p);
        const size_t len = lead < 0xC2 ? 0 : lead < 0xE0 ? 2 : lead < 0xF0 ? 3 : lead < 0xF5 ? 4 : 0;
        if (static_cast<size_t>(end - p) < len) return 0;
        for (size_t i = 1; i < len; ++i) {
            if (static_cast<signed char>(p[i]) >= -64) return 0;
        }
        return len;
    }

    static char* put_u16(char* to, uint32_t v) noexcept {
        // A nibble per byte, then the digit of each: '0' and up, or 'a' and up past nine.
        uint32_t n = ((v & 0xF000) >> 12) | (v & 0x0F00) | ((v & 0x00F0) << 12) | ((v & 0x000F) << 24);
        n += 0x30303030u + (((n + 0x06060606u) >> 4) & 0x01010101u) * 39;
        to[0] = '\\';
        to[1] = 'u';
        std::memcpy(to + 2, &n, 4);
        return to + 6;
    }

    static char* put_escape(char* to, unsigned char c) noexcept {
        char letter = 0;
        switch (c) {
            case '"': letter = '"'; break;
            case '\\': letter = '\\'; break;
            case '\n': letter = 'n'; break;
            case '\r': letter = 'r'; break;
            case '\t': letter = 't'; break;
            case '\b': letter = 'b'; break;
            case '\f': letter = 'f'; break;
            default: return put_u16(to, c);
        }
        to[0] = '\\';
        to[1] = letter;
        return to + 2;
    }

    std::string bytes_;  // its size is the space available, of which `size_` bytes are written
    size_t size_ = 0;
};

// Why a string literal is malformed; `json.py` holds the message of each.
enum class StringFault : int64_t { None = 0, Unterminated, ControlCharacter, Escape, UnicodeEscape };

// The four hex digits at `p`, or -1.
inline int32_t hex4(const char* p) noexcept {
    int32_t v = 0;
    for (int i = 0; i < 4; ++i) {
        const char c = p[i];
        int32_t digit;
        if (c >= '0' && c <= '9') digit = c - '0';
        else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
        else return -1;
        v = v * 16 + digit;
    }
    return v;
}

inline char* put_codepoint(char* to, uint32_t cp) noexcept {
    if (cp <= 0x7F) {
        *to++ = static_cast<char>(cp);
    } else if (cp <= 0x7FF) {
        *to++ = static_cast<char>(0xC0 | (cp >> 6));
        *to++ = static_cast<char>(0x80 | (cp & 0x3F));
    } else {
        if (cp <= 0xFFFF) {
            *to++ = static_cast<char>(0xE0 | (cp >> 12));
        } else {
            *to++ = static_cast<char>(0xF0 | (cp >> 18));
            *to++ = static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
        }
        *to++ = static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
        *to++ = static_cast<char>(0x80 | (cp & 0x3F));
    }
    return to;
}

// Reads the string literal of `text` whose first character is at `pos`, past the opening quote. On success `pos` is
// past the closing quote and `out` views the contents: in `text` itself, or in `scratch` when there were escapes. On
// a fault `pos` is the byte CPython reports, except for Unterminated, which it reports at the opening quote.
inline StringFault scan_string(std::string_view text, int64_t& pos, std::string_view& out, Buffer& scratch) {
    const char* const begin = text.data() + pos;
    const char* const end = text.data() + text.size();
    const auto fault = [&](StringFault f, const char* at) {
        pos = at - text.data();
        return f;
    };
    const char* p = begin + plain_run(begin, static_cast<size_t>(end - begin), false);
    if (p != end && *p == '"') {
        out = {begin, static_cast<size_t>(p - begin)};
        pos = p + 1 - text.data();
        return StringFault::None;
    }
    scratch.clear();
    scratch.put(std::string_view(begin, static_cast<size_t>(p - begin)));
    constexpr size_t kRound = 128;
    while (true) {
        // Bytes one by one while escapes are near; a long plain run then goes back to eight at a time.
        char* to = scratch.room(kRound + 4);
        const char* const limit = to + kRound;
        size_t plain = 0;
        while (to < limit && plain < 32) {
            if (p == end) return fault(StringFault::Unterminated, p);
            const char c = *p;
            if (c == '"') {
                scratch.advance(to);
                out = scratch.view();
                pos = p + 1 - text.data();
                return StringFault::None;
            }
            if (static_cast<unsigned char>(c) < 0x20) return fault(StringFault::ControlCharacter, p);
            if (c != '\\') {
                *to++ = c;
                ++p;
                ++plain;
                continue;
            }
            plain = 0;
            if (++p == end) return fault(StringFault::Unterminated, p);
            switch (*p) {
                case '"': *to++ = '"'; break;
                case '\\': *to++ = '\\'; break;
                case '/': *to++ = '/'; break;
                case 'b': *to++ = '\b'; break;
                case 'f': *to++ = '\f'; break;
                case 'n': *to++ = '\n'; break;
                case 'r': *to++ = '\r'; break;
                case 't': *to++ = '\t'; break;
                case 'u': {
                    if (end - p < 5) return fault(StringFault::UnicodeEscape, p);
                    int32_t cp = hex4(p + 1);
                    if (cp < 0) return fault(StringFault::UnicodeEscape, p);
                    if (cp >= 0xD800 && cp <= 0xDBFF && end - p > 11 && p[5] == '\\' && p[6] == 'u') {
                        const int32_t low = hex4(p + 7);
                        if (low < 0) return fault(StringFault::UnicodeEscape, p + 6);
                        if (low >= 0xDC00 && low <= 0xDFFF) {
                            cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
                            p += 6;
                        }
                    }
                    to = put_codepoint(to, static_cast<uint32_t>(cp));
                    p += 4;
                    break;
                }
                default: return fault(StringFault::Escape, p - 1);
            }
            ++p;
        }
        scratch.advance(to);
        if (plain >= 32) {
            const size_t run = plain_run(p, static_cast<size_t>(end - p), false);
            scratch.put(std::string_view(p, run));
            p += run;
        }
    }
}

// NATPY_RT_JSON_DIV128: whether `div128` exists. For the MSVC ABI, Clang leaves a 128-bit division to a compiler-rt
// function that nothing links, so x86-64 uses the processor's own instruction, which is also the faster way elsewhere.
// ARM64EC defines `__x86_64__` too, without having the instruction.
#if defined(__x86_64__) && !defined(__arm64ec__) && defined(__SIZEOF_INT128__)
#define NATPY_RT_JSON_DIV128 1
// `dividend / divisor`, which must fit in 64 bits, with its lowest bit set when there is a remainder.
inline uint64_t div128(unsigned __int128 dividend, uint64_t divisor) noexcept {
    uint64_t quotient = static_cast<uint64_t>(dividend);
    uint64_t remainder = static_cast<uint64_t>(dividend >> 64);
    __asm__("divq %2" : "+a"(quotient), "+d"(remainder) : "r"(divisor) : "cc");
    return quotient | (remainder != 0);
}
#elif defined(__SIZEOF_INT128__) && !defined(_MSC_VER)
#define NATPY_RT_JSON_DIV128 1
inline uint64_t div128(unsigned __int128 dividend, uint64_t divisor) noexcept {
    const uint64_t quotient = static_cast<uint64_t>(dividend / divisor);
    return quotient | (static_cast<unsigned __int128>(quotient) * divisor != dividend);
}
#else
#define NATPY_RT_JSON_DIV128 0
#endif

// The double nearest to `mantissa * 10**scale`, for a mantissa of at most 18 digits, when it takes no more than
// integer arithmetic to get it exactly right; false otherwise.
inline bool exact_double(uint64_t mantissa, int64_t scale, double& out) noexcept {
    static constexpr double powers[] = {1e0,  1e1,  1e2,  1e3,  1e4,  1e5,  1e6,  1e7,  1e8,  1e9,  1e10, 1e11,
                                        1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18, 1e19, 1e20, 1e21, 1e22};
    if (mantissa == 0) {
        out = 0.0;
        return true;
    }
#if FLT_EVAL_METHOD == 0
    // Both operands are exact doubles, so the one operation rounds once.
    if (mantissa <= (uint64_t{1} << 53) && scale >= -22 && scale <= 22) {
        const double m = static_cast<double>(mantissa);
        out = scale < 0 ? m / powers[-scale] : m * powers[scale];
        return true;
    }
#endif
#if NATPY_RT_JSON_DIV128
    if (scale < 0 && scale >= -18) {
        // A quotient of 62 to 64 bits whose lowest bit also stands for the remainder: converting it rounds once,
        // correctly, and the power of two that scales it back is exact.
        const uint64_t divisor = static_cast<uint64_t>(powers[-scale]);
        const int shift = 63 - std::bit_width(mantissa) + std::bit_width(divisor);
        const uint64_t quotient = div128(static_cast<unsigned __int128>(mantissa) << shift, divisor);
        out = std::ldexp(static_cast<double>(quotient), -shift);
        return true;
    }
#endif
    return false;
}

// A number of JSON's grammar.
struct Number {
    uint64_t mantissa = 0;  // its first 18 digits, those of the fraction included
    int64_t digits = 0;
    int64_t scale = 0;  // the power of ten that scales all the digits, the exponent included
    int64_t end = 0;  // the byte past it
    bool negative = false;
    bool is_float = false;

    bool is_exact() const noexcept { return digits <= 18; }
    int64_t integer() const noexcept {
        const int64_t v = static_cast<int64_t>(mantissa);
        return negative ? -v : v;
    }
    double real(std::string_view text, int64_t start) const {
        double v;
        if (is_exact() && exact_double(mantissa, scale, v)) return negative ? -v : v;
        // The byte past the token, or the terminating null, cannot continue it.
        return natpy_strtod(text.data() + start, nullptr);
    }
};

// Reads the number at `start`; `digits` is 0 when there is none. A point or an exponent without digits is not part of
// it. The text is null-terminated, which bounds every look ahead.
inline Number scan_number(std::string_view text, int64_t start) noexcept {
    Number out;
    const char* p = text.data() + start;
    const auto digit = [](char c) { return static_cast<unsigned char>(c - '0') <= 9; };
    out.negative = *p == '-';
    p += out.negative;
    if (!digit(*p)) return out;
    const auto digits = [&] {
        const char* const first = p;
        for (; digit(*p); ++p) {
            if (++out.digits <= 18) out.mantissa = out.mantissa * 10 + static_cast<uint64_t>(*p - '0');
        }
        return p - first;
    };
    if (*p == '0') {
        out.digits = 1;
        ++p;
    } else {
        digits();
    }
    if (*p == '.' && digit(p[1])) {
        out.is_float = true;
        ++p;
        out.scale = -digits();
    }
    if (*p == 'e' || *p == 'E') {
        const char* q = p + 1;
        const bool down = *q == '-';
        q += down || *q == '+';
        if (digit(*q)) {
            out.is_float = true;
            int64_t exponent = 0;
            for (; digit(*q); ++q) {
                if (exponent < 100000) exponent = exponent * 10 + (*q - '0');
            }
            out.scale += down ? -exponent : exponent;
            p = q;
        }
    }
    out.end = p - text.data();
    return out;
}

} // namespace json_rt
} // namespace rt
} // namespace NatPy
