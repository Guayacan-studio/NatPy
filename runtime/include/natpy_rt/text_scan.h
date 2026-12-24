// text_scan.h -- `str`'s stripping and splitting over its UTF-8 bytes (natpy_stdlib/builtins.py): each piece is handed
// to `emit` as a view, so only a piece the caller keeps is ever copied. A separator is matched as bytes, which in
// UTF-8 finds exactly the matches a comparison of codepoints would.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <vector>

#include "string.h"
#include "unicode.h"

namespace NatPy {
namespace rt {
namespace text {

// The start of the codepoint that ends at `end` (> 0).
inline size_t previous(std::string_view s, size_t end) noexcept {
    do {
        --end;
    } while (end > 0 && (static_cast<unsigned char>(s[end]) & 0xC0u) == 0x80u);
    return end;
}

inline bool space_at(std::string_view s, size_t at, size_t& next) {
    next = at;
    return unicode::is_space(unicode::decode(s, next));
}

template <typename Strips>
size_t skip_front(std::string_view s, Strips strips) {
    size_t i = 0;
    while (i < s.size()) {
        const size_t next = i + utf8_codepoint_length(static_cast<unsigned char>(s[i]));
        if (!strips(s.substr(i, next - i))) break;
        i = next;
    }
    return i;
}

template <typename Strips>
size_t skip_back(std::string_view s, Strips strips) {
    size_t end = s.size();
    while (end > 0) {
        const size_t at = previous(s, end);
        if (!strips(s.substr(at, end - at))) break;
        end = at;
    }
    return end;
}

inline bool is_space_text(std::string_view one) {
    size_t i = 0;
    return unicode::is_space(unicode::decode(one, i));
}

// The bytes a strip leaves of `s`: spaces go from the chosen ends, or, with `chars` (a `str | None`), its codepoints.
template <typename Chars>
std::string_view stripped(std::string_view s, const Chars& chars, bool front, bool back) {
    auto cut = [&](auto strips) {
        if (back) s = s.substr(0, skip_back(s, strips));
        if (front) s = s.substr(skip_front(s, strips));
    };
    if (natpy_is_none(chars)) {
        cut(is_space_text);
    } else {
        const std::string_view set = chars.unwrap()->bytes();
        cut([set](std::string_view one) { return set.find(one) != std::string_view::npos; });
    }
    return s;
}

// `s.split(None, maxsplit)`; a negative `maxsplit` is no limit, here and below.
template <typename Emit>
void split_spaces(std::string_view s, int64_t maxsplit, Emit emit) {
    size_t i = 0;
    size_t next = 0;
    for (int64_t splits = 0;; ++splits) {
        while (i < s.size() && space_at(s, i, next)) i = next;
        if (i >= s.size()) return;
        if (maxsplit >= 0 && splits >= maxsplit) return emit(s.substr(i));
        const size_t start = i;
        while (i < s.size() && !space_at(s, i, next)) i = next;
        emit(s.substr(start, i - start));
    }
}

// `s.split(sep, maxsplit)`, `sep` not empty.
template <typename Emit>
void split_on(std::string_view s, std::string_view sep, int64_t maxsplit, Emit emit) {
    size_t start = 0;
    for (int64_t splits = 0; maxsplit < 0 || splits < maxsplit; ++splits) {
        const size_t hit = s.find(sep, start);
        if (hit == std::string_view::npos) break;
        emit(s.substr(start, hit - start));
        start = hit + sep.size();
    }
    emit(s.substr(start));
}

// Room for the pieces of `split_on`, counted over the start of `s` alone.
inline size_t pieces_hint(std::string_view s, std::string_view sep, int64_t maxsplit) noexcept {
    const std::string_view head = s.substr(0, 256);
    const auto found = static_cast<int64_t>(std::count(head.begin(), head.end(), sep.front()));
    return static_cast<size_t>(maxsplit < 0 ? found : std::min(found, maxsplit)) + 1;
}

template <typename Emit>
void emit_reversed(const std::vector<std::string_view>& pieces, Emit emit) {
    for (size_t i = pieces.size(); i-- > 0;) emit(pieces[i]);
}

// `s.rsplit(None, maxsplit)`: what the limit leaves keeps its own leading spaces.
template <typename Emit>
void rsplit_spaces(std::string_view s, int64_t maxsplit, Emit emit) {
    std::vector<std::string_view> pieces;
    size_t end = skip_back(s, is_space_text);
    while (end > 0 && static_cast<int64_t>(pieces.size()) < maxsplit) {
        size_t at = end;
        while (at > 0) {
            const size_t before = previous(s, at);
            if (is_space_text(s.substr(before, at - before))) break;
            at = before;
        }
        pieces.push_back(s.substr(at, end - at));
        end = skip_back(s.substr(0, at), is_space_text);
    }
    if (end > 0) pieces.push_back(s.substr(0, end));
    emit_reversed(pieces, emit);
}

// `s.rsplit(sep, maxsplit)`, `sep` not empty.
template <typename Emit>
void rsplit_on(std::string_view s, std::string_view sep, int64_t maxsplit, Emit emit) {
    std::vector<std::string_view> pieces;
    size_t end = s.size();
    while (static_cast<int64_t>(pieces.size()) < maxsplit) {
        const size_t hit = s.substr(0, end).rfind(sep);
        if (hit == std::string_view::npos) break;
        pieces.push_back(s.substr(hit + sep.size(), end - hit - sep.size()));
        end = hit;
    }
    pieces.push_back(s.substr(0, end));
    emit_reversed(pieces, emit);
}

// The length of the line boundary at `at`, 0 if there is none: `str.splitlines`'s, U+0085, U+2028 and U+2029 included.
inline size_t line_break_at(std::string_view s, size_t at) noexcept {
    const unsigned char c = static_cast<unsigned char>(s[at]);
    if (c > 0x1E && c < 0xC2) return 0;
    if (c == '\r') return at + 1 < s.size() && s[at + 1] == '\n' ? 2 : 1;
    if ((c >= '\n' && c <= '\f') || (c >= 0x1C && c <= 0x1E)) return 1;
    if (c == 0xC2) return s.substr(at, 2) == "\xC2\x85" ? 2 : 0;
    if (c == 0xE2) return s.substr(at, 3) == "\xE2\x80\xA8" || s.substr(at, 3) == "\xE2\x80\xA9" ? 3 : 0;
    return 0;
}

template <typename Emit>
void split_lines(std::string_view s, bool keepends, Emit emit) {
    size_t start = 0;
    for (size_t i = 0; i < s.size();) {
        const size_t width = line_break_at(s, i);
        if (width == 0) {
            ++i;
            continue;
        }
        emit(s.substr(start, i - start + (keepends ? width : 0)));
        i += width;
        start = i;
    }
    if (start < s.size()) emit(s.substr(start));
}

}  // namespace text
}  // namespace rt
}  // namespace NatPy
