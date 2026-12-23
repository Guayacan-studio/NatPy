#pragma once

// Unicode-aware case mapping and character predicates over UTF-8 text, the native side of `str.upper`/`lower`/
// `casefold`/`title`/`capitalize`/`swapcase` and `str.isalpha`/`isdecimal`/`isdigit`/`isnumeric`/`isalnum`/
// `isspace`/`isupper`/`islower`/`istitle`/`isprintable` (runtime/python/natpy_stdlib/builtins.py). The algorithms
// are those of CPython 3.14's `Objects/unicodeobject.c` -- full case mapping (`ß` -> `SS`), the final-sigma rule of
// `lower`, the cased/case-ignorable word logic of `title` -- over the tables in unicode_tables.h, which
// tools/gen_unicode_tables.py derives from CPython itself, so results agree with CPython's code point for code point
// for the Unicode version recorded there.
//
// Strings reaching these functions are valid UTF-8 (every NatPy `str` is). ASCII input takes a table-free path.

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include "unicode_tables.h"

namespace NatPy {
namespace rt {
namespace unicode {

inline uint32_t decode(std::string_view s, size_t& i) {
    const unsigned char c = static_cast<unsigned char>(s[i]);
    if (c < 0x80) {
        i += 1;
        return c;
    }
    if (c < 0xE0) {
        const uint32_t cp = ((c & 0x1Fu) << 6) | (static_cast<unsigned char>(s[i + 1]) & 0x3Fu);
        i += 2;
        return cp;
    }
    if (c < 0xF0) {
        const uint32_t cp = ((c & 0x0Fu) << 12) | ((static_cast<unsigned char>(s[i + 1]) & 0x3Fu) << 6) |
                            (static_cast<unsigned char>(s[i + 2]) & 0x3Fu);
        i += 3;
        return cp;
    }
    const uint32_t cp = ((c & 0x07u) << 18) | ((static_cast<unsigned char>(s[i + 1]) & 0x3Fu) << 12) |
                        ((static_cast<unsigned char>(s[i + 2]) & 0x3Fu) << 6) |
                        (static_cast<unsigned char>(s[i + 3]) & 0x3Fu);
    i += 4;
    return cp;
}

inline void append(std::string& out, uint32_t cp) {
    if (cp < 0x80) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

template <size_t N>
inline bool in_ranges(const unicode_data::Range (&table)[N], uint32_t cp) {
    size_t lo = 0;
    size_t hi = N;
    while (lo < hi) {
        const size_t mid = (lo + hi) / 2;
        if (cp < table[mid].first) {
            hi = mid;
        } else if (cp > table[mid].last) {
            lo = mid + 1;
        } else {
            return true;
        }
    }
    return false;
}

inline bool is_alpha(uint32_t cp) {
    if (cp < 0x80) return (cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z');
    return in_ranges(unicode_data::kAlpha, cp);
}
inline bool is_decimal(uint32_t cp) {
    if (cp < 0x80) return cp >= '0' && cp <= '9';
    return in_ranges(unicode_data::kDecimal, cp);
}
inline bool is_digit(uint32_t cp) {
    if (cp < 0x80) return cp >= '0' && cp <= '9';
    return in_ranges(unicode_data::kDigit, cp);
}
inline bool is_numeric(uint32_t cp) {
    if (cp < 0x80) return cp >= '0' && cp <= '9';
    return in_ranges(unicode_data::kNumeric, cp);
}
inline bool is_space(uint32_t cp) {
    if (cp < 0x80) return cp == ' ' || (cp >= 9 && cp <= 13) || (cp >= 0x1C && cp <= 0x1F);
    return in_ranges(unicode_data::kSpace, cp);
}
inline bool is_lower(uint32_t cp) {
    if (cp < 0x80) return cp >= 'a' && cp <= 'z';
    return in_ranges(unicode_data::kLower, cp);
}
inline bool is_upper(uint32_t cp) {
    if (cp < 0x80) return cp >= 'A' && cp <= 'Z';
    return in_ranges(unicode_data::kUpper, cp);
}
inline bool is_title(uint32_t cp) {
    return cp >= 0x80 && in_ranges(unicode_data::kTitle, cp);
}
inline bool is_printable(uint32_t cp) {
    if (cp < 0x80) return cp >= 0x20 && cp < 0x7F;
    return in_ranges(unicode_data::kPrintable, cp);
}
inline bool is_cased(uint32_t cp) {
    return is_lower(cp) || is_upper(cp) || is_title(cp);
}
inline bool is_case_ignorable(uint32_t cp) {
    if (cp < 0x80) return cp == '\'' || cp == '.' || cp == ':' || cp == '^' || cp == '`';
    return in_ranges(unicode_data::kCaseIgnorable, cp);
}

namespace detail {

template <size_t N>
inline bool simple_map(const unicode_data::CaseRun (&runs)[N], uint32_t cp, uint32_t& out) {
    size_t lo = 0;
    size_t hi = N;
    while (lo < hi) {
        const size_t mid = (lo + hi) / 2;
        if (cp < runs[mid].first) {
            hi = mid;
        } else if (cp > runs[mid].last) {
            lo = mid + 1;
        } else {
            if ((cp - runs[mid].first) % runs[mid].stride != 0) return false;
            out = static_cast<uint32_t>(static_cast<int64_t>(cp) + runs[mid].delta);
            return true;
        }
    }
    return false;
}

template <size_t N>
inline const unicode_data::MultiCase* multi_map(const unicode_data::MultiCase (&items)[N], uint32_t cp) {
    size_t lo = 0;
    size_t hi = N;
    while (lo < hi) {
        const size_t mid = (lo + hi) / 2;
        if (cp < items[mid].cp) {
            hi = mid;
        } else if (cp > items[mid].cp) {
            lo = mid + 1;
        } else {
            return &items[mid];
        }
    }
    return nullptr;
}

// Appends the full mapping of `cp` through one table family (multi-code-point first, then the simple runs, else the
// code point itself).
template <size_t NR, size_t NM>
inline void map_full(const unicode_data::CaseRun (&runs)[NR], const unicode_data::MultiCase (&multi)[NM],
                     uint32_t cp, std::string& out) {
    if (const unicode_data::MultiCase* m = multi_map(multi, cp)) {
        for (uint32_t k = 0; k < m->count; ++k) append(out, m->out[k]);
        return;
    }
    uint32_t mapped = cp;
    simple_map(runs, cp, mapped);
    append(out, mapped);
}

// CPython's handle_capital_sigma: 0x3C2 (final sigma) when the sigma at `index` ends a word, else 0x3C3.
inline uint32_t sigma_for(const std::vector<uint32_t>& cps, size_t index) {
    size_t j = index;
    bool final_sigma = false;
    while (j > 0) {
        --j;
        if (!is_case_ignorable(cps[j])) {
            final_sigma = is_cased(cps[j]);
            break;
        }
    }
    if (final_sigma) {
        for (j = index + 1; j < cps.size(); ++j) {
            if (!is_case_ignorable(cps[j])) {
                final_sigma = !is_cased(cps[j]);
                break;
            }
        }
    }
    return final_sigma ? 0x3C2 : 0x3C3;
}

inline std::vector<uint32_t> decode_all(std::string_view s) {
    std::vector<uint32_t> cps;
    cps.reserve(s.size());
    size_t i = 0;
    while (i < s.size()) cps.push_back(decode(s, i));
    return cps;
}

inline bool is_ascii(std::string_view s) {
    for (char c : s) {
        if (static_cast<unsigned char>(c) >= 0x80) return false;
    }
    return true;
}

// Lowercases `cps[index]`, applying the final-sigma rule.
inline void lower_one(const std::vector<uint32_t>& cps, size_t index, std::string& out) {
    const uint32_t cp = cps[index];
    if (cp == 0x3A3) {
        append(out, sigma_for(cps, index));
        return;
    }
    if (cp < 0x80) {
        append(out, (cp >= 'A' && cp <= 'Z') ? cp + 32 : cp);
        return;
    }
    map_full(unicode_data::kLowerRuns, unicode_data::kLowerMulti, cp, out);
}

inline void upper_one(uint32_t cp, std::string& out) {
    if (cp < 0x80) {
        append(out, (cp >= 'a' && cp <= 'z') ? cp - 32 : cp);
        return;
    }
    map_full(unicode_data::kUpperRuns, unicode_data::kUpperMulti, cp, out);
}

inline void title_one(uint32_t cp, std::string& out) {
    if (cp < 0x80) {
        append(out, (cp >= 'a' && cp <= 'z') ? cp - 32 : cp);
        return;
    }
    map_full(unicode_data::kTitleRuns, unicode_data::kTitleMulti, cp, out);
}

}  // namespace detail

inline std::string upper(std::string_view s) {
    if (detail::is_ascii(s)) {
        std::string out(s);
        for (char& c : out) c = (c >= 'a' && c <= 'z') ? static_cast<char>(c - 32) : c;
        return out;
    }
    std::string out;
    out.reserve(s.size());
    size_t i = 0;
    while (i < s.size()) detail::upper_one(decode(s, i), out);
    return out;
}

inline std::string lower(std::string_view s) {
    if (detail::is_ascii(s)) {
        std::string out(s);
        for (char& c : out) c = (c >= 'A' && c <= 'Z') ? static_cast<char>(c + 32) : c;
        return out;
    }
    std::string out;
    out.reserve(s.size());
    const std::vector<uint32_t> cps = detail::decode_all(s);
    for (size_t k = 0; k < cps.size(); ++k) detail::lower_one(cps, k, out);
    return out;
}

inline std::string casefold(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    if (detail::is_ascii(s)) return lower(s);
    size_t i = 0;
    while (i < s.size()) {
        const uint32_t cp = decode(s, i);
        if (cp < 0x80) {
            append(out, (cp >= 'A' && cp <= 'Z') ? cp + 32 : cp);
        } else {
            detail::map_full(unicode_data::kCasefoldRuns, unicode_data::kCasefoldMulti, cp, out);
        }
    }
    return out;
}

inline std::string title(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    const std::vector<uint32_t> cps = detail::decode_all(s);
    bool previous_is_cased = false;
    for (size_t k = 0; k < cps.size(); ++k) {
        if (previous_is_cased) {
            detail::lower_one(cps, k, out);
        } else {
            detail::title_one(cps[k], out);
        }
        previous_is_cased = is_cased(cps[k]);
    }
    return out;
}

inline std::string capitalize(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    const std::vector<uint32_t> cps = detail::decode_all(s);
    for (size_t k = 0; k < cps.size(); ++k) {
        if (k == 0) {
            detail::title_one(cps[k], out);
        } else {
            detail::lower_one(cps, k, out);
        }
    }
    return out;
}

inline std::string swapcase(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    const std::vector<uint32_t> cps = detail::decode_all(s);
    for (size_t k = 0; k < cps.size(); ++k) {
        if (is_upper(cps[k])) {
            detail::lower_one(cps, k, out);
        } else if (is_lower(cps[k])) {
            detail::upper_one(cps[k], out);
        } else {
            append(out, cps[k]);
        }
    }
    return out;
}

// --- predicates over a whole string (CPython's semantics: empty is False except isprintable) -------------------

template <typename Pred>
inline bool all_of_nonempty(std::string_view s, Pred pred) {
    if (s.empty()) return false;
    size_t i = 0;
    while (i < s.size()) {
        if (!pred(decode(s, i))) return false;
    }
    return true;
}

inline bool str_isalpha(std::string_view s) { return all_of_nonempty(s, [](uint32_t c) { return is_alpha(c); }); }
inline bool str_isdecimal(std::string_view s) { return all_of_nonempty(s, [](uint32_t c) { return is_decimal(c); }); }
inline bool str_isdigit(std::string_view s) { return all_of_nonempty(s, [](uint32_t c) { return is_digit(c); }); }
inline bool str_isnumeric(std::string_view s) { return all_of_nonempty(s, [](uint32_t c) { return is_numeric(c); }); }
inline bool str_isalnum(std::string_view s) {
    return all_of_nonempty(s, [](uint32_t c) { return is_alpha(c) || is_decimal(c) || is_digit(c) || is_numeric(c); });
}
inline bool str_isspace(std::string_view s) { return all_of_nonempty(s, [](uint32_t c) { return is_space(c); }); }

inline bool str_isidentifier(std::string_view s) {
    namespace data = unicode_data;
    size_t i = 0;
    bool first = true;
    while (i < s.size()) {
        const uint32_t c = decode(s, i);
        const bool start = (is_alpha(c) && !in_ranges(data::kAlphaNotIdStart, c)) || in_ranges(data::kIdStartExtra, c);
        if (!start && (first || !in_ranges(data::kIdContinueExtra, c))) return false;
        first = false;
    }
    return !s.empty();
}

// A number's text for the ASCII parsers, as `int()`/`float()` read it: any decimal digit as its ASCII one, any space as
// a blank, and every other non-ASCII character as one no number has.
inline std::string number_text(std::string_view s) {
    std::string out;
    for (size_t i = 0; i < s.size();) {
        const uint32_t c = decode(s, i);
        if (c < 0x80) {
            out.push_back(static_cast<char>(c));
            continue;
        }
        char ascii = is_space(c) ? ' ' : '?';
        for (const unicode_data::Range& r : unicode_data::kDecimal) {
            if (c >= r.first && c <= r.last) ascii = static_cast<char>('0' + (c - r.first) % 10);
        }
        out.push_back(ascii);
    }
    return out;
}
inline bool str_isprintable(std::string_view s) {
    size_t i = 0;
    while (i < s.size()) {
        if (!is_printable(decode(s, i))) return false;
    }
    return true;
}

inline bool str_isupper(std::string_view s) {
    if (s.empty()) return false;
    bool cased = false;
    size_t i = 0;
    while (i < s.size()) {
        const uint32_t cp = decode(s, i);
        if (is_lower(cp) || is_title(cp)) return false;
        if (!cased && is_upper(cp)) cased = true;
    }
    return cased;
}

inline bool str_islower(std::string_view s) {
    if (s.empty()) return false;
    bool cased = false;
    size_t i = 0;
    while (i < s.size()) {
        const uint32_t cp = decode(s, i);
        if (is_upper(cp) || is_title(cp)) return false;
        if (!cased && is_lower(cp)) cased = true;
    }
    return cased;
}

inline bool str_istitle(std::string_view s) {
    if (s.empty()) return false;
    bool cased = false;
    bool previous_is_cased = false;
    size_t i = 0;
    while (i < s.size()) {
        const uint32_t cp = decode(s, i);
        if (is_upper(cp) || is_title(cp)) {
            if (previous_is_cased) return false;
            previous_is_cased = true;
            cased = true;
        } else if (is_lower(cp)) {
            if (!previous_is_cased) return false;
            previous_is_cased = true;
            cased = true;
        } else {
            previous_is_cased = false;
        }
    }
    return cased;
}

}  // namespace unicode
}  // namespace rt
}  // namespace NatPy
